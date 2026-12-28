"""Миксин: секция «Метод измерений 4» — измерения по списку носителей.

Полная копия логики Method3MeasMixin с отличиями протокола прогона:

- триггер-режим не используется (звук — только от НЧ-генератора);
- строка таблицы звуков — звуковой ДИАПАЗОН (начало, конец, значение,
  шаг), а не одиночный тон. Цикл по строке: центровка носителя — один
  раз в начале (шаги 1–5 метода 3), далее на строку: спан
  анализатора = 3 × конечная частота звука строки, вертикальные
  области «Линии» (4·RBW) выставляются сразу на границы строки и стоят
  на месте весь цикл строки — спан и несущая не перестраиваются;
- со звуком: тон на начальной частоте строки → N развёрток Трассы 1
  → не выключая звука, тон + шаг → снова N развёрток — до конечной
  частоты строки включительно. После каждого пакета — максимум
  Трассы 1 в двух областях строки; Usn строки — максимум по всем
  точкам, f_at_max — частота, где он снят;
- шумовой пакет Трассы 2 (настройки N) выполняется в начале строки,
  без звука, после центровки — и замораживается в Hold; Un снимается
  с него в конце строки на частоте максимума Usn;
- запись строки: значение — в первый столбец, Usn/Un — во второй
  и третий; снимок экрана с именем по «значению» строки;
- файл результата: все три столбца таблицы, Usn/Un — из dBm в мкВ
  (4 знака после запятой, десятичная запятая); Usn < Un — вместо
  Usn пишется Un. Критерий в файле не участвует.
"""
import json
import math
import os
import time
from datetime import datetime

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (QAbstractItemDelegate, QAbstractItemView,
                             QFileDialog, QListWidgetItem, QMessageBox,
                             QTableWidgetItem)
from pyqtgraph.exporters import ImageExporter

from constants import MARKER_TRACES, TRACE_ACC, TRACE_HOLD, TRACE_OFF, TRACE_ON
from gui.mixins.methods.method3_meas import (_M3_SND_ACC_RU,
                                             _M3_SND_AUD_ON_WAIT_MS,
                                             _M3_SND_SETTLE_MS,
                                             _M3_SND_STALL_MS, _M3_SND_SWEEPS)
from gui.mixins.methods.method3_scan import M3_PING_SPAN_HZ
from gui.styles import Style, plot_export_color

_CENTER = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter


