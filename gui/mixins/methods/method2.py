import json
import os
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame,
                             QHBoxLayout, QHeaderView, QMessageBox,
                             QSizePolicy, QTableWidget, QTableWidgetItem)

from constants import (ADD_TRACE_MODE, DETECTORS_FSVA, TRACE_ACC, TRACE_HOLD,
                       TRACE_OFF, TRACE_ON)
from gui.controls.acc_progress import AccProgress
from gui.controls.methods.method_2 import SECTION_M2_BOTTOM
from gui.mixins.methods.settings import METHOD2, NAMES_METHODS
from gui.styles import M1_ROW_H, M2_HDR_H, M2_IND_COLORS, Style

# ------------------------------------------------------------------
# Константы и вспомогательные функции метода 2
# ------------------------------------------------------------------
_M2_MODE_KEYS = ('mode1', 'mode2', 'mode3')
_M2_POS_KEYS = ('m2_pos0', 'm2_pos1', 'm2_pos2')
_M2_TITLE = NAMES_METHODS.get('name_2', 'Метод измерений 2')


def _m2_pos_texts(mode: str) -> list[str]:
    """Тексты радиокнопок «Положение» для режима mode."""
    return METHOD2['pos_mode_3' if mode == 'mode3' else 'pos_mode_1_2']


def _m2_is_filled(v: str) -> bool:
    """Ячейка с данными: непустая и не нулевая.

    '0', '0.00' (и '0,00' на всякий случай) — тоже пусто: правило
    сохранения пишет в файл 0 вместо пустой ячейки.
    """
    if not v:
        return False
    try:
        return float(v.replace(',', '.')) != 0.0
    except ValueError:
        return True


