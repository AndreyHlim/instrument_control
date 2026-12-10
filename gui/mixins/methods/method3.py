"""Миксин: секция «Метод измерений 3» — поиск сигналов.

Сборка содержимого секции: таблица диапазонов (валидация границ,
добавление строки двойным кликом по пустому месту, удаление по
Delete с подтверждением, проверка полноты строк при уходе фокуса
и сворачивании секции — с предложением заполнить или удалить),
таблица результатов сканирования (только чтение; двойной клик —
перестройка анализатора), блок «Результаты измерений» (список
частот + таблица звуков: выделение строки ставит частоту в
tb_freq_sin). Двойной клик — по таблице результатов и по списку
частот — перестраивает анализатор, вне сканирования и прогона.
Фильтр по критерию скрывает в таблице результатов строки со значением
∆ ниже критерия; «Объединять широкие» (активна только с фильтром)
в каждом непрерывном блоке видимых строк оставляет строку
с максимальным ∆. Оба фильтра меняют только видимость строк — график
результатов не меняется.
«Перенести в измерения» переносит частоту выделенной строки в список
носителей. Сканирование (Начать/Остановить) — автомат на сигналах worker
(state_ready/sweeps_done): генератор ВЧ идёт по номинальной сетке
(начало диапазона + k×шаг), анализатор встаёт на прошлый фактический
пик + шаг (цепочка фактических частот — сигнал не уходит из спана
при дрейфе), поисковый пинг уточняет центр на фактическом пике,
N развёрток накапливают трассу (среднее/максимум/минимум) — штатная Трасса 1:
Hold между точками, On на время пакета; после скана остаётся в Hold
с кривой на экране;
строка пишется в таблицу; НЧ-генерация включается на время скана,
после скана развёртка возвращается в Continuous.
Кнопки звуков «Сохранить частоту/Сохранить все» и «Запуск» — заглушки,
подключатся позже.

Предполагается, что у окна есть:
- self.sec_method_3 (PanelsMixin._create_method_sections);
- self.work_dir (WorkDirMixin);
- self._send_cmd (ControlsMixin);
- self.tb_freq_sin (SingenMixin);
- self._m1_fmt_mhz (Method1Mixin — формат частот в МГц);
- self._results_refresh (ResultsMixin).
"""

import math
import os

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog,
                             QHBoxLayout, QHeaderView, QListWidget,
                             QListWidgetItem, QMessageBox, QPushButton,
                             QSizePolicy, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

from constants import ADD_TRACE_MODE, TRACE_HOLD, TRACE_ON
from function import resource_path
from gui.controls.acc_progress import AccProgress
from gui.controls.methods.method_3 import SECTION_M3_BOTTOM, SECTION_M3_MID
from gui.mixins.methods.settings import METHOD3, NAMES_METHODS
from gui.styles import M1_ROW_H, M2_HDR_H, Style
from instruments.sg8 import SG8

_M3_TITLE = NAMES_METHODS.get('name_3', 'Метод измерений 3')
_CENTER = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
_M3_TRACE_LIMIT = 1e20    # уровни выше — служебный мусор прибора ('9.91E37')
_M3_SETTLE_FRAMES = 1     # чистых кадров выждать после перестройки
_M3_PING_SPAN_HZ = 100_000   # широкий спан поиска первой частоты
_M3_PING_MAX_TRIES = 8     # попыток пинга на точку (мусор + пик у края)
_M3_PING_EDGE_FRAC = 0.05  # пик ближе 5% ширины окна к краю — подозрителен
_M3_FIRST_WAIT_MS = 5000   # пауза первой точки: перестройка + широкий спан


