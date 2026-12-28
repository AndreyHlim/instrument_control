"""Миксин: секция «Метод измерений 3» — измерения по списку носителей.

Блок «Результаты измерений»: список частот (носителей) и таблица
звуков. Список наполняется кнопкой «Перенести в измерения» или
файлом; выделение строки списка показывает данные носителя в таблице
и ставит частоту в tb_freq_sin; двойной клик — перестройка
анализатора. Правки ячеек таблицы звуков пишутся в данные активного
носителя.
"""
import json
import math
import os
import time
from datetime import datetime

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QAbstractItemDelegate, QFileDialog,
                             QListWidgetItem, QMessageBox, QTableWidgetItem)
from pyqtgraph.exporters import ImageExporter

from constants import MARKER_TRACES, TRACE_ACC, TRACE_HOLD, TRACE_OFF, TRACE_ON
from gui.mixins.methods import calibration
from gui.mixins.methods.method3_scan import M3_PING_SPAN_HZ
from gui.styles import Style, plot_export_color

_CENTER = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter

# ------------------------------------------------------------------
# Константы метода 3: измерения по списку носителей
# ------------------------------------------------------------------

_M3_SND_SWEEPS = 10         # развёрток на пакет: усреднение ведёт прибор
_M3_SND_AUD_ON_WAIT_MS = 300  # выдержка после ВКЛЮЧЕНИЯ звука
_M3_SND_STALL_MS = 5000     # watchdog: кадры не приходят дольше — стоп
_M3_SND_CORE_FRAC = 0.30
_M3_SND_SETTLE_MS = 500  # выдержка после set_cf перед контрольной развёрткой
_M3_SND_ACC_RU = {'Максимум': 'max', 'Минимум': 'min', 'Средний': 'aver'}