class Method2Mixin:
    """Миксин: секция «Метод измерений 2» — таблица результатов.

    Предполагается, что у окна есть:
    - self.sec_method_2 (PanelsMixin._create_method_sections);
    - self.work_dir (WorkDirMixin).

    Хранилище _m2_data: ключ (режим, положение) → список строк
    [значение колонки 1, значение колонки 2] в формате отображения
    ('' — данных нет). Первый столбец (freqs) — статический, в
    хранилище не входит и «Очистить» не затрагивается. «Очистить»
    действует только на текущий режим и положение.

    Сигналы подключаются вручную (_wire_m2_controls) — по образцу
    метода 1; перевод в scheme_signals можно сделать позже.
    """

    _M2_SEQ_CFG = {
        'S': dict(col=1, trace=1, rbw_key='m2_rbw_s',
                  title='Измерение СИГНАЛОВ',
                  done='Измерения сигналов завершены', gen=True),
        'N': dict(col=2, trace=2, rbw_key='m2_rbw_n',
                  title='Измерение ШУМОВ',
                  done='Измерения шумов завершены', gen=False),
    }
    _M2_GEN_SETTLE_MS = 100   # пауза после включения генератора до пакета
    _M2_FILE_COLS_12 = 13   # столбцов в файле режимов 1/2: частота + 12
    _M2_FILE_COLS_3 = 7     # столбцов в файле режима 3: частота + 6
    _M2_IND_H = 12          # обычная высота пиктограммы, px
    _M2_IND_ACTIVE_H = 15   # измеряемая: +3 px, нижний край на месте

    # ------------------------------------------------------------------
    # Сборка секции
    # ------------------------------------------------------------------
    def settings_method_2(self) -> None:
        """Собрать содержимое секции: верх, таблица, низ, привязки.

        Схема SECTION_M2 применена циклом панелей до этого вызова;
        таблица вставляется между её рядами и SECTION_M2_BOTTOM —
        поэтому нижняя схема применяется миксином.
        """
        self._m2_mode = 'mode1'
        self._m2_hl_row: int | None = None
        self._m2_pos = 0
        self._m2_data = {
            (mode, pos): [['', ''] for _ in METHOD2['freqs']]
            for mode in _M2_MODE_KEYS for pos in range(3)
        }
        self.sec_method_2.add_row_layout('', self._m2_build_indicator_row())
        self._m2_table = QTableWidget(len(METHOD2['freqs']), 3)
        self._setup_m2_table()
        self.sec_method_2.add_row_layout('', self._m2_table)
        self.sec_method_2.add_inputs(SECTION_M2_BOTTOM)
        self._m2_acc_prog = AccProgress(
            self.sec_method_2.widgets['m2_acc_count'])
        self._wire_m2_controls()
        self._m2_update_pos_texts()
        self._m2_refresh_table()

    # ------------------------------------------------------------------
    # Таблица и контролы
    # ------------------------------------------------------------------
    def _setup_m2_table(self) -> None:
        """Поведение таблицы: фиксированные строки, равные колонки."""
        t = self._m2_table
        t.setStyleSheet(Style.TABLE_BOX + '\n' + Style.TEXT_BOX)
        t.setSizePolicy(QSizePolicy.Policy.Expanding,
                        QSizePolicy.Policy.Expanding)
        # Правка разрешена только колонкам 2 и 3 (частота — константа);
        # редактор открывается двойным щелчком, F2 и набором с клавиатуры
        t.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                          | QAbstractItemView.EditTrigger.EditKeyPressed
                          | QAbstractItemView.EditTrigger.AnyKeyPressed)
        t.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        t.itemSelectionChanged.connect(self._m2_res_update_selection)
        t.cellClicked.connect(self._m2_freq_clicked)
        t.cellDoubleClicked.connect(self._m2_freq_double_clicked)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setHighlightSections(False)
        hh.setFixedHeight(M2_HDR_H)
        vh = t.verticalHeader()
        vh.setMinimumSectionSize(M1_ROW_H)
        vh.setDefaultSectionSize(M1_ROW_H)
        t.setMinimumHeight(464)
        align = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        for r, f in enumerate(METHOD2['freqs']):
            for c, text in enumerate((str(f), '', '')):
                it = QTableWidgetItem(text)
                it.setTextAlignment(align)
                if c == 0:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                t.setItem(r, c, it)
        # itemChanged подключаем ПОСЛЕ создания элементов: setItem сам
        # порождает itemChanged, а обработчик опирается на готовую таблицу
        t.itemChanged.connect(self._m2_item_changed)

    def _wire_m2_controls(self) -> None:
        """Подсказки и обработчики."""
        w = self.sec_method_2.widgets
        for key, tip in (
            ('m2_open', 'Загрузить результаты из файла'),
            ('m2_save', 'Сохранить результаты всех режимов (два файла)'),
            ('m2_clear', 'Очистить результаты текущих режима и положения'),
            ('m2_clear_all', 'Очистить результаты всех режимов и положений'),
            ('m2_s', 'Измерить сигналы'),
            ('m2_n', 'Измерить шумы'),
            ('m2_stop', 'Остановить измерения'),
            ('m2_rbw_s', 'RBW при измерении S'),
            ('m2_rbw_n', 'RBW при измерений N'),
            ('m2_det', 'Детектор при измерениях S и N'),
            ('m2_acc', 'Вид накопления трассы при измерении'),
            ('m2_acc_count', 'Количество накоплений при измерении'),
            ('m2_sel_only', 'Измерять только выделенные в таблице частоты'),
            ('m2_screens', 'Сохранять скриншот при измерении'),
        ):
            w[key].setToolTip(tip)
        w['m2_open'].clicked.connect(self._m2_open_clicked)
        w['m2_save'].clicked.connect(self._m2_save_clicked)
        w['m2_clear'].clicked.connect(self._m2_clear_clicked)
        w['m2_clear_all'].clicked.connect(self._m2_clear_all_clicked)
        w['m2_s'].clicked.connect(self._m2_s_clicked)
        w['m2_n'].clicked.connect(self._m2_n_clicked)
        w['m2_stop'].clicked.connect(self._m2_stop_clicked)
        # Радиогруппы: подключаю все кнопки с ранним выходом по False —
        # срабатывает только включаемая кнопка группы
        for key in _M2_MODE_KEYS:
            w[f'm2_{key}'].toggled.connect(self._m2_mode_toggled)
        for key in _M2_POS_KEYS:
            w[key].toggled.connect(self._m2_pos_toggled)

    # ------------------------------------------------------------------
    # Режим и положение
    # ------------------------------------------------------------------
    def _m2_mode_toggled(self, checked: bool) -> None:
        if not checked:
            return
        w = self.sec_method_2.widgets
        self._m2_mode = ('mode1' if w['m2_mode1'].isChecked()
                         else 'mode2' if w['m2_mode2'].isChecked()
                         else 'mode3')
        self._m2_update_pos_texts()
        self._m2_refresh_table()

    def _m2_pos_toggled(self, checked: bool) -> None:
        if not checked:
            return
        w = self.sec_method_2.widgets
        self._m2_pos = _M2_POS_KEYS.index(
            next(k for k in _M2_POS_KEYS if w[k].isChecked()))
        self._m2_refresh_table()

    def _m2_update_pos_texts(self) -> None:
        """Тексты радиокнопок «Положение» — по выбранному режиму."""
        w = self.sec_method_2.widgets
        for key, text in zip(_M2_POS_KEYS, _m2_pos_texts(self._m2_mode)):
            w[key].setText(text)

    @staticmethod
    def _m2_pos_text(mode: str, pos: int) -> str:
        """Текст положения: METHOD2['pos_mode_1_2'] для режимов 1/2,
        METHOD2['pos_mode_3'] для режима 3."""
        return (METHOD2['pos_mode_3'][pos] if mode == 'mode3'
                else METHOD2['pos_mode_1_2'][pos])

    # ------------------------------------------------------------------
    # Таблица: отображение и ручная правка
    # ------------------------------------------------------------------
    def _m2_refresh_table(self) -> None:
        """Заголовки и значения колонок 1/2 — из хранилища."""
        t = self._m2_table
        idx = _M2_MODE_KEYS.index(self._m2_mode) + 1
        t.setHorizontalHeaderLabels(METHOD2[f'header_table_{idx}'])
        t.blockSignals(True)
        for r, (v1, v2) in enumerate(self._m2_data[(self._m2_mode,
                                                    self._m2_pos)]):
            t.item(r, 1).setText(v1)
            t.item(r, 2).setText(v2)
        t.blockSignals(False)
        self._results_refresh()
        self._m2_update_indicators()

    def _m2_item_changed(self, item: QTableWidgetItem) -> None:
        """Правка ячейки колонок 2/3: разобрать ввод и записать в
        _m2_data. Пустое и нулевое — по общему правилу «данных нет».
        Нечисловое — тихий откат к прежнему значению."""
        col = item.column()
        if col == 0:
            return
        text = item.text().strip().replace(',', '.')
        value = ''
        if text:
            try:
                value = f'{float(text):.2f}'
            except ValueError:
                self._m2_refresh_table()   # откат: хранилище не менялось
                return
        key = (self._m2_mode, self._m2_pos)
        old = self._m2_data[key][item.row()][col - 1]
        if value == old:
            return   # ничего не поменялось (подсветка, чужие setText) — мимо
        self._m2_data[key][item.row()][col - 1] = value
        self._m2_refresh_table()

    def _m2_set_row_highlight(self, row: int | None) -> None:
        """Подсветить строку row мягким жёлтым (None — снять)."""
        t = self._m2_table
        if self._m2_hl_row is not None and self._m2_hl_row < t.rowCount():
            for c in range(3):
                it = t.item(self._m2_hl_row, c)
                if it is not None:
                    it.setData(Qt.ItemDataRole.BackgroundRole, None)
        self._m2_hl_row = None
        if row is None or row >= t.rowCount():
            return
        brush = QBrush(QColor(Style.M1_ROW_HIGHLIGHT))
        for c in range(3):
            it = t.item(row, c)
            if it is not None:
                it.setData(Qt.ItemDataRole.BackgroundRole, brush)
        self._m2_hl_row = row
        self._m2_res_update_selection()

    def _m2_delta_text(self, row: int) -> str:
        """«∆ = X dB» по строке: разница Usn − Un, два знака.

        Пустая строка — когда в колонке S или N нет данных по правилу
        _m2_is_filled (пусто или наш «нулевой» 0.00): разница неполных
        измерений — не число, а видимость числа.
        """
        v1, v2 = self._m2_data[(self._m2_mode, self._m2_pos)][row]
        if not (_m2_is_filled(v1) and _m2_is_filled(v2)):
            return ''
        d = float(v1.replace(',', '.')) - float(v2.replace(',', '.'))
        return f'∆ = {d:.2f} dB'

    # ------------------------------------------------------------------
    # Очистка
    # ------------------------------------------------------------------
    def _m2_clear_clicked(self) -> None:
        mode_name = METHOD2[self._m2_mode]
        pos_text = _m2_pos_texts(self._m2_mode)[self._m2_pos]
        if QMessageBox.question(
                self, 'Очистка результатов',
                f'Очистить результаты режима «{mode_name}», '
                f'положение «{pos_text}»?') \
                is not QMessageBox.StandardButton.Yes:
            return
        for row in self._m2_data[(self._m2_mode, self._m2_pos)]:
            row[0] = row[1] = ''
        self._m2_refresh_table()

    def _m2_clear_all_clicked(self) -> None:
        """Очистить результаты всех девяти таблиц (режимы × положения)."""
        if QMessageBox.question(
                self, 'Очистка результатов',
                'Очистить результаты ВСЕХ режимов и положений?\n'
                'Восстановить их можно только загрузкой файла.') \
                is not QMessageBox.StandardButton.Yes:
            return
        for rows in self._m2_data.values():
            for row in rows:
                row[0] = row[1] = ''
        self._m2_refresh_table()

    # ------------------------------------------------------------------
    # Загрузка файла
    # ------------------------------------------------------------------
    def _m2_open_clicked(self) -> None:
        """Загрузка результатов: все режимы и положения сразу.

        Файл распознаётся по ширине строк: 13 столбцов — файл режимов
        1 и 2, 7 столбцов — файл режима 3 (как их пишет _m2_write_txt).
        Значения распределяются по _m2_data всех режимов и положений
        по схеме сохранения; текущие режим/положение значения не имеют.
        """
        rows = self._m2_read_file()
        if not rows:
            return
        groups = (('mode1', 'mode2')
                  if len(rows[0]) == self._M2_FILE_COLS_12 else ('mode3',))
        layout = [(mode, col, pos)
                  for mode in groups
                  for col in (1, 2)
                  for pos in range(3)]
        for r, cells in enumerate(rows):
            for i, (mode, col, pos) in enumerate(layout):
                self._m2_data[(mode, pos)][r][col - 1] = cells[i + 1]
        self._m2_refresh_table()

    def _m2_read_file(self) -> list[list[str]]:
        """Выбрать и разобрать файл; [] — отмена или брак.

        Формат — как пишет _m2_write_txt: столбцы через \\t, полная
        ширина строки (13 или 7 столбцов), первая строка может быть
        заголовком. Кодировка utf-8 с откатом на cp1251.
        """
        path, _ = QFileDialog.getOpenFileName(
            self, 'Загрузка результатов', self.work_dir(),
            'Текст с разделителями (*.txt)')
        if not path:
            return []
        try:
            try:
                with open(path, encoding='utf-8') as f:
                    lines = f.read().splitlines()
            except UnicodeDecodeError:
                with open(path, encoding='cp1251') as f:
                    lines = f.read().splitlines()
        except OSError as exc:
            QMessageBox.warning(self, 'Загрузка результатов',
                                f'Файл не читается:\n{exc}')
            return []
        rows, width = [], None
        for i, ln in enumerate(lines):
            parsed = self._m2_parse_row(ln.split('\t'))
            if parsed is None:
                if i == 0:
                    continue   # строка заголовков — пропустить
                QMessageBox.warning(
                    self, 'Загрузка результатов',
                    f'Строка {i + 1}: частота и значения через табуляцию, '
                    'значения — числа или пустые ячейки.\n'
                    'Загрузка прервана.')
                return []
            if len(parsed) not in (self._M2_FILE_COLS_12,
                                   self._M2_FILE_COLS_3):
                QMessageBox.warning(
                    self, 'Загрузка результатов',
                    f'Строка {i + 1}: столбцов {len(parsed)}, а ожидается '
                    f'{self._M2_FILE_COLS_12} (файл режимов 1/2) или '
                    f'{self._M2_FILE_COLS_3} (файл режима 3).\n'
                    'Загрузка прервана.')
                return []
            if width is None:
                width = len(parsed)
            elif len(parsed) != width:
                QMessageBox.warning(
                    self, 'Загрузка результатов',
                    f'Строка {i + 1}: {len(parsed)} столбцов против '
                    f'{width} в первой строке — ширина строк неодинакова.\n'
                    'Загрузка прервана.')
                return []
            rows.append(parsed)
        if not rows:
            QMessageBox.warning(self, 'Загрузка результатов',
                                'В файле нет строк с данными.')
            return []
        if len(rows) != len(METHOD2['freqs']):
            QMessageBox.warning(
                self, 'Загрузка результатов',
                f'Количество строк с данными ({len(rows)}) не совпадает '
                f'с числом частот ({len(METHOD2["freqs"])}).\n'
                'Загрузка прервана.')
            return []
        for i, cells in enumerate(rows):
            if not self._m2_freq_match(float(cells[0]),
                                       METHOD2['freqs'][i]):
                QMessageBox.warning(
                    self, 'Загрузка результатов',
                    f'Строка {i + 1}: частота {cells[0]} не совпадает '
                    f'с ожидаемой {METHOD2["freqs"][i]}.\n'
                    'Загрузка прервана.')
                return []
        return rows

    @staticmethod
    def _m2_parse_row(parts: list[str]) -> list[str] | None:
        """Строка файла: [частота, значения...] или None.

        Частота — число; каждое значение — число или пустая ячейка
        ('' — данных нет). Числа нормализуются к формату отображения
        с двумя знаками после точки. Ширину строки проверяет
        _m2_read_file — здесь поле может быть и одиночным.
        """
        vals = [p.strip().replace(',', '.') for p in parts]
        if not vals or not vals[0]:
            return None
        try:
            f = float(vals[0])
        except ValueError:
            return None
        out = [f'{f:g}']
        for v in vals[1:]:
            if not v:
                out.append('')
                continue
            try:
                out.append(f'{float(v):.2f}')
            except ValueError:
                return None
        return out

    @staticmethod
    def _m2_freq_match(a: float, b) -> bool:
        """Сравнение частоты файла со значением freqs (int)."""
        return abs(a - float(b)) <= max(1e-9, abs(float(b)) * 1e-12)

    # ------------------------------------------------------------------
    # Сохранение
    # ------------------------------------------------------------------
    def _m2_save_clicked(self) -> None:
        """Сохранить все режимы и положения в два TXT-файла.

        Один диалог задаёт базовое имя; к нему добавляются приставки
        из METHOD2: файл режимов 1/2 — '<mode1><mode2>_<имя>.txt',
        файл режима 3 — '<mode3>_<имя>.txt'. Дробная часть — запятая.
        """
        if not any(_m2_is_filled(v) for rows in self._m2_data.values()
                   for row in rows for v in row):
            QMessageBox.information(self, 'Сохранение результатов',
                                    'Все таблицы пусты — сохранять нечего.')
            return
        path, _ = QFileDialog.getSaveFileName(
            self, 'Сохранение результатов',
            os.path.join(self.work_dir(), 'результаты измерений.txt'),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        stem = os.path.splitext(os.path.basename(path))[0]
        folder = os.path.dirname(path) or self.work_dir()
        file12, file3 = self._m2_txt_paths(folder, stem)
        existing = [f for f in (file12, file3) if os.path.exists(f)]
        if existing:
            names = '\n'.join(os.path.basename(f) for f in existing)
            if QMessageBox.question(
                    self, 'Сохранение результатов',
                    'Файлы уже существуют:\n' + names
                    + '\n\nЗаменить их?') \
                    is not QMessageBox.StandardButton.Yes:
                return
        files = self._m2_write_txt(folder, stem)
        if files is None:
            QMessageBox.warning(self, 'Сохранение результатов',
                                'Файлы не записаны (подробности в консоли).')
            return
        QMessageBox.information(self, 'Сохранение результатов',
                                f'Сохранены файлы:\n{files[0]}\n{files[1]}')

    def _m2_txt_paths(self, folder: str, stem: str) -> tuple[str, str]:
        """Пути пары txt-файлов (как их пишет _m2_write_txt)."""
        folder = os.path.normpath(folder)
        prefix12 = f"{METHOD2['mode1']}{METHOD2['mode2']}_"
        prefix3 = f"{METHOD2['mode3']}_"
        return (os.path.join(folder, f'{prefix12}{stem}.txt'),
                os.path.join(folder, f'{prefix3}{stem}.txt'))

    def _m2_txt_lines(self) -> tuple[list[str], list[str]]:
        """Строки пары txt: режимы 1/2 и режим 3.

        Порядок столбцов — частоты, колонка 1 каждого положения,
        колонка 2 каждого; дробная часть — запятая (как в методе 1).
        """

        def cell(mode: str, pos: int, col: int, r: int) -> str:
            v = self._m2_data[(mode, pos)][r][col - 1]
            return v.replace('.', ',') if v else '0'

        head12, head3 = self._m2_txt_header()
        lines12 = ['\t'.join(head12)]
        lines3 = ['\t'.join(head3)]
        for r, f in enumerate(METHOD2['freqs']):
            row12, row3 = [str(f)], [str(f)]
            for mode in ('mode1', 'mode2'):
                for col in (1, 2):
                    for pos in range(3):
                        row12.append(cell(mode, pos, col, r))
            for col in (1, 2):
                for pos in range(3):
                    row3.append(cell('mode3', pos, col, r))
            lines12.append('\t'.join(row12))
            lines3.append('\t'.join(row3))
        return lines12, lines3

    @staticmethod
    def _m2_txt_header() -> tuple[list[str], list[str]]:
        """Строки заголовков пары txt-файлов.

        Первый столбец — константа «Частота, Гц»; для колонок значений —
        элементы header_table_1/2/3 (первый элемент этих ключей —
        заголовок частоты, он не нужен). Имя колонки повторяется на
        каждое из трёх положений — в порядке столбцов данных.
        """

        def cols(idx: int) -> list[str]:
            h = METHOD2[f'header_table_{idx}']
            return h[1:] if len(h) == 3 else list(h)

        head12, head3 = ['Частота, Гц'], ['Частота, Гц']
        for mode in ('mode1', 'mode2'):
            idx = ('mode1', 'mode2').index(mode) + 1
            c = cols(idx)
            for col in (1, 2):
                head12.extend([c[col - 1]] * 3)
        c3 = cols(3)
        for col in (1, 2):
            head3.extend([c3[col - 1]] * 3)
        return head12, head3

    def _m2_write_txt(self, folder: str, stem: str) -> tuple[str, str] | None:
        """Записать пару txt-файлов; None — сбой (причина в консоли)."""
        file12, file3 = self._m2_txt_paths(folder, stem)
        lines12, lines3 = self._m2_txt_lines()
        try:
            with open(file12, 'w', encoding='utf-8') as fh:
                fh.write('\n'.join(lines12) + '\n')
            with open(file3, 'w', encoding='utf-8') as fh:
                fh.write('\n'.join(lines3) + '\n')
        except OSError as exc:
            print(f'[M2] txt не записан: {exc}')
            return None
        return file12, file3

    # ------------------------------------------------------------------
    # Прогон измерений: запуск
    # ------------------------------------------------------------------
    def _m2_s_clicked(self) -> None:
        """Измерить сигналы: генератор НЧ поёт на частоте каждой строки."""
        self._m2_start_seq('S')

    def _m2_n_clicked(self) -> None:
        """Измерить шумы: выход генератора НЧ выключен."""
        self._m2_start_seq('N')

    def _m2_start_seq(self, kind: str) -> None:
        """Общий запуск последовательности S/N метода 2.

        Частоты фиксированы (METHOD2['freqs']); перед каждым пакетом
        применяется RBW канала; при S на каждой частоте активный
        генератор НЧ настраивается на частоту строки и включается,
        при N — выключается. Значение пишется в _m2_data режима и
        положения, зафиксированных на старте (радиокнопки на время
        прогона заблокированы — целевая ячейка не уедет).
        """
        cfg = self._M2_SEQ_CFG[kind]
        if getattr(self, '_m2_seq', None) is not None:
            return
        if self._measurement_running():
            QMessageBox.information(
                self, _M2_TITLE,
                'Идёт измерение другого метода — дождитесь окончания.')
            return
        if self._trace_worker is None:
            QMessageBox.warning(self, _M2_TITLE,
                                'Анализатор не подключён.')
            return
        w = self.sec_method_2.widgets
        acc_text = w['m2_acc'].currentText().strip()
        if acc_text not in ADD_TRACE_MODE:
            QMessageBox.warning(self, _M2_TITLE,
                                f'Неизвестный метод накопления: '
                                f'{acc_text or "—"}')
            return
        try:
            rbw_hz = int(w[cfg['rbw_key']].currentText().strip())
        except ValueError:
            QMessageBox.warning(self, _M2_TITLE,
                                'RBW не определён.')
            return
        if cfg['gen']:
            err = self._m2_gen_ready()
            if err:
                QMessageBox.warning(self, _M2_TITLE, err)
                return
            # Частоты фиксированы: проверяем их все заранее, а не по
            # ходу прогона — tb_freq_sin ограничен 100…20000 Гц, и
            # setValue молча прижал бы измерение к неверной частоте
            lo, hi = self.tb_freq_sin.minimum(), self.tb_freq_sin.maximum()
            bad = [f for f in METHOD2['freqs'] if not lo <= f <= hi]
            if bad:
                QMessageBox.warning(
                    self, _M2_TITLE,
                    f'Частоты вне диапазона генератора '
                    f'({lo:.0f}…{hi:.0f} Гц): '
                    + ', '.join(f'{f:.0f}' for f in bad[:5])
                    + ('…' if len(bad) > 5 else '') + '.')
                return

        # нужные для измерений строки
        sel_only = w['m2_sel_only'].isChecked()
        if sel_only:
            rows = sorted({i.row() for i in self._m2_table.selectedIndexes()})
            if not rows:
                QMessageBox.information(
                    self, _M2_TITLE,
                    'Галочка «Select» стоит, но строки не выделены.')
                return
        else:
            rows = list(range(self._m2_table.rowCount()))

        if not self._m2_confirm(kind, rbw_hz, acc_text):
            return

        # RBW до прогона: кэш прибора, при его отсутствии — метка
        rbw_saved = getattr(self, '_rbw_hz', None)
        if rbw_saved is None:
            lbl = getattr(self, 'label_rbw', None)
            if lbl is not None:
                rbw_saved = self._freq_text_to_hz(lbl)
        self._m2_seq_stop = False

        self._results_expand()
        # Секция генератора НЧ — раскрыть: пользователь должен видеть
        # нажатую кнопку выхода (звук пошёл) с самого начала прогона
        self.sec_singen._toggle(True)

        self._m2_seq = {
            'kind': kind, 'col': cfg['col'], 'trace': cfg['trace'],
            'idx': 0,
            'freq_hz': None, 'phase': 'idle', 'watchdog': None,
            'rows': rows,
            'mode': self._m2_mode, 'pos': self._m2_pos,
            'rbw_hz': rbw_hz,
            'rbw_saved': rbw_saved,
            'det_saved': self.combo_det.currentText(),
            'acc_saved': self.combo_trace_acc.currentText(),
            'acc_kind': ADD_TRACE_MODE[acc_text],
            'radio_count': self.radio_count.isChecked(),
            'trc_saved': {t: (getattr(self, f'trc_{t}_on').currentText(),
                              getattr(self, f'trc_{t}_acc').currentText())
                          for t in (1, 2)},
        }
        self._m2_update_indicators()

        # Маркер 1 — на середину текущего окна, как в методе 1:
        # hold, без автопика, 0.5 доли; прежнее состояние вернёт _m2_finish
        m1 = self._marker_entries[1]
        self._m2_seq['mrk1_saved'] = {
            'on': (m1['line'] is not None and m1['line'].isVisible()),
            'freq': m1['freq'],
            'frac': m1['frac'],
            'hold': m1['hold'],
            'autopeak': m1['autopeak']}
        m1['hold'] = True
        m1['autopeak'] = False
        m1['frac'] = 0.5
        if self._current_x_min is not None:
            m1['freq'] = (self._current_x_min + self._current_x_max) / 2
        if m1['line'] is None:
            self._create_marker_item(1)   # freq уже задан — упадёт иначе
        m1['line'].setVisible(True)
        m1['label'].setVisible(True)
        if self._marker_active == 1:
            # Активен маркер 1 — чекбоксы синхронизируем без петли сигналов
            self.chk_mrk_hold.blockSignals(True)
            self.chk_mrk_hold.setChecked(True)
            self.chk_mrk_hold.blockSignals(False)
            self._disable_autopeak(1)   # снимет и чекбокс
        self._place_marker_line(1)
        self._update_markers_legend()

        self._m2_seq_lock_ui(True)
        self._set_analyzer_controls_enabled(False)
        # Мышь над графиком — под замок: пан/зум посреди прогона послали
        # бы set_cf поверх перестройки последовательности
        self.plotWidget.setMouseEnabled(x=False)
        if getattr(self, 'but_analyzer_conn', None) is not None:
            self.but_analyzer_conn.setEnabled(False)

        self._ensure_unpaused()
        # Single — явной командой: иначе INIT;*OPC? в Continuous
        # возвращается мгновенно и синхронизации нет
        self._send_cmd('sweep_mode:single')
        self._set_checked(self.radio_single, True)
        self._set_checked(self.radio_count, False)
        self._update_sweep_init()

        # RBW канала — до первого пакета; прежнее значение вернёт _m2_finish
        self._send_cmd(f'set_rbw:{rbw_hz:.0f}')

        det_code = DETECTORS_FSVA.get(w['m2_det'].currentText().strip())
        if det_code:
            self._send_cmd(f'det_set:{det_code}')

        trc_on = getattr(self, f'trc_{cfg["trace"]}_on')
        trc_on.blockSignals(True)
        trc_on.setCurrentText(TRACE_ON)
        trc_on.blockSignals(False)
        self._acc_clear(cfg['trace'])
        self._acc_entries()[cfg['trace']]['kind'] = ADD_TRACE_MODE[acc_text]

        # Прибор на время прогона — Clear Write: метод считает буфер
        # по сырым кадрам сам
        self._send_cmd('trace_acc_set:Clear Write')
        self._update_acc_legend()

        # Второй буфер вычистить и выключить: сравнение сигнал/шум
        # здесь не строится, на графике только измеряемая трасса
        other = 3 - cfg['trace']
        self._acc_clear(other)
        combo_other = getattr(self, f'trc_{other}_on')
        combo_other.blockSignals(True)
        combo_other.setCurrentText(TRACE_OFF)
        combo_other.blockSignals(False)

        # Основную трассу скрыть: кадры в буферы идут независимо
        # от видимости кривой
        self.chk_main_visible.setChecked(False)

        self._trace_worker.state_ready.connect(self._m2_on_frame)
        self._trace_worker.sweeps_done.connect(self._m2_on_sweeps_done)
        QTimer.singleShot(0, self._m2_next_frequency)

    def _m2_confirm(self, kind: str, rbw_hz: int, acc_text: str) -> bool:
        """Подтверждение и сводка текущих настроек измерения."""
        cfg = self._M2_SEQ_CFG[kind]
        w = self.sec_method_2.widgets
        n = int(w['m2_acc_count'].value())
        span_hz = self._freq_text_to_hz(self.label_span)
        span_str = self._format_freq(span_hz) if span_hz is not None else '—'
        pos_text = _m2_pos_texts(self._m2_mode)[self._m2_pos]
        freqs_str = ('только выделенные'
                     if w['m2_sel_only'].isChecked() else 'вся таблица')
        # Строки про скриншоты и рабочую папку: папка показывается
        # только когда скриншоты сохраняются — иначе путь ни к чему
        if w['m2_screens'].isChecked():
            parts = Path(self.work_dir()).parts
            tail = parts[-3:]
            prefix = '...' + os.sep if len(parts) > len(tail) else ''
            folder_line = (
                f'Рабочая папка:\t{prefix}'
                f'{os.sep.join(tail) if tail else self.work_dir()}\n')
            screens_line = 'Скриншоты:\tСохранять\n'
        else:
            folder_line = ''
            screens_line = 'Скриншоты:\tНе сохранять\n'
        src = (self.radio_src_jack.text()
               if self._singen_src == 'jack' else self.radio_src_ext.text())
        gen_line = (
            f'Генератор НЧ:\t{src} ({self.tb_lvl_sound.value():.2f} В)\n'
            if cfg['gen'] else 'Генератор НЧ:\tвыключен\n')
        text = (f'Режим: {cfg["title"]}.\n\n'
                f'Режим:\t\t{METHOD2[self._m2_mode]}, Положение: {pos_text}\n'
                f'Накоплений:\t{n} трассы {acc_text}\n'
                f'Детектор:\t{w["m2_det"].currentText() or "—"}\n'
                f'RBW:\t\t{rbw_hz} Гц\n'
                f'Span\t\t{span_str}\n'
                f'Аттенюатор:\t{self.label_atten.text().strip() or "—"} дБ\n'
                f'Предусилитель:\t{self.combo_preamp.currentText() or "—"}\n'
                'Калибровка:\t'
                f'{self.transducer.currentText().strip() or "—"}\n'
                f'{screens_line}'
                f'{folder_line}'
                f'Частоты:\t{freqs_str}\n'
                f'{gen_line}\n'
                'Приступить?')
        return QMessageBox.question(
            self, _M2_TITLE, text) is QMessageBox.StandardButton.Yes

    @staticmethod
    def _m2_row_freq_hz(row: int) -> float:
        """Частота строки в Гц (METHOD2['freqs'] хранятся в герцах)."""
        return float(METHOD2['freqs'][row])

    # ------------------------------------------------------------------
    # Адаптер к секции «Управление генератором НЧ»
    # ------------------------------------------------------------------
    # Работает с публичным состоянием SingenMixin: активный источник
    # (_singen_src), флаг звучания (_singen_playing), поля секции.

    def _m2_gen_ready(self) -> str | None:
        """Проверить генератор перед прогоном S; str — причина отказа."""
        if self._singen_src == 'ext':
            if self._singen is None:
                return 'Внешний IP-генератор не подключён.'
            if self.combo_form_sound.currentText() != 'SINusoid':
                return ('Форма внешнего генератора — '
                        f'{self.combo_form_sound.currentText()}, '
                        'а метод требует синусоиду.')
        return None   # jack даёт чистые синусы всегда

    def _m2_gen_apply(self, freq_hz: float | None, on: bool) -> bool:
        """Частота синуса и выход активного генератора НЧ.

        freq_hz None — частоту не трогать. False — генератор не принял.
        Флаг _singen_playing ведёт миксин через on_singen_output_changed,
        поэтому старт прямым вызовом _singen_start_src обязан сопровождать
        установкой флага — иначе выключение в _m2_finish его не увидит.
        """
        if on:
            if freq_hz is not None:
                self.tb_freq_sin.setValue(freq_hz)
            if not self._singen_playing:
                self.but_sound_on.setChecked(True)   # визуальное нажатие
                if not self._singen_start_src():
                    self.but_sound_on.setChecked(False)
                    return False
                self._singen_playing = True
            return True
        if self._singen_playing:
            self.but_sound_on.setChecked(False)
            self.on_singen_output_changed(False)  # стоп + разблокировка радио
        return True

    # ------------------------------------------------------------------
    # Машина фаз прогона
    # ------------------------------------------------------------------
    def _m2_next_frequency(self) -> None:
        """Очередная частота: только set_cf; генератор — после настройки."""
        seq = self._m2_seq
        if seq is None:
            return
        if self._m2_seq_stop or seq['idx'] >= len(seq['rows']):
            self._m2_finish(done=True)
            return
        row = seq['rows'][seq['idx']]   # строка таблицы по позиции прогона
        hz = self._m2_row_freq_hz(row)
        self._m2_set_row_highlight(row)
        seq['freq_hz'] = hz
        seq['phase'] = 'tune'
        self._send_cmd(f'set_cf:{hz:.0f}')
        self._m2_start_watchdog()

    def _m2_start_batch(self) -> None:
        """Пакет накоплений — после настройки/включения генератора."""
        seq = self._m2_seq
        if seq is None:
            return
        if self._m2_seq_stop:
            self._m2_finish()
            return
        seq['phase'] = 'sweep'
        n = int(self.sec_method_2.widgets['m2_acc_count'].value())
        self._m2_acc_prog.start(n)
        self._trace_worker.send_command(f'sweep_batch:{n}')

    def _m2_on_sweeps_done(self) -> None:
        seq = self._m2_seq
        if seq is None or seq['phase'] != 'sweep':
            return
        if self._m2_seq_stop:
            self._m2_finish()
            return
        seq['phase'] = 'read'

    def _m2_on_frame(self, state) -> None:
        """Полные кадры ведут фазы tune/gen/sweep/read (quick-кадры мимо).

        tune: ждём кадр с подтверждённым центром → буфер измеряемой
        трассы очищается и включается генератор (S) либо выключается
        (N), после паузы запускается пакет. sweep: кадры пакета
        накапливает буфер, сами они для машины не действия. read:
        первый полный кадр после sweeps_done — буфер готов, пишем
        значение в хранилище и таблицу, идём к следующей частоте.
        """
        seq = self._m2_seq
        if seq is None:
            return
        if not state.freqs or not state.levels:
            return   # quick_state или пустой кадр — для фаз не годится
        if self._m2_seq_stop:
            self._m2_finish()
            return

        if seq['phase'] == 'sweep':
            self._m2_acc_prog.step()
            return

        if seq['phase'] == 'tune':
            center = state.center
            if center is not None:
                center *= 1e6   # из воркера приходит в МГц → в Гц
            else:
                center = (state.freqs[0] + state.freqs[-1]) / 2
            span = abs(state.freqs[-1] - state.freqs[0])
            tol = max(1.0, span * 1e-6)
            if abs(center - seq['freq_hz']) > tol:
                return   # ещё старое окно — ждём
            cfg = self._M2_SEQ_CFG[seq['kind']]
            self._acc_clear(seq['trace'])
            self._acc_entries()[seq['trace']]['kind'] = seq['acc_kind']
            self._m2_show_other_trace()
            if cfg['gen']:
                seq['phase'] = 'gen'
                if not self._m2_gen_apply(seq['freq_hz'], True):
                    QMessageBox.warning(self, _M2_TITLE,
                                        'Генератор НЧ не принял частоту.')
                    self._m2_finish()
                    return
                # Пауза на стабилизацию генератора — кадры паузы в буфер
                # попасть успеют, но сигнал к тому моменту уже верный
                QTimer.singleShot(self._M2_GEN_SETTLE_MS,
                                  self._m2_start_batch)
            else:
                self._m2_gen_apply(None, False)
                self._m2_start_batch()
            return

        if seq['phase'] == 'read':
            freqs, levels = self._trace_data_for_peak(seq['trace'] + 1)
            if freqs is None or levels is None or not len(levels):
                return
            amp = self._amp_at_freq(seq['freq_hz'], levels, freqs)
            row = seq['rows'][seq['idx']]
            self._m2_data[(seq['mode'], seq['pos'])][row][seq['col'] - 1] = (
                '' if amp is None or amp != amp else self._m1_fmt_amp(amp))
            self._m2_refresh_table()
            self._m2_save_screenshot()
            seq['idx'] += 1
            seq['phase'] = 'idle'
            QTimer.singleShot(0, self._m2_next_frequency)

    def _m2_start_watchdog(self) -> None:
        """Таймер сбоя на весь шаг частоты: tune + генератор + N кадров."""
        seq = self._m2_seq
        old = seq.get('watchdog')
        if old is not None:
            old.stop()
            old.deleteLater()
        n = int(self.sec_method_2.widgets['m2_acc_count'].value())
        sec = self._m1_sweeptime_sec() or 0.1
        timeout_ms = max(10_000, int((n + 2) * sec * 1000 * 3) + 5_000
                         + self._M2_GEN_SETTLE_MS)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(timeout_ms)
        timer.timeout.connect(self._m2_watchdog_fired)
        seq['watchdog'] = timer
        timer.start()

    def _m2_watchdog_fired(self) -> None:
        if self._m2_seq is not None:
            QMessageBox.warning(self, _M2_TITLE,
                                'Измерение не завершилось (таймаут).')
            self._m2_finish()

    def _m2_stop_clicked(self) -> None:
        """Стоп: прервать последовательность и восстановить настройки."""
        if self._m2_seq is not None:
            self._m2_seq_stop = True
            self._m2_finish()

    def _m2_finish(self, done: bool = False) -> None:
        """Восстановление прибора и GUI; по завершении — тихая запись.

        На Стопе сохранения нет: недописанный прогон — не результат.
        """
        seq, self._m2_seq = self._m2_seq, None
        self._m2_seq_stop = False
        if seq is None:
            return
        wd = seq.get('watchdog')
        if wd is not None:
            wd.stop()
            wd.deleteLater()
        # Генератор — глушим в любом случае: тишина и после прогона N,
        # и после остановленного S
        self._m2_gen_apply(None, False)
        worker = self._trace_worker
        if worker is not None:
            for sig, slot in ((worker.sweeps_done, self._m2_on_sweeps_done),
                              (worker.state_ready, self._m2_on_frame)):
                try:
                    sig.disconnect(slot)
                except TypeError:
                    pass
        self._m2_seq_lock_ui(False)
        self._m2_acc_prog.finish()
        self._m2_set_row_highlight(None)
        # Маркер 1 — вернуть то, что было до прогона (как в методе 1)
        saved = seq['mrk1_saved']
        entry = self._marker_entries[1]
        entry['freq'] = saved['freq']
        entry['frac'] = saved['frac']
        entry['hold'] = saved['hold']
        entry['autopeak'] = saved['autopeak']
        if entry['line'] is not None:
            entry['line'].setVisible(saved['on'])
            entry['label'].setVisible(saved['on'])
        if self._marker_active == 1:
            self.chk_mrk_hold.blockSignals(True)
            self.chk_mrk_hold.setChecked(entry['hold'])
            self.chk_mrk_hold.blockSignals(False)
            self.chk_mrk_autopeak.blockSignals(True)
            self.chk_mrk_autopeak.setChecked(entry['autopeak'])
            self.chk_mrk_autopeak.blockSignals(False)
        self._place_marker_line(1)
        self._update_markers_legend()
        self._set_analyzer_controls_enabled(True)
        self.plotWidget.setMouseEnabled(x=True)
        if getattr(self, 'but_analyzer_conn', None) is not None:
            self.but_analyzer_conn.setEnabled(True)

        # Режим развёртки — вернуть то, что было до прогона
        if seq['radio_count']:
            self._send_cmd('sweep_mode:cont')
        else:
            self._send_cmd('sweep_mode:single')
        self._set_checked(self.radio_count, seq['radio_count'])
        self._set_checked(self.radio_single, not seq['radio_count'])
        self._update_sweep_init()

        # RBW — вернуть то, что было до прогона
        hz = seq.get('rbw_saved')
        if hz:
            self._send_cmd(f'set_rbw:{hz:.0f}')
        else:
            print('[M2] RBW до измерения не определён, '
                  'на приборе остался измерный')

        code = DETECTORS_FSVA.get(seq['det_saved'])
        if code:
            self._send_cmd(f'det_set:{code}')
        else:
            print('[M2] детектор до измерения не определён, '
                  f'на приборе остался {seq["det_saved"] or "?"}')

        code = TRACE_ACC.get(seq['acc_saved'])
        if code:
            self._send_cmd(f'trace_acc_set:{code}')
        else:
            print('[M2] накопление до измерения не определено, '
                  'на приборе остался Clear Write')

        # Трассы — вернуть то, что было до прогона; буферы очистить
        for t, (on_txt, acc_txt) in seq['trc_saved'].items():
            getattr(self, f'trc_{t}_on').setCurrentText(on_txt)
            getattr(self, f'trc_{t}_acc').setCurrentText(acc_txt)
            self._acc_clear(t)
        self._update_acc_legend()
        self.chk_main_visible.setChecked(True)

        if done:
            QMessageBox.information(
                self, _M2_TITLE,
                f'{self._M2_SEQ_CFG[seq["kind"]]["done"]}: '
                f'обработано частот — {len(seq["rows"])}.')

    def _m2_seq_lock_ui(self, locked: bool) -> None:
        """Замок интерфейса на время прогона: секция, генератор, прибор."""
        w = self.sec_method_2.widgets
        for key in ('m2_open', 'm2_save', 'm2_clear', 'm2_clear_all',
                    'm2_s', 'm2_n', 'm2_acc_count', 'm2_det', 'm2_acc',
                    'm2_rbw_s', 'm2_rbw_n',
                    'm2_mode1', 'm2_mode2', 'm2_mode3',
                    'm2_pos0', 'm2_pos1', 'm2_pos2',
                    'm2_sel_only', 'm2_screens'):
            w[key].setEnabled(not locked)
        # Секция генератора НЧ — под замок на время прогона
        for ctl in (self.but_sound_on, self.tb_freq_sin,
                    self.tb_lvl_sound, self.combo_form_sound,
                    self.radio_src_jack, self.radio_src_ext):
            ctl.setEnabled(not locked)
        if not locked:
            self.radio_src_jack.setEnabled(not self._singen_playing)
            self.radio_src_ext.setEnabled(
                not self._singen_playing and self._singen is not None)

    # ------------------------------------------------------------------
    # Снимки (галочка Screen) и чужая трасса
    # ------------------------------------------------------------------
    def _m2_save_screenshot(self) -> None:
        """Сохранить/дополнить снимок по частоте строки (галочка Screen).

        Механика метода 1: файл '<m2_частота>.json' в рабочей папке;
        в снимок идёт только измеряемая сейчас трасса, ключи чужой
        трассы из существующего файла сохраняются. Сбой записи не
        роняет измерение.
        """
        if not self.sec_method_2.widgets['m2_screens'].isChecked():
            return
        seq = self._m2_seq
        if seq is None or seq['freq_hz'] is None:
            return
        path = self._m2_snap_path(
            seq['freq_hz'], seq['mode'], seq['pos'], 'json')
        fresh = self._build_json_payload(self._collect_export_data())

        other = 3 - seq['trace']   # 2 при измерении S, 1 при N
        fresh.pop('trace_0', None)
        fresh.pop('trc_0_data', None)
        fresh.pop(f'trace_{other}', None)
        fresh.pop(f'trc_{other}_data', None)

        existing = None
        if os.path.exists(path):
            try:
                with open(path, encoding='utf-8') as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    existing = loaded
            except (OSError, json.JSONDecodeError) as exc:
                print(f'[M2] снимок {path} не читается, перезаписываю: {exc}')

        if existing is None:
            payload = fresh
        else:
            payload = existing
            payload.pop('trace_0', None)
            payload.pop('trc_0_data', None)
            payload.update(fresh)

        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
        except OSError as exc:
            print(f'[M2] снимок {path} не записан: {exc}')

        self._m2_save_png()

    def _m2_save_png(self) -> None:
        """Скриншот графика рядом со снимком json (метод 2).

        Сохраняется, когда на графике обе доп. трассы с данными:
        измеряемая и чужая (Hold-кривая из снимка) — момент сравнения
        сигнал/шум. Имя '<m2_частота>.png'.
        """
        seq = self._m2_seq
        if seq is None or seq['freq_hz'] is None:
            return
        path = self._m2_snap_path(
            seq['freq_hz'], seq['mode'], seq['pos'], 'png')
        entries = self._acc_entries()
        if any(entries[n]['arr'] is None or entries[n]['curve'] is None
               for n in (1, 2)):
            return
        try:
            self.plotWidget.grab().save(path)
        except (OSError, RuntimeError) as exc:
            print(f'[M2] скриншот {path} не записан: {exc}')

    def _m2_show_other_trace(self) -> None:
        """Показать чужую трассу из снимка на время прогона (как в методе 1).

        При измерении S — трасса N из файла '<m2_частота>.json', при
        измерении N — трасса S. Файла или данных в нём нет — трасса
        выключается. Сигналы комбобокса глушатся: программная смена
        режима не должна сбрасывать буферы и трогать маркеры.
        """
        seq = self._m2_seq
        other = 3 - seq['trace']
        self._acc_clear(other)
        combo_on = getattr(self, f'trc_{other}_on', None)
        if combo_on is None:
            return
        path = self._m2_snap_path(
            seq['freq_hz'], seq['mode'], seq['pos'], 'json')
        data, acc_code = [], None
        if os.path.exists(path):
            try:
                with open(path, encoding='utf-8') as f:
                    p = json.load(f)
                if isinstance(p, dict):
                    data = p.get(f'trc_{other}_data') or []
                    desc = p.get(f'trace_{other}') or {}
                    acc_code = desc.get('trc_acc')
            except (OSError, json.JSONDecodeError) as exc:
                print(f'[M2] снимок {path} не читается: {exc}')

        combo_on.blockSignals(True)
        combo_on.setCurrentText(TRACE_HOLD if data else TRACE_OFF)
        combo_on.blockSignals(False)
        if not data:
            return
        self._load_hold_trace(
            other, [row[0] for row in data], [row[1] for row in data])
        if acc_code in ADD_TRACE_MODE.values():
            self._acc_entries()[other]['kind'] = acc_code
        self._update_acc_legend()

    def _m2_snap_dir(self, mode: str, pos: int, ensure: bool) -> str:
        """Подпапка снимков: <рабочая папка>\\<режим>\\<положение>.

        ensure — создать папки на месте (для записи); при чтении папка
        не создаётся: путь используется как есть, отсутствие папки
        просто означает «снимка нет».
        """
        d = os.path.join(self.work_dir(), METHOD2[mode],
                         self._m2_pos_text(mode, pos))
        if ensure:
            os.makedirs(d, exist_ok=True)
        return d

    def _m2_snap_name(self, freq_hz: float, mode: str, pos: int) -> str:
        """Имя снимка без расширения: [режим]_[положение]_[частота].

        Частота — ровно как в таблице: из METHOD2['freqs'] берётся
        элемент, совпадающий с freq_hz (str без '.0' и хвостовых нулей).
        """
        for f in METHOD2['freqs']:
            if self._m2_freq_match(freq_hz, f):
                return (f'{METHOD2[mode]}_{self._m2_pos_text(mode, pos)}'
                        f'_{f}')
        # Найденного в freqs значения нет — запасной формат без 'x.0'
        return (f'{METHOD2[mode]}_{self._m2_pos_text(mode, pos)}'
                f'_{freq_hz:g}')

    def _m2_snap_path(self, freq_hz: float, mode: str, pos: int,
                      ext: str) -> str:
        """Полный путь снимка: папка создаётся только при записи (json),
        при чтении используется существующая (или её отсутствие)."""
        d = self._m2_snap_dir(mode, pos, ensure=(ext == 'json'))
        return os.path.join(d, f'{self._m2_snap_name(freq_hz, mode, pos)}'
                            f'.{ext}')

    # ------------------------------------------------------------------
    # Индикаторы заполненности таблиц
    # ------------------------------------------------------------------
    def _m2_state(self, mode: str, pos: int) -> str:
        """Состояние таблицы (режим, положение): full/part/empty."""
        rows = self._m2_data[(mode, pos)]
        filled = sum(1 for row in rows for v in row if _m2_is_filled(v))
        if not filled:
            return 'empty'
        return 'full' if filled == len(rows) * 2 else 'part'

    def _m2_build_indicator_row(self) -> QHBoxLayout:
        """Ряд из 9 пиктограмм во всю ширину таблицы: по одной на каждую
        комбинацию режима и положения. Квадратики растянуты равными
        долями; цвет обновляет _m2_update_indicators."""
        self._m2_ind: dict[tuple[str, int], QFrame] = {}
        lay = QHBoxLayout()
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(2)
        for mode in _M2_MODE_KEYS:
            for pos in range(3):
                fr = QFrame()
                fr.setFixedHeight(12)
                fr.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Fixed)
                fr.setCursor(Qt.CursorShape.PointingHandCursor)
                fr.mousePressEvent = (
                    lambda event, m=mode, p=pos: self._m2_ind_clicked(m, p))
                self._m2_ind[(mode, pos)] = fr
                lay.addWidget(fr, 0, Qt.AlignmentFlag.AlignBottom)
        return lay

    def _m2_update_indicators(self) -> None:
        """Перекрасить пиктограммы по текущему _m2_data; измеряемая
        сейчас таблица — выше остальных."""
        seq = getattr(self, '_m2_seq', None)
        active = (seq['mode'], seq['pos']) if seq is not None else None
        for (mode, pos), fr in self._m2_ind.items():
            h = self._M2_IND_ACTIVE_H if (mode, pos) == active \
                else self._M2_IND_H
            fr.setFixedHeight(h)
            color = M2_IND_COLORS[self._m2_state(mode, pos)]
            fr.setToolTip(f'{METHOD2[mode]}, {self._m2_pos_text(mode, pos)}')
            fr.setStyleSheet(
                f'QFrame {{ background-color: {color};border: 0px; }}')

    def _m2_ind_clicked(self, mode: str, pos: int) -> None:
        """Клик по пиктограмме: переключить на таблицу этого режима
        и положения (радиокнопками — как будто щёлкнули их сами)."""
        if getattr(self, '_m2_seq', None) is not None:
            return   # во время прогона интерфейс под замком — и тут тоже
        w = self.sec_method_2.widgets
        w[f'm2_{mode}'].setChecked(True)
        w[_M2_POS_KEYS[pos]].setChecked(True)

    # ------------------------------------------------------------------
    # Клик по ячейке частоты: генератор НЧ (клик), анализатор (двойной)
    # ------------------------------------------------------------------
    def _m2_freq_clicked(self, row: int, col: int) -> None:
        """Клик по ячейке частоты: настроить генератор НЧ."""
        if col != 0:
            return
        if getattr(self, '_m2_seq', None) is not None:
            return   # посреди прогона управление частотами под замком
        hz = float(METHOD2['freqs'][row])
        lo, hi = self.tb_freq_sin.minimum(), self.tb_freq_sin.maximum()
        if not lo <= hz <= hi:
            QMessageBox.warning(
                self, _M2_TITLE,
                f'Частота {hz:.0f} Гц вне диапазона генератора НЧ '
                f'({lo:.0f}…{hi:.0f} Гц) — значение не установлено.')
            return
        self.tb_freq_sin.setValue(hz)

    def _m2_freq_double_clicked(self, row: int, col: int) -> None:
        """Двойной клик по ячейке частоты: центр анализатора."""
        if col != 0:
            return
        if self._trace_worker is not None:
            self._send_cmd(f"set_cf:{METHOD2['freqs'][row]:.0f}")
