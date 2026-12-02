import os

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QFileDialog, QHeaderView,
                             QMessageBox, QSizePolicy, QTableWidget,
                             QTableWidgetItem)

from gui.controls.methods.method_2 import SECTION_M2_BOTTOM
from gui.mixins.methods.settings import METHOD2
from gui.styles import M1_ROW_H, Style

_M2_MODE_KEYS = ('mode1', 'mode2', 'mode3')
_M2_POS_KEYS = ('m2_pos0', 'm2_pos1', 'm2_pos2')


def _m2_pos_texts(mode: str) -> list[str]:
    """Тексты радиокнопок «Положение» для режима mode."""
    return METHOD2['pos_mode_3' if mode == 'mode3' else 'pos_mode_1_2']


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

    def settings_method_2(self) -> None:
        """Собрать содержимое секции: верх, таблица, низ, привязки.

        Схема SECTION_M2 применена циклом панелей до этого вызова;
        таблица вставляется между её рядами и SECTION_M2_BOTTOM —
        поэтому нижняя схема применяется миксином.
        """
        self._m2_mode = 'mode1'
        self._m2_pos = 0
        self._m2_data = {
            (mode, pos): [['', ''] for _ in METHOD2['freqs']]
            for mode in _M2_MODE_KEYS for pos in range(3)
        }
        self._m2_table = QTableWidget(len(METHOD2['freqs']), 3)
        self._setup_m2_table()
        self.sec_method_2.add_row_layout('', self._m2_table)
        self.sec_method_2.add_inputs(SECTION_M2_BOTTOM)
        self._wire_m2_controls()
        self._m2_update_pos_texts()
        self._m2_refresh_table()

    # --- Таблица и контролы ------------------------------------------------

    def _setup_m2_table(self) -> None:
        """Поведение таблицы: фиксированные строки, равные колонки."""
        t = self._m2_table
        t.setStyleSheet(Style.TABLE_BOX)
        t.setSizePolicy(QSizePolicy.Policy.Expanding,
                        QSizePolicy.Policy.Expanding)
        # Редактирование отключено: данные попадают только измерением
        # или загрузкой файла — модель _m2_data и таблица не разъезжаются
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setHighlightSections(False)
        vh = t.verticalHeader()
        vh.setMinimumSectionSize(M1_ROW_H)
        vh.setDefaultSectionSize(M1_ROW_H)
        t.setMinimumHeight(418)
        align = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        for r, f in enumerate(METHOD2['freqs']):
            for c, text in enumerate((str(f), '', '')):
                it = QTableWidgetItem(text)
                it.setTextAlignment(align)
                t.setItem(r, c, it)

    def _wire_m2_controls(self) -> None:
        """Подсказки и обработчики."""
        w = self.sec_method_2.widgets
        for key, tip in (
            ('m2_open', 'Загрузить результаты из файла'),
            ('m2_save', 'Сохранить результаты всех режимов (два файла)'),
            ('m2_clear', 'Очистить результаты текущих режима и положения'),
            ('m2_s', 'Измерить сигналы'),
            ('m2_n', 'Измерить шумы'),
            ('m2_stop', 'Остановить измерения'),
            ('m2_rbw_s', 'RBW канала S'),
            ('m2_rbw_n', 'RBW канала N'),
            ('m2_accum_s', 'Количество накоплений канала S'),
            ('m2_accum_n', 'Количество накоплений канала N'),
            ('m2_acc', 'Вид накопления трассы при измерении'),
        ):
            w[key].setToolTip(tip)
        w['m2_open'].clicked.connect(self._m2_open_clicked)
        w['m2_save'].clicked.connect(self._m2_save_clicked)
        w['m2_clear'].clicked.connect(self._m2_clear_clicked)
        w['m2_s'].clicked.connect(self._m2_stub_measure)
        w['m2_n'].clicked.connect(self._m2_stub_measure)
        w['m2_stop'].clicked.connect(self._m2_stub_measure)
        # Радиогруппы: подключаю все кнопки с ранним выходом по False —
        # срабатывает только включаемая кнопка группы
        for key in _M2_MODE_KEYS:
            w[f'm2_{key}'].toggled.connect(self._m2_mode_toggled)
        for key in _M2_POS_KEYS:
            w[key].toggled.connect(self._m2_pos_toggled)

    # --- Режим и положение --------------------------------------------------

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

    def _m2_refresh_table(self) -> None:
        """Заголовки и значения колонок 1/2 — из хранилища."""
        t = self._m2_table
        idx = _M2_MODE_KEYS.index(self._m2_mode) + 1
        t.setHorizontalHeaderLabels(METHOD2[f'header_table_{idx}'])
        for r, (v1, v2) in enumerate(self._m2_data[(self._m2_mode,
                                                    self._m2_pos)]):
            t.item(r, 1).setText(v1)
            t.item(r, 2).setText(v2)

    # --- Очистка -----------------------------------------------------------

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

    # --- Загрузка файла ------------------------------------------------------

    def _m2_open_clicked(self) -> None:
        """Загрузка в текущий режим и положение.

        Требования к файлу: строк данных ровно len(freqs); частота
        каждой строки совпадает с freqs той же строки таблицы.
        Файл валидируется целиком до загрузки — без частичной записи.
        """
        rows = self._m2_read_file()
        if not rows:
            return
        data = self._m2_data[(self._m2_mode, self._m2_pos)]
        for i, (_f, v1, v2) in enumerate(rows):
            data[i][0] = v1
            data[i][1] = v2
        self._m2_refresh_table()

    def _m2_read_file(self) -> list[tuple[float, str, str]]:
        """Выбрать и разобрать файл; [] — отмена или брак.

        Формат — как в методе 1: одно–три числа через \\t, первая
        строка может быть заголовком (не числа — пропускается),
        кодировка utf-8 с откатом на cp1251.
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
        rows = []
        for i, ln in enumerate(lines):
            parts = ln.split('\t')
            while parts and not parts[-1].strip():
                parts.pop()
            parsed = self._m2_parse_row(parts[:3])
            if parsed is None:
                if i == 0:
                    continue   # строка заголовков — пропустить
                QMessageBox.warning(
                    self, 'Загрузка результатов',
                    f'Строка {i + 1}: ожидались одно–три числовых '
                    f'значения через табуляцию.\nЗагрузка прервана.')
                return []
            rows.append(parsed)
        if len(rows) != len(METHOD2['freqs']):
            QMessageBox.warning(
                self, 'Загрузка результатов',
                f'Количество строк с данными ({len(rows)}) не совпадает '
                f'с числом частот ({len(METHOD2["freqs"])}).\n'
                'Загрузка прервана.')
            return []
        for i, (f, _v1, _v2) in enumerate(rows):
            if not self._m2_freq_match(f, METHOD2['freqs'][i]):
                QMessageBox.warning(
                    self, 'Загрузка результатов',
                    f'Строка {i + 1}: частота {f} не совпадает '
                    f'с ожидаемой {METHOD2["freqs"][i]}.\n'
                    'Загрузка прервана.')
                return []
        return rows

    @staticmethod
    def _m2_parse_row(parts: list[str]) -> tuple | None:
        """(частота, значение 1, значение 2) или None.

        Отсутствующие поля (одно или два числа в строке) — пустые
        ячейки; нечисловые значения — брак.
        """
        vals = [p.strip().replace(',', '.') for p in parts]
        try:
            f = float(vals[0])
            v1 = float(vals[1]) if len(vals) > 1 else None
            v2 = float(vals[2]) if len(vals) > 2 else None
        except ValueError:
            return None

        def fmt(v: float | None) -> str:
            return '' if v is None else f'{v:.2f}'

        return f, fmt(v1), fmt(v2)

    @staticmethod
    def _m2_freq_match(a: float, b) -> bool:
        """Сравнение частоты файла со значением freqs (int)."""
        return abs(a - float(b)) <= max(1e-9, abs(float(b)) * 1e-12)

    # --- Сохранение ---------------------------------------------------------

    def _m2_save_clicked(self) -> None:
        """Сохранить все режимы и положения в два TXT-файла.

        Один диалог задаёт базовое имя; к нему добавляются приставки
        из METHOD2: файл режимов 1/2 — '<mode1><mode2>_<имя>.txt',
        файл режима 3 — '<mode3>_<имя>.txt'. Порядок столбцов задан
        ТЗ: частоты, колонка 1 каждого положения, колонка 2 каждого.
        Дробная часть — запятая (как в методе 1).
        """
        if not any(v for rows in self._m2_data.values()
                   for row in rows for v in row):
            QMessageBox.information(self, 'Сохранение результатов',
                                    'Все таблицы пусты — сохранять нечего.')
            return
        prefix12 = f"{METHOD2['mode1']}{METHOD2['mode2']}_"
        prefix3 = f"{METHOD2['mode3']}_"
        path, _ = QFileDialog.getSaveFileName(
            self, 'Сохранение результатов',
            os.path.join(self.work_dir(), f'{prefix12}method2.txt'),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        stem = os.path.splitext(os.path.basename(path))[0]
        folder = os.path.dirname(path) or self.work_dir()
        file12 = os.path.join(folder, f'{prefix12}{stem}.txt')
        file3 = os.path.join(folder, f'{prefix3}{stem}.txt')

        def cell(mode: str, pos: int, col: int, r: int) -> str:
            v = self._m2_data[(mode, pos)][r][col - 1]
            return v.replace('.', ',') if v else ''

        lines12, lines3 = [], []
        for r, f in enumerate(METHOD2['freqs']):
            row12 = [str(f)]
            row3 = [str(f)]
            for mode in ('mode1', 'mode2'):
                for col in (1, 2):
                    for pos in range(3):
                        row12.append(cell(mode, pos, col, r))
            for col in (1, 2):
                for pos in range(3):
                    row3.append(cell('mode3', pos, col, r))
            lines12.append('\t'.join(row12))
            lines3.append('\t'.join(row3))
        try:
            with open(file12, 'w', encoding='utf-8') as fh:
                fh.write('\n'.join(lines12) + '\n')
            with open(file3, 'w', encoding='utf-8') as fh:
                fh.write('\n'.join(lines3) + '\n')
        except OSError as exc:
            QMessageBox.warning(self, 'Сохранение результатов',
                                f'Файлы не записаны:\n{exc}')
            return
        QMessageBox.information(
            self, 'Сохранение результатов',
            f'Сохранены файлы:\n{file12}\n{file3}')

    # --- Заглушки измерений -------------------------------------------------

    def _m2_stub_measure(self) -> None:
        QMessageBox.information(self, 'Метод измерений 2',
                                'Измерение ещё не реализовано (заглушка).')