class M3RangesTable(QTableWidget):
    """Таблица диапазонов поиска.

    Delete — запрос на удаление выделенных строк (подтверждение в
    миксине). Двойной клик по пустому месту (ниже последней строки)
    — сигнал добавления строки; по ячейке — штатное редактирование.
    """

    delete_requested = pyqtSignal()
    add_row_requested = pyqtSignal()
    focus_lost = pyqtSignal()

    def mouseDoubleClickEvent(self, event) -> None:
        if not self.indexAt(event.position().toPoint()).isValid():
            self.add_row_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        # Фокус внутри таблицы (редактор ячейки, вьюпорт) — не уход:
        # проверку полноты запускаем только при переходе в чужой виджет
        new = QApplication.focusWidget()
        if new is not None and self.isAncestorOf(new):
            return
        if self.window().isActiveWindow():
            self.focus_lost.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Delete:
            self.delete_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class M3SoundsList(QListWidget):
    """Список частот: Delete по выделенной строке — запрос удаления."""

    delete_requested = pyqtSignal()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Delete and self.currentRow() >= 0:
            self.delete_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class Method3Mixin:
    """Миксин: секция «Метод измерений 3»."""

    def settings_method_3(self) -> None:
        """Собрать содержимое секции: таблицы, список, привязки.

        Схемы применяются частями: таблицы вставляются между ними —
        порядок рядов соответствует техзаданию.
        """
        self._m3_loaded = False
        self._m3_suppress = False          # глушитель сигналов при заливке
        self._m3_edit_backup: tuple[int, int, str] | None = None
        self._m3_seq: dict | None = None   # замок сканирования (заготовка)
        self._m3_snd_seq: dict | None = None
        self._m3_carriers: list[float] = []   # порядок списка носителей, МГц
        self._m3_carrier_data: dict[float, list] = {}  # носитель → значения
        self._m3_active_carrier: float | None = None
        self._m3_sounds: list[float] = []     # шаблон строк (частоты звуков)
        self._m3_check_busy = False   # повторный вход в проверку полноты
        # Полосы «Линии» на основном графике: создаём лениво при первом
        # показе — до сборки графика addItem роняет
        self._m3_sin_regions: list = []

        self._m3_ranges = M3RangesTable(0, 3)
        self._setup_m3_ranges()
        self.sec_method_3.add_row_layout('', self._m3_ranges)

        self.sec_method_3.add_inputs(SECTION_M3_MID)

        self._m3_results = QTableWidget(0, 3)
        self._setup_m3_results()
        m3_row = self.sec_method_3.content_layout.rowCount()
        self.sec_method_3.add_row_layout('', self._m3_results)
        # add_row_layout ставит Preferred по вертикали — вернуть
        # растяжение: строка таблицы забирает свободную высоту секции
        self._m3_results.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.sec_method_3.content_layout.setRowStretch(m3_row, 1)

        self.sec_method_3.add_inputs(SECTION_M3_BOTTOM)
        self.sec_method_3.add_row_layout('', self._m3_build_sounds_row())

        self._m3_wire_controls()
        self._m3_seq_stop = False   # флаг прерывания скана
        # Ход накопления 'k/K' в спинбоксе количества трасс
        self._m3_acc_prog = AccProgress(self.sec_method_3.widgets[
            'm3_traces_count'])
        # Контент секции растягивается, когда секция раскрыта на всю
        # панель (политику секции переключает _m3_section_toggled)
        self.sec_method_3.content_widget.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    # --- Настройка таблиц ---------------------------------------------------

    def _setup_m3_ranges(self) -> None:
        """Таблица диапазонов: равные колонки, редактирование по
        двойному клику, валидация границ, высота 128 px."""
        t = self._m3_ranges
        t.setHorizontalHeaderLabels(['Начало, МГц', 'Конец, МГц', 'Шаг, МГц'])
        t.setStyleSheet(Style.TABLE_BOX + '\n' + Style.TEXT_BOX)
        t.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setHighlightSections(False)   # заголовок не жирнеет при выделении
        hh.setFixedHeight(M2_HDR_H)
        vh = t.verticalHeader()
        vh.setVisible(False)             # нумерация строк отключена
        vh.setHighlightSections(False)
        vh.setMinimumSectionSize(M1_ROW_H)
        vh.setDefaultSectionSize(M1_ROW_H)
        t.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked)
        t.setFixedHeight(128)
        t.setToolTip('Двойной клик по пустому месту добавит новую строку')
        t.itemChanged.connect(self._m3_ranges_item_changed)
        t.cellDoubleClicked.connect(self._m3_ranges_backup_cell)
        t.delete_requested.connect(self._m3_delete_ranges)
        t.add_row_requested.connect(self._m3_ranges_add_row)
        t.focus_lost.connect(self._m3_ranges_focus_lost)

    def _m3_ranges_check_incomplete(self) -> bool:
        """Найти неполную строку диапазонов: предложить заполнить или удалить.

        Неполная — строка, где хотя бы одна ячейка пустая или
        нечисловая. «Заполнить» — курсор в первую пустую ячейку
        с открытием редактора (возвращает False); «Удалить строку» —
        строка удаляется (возвращает True). Все строки полные — True.
        """
        if self._m3_check_busy:
            return True   # проверка уже идёт — вложенный вызов не мешает
        t = self._m3_ranges
        for r in range(t.rowCount()):
            missing = [c for c in range(3)
                       if self._m3_parse_cell(t.item(r, c)) is None]
            if not missing:
                continue
            self._m3_check_busy = True
            box = QMessageBox(self)
            box.setWindowTitle(_M3_TITLE)
            box.setText(f'Строка {r + 1} диапазонов заполнена не полностью.')
            box.addButton(
                'Заполнить', QMessageBox.ButtonRole.YesRole)
            b_del = box.addButton(
                'Удалить строку', QMessageBox.ButtonRole.NoRole)
            box.exec()
            self._m3_check_busy = False
            if box.clickedButton() is b_del:
                self._m3_suppress = True
                t.removeRow(r)
                self._m3_suppress = False
                return True
            col = missing[0]
            t.setCurrentCell(r, col)
            t.editItem(t.item(r, col))
            return False
        return True

    def _m3_apply_filter(self) -> None:
        """Пересчитать видимость строк таблицы результатов.

        Шаг 1 — фильтр по критерию: при включённом чекбоксе скрыть
        строки с ∆ (столбец 2) строго меньше критерия; выключение
        снимает скрытие со всех строк. Шаг 2 — «Объединять широкие»:
        в каждом блоке подряд идущих видимых строк (номера различаются
        на 1, скрытых между ними нет) оставить только строку
        с максимальным ∆. Обе операции — визуальные (setRowHidden):
        график читает ячейки напрямую и скрытых строк не различает,
        как и требует ТЗ.
        """
        t = self._m3_results
        if self.sec_method_3.widgets['m3_filter_criterion'].isChecked():
            crit = float(self.m3_criterion.value())
            for r in range(t.rowCount()):
                v = self._m3_parse_cell(t.item(r, 2))
                t.setRowHidden(r, v is not None and v < crit)
        else:
            for r in range(t.rowCount()):
                t.setRowHidden(r, False)
        self._m3_merge_wide_pass()

    def _m3_filter_toggled(self, checked: bool) -> None:
        """Чекбокс «Фильтр по критерию»: доступность «Объединять широкие».

        При выключении фильтра галочка объединения снимается (это
        триггерит пересчёт видимости) и чекбокс гасится: без фильтра
        объединять нечего — непрерывные блоки определены через
        отсутствие скрытых строк. При включении — разблокируется.
        """
        w = self.sec_method_3.widgets
        if not checked:
            w['m3_merge_wide'].setChecked(False)
        w['m3_merge_wide'].setEnabled(checked)
        self._m3_apply_filter()

    def _setup_m3_results(self) -> None:
        """Таблица результатов сканирования: только чтение, нумерация
        строк сохранена, двойной клик — перестройка анализатора."""
        t = self._m3_results
        t.setHorizontalHeaderLabels(['Частота, МГц', 'Несущая, dBm', '∆, dB'])
        t.setStyleSheet(Style.TABLE_BOX + '\n' + Style.TEXT_BOX)
        t.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setHighlightSections(False)
        hh.setFixedHeight(M2_HDR_H)
        vh = t.verticalHeader()
        vh.setVisible(True)              # автонумерация оставлена
        vh.setHighlightSections(False)   # номер строки не жирнеет
        vh.setMinimumSectionSize(M1_ROW_H)
        vh.setDefaultSectionSize(M1_ROW_H)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setMinimumHeight(150)
        t.setSizePolicy(QSizePolicy.Policy.Expanding,
                        QSizePolicy.Policy.Expanding)
        t.cellDoubleClicked.connect(self._m3_res_double_clicked)

    def _m3_merge_wide_pass(self) -> None:
        """«Объединять широкие»: в непрерывном блоке оставить максимум ∆.

        Непрерывный блок — последовательность видимых (после фильтра
        по критерию) строк с исходными номерами, идущими подряд
        без скрытых между ними: соседи, у которых номера отличаются
        ровно на 1, продолжают блок, всё прочее (скрытая строка,
        пропуск, начало таблицы) — начало нового блока. Привязки
        к сетке диапазонов нет: сетка сканирования нигде не
        сохраняется, частоты к ней «копейка в копейку» не лежат.
        В блоке из двух и более строк скрываются все, кроме строки
        с максимальным ∆ (при равенстве — первая).
        """
        if not self.sec_method_3.widgets['m3_merge_wide'].isChecked():
            return
        t = self._m3_results
        blocks: list[list[tuple[int, float | None]]] = []
        block: list[tuple[int, float | None]] = []
        for r in range(t.rowCount()):
            if t.isRowHidden(r):
                continue
            d = self._m3_parse_cell(t.item(r, 2))
            if block and block[-1][0] == r - 1:
                block.append((r, d))
            else:
                if block:
                    blocks.append(block)
                block = [(r, d)]
        if block:
            blocks.append(block)

        for blk in blocks:
            if len(blk) <= 1:
                continue
            best = max(range(len(blk)),
                       key=lambda i: blk[i][1]
                       if blk[i][1] is not None else -math.inf)
            for i, (row, _d) in enumerate(blk):
                if i != best:
                    t.setRowHidden(row, True)

    def _setup_m3_sounds(self) -> None:
        """Таблица звуков: заголовки из METHOD3, нумерация отключена,
        редактирование по двойному клику во всех столбцах."""
        t = self._m3_sounds_table
        t.setHorizontalHeaderLabels(list(METHOD3.get(
            'header_table_result', ['Частота, МГц', '', ''])))
        t.setStyleSheet(Style.TABLE_BOX + '\n' + Style.TEXT_BOX)
        t.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setHighlightSections(False)
        hh.setFixedHeight(M2_HDR_H)
        vh = t.verticalHeader()
        vh.setVisible(False)
        vh.setHighlightSections(False)
        vh.setMinimumSectionSize(M1_ROW_H)
        vh.setDefaultSectionSize(M1_ROW_H)
        t.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked)
        t.setFixedHeight(max(64, M2_HDR_H + 2))
        t.itemChanged.connect(self._m3_sounds_item_changed)
        t.itemSelectionChanged.connect(self._m3_sounds_selection_changed)

    def _m3_build_sounds_row(self) -> QWidget:
        """Строка «список + таблица» блока «Результаты измерений».

        Слева: ряд квадратных кнопок (открыть/сохранить/очистить/
        запуск) и список той же ширины (4 × 22 px кнопок + 3 × 3 px
        зазора = 97 px). Справа: кнопки сохранения и таблица звуков.
        """
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(2)
        btns = QHBoxLayout()
        btns.setContentsMargins(0, 0, 0, 0)
        btns.setSpacing(3)
        for icon, tip, slot in (
            ('gui/icons/open_file.png', 'Открыть список частот',
             self._m3_snd_open_clicked),
            ('gui/icons/save_file.png', 'Сохранить список частот',
             self._m3_snd_save_clicked),
            ('gui/icons/clear.png', 'Очистить список частот',
             self._m3_snd_clear_clicked),
            ('gui/icons/play.png', 'Запуск измерения по списку',
             self._m3_snd_play_clicked),
        ):
            b = QPushButton()
            b.setStyleSheet(Style.BUT_SQUARE)
            b.setIcon(QIcon(resource_path(icon)))
            b.setToolTip(tip)
            b.clicked.connect(slot)
            btns.addWidget(b)
        lv.addLayout(btns)
        self._m3_sounds_list = M3SoundsList()
        self._m3_sounds_list.setStyleSheet(Style.LIST_BOX)
        self._m3_sounds_list.setFixedWidth(97)
        self._m3_sounds_list.itemSelectionChanged.connect(
            self._m3_list_selection_changed)
        self._m3_sounds_list.delete_requested.connect(
            self._m3_snd_delete_requested)
        self._m3_sounds_list.itemDoubleClicked.connect(
            self._m3_snd_list_double_clicked)
        lv.addWidget(self._m3_sounds_list)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(2)
        btns2 = QHBoxLayout()
        btns2.setContentsMargins(0, 0, 0, 0)
        btns2.setSpacing(3)
        for text, tip, slot in (
            ('Сохранить частоту', 'Сохранить частоту выделенной строки',
             self._m3_snd_save_freq_clicked),
            ('Сохранить все', 'Сохранить частоты всех строк',
             self._m3_snd_save_all_clicked),
        ):
            b = QPushButton(text)
            b.setStyleSheet(Style.H_20)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            btns2.addWidget(b)
        btns2.addStretch(1)
        rv.addLayout(btns2)
        self._m3_sounds_table = QTableWidget(0, 3)
        self._setup_m3_sounds()
        rv.addWidget(self._m3_sounds_table)

        row.addWidget(left, 0)
        row.addWidget(right, 1)
        return container

    def _m3_snd_delete_requested(self) -> None:
        """Delete в списке частот: удалить носитель и его данные.

        Вне прогона «Запуск» (замок _m3_snd_seq). Носитель удаляется
        из списка и словаря данных; данные остальных носителей не
        трогаются — ключом данных служит частота, индексы не важны.
        Если удалён активный носитель, активным становится соседний
        (следующий, у конца — предыдущий), иначе активность снимается.
        """
        if self._m3_snd_seq is not None:
            return
        row = self._m3_sounds_list.currentRow()
        if not 0 <= row < len(self._m3_carriers):
            return
        freq = self._m3_carriers[row]
        if QMessageBox.question(
                self, 'Удаление частоты',
                f'Удалить частоту {self._m1_fmt_mhz(freq)} МГц '
                'и результаты её измерений?') \
                is not QMessageBox.StandardButton.Yes:
            return

        del self._m3_carrier_data[freq]
        was_active = self._m3_active_carrier == freq
        self._m3_sounds_list.takeItem(row)
        del self._m3_carriers[row]

        if not self._m3_carriers:
            self._m3_active_carrier = None
            self._m3_fill_sounds_table(None)
            return
        # Активный носитель: соседний на месте удалённого, у конца —
        # предыдущий; если удаляли неактивный — активность сохранена
        if was_active:
            self._m3_active_carrier = self._m3_carriers[min(
                row, len(self._m3_carriers) - 1)]
            self._m3_sounds_list.setCurrentRow(
                min(row, self._m3_sounds_list.count() - 1))

    def _m3_snd_list_double_clicked(self, item) -> None:
        """Двойной клик по частоте списка: выделить и перестроить.

        Строка становится текущей — таблица звуков показывает данные
        этого носителя, частота уходит в tb_freq_sin. Анализатор
        перестраивается на точную частоту из UserRole (при отсутствии
        — разбор отображаемого текста). Вне сканирования (_m3_seq)
        и прогона измерений (_m3_snd_seq).
        """
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        row = self._m3_sounds_list.row(item)
        if row < 0:
            return
        self._m3_sounds_list.setCurrentRow(row)
        f = item.data(Qt.ItemDataRole.UserRole)
        if f is None:
            f = self._m3_parse_cell(item)
        if f is not None:
            self._send_cmd(f'set_cf:{f * 1e6:.0f}')

    # --- Привязки и загрузка данных ---------------------------------------

    def _m3_wire_controls(self) -> None:
        """Подсказки и обработчики контролов секции."""
        w = self.sec_method_3.widgets
        for key, tip in (
            ('m3_criterion', 'Критерий поиска, dB (линия на графике)'),
            ('check_line_sin', 'Показать полосы боковых частот на графике'),
            ('m3_traces_count', 'Количество накапливаемых трасс'),
            ('m3_trace_mode', 'Правило объединения трасс'),
            ('m3_scan_start', 'Начать сканирование'),
            ('m3_scan_stop', 'Остановить сканирование'),
            ('m3_res_open', 'Загрузить частоты из файла'),
            ('m3_res_save', 'Сохранить частоты в файл'),
            ('m3_res_clear', 'Очистить таблицу результатов сканирования'),
            ('m3_to_meas', 'Перенести результаты в измерения'),
            ('m3_filter_criterion', 'Показывать только сигналы выше критерия'),
            ('m3_merge_wide', 'Объединять соседние широкие сигналы'),
        ):
            w[key].setToolTip(tip)
        self.m3_criterion = w['m3_criterion']
        self.m3_criterion.valueChanged.connect(self._m3_criterion_changed)
        w['m3_scan_start'].clicked.connect(self._m3_scan_start_clicked)
        w['m3_scan_stop'].clicked.connect(self._m3_scan_stop_clicked)
        w['m3_res_open'].clicked.connect(self._m3_res_open_clicked)
        w['m3_res_save'].clicked.connect(self._m3_res_save_clicked)
        w['m3_res_clear'].clicked.connect(self._m3_res_clear_clicked)
        w['m3_to_meas'].clicked.connect(self._m3_to_meas_clicked)
        # «Объединять широкие» доступна только при включённом фильтре
        w['m3_merge_wide'].setEnabled(False)
        w['m3_filter_criterion'].toggled.connect(self._m3_filter_toggled)
        w['m3_merge_wide'].toggled.connect(self._m3_apply_filter)
        # Диапазоны и звуки — при первом раскрытии секции
        self.sec_method_3.header_button.toggled.connect(
            self._m3_section_toggled)
        # Полосы «Линии»: чекбокс и звуковая частота управляют видимостью.
        # tb_freq_sin создаётся в initialization_form_elements_singen,
        # который идёт ПОСЛЕ settings_panels — на этот момент его ещё
        # нет: привязку откладываем (флаг _m3_sin_wire_pending)
        w['check_line_sin'].toggled.connect(self._m3_update_sin_regions)
        tb = getattr(self, 'tb_freq_sin', None)
        if tb is not None:
            tb.valueChanged.connect(self._m3_update_sin_regions)
        else:
            self._m3_sin_wire_pending = True

    def _m3_section_toggled(self, checked: bool) -> None:
        if checked:
            self._m3_load_data()
            self._m3_apply_section_stretch(True)
            return
        if not self._m3_ranges_check_incomplete():
            # Пользователь выбрал «Заполнить» — секция возвращается
            # раскрытой: setChecked(True) синхронно перезапустит
            # этот обработчик в ветке checked, и False-действия
            # (сжатие) не выполнятся
            self.sec_method_3.header_button.setChecked(True)
            return
        self._m3_apply_section_stretch(False)

    def _m3_ranges_focus_lost(self) -> None:
        """Фокус ушёл из таблицы диапазонов: проверить полноту строк."""
        self._m3_ranges_check_incomplete()

    def _m3_apply_section_stretch(self, expanded: bool) -> None:
        """Высотная политика секции метода 3: раскрыта — забирает
        свободную высоту панели (таблица результатов тянется на всю
        высоту окна); свёрнута — Maximum, свободное место снова уходит
        спейсеру внизу панели, остальные секции не тронуты."""
        sec = self.sec_method_3
        if expanded:
            sec.setSizePolicy(QSizePolicy.Policy.Expanding,
                              QSizePolicy.Policy.Expanding)
            if getattr(self, '_right_spacer', None) is not None:
                self._right_spacer.changeSize(
                    20, 0, QSizePolicy.Policy.Minimum,
                    QSizePolicy.Policy.Minimum)
        else:
            sec.setSizePolicy(QSizePolicy.Policy.Expanding,
                              QSizePolicy.Policy.Maximum)
            if getattr(self, '_right_spacer', None) is not None:
                self._right_spacer.changeSize(
                    20, 0, QSizePolicy.Policy.Minimum,
                    QSizePolicy.Policy.Expanding)
        self.layout_right.invalidate()
        sec.updateGeometry()

    def _m3_load_data(self) -> None:
        """Первое раскрытие: шаблон строк по METHOD3, список пуст.

        Список носителей наполняется только кнопкой «В измерения»
        (или файлом); таблица показывает строки-звуки без значений —
        пользователь видит структуру будущего измерения. Данные
        настроек считаются верными — проверок при заливке нет.
        """
        if self._m3_loaded:
            return
        self._m3_loaded = True
        self._m3_sounds = [float(v) for v in METHOD3.get('sounds', [])]
        self._m3_fill_ranges(METHOD3.get('ranges_search', []))
        self._m3_carriers = []
        self._m3_carrier_data = {}
        self._m3_active_carrier = None
        self._m3_suppress = True
        self._m3_sounds_list.clear()
        self._m3_suppress = False
        self._m3_fill_sounds_table(None)
        st = self._m3_sounds_table
        st.setFixedHeight(
            max(64, M2_HDR_H + len(self._m3_sounds) * M1_ROW_H + 2))
        self._m3_sounds_list.setFixedHeight(
            max(64, M2_HDR_H + len(self._m3_sounds) * M1_ROW_H + 2))
        self._results_refresh()

    # --- Таблица диапазонов: валидация и правки ---------------------------

    @staticmethod
    def _m3_parse_cell(it) -> float | None:
        """Число из ячейки (запятая = точка) или None.

        nan/inf бракуются: это корректные вызовы float, но не
        измеренные значения — в кривой и таблице им не место.
        """
        if it is None:
            return None
        try:
            v = float(it.text().strip().replace(',', '.'))
        except ValueError:
            return None
        return v if math.isfinite(v) else None

    def _m3_ranges_backup_cell(self, row: int, col: int) -> None:
        """Запомнить текст ячейки до правки — для отката при браке."""
        it = self._m3_ranges.item(row, col)
        self._m3_edit_backup = (row, col, it.text() if it is not None else '')

    def _m3_ranges_item_changed(self, item) -> None:
        """Валидация отредактированной ячейки; брак — откат и сообщение.

        Правила: значения положительные; «Конец» строго больше «Начала»
        своей строки; «Начало» строки k+1 не меньше «Конца» строки k.
        Пустая соседняя ячейка парную проверку пропускает — её заполнят
        следующим вводом (проверка сработает на его коммите).
        """
        if self._m3_suppress:
            return
        t = self._m3_ranges
        row, col = item.row(), item.column()

        def cell(r: int, c: int) -> float | None:
            return self._m3_parse_cell(t.item(r, c)) \
                if 0 <= r < t.rowCount() else None

        v = self._m3_parse_cell(item)
        ok = v is not None and v > 0
        if ok:
            if col == 1:
                c0 = cell(row, 0)
                nxt = cell(row + 1, 0)
                if c0 is not None and v <= c0:
                    ok = False
                elif nxt is not None and v > nxt:
                    ok = False
            elif col == 0:
                c1 = cell(row, 1)
                prv = cell(row - 1, 1) if row > 0 else None
                if c1 is not None and v >= c1:
                    ok = False
                elif prv is not None and v < prv:
                    ok = False
        if ok:
            return
        self._m3_suppress = True
        if self._m3_edit_backup is not None \
                and self._m3_edit_backup[:2] == (row, col):
            item.setText(self._m3_edit_backup[2])
        else:
            item.setText('')
        self._m3_suppress = False
        QMessageBox.warning(
            self, _M3_TITLE,
            'Значение должно быть положительным числом.\n'
            '«Конец» — строго больше «Начала» своей строки\n'
            'и не больше «Начала» следующей строки.')

    def _m3_ranges_add_row(self) -> None:
        """Двойной клик по пустому месту: новая строка внизу.

        Первому столбцу — «Конец, МГц» предыдущей последней строки
        (для первой строки — пусто); курсор сразу в «Конец, МГц»
        новой строки.
        """
        t = self._m3_ranges
        r = t.rowCount()
        self._m3_suppress = True
        t.insertRow(r)
        start = ''
        if r > 0:
            end_it = t.item(r - 1, 1)
            start = end_it.text() if end_it is not None else ''
        it0 = QTableWidgetItem(start)
        it0.setTextAlignment(_CENTER)
        t.setItem(r, 0, it0)
        for c in (1, 2):
            it = QTableWidgetItem('')
            it.setTextAlignment(_CENTER)
            t.setItem(r, c, it)
        self._m3_suppress = False

        # Первая строка — сразу в «Начало, МГц»; в остальных —
        # в «Конец, МГц», куда перенесено значение предыдущей строки
        col = 0 if r == 0 else 1
        t.setCurrentCell(r, col)
        t.editItem(t.item(r, col))

    def _m3_delete_ranges(self) -> None:
        """Delete в таблице диапазонов: удалить выделенные строки."""
        t = self._m3_ranges
        rows = sorted({i.row() for i in t.selectedIndexes()}, reverse=True)
        if not rows:
            return
        if QMessageBox.question(
                self, 'Удаление строк',
                f'Удалить выделенные строки ({len(rows)})?') \
                is not QMessageBox.StandardButton.Yes:
            return
        self._m3_suppress = True
        for r in rows:
            t.removeRow(r)
        self._m3_suppress = False

    # --- Критерий и график --------------------------------------------------

    def _m3_criterion_changed(self, *_args) -> None:
        """Спинбокс критерия: перерисовать график и применить фильтр."""
        self._results_refresh()
        self._m3_apply_filter()

    def _m3_res_freqs(self) -> list[float]:
        """Частоты (МГц) из столбца 0 таблицы результатов сканирования."""
        t = self._m3_results
        out = []
        for r in range(t.rowCount()):
            v = self._m3_parse_cell(t.item(r, 0))
            if v is not None:
                out.append(v)
        return out

    def _m3_res_double_clicked(self, row: int, col: int) -> None:
        """Двойной клик по строке: перестроить анализатор на частоту.

        Приоритет — фактическая частота из UserRole столбца 0 (её пишет
        скан: в таблице отображается номинал, переход идёт на пик);
        при отсутствии UserRole — разбор текста (загруженные из файла
        строки). Вне сканирования (_m3_seq) и прогона (_m3_snd_seq).
        """
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        it = self._m3_results.item(row, 0)
        f = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
        if f is None:
            f = self._m3_parse_cell(it)
        if f is not None:
            self._send_cmd(f'set_cf:{f * 1e6:.0f}')

    def _m3_fill_results(self, rows: list[tuple]) -> None:
        """Залить таблицу результатов строками (МГц, несущая, ∆).

        Частота — через _m1_fmt_mhz (формат таблицы метода 1);
        несущая — :.2f и дельта — :g.
        """
        t = self._m3_results
        t.setRowCount(0)
        for r, (f, carr, delta) in enumerate(rows):
            t.insertRow(r)
            for c, txt in enumerate((
                    self._m1_fmt_mhz(f), f'{carr:.2f}', f'{delta:g}')):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(_CENTER)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, f)   # полное значение
                t.setItem(r, c, it)

        self._m3_apply_filter()

    def _m3_fill_ranges(self, rows: list[tuple]) -> None:
        """Залить таблицу диапазонов из METHOD3['ranges_search'].

        rows — список кортежей из трёх float: (начало, конец, шаг).
        Глушитель обязателен: itemChanged заливки триггерит
        _m3_ranges_item_changed, а валидатор откатит значения
        (сравнение «Начало k+1 < Конец k» по ходу заливки ложно).
        """
        t = self._m3_ranges
        self._m3_suppress = True
        t.setRowCount(0)
        for r, (start, end, step) in enumerate(rows):
            t.insertRow(r)
            for c, v in enumerate((start, end, step)):
                it = QTableWidgetItem(f'{v:g}')
                it.setTextAlignment(_CENTER)
                t.setItem(r, c, it)
        self._m3_suppress = False

    # --- Результаты сканирования: файлы -----------------------------------

    @staticmethod
    def _m3_read_results_file(path: str) -> list[tuple] | None:
        """Файл результатов сканирования: три числа в строке через TAB.

        Первая строка может быть текстовой (заголовок) — игнорируется;
        в остальных ровно три числовых значения через '\t'
        (частота, несущая, дельта). Нечисловая строка после первой или
        иное число полей — отказ без частичной загрузки. Кодировка:
        utf-8, при сбое — cp1251. Возврат None — брак/отмена.
        """
        try:
            try:
                with open(path, encoding='utf-8') as f:
                    lines = f.read().splitlines()
            except UnicodeDecodeError:
                with open(path, encoding='cp1251') as f:
                    lines = f.read().splitlines()
        except OSError as exc:
            QMessageBox.warning(None, 'Загрузка файла',
                                f'Файл не читается:\n{exc}')
            return None

        def parse3(ln: str) -> tuple | None:
            parts = ln.split('\t')
            if len(parts) != 3:
                return None
            vals = []
            for p in parts:
                try:
                    v = float(p.strip().replace(',', '.'))
                except ValueError:
                    return None
                if not math.isfinite(v):
                    return None
                vals.append(v)
            return tuple(vals)

        def num_or_none(p: str) -> float | None:
            try:
                return float(p.strip().replace(',', '.'))
            except ValueError:
                return None

        rows = []
        for i, ln in enumerate(lines):
            txt = ln.strip()
            if not txt:
                continue
            r = parse3(txt)
            if r is None:
                # Строка-заголовок: ни одно из полей не число
                if i == 0 and all(
                        num_or_none(p) is None for p in txt.split('\t')):
                    continue
                QMessageBox.warning(
                    None, 'Загрузка файла',
                    f'Строка {i + 1}: ожидались три числовых значения, '
                    f'разделённые табуляцией.\n'
                    f'Содержимое строки: {txt!r}\n'
                    f'Загрузка прервана.')
                return None
            rows.append(r)
        return rows

    def _m3_read_freq_file(self, path: str) -> list[float] | None:
        """Файл списка частот: одно число в строке (МГц).

        Первая строка может быть текстовой (заголовок) — игнорируется;
        в остальных ровно одно числовое значение. Нечисловая строка
        после первой — отказ без частичной загрузки. Кодировка:
        utf-8, при сбое — cp1251. Возврат None — брак/отмена.
        """
        try:
            try:
                with open(path, encoding='utf-8') as f:
                    lines = f.read().splitlines()
            except UnicodeDecodeError:
                with open(path, encoding='cp1251') as f:
                    lines = f.read().splitlines()
        except OSError as exc:
            QMessageBox.warning(None, 'Загрузка файла',
                                f'Файл не читается:\n{exc}')
            return None
        rows = []
        for i, ln in enumerate(lines):
            txt = ln.strip()
            if not txt:
                continue
            try:
                v = float(txt.replace(',', '.'))
            except ValueError:
                if i == 0:
                    continue   # строка-заголовок
                QMessageBox.warning(
                    None, 'Загрузка файла',
                    f'Строка {i + 1}: ожидалось одно числовое значение.\n'
                    f'Содержимое строки: {txt!r}\nЗагрузка прервана.')
                return None
            if math.isfinite(v) and v > 0:
                rows.append(v)
            else:
                QMessageBox.warning(
                    None, 'Загрузка файла',
                    f'Строка {i + 1}: значение должно быть '
                    f'положительным числом.\n'
                    f'Содержимое строки: {txt!r}\nЗагрузка прервана.')
                return None
        return rows

    def _m3_res_open_clicked(self) -> None:
        """Открыть файл результатов: три числа в строке через TAB."""
        if self._m3_seq is not None:
            return   # во время сканирования таблицу не трогаем
        path, _ = QFileDialog.getOpenFileName(
            self, 'Загрузка результатов', self.work_dir(),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        rows = self._m3_read_results_file(path)
        if rows is None:
            return
        self._m3_fill_results(rows)
        self._results_refresh()
        self._results_expand()

    def _m3_res_save_clicked(self) -> None:
        """Сохранить таблицу результатов: три столбца через TAB.

        Формат идентичен файлу открытия: частота, несущая, дельта —
        по одному значению в строке, разделитель '\t'.'
        частота — полное значение из UserRole;
        несущая — с точностью до второго знака; дельта — :g.
        """
        t = self._m3_results
        if self._m3_seq is not None:
            return   # во время сканирования таблицу не трогаем
        if t.rowCount() == 0:
            QMessageBox.information(self, 'Сохранение результатов',
                                    'Таблица пуста — сохранять нечего.')
            return
        path, _ = QFileDialog.getSaveFileName(
            self, 'Сохранение результатов',
            os.path.join(self.work_dir(), 'Результаты поиска'),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        if not path.lower().endswith('.txt'):
            path += '.txt'
        lines = []
        for r in range(t.rowCount()):
            cells = []
            for c in range(3):
                it = t.item(r, c)
                if it is None or not it.text().strip():
                    cells.append('')
                elif c == 0:
                    v_full = it.data(Qt.ItemDataRole.UserRole)
                    cells.append(str(v_full) if v_full is not None
                                 else it.text())
                else:
                    v = self._m3_parse_cell(it)
                    if v is None:
                        cells.append('')
                    elif c == 1:
                        cells.append(f'{v:.2f}')   # несущая — 2 знака
                    else:
                        cells.append(f'{v:g}')     # дельта — как есть
            lines.append('\t'.join(cells))
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')
        except OSError as exc:
            QMessageBox.warning(self, 'Сохранение результатов',
                                f'Файл не записан:\n{exc}')

    def _m3_res_clear_clicked(self) -> None:
        """Очистить таблицу результатов с подтверждением."""
        t = self._m3_results
        if self._m3_seq is not None:
            return
        if t.rowCount() == 0:
            return
        if QMessageBox.question(
                self, 'Очистка таблицы',
                'Очистить таблицу с результатами сканирования?') \
                is not QMessageBox.StandardButton.Yes:
            return
        t.setRowCount(0)
        self._results_refresh()

    # --- Скан: автомат на сигналах worker (по образцу метода 1) --------------

    def _m3_scan_ranges(self) -> list[tuple[float, float, float]]:
        """Заполненные строки таблицы диапазонов: (начало, конец, шаг), МГц."""
        t = self._m3_ranges
        out = []
        for r in range(t.rowCount()):
            s = self._m3_parse_cell(t.item(r, 0))
            e = self._m3_parse_cell(t.item(r, 1))
            st = self._m3_parse_cell(t.item(r, 2))
            if s is not None and e is not None and st is not None and st > 0:
                out.append((s, e, st))
        return out

    def _m3_markers_off(self) -> None:
        """Выключить оба маркера перед сканом.

        Скан маркерами не пользуется, прежние состояния и позиции не
        запоминаются: после финиша маркеры остаются выключенными, даже
        если до старта были включены. Активный маркер гасится последним
        — штатный обработчик успевает корректно снять его из активных,
        прежде чем не станет активных вовсе.
        """
        order = [n for n in (1, 2) if n != self._marker_active]
        if self._marker_active is not None:
            order.append(self._marker_active)
        for num in order:
            if self._marker_btns[num].isChecked():
                self._on_m_btn_clicked(num, False)

    def _m3_scan_start_clicked(self) -> None:
        """Начать сканирование: проверки → автомат на сигналах worker.

        Проверки: анализатор подключён; генератор ВЧ подключён и его
        выход включён; таблица диапазонов полна, а её частоты внутри
        10 МГц…8 ГГц (пределы SG8). Затем: включение НЧ-генерации
        (если сигнал ещё не звучал — исходное
        состояние запоминается и восстанавливается по завершении),
        очистка таблицы результатов, выключение маркеров, замок UI и старт.
        Снимок диапазонов берётся на старте — правки таблицы в ходе
        скана на текущий прогон не влияют.
        """
        if self._m3_seq is not None:
            return
        if self._trace_worker is None:
            QMessageBox.information(
                self, _M3_TITLE, 'Анализатор не подключён.')
            return
        if self._rfgen is None:
            QMessageBox.information(
                self, _M3_TITLE, 'Генератор ВЧ не подключён.')
            return
        if not self._rfgen_out_on:
            QMessageBox.information(
                self, _M3_TITLE, 'Выход генератора ВЧ выключен.')
            return
        ranges = self._m3_scan_ranges()
        if not ranges or len(ranges) != self._m3_ranges.rowCount():
            QMessageBox.information(
                self, _M3_TITLE,
                'Таблица диапазонов пуста или содержит неполные строки.')
            return
        for s, e, _st in ranges:
            if s * 1e6 < SG8.FREQ_MIN_HZ or e * 1e6 > SG8.FREQ_MAX_HZ:
                QMessageBox.information(
                    self, _M3_TITLE,
                    f'Диапазон {self._m1_fmt_mhz(s)}…'
                    f'{self._m1_fmt_mhz(e)} МГц вне пределов генератора '
                    f'(10 МГц…8 ГГц).')
                return

        w = self.sec_method_3.widgets

        # Вид накопления: резолв ДО включения НЧ и очистки таблицы —
        # при браке (или отмене в подтверждении) ничего не меняем
        kind_text = w['m3_trace_mode'].currentText()
        kind_code = ADD_TRACE_MODE.get(kind_text)
        if kind_code is None:
            QMessageBox.warning(
                self, _M3_TITLE,
                f'Неизвестный режим накопления «{kind_text}» — '
                'сканирование не запущено.')
            return

        if not self._m3_confirm(ranges):
            return

        # Полосы «Линии» включаются на время скана: setChecked(True)
        # триггерит _m3_update_sin_regions — во время скана полосы
        # сразу начнут следовать за пиком накопленной трассы
        w['check_line_sin'].setChecked(True)

        # НЧ-генерация: звучавший до скана сигнал не глушим по завершении
        self._m3_singen_restore = self._singen_playing
        if not self._singen_playing:
            # Кнопка «Вкл» — нажимная: состояние ставим программно
            # (clicked при setChecked не срабатывает), обработчик — явно
            self.but_sound_on.setChecked(True)
            self.on_singen_output_changed(True)
            if not self._singen_playing:
                self._m3_singen_restore = False
                return   # сообщение о сбое уже показано обработчиком

        self._m3_results.setRowCount(0)
        self._m3_markers_off()

        self._acc_entries()[1]['kind'] = None
        if self._acc_mode(1) != TRACE_ON:
            self.trc_1_on.setCurrentText(TRACE_ON)
        self._acc_reset(1)
        # До первого пакета кривая не должна показывать старые данные
        entry = self._acc_entries()[1]
        if entry['curve'] is not None:
            entry['curve'].setData([], [])
        self.trc_1_on.setCurrentText(TRACE_HOLD)

        self._m3_seq_stop = False
        self._m3_seq = {'ranges': ranges, 'ri': 0,
                        'freq_mhz': None,    # заданная частота точки, МГц
                        'f_nom_mhz': None,
                        'freq_hz': None,
                        'peak_hz': None,     # центр после поискового пинга
                        'phase': 'idle', 'watchdog': None,
                        'n': int(w['m3_traces_count'].value()),
                        'got': 0,           # счётчик кадров пакета
                        'freqs': None,      # сетка текущей точки, Гц
                        'points': 0,
                        'anlz_hz': None,
                        'kind': kind_code}    # КОД ('max'/'min'/...), не текст
        seq = self._m3_seq
        self._m3_seq_lock_ui(True)
        self._set_analyzer_controls_enabled(False)
        # Мышь над графиком — под замок: пан/зум посреди скана послали бы
        # set_cf/set_span поверх перестройки последовательности
        self.plotWidget.setMouseEnabled(x=False)
        if getattr(self, 'but_analyzer_conn', None) is not None:
            self.but_analyzer_conn.setEnabled(False)
        self._ensure_unpaused()

        # Синхронизация комбобокса Трассы 1: текст метода 3 может
        # отличаться от текстов trc_1_acc — ищем элемент с тем же КОДОМ
        for i in range(self.trc_1_acc.count()):
            if ADD_TRACE_MODE.get(self.trc_1_acc.itemText(i)) == kind_code:
                if self.trc_1_acc.currentText() != self.trc_1_acc.itemText(i):
                    self.trc_1_acc.setCurrentText(self.trc_1_acc.itemText(i))
                break

        self._trace_worker.state_ready.connect(self._m3_on_frame)
        self._trace_worker.sweeps_done.connect(self._m3_on_sweeps_done)
        # Первая точка — поиск широким спаном: на высоких частотах
        # ошибка генератора может вывести сигнал за рабочий спан
        span0 = self._freq_text_to_hz(self.label_span)
        if span0 is not None and span0 < _M3_PING_SPAN_HZ:
            seq['span_restore_hz'] = span0
            self._send_cmd(f'set_span:{_M3_PING_SPAN_HZ:.0f}')
        else:
            seq['span_restore_hz'] = None
        QTimer.singleShot(0, self._m3_next_frequency)

    def _m3_scan_stop_clicked(self) -> None:
        """Стоп: прервать скан, выключить НЧ, восстановить настройки."""
        if self._m3_seq is not None:
            self._m3_seq_stop = True
            self._m3_finish()

    def _m3_next_frequency(self) -> None:
        """Очередная точка: генератор — по номинальной сетке, анализатор —
        по цепочке фактических пиков.

        Генератор: очередная номинальная частота (предыдущий номинал +
        шаг диапазона; для первой точки — начало диапазона). Центр
        анализатора: прошлый ФАКТИЧЕСКИЙ пик + шаг — окно сдвигается
        на шаг от того места, где сигнал реально стоял, поэтому при
        дрейфе частоты сигнал не уходит за пределы спана (ТЗ). Для
        первой точки скана анализатор встаёт на номинал начала.
        """
        seq = self._m3_seq
        if seq is None:
            return
        if self._m3_seq_stop:
            self._m3_finish()
            return
        if seq.get('freq_mhz') is None:
            seq['freq_mhz'] = seq['ranges'][seq['ri']][0]
        seq['f_nom_mhz'] = seq['freq_mhz']
        seq['freq_hz'] = seq['freq_mhz'] * 1e6
        step_hz = seq['ranges'][seq['ri']][2] * 1e6
        prev_peak = seq.get('peak_hz')   # фактический центр прошлой точки
        seq['anlz_hz'] = (prev_peak + step_hz) if prev_peak is not None \
            else seq['freq_hz']
        seq['peak_hz'] = None
        seq['ping_tries'] = 0
        first = seq['points'] == 0
        seq['phase'] = 'first_wait' if first else 'tune'
        try:
            self._rfgen.set_freq_hz(max(SG8.FREQ_MIN_HZ,
                                        min(SG8.FREQ_MAX_HZ, seq['freq_hz'])))
        except Exception as e:
            print(f'[M3] частота генератора: {e}')
        self._send_cmd(f'set_cf:{seq["anlz_hz"]:.0f}')
        if first:
            QTimer.singleShot(_M3_FIRST_WAIT_MS,
                              lambda: self._m3_first_ping(seq))
        self._m3_start_watchdog()

    @staticmethod
    def _m3_center_confirmed(state, target_hz: float) -> bool:
        """Кадр подтверждает перестройку: центр ≈ target (как в методе 1).

        center приходит из воркера в МГц; при его отсутствии — середина
        сетки трассы. Допуск — максимум 1 Гц и миллионная доля span.
        """
        center = state.center * 1e6 if state.center is not None \
            else (state.freqs[0] + state.freqs[-1]) / 2
        span = abs(state.freqs[-1] - state.freqs[0])
        tol = max(1.0, span * 1e-6)
        return abs(center - target_hz) <= tol

    def _m3_on_frame(self, state) -> None:
        """Полные кадры ведут фазы точки (quick-кадры мимо).

        Развёртку ведёт сам автомат: в Single прибор сам не разворачивает,
        поэтому каждый шаг выдержки — явная развёртка (sweep_batch:1);
        пассивное ожидание кадров в Single приводило к deadlock: кадр
        с подтверждённым центром оказывался последним до отправки
        sweep_batch, и фаза висела до watchdog. Исключение — первая
        точка до переключения в Single: скан стартует в Continuous,
        там кадры приходят естественным потоком, без драйва.

        first_wait: фиксированная пауза 5 с (перестройка анализатора
        и прогрев на широком спане) — кадры автомат не ведут.
        first_read: поисковый пинг первой точки по широкому спану
        (Continuous). Кадр с подтверждённым центром и данными в трассе:
        пик → в центр анализатора, развёртка переводится в Single —
        и остаётся в нём до конца скана. Мусорный кадр или кадр без
        данных — ждём следующий из Continuous; лимит _M3_PING_MAX_TRIES
        попыток, затем стоп.
        tune: кадр с подтверждённым центром (генератор и анализатор на
        номинале; неполное подтверждение — повторная развёртка) →
        выдержка с драйвом. ping_settle: кадр № _M3_SETTLE_FRAMES —
        поисковый пинг: пик → в центр анализатора. Мусорный кадр или пик
        у края (_M3_PING_EDGE_FRAC ширины окна) — повторная развёртка;
        лимит _M3_PING_MAX_TRIES, затем стоп (нет данных) либо пик у края
        принимается: лучше неидеальный центр, чем остановка скана.
        acc_tune: подтверждение центра на пике (с драйвом при отказе)
        → возврат рабочего спана первой точки → выдержка с драйвом.
        acc_settle: _M3_SETTLE_FRAMES чистых кадров → Трасса 1 из Hold
        в On (смена текста триггерит сброс буфера накопления), пакет
        из N развёрток, kind накопления ставится из seq['kind'] явным
        присваиванием после смены режима — переключение Hold↔On глушит kind,
        сигнал от trc_1_acc при совпадении текстов не срабатывает,
        счёт k/Kв спинбоксе. sweep/read: каждый полный
        кадр — точка в накопление штатной Трассы 1; read добирает
        последний кадр пакета, точка завершается ровно на N накоплениях.
        """
        seq = self._m3_seq
        if seq is None:
            return
        if not state.freqs or not state.levels:
            return   # quick_state или пустой кадр — для фаз не годится
        if self._m3_seq_stop:
            self._m3_finish()
            return
        levels = self._m3_clean_levels(state.levels)

        if seq['phase'] == 'first_wait':
            return   # фиксированная пауза — кадры автомат не ведут

        if seq['phase'] == 'first_read':
            if not self._m3_center_confirmed(state, seq['anlz_hz']):
                seq['ping_tries'] = seq.get('ping_tries', 0) + 1
                if seq['ping_tries'] > _M3_PING_MAX_TRIES:
                    QMessageBox.warning(
                        self, _M3_TITLE,
                        'Анализатор не перестроился на начальную '
                        'частоту — сканирование остановлено.')
                    self._m3_finish()
                    return
                return   # Continuous сам даст следующий кадр
            seq['ping_tries'] = 0
            if not np.isfinite(levels).any():
                seq['ping_tries'] = seq.get('ping_tries', 0) + 1
                if seq['ping_tries'] > _M3_PING_MAX_TRIES:
                    QMessageBox.warning(
                        self, _M3_TITLE,
                        'Трасса не содержит данных — '
                        'сканирование остановлено.')
                    self._m3_finish()
                    return
                return
            i = int(np.nanargmax(levels))
            seq['peak_hz'] = float(state.freqs[i])
            self._send_cmd(f'set_cf:{seq["peak_hz"]:.0f}')
            self._m3_set_single()
            seq['phase'] = 'acc_tune'
            return

        if seq['phase'] == 'tune':
            if not self._m3_center_confirmed(state, seq['anlz_hz']):
                self._trace_worker.send_command('sweep_batch:1')
                return
            seq['phase'] = 'ping_settle'
            seq['settle'] = 0
            self._trace_worker.send_command('sweep_batch:1')
            return

        if seq['phase'] == 'ping_settle':
            peak = None
            if np.isfinite(levels).any():
                i = int(np.nanargmax(levels))
                peak = float(state.freqs[i])
                f0, f1 = state.freqs[0], state.freqs[-1]
                margin = (f1 - f0) * _M3_PING_EDGE_FRAC
                good = (f0 + margin) <= peak <= (f1 - margin)
            else:
                good = False
            if not good:
                seq['ping_tries'] = seq.get('ping_tries', 0) + 1
                if seq['ping_tries'] > _M3_PING_MAX_TRIES:
                    if peak is None:
                        QMessageBox.warning(
                            self, _M3_TITLE,
                            'Трасса не содержит данных — '
                            'сканирование остановлено.')
                        self._m3_finish()
                        return
                    # Пик так и остался у края — принимаем его: лучше
                    # неидеальный центр, чем остановка скана
                else:
                    self._trace_worker.send_command('sweep_batch:1')
                    return
            seq['peak_hz'] = peak
            self._send_cmd(f'set_cf:{seq["peak_hz"]:.0f}')
            seq['phase'] = 'acc_tune'
            return

        if seq['phase'] == 'acc_tune':
            if not self._m3_center_confirmed(state, seq['peak_hz']):
                self._trace_worker.send_command('sweep_batch:1')
                return
            # Первый центрированный пик: широкий спан отработал —
            # вернуть рабочий; центр остаётся на пике
            restore = seq.pop('span_restore_hz', None)
            if restore is not None:
                self._send_cmd(f'set_span:{restore:.0f}')
            seq['phase'] = 'acc_settle'
            seq['settle'] = 0
            seq['ping_tries'] = 0   # счёт пинга не должен добивать выдержку
            self._trace_worker.send_command('sweep_batch:1')
            return

        if seq['phase'] == 'acc_settle':
            if not np.isfinite(levels).any():
                seq['ping_tries'] = seq.get('ping_tries', 0) + 1
                if seq['ping_tries'] > _M3_PING_MAX_TRIES:
                    QMessageBox.warning(
                        self, _M3_TITLE,
                        'Трасса не содержит данных — '
                        'сканирование остановлено.')
                    self._m3_finish()
                    return
                self._trace_worker.send_command('sweep_batch:1')
                return
            seq['ping_tries'] = 0
            seq['settle'] += 1
            if seq['settle'] < _M3_SETTLE_FRAMES:
                self._trace_worker.send_command('sweep_batch:1')
                return
            # Выдержка окончена: Трасса 1 из Hold — в On (смена текста
            # триггерит сброс буфера), пакет из ровно N развёрток;
            # счёт кадров ведёт автомат (seq['got'])
            if self._acc_mode(1) != TRACE_ON:
                self.trc_1_on.setCurrentText(TRACE_ON)
            else:
                self._acc_reset(1)
            # kind — ПОСЛЕ смены режима: переключение Hold↔On сбрасывает
            # буфер и глушит kind; явная установка последней строкой
            # гарантирует вид накопления независимо от поведения
            # обработчиков смены режима и от текста в trc_1_acc
            self._acc_entries()[1]['kind'] = seq['kind']
            self._m3_acc_prog.start(seq['n'])
            seq['got'] = 0
            seq['freqs'] = state.freqs
            seq['phase'] = 'sweep'
            self._trace_worker.send_command(f'sweep_batch:{seq["n"]}')
            return

        if seq['phase'] == 'sweep':
            seq['freqs'] = state.freqs
            seq['got'] += 1
            self._m3_acc_prog.step()
            if seq['got'] >= seq['n']:
                self._m3_point_finish(seq)
            return

        if seq['phase'] == 'read':
            if seq['got'] < seq['n']:
                seq['freqs'] = state.freqs
                seq['got'] += 1
                self._m3_acc_prog.step()
                if seq['got'] < seq['n']:
                    return
            self._m3_point_finish(seq)

    def _m3_first_ping(self, seq) -> None:
        """Первая точка: пауза истекла — развёртка для поискового пинга.

        seq передаётся замыканием: если за паузу скан остановили и
        запустили заново, старый таймер увидит чужой seq и уйдёт мимо.
        """
        if seq is None or seq is not self._m3_seq:
            return
        seq['phase'] = 'first_read'

    def _m3_on_sweeps_done(self) -> None:
        """Пакет развёрток отработал: накопление → чтение.

        Фазы ping_sweep/ping_read упразднены: поисковый пинг — это
        кадр № _M3_SETTLE_FRAMES ping_settle, отдельного пакета для него
        больше нет.
        """
        seq = self._m3_seq
        if seq is None:
            return
        if seq['phase'] == 'sweep':
            seq['phase'] = 'read'

    def _m3_start_watchdog(self) -> None:
        """Таймер сбоя на всю точку: перестройка + пинг + N накоплений."""
        seq = self._m3_seq
        old = seq.get('watchdog')
        if old is not None:
            old.stop()
            old.deleteLater()
        sec = self._m3_sweeptime_sec() or 0.1
        extra = _M3_FIRST_WAIT_MS if seq['points'] == 0 else 0
        timeout_ms = max(10_000, int((seq['n'] + 3) * sec * 1000 * 3)
                         + 5_000 + extra)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(timeout_ms)
        timer.timeout.connect(self._m3_watchdog_fired)
        seq['watchdog'] = timer
        timer.start()

    def _m3_sweeptime_sec(self) -> float | None:
        """Время развёртки из метки ('10 мс', '1.5 с') в секундах."""
        mult = {'с': 1.0, 'мс': 1e-3, 'мкс': 1e-6, 'нс': 1e-9}
        parts = self.label_sweeptime.text().strip().split()
        if len(parts) != 2 or parts[1] not in mult:
            return None
        try:
            val = float(parts[0].replace(',', '.'))
        except ValueError:
            return None
        return val * mult[parts[1]]

    def _m3_watchdog_fired(self) -> None:
        seq = self._m3_seq
        if seq is None:
            return
        parts = [f'Фаза: {seq["phase"]}']
        if seq.get('anlz_hz') is not None:
            parts.append(
                f'цель ЦА: {self._m1_fmt_mhz(seq["anlz_hz"] / 1e6)} МГц')
        if seq.get('freq_hz') is not None:
            parts.append(
                f'генератор: {self._m1_fmt_mhz(seq["freq_hz"] / 1e6)} МГц')
        if seq.get('peak_hz') is not None:
            parts.append(
                f'пик пинга: {self._m1_fmt_mhz(seq["peak_hz"] / 1e6)} МГц')
        QMessageBox.warning(
            self, _M3_TITLE,
            'Сканирование не завершилось (таймаут).\n'
            + ', '.join(parts) + '.')
        self._m3_finish()

    def _m3_point_finish(self, seq: dict) -> None:
        """Точка готова: пик по буферу Трассы 1, строка, следующая F.

        Порядок строгий: фаза → 'next' (барьер от повторного входа
        попутных кадров пакета), чтение пика из накопления Трассы 1,
        и только затем накопление замораживается (Hold — смена текста
        триггерит сброс буфера). Если буфер пуст — NaN-заглушка: строка
        всё равно пишется с нулевым уровнем, скан не встаёт.
        """
        seq['phase'] = 'next'
        entry = self._acc_entries()[1]
        tr = entry['arr'] if entry['arr'] is not None \
            else np.full(len(seq['freqs']), np.nan)

        if np.isfinite(tr).any():
            i = int(np.nanargmax(tr))
            carr = float(tr[i])
        else:
            # Сигнал заведомо выше шума; страховка, чтобы скан не встал
            i = int(np.argmax(np.nan_to_num(tr, nan=-np.inf)))
            carr = 0.0
        f_peak_hz = float(seq['freqs'][i])
        seq['points'] += 1

        # TODO: рассчитать максимальную дельту

        self._m3_append_result_row(seq['f_nom_mhz'], carr, f_peak_hz / 1e6)

        # TODO: построить вокруг каждой линии маркера вертикальную
        # полупрозрачную область шириной от Fмаркера - 1.6*rbw
        # до Fмаркера + 1.6*rbw.

        # Пакет отработал — заморозить накопление: кадры между точками
        # и на перестройках в трассу не попадают (кривая остаётся
        # на экране до первого пакета следующей точки)
        if self._acc_mode(1) != TRACE_HOLD:
            self.trc_1_on.setCurrentText(TRACE_HOLD)

        start, end, step = seq['ranges'][seq['ri']]
        # Следующая номинальная частота — от НОМИНАЛА текущей точки,
        # а не от фактического пика: генератор идёт по сетке
        # «начало + k×шаг», дробные пики не должны его уводить
        nxt = seq['f_nom_mhz'] + step
        if nxt > end + 1e-9:
            seq['ri'] += 1
            if seq['ri'] >= len(seq['ranges']):
                self._m3_finish(done=True)
                return
            nxt = seq['ranges'][seq['ri']][0]
        seq['freq_mhz'] = nxt
        QTimer.singleShot(0, self._m3_next_frequency)

    def _m3_append_result_row(self, f_nom_mhz: float, carr: float,
                              f_actual_mhz: float) -> None:
        """Добавить строку результатов:
        номинал, уровень по объединённой трассе (kind из seq['kind']).

        UserRole столбца 0 — фактическая частота пика (МГц): двойной
        клик по строке уводит анализатор на фактическую частоту.
        После добавления — пересчёт видимости и перерисовка графика.
        """
        t = self._m3_results
        r = t.rowCount()
        t.insertRow(r)
        for c, txt in enumerate((self._m1_fmt_mhz(f_nom_mhz),
                                 f'{carr:.2f}', '0')):
            it = QTableWidgetItem(txt)
            it.setTextAlignment(_CENTER)
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if c == 0:
                it.setData(Qt.ItemDataRole.UserRole, f_actual_mhz)
            t.setItem(r, c, it)
        self._m3_apply_filter()
        self._results_refresh()

    def _m3_finish(self, done: bool = False) -> None:
        """Завершение скана (край диапазонов, «Стоп» или таймаут): зачистка.

        Отключаются сигналы worker, снимается замок UI, развёртка
        безусловно возвращается в Continuous (если стоп пришёл ещё до
        первого пинга, Single не включался — повторная команда безвредна),
        НЧ-генерация выключается — но только если скан включил её сам;
        звучавший до скана сигнал не трогается. Трасса 1 остаётся в Hold
        с кривой последней точки на экране. Маркеры не возвращаются:
        скан их выключил на старте и не запоминал — после финиша они
        остаются выключенными даже если до старта были включены.
        """
        seq, self._m3_seq = self._m3_seq, None
        self._m3_seq_stop = False
        if seq is None:
            return
        wd = seq.get('watchdog')
        if wd is not None:
            wd.stop()
            wd.deleteLater()
        worker = self._trace_worker
        if worker is not None:
            for sig, slot in ((worker.sweeps_done, self._m3_on_sweeps_done),
                              (worker.state_ready, self._m3_on_frame)):
                try:
                    sig.disconnect(slot)
                except TypeError:
                    pass
        self._m3_seq_lock_ui(False)
        self._m3_acc_prog.finish()
        self._set_analyzer_controls_enabled(True)

        # Трасса 1 — заморозить: после скана накопление не продолжается,
        # кривая остаётся на экране (рабочая трасса скана)
        if self._acc_mode(1) != TRACE_HOLD:
            self.trc_1_on.setCurrentText(TRACE_HOLD)

        self.plotWidget.setMouseEnabled(x=True)
        if getattr(self, 'but_analyzer_conn', None) is not None:
            self.but_analyzer_conn.setEnabled(True)

        # Развёртка — всегда Continuous,
        # без возврата трасса остаётся замёршей на последнем кадре
        self._send_cmd('sweep_mode:cont')
        self._set_checked(self.radio_count, True)
        self._set_checked(self.radio_single, False)
        self._update_sweep_init()

        # Широкий спан первой точки не успел вернуться — вернуть
        restore = seq.get('span_restore_hz')
        if restore is not None:
            self._send_cmd(f'set_span:{restore:.0f}')

        # НЧ-генерация: выключить только то, что включил скан
        if not getattr(self, '_m3_singen_restore', False) \
                and self._singen_playing:
            self.but_sound_on.setChecked(False)
            self.on_singen_output_changed(False)
        self._m3_singen_restore = False

        self._results_refresh()
        if done:
            QMessageBox.information(
                self, _M3_TITLE,
                f'Сканирование завершено: обработано точек — '
                f'{seq["points"]}.')

    def _m3_seq_lock_ui(self, locked: bool) -> None:
        """Замок секции на время скана: таблица результатов и настройки.

        Секция маркеров глушится целиком (_set_markers_locked) —
        маркеры на время скана выключены (_m3_markers_off), включать
        их посреди скана нельзя: автомат на них не рассчитан.
        Программные _move_marker_to замок не проверяют — их вызовов
        в скане больше нет.
        Комбобоксы Трассы 1 тоже под замком: она — рабочая трасса
        скана, пользовательская смена режима (Off) или типа накопления
        посреди точки уронила бы сбор данных. Программные setCurrentText
        от автомата не блокируются — setEnabled на сигналы не влияет.
        """
        w = self.sec_method_3.widgets
        for key in ('m3_scan_start', 'm3_res_open', 'm3_res_save',
                    'm3_res_clear', 'm3_to_meas', 'm3_criterion',
                    'm3_traces_count', 'm3_trace_mode',
                    'm3_filter_criterion', 'm3_merge_wide'):
            w[key].setEnabled(not locked)
        for combo in (getattr(self, 'trc_1_on', None),
                      getattr(self, 'trc_1_acc', None)):
            if combo is not None:
                combo.setEnabled(not locked)
        # Отключение приборов посреди скана убило бы генерацию —
        # кнопки отключения генераторов ВЧ и НЧ под замком
        for btn in (getattr(self, 'but_rfgen_conn', None),
                    getattr(self, 'but_singen_conn', None)):
            if btn is not None:
                btn.setEnabled(not locked)
        self._set_markers_locked(locked)

    def _m3_clean_levels(self, levels) -> np.ndarray:
        """Уровни кадра: служебные значения прибора → NaN.

        FSVA в момент перестройки отдаёт в трассе значения вида
        9.91E37 («данных нет») — они перебивали и поиск пика (мусорная
        точка у края обзора уводила маркер 2 на границу окна), и
        максимум накопления (в таблицу попадало 9.0e36). Всё, что выше
        _M3_TRACE_LIMIT по модулю, бракуется: реальные уровни не бывают
        больше сотен дБм/В.
        """
        arr = np.asarray(levels, dtype=float)
        return np.where(np.isfinite(arr) & (np.abs(arr) < _M3_TRACE_LIMIT),
                        arr, np.nan)

    def _m3_to_meas_clicked(self) -> None:
        """«В измерения»: частота выделенной строки результатов —
        новым носителем в список.

        Нет выделения — сообщение; частота уже в списке — сообщение
        об ошибке, дубликат не создаётся. Добавленный носитель
        выделяется — таблица сразу показывает его результаты.
        """
        if self._m3_snd_seq is not None:
            return
        rows = sorted({i.row() for i in self._m3_results.selectedIndexes()})
        if len(rows) != 1:
            QMessageBox.information(
                self, _M3_TITLE,
                'Выделите одну строку в результатах сканирования.')
            return
        freq = self._m3_parse_cell(self._m3_results.item(rows[0], 0))
        if freq is None:
            return
        if freq in self._m3_carriers:
            QMessageBox.warning(
                self, _M3_TITLE,
                f'Частота {self._m1_fmt_mhz(freq)} МГц '
                'уже есть в списке.')
            return
        self._m3_carriers.append(freq)
        self._m3_carrier_data[freq] = [[None, None]
                                       for _ in self._m3_sounds]
        lst_item = QListWidgetItem(self._m1_fmt_mhz(freq))
        lst_item.setData(Qt.ItemDataRole.UserRole, freq)
        self._m3_sounds_list.addItem(lst_item)
        self._m3_sounds_list.setCurrentRow(self._m3_sounds_list.count() - 1)

    def _m3_snd_play_clicked(self) -> None:
        """Запуск измерения по списку — заглушка."""

    def _m3_snd_save_freq_clicked(self) -> None:
        """«Сохранить частоту» — заглушка."""

    def _m3_snd_save_all_clicked(self) -> None:
        """«Сохранить все» — заглушка."""

    # --- Список частот (кнопки над списком) ---------------------------------

    def _m3_snd_open_clicked(self) -> None:
        """Открыть txt со списком частот: заменить или дополнить список.

        Если в списке уже есть частоты — диалог: «Заменить», «Добавить»
        или «Отмена». Замена стирает носители и их данные измерений;
        добавление вливает только новые частоты — дубликаты и файла,
        и списка пропускаются. После замены активен первый носитель,
        после добавления — первый из добавленных.
        """
        path, _ = QFileDialog.getOpenFileName(
            self, 'Загрузка списка', self.work_dir(),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        freqs = self._m3_read_freq_file(path)
        if freqs is None:
            return
        if not freqs:
            QMessageBox.information(
                self, 'Загрузка списка',
                'В файле нет частот — список не изменён.')
            return

        replace = True
        if self._m3_carriers:
            box = QMessageBox(self)
            box.setWindowTitle('Загрузка списка')
            box.setText('В списке уже есть частоты. Заменить их '
                        'частотами из файла или добавить к имеющимся?')
            b_replace = box.addButton(
                'Заменить', QMessageBox.ButtonRole.YesRole)
            b_add = box.addButton(
                'Добавить', QMessageBox.ButtonRole.NoRole)
            box.addButton('Отмена', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is b_add:
                replace = False
            elif box.clickedButton() is not b_replace:
                return   # «Отмена»: список не трогаем

        self._m3_suppress = True
        first_new_row = None
        added: list[float] = []
        skipped: list[float] = []
        if replace:
            self._m3_sounds_list.clear()
            self._m3_carriers = []
            self._m3_carrier_data = {}
        for f in freqs:
            if f in self._m3_carriers:
                if f not in skipped:
                    skipped.append(f)
                continue
            self._m3_carriers.append(f)
            self._m3_carrier_data[f] = [[None, None]
                                        for _ in self._m3_sounds]
            lst_item = QListWidgetItem(self._m1_fmt_mhz(f))
            lst_item.setData(Qt.ItemDataRole.UserRole, f)
            self._m3_sounds_list.addItem(lst_item)
            added.append(f)
            if first_new_row is None:
                first_new_row = self._m3_sounds_list.count() - 1
        self._m3_suppress = False

        if replace:
            if self._m3_carriers:
                self._m3_sounds_list.setCurrentRow(0)
            else:
                self._m3_active_carrier = None
                self._m3_fill_sounds_table(None)
        elif first_new_row is not None:
            self._m3_sounds_list.setCurrentRow(first_new_row)

        if skipped:
            # Столбик частот — в порядке следования в файле,
            # без повторов (в файле могут быть дублей и по две)
            lines = '\n'.join(f'  {self._m1_fmt_mhz(f)}' for f in skipped)
            head = ('Пропущены частоты, уже имеющиеся в списке:\n'
                    if self._m3_carriers else
                    'В файле нет частот:\n')
            QMessageBox.information(
                self, 'Загрузка списка',
                f'Новых частот добавлено: {len(added)}\n\n' + head + lines)
        elif not added:
            QMessageBox.information(
                self, 'Загрузка списка',
                'В файле нет новых частот — все уже есть в списке.')
        else:
            QMessageBox.information(
                self, 'Загрузка списка',
                f'Новых частот добавлено: {len(added)}')

    def _m3_snd_save_clicked(self) -> None:
        """Сохранить список частот в txt: по одному на строку.

        Частота — точное значение из UserRole элемента (полная точность,
        без округления _m1_fmt_mhz); при отсутствии UserRole — текст
        элемента (элементы, созданные старым кодом без UserRole).
        Формат совпадает с _m3_read_freq_file — сохранённый список
        загружается без потерь.
        """
        if self._m3_sounds_list.count() == 0:
            QMessageBox.information(self, 'Сохранение списка',
                                    'Список пуст — сохранять нечего.')
            return
        path, _ = QFileDialog.getSaveFileName(
            self, 'Сохранение списка',
            os.path.join(self.work_dir(), 'Список частот'),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        if not path.lower().endswith('.txt'):
            path += '.txt'
        lines = []
        for i in range(self._m3_sounds_list.count()):
            it = self._m3_sounds_list.item(i)
            v_full = it.data(Qt.ItemDataRole.UserRole)
            lines.append(str(v_full) if v_full is not None else it.text())
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')
        except OSError as exc:
            QMessageBox.warning(self, 'Сохранение списка',
                                f'Файл не записан:\n{exc}')

    def _m3_snd_clear_clicked(self) -> None:
        """Очистить список носителей и удалить все результаты."""
        if not self._m3_carriers:
            return
        if QMessageBox.question(
                self, 'Очистка списка',
                'Очистить список частот и удалить все результаты '
                'измерений?') is not QMessageBox.StandardButton.Yes:
            return
        self._m3_suppress = True
        self._m3_sounds_list.clear()
        self._m3_suppress = False
        self._m3_carriers = []
        self._m3_carrier_data = {}
        self._m3_active_carrier = None
        self._m3_fill_sounds_table(None)

    # --- Таблица звуков ------------------------------------------------------

    def _m3_sounds_item_changed(self, item) -> None:
        """Правка ячейки измерений: записать в данные активного носителя.

        Столбец 0 нередактируем (шаблон METHOD3). Без активного
        носителя править нечего — ячейки и так пустые.
        """
        if self._m3_suppress or self._m3_active_carrier is None:
            return
        row, col = item.row(), item.column()
        if col == 0 or row >= len(self._m3_sounds):
            return
        self._m3_carrier_data[self._m3_active_carrier][row][col - 1] = \
            self._m3_parse_cell(item)

    def _m3_sounds_selection_changed(self) -> None:
        """Выделенная строка звуков → частота в tb_freq_sin.

        Вне прогона, запущенного кнопкой «Запуск» (замок _m3_snd_seq).
        """
        if getattr(self, '_m3_snd_seq', None) is not None:
            return
        t = self._m3_sounds_table
        row = t.currentRow()
        if row < 0:
            return
        v = self._m3_parse_cell(t.item(row, 0))
        if v is not None:
            self.tb_freq_sin.setValue(v)

    def _m3_fill_sounds_table(self, carrier: float | None) -> None:
        """Залить таблицу звуков активного носителя (или пустую).

        Столбец 0 — шаблон METHOD3, нередактируемый: частота звука
        едина для всех носителей. Столбцы 1–2 — данные носителя;
        без носителя — пустые.
        """
        st = self._m3_sounds_table
        self._m3_suppress = True
        st.setRowCount(0)
        rows = (self._m3_carrier_data.get(carrier)
                if carrier is not None else None)
        for r, f in enumerate(self._m3_sounds):
            st.insertRow(r)
            it = QTableWidgetItem(self._m1_fmt_mhz(f))
            it.setTextAlignment(_CENTER)
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            st.setItem(r, 0, it)
            for c in (1, 2):
                v = rows[r][c - 1] if rows is not None else None
                e = QTableWidgetItem('' if v is None else str(v))
                e.setTextAlignment(_CENTER)
                st.setItem(r, c, e)
        self._m3_suppress = False

    def _m3_list_selection_changed(self) -> None:
        """Выделение строки списка: показать данные её носителя.

        Вне прогона «Запуск» (замок _m3_snd_seq). Пустое выделение
        (после очистки) — таблица показывает строки-звуки без значений.
        """
        if self._m3_snd_seq is not None:
            return
        row = self._m3_sounds_list.currentRow()
        if 0 <= row < len(self._m3_carriers):
            self._m3_active_carrier = self._m3_carriers[row]
        else:
            self._m3_active_carrier = None
        self._m3_fill_sounds_table(self._m3_active_carrier)

    def _m3_confirm(self, ranges) -> bool:
        """Подтверждение и сводка настроек сканирования (как в методе 1)."""
        w = self.sec_method_3.widgets
        span_hz = self._freq_text_to_hz(self.label_span)
        span_str = self._format_freq(span_hz) if span_hz is not None else '—'
        text = (
            f'Начальная частота:\t{self._m1_fmt_mhz(ranges[0][0])} МГц\n'
            f'Конечная частота:\t{self._m1_fmt_mhz(ranges[-1][1])} МГц\n'
            f'RBW:\t{self._rbw_str or "—"}\n'
            f'Span:\t{span_str}\n'
            f'Рабочая папка:\t{self.work_dir()}\n'
            f'Режим накопления:\t{w["m3_trace_mode"].currentText() or "—"}\n'
            f'Количество накоплений:\t{int(w["m3_traces_count"].value())}\n'
            f'Аттенюатор:\t{self.label_atten.text().strip() or "—"} дБ\n'
            f'Предусилитель:\t{self.combo_preamp.currentText() or "—"}\n'
            f'Калибровка:\t{self.transducer.currentText().strip() or "—"}\n'
            '\n\nПриступить?')
        return QMessageBox.question(
            self, _M3_TITLE, text) is QMessageBox.StandardButton.Yes

    def _m3_set_single(self) -> None:
        """Перевести развёртку в Single — перед накоплением первой точки.

        Единой командой: иначе INIT;*OPC? в Continuous возвращается
        мгновенно и синхронизации нет (как в методе 1). С этого места
        и до конца скана прибор остаётся в Single — фазы tune/acc_tune
        опираются на явные sweep_batch.
        """
        self._send_cmd('sweep_mode:single')
        self._set_checked(self.radio_single, True)
        self._set_checked(self.radio_count, False)
        self._update_sweep_init()

    def _m3_update_sin_regions(self) -> None:
        """Полосы «Линии»: два вертикальных зелёных прямоугольника вокруг
        Fцентр ± tb_freq_sin, полуширина 2 × RBW (по ТЗ).

        CF берётся как центр видимого окна (кэш _current_x_min/max,
        совпадает с меткой CF), RBW — из кэша _rbw_hz (Гц). Нехватка
        данных (галочка снята, окно не приходило, RBW ещё не опрошен)
        — полосы скрыты. Полосы шире окна прибора обрезаются ViewBox
        молча — pyqtgraph делает это сам.
        """
        if not self.sec_method_3.widgets['check_line_sin'].isChecked():
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        if not self._m3_sin_regions:
            # Ленивое создание: до сборки графика addItem роняет
            brush = pg.mkBrush(0, 200, 0, 60)   # полупрозрачный зелёный
            for _ in range(2):
                reg = pg.LinearRegionItem(
                    orientation='vertical', movable=False,
                    brush=brush, hoverBrush=brush)
                self.plotWidget.addItem(reg)
                self._m3_sin_regions.append(reg)

        # Центр полос: во время скана — пик накопленной трассы 1,
        # вне скана — центр видимого окна (как раньше)
        cf_hz = None
        if self._current_x_min is not None and self._current_x_max is not None:
            cf_hz = (self._current_x_min + self._current_x_max) / 2
        rbw_hz = getattr(self, '_rbw_hz', None)

        tb = getattr(self, 'tb_freq_sin', None)
        if tb is None:
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        fs_hz = tb.value()   # спинбокс НЧ-генерации — в Гц

        center_hz = cf_hz
        if self._m3_seq is not None:
            entry = self._acc_entries()[1]
            arr = entry.get('arr')
            freqs = self._m3_seq.get('freqs')
            if arr is not None and freqs is not None:
                clean = self._m3_clean_levels(arr)
                if np.isfinite(clean).any():
                    center_hz = float(
                        freqs[int(np.nanargmax(clean))])
        if center_hz is None or rbw_hz is None:
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        half = 2 * rbw_hz
        bands = ((center_hz - fs_hz - half, center_hz - fs_hz + half),
                 (center_hz + fs_hz - half, center_hz + fs_hz + half))
        for reg, (lo, hi) in zip(self._m3_sin_regions, bands):
            reg.setRegion((lo, hi))
            reg.show()