class Method3MeasMixin:
    """Миксин: секция «Метод измерений 3» — измерения по списку."""

    _NUM = 3          # номер метода
    _PREFIX = 'm3'    # префикс ключей виджетов секции

    # ------------------------------------------------------------------
    # Хелперы
    # ------------------------------------------------------------------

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

    def _m3_snd_trig_arm(self) -> None:
        """Триггер-режим: микрофон жив и триггерная частота не совпадает
        ни с одной звуковой таблицы — иначе собственный тон триггернёт
        прогон (когерентность на совпадающей частоте проходит).
        Методы без триггера переопределяют на безусловное False."""
        trig = getattr(self, '_trig', None)
        check = getattr(self, 'check_acoustic_trig', None)
        self._m3_snd_trig = (trig is not None and trig.alive
                             and check is not None and check.isChecked())
        if self._m3_snd_trig:
            ftrig = trig.freq_hz
            clash = [f'{f:g} Гц' for f in self._m3_sounds
                     if abs(f - ftrig) < 10]
            if clash:
                QMessageBox.warning(
                    self.win, self._mtitle(),
                    f'Триггерная частота {ftrig:g} Гц совпадает со '
                    f'звуковой ({", ".join(clash)}).\n'
                    'Смените триггерную частоту — прогон отменён.')
                self._m3_snd_trig = False

    # ------------------------------------------------------------------
    # Список носителей: редактирование и навигация
    # ------------------------------------------------------------------

    def _m3_snd_delete_requested(self) -> None:
        """Delete в списке частот: удалить выделенные носители и их данные.

        Вне прогона «Запуск» (замок _m3_snd_seq). Удаляются все
        выделенные строки (ExtendedSelection), а не только текущая;
        данные стираются по частоте — ключу словаря, индексы не важны.
        Если среди удалённых был активный носитель, активным становится
        сосед на месте первой удалённой строки (у конца — последний
        оставшийся), иначе активность сохранена.
        """
        if self._m3_snd_seq is not None:
            return
        rows = sorted(
            {i.row() for i in self._m3_sounds_list.selectedIndexes()})
        rows = [r for r in rows if 0 <= r < len(self._m3_carriers)]
        if not rows:
            return
        freqs = [self._m3_carriers[r] for r in rows]
        if len(freqs) == 1:
            text = (f'Удалить частоту {self._m1_fmt_mhz(freqs[0])} МГц '
                    'и результаты её измерений?')
        else:
            text = (f'Удалить выбранные частоты ({len(freqs)} шт.)\n'
                    'и результаты их измерений?')
        if QMessageBox.question(
                self.win, 'Удаление частоты', text) \
                is not QMessageBox.StandardButton.Yes:
            return
        first_row = rows[0]
        for r in reversed(rows):
            freq = self._m3_carriers[r]
            del self._m3_carrier_data[freq]
            self._m3_sounds_list.takeItem(r)
            if self._m3_active_carrier == freq:
                self._m3_active_carrier = None
            del self._m3_carriers[r]
        if not self._m3_carriers:
            self._m3_fill_sounds_table(None)
            return
        new_row = min(first_row, len(self._m3_carriers) - 1)
        self._m3_active_carrier = self._m3_carriers[new_row]
        self._m3_sounds_list.setCurrentRow(new_row)

    def _m3_snd_list_double_clicked(self, item) -> None:
        """Двойной клик по частоте списка: выделить и перестроить.

        Строка становится текущей — таблица звуков показывает данные
        этого носителя, частота уходит в tb_freq_sin. Анализатор
        перестраивается на фактическую частоту из UserRole + 1 (её
        пишет «В измерения» из таблицы результатов; при отсутствии —
        номинал из UserRole). Генератор ВЧ — на номинальную частоту,
        через штатный обработчик rf_freq. Вне сканирования (_m3_seq)
        и прогона измерений (_m3_snd_seq).
        """
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        row = self._m3_sounds_list.row(item)
        if row < 0:
            return
        self._m3_sounds_list.setCurrentRow(row)
        f_nom = item.data(Qt.ItemDataRole.UserRole)
        if f_nom is None:
            f_nom = self._m3_parse_cell(item)
        if f_nom is None:
            return
        f_actual = item.data(Qt.ItemDataRole.UserRole + 1)
        if f_actual is None:
            f_actual = f_nom
        self._send_cmd(f'set_cf:{f_actual * 1e6:.0f}')
        self.on_rfgen_freq_changed(f_nom * 1e6)

    def _m3_to_meas_clicked(self) -> None:
        """«В измерения»: частота выделенной строки результатов —
        новым носителем в список.

        Нет выделения — сообщение; частота уже в списке — сообщение
        об ошибке, дубликат не создаётся. Добавленный носитель
        выделяется — таблица сразу показывает его результаты.
        UserRole элемента — номинальная частота (текст столбца 0);
        UserRole + 1 — фактический пик из UserRole таблицы (двойной
        клик уводит анализатор на фактическую частоту, генератор —
        на номинальную). Для носителей из файла фактической нет —
        обе частоты совпадают.
        """
        if self._m3_snd_seq is not None:
            return
        rows = sorted({i.row() for i in self._m3_results.selectedIndexes()})
        if len(rows) != 1:
            QMessageBox.information(
                self.win, self._mtitle(),
                'Выделите одну строку в результатах сканирования.')
            return
        it = self._m3_results.item(rows[0], 0)
        freq = self._m3_parse_cell(it)
        if freq is None:
            return
        freq = float(round(freq))
        if freq in self._m3_carriers:
            QMessageBox.warning(
                self.win, self._mtitle(),
                f'Частота {self._m1_fmt_mhz(freq)} МГц '
                'уже есть в списке.')
            return
        self._m3_carriers.append(freq)
        self._m3_carrier_data[freq] = [[None, None]
                                       for _ in self._m3_sounds]
        lst_item = QListWidgetItem(self._m1_fmt_mhz(freq))
        lst_item.setData(Qt.ItemDataRole.UserRole, freq)
        f_actual = it.data(Qt.ItemDataRole.UserRole) \
            if it is not None else None
        if f_actual is not None:
            lst_item.setData(Qt.ItemDataRole.UserRole + 1, f_actual)
        self._m3_sounds_list.addItem(lst_item)
        self._m3_sounds_list.setCurrentRow(self._m3_sounds_list.count() - 1)

    @staticmethod
    def _m3_read_freq_file(path: str) -> list[float] | None:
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
            v = round(v)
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

    def _m3_snd_add_clicked(self) -> None:
        """«Добавить»: новая строка списка носителей — сразу в редакторе.

        Вне сканирования (_m3_seq) и прогона (_m3_snd_seq). Редактор —
        FreqLineEdit делегата: Enter или клавиша-суффикс коммитят
        частоту, Esc — отмена. Коммит вписывает в строку UserRole и
        формат _m1_fmt_mhz — как делает «В измерения».
        """
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        if self._m3_snd_pending is not None:
            self._m3_snd_cancel_pending()   # недозакрытая заготовка — убрать
        item = QListWidgetItem('')
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        self._m3_sounds_list.addItem(item)
        self._m3_snd_pending = item
        self._m3_sounds_list.setCurrentItem(item)
        self._m3_sounds_list.editItem(item)

    def _m3_snd_commit_pending(self, editor, hz: float) -> None:
        """Частота новой строки подтверждена — вписать носитель в список.

        hz — герцы от FreqLineEdit; в список и данные — МГц. Дубликат
        в списке — строка убирается и сообщается. После записи строка
        теряет признак редактируемости и выделяется — таблица звуков
        показывает её данные.
        """
        item = getattr(self, '_m3_snd_pending', None)
        if item is None:
            return   # повторный вызов после уже сделанного коммита
        self._m3_snd_pending = None
        f = float(round(hz / 1e6))
        if f in self._m3_carriers:
            if editor is not None:
                self._m3_snd_editor_close(editor)
            row = self._m3_sounds_list.row(item)
            if row >= 0:
                self._m3_sounds_list.takeItem(row)
            QMessageBox.warning(
                self.win, self._mtitle(),
                f'Частота {self._m1_fmt_mhz(f)} МГц уже есть в списке.')
            return
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        item.setText(self._m1_fmt_mhz(f))
        item.setData(Qt.ItemDataRole.UserRole, f)
        self._m3_carriers.append(f)
        self._m3_carrier_data[f] = [[None, None] for _ in self._m3_sounds]
        if editor is not None:
            self._m3_snd_editor_close(editor)
        self._m3_sounds_list.setCurrentItem(item)
        self._m3_sounds_list.setFocus()

    def _m3_snd_cancel_pending(self, editor=None) -> None:
        """Убрать строку-заготовку без частоты: Esc, фокус-аут пустого,
        закрытие редактора мимо коммита."""
        item = getattr(self, '_m3_snd_pending', None)
        if item is None:
            return
        self._m3_snd_pending = None
        if editor is not None:
            self._m3_snd_editor_close(editor)
        row = self._m3_sounds_list.row(item)
        if row >= 0:
            self._m3_sounds_list.takeItem(row)
        self._m3_sounds_list.setFocus()

    def _m3_snd_editor_close(self, editor) -> None:
        """Закрыть редактор строки: Revert — модель уже записана миксином."""
        self._m3_snd_delegate.closeEditor.emit(
            editor, QAbstractItemDelegate.EndEditHint.RevertModelCache)

    def _m3_snd_list_editor_closed(self, editor, hint) -> None:
        """Редактор закрылся штатным путём Qt (мимо наших сигналов):
        строка-заготовка без частоты — убрать. После коммита и отмены
        pending уже пуст — тихий выход."""
        self._m3_snd_cancel_pending()

    # ------------------------------------------------------------------
    # Таблица звуков и список: отображение и правка
    # ------------------------------------------------------------------

    def _m3_fill_sounds_table(self, carrier: float | None) -> None:
        """Залить таблицу звуков активного носителя (или пустую).

        Столбец 0 — нередактируемый: частота звука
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
                txt = '' if v is None or v != v else f'{v:.2f}'
                e = QTableWidgetItem(txt)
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

    def _m3_sounds_item_changed(self, item) -> None:
        """Правка ячейки измерений: записать в данные активного носителя.

        Столбец 0 нередактируем. Без активного
        носителя править нечего — ячейки и так пустые.
        """
        if self._m3_suppress or self._m3_active_carrier is None:
            return
        row, col = item.row(), item.column()
        if col == 0 or row >= len(self._m3_sounds):
            return
        v = self._m3_parse_cell(item)
        if v is not None:
            v = round(v, 2)
        self._m3_carrier_data[self._m3_active_carrier][row][col - 1] = v

    # ------------------------------------------------------------------
    # Файлы списка частот
    # ------------------------------------------------------------------

    def _m3_snd_open_clicked(self) -> None:
        """Открыть txt со списком частот: заменить или дополнить список.

        Если в списке уже есть частоты — диалог: «Заменить», «Добавить»
        или «Отмена». Замена стирает носители и их данные измерений;
        добавление вливает только новые частоты — дубликаты и файла,
        и списка пропускаются. После замены активен первый носитель,
        после добавления — первый из добавленных.
        """
        path, _ = QFileDialog.getOpenFileName(
            self.win, 'Загрузка списка', self.work_dir(),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        freqs = self._m3_read_freq_file(path)
        if freqs is None:
            return
        if not freqs:
            QMessageBox.information(
                self.win, 'Загрузка списка',
                'В файле нет частот — список не изменён.')
            return

        replace = True
        if self._m3_carriers:
            box = QMessageBox(self.win)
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
                self.win, 'Загрузка списка',
                f'Новых частот добавлено: {len(added)}\n\n' + head + lines)
        elif not added:
            QMessageBox.information(
                self.win, 'Загрузка списка',
                'В файле нет новых частот — все уже есть в списке.')
        else:
            QMessageBox.information(
                self.win, 'Загрузка списка',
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
            QMessageBox.information(self.win, 'Сохранение списка',
                                    'Список пуст — сохранять нечего.')
            return
        path, _ = QFileDialog.getSaveFileName(
            self.win, 'Сохранение списка',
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
            QMessageBox.warning(self.win, 'Сохранение списка',
                                f'Файл не записан:\n{exc}')

    def _m3_snd_clear_clicked(self) -> None:
        """Очистить список носителей и удалить все результаты."""
        if not self._m3_carriers:
            return
        if QMessageBox.question(
                self.win, 'Очистка списка',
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

    # ------------------------------------------------------------------
    # Файлы результата измерений
    # ------------------------------------------------------------------

    def _m3_snd_save_freq_clicked(self) -> None:
        """«Сохранить частоту»: файлы по выделенным носителям списка."""
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        rows = sorted(
            {i.row() for i in self._m3_sounds_list.selectedIndexes()})
        rows = [r for r in rows if 0 <= r < len(self._m3_carriers)]
        if not rows:
            QMessageBox.information(
                self.win, 'Сохранение результатов',
                'Выделите частоты в списке сигналов.')
            return
        self._m3_snd_save_results([self._m3_carriers[r] for r in rows])

    def _m3_snd_save_all_clicked(self) -> None:
        """«Сохранить все»: файлы по всем носителям списка."""
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        if not self._m3_carriers:
            QMessageBox.information(
                self.win, 'Сохранение результатов',
                'Список частот пуст — сохранять нечего.')
            return
        self._m3_snd_save_results(list(self._m3_carriers))

    def _m3_snd_save_results(self, freqs: list[float]) -> None:
        """Записать файл результата для каждого носителя из freqs.

        Носители с неполными измерениями (есть строки без обоих
        значений) — файл целиком не пишется; их частоты собираются
        для итогового сообщения вместе с носителями, чья запись
        не удалась по другой причине.
        """
        saved = 0
        skipped: list[float] = []
        for f in freqs:
            if self._m3_snd_write_result(f) is not None:
                saved += 1
            else:
                skipped.append(f)
        if not skipped:
            QMessageBox.information(
                self.win, 'Сохранение результатов',
                f'Сохранено файлов: {saved}.')
            return
        freqs_txt = '\n'.join(
            f'  {self._m1_fmt_mhz(f)}' for f in skipped)
        msg = (f'Сохранены не все файлы: {len(skipped)} из '
               f'{len(freqs)}.\nЧастоты без сохранения:\n{freqs_txt}\n\n'
               'Причина: не по всем звукам есть измерения, '
               'либо файл не записан.')
        QMessageBox.information(self.win, 'Сохранение результатов', msg)

    def _m3_snd_result_ext(self) -> str:
        """Расширение файлов результата: из self._mcfg,
        при отсутствии — '.txt'."""
        ext = self._mcfg.get('extension_result', '.txt')
        return ext if ext.startswith('.') else '.' + ext

    def _m3_snd_write_result(self, f_nom: float) -> str | None:
        """Записать файл результата носителя f_nom. Имя файла или None.

        None — у носителя есть строки без обоих измерений: файл целиком
        не записывается (данные неполны). Формат: шапка прибора (4
        строки), номинальная частота и 0, две строки усиления антенны
        Gant_dB (при сбое — 1), уровень генератора из rf_level, далее
        по строкам таблицы звуков: линейное вычитание шума из сигнала
        с округлением до 0,01 (сигнал не выше шума на значение критерия
        — берётся шум) и коэффициент Kai из Lm_dB (при сбое —
        единицы по числу строк). Десятичный разделитель — запятая.
        """
        data = self._m3_carrier_data.get(f_nom)
        if data is None:
            return None
        # Полные измерения по всем строкам — обязательное условие файла
        if any(on is None or off is None or on != on or off != off
               for on, off in data):
            return None

        try:
            g_prd, g_prm = calibration.Gant_dB(int(round(f_nom)))
        except Exception:
            g_prd, g_prm = '1', '1'
        try:
            Kai = list(calibration.Lm_dB(
                mode=self._mw('snd_type').isChecked()))
        except Exception:
            Kai = [1] * len(self._m3_sounds)

        lines: list[str] = []
        criteria = self._mcfg.get('criteria', 0)
        for r, (on, off) in enumerate(data):
            if on-off > criteria:
                v = round(10.0 * math.log10(
                    10 ** (0.1 * on) - 10 ** (0.1 * off)),
                    2
                )
            else:
                v = off
            lines.append(f'{v}\t{Kai[r]}\n')

        path = os.path.join(
            self.work_dir(), self._m3_snd_dir,
            f'{f_nom:g} MHz' + self._m3_snd_result_ext())
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as file:
                file.write('name\nfirma\nmodel\nser_num\n')
                file.write(f'{f_nom:g}\n\n0\n')
                file.write(g_prd + '\n')
                file.write(g_prm + '\n')
                file.write(f'{self.rf_level.value()}\n\n'.replace('.', ','))
                for res in lines:
                    file.write(res.replace('.', ','))
        except OSError as exc:
            QMessageBox.warning(self.win, 'Сохранение результатов',
                                f'Файл не записан:\n{exc}')
            return None
        return path

    # ------------------------------------------------------------------
    # Снимки экрана (PNG + JSON)
    # ------------------------------------------------------------------

    def _m3_snd_snapshot(self) -> None:
        """Сохранить PNG графика и JSON снимка текущей строки.

        Вызывается в _m3_snd_read_on: трасса 1 в Hold (измерение «вкл»),
        трасса 2 в Hold («выкл») — на графике обе кривые. Оба файла —
        в '_M3_SND_DIR/ScreenShots', имена '<носитель МГц> MHz_<звук Гц>
        Hz.<расширение>' — частоты целыми, оба перезаписываются свежим
        прогоном. Размер PNG фиксированный 1200×800. JSON — полный
        снимок экрана (читается _load_screen_file) плюс поля метода 3.
        Ошибка сохранения не роняет прогон — печатается в консоль,
        измерение продолжается.
        """
        seq = self._m3_snd_seq
        f_nom = int(round(seq['carriers'][seq['ci']]))
        f_snd = int(round(self._m3_sounds[seq['si']]))
        name = self._m3_snd_shot_name(f_nom, f_snd)
        try:
            shots = os.path.join(
                self.work_dir(), self._m3_snd_dir, 'ScreenShots')
            os.makedirs(shots, exist_ok=True)

            # PNG: полотно 'transparent' уходит в файл альфа-каналом —
            # просмотрщик рисует поверх свою подложку. На время экспорта
            # фон полотна — непрозрачный цвет темы, после — прежняя кисть
            brush = self.plotWidget.backgroundBrush()
            self.plotWidget.setBackground(plot_export_color())
            ex = ImageExporter(self.plotWidget.plotItem)
            ex.parameters()['width'] = 1200
            ex.parameters()['height'] = 800
            try:
                ex.export(os.path.join(shots, name + '.png'))
            finally:
                self.plotWidget.setBackground(brush)

            # JSON: полный снимок экрана штатным конвейером экспорта
            # + поля метода 3 (загрузчик их игнорирует, записи — нет)
            row = self._m3_carrier_data[
                seq['carriers'][seq['ci']]][seq['si']]
            rec = self._build_json_payload(self._collect_export_data())
            rec['carrier_mhz'] = f_nom
            rec['sound_hz'] = f_snd
            rec['cf_hz'] = seq.get('cf_hz')
            rec['side'] = seq.get('side')
            rec['level_on_db'] = row[0]
            rec['level_off_db'] = row[1]
            rec['sweeps_s'] = seq.get('s_n', _M3_SND_SWEEPS)
            rec['sweeps_n'] = seq.get('n_n', _M3_SND_SWEEPS)
            rec['kind_s'] = seq.get('s_kind')
            rec['kind_n'] = seq.get('n_kind')
            rec['saved'] = datetime.now().isoformat(timespec='seconds')
            with open(os.path.join(shots, name + '.json'),
                      'w', encoding='utf-8') as f:
                json.dump(rec, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f'[M3SND] snapshot не сохранён: {e}')

    @staticmethod
    def _m3_snd_shot_name(f_nom: float, f_snd: float) -> str:
        """Имя пары файлов снимка: '<носитель МГц> MHz_<звук Гц> Hz'."""
        return f'{int(round(f_nom))} MHz_{int(round(f_snd))} Hz'

    def _m3_sounds_double_clicked(self, row: int, col: int) -> None:
        """Двойной клик по частоте в таблице звуков: снимок — на полотно.

        Загружает JSON-снимок активного носителя и кликнутой строки
        звуков на основное полотно (_load_screen_file: трассы в Hold,
        экран в паузе, прибору команд нет). Снимка нет — сообщение.
        Вне сканирования (_m3_seq) и прогона измерений (_m3_snd_seq).
        """
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        if col != 0 or not 0 <= row < len(self._m3_sounds):
            return
        f_nom = self._m3_active_carrier
        if f_nom is None:
            return
        f_snd = self._m3_sounds[row]
        path = os.path.join(self.work_dir(), self._m3_snd_dir, 'ScreenShots',
                            self._m3_snd_shot_name(f_nom, f_snd) + '.json')
        if os.path.isfile(path):
            self._load_screen_file(path)
        else:
            QMessageBox.information(
                self.win, self._mtitle(),
                f'Снимок {os.path.basename(path)} не найден — '
                'это измерение ещё не выполнялось.')

    # ------------------------------------------------------------------
    # Прогон измерений: запуск
    # ------------------------------------------------------------------

    def _m3_snd_play_clicked(self) -> None:
        """Кнопка «Запуск»: автомат измерений по списку носителей.

        Повторный клик по кнопке останавливает прогон. Для каждого
        носителя: анализатор — на фактическую частоту (UserRole+1, при
        отсутствии — номинал; для частот из файла ещё и спан 100 кГц
        с запасом), поисковый пинг ставит пик несущей в центр; генератор
        ВЧ — на номинал через штатный обработчик rf_freq. Далее по каждой
        строке таблицы звуков: спан анализатора — 5·F, частота звука —
        в tb_freq_sin (герцы), повторная центровка по пику. Сначала
        пакет Трассы 2 (звук выключен): агрегат по настройке N/S полосы 4·RBW —
        в третий столбец; затем пакет Трассы 1 (звук включён): агрегат
        по настройке N/S ядра той же полосы — во второй.
        Кадры фаз — только по явным развёрткам sweep_batch.
        """
        if self._m3_snd_seq is not None:
            self._m3_snd_stop_clicked()
            return
        if self._m3_seq is not None:
            QMessageBox.information(self.win, self._mtitle(),
                                    'Идёт сканирование — дождитесь окончания.')
            return
        if self.win._measurement_running():
            QMessageBox.information(self.win, self._mtitle(),
                                    'Идёт измерение другого метода — '
                                    'дождитесь окончания.')
            return
        if not self._m3_carriers:
            QMessageBox.information(self.win, self._mtitle(),
                                    'Список частот пуст.')
            return
        if not self._m3_sounds:
            QMessageBox.information(self.win, self._mtitle(),
                                    'Таблица звуков пуста.')
            return
        if getattr(self, '_rfgen', None) is None:
            QMessageBox.information(
                self.win, self._mtitle(),
                'Подключите генератор ВЧ — и повторите запуск.')
            return

        # RBW: полоса 4·RBW и ядро 30 % считаются по ней — тот же
        # источник, что у _m3_point_delta скана
        rbw_hz = getattr(self, '_rbw_hz', None)
        if rbw_hz is None or rbw_hz <= 0:
            QMessageBox.information(self.win, self._mtitle(),
                                    'Не удалось определить RBW анализатора.')
            return

        self._m3_snd_trig_arm()

        w = self._msec().widgets
        # Список носителей прогона: с чекбоксом «Select» — выделенные
        # в списке частоты (в порядке следования), без него — все
        if w[self._PREFIX + '_snd_select'].isChecked():
            sel_rows = sorted(
                {i.row() for i in self._m3_sounds_list.selectedIndexes()})
            sel_rows = [r for r in sel_rows if 0 <= r < len(self._m3_carriers)]
            if not sel_rows:
                QMessageBox.information(
                    self.win, self._mtitle(),
                    'Чекбокс «Select» включён — выделите частоты в списке.')
                return
        else:
            sel_rows = list(range(len(self._m3_carriers)))

        # Сводка настроек вместо короткого «Да/Нет» — как в методах 1 и 2
        freqs_str = (f'Только выделенные ({len(sel_rows)} шт.)'
                     if w[self._PREFIX + '_snd_select'].isChecked()
                     else f'Весь список ({len(sel_rows)} шт.)')
        folder_line = (f'Папка:\t\t'
                       f'{os.path.join(self.work_dir(), self._m3_snd_dir)}\n')
        # Источник звука: триггер-режим — внешний; иначе — выбранная
        # радиокнопка секции генератора НЧ. Уровень — из tb_lvl_sound
        if self._m3_snd_trig:
            src_txt = 'внешний акустический сигнал'
            lvl_txt = ''
        else:
            w_sg = getattr(self, 'sec_singen', None)
            src_txt = '—'
            if w_sg is not None:
                sw = w_sg.widgets
                src_txt = ('IP генератор'
                           if sw['radio_src_ext'].isChecked()
                           else 'Аудиовыход ПК')
            lvl = getattr(self, 'tb_lvl_sound', None)
            lvl_txt = f', {lvl.value():g} В' if lvl is not None else ''
        gen_line = f'{src_txt}{lvl_txt}'
        text = (
            f'Запуск измерений по частотам.\n\nИзмерение сигнала:\n'
            f'Накоплений:\t{int(w[self._mk("snd_s_count")].value())} трассы'
            f' {w[self._mk("snd_s_acc")].currentText()}\n'
            f'Измерение шума:\n'
            f'Накоплений:\t{int(w[self._mk("snd_n_count")].value())} трассы '
            f'{w[self._mk("snd_n_acc")].currentText()}\n\n'
            f'Детектор:\t{self.combo_det.currentText() or "—"}\n'
            f'RBW:\t\t{rbw_hz:g} Гц\n'
            f'Аттенюатор:\t{self.label_atten.text().strip() or "—"} дБ\n'
            f'Предусилитель:\t{self.combo_preamp.currentText() or "—"}\n'
            f'Калибровка:\t{self.transducer.currentText().strip() or "—"}\n'
            f'{folder_line}'
            f'Частоты:\t{freqs_str}\n'
            f'Источник звука: {gen_line}\n\n'
            'Если в папке уже есть файлы результата, они будут '
            'перезаписаны (в том числе скриншоты).\n'
            'Приступить?')
        box = QMessageBox(self.win)
        box.setWindowTitle(self._mtitle())
        box.setText(text)
        box.setStyleSheet(Style.DIALOG_BOX)
        box.setStandardButtons(QMessageBox.StandardButton.Yes
                               | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        if not getattr(self, '_rfgen_out_on', False):
            # Шаг 0 ТЗ: генерация включается автоматически — как клик
            # по кнопке: clicked от программного setChecked не срабатывает,
            # визуал ставим руками, обработчик зовём явно
            self.but_rfgen_out.setChecked(True)
            self.on_rfgen_output_changed(True)
            if not getattr(self, '_rfgen_out_on', False):
                return

        # НЧ: прогон полностью владеет звуком. Звучавший до прогона
        # сигнал гасится и восстанавливается по завершении
        self._m3_singen_restore = self._singen_playing
        self._m3_snd_singen_freq_restore = self.tb_freq_sin.value()
        if self._singen_playing:
            self.but_sound_on.setChecked(False)
            self.on_singen_output_changed(False)

        # Полосы «Линии»: включаются на время прогона, как при скане;
        # исходное состояние чекбокса восстановит финиш
        self._m3_sin_restore = \
            self._msec().widgets['check_line_sin'].isChecked()
        self._msec().widgets['check_line_sin'].setChecked(True)

        self._m3_snd_span_restore = self._freq_text_to_hz(self.label_span)
        self._m3_snd_mainvis_restore = \
            getattr(self, 'chk_main_visible', None) is not None \
            and self.chk_main_visible.isChecked()

        self._results_expand()

        # Настройки пакетов: S — «звук включён», N — «звук выключен»
        s_kind = _M3_SND_ACC_RU[w[self._PREFIX + '_snd_s_acc'].currentText()]
        n_kind = _M3_SND_ACC_RU[w[self._PREFIX + '_snd_n_acc'].currentText()]

        seq = {
            'carriers': [self._m3_carriers[r] for r in sel_rows],
            'rows': sel_rows,
            'ci': 0, 'si': 0,
            'phase': 'ping_wait',
            'bf': None,
            'stamp': time.monotonic(),
            'rbw_hz': rbw_hz,
            'single': False,
            'outstanding': 0,
            'fresh': 0,
            # Режимы трасс на время прогона — вернёт _m3_snd_finish
            'trc_saved': {t: (getattr(self, f'trc_{t}_on').currentText(),
                              getattr(self, f'trc_{t}_acc').currentText())
                          for t in (1, 2)},
            'first': True,
            'cur_span_hz': self._m3_snd_span_restore,
            's_kind': s_kind, 's_n': int(
                w[self._PREFIX + '_snd_s_count'].value()),
            'n_kind': n_kind, 'n_n': int(
                w[self._PREFIX + '_snd_n_count'].value()),
        }

        self._m3_snd_seq = seq
        self._send_cmd('trace_acc_set:Clear Write')

        # Watchdog: лимит затишья — минимум 5 с, при длинном sweeptime —
        # до трёх развёрток
        wd_ms = _M3_SND_STALL_MS
        st = self._m3_sweeptime_sec()
        if st is not None:
            wd_ms = max(wd_ms, int(st * 1000 * 3) + 1000)
        seq['stall_ms'] = wd_ms
        seq['wd'] = QTimer(self.win)
        seq['wd'].setInterval(wd_ms)
        seq['wd'].timeout.connect(self._m3_snd_watchdog)
        seq['wd'].start()

        self._trace_worker.state_ready.connect(self._m3_snd_on_frame)
        self._trace_worker.sweeps_done.connect(self._m3_snd_on_sweeps_done)
        self._ensure_unpaused()
        self._m3_snd_lock_ui(True)
        # На скриншотах прогона должен быть только маркер 1: все
        # маркеры гасятся — тем же путём, что кнопка «All off»
        self._on_all_off()
        self._m3_snd_carrier(0)

    def _m3_snd_marker_to_sideband(self, freq_hz: float) -> None:
        """Маркер М1 — на трассу 1, на частоту боковой полосы, с которой
        снято значение второго столбца (ставится до снимка PNG — виден
        на скриншоте).

        Маркер создаётся лениво — как при клике по кнопке М1: clicked
        от программного setChecked не срабатывает, активность — хелпером.
        Второй маркер на снимке не нужен — прячется при каждом вызове.
        Auto Peak и Hold выключаются: оба сразу бы вернули маркер на
        пик основной трассы / сдвинули по сетке видимого окна.
        """
        entry = self._marker_entries[1]
        self._disable_autopeak(1)
        if entry['hold']:
            self.chk_mrk_hold.blockSignals(True)
            self.chk_mrk_hold.setChecked(False)
            self.chk_mrk_hold.blockSignals(False)
            entry['hold'] = False
        # Источник пика/значений маркера — Трасса 1 (индекс 2).
        # setCurrentText триггерит _on_mrk_trace_changed, тот запишет
        # entry['trace_idx'] = 2 и обновит легенду — безвредно
        if entry['trace_idx'] != 2:
            self.combo_mrk_trace.setCurrentText(MARKER_TRACES[1])
        if entry['line'] is None:
            # Ленивое создание — как ветка checked=True у кнопки М1
            self._marker_btns[2].setChecked(False)
            self._marker_btns[1].setChecked(True)
            self._activate_marker(1)
            x_min, x_max = self._current_x_min, self._current_x_max
            if x_min is not None and entry['freq'] is None:
                entry['freq'] = x_min + entry['frac'] * (x_max - x_min)
            self._create_marker_item(1)
        entry['line'].setVisible(True)
        entry['label'].setVisible(True)
        other = self._marker_entries[2]
        if other['line'] is not None and other['line'].isVisible():
            other['line'].setVisible(False)
            other['label'].setVisible(False)
            self._marker_btns[2].setChecked(False)
        self._move_marker_to(1, freq_hz)

    def _m3_snd_title_set(self) -> None:
        """Заголовок над полотном на время прогона: «Частота … МГц,
        Звук … Гц» — тот же формат, что у имени скриншота.

        setTitle у plotItem, а не сценический TextItem: экспорт PNG
        рендерит plotItem, и заголовок внутри него гарантированно
        попадает в снимок. Скрывается в _m3_snd_finish.
        """
        seq = self._m3_snd_seq
        f_nom = int(round(seq['carriers'][seq['ci']]))
        f_snd = int(round(self._m3_sounds[seq['si']]))
        self.plotWidget.plotItem.setTitle(
            f'Частота {f_nom} МГц, Звук {f_snd} Гц')

    def _m3_snd_stop_clicked(self) -> None:
        """Стоп прогона — тот же эффект, что повторный клик по «Запуск»."""
        if self._m3_snd_seq is None:
            return
        self._m3_snd_finish(done=False)

    def _m3_snd_lock_ui(self, locked: bool) -> None:
        """Замок на время прогона: скан-контролы, список, таблица, кнопки.

        Кнопка «Запуск измерений» всегда активна — она же меняется на «Стоп».
        """
        self._m3_seq_lock_ui(locked)
        self._set_analyzer_controls_enabled(not locked)
        self.plotWidget.setMouseEnabled(x=not locked)
        self._m3_sounds_list.setEnabled(not locked)
        self._m3_sounds_table.setEnabled(not locked)
        self._m3_snd_btn_open.setEnabled(not locked)
        self._m3_snd_btn_save.setEnabled(not locked)
        self._m3_snd_btn_clear.setEnabled(not locked)
        self._m3_snd_btn_add.setEnabled(not locked)
        self.but_sound_on.setEnabled(not locked)
        self._m3_snd_btn_play.setText(
            'Стоп' if locked else 'Запуск измерения')
        for short in ('snd_s_acc', 'snd_s_count', 'snd_n_acc',
                      'snd_n_count', 'snd_select', 'snd_type'):
            w = self._msec().widgets.get(self._mk(short))
            if w is not None:
                w.setEnabled(not locked)
        self._m3_snd_btn_play.setToolTip(
            'Остановить прогон измерений' if locked
            else 'Запуск измерения по списку')
        for name in ('tb_trig_freq', 'tb_trig_thr', 'but_trig_check',
                     'check_acoustic_trig', 'but_trig_refresh',
                     'but_rfgen_out'):
            w = getattr(self, name, None)
            if name == 'but_rfgen_out' and self._rfgen is None:
                continue   # генератор отключён — кнопка остаётся гаснутой
            w.setEnabled(not locked)

    # ------------------------------------------------------------------
    # Автомат: фазы прогона
    # ------------------------------------------------------------------

    def _m3_snd_carrier(self, ci: int) -> None:
        """Перестроить пару приборов на носитель ci: шаги 1–3 ТЗ.

        Буквально: частота (1), спан 100 кГц только без фактической (2)
        и СРАЗУ развёртка (3) — в single после set_span трассы нет, её
        создаёт только явная развёртка. Без неё фаза судит трассу
        прошлого окна и центрует мимо.
        """
        seq = self._m3_snd_seq
        chk = getattr(self, 'chk_main_visible', None)
        if chk is not None:
            chk.setChecked(False)   # кривая трассы 1 на графике — скрыть
        f_nom = seq['carriers'][ci]
        row = seq['rows'][ci]
        item = self._m3_sounds_list.item(row)
        self._m3_sounds_list.setCurrentRow(row)
        self._m3_fill_sounds_table(f_nom)
        f_actual = item.data(Qt.ItemDataRole.UserRole + 1) \
            if item is not None else None
        if f_actual is None:
            f_actual = f_nom
            seq['cur_span_hz'] = M3_PING_SPAN_HZ
            self._send_cmd(f'set_span:{M3_PING_SPAN_HZ:.0f}')
        seq['cf_hz'] = f_actual * 1e6
        seq['phase'] = 'ping'
        seq['tries'] = 0
        self._m3_snd_set_single()
        self._m3_snd_trace(1, TRACE_ON)
        self._m3_snd_trace(2, TRACE_OFF)
        self._send_cmd(f'set_cf:{seq["cf_hz"]:.0f}')
        seq['si'] = 0
        seq['stamp'] = time.monotonic()
        self._m3_snd_sweep1()
        self._m3_snd_title_set()
        self.on_rfgen_freq_changed(f_nom * 1e6)

    def _m3_snd_start_sound(self) -> None:
        """Шаги 6.1–6.3 ТЗ: НЧ выключен, частота звука, спан 5·F, развёртка.

        6.2 — НЧ выключен; 6.1 — частота в спинбокс и раскрытие секции НЧ;
        спан 5·F и немедленная развёртка (6.3): в single
        после смены спана трассы нет. Трасса 1 включается заранее:
        после прошлого звука она в Hold (шаг 16), по замороженной
        кривой центрировать нельзя.
        """
        seq = self._m3_snd_seq
        if seq is None:
            return
        f_snd = self._m3_sounds[seq['si']]   # герцы
        seq['span_hz'] = f_snd * 5.0
        seq['cur_span_hz'] = seq['span_hz']
        seq['phase'] = 'span1'
        sec = getattr(self, 'sec_singen', None)
        if sec is not None and hasattr(sec, 'set_expanded'):
            sec.set_expanded(True)   # шаг 6.1 ТЗ: раскрыть секцию НЧ
        self._m3_snd_trace(1, TRACE_ON)
        self._m3_snd_audio_output(False)   # шаг 6.2 ТЗ
        self._m3_snd_audio_freq(f_snd)
        self._send_cmd(f'set_span:{f_snd * 5.0:.0f}')
        self._m3_snd_title_set()
        seq['tries'] = 0
        seq['stamp'] = time.monotonic()
        self._m3_snd_sweep1()   # шаг 6.3 ТЗ

    def _m3_snd_start_packet(self, phase: str, seq: dict) -> None:
        """Пакет накопления строки: N развёрток, агрегат — буфером.

        'off' — Трасса 2 (звук выключен), настройки N; 'on' — Трасса 1
        (включён), настройки S: вид накопления и число развёрток —
        из строк настроек под таблицей. Буфер чистится перед пакетом;
        прибор — Clear Write. done пачки — Hold и чтение.
        """
        if seq is None or seq is not self._m3_snd_seq:
            return
        if seq.get('outstanding', 0) > 0:
            # В очереди воркера есть не-done доборки — их кадры исчерпали
            # бы свежесть будущего пакета. Откладываем до их завершения
            seq['pending_phase'] = phase
            seq['phase'] = 'packet_wait'
            return
        seq['stamp'] = time.monotonic()
        self._m3_snd_set_single()
        kind, n_sw = (
            (seq.get('n_kind', 'aver'), seq.get('n_n', _M3_SND_SWEEPS))
            if phase == 'off'
            else (seq.get('s_kind', 'max'), seq.get('s_n', _M3_SND_SWEEPS)))
        if phase == 'off':
            seq['phase'] = 'sweep_off'
            self._m3_snd_trace(1, TRACE_OFF)
            self._m3_snd_trace(2, TRACE_ON)
            trc = 2
        else:
            seq['phase'] = 'sweep_on'
            self._m3_snd_trace(2, TRACE_HOLD)
            self._m3_snd_trace(1, TRACE_ON)
            trc = 1
        self._m3_snd_set_acc_combo(trc, kind)
        self._acc_clear(trc)
        self._acc_entries()[trc]['kind'] = kind
        self._m3_acc_prog.start(n_sw)
        if getattr(self, '_m3_snd_trig', False):
            # Триггер-режим: развёртки идут потоком batch:1, фазу
            # завершает внешний сигнал (см. _m3_snd_on_trigger)
            seq['trig_end'] = False
            if phase == 'off':
                seq['trig_on'] = not seq.get('first', False)
            else:
                seq['trig_on'] = True
            self._m3_snd_batch(1)
            return
        self._m3_snd_batch(n_sw)

    def _m3_snd_on_frame(self, state) -> None:
        """Кадром фазы считается только кадр из пачки (метка 'fresh').

        Опросные кадры воркера (Continuous-цикл) приходят без привязки
        к завершению развёртки и в Single несут несогласованную сетку —
        все фазы судят только свежие кадры. Пинг: пик несущей — в центр
        анализатора (шаги 3–4, 6.4–6.5). span1: полнота окна и повторная
        центровка (шаги 6.3–6.5).
        """
        seq = self._m3_snd_seq
        if seq is None:
            return
        bf = getattr(state, 'freqs', None)
        lv = getattr(state, 'levels', None)
        if bf is None or lv is None or not len(bf) or not len(lv):
            return
        if seq.get('fresh', 0) <= 0:
            return
        if not getattr(state, 'swept', False):
            return   # опросный кадр: штампуем, но фазам не отдаём
        seq['fresh'] -= 1
        seq['stamp'] = time.monotonic()   # живой кадр — не затишье
        if seq['phase'] == 'ping':
            self._m3_snd_ping_frame(state, seq)
        elif seq['phase'] == 'ping2':
            self._m3_snd_ping2_frame(state, seq)
        elif seq['phase'] == 'span1':
            self._m3_snd_span1_frame(state, seq)
        elif seq['phase'] == 'span2':
            self._m3_snd_span2_frame(state, seq)
        elif seq['phase'] == 'packet_wait':
            pass   # кадр доборки — ждём его done, пакет запустит done
        elif seq['phase'] in ('sweep_off', 'sweep_on'):
            self._m3_acc_prog.step()

    def _m3_snd_ping_frame(self, state, seq: dict) -> None:
        """Кадр шага 3: грубая центровка пика (шаг 4 ТЗ).

        Страж сетки: кадр обязан нести окно ожидаемого спана — до
        доборки воркер отдаёт трассу прошлого окна. Пик найден — set_cf
        на него (шаг 4), выдержка, затем шаг 5. Трасса пуста или сетка
        чужая — доборка, лимит 3 — дальше с прежним центром.
        """
        bf, levels = self._m3_snd_frame_arrays(state)
        if bf is None or levels is None or not np.isfinite(levels).any():
            seq['tries'] = seq.get('tries', 0) + 1
            if seq['tries'] <= 3:
                self._m3_snd_sweep1()
            else:
                self._m3_snd_ping2_arm(seq)
            return
        expect = seq.get('cur_span_hz')
        if self._m3_snd_window_bad(state, seq, expect):
            seq['tries'] = seq.get('tries', 0) + 1
            # print(f'[M3SND] ping: окно кадра не {expect:.0f} Гц — '
            #       f'добираем развёртку ({seq["tries"]})')
            if seq['tries'] <= 3:
                self._m3_snd_sweep1()
            else:
                self._m3_snd_ping2_arm(seq)
            return
        i = int(np.nanargmax(levels))
        seq['cf_hz'] = float(bf[i])
        self._send_cmd(f'set_cf:{seq["cf_hz"]:.0f}')
        self._m3_snd_ping2_arm(seq)

    def _m3_snd_ping2_arm(self, seq: dict) -> None:
        """Выдержка после шага 4, затем шаг 5 — контрольная развёртка."""
        seq['phase'] = 'ping_wait'
        seq['stamp'] = time.monotonic()
        QTimer.singleShot(_M3_SND_SETTLE_MS,
                          lambda s=seq: self._m3_snd_ping2_ready(s))

    def _m3_snd_ping2_ready(self, seq) -> None:
        if seq is None or seq is not self._m3_snd_seq:
            return
        seq['phase'] = 'ping2'
        seq['stamp'] = time.monotonic()
        self._m3_snd_sweep1()

    def _m3_snd_ping2_frame(self, state, seq: dict) -> None:
        """Кадр шага 5: центр подтверждён — к звукам (шаг 6 ТЗ).

        Пик в пределах max(бин + 1 Гц, пол-RBW) от центра окна — идём
        дальше: такой сдвиг на максимум ядра полосы 4·RBW не влияет,
        а дрейф генератора в единицы герц в него укладывается. Иначе —
        повтор шагов 4–5 (лимит 3), дальше с текущим центром.
        """
        bf, levels = self._m3_snd_frame_arrays(state)
        if bf is None or levels is None or not np.isfinite(levels).any():
            self._m3_snd_start_sound()
            return
        width = float(bf[-1] - bf[0])
        expect = seq.get('cur_span_hz')
        if self._m3_snd_window_bad(state, seq, expect):
            seq['tries'] = seq.get('tries', 0) + 1
            if seq['tries'] <= 3:
                self._m3_snd_sweep1()
            else:
                self._m3_snd_start_sound()
            return
        i = int(np.nanargmax(levels))
        peak = float(bf[i])
        center = 0.5 * (bf[0] + bf[-1])
        bin_hz = width / max(len(bf) - 1, 1)
        seq['cf_hz'] = center   # фактический центр окна — в математику полос
        if abs(peak - center) <= max(bin_hz + 1.0, 0.5 * seq['rbw_hz']):
            self._m3_snd_start_sound()
            return
        seq['tries'] = seq.get('tries', 0) + 1
        # print(f'[M3SND] ping2: пик {peak:.1f} Гц, центр {center:.1f} Гц, '
        #       f'сдвиг {peak - center:+.1f} Гц — '
        #       f'повтор центровки ({seq["tries"]})')
        if seq['tries'] > 3:
            self._m3_snd_start_sound()
            return
        self._send_cmd(f'set_cf:{peak:.0f}')
        self._m3_snd_ping2_arm(seq)

    def _m3_snd_span1_frame(self, state, seq: dict) -> None:
        """Кадр развёртки 6.3: точная центровка по пику (шаг 6.4 ТЗ).

        Страж сетки: кадр обязан нести окно 5·F — до доборки воркер
        отдаёт трассу прошлого окна, его координаты чужие. Пик найден —
        set_cf на него (6.4), выдержка на оседание, затем развёртка 6.5.
        """
        bf, levels = self._m3_snd_frame_arrays(state)
        if bf is None or levels is None or not np.isfinite(levels).any():
            seq['tries'] = seq.get('tries', 0) + 1
            if seq['tries'] <= 3:
                self._m3_snd_sweep1()
            else:
                self._m3_snd_start_packet('off', seq)   # с прежним центром
            return
        if self._m3_snd_window_bad(state, seq, seq.get('span_hz')):
            seq['tries'] = seq.get('tries', 0) + 1
            # print(f'[M3SND] span1: окно кадра не 5·F — добираем '
            #       f'развёртку ({seq["tries"]})')
            if seq['tries'] <= 4:
                self._send_cmd(f'set_span:{seq["span_hz"]:.0f}')
                self._m3_snd_sweep1()
            else:
                QMessageBox.warning(
                    self.win, self._mtitle(),
                    f'Анализатор не применил спан {seq["span_hz"]:.0f} Гц '
                    '— прогон остановлен. Проверьте RBW.')
                self._m3_snd_finish(done=False)
            return
        i = int(np.nanargmax(levels))
        seq['cf_hz'] = float(bf[i])
        self._send_cmd(f'set_cf:{seq["cf_hz"]:.0f}')
        seq['phase'] = 'span_wait'   # выдержка: set_cf доезжает не сразу
        seq['tries'] = 0
        seq['stamp'] = time.monotonic()
        QTimer.singleShot(_M3_SND_SETTLE_MS,
                          lambda s=seq: self._m3_snd_span2_ready(s))

    def _m3_snd_span2_ready(self, seq) -> None:
        """Выдержка после 6.4 истекла: развёртка 6.5 (контроль центра)."""
        if seq is None or seq is not self._m3_snd_seq:
            return
        seq['phase'] = 'span2'
        seq['stamp'] = time.monotonic()
        self._m3_snd_sweep1()

    def _m3_snd_span2_frame(self, state, seq: dict) -> None:
        """Кадр развёртки 6.5: проверка центра, повтор при сдвиге.

        Пик в пределах max(бин + 1 Гц, пол-RBW) от центра окна — пакет
        off (шаг 8 ТЗ). Иначе — снова 6.4–6.5 (лимит 3), дальше с
        текущим центром. Страж сетки — как в span1.
        """
        bf, levels = self._m3_snd_frame_arrays(state)
        if bf is None or levels is None or not np.isfinite(levels).any():
            self._m3_snd_start_packet('off', seq)
            return
        width = float(bf[-1] - bf[0])
        if self._m3_snd_window_bad(state, seq, seq.get('span_hz')):
            seq['tries'] = seq.get('tries', 0) + 1
            # print(f'[M3SND] span2: окно кадра не 5·F — добираем '
            #       f'развёртку ({seq["tries"]})')
            if seq['tries'] <= 4:
                self._send_cmd(f'set_span:{seq["span_hz"]:.0f}')
                self._m3_snd_sweep1()
            else:
                self._m3_snd_start_packet('off', seq)
            return
        i = int(np.nanargmax(levels))
        peak = float(bf[i])
        center = 0.5 * (bf[0] + bf[-1])
        bin_hz = width / max(len(bf) - 1, 1)
        seq['cf_hz'] = center   # фактический центр окна — в математику полос
        if abs(peak - center) <= max(bin_hz + 1.0, 0.5 * seq['rbw_hz']):
            self._m3_snd_start_packet('off', seq)
            return
        seq['tries'] = seq.get('tries', 0) + 1
        # print(f'[M3SND] span2 (звук {seq["si"] + 1}): пик {peak:.1f} Гц, '
        #       f'центр {center:.1f} Гц, сдвиг {peak - center:+.1f} Гц '
        #       f'— повтор центровки ({seq["tries"]})')
        if seq['tries'] > 3:
            self._m3_snd_start_packet('off', seq)
            return
        self._send_cmd(f'set_cf:{peak:.0f}')
        seq['phase'] = 'span_wait'
        seq['stamp'] = time.monotonic()
        QTimer.singleShot(_M3_SND_SETTLE_MS,
                          lambda s=seq: self._m3_snd_span2_ready(s))

    def _m3_snd_read_off(self) -> None:
        """Шаги 10–11: Hold трассы 2, агрегат по настройке N/S"""
        seq = self._m3_snd_seq
        seq['phase'] = 'pause_off'
        seq['stamp'] = time.monotonic()
        self._m3_snd_trace(2, TRACE_HOLD)
        freqs, levels = self._trace_data_for_peak(3)
        value = float('nan')
        if freqs is not None and levels is not None and len(levels):
            seq['bf'] = np.asarray(freqs, dtype=float)
            value = self._m3_snd_core_value(
                np.asarray(levels, dtype=float), 'off', seq)
        else:
            seq['bf'] = None
        self._m3_snd_write_cell(2, value)
        if getattr(self, '_m3_snd_trig', False):
            # Триггер-режим: звук даёт внешний источник, НЧ программы
            # остаётся выключенным — пакет 'on' начинается сразу
            self._m3_snd_start_packet('on', seq)
            return
        self._m3_snd_audio_output(True)   # шаг 11 протокола
        if not self._singen_playing:
            # Сбой старта звука: пакет «вкл» измерил бы шум — данные
            # были бы недостоверны. Прерываем прогон (warning уже
            # показал on_singen_output_changed)
            self._m3_snd_finish(done=False)
            return
        QTimer.singleShot(_M3_SND_AUD_ON_WAIT_MS,
                          lambda s=seq: self._m3_snd_start_packet('on', s))

    def _m3_snd_read_on(self) -> None:
        """Шаги 14–16: Hold трассы 1, агрегат по настройке N/S"""
        seq = self._m3_snd_seq
        seq['phase'] = 'pause_on'
        seq['stamp'] = time.monotonic()
        self._m3_snd_trace(1, TRACE_HOLD)
        freqs, levels = self._trace_data_for_peak(2)
        value = float('nan')
        seq['sb_hz'] = None          # каждый звук — своя полоса
        if freqs is not None and levels is not None and len(levels):
            seq['bf'] = np.asarray(freqs, dtype=float)
            value = self._m3_snd_core_value(
                np.asarray(levels, dtype=float), 'on', seq)
        else:
            seq['bf'] = None
        self._m3_snd_write_cell(1, value)
        if seq.get('sb_hz') is not None:
            self._m3_snd_marker_to_sideband(seq['sb_hz'])
        # Сохранение PNG+JSON перед переходом к следующей строке
        self._m3_snd_snapshot()
        self._m3_snd_trace(1, TRACE_OFF)
        self._m3_snd_next()

    def _m3_snd_on_sweeps_done(self) -> None:
        """done пачки. outstanding обнулился — пакет завершён: Hold, чтение."""
        seq = self._m3_snd_seq
        if seq is None:
            return
        seq['outstanding'] = max(0, seq.get('outstanding', 1) - 1)
        if seq['outstanding'] > 0:
            return   # done служебной развёртки — пакет ещё не завершён
        seq['stamp'] = time.monotonic()
        if seq['phase'] == 'packet_wait':
            self._m3_snd_start_packet(seq.get('pending_phase', 'off'), seq)
            return
        if seq['phase'] == 'sweep_off':
            if (
                getattr(self, '_m3_snd_trig', False)
                and not seq.get('trig_end')
            ):
                self._m3_snd_batch(1)
                return
            self._m3_snd_read_off()
        elif seq['phase'] == 'sweep_on':
            if (
                getattr(self, '_m3_snd_trig', False)
                and not seq.get('trig_end')
            ):
                self._m3_snd_batch(1)
                return
            self._m3_snd_read_on()

    def _m3_snd_on_trigger(self) -> None:
        """Внешний акустический сигнал — границы фаз триггер-режима.

        Детектор слушает всегда, автомат принимает сигнал только в фазах
        накопления: остальные фазы (ping, span_wait, паузы) сигнал мимо.
        Первый сигнал прогона стартует накопление 'off' (сброс буфера:
        до него копился мусор периода ожидания); каждый следующий
        заканчивает текущую фазу — доигрывает последняя развёртка, её
        done переводит фазу в чтение, дальше цепочка идёт сама.
        """
        seq = self._m3_snd_seq
        if seq is None or not getattr(self, '_m3_snd_trig', False):
            return
        if seq['phase'] not in ('sweep_off', 'sweep_on'):
            return
        seq['stamp'] = time.monotonic()
        if not seq.get('trig_on'):
            # Стартовый сигнал: буфер чист, накопление начато
            seq['trig_on'] = True
            seq['first'] = False
            if seq['phase'] == 'sweep_off':
                trc, kind = 2, seq.get('n_kind', 'aver')
            else:
                trc, kind = 1, seq.get('s_kind', 'max')
            self._acc_clear(trc)
            self._acc_entries()[trc]['kind'] = kind
            return
        if not seq.get('trig_end'):
            # Конечный сигнал: больше развёрток не посылаем — их
            # доигранный done уведёт фазу в чтение
            seq['trig_end'] = True

    def _m3_snd_next(self) -> None:
        """Следующий звук или следующий носитель; конец списка — финиш."""
        seq = self._m3_snd_seq
        seq['si'] += 1
        if seq['si'] < len(self._m3_sounds):
            self._m3_snd_start_sound()
            return
        seq['ci'] += 1
        if seq['ci'] < len(seq['carriers']):
            # Шаги 18–19 протокола на границе носителей: погасить звук,
            # выключить обе трассы, вернуть основную трассу на график
            self._m3_snd_audio_output(False)
            self._m3_snd_trace(1, TRACE_OFF)
            self._m3_snd_trace(2, TRACE_OFF)
            chk = getattr(self, 'chk_main_visible', None)
            if chk is not None:
                chk.setChecked(True)
            self._m3_snd_carrier(seq['ci'])
            return
        self._m3_snd_finish(done=True)

    # ------------------------------------------------------------------
    # Математика полос и запись ячеек
    # ------------------------------------------------------------------

    def _m3_snd_frame_arrays(self, state) -> tuple[np.ndarray | None,
                                                   np.ndarray | None]:
        """Частоты (Гц) и уровни кадра — та же выборка, что в скане."""
        bf = getattr(state, 'freqs', None)
        levels = getattr(state, 'levels', None)
        if bf is None or levels is None or not len(bf) or not len(levels):
            return None, None   # quick-кадр или пустой кадр — мимо
        levels = self._m3_clean_levels(np.asarray(levels, dtype=float))
        if levels.size == 0:
            return None, None
        return np.asarray(bf, dtype=float), levels

    def _m3_snd_window_bad(self, state, seq: dict,
                           expect: float | None) -> bool:
        """Кадр чужого окна? Верим ответу прибора, сетка — запасной вариант.

        state.span приходит в МГц (и в полных кадрах, и в пачках —
        единые единицы). expect is None — спан в фазе не менялся,
        проверять нечего.
        """
        if expect is None:
            return False
        rep = getattr(state, 'span', None)
        if rep is not None:
            rep_hz = float(rep) * 1e6
            bad = abs(rep_hz - expect) > 0.05 * expect
            if bad:
                print(f'[M3SND] прибор отдаёт span {rep_hz:.0f} Гц '
                      f'вместо ожидаемых {expect:.0f} Гц')
            return bad
        bf = getattr(state, 'freqs', None)
        if bf is None or not len(bf):
            return False
        width = float(bf[-1] - bf[0])
        return abs(width - expect) > 0.05 * expect

    def _m3_snd_core_value(self, levels: np.ndarray, phase: str,
                           seq: dict) -> float:
        """Уровень боковой полосы из буфера трассы.

        Полосы — по одной на сторону: центр cf ± F (частота звука из
        tb_freq_sin), полная ширина 4·RBW, ядро — центральные 30 %.
        Фаза 'off' (в буфере Трассы 2): рабочая сторона — максимум ядра
        среди левой и правой полос (запоминается в seq['side']), её
        среднее — в третий столбец. Фаза 'on' (в буфере Трассы 1):
        максимум ядра среди ОБЕИХ сторон — во второй столбец;
        seq['side'] перезаписывается стороной, где снято значение,
        маркер sb_hz — бином агрегата в её ядре.
        """
        fc = seq['cf_hz']
        fs_hz = self.tb_freq_sin.value()
        half = 2.0 * seq['rbw_hz']
        core_half = half * _M3_SND_CORE_FRAC
        bf = seq.get('bf')
        if bf is None:
            return float('nan')

        def band_core(sign: float) -> tuple[np.ndarray, np.ndarray,
                                            float] | None:
            """Ядро полосы стороны sign: (значения, частоты, знак) или None."""
            fc_sb = fc + sign * fs_hz
            sel = np.abs(bf - fc_sb) <= half
            if not sel.any():
                return None
            lv = levels[sel]
            sub = bf[sel]
            ok = np.isfinite(lv)
            if not ok.any():
                return None
            lv, sub = lv[ok], sub[ok]
            incore = np.abs(sub - fc_sb) <= core_half
            if incore.any():
                core, sub = lv[incore], sub[incore]
            else:
                # Ядро пусто (редкая сетка): ближайшая к центру полосы
                # точка — тон стоит ровно на fc_sb (как в скане)
                j = int(np.argmin(np.abs(sub - fc_sb)))
                core, sub = lv[j:j + 1], sub[j:j + 1]
            core = core[np.isfinite(core)]
            if core.size == 0:
                return None
            return core, sub, sign

        if phase == 'off':
            best = None   # (core-массив, максимум, знак стороны)
            for sign in (-1.0, 1.0):
                res = band_core(sign)
                if res is None:
                    continue
                core, sub = res[0], res[1]
                vmax = float(core.max())   # ядро уже без NaN
                if best is None or vmax > best[1]:
                    best = (core, vmax, sign)
            if best is None:
                return float('nan')
            seq['side'] = best[2]
            return self._m3_snd_agg(best[0], seq.get('n_kind', 'aver'))
        # Фаза 'on': максимум ядра среди ОБЕИХ сторон (по ТЗ вторая
        # колонка не привязана к стороне, выбранной фазой 'off')
        best = None   # (значение, core, sub, знак стороны)
        for s in (-1.0, 1.0):
            res = band_core(s)
            if res is None:
                continue
            core, sub = res[0], res[1]
            agg = self._m3_snd_agg(core, seq.get('s_kind', 'max'))
            if best is None or agg > best[0]:
                best = (agg, core, sub, s)
        if best is None:
            return float('nan')
        agg, core, sub, sign = best
        seq['side'] = sign   # сторона снимка — та же, что у значения
        # Маркер — на бин агрегата: max → argmax, min → argmin,
        # aver → ближайший по значению к среднему
        if seq.get('s_kind', 'max') == 'max':
            i = int(np.argmax(core))
        elif seq.get('s_kind', 'max') == 'min':
            i = int(np.argmin(core))
        else:
            i = int(np.argmin(np.abs(core - agg)))
        seq['sb_hz'] = float(sub[i])   # где реально снято значение
        return agg

    @staticmethod
    def _m3_snd_agg(vals: np.ndarray, kind: str) -> float:
        """Агрегат ядра полосы по виду накопления: max/min/aver."""
        if kind == 'max':
            return float(vals.max())
        if kind == 'min':
            return float(vals.min())
        return float(vals.mean())

    def _m3_snd_set_acc_combo(self, trc: int, kind: str) -> None:
        """Текст комбобокса накопления трассы trc по коду вида kind.

        Ищем среди элементов комбобокса текст с кодом kind (по
        TRACE_ACC); такого элемента нет — комбобокс не трогаем:
        легенда всё равно показывает вид по kind буфера.
        """
        combo = getattr(self, f'trc_{trc}_acc', None)
        if combo is None:
            return
        txt = next((k for k, v in TRACE_ACC.items() if v == kind), None)
        if txt is not None and combo.findText(txt) >= 0:
            combo.setCurrentText(txt)

    def _m3_snd_write_cell(self, col: int, value: float) -> None:
        """Записать один результат: в данные носителя и ячейку таблицы.

        col: 1 — второй столбец (звук включён), 2 — третий (выключен).
        Значение округляется до 0,01 дБ сразу при записи — память,
        таблица и JSON получают одну и ту же величину. Запись под
        глушителем: itemChanged не должен трактовать её как
        пользовательскую правку. NaN/None — пустая ячейка.
        """
        seq = self._m3_snd_seq
        f_nom = seq['carriers'][seq['ci']]
        if value is not None and value == value:   # не NaN
            value = round(value, 2)
        self._m3_carrier_data[f_nom][seq['si']][col - 1] = value
        t = self._m3_sounds_table
        if 0 <= seq['si'] < t.rowCount():
            self._m3_suppress = True
            txt = '' if value is None or value != value else f'{value:.2f}'
            it = t.item(seq['si'], col)
            if it is None:
                it = QTableWidgetItem()
                it.setTextAlignment(_CENTER)
                t.setItem(seq['si'], col, it)
            it.setText(txt)
            self._m3_suppress = False

    # ------------------------------------------------------------------
    # Финиш и надзор
    # ------------------------------------------------------------------

    def _m3_snd_finish(self, done: bool) -> None:
        """Финиш прогона: погасить звук, снять замок, вернуть настройки."""
        seq = self._m3_snd_seq
        if seq is None:
            return
        self._m3_snd_seq = None
        self.plotWidget.plotItem.setTitle(None)
        worker = self._trace_worker
        if worker is not None:
            for sig, slot in ((worker.state_ready, self._m3_snd_on_frame),
                              (worker.sweeps_done,
                               self._m3_snd_on_sweeps_done)):
                try:
                    sig.disconnect(slot)
                except TypeError:
                    pass   # не был подключён — не страшно
        if getattr(self, '_m3_snd_trig', False):
            trig = getattr(self, '_trig', None)
            if trig is not None:
                try:
                    trig.trigger_fired.disconnect(self._m3_snd_on_trigger)
                except TypeError:
                    pass
        self._m3_snd_trig = False
        wd = seq.get('wd')
        if wd is not None:
            wd.stop()
        self._m3_acc_prog.finish()
        self._m3_snd_lock_ui(False)
        self._send_cmd('sweep_mode:cont')
        self._set_checked(self.radio_count, True)
        self._set_checked(self.radio_single, False)
        self._update_sweep_init()
        self._m3_snd_audio_output(False)
        # Режим накопления прибора — вернуть по общему комбобоксу
        code = TRACE_ACC.get(self.combo_trace_acc.currentText().strip())
        if code:
            self._send_cmd(f'trace_acc_set:{code}')
        # Трассы — вернуть то, что было до прогона; буферы очистить
        for t, (on_txt, acc_txt) in seq.get('trc_saved', {}).items():
            self._m3_snd_trace(t, on_txt)
            self._m3_snd_trace_acc(t, acc_txt)
            self._acc_clear(t)
        self._update_acc_legend()
        # Восстановить то, что было до прогона: спан и НЧ
        restore = getattr(self, '_m3_snd_span_restore', None)
        if restore is not None:
            self._send_cmd(f'set_span:{restore:.0f}')
        self._m3_snd_span_restore = None
        restore_vis = getattr(self, '_m3_snd_mainvis_restore', None)
        if restore_vis is not None and getattr(self, 'chk_main_visible', None):
            self.chk_main_visible.setChecked(restore_vis)
        self._m3_snd_mainvis_restore = None
        f_snd = getattr(self, '_m3_snd_singen_freq_restore', None)
        if f_snd is not None:
            self.tb_freq_sin.setValue(f_snd)
        self._m3_snd_singen_freq_restore = None
        sec = self._msec()
        if sec is not None \
                and getattr(self, '_m3_sin_restore', None) is not None:
            sec.widgets['check_line_sin'].setChecked(self._m3_sin_restore)
        self._m3_sin_restore = None
        if self._m3_singen_restore:
            self._m3_snd_audio_output(True)
        self._m3_singen_restore = None

    def _m3_snd_watchdog(self) -> None:
        """Кадры не приходят дольше _M3_SND_STALL_MS — остановить прогон.

        Метка seq['stamp'] обновляется на каждом кадре и каждой смене
        фазы, поэтому выдержки не считаются затишьем.
        """
        seq = self._m3_snd_seq
        if seq is None:
            return
        if time.monotonic() - seq['stamp'] > seq['stall_ms'] / 1000:
            # print(f"[M3SND] watchdog: phase={seq['phase']}, "
            #       f"fresh={seq.get('fresh')}, "
            #       f"outstanding={seq.get('outstanding')}, "
            #       f"тишина {time.monotonic() - seq['stamp']:.1f} с, "
            #       f"лимит {seq['stall_ms'] / 1000:.1f} с")
            self._m3_snd_finish(done=False)
            QMessageBox.warning(
                self.win, self._mtitle(),
                'Анализатор перестал передавать кадры — прогон остановлен.')

    # ------------------------------------------------------------------
    # Сервисные переключатели приборов
    # ------------------------------------------------------------------

    def _m3_snd_trace(self, t: int, mode: str) -> None:
        """Режим трассы t — как клик по комбобоксу: обработчик жив.

        Сигналы НЕ блокируем: обработчик сам шлёт прибору команду и
        обновляет буфер/легенду — так же это делает рука в протоколе.
        """
        getattr(self, f'trc_{t}_on').setCurrentText(mode)

    def _m3_snd_trace_acc(self, t: int, text: str) -> None:
        """Вид накопления трассы t — как клик по trc_{t}_acc.

        Комбобокс может не быть атрибутом окна — тогда только вид
        буфера в _acc_entries решает накопление, текст пропускаем.
        """
        combo = getattr(self, f'trc_{t}_acc', None)
        if combo is not None:
            combo.setCurrentText(text)

    def _m3_snd_sweep1(self) -> None:
        """Служебная развёртка: один кадр для фазы ожидания."""
        seq = self._m3_snd_seq
        seq['outstanding'] = seq.get('outstanding', 0) + 1
        seq['fresh'] = 1
        self._trace_worker.send_command('sweep_batch:1')

    def _m3_snd_batch(self, n: int) -> None:
        """Пакет развёрток; done одной пачки завершает её."""
        seq = self._m3_snd_seq
        n = int(n)
        seq['outstanding'] = seq.get('outstanding', 0) + 1
        seq['fresh'] = n
        self._trace_worker.send_command(f'sweep_batch:{n}')

    def _m3_snd_set_single(self) -> None:
        """Развёртка в Single — один раз на прогон, перед первой пачкой.

        Кадры фаз on/off идут только по явным развёрткам sweep_batch:1:
        темп накопления задаёт время развёртки прибора, а не темп
        Continuous — 10 накоплений остаются 10 развёртками при любом
        спане.
        """
        seq = self._m3_snd_seq
        if seq.get('single'):
            return
        self._send_cmd('sweep_mode:single')
        self._set_checked(self.radio_single, True)
        self._set_checked(self.radio_count, False)
        self._update_sweep_init()
        seq['single'] = True

    def _m3_snd_audio_freq(self, hz: float) -> None:
        """Частота звука — в поле tb_freq_sin: сигнал поля ведёт
        генератор НЧ тем же путём, что ручной ввод."""
        self.tb_freq_sin.setValue(hz)

    def _m3_snd_audio_output(self, on: bool) -> None:
        """Вкл/выкл НЧ — как кнопка «Вкл»: визуал кнопки + обработчик.

        clicked от программного setChecked не срабатывает — обработчик
        зовём явно (конвенция SingenMixin).
        """
        self.but_sound_on.setChecked(on)
        self.on_singen_output_changed(on)
