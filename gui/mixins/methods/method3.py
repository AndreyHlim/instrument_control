"""Миксин: секция «Метод измерений 3» — настройки GUI и работа
с элементами секции.

Сборка содержимого секции: таблица диапазонов (валидация границ,
добавление строки двойным кликом по пустому месту, удаление по
Delete с подтверждением, проверка полноты строк при уходе фокуса
и сворачивании секции — с предложением заполнить или удалить),
таблица результатов сканирования (только чтение; двойной клик —
перестройка анализатора), блок «Результаты измерений» (список
частот + таблица звуков: выделение строки ставит частоту в
tb_freq_sin). Фильтр по критерию скрывает в таблице результатов
строки со значением ∆ ниже критерия; «Объединять широкие»
(активна только с фильтром) в каждом непрерывном блоке видимых
строк оставляет строку с максимальным ∆. Оба фильтра меняют
только видимость строк — график результатов не меняется.

Соседние модули:
gui.mixins.methods.method3_scan — автомат сканирования;
gui.mixins.methods.method3_meas — измерения по списку носителей;
gui.mixins.results.method3 — графики (полосы «Линии», кривые).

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

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog,
                             QHBoxLayout, QHeaderView, QListWidget,
                             QListWidgetItem, QMessageBox, QPushButton,
                             QSizePolicy, QStyledItemDelegate, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from constants import TRACE_HOLD, TRACE_ON
from function import resource_path
from gui.controls.acc_progress import AccProgress
from gui.controls.controls import FreqLineEdit
from gui.styles import M1_ROW_H, M2_HDR_H, Style
from gui.waterfall_history import WaterfallHistory

_CENTER = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter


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


class M3SndFreqDelegate(QStyledItemDelegate):
    """Редактор строки списка носителей — FreqLineEdit.

    Один коммит-путь: freq_accepted редактора (Enter или клавиша-
    суффикс М/к/Г) → сигнал commit_requested(editor, Гц) → миксин
    пишет модель и закрывает редактор сам. Esc и фокус-аут без числа —
    cancel_requested(editor): строка-заготовка убирается. Стандартный
    commitData делегата не используется: он отправил бы в модель сырой
    текст редактора без UserRole и формата _m1_fmt_mhz.
    """

    commit_requested = pyqtSignal(object, float)   # (editor, Гц)
    cancel_requested = pyqtSignal(object)          # editor

    def createEditor(self, parent, option, index):
        ed = FreqLineEdit('', parent)
        ed.setStyleSheet(Style.TEXT_BOX)
        ed.freq_accepted.connect(
            lambda hz, ed=ed: self.commit_requested.emit(ed, hz))
        return ed

    def setEditorData(self, editor, index) -> None:
        pass   # строка-заготовка пустая — редактор открывается пустым

    def updateEditorGeometry(self, editor, option, index) -> None:
        editor.setGeometry(option.rect)

    def eventFilter(self, obj, event) -> bool:
        if not isinstance(obj, FreqLineEdit):
            return super().eventFilter(obj, event)
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.cancel_requested.emit(obj)
                return True
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                # Tab — как фокус-аут: иначе стандартный путь утащит
                # сырой текст редактора в модель
                self._m3_done_or_cancel(obj)
                return True
            # Enter и клавиши-суффиксы — редактору: FreqLineEdit сам
            # коммитит через freq_accepted
            return False
        if event.type() == QEvent.Type.FocusOut:
            self._m3_done_or_cancel(obj)
            return True
        return super().eventFilter(obj, event)

    def _m3_done_or_cancel(self, editor: FreqLineEdit) -> None:
        """Фокус-аут/Tab: коммит числа или отмена строки-заготовки.

        isModified — правилось без Enter: коммитим с единицей поля
        (у пустой заготовки это МГц). Без modified: пусто — отмена;
        текст есть — коммит уже в пути (Enter/суффикс: clearFocus в
        _commit срабатывает до emit) — здесь только гасим стандартный путь.
        """
        text = editor.text().strip()
        if editor.isModified():
            try:
                hz = float(text.replace(',', '.')) * editor.enter_factor
            except ValueError:
                hz = None
            if hz is not None and hz > 0:
                self.commit_requested.emit(editor, hz)
            else:
                self.cancel_requested.emit(editor)
            return
        if not text:
            self.cancel_requested.emit(editor)


class Method3GuiMixin:
    """Миксин: секция «Метод измерений 3» — GUI и элементы секции."""

    _NUM = 3          # номер метода
    _PREFIX = 'm3'    # префикс ключей виджетов секции

    # --- Хелперы ---------------------------------------------------

    def _msec(self):
        """Секция этого метода на окне."""
        return getattr(self.win, f'sec_method_{self._NUM}')

    def _mw(self, key: str):
        """Виджет секции по короткому имени ('scan_start', 'snd_play')."""
        return self._msec().widgets[f'{self._PREFIX}_{key}']

    def _mk(self, key: str) -> str:
        """Полное имя ключа виджета ('snd_select' → 'm3_snd_select')."""
        return f'{self._PREFIX}_{key}'

    def _mtitle(self) -> str:
        from gui.mixins.methods.settings import NAMES_METHODS
        return NAMES_METHODS.get(f'name_{self._NUM}',
                                 f'Метод измерений {self._NUM}')

    def _m3_snd_table_h(self, rows: int | None = None) -> int:
        """Высота таблицы результатов и списка частот.

        rows — число строк; None — под все строки метода (метод 3:
        строк заведомо немного). Метод 4 переопределяет на семь строк:
        диапазонов может быть много — остальное прокручивается.
        """
        n = len(self._m3_sounds) if rows is None else rows
        return max(64, M2_HDR_H + n * M1_ROW_H + 2)

    def _m3_snd_fmt(self, f_hz: float) -> str:
        """Текст частоты звука в столбце 0 таблицы звуков."""
        return self._m1_fmt_mhz(f_hz)

    def _mcfg_init(self) -> None:
        """Конфиг метода: словарь настроек и шаблон звуков.
        Метод 4 переопределяет целиком."""
        from gui.mixins.methods.settings import METHOD3
        self._mcfg = METHOD3
        self._m3_sounds = [float(v) for v in METHOD3.get('sounds', [])]
        self._m3_snd_dir = METHOD3.get('folder_name', '')
        self._delta_mode = 'span'   # читает _m3_point_delta скана

    def _m3_sections(self) -> tuple:
        from gui.controls.methods.method_3 import (SECTION_M3_BOTTOM,
                                                   SECTION_M3_MID,
                                                   SECTION_M3_SND)
        return SECTION_M3_MID, SECTION_M3_BOTTOM, SECTION_M3_SND

    def settings_method(self) -> None:
        """Сборка содержимого секции: таблицы, список, привязки.
        Схемы и классы таблиц — из свойств секции."""
        self._m3_loaded = False
        self._m3_suppress = False
        self._m3_edit_backup: tuple[int, int, str] | None = None
        self._m3_seq: dict | None = None
        self._m3_snd_seq: dict | None = None
        self._m3_carriers: list[float] = []
        self._m3_carrier_data: dict[float, list] = {}
        self._m3_active_carrier: float | None = None
        self._m3_check_busy = False
        self._m3_snd_pending: QListWidgetItem | None = None
        self._m3_sin_regions: list = []
        self._wf_hist = WaterfallHistory()   # история водопада этого метода

        self._m3_ranges = M3RangesTable(0, 3)
        self._setup_m3_ranges()
        self._msec().add_row_layout('', self._m3_ranges)

        self._msec().add_inputs(self._m3_sections()[0])

        self._m3_results = QTableWidget(0, 3)
        self._setup_m3_results()
        m3_row = self._msec().content_layout.rowCount()
        self._msec().add_row_layout('', self._m3_results)
        self._m3_results.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._msec().content_layout.setRowStretch(m3_row, 1)

        self._msec().add_inputs(self._m3_sections()[1])
        self._msec().add_row_layout('', self._m3_build_sounds_row())
        self._msec().add_inputs(self._m3_sections()[2])

        self._m3_wire_controls()
        self._m3_seq_stop = False
        self._m3_acc_prog = AccProgress(self._msec().widgets[
            self._mk('traces_count')])
        self._msec().content_widget.setSizePolicy(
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
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return True

        if self._m3_check_busy:
            return True   # проверка уже идёт — вложенный вызов не мешает
        t = self._m3_ranges
        for r in range(t.rowCount()):
            missing = [c for c in range(3)
                       if self._m3_parse_cell(t.item(r, c)) is None]
            if not missing:
                continue
            self._m3_check_busy = True
            box = QMessageBox(self.win)
            box.setWindowTitle(self._mtitle())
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
        if self._msec().widgets[self._mk('filter_criterion')].isChecked():
            crit = float(self._mw('criterion').value())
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
        w = self._msec().widgets
        if not checked:
            w[self._mk('merge_wide')].setChecked(False)
        w[self._mk('merge_wide')].setEnabled(checked)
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
        t.setMinimumHeight(50)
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
        if not self._msec().widgets[self._mk('merge_wide')].isChecked():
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
        """Таблица звуков: заголовки из self._mcfg, нумерация отключена,
        редактирование по двойному клику во всех столбцах."""
        t = self._m3_sounds_table
        t.setHorizontalHeaderLabels(list(self._mcfg.get(
            'header_table_result', ['1', '2', '3'])))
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
        self._m3_sounds_table.cellDoubleClicked.connect(
            self._m3_sounds_double_clicked)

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
        for icon, tip, slot, name in (
            ('gui/icons/open_file.png', 'Открыть список частот',
             self._m3_snd_open_clicked, '_m3_snd_btn_open'),
            ('gui/icons/save_file.png', 'Сохранить список частот',
             self._m3_snd_save_clicked, '_m3_snd_btn_save'),
            ('gui/icons/clear.png', 'Очистить список частот',
             self._m3_snd_clear_clicked, '_m3_snd_btn_clear'),
            ('gui/icons/add.png', 'Добавить частоту в список',
             self._m3_snd_add_clicked, '_m3_snd_btn_add'),
        ):
            b = QPushButton()
            b.setStyleSheet(Style.BUT_SQUARE)
            b.setIcon(QIcon(resource_path(icon)))
            b.setToolTip(tip)
            b.clicked.connect(slot)
            setattr(self, name, b)
            btns.addWidget(b)
        lv.addLayout(btns)
        self._m3_sounds_list = M3SoundsList()
        self._m3_sounds_list.setStyleSheet(Style.LIST_BOX)
        self._m3_sounds_list.setFixedWidth(97)
        self._m3_snd_delegate = M3SndFreqDelegate(self._m3_sounds_list)
        self._m3_sounds_list.setItemDelegate(self._m3_snd_delegate)
        self._m3_snd_delegate.commit_requested.connect(
            self._m3_snd_commit_pending)
        self._m3_snd_delegate.cancel_requested.connect(
            self._m3_snd_cancel_pending)
        # Закрытие редактора мимо наших сигналов — зачистка заготовки
        self._m3_snd_delegate.closeEditor.connect(
            self._m3_snd_list_editor_closed)
        self._m3_sounds_list.itemSelectionChanged.connect(
            self._m3_list_selection_changed)
        self._m3_sounds_list.delete_requested.connect(
            self._m3_snd_delete_requested)
        self._m3_sounds_list.itemDoubleClicked.connect(
            self._m3_snd_list_double_clicked)
        lv.addWidget(self._m3_sounds_list)
        self._m3_sounds_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(2)
        btns2 = QHBoxLayout()
        btns2.setContentsMargins(0, 0, 0, 0)
        btns2.setSpacing(3)
        for name, text, tip, slot in (
            ('_m3_snd_btn_save_freq', 'Сохранить частоту',
             'Сохранить частоту выделенной строки',
             self._m3_snd_save_freq_clicked),
            ('_m3_snd_btn_save_all', 'Сохранить все',
             'Сохранить частоты всех строк',
             self._m3_snd_save_all_clicked),
        ):
            b = QPushButton(text)
            b.setStyleSheet(Style.H_20)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            setattr(self, name, b)
            btns2.addWidget(b)
        btns2.addStretch(1)
        rv.addLayout(btns2)
        self._m3_sounds_table = QTableWidget(0, 3)
        self._setup_m3_sounds()
        rv.addWidget(self._m3_sounds_table)

        row.addWidget(left, 0)
        row.addWidget(right, 1)
        return container

    # --- Привязки и загрузка данных ---------------------------------------

    def _m3_wire_controls(self) -> None:
        """Подсказки и обработчики контролов секции.

        Ключи — короткие с _mk(): метод выполняется и у наследников
        (метод 4), литеральные 'm3_…' там не существуют. check_line_sin
        — общий ключ секции (без префикса) — обрабатывается отдельно.
        """
        w = self._msec().widgets
        w['check_line_sin'].setToolTip(
            'Показать полосы боковых частот на графике')
        for key, tip in (
            ('criterion', 'Критерий поиска, dB (линия на графике)'),
            ('traces_count', 'Количество накапливаемых трасс'),
            ('trace_mode', 'Правило объединения трасс'),
            ('scan_start', 'Начать сканирование'),
            ('scan_stop', 'Остановить сканирование'),
            ('res_open', 'Загрузить частоты из файла'),
            ('res_save', 'Сохранить частоты в файл'),
            ('res_clear', 'Очистить таблицу результатов сканирования'),
            ('to_meas', 'Перенести результаты в измерения'),
            ('filter_criterion', 'Показывать только сигналы выше критерия'),
            ('merge_wide', 'Объединять соседние широкие сигналы'),
            ('snd_s_acc', 'Вид накопления пакета «звук включён» (S)'),
            ('snd_s_count', 'Развёрток в пакете «звук включён» (S)'),
            ('snd_n_acc', 'Вид накопления пакета «звук выключен» (N)'),
            ('snd_n_count', 'Развёрток в пакете «звук выключен» (N)'),
            ('snd_play', 'Запуск измерения по списку'),
            ('snd_select', 'Измерять только выделенные в списке частоты'),
        ):
            w[self._mk(key)].setToolTip(tip)
        w[self._mk('snd_s_acc')].setCurrentText('Максимум')
        w[self._mk('snd_n_acc')].setCurrentText('Средний')
        self._m3_snd_btn_play = w[self._mk('snd_play')]
        w[self._mk('snd_play')].clicked.connect(self._m3_snd_play_clicked)
        self._mw('criterion').valueChanged.connect(self._m3_criterion_changed)
        w[self._mk('scan_start')].clicked.connect(
            self._m3_scan_start_clicked)
        w[self._mk('scan_stop')].clicked.connect(
            self._m3_scan_stop_clicked)
        w[self._mk('res_open')].clicked.connect(self._m3_res_open_clicked)
        w[self._mk('res_save')].clicked.connect(self._m3_res_save_clicked)
        w[self._mk('res_clear')].clicked.connect(self._m3_res_clear_clicked)
        w[self._mk('to_meas')].clicked.connect(self._m3_to_meas_clicked)
        # «Объединять широкие» доступна только при включённом фильтре
        w[self._mk('merge_wide')].setEnabled(False)
        w[self._mk('filter_criterion')].toggled.connect(
            self._m3_filter_toggled)
        w[self._mk('merge_wide')].toggled.connect(self._m3_apply_filter)
        # Диапазоны и звуки — при первом раскрытии секции
        self._msec().header_button.toggled.connect(
            self._m3_section_toggled)
        # Полосы «Линии»: чекбокс и звуковая частота управляют видимостью.
        # tb_freq_sin создаётся после settings_panels — привязку откладываем
        w['check_line_sin'].toggled.connect(self._m3_update_sin_regions)
        tb = getattr(self, 'tb_freq_sin', None)
        if tb is not None:
            tb.valueChanged.connect(self._m3_update_sin_regions)
        else:
            self.win._m3_sin_wire_pending = True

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
            self._msec().header_button.setChecked(True)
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
        sec = self._msec()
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
        """Первое раскрытие: шаблон строк по self._mcfg, список пуст.

        Список носителей наполняется только кнопкой «В измерения»
        (или файлом, или кнопкой "Добавить");
        таблица показывает строки-звуки без значений — пользователь видит
        структуру будущего измерения. Данные настроек считаются верными —
        проверок при заливке нет.
        """
        if self._m3_loaded:
            return
        self._m3_loaded = True
        self._m3_fill_ranges(self._mcfg.get('ranges_search', []))
        self._m3_carriers = []
        self._m3_carrier_data = {}
        self._m3_active_carrier = None
        self._m3_suppress = True
        self._m3_sounds_list.clear()
        self._m3_suppress = False
        self._m3_fill_sounds_table(None)
        self._m3_sounds_table.setFixedHeight(self._m3_snd_table_h())
        self._m3_sounds_list.setFixedHeight(self._m3_snd_table_h())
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
            self.win, self._mtitle(),
            'Значение должно быть положительным числом.\n'
            '«Конец» — строго больше «Начала» своей строки\n'
            'и не больше «Начала» следующей строки.')

    def _m3_ranges_add_row(self) -> None:
        """Двойной клик по пустому месту: новая строка внизу.

        Первому столбцу — «Конец, МГц» предыдущей последней строки
        (для первой строки — пусто); курсор сразу в «Конец, МГц»
        новой строки.
        """
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return   # во время скана и измерений диапазоны не правятся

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
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return

        t = self._m3_ranges
        rows = sorted({i.row() for i in t.selectedIndexes()}, reverse=True)
        if not rows:
            return
        if QMessageBox.question(
                self.win, 'Удаление строк',
                f'Удалить выделенные строки ({len(rows)})?') \
                is not QMessageBox.StandardButton.Yes:
            return
        self._m3_suppress = True
        for r in rows:
            t.removeRow(r)
        self._m3_suppress = False

    # --- Таблица результатов: взаимодействие и файлы -----------------------

    def _m3_res_double_clicked(self, row: int, col: int) -> None:
        """Двойной клик по строке: перестроить анализатор и генератор ВЧ.

        Анализатор — на фактическую частоту пика из UserRole столбца 0
        (в таблице отображается номинал, UserRole хранит фактический
        пик); при отсутствии UserRole — разбор текста. Генератор ВЧ —
        на номинальную частоту (текст столбца 0): она задавалась ему
        сканом, повторный клик возвращает пару «генератор/анализатор»
        в то же состояние, что было при измерении строки. Вне
        сканирования (_m3_seq) и прогона (_m3_snd_seq).
        """
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        it = self._m3_results.item(row, 0)
        f_nom = self._m3_parse_cell(it) if it is not None else None
        f = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
        if f is None:
            f = f_nom
        if f is not None:
            self._send_cmd(f'set_cf:{f * 1e6:.0f}')
        if f_nom is not None:
            self.on_rfgen_freq_changed(f_nom * 1e6)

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
        """Залить таблицу диапазонов из self._mcfg.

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

    def _m3_res_open_clicked(self) -> None:
        """Открыть файл результатов: три числа в строке через TAB."""
        if self._m3_seq is not None:
            return   # во время сканирования таблицу не трогаем
        path, _ = QFileDialog.getOpenFileName(
            self.win, 'Загрузка результатов', self.work_dir(),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        rows = self._m3_read_results_file(path)
        if rows is None:
            return
        self._m3_fill_results(rows)
        self.waterfall_attach(self)     # очистить именно свою историю
        self.waterfall_clear_data()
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
            QMessageBox.information(self.win, 'Сохранение результатов',
                                    'Таблица пуста — сохранять нечего.')
            return
        path, _ = QFileDialog.getSaveFileName(
            self.win, 'Сохранение результатов',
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
            QMessageBox.warning(self.win, 'Сохранение результатов',
                                f'Файл не записан:\n{exc}')

    def _m3_res_clear_clicked(self) -> None:
        """Очистить таблицу результатов с подтверждением."""
        t = self._m3_results
        if self._m3_seq is not None:
            return
        if t.rowCount() == 0:
            return
        if QMessageBox.question(
                self.win, 'Очистка таблицы',
                'Очистить таблицу с результатами сканирования?') \
                is not QMessageBox.StandardButton.Yes:
            return
        t.setRowCount(0)
        self.waterfall_attach(self)     # очистить именно свою историю
        self.waterfall_clear_data()
        self._results_refresh()

    # --- Взаимодействие с водопадом ----------------------------------------

    def on_waterfall_row_dbl_clicked(self, row: int) -> None:
        """Двойной клик по водопаду: уровни строки — в Трассу 1 (Hold).

        По образцу загрузки снимка (_load_acc_traces): комбобоксы трассы
        1 под глушитель, _acc_clear, TRACE_ON, Hold, штатный
        _load_hold_trace — он создаёт кривую, если трасса ещё не
        включалась. Затем окно X графика — на диапазон строки и пауза
        основной трассы последним шагом (как в _load_screen_state).
        Во время скана и прогона Трасса 1 — рабочая, не трогаем.
        """
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        curve = self.waterfall_row_curve(row)
        if curve is None:
            return   # live-перенос без сетки — показывать нечего
        x_hz, y = curve

        blocked = [w for w in (getattr(self, 'trc_1_on', None),
                               getattr(self, 'trc_1_acc', None)) if w]
        for w in blocked:
            w.blockSignals(True)
        try:
            self._acc_clear(1)
            if getattr(self, 'trc_1_on', None) is not None:
                self.trc_1_on.setCurrentText(TRACE_ON)
            combo = getattr(self, 'trc_1_acc', None)
            if combo is not None:
                combo.setCurrentText(TRACE_HOLD)
            self._load_hold_trace(1, x_hz, y)
        finally:
            for w in blocked:
                w.blockSignals(False)
        self._update_acc_legend()

        # Окно X — на диапазон строки: и вид, и кэш окна прибора —
        # единым методом на ОКНЕ (у контроллера прямые присваивания
        # кэша уходят в тень и не доходят до PlotMixin)
        self.plot_set_x_window(float(x_hz[0]), float(x_hz[-1]))

        # Полосы «Линии»: _acc_clear их спрятал (потеряли опору) —
        # перерисовать ПОСЛЕ обновления окна X и кэша _current_x_min/
        # _current_x_max: видимость полос может проверяться по границам
        # экрана, а до этого кэш ещё со старого окна прибора.
        # Отложенно: _load_hold_trace может наполнять буфер асинхронно —
        # singleShot(0), запланированный позже, отработает после всех
        # ранее запланированных отложенных действий загрузки.
        QTimer.singleShot(0, self._m3_update_sin_regions)

        # Гасим взведённый до паузы дебаунс окна X: его выстрел после
        # _set_paused(True) снял бы паузу и перестроил прибор (set_cf/
        # set_span), затерев показанный Hold-кадр живым. Программная
        # смена окна — не пользовательское действие: прибору двигаться
        # незачем, и pending обязан не дожить до выстрела.
        self._x_debounce.stop()
        self._pending_x_range = None
        self._set_paused(True)