class Method4MeasMixin:
    """Миксин: секция «Метод измерений 4» — измерения по списку."""

    _NUM = 4          # номер метода
    _PREFIX = 'm4'    # префикс ключей виджетов секции

    # ------------------------------------------------------------------
    # Хелперы
    # ------------------------------------------------------------------

    def _msec(self):
        """Секция этого метода на окне."""
        return getattr(self.win, f'sec_method_{self._NUM}')

    def _mw(self, key: str):
        """Виджет секции по короткому имени ('snd_play', 'scan_start')."""
        return self._msec().widgets[f'{self._PREFIX}_{key}']

    def _mk(self, key: str) -> str:
        """Полное имя ключа виджета ('snd_select' → 'm4_snd_select')."""
        return f'{self._PREFIX}_{key}'

    def _mtitle(self) -> str:
        from gui.mixins.methods.settings import NAMES_METHODS
        return NAMES_METHODS.get(f'name_{self._NUM}',
                                 f'Метод измерений {self._NUM}')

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
        freq = float(round(freq))   # носители — всегда целые МГц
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
        Значения округляются до целых МГц — носители всегда целые.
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

        hz — герцы от FreqLineEdit; в список и данные — МГц (целые).
        Дубликат в списке — строка убирается и сообщается. После записи
        строка теряет признак редактируемости и выделяется — таблица
        звуков показывает её данные.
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

        Столбец 0 — нередактируемый: значения строк (частоты, Гц)
        едины для всех носителей. Столбцы 1–2 — данные носителя
        (Usn, Un); без носителя — пустые.
        """
        st = self._m3_sounds_table
        self._m3_suppress = True
        st.setRowCount(0)
        rows = (self._m3_carrier_data.get(carrier)
                if carrier is not None else None)
        for r, f in enumerate(self._m3_sounds):
            st.insertRow(r)
            it = QTableWidgetItem(self._m3_snd_fmt(f))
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
        элемента. Формат совпадает с _m3_read_freq_file — сохранённый
        список загружается без потерь.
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
               'Причина: не по всем строкам есть измерения, '
               'либо файл не записан.')
        QMessageBox.information(self.win, 'Сохранение результатов', msg)

    def _m3_snd_result_ext(self) -> str:
        """Расширение файлов результата: из self._mcfg,
        при отсутствии — '.txt'."""
        ext = self._mcfg.get('extension_result', '.txt')
        return ext if ext.startswith('.') else '.' + ext

    @staticmethod
    def _m4_dbm_to_uv(dbm: float) -> float:
        """Уровень в мкВ: U = 10**(0.05·(P_dBm + 107))."""
        return 10.0 ** (0.05 * (dbm + 107.0))

    def _m3_snd_write_result(self, f_nom: float) -> str | None:
        """Записать файл результата носителя f_nom. Имя файла или None.

        None — у носителя есть строки без обоих измерений: файл целиком
        не записывается (данные неполны). Формат: первая строка —
        METHOD4['header_table_file'], далее по строкам таблицы звуков
        ВСЕ ТРИ столбца: значение (первый столбец, Гц), Usn и Un,
        переведённые из dBm в мкВ с четырьмя знаками после запятой.
        Если Usn меньше Un — в файл вместо Usn пишется значение Un.
        Критерий в файле не участвует. Десятичный разделитель — запятая,
        разделитель столбцов — табуляция.
        """
        from gui.mixins.methods.settings import METHOD4
        data = self._m3_carrier_data.get(f_nom)
        if data is None:
            return None
        # Полные измерения по всем строкам — обязательное условие файла
        if any(on is None or off is None or on != on or off != off
               for on, off in data):
            return None

        lines: list[str] = [METHOD4.get('header_table_file', '')]
        for r, (usn, un) in enumerate(data):
            if usn < un:
                usn = un   # сигнал не ниже шума: в Usn пишется Un
            lines.append(
                f'{self._m3_snd_fmt(self._m3_sounds[r])}\t'
                f'{self._m4_dbm_to_uv(usn):.4f}\t'
                f'{self._m4_dbm_to_uv(un):.4f}\n'.replace('.', ','))

        path = os.path.join(
            self.work_dir(), self._m3_snd_dir,
            f'{f_nom:g}' + self._m3_snd_result_ext())
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as file:
                for ln in lines:
                    file.write(ln)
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

        Вызывается в _m4_read_off_row: Трасса 1 в Hold (Usn последней
        точки), Трасса 2 в Hold (Un) — на графике обе кривые, маркер
        на частоте максимума Usn. Оба файла — в
        '_M3_SND_DIR/ScreenShots', имена '<носитель МГц> MHz_<значение
        строки Гц> Hz' — перезаписываются свежим прогоном. Размер PNG
        фиксированный 1200×800. JSON — полный снимок экрана штатным
        конвейером экспорта плюс поля метода 4. Ошибка сохранения не
        роняет прогон — печатается в консоль, измерение продолжается.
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
            # + поля метода 4 (загрузчик их игнорирует, записи — нет)
            row = self._m3_carrier_data[
                seq['carriers'][seq['ci']]][seq['si']]
            rec = self._build_json_payload(self._collect_export_data())
            rec['carrier_mhz'] = f_nom
            rec['sound_hz'] = f_snd
            rec['snd_lo_hz'] = seq.get('snd_lo')
            rec['snd_hi_hz'] = seq.get('snd_hi')
            rec['cf_hz'] = seq.get('cf_hz')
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
            print(f'[M4SND] snapshot не сохранён: {e}')

    @staticmethod
    def _m3_snd_shot_name(f_nom: float, f_snd: float) -> str:
        """Имя пары файлов снимка: '<носитель МГц> MHz_<звук Гц> Hz'."""
        return f'{int(round(f_nom))} MHz_{int(round(f_snd))} Hz'

    def _m3_sounds_double_clicked(self, row: int, col: int) -> None:
        """Двойной клик по значению в таблице звуков: снимок — на полотно.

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
        ВЧ — на номинал через штатный обработчик rf_freq. Далее по
        каждой строке таблицы звуков (звуковому диапазону): спан
        анализатора = 3 × конечная частота звука строки, области
        «Линии» встают на границы строки; Звук отсутствует,
        пакет Трассы 2 (настройки N), ставится в hold; затем тон —
        на начальную частоту строки, пакет Трассы 1 (звук включён);
        не выключая звука, тон + шаг — снова пакет, до конечной частоты строки;
        максимум Трассы 1 в областях строки — Usn. Un на той же частоте,
        но по Трассе 2. Спан и несущая внутри строки не перестраиваются.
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
        if any(not r['tones'] for r in self._m4_rows):
            QMessageBox.information(
                self.win, self._mtitle(),
                'В настройках есть диапазон звуков без точек перестройки '
                '(проверьте начало, конец и шаг в METHOD4).')
            return
        if getattr(self, '_rfgen', None) is None:
            QMessageBox.information(
                self.win, self._mtitle(),
                'Подключите генератор ВЧ — и повторите запуск.')
            return

        # Области строки 4·RBW и максимум считаются по RBW — тот же
        # источник, что у _m3_point_delta скана
        rbw_hz = getattr(self, '_rbw_hz', None)
        if rbw_hz is None or rbw_hz <= 0:
            QMessageBox.information(self.win, self._mtitle(),
                                    'Не удалось определить RBW анализатора.')
            return

        w = self._msec().widgets
        # Список носителей прогона: с чекбоксом «Select» — выделенные
        # в списке частоты (в порядке следования), без него — все
        if w[self._PREFIX + '_snd_select'].isChecked():
            sel_rows = sorted(
                {i.row() for i in self._m3_sounds_list.selectedIndexes()})
            sel_rows = [r for r in sel_rows
                        if 0 <= r < len(self._m3_carriers)]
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
        # Источник звука — выбранная радиокнопка секции генератора НЧ.
        # Уровень — из tb_lvl_sound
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
            # Параметры строки метода 4: границы диапазона, точки тона
            'snd_lo': None, 'snd_hi': None,
            'tones': [], 'ti': 0,
            'usn_max': None,   # максимум Usn по точкам текущей строки
            'f_at_max': None,  # частота максимума Usn (для Un и маркера)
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
        """Маркер М1 — на Трассу 1, на частоту снятого значения
        (ставится до снимка PNG — виден на скриншоте).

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
        Звук <Fн> - <Fк> Гц». До первой строки (snd_lo не задан) —
        только частота. setTitle у plotItem: экспорт PNG рендерит
        plotItem, заголовок гарантированно попадает в снимок."""
        seq = self._m3_snd_seq
        f_nom = int(round(seq['carriers'][seq['ci']]))
        lo, hi = seq.get('snd_lo'), seq.get('snd_hi')
        if lo is None or hi is None:
            self.plotWidget.plotItem.setTitle(f'Частота {f_nom} МГц')
            return
        self.plotWidget.plotItem.setTitle(
            f'Частота {f_nom} МГц, Звук {lo:g} - {hi:g} Гц')

    def _m3_snd_stop_clicked(self) -> None:
        """Стоп прогона — тот же эффект, что повторный клик по «Запуск»."""
        if self._m3_snd_seq is None:
            return
        self._m3_snd_finish(done=False)

    def _m3_snd_lock_ui(self, locked: bool) -> None:
        """Замок на время прогона: скан-контролы, список, таблица, кнопки.

        Кнопка «Запуск» остаётся активной — она же «Стоп»: иконка
        меняется play.png ↔ stop.png без надписей.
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
        for short in ('snd_s_count', 'snd_n_acc',
                      'snd_n_count', 'snd_select', 'snd_type'):
            w = self._msec().widgets.get(self._mk(short))
            if w is not None:
                w.setEnabled(not locked)
        self._m3_snd_btn_play.setToolTip(
            'Остановить прогон измерений' if locked
            else 'Запуск измерения по списку')
        # but_rfgen_out блокируется всегда (генератор ВЧ выключать
        # посреди прогона нельзя); триггерные контролы метод 4 не
        # использует, но блокировать их безвредно — держим как есть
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
        прошлого окна и центрует мимо. Центровка выполняется ОДИН раз
        на носителя — дальше до конца носителя частота не меняется.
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
        seq['stamp'] = time.monotonic()
        self._m3_snd_sweep1()
        self._m3_snd_title_set()
        self.on_rfgen_freq_changed(f_nom * 1e6)

    def _m4_row_start(self, si: int) -> None:
        """Начать строку si: спан 3 × Fк, области «Линии», затем звук.

        Строка — звуковой диапазон self._m4_rows[si]. Спан анализатора
        = 3 × конечная частота звука строки; несущая не трогается —
        центр остаётся там, где его поставила центровка носителя.
        Области «Линии» (4·RBW) выставляются сразу на границы строки
        и стоят на месте весь цикл строки. Порядок: спан — служебная
        развёртка с проверкой окна (span_check) — звук на начальную
        частоту строки — выдержка — пакет Трассы 1.
        """
        seq = self._m3_snd_seq
        row = self._m4_rows[si]
        seq['si'] = si
        self._m4_set_row_highlight(si)
        seq['snd_lo'], seq['snd_hi'] = row['lo'], row['hi']
        seq['tones'], seq['ti'] = row['tones'], 0
        seq['usn_max'] = None
        seq['f_at_max'] = None
        seq['on_cleared'] = False   # буфер трассы 1 очистится первым пакетом
        seq['noise_done'] = False   # шумовой пакет строки ещё не выполнен
        seq['span_hz'] = 3.0 * row['hi']    # спан строки: 3 × Fк
        seq['cur_span_hz'] = seq['span_hz']
        self._m3_snd_trace(1, TRACE_ON)
        self._m3_snd_trace(2, TRACE_OFF)
        self._send_cmd(f'set_span:{seq["span_hz"]:.0f}')
        self._m3_snd_title_set()
        seq['phase'] = 'span_check'     # кадр развёртки проверит окно
        seq['tries'] = 0
        seq['stamp'] = time.monotonic()
        self._m3_snd_sweep1()

    def _m4_span_check_frame(self, state, seq: dict) -> None:
        """Кадр проверки окна строки: спан применился? — затем центровка.

        Окно 3·Fк подтверждено — пик несущей ставится в центр окна
        (set_cf), выдержка, контрольная развёртка span2. Чужое окно —
        доборка (до 3 попыток, дальше центруем по текущему кадру);
        трасса пуста — идём с прежним центром.
        """
        bf, levels = self._m3_snd_frame_arrays(state)
        if bf is None or levels is None or not np.isfinite(levels).any():
            self._m4_row_noise_start(seq)
            return
        if self._m3_snd_window_bad(state, seq, seq.get('span_hz')):
            seq['tries'] = seq.get('tries', 0) + 1
            if seq['tries'] <= 3:
                self._send_cmd(f'set_span:{seq["span_hz"]:.0f}')
                self._m3_snd_sweep1()
                return
            # Спан так и не применился — центруем по текущему кадру
        i = int(np.nanargmax(levels))
        seq['cf_hz'] = float(bf[i])
        self._send_cmd(f'set_cf:{seq["cf_hz"]:.0f}')
        seq['phase'] = 'span_wait'
        seq['stamp'] = time.monotonic()
        QTimer.singleShot(_M3_SND_SETTLE_MS,
                          lambda s=seq: self._m4_span2_ready(s))

    def _m4_span2_ready(self, seq) -> None:
        """Выдержка после центровки истекла: контрольная развёртка."""
        if seq is None or seq is not self._m3_snd_seq:
            return
        seq['phase'] = 'span2'
        seq['stamp'] = time.monotonic()
        self._m3_snd_sweep1()

    def _m4_span2_frame(self, state, seq: dict) -> None:
        """Контрольный кадр после центровки: пик в центре окна — звук.

        Пик в пределах max(бин + 1 Гц, пол-RBW) от центра окна — звук
        на начальную частоту строки. Иначе — повтор (лимит 3, общий
        с проверкой окна), дальше с текущим центром.
        """
        bf, levels = self._m3_snd_frame_arrays(state)
        if bf is None or levels is None or not np.isfinite(levels).any():
            self._m4_row_noise_start(seq)
            return
        if self._m3_snd_window_bad(state, seq, seq.get('span_hz')):
            seq['tries'] = seq.get('tries', 0) + 1
            if seq['tries'] <= 3:
                self._send_cmd(f'set_span:{seq["span_hz"]:.0f}')
                self._m3_snd_sweep1()
                return
        i = int(np.nanargmax(levels))
        peak = float(bf[i])
        center = 0.5 * (bf[0] + bf[-1])
        bin_hz = float(bf[-1] - bf[0]) / max(len(bf) - 1, 1)
        seq['cf_hz'] = center   # фактический центр окна — в математику полос
        if abs(peak - center) <= max(bin_hz + 1.0, 0.5 * seq['rbw_hz']):
            self._m4_row_noise_start(seq)
            return
        seq['tries'] = seq.get('tries', 0) + 1
        if seq['tries'] > 3:
            self._m4_row_noise_start(seq)
            return
        self._send_cmd(f'set_cf:{peak:.0f}')
        seq['phase'] = 'span_wait'
        seq['stamp'] = time.monotonic()
        QTimer.singleShot(_M3_SND_SETTLE_MS,
                          lambda s=seq: self._m4_span2_ready(s))

    def _m4_row_sound_start(self, seq: dict) -> None:
        """Звуковая часть строки: тон на начальную частоту,
        включение звука, выдержка, первый пакет Трассы 1."""
        self._m3_snd_audio_freq(seq['tones'][0])
        self._m3_snd_audio_output(True)
        if not self._singen_playing:
            # Старт источника не удался — автомат дальше мерит тишину:
            # останавливаем прогон (сообщение уже показал обработчик)
            self._m3_snd_finish(done=False)
            return
        QTimer.singleShot(_M3_SND_AUD_ON_WAIT_MS,
                          lambda s=seq: self._m3_snd_start_packet('on', s))

    def _m4_row_noise_start(self, seq: dict) -> None:
        """Шумовой пакет строки: трасса 1 замораживается (её буфер
        не должен копить шумовые кадры), трасса 2 — ON (очистка и
        накопление, настройки N) без звука. После пакета — Hold,
        звуковая часть строки."""
        self._m3_update_sin_regions()   # окно и центр уже верные
        seq['noise_done'] = False
        self._m3_snd_trace(1, TRACE_HOLD)
        self._m3_snd_start_packet('off', seq)

    def _m3_snd_start_packet(self, phase: str, seq: dict) -> None:
        """Пакет накопления: N развёрток, агрегат — буфером.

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
            self._m3_snd_trace(2, TRACE_ON)
            trc = 2
            self._m3_snd_set_acc_combo(trc, kind)
            self._acc_clear(trc)               # шум: один пакет на строку
            self._acc_entries()[trc]['kind'] = kind
        else:
            seq['phase'] = 'sweep_on'
            trc = 1
            self._m3_snd_set_acc_combo(trc, kind)
            self._acc_entries()[trc]['kind'] = kind
            self._m3_snd_trace(2, TRACE_HOLD)   # шумовая трасса замирает
            if not seq.get('on_cleared'):
                # Первый пакет строки: трасса 1 — в ON (очистка и старт
                # накопления на весь диапазон перестройки тона).
                # Повторный переход HOLD→ON обнуляет накопленное —
                # поэтому на последующих пакетах режим НЕ трогается:
                # трасса продолжает дописываться, идут только развёртки
                self._m3_snd_trace(1, TRACE_ON)
                self._acc_clear(trc)
                seq['on_cleared'] = True
        self._m3_acc_prog.start(n_sw)
        self._m3_snd_batch(n_sw)

    def _m3_snd_on_frame(self, state) -> None:
        """Кадром фазы считается только кадр из пачки (метка 'fresh').

        Опросные кадры воркера (Continuous-цикл) приходят без привязки
        к завершению развёртки и в Single несут несогласованную сетку —
        все фазы судят только свежие кадры. Пинг: пик несущей — в центр
        анализатора (шаги 3–4). span_check→span2: подтверждение окна
        строки и повторная точная центровка несущей на новом окне.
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
        elif seq['phase'] == 'span_check':
            self._m4_span_check_frame(state, seq)
        elif seq['phase'] == 'span2':
            self._m4_span2_frame(state, seq)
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
        """Кадр шага 5: центр подтверждён — к первой строке звуков.

        Пик в пределах max(бин + 1 Гц, пол-RBW) от центра окна — идём
        дальше. Иначе — повтор шагов 4–5 (лимит 3), дальше с текущим
        центром. После центровки — первая строка таблицы звуков:
        _m4_row_start(0). Повторной центровки по звуку в методе 4 нет.
        """
        bf, levels = self._m3_snd_frame_arrays(state)
        if bf is None or levels is None or not np.isfinite(levels).any():
            self._m4_row_start(0)
            return
        width = float(bf[-1] - bf[0])
        expect = seq.get('cur_span_hz')
        if self._m3_snd_window_bad(state, seq, expect):
            seq['tries'] = seq.get('tries', 0) + 1
            if seq['tries'] <= 3:
                self._m3_snd_sweep1()
            else:
                self._m4_row_start(0)
            return
        i = int(np.nanargmax(levels))
        peak = float(bf[i])
        center = 0.5 * (bf[0] + bf[-1])
        bin_hz = width / max(len(bf) - 1, 1)
        seq['cf_hz'] = center   # фактический центр окна — в математику полос
        if abs(peak - center) <= max(bin_hz + 1.0, 0.5 * seq['rbw_hz']):
            self._m4_row_start(0)
            return
        seq['tries'] = seq.get('tries', 0) + 1
        if seq['tries'] > 3:
            self._m4_row_start(0)
            return
        self._send_cmd(f'set_cf:{peak:.0f}')
        self._m3_snd_ping2_arm(seq)

    def _m4_read_on_row(self) -> None:
        """Пакет Трассы 1 точки завершён: максимум в областях строки.

        Агрегат накопленной трассы 1 по настройке S в двух областях
        текущей строки; промежуточных записей в таблицу нет — Usn и Un
        вносятся одной записью в конце строки. Затем — следующий тон
        (+ шаг, без выключения звука, без смены спана и несущей) или
        конец диапазона: звук выключается — чтение строки.
        """
        seq = self._m3_snd_seq
        seq['phase'] = 'pause_on'
        seq['stamp'] = time.monotonic()
        freqs, levels = self._trace_data_for_peak(2)
        if freqs is not None and levels is not None and len(levels):
            v, f = self._m4_band_value(np.asarray(freqs, dtype=float),
                                       np.asarray(levels, dtype=float),
                                       seq)
            if v is not None and (seq['usn_max'] is None
                                  or v > seq['usn_max']):
                seq['usn_max'] = v
                seq['f_at_max'] = f
        else:
            seq['bf'] = None
        seq['ti'] += 1
        if seq['ti'] < len(seq['tones']):
            # Следующая точка: звук НЕ выключается, спан и несущая
            # не меняются — только частота тона и новый пакет
            self._m3_snd_audio_freq(seq['tones'][seq['ti']])
            QTimer.singleShot(_M3_SND_AUD_ON_WAIT_MS,
                              lambda s=seq: self._m3_snd_start_packet('on', s))
            return
        # Диапазон пройден: звук выключить, выдержка — и чтение строки.
        # Un уже накоплен: трасса 2 в Hold с начала строки
        self._m3_snd_audio_output(False)
        QTimer.singleShot(_M3_SND_AUD_ON_WAIT_MS,
                          lambda: self._m4_read_off_row())

    def _m4_read_off_row(self) -> None:
        """Пакет Трассы 2 строки завершён: Hold.

        Un — значение накопленной Трассы 2 на частоте, где снят
        максимум Usn (ближайший бин сетки к f_at_max). После записи —
        трасса 1 возвращается в Hold (кривая Usn на графике), маркер —
        на f_at_max, снимок PNG+JSON с именем по значению строки.
        """
        seq = self._m3_snd_seq
        if seq is None:
            return   # прогон остановлен, пока шла выдержка
        seq['phase'] = 'pause_off'
        seq['stamp'] = time.monotonic()
        self._m3_snd_trace(2, TRACE_HOLD)
        freqs, levels = self._trace_data_for_peak(3)
        un = float('nan')
        f_max = seq.get('f_at_max')
        if freqs is not None and levels is not None and len(levels) \
                and f_max is not None:
            bf = np.asarray(freqs, dtype=float)
            lv = np.asarray(levels, dtype=float)
            seq['bf'] = bf
            i = int(np.nanargmin(np.abs(bf - f_max)))
            if lv[i] == lv[i]:   # не NaN
                un = float(lv[i])
        else:
            seq['bf'] = None
        # Запись строки: Usn (максимум по всем точкам) и Un
        usn = seq.get('usn_max')
        # f_nom = seq['carriers'][seq['ci']]
        # row_idx = seq['si']
        # self._m3_carrier_data[f_nom][row_idx] = [
        #     None if usn is None or usn != usn else round(usn, 2),
        #     None if un != un else round(un, 2),
        # ]
        self._m4_write_row_cells(usn, un)
        # Трасса 1 — Hold: кривая Usn снова на графике (для снимка)
        self._m3_snd_trace(1, TRACE_HOLD)
        if f_max is not None:
            self._m3_snd_marker_to_sideband(f_max)
        self._m3_snd_snapshot()
        # Следующая строка или следующий носитель
        seq['si'] += 1
        if seq['si'] < len(self._m3_sounds):
            self._m4_row_start(seq['si'])
            return
        seq['ci'] += 1
        if seq['ci'] < len(seq['carriers']):
            # Шаги 18–19 протокола на границе носителей: звук уже
            # выключен (гаснет в конце каждой строки), трассы — off,
            # основная трасса — на график
            self._m3_snd_trace(1, TRACE_OFF)
            self._m3_snd_trace(2, TRACE_OFF)
            chk = getattr(self, 'chk_main_visible', None)
            if chk is not None:
                chk.setChecked(True)
            self._m3_snd_carrier(seq['ci'])
            return
        self._m3_snd_finish(done=True)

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
            if not seq.get('noise_done'):
                # Шумовой пакет строки завершён: трасса 2 — Hold,
                # Un снимем с неё в конце строки на f_at_max
                self._m3_snd_trace(2, TRACE_HOLD)
                seq['noise_done'] = True
                self._m4_row_sound_start(seq)
                return
            self._m4_read_off_row()
            return
        elif seq['phase'] == 'sweep_on':
            self._m4_read_on_row()

    # ------------------------------------------------------------------
    # Математика областей строки и запись ячеек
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
                print(f'[M4SND] прибор отдаёт span {rep_hz:.0f} Гц '
                      f'вместо ожидаемых {expect:.0f} Гц')
            return bad
        bf = getattr(state, 'freqs', None)
        if bf is None or not len(bf):
            return False
        width = float(bf[-1] - bf[0])
        return abs(width - expect) > 0.05 * expect

    def _m4_band_value(self, freqs: np.ndarray, levels: np.ndarray,
                       seq: dict) -> tuple[float | None, float | None]:
        """Значение точки строки: агрегат Трассы 1 в двух областях строки.

        Области — от центра окна (несущей, seq['cf_hz']) на границы
        звукового диапазона строки (seq['snd_lo']/'snd_hi') с полушириной
        2·RBW. Левая: [Fнс − Fк − 2·RBW, Fнс − Fн + 2·RBW]; правая:
        [Fнс + Fн − 2·RBW, Fнс + Fк + 2·RBW]. Агрегат — по настройке S
        (max/min/aver) отдельно в каждой области; берётся лучшая
        (для max — большая, для min — меньшая, для aver — большая).
        Возврат: (значение, частота бина максимума области) — частота
        нужна для Un и маркера; для aver — бин максимума области.
        """
        lo, hi = seq.get('snd_lo'), seq.get('snd_hi')
        fc = seq.get('cf_hz')
        rbw = seq['rbw_hz']
        if lo is None or hi is None or fc is None:
            return None, None
        half = 2.0 * rbw
        # Агрегат больше — лучше (Usn — максимальный уровень сигнала);
        # для вида 'min' сравнение инвертируется
        s_kind = seq.get('s_kind', 'max')
        best = None   # (значение, частота)
        for b_lo, b_hi in ((fc - hi - half, fc - lo + half),
                           (fc + lo - half, fc + hi + half)):
            sel = (freqs >= b_lo) & (freqs <= b_hi)
            if not sel.any():
                continue
            vals = levels[sel]
            sub = freqs[sel]
            ok = np.isfinite(vals)
            if not ok.any():
                continue
            vals, sub = vals[ok], sub[ok]
            agg = self._m3_snd_agg(vals, s_kind)
            if s_kind == 'max':
                i = int(np.argmax(vals))
            elif s_kind == 'min':
                i = int(np.argmin(vals))
            else:
                i = int(np.argmin(np.abs(vals - agg)))
            better = (best is None
                      or (agg > best[0] if s_kind != 'min'
                          else agg < best[0]))
            if better:
                best = (agg, float(sub[i]))
        return best if best is not None else (None, None)

    def _m4_write_row_cells(self, usn: float | None,
                            un: float | None) -> None:
        """Записать ячейки текущей строки: 1 — Usn, 2 — Un.

        Значение округляется до 0,01 дБ сразу при записи — память,
        таблица и JSON получают одну и ту же величину. Запись под
        глушителем: itemChanged не должен трактовать её как
        пользовательскую правку. None/NaN — пустая ячейка.
        """
        seq = self._m3_snd_seq
        f_nom = seq['carriers'][seq['ci']]
        if usn is not None and usn == usn:
            usn = round(usn, 2)
        if un is not None and un == un:
            un = round(un, 2)
        self._m3_carrier_data[f_nom][seq['si']][0] = usn
        if un is not None:
            self._m3_carrier_data[f_nom][seq['si']][1] = un
        t = self._m3_sounds_table
        if 0 <= seq['si'] < t.rowCount():
            self._m3_suppress = True
            for col, v in ((1, usn), (2, un)):
                txt = '' if v is None or v != v else f'{v:.2f}'
                it = t.item(seq['si'], col)
                if it is None:
                    it = QTableWidgetItem()
                    it.setTextAlignment(_CENTER)
                    t.setItem(seq['si'], col, it)
                it.setText(txt)
            self._m3_suppress = False

    def _m4_set_row_highlight(self, row: int | None) -> None:
        """Подсветить измеряемую строку таблицы мягким жёлтым
        (None — снять) и прокрутить к ней, если она вне видимой области.
        Аналог _m2_set_row_highlight метода 2."""
        t = self._m3_sounds_table
        hl = getattr(self, '_m4_hl_row', None)
        if hl is not None and hl < t.rowCount():
            for c in range(3):
                it = t.item(hl, c)
                if it is not None:
                    it.setData(Qt.ItemDataRole.BackgroundRole, None)
        self._m4_hl_row = None
        if row is None or row >= t.rowCount():
            return
        brush = QBrush(QColor(Style.M1_ROW_HIGHLIGHT))
        for c in range(3):
            it = t.item(row, c)
            if it is not None:
                it.setData(Qt.ItemDataRole.BackgroundRole, brush)
        self._m4_hl_row = row
        it0 = t.item(row, 0)
        if it0 is not None:
            t.scrollToItem(it0, QAbstractItemView.ScrollHint.EnsureVisible)

    def _m3_snd_agg(self, vals: np.ndarray, kind: str) -> float:
        """Агрегат области по виду накопления: max/min/aver."""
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
        self._m3_snd_trig = False
        wd = seq.get('wd')
        self._m4_set_row_highlight(None)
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
        """Кадры не приходят дольше stall_ms — остановить прогон.

        Метка seq['stamp'] обновляется на каждом кадре и каждой смене
        фазы, поэтому выдержки не считаются затишьем.
        """
        seq = self._m3_snd_seq
        if seq is None:
            return
        if time.monotonic() - seq['stamp'] > seq['stall_ms'] / 1000:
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
