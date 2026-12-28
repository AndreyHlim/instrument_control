import json
import math
import os
from bisect import bisect_left
from pathlib import Path

from PyQt6.QtCore import QRegularExpression, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QRegularExpressionValidator
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox,
                             QDialog, QDoubleSpinBox, QFileDialog, QGridLayout,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMessageBox,
                             QPushButton, QSizePolicy, QSpinBox, QTableWidget,
                             QTableWidgetItem, QVBoxLayout)

from constants import (ADD_TRACE_MODE, DETECTORS_FSVA, M1_CLOSE_FREQ_VBW_MULT,
                       TRACE_ACC, TRACE_HOLD, TRACE_OFF, TRACE_ON)
from gui.controls.acc_progress import AccProgress
from gui.controls.methods.method_1 import SECTION_M1_BOTTOM
from gui.mixins.methods.settings import NAMES_METHODS
from gui.styles import (M1_ROW_H, M1_SEARCH_DIALOG_MIN_H,
                        M1_SEARCH_DIALOG_MIN_W, Style)

# Заголовок диалогов метода 1 — тот же текст, что у секции
_M1_TITLE = NAMES_METHODS.get('name_1', 'Метод измерений 1')


def _m1_search_candidates(
    freqs: list[float], eps: float, max_fail: int
) -> list[tuple[float, float, int]]:
    """Приближённые общие делители частот (МГц).

    Кандидаты X = f_min/n: если X делит все частоты с допуском,
    то и f_min делится, поэтому перебор по n покрывает всё множество.
    Кандидат принимается, если частных с отклонением > ε не больше
    max_fail; качество — максимальное отклонение среди проходящих.

    Returns:
        [(X МГц, max_dev, fails)] по убыванию X; близкие (взаимно в
        пределах 2%) сливаются в один.
    """
    if not freqs:
        return []
    f_min = freqs[0]
    x_min = 1e-3            # минимальный делитель, МГц (1 кГц)
    n_max_limit = 200_000   # потолок перебора
    n_max = min(int(f_min / x_min), n_max_limit)

    accepted: list[tuple[float, float, int]] = []
    for n in range(1, n_max + 1):
        x = f_min / n
        if x < f_min / n_max:
            break
        fails = 0
        max_dev = 0.0
        for f in freqs:
            if f == f_min:
                continue   # f_min/n делит сам себя точно
            q = f / x
            dev = abs(q - round(q))
            if dev > eps:
                fails += 1
                if fails > max_fail:
                    break   # кандидат забракован — дальше не смотрим
            elif dev > max_dev:
                max_dev = dev
        if fails <= max_fail:
            accepted.append((x, max_dev, fails))

    accepted.sort(key=lambda t: t[0], reverse=True)
    picked: list[tuple[float, float, int]] = []
    for x, dev, fails in accepted:
        if any(abs(p[0] - x) <= 0.02 * max(p[0], x) for p in picked):
            continue
        picked.append((x, dev, fails))
    return picked


class M1Table(QTableWidget):
    """Таблица результатов метода 1.

    Delete перехватывается до базового класса: иначе AnyKeyPressed-
    редактирование успело бы очистить ячейку до подтверждения миксина.
    """

    delete_requested = pyqtSignal()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Delete:
            self.delete_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class M1List(QListWidget):
    """Список гармоник генератора: Delete удаляет выделенные строки.

    Список восстановим повторным «Сгенерировать», поэтому удаление
    без подтверждения — в отличие от таблицы результатов.
    """

    delete_requested = pyqtSignal()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Delete:
            self.delete_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _M1SearchDialog(QDialog):
    """Диалог «Посчитать тактовую».

    Показывает найденную тактовую Ft (крупнейший прошедший допуск
    общий делитель), таблицу частоты/гармоники/f÷гармоники и позволяет
    подстраивать параметры (ε, доля непроходящих) кнопкой
    «Пересчитать» и ручным удалением строк таблицы (Delete).
    """

    def __init__(self, win, freqs_mhz: list[float]) -> None:
        super().__init__(win)
        self.win = win
        self._freqs = sorted(freqs_mhz)   # рабочая копия: удаление строк
        self._result: tuple[float, float, int] | None = None
        self.setWindowTitle('Посчитать тактовую')

        lay = QVBoxLayout(self)
        self.lbl_ft = QLabel('', self)
        self.lbl_ft.setStyleSheet(Style.LBL_BOLD)
        lay.addWidget(self.lbl_ft)

        row = QHBoxLayout()
        row.addWidget(QLabel('Допуск ε:', self))
        self.sp_eps = QDoubleSpinBox(self)
        self.sp_eps.setRange(0.01, 0.5)
        self.sp_eps.setDecimals(2)
        self.sp_eps.setSingleStep(0.01)
        self.sp_eps.setValue(Method1Mixin._M1_SEARCH_EPS)
        self.sp_eps.setStyleSheet(Style.SPIN_BOX)
        row.addWidget(self.sp_eps)
        row.addWidget(QLabel('Не проходит:', self))
        self.sp_outl = QSpinBox(self)
        self.sp_outl.setRange(0, 50)
        self.sp_outl.setValue(5)
        self.sp_outl.setSuffix(' %')
        self.sp_outl.setStyleSheet(Style.SPIN_BOX)
        row.addWidget(self.sp_outl)
        btn_recalc = QPushButton('Пересчитать', self)
        btn_recalc.setStyleSheet(Style.H_20)
        btn_recalc.clicked.connect(self._recalc)
        row.addWidget(btn_recalc)
        btn_copy = QPushButton('Скопировать', self)
        btn_copy.setStyleSheet(Style.H_20)
        btn_copy.clicked.connect(self._copy)
        row.addWidget(btn_copy)
        row.addStretch(1)
        lay.addLayout(row)

        self.table = M1Table(0, 3, self)
        self.table.setStyleSheet(Style.TABLE_BOX)
        self.table.setHorizontalHeaderLabels(
            ['Частота, МГц', '№ гармоники', 'f/гармонику, МГц'])
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(340)
        self.table.delete_requested.connect(self._delete_rows)
        self.table.verticalHeader().setMinimumSectionSize(M1_ROW_H)
        self.table.verticalHeader().setDefaultSectionSize(M1_ROW_H)
        self.setMinimumSize(M1_SEARCH_DIALOG_MIN_W, M1_SEARCH_DIALOG_MIN_H)
        lay.addWidget(self.table)

        bottom = QHBoxLayout()
        self.btn_step = QPushButton('Шаг = Ft', self)
        self.btn_step.setStyleSheet(Style.H_20)
        self.btn_step.clicked.connect(self._apply_step)
        bottom.addWidget(self.btn_step)
        bottom.addStretch(1)
        btn_ok = QPushButton('Ок', self)
        btn_ok.setStyleSheet(Style.H_20)
        btn_ok.clicked.connect(self.accept)
        bottom.addWidget(btn_ok)
        lay.addLayout(bottom)

        self._recalc()

    def _recalc(self) -> None:
        """Пересчёт по текущим ε и доле непроходящих; перезаполнение."""
        max_fail = round(len(self._freqs) * self.sp_outl.value() / 100)
        picked = _m1_search_candidates(
            self._freqs, self.sp_eps.value(), max_fail)
        t = self.table
        t.setRowCount(0)
        if not picked:
            self._result = None
            self.lbl_ft.setText('Тактовая не найдена при текущих параметрах.')
            self.btn_step.setEnabled(False)
            return
        self._result = picked[0]
        x, dev, fails = self._result
        eps = self.sp_eps.value()
        self.lbl_ft.setText(
            f'Ft = {Method1Mixin._m1_fmt_mhz(x)} МГц'
            f'   (макс. отклонение {dev * 100:.2f}% шага,'
            f' не проходит: {fails} из {len(self._freqs)})')
        brush = QBrush(QColor(Style.PLOT_ERRORS_LABEL_COLOR))
        for f in self._freqs:
            k = round(f / x)
            r = t.rowCount()
            t.insertRow(r)
            align = (
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
            )
            cells = (Method1Mixin._m1_fmt_mhz(f), str(k), f'{f / k:.6f}')
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setTextAlignment(align)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if abs(f / x - k) > eps:
                    it.setData(Qt.ItemDataRole.ForegroundRole, brush)
                t.setItem(r, c, it)
        self.btn_step.setEnabled(True)

    def _delete_rows(self) -> None:
        """Delete в таблице: убрать частоты из рабочего списка.

        Строки таблицы соответствуют self._freqs по возрастанию, поэтому
        удаление по убывающим индексам сохраняет соответствие.
        Пересчёт автоматически после удаления строк.
        """
        rows = sorted({i.row() for i in self.table.selectedIndexes()},
                      reverse=True)
        if not rows:
            return
        if QMessageBox.question(
                self, 'Удаление строк',
                f'Удалить выделенные частоты ({len(rows)})?') \
                is not QMessageBox.StandardButton.Yes:
            return
        for r in rows:
            self.table.removeRow(r)
            del self._freqs[r]
        # Результат пересчитан по новому набору: «Ок» и «Шаг = Ft»
        # сразу видят актуальную тактовую
        self._recalc()

    def _copy(self) -> None:
        """Скопировать в буфер значение Ft."""
        if self._result is None:
            return
        result = f'{self._result[0]:.6f}'
        result = result.replace('.', ',')
        QApplication.clipboard().setText(result)

    def _apply_step(self) -> None:
        """Установить шаг перестройки CF прибора равным Ft."""
        if self._result is None:
            return
        hz = self._result[0] * 1e6
        self.win._send_cmd(f'cfstep_set:{hz:.0f}')


class _M1HarmonicDialog(QDialog):
    """Диалог «Генератор списка частот».

    Строит список гармоник тактовой частоты в диапазоне [Старт, Стоп]
    МГц (границы включительно: k = ceil(старт/Ft) … floor(стоп/Ft)).
    «Сгенерировать» наполняет листбокс; «Вставить в таблицу» вставляет
    показанный (возможно, урезанный Delete) список — с очисткой при
    галочке. Дубликаты таблицей отсекаются, повторная вставка безопасна.

    Все три поля — числа в МГц, без единиц измерения: единица
    вынесена в подпись, поэтому путаница Гц/МГц невозможна в принципе.
    """

    M1_HARMONICS_MAX = 1000   # потолок списка: страховка от дробной тактовой

    def __init__(self, win) -> None:
        super().__init__(win)
        self.win = win
        self._generated: list[tuple[int, float]] = []   # (№ гармоники, МГц)
        self._ft_mhz: float | None = None
        self.setWindowTitle('Генератор списка частот')

        lay = QVBoxLayout(self)

        # Три поля одной сеткой: равная ширина — по самой длинной метке,
        # колонка полей выровнена между строками
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        specs = [
            ('Тактовая частота, МГц:', 'tb_ft_mhz'),
            ('Старт, МГц:', 'tb_start'),
            ('Стоп, МГц:', 'tb_stop'),
        ]
        for r, (label, attr) in enumerate(specs):
            grid.addWidget(QLabel(label, self), r, 0)
            box = QLineEdit(self)
            box.setValidator(QRegularExpressionValidator(
                QRegularExpression(r'\d*[.,]?\d*'), self))
            box.setStyleSheet(Style.TEXT_BOX)
            grid.addWidget(box, r, 1)
            setattr(self, attr, box)
        # Тактовая — из главного окна, если посчитана/введена
        ft_hz = win._freq_text_to_hz(win.tb_ft)
        if ft_hz is not None and ft_hz > 0:
            self.tb_ft_mhz.setText(Method1Mixin._m1_fmt_mhz(ft_hz / 1e6))
        lay.addLayout(grid)

        self.chk_clear = QCheckBox('Очистить таблицу перед вставкой', self)
        self.chk_clear.setChecked(False)
        self.chk_clear.setToolTip('или добавить к имеющимся частотам')
        lay.addWidget(self.chk_clear)

        btn_gen = QPushButton('Сгенерировать', self)
        btn_gen.setStyleSheet(Style.H_20)
        btn_gen.clicked.connect(self._generate)
        lay.addWidget(btn_gen)

        self.list = M1List(self)
        self.list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.delete_requested.connect(self._delete_selected)
        self.list.setMinimumHeight(200)
        self.list.setStyleSheet(Style.LIST_BOX)
        lay.addWidget(self.list)

        bottom = QHBoxLayout()
        btn_cancel = QPushButton('Отмена', self)
        btn_cancel.setStyleSheet(Style.H_20)
        btn_cancel.clicked.connect(self.reject)
        bottom.addWidget(btn_cancel)
        bottom.addStretch(1)
        btn_insert = QPushButton('Вставить в таблицу', self)
        btn_insert.setStyleSheet(Style.H_20)
        btn_insert.clicked.connect(self._insert_and_close)
        bottom.addWidget(btn_insert)
        lay.addLayout(bottom)

        # Фиксированный размер по фактическому содержимому
        self.adjustSize()
        self.setFixedSize(self.size())

    def _generate(self) -> None:
        """Посчитать гармоники и показать в листбоксе (в таблицу не пишем)."""
        try:
            ft_mhz = float(self.tb_ft_mhz.text().replace(',', '.'))
        except ValueError:
            ft_mhz = None
        if not ft_mhz or ft_mhz <= 0:
            QMessageBox.warning(self, 'Генератор списка',
                                'Тактовая частота не задана или некорректна.')
            return
        try:
            start = float(self.tb_start.text().replace(',', '.'))
            stop = float(self.tb_stop.text().replace(',', '.'))
        except ValueError:
            QMessageBox.warning(self, 'Генератор списка',
                                'Старт и стоп должны быть числами в МГц.')
            return
        if stop <= start:
            QMessageBox.warning(self, 'Генератор списка',
                                'Стоп должен быть больше старта.')
            return
        k0 = math.ceil(start / ft_mhz)
        k1 = math.floor(stop / ft_mhz)
        if k1 < k0:
            QMessageBox.information(
                self, 'Генератор списка',
                'В диапазоне нет гармоник тактовой частоты.')
            return
        count = k1 - k0 + 1
        if count > self.M1_HARMONICS_MAX:
            QMessageBox.warning(
                self, 'Генератор списка',
                f'Слишком много гармоник: {count}.\n'
                f'Лимит: {self.M1_HARMONICS_MAX}.')
            return
        self._generated = [(k, k * ft_mhz) for k in range(k0, k1 + 1)]
        self._ft_mhz = ft_mhz

        self.list.clear()
        for _, f in self._generated:
            it = QListWidgetItem(Method1Mixin._m1_fmt_mhz(f))
            it.setTextAlignment(
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            self.list.addItem(it)

    def _insert_and_close(self) -> None:
        """Вставить показанный список в таблицу и закрыть окно.

        Галочка «Очистить таблицу перед вставкой» применяется здесь,
        в момент вставки: список уже показан, решение принимается по
        нему. Дубликаты отсекаются хелпером молча. Тактовая из поля
        переносится в tb_ft главного окна — по значению, которым список
        был сгенерирован (поле могли поправить после «Сгенерировать»).
        """
        if not self._generated:
            return
        if self.chk_clear.isChecked():
            self.win._m1_clear_table()
        self.win._m1_insert_freqs([f for _, f in self._generated])
        if self._ft_mhz is not None:
            self.win._m1_set_ft(self._ft_mhz * 1e6)
        self.accept()

    def _delete_selected(self) -> None:
        """Delete в списке: убрать выделенные гармоники из превью.

        Строки списка идут в порядке self._generated, поэтому
        удаление по убывающим индексам сохраняет соответствие.
        В таблицу попадёт только оставшийся список.
        """
        rows = sorted({self.list.row(i) for i in self.list.selectedItems()},
                      reverse=True)
        if not rows:
            return
        for r in rows:
            self.list.takeItem(r)
            del self._generated[r]


class Method1Mixin:
    """Миксин: секция «Метод измерений 1» — таблица результатов.

    Предполагается, что у окна есть:
    - self.sec_method_1 (PanelsMixin._create_method_sections);
    - self.work_dir (WorkDirMixin);
    - self.label_center, self.label_span (ControlsMixin);
    - self._marker_entries, self._marker_active (MarkersMixin);
    - self._trace_data_for_peak, self._amp_at_freq (MarkersMixin);
    - self._send_cmd (ControlsMixin);
    - self.amp_unit (ControlsMixin — комбобокс размерности амплитуды).

    Первый столбец — частоты в МГц, всегда отсортированы по возрастанию;
    параллельный список _m1_freqs — мера истины по числам (bisect),
    тексты ячеек — только отображение. Дубликаты частот не добавляются.
    """
    # --------- Измерения СИГНАЛОВ и ШУМОВ -----------------------

    _M1_SEQ_CFG = {
        'S': dict(col=1, trace=1,
                  det_key='m1_det_s', acc_key='m1_acc_s',
                  title='Измерить СИГНАЛЫ',
                  done='Измерения сигналов завершены'),
        'N': dict(col=2, trace=2,
                  det_key='m1_det_n', acc_key='m1_acc_n',
                  title='Измерить ШУМЫ',
                  done='Измерения шумов завершены'),
    }
    # --- Поиск тактовой (m1_search) ---------------------------------------
    _M1_SEARCH_EPS = 0.03      # допуск близости частных к целым, доли шага

    def settings_method_1(self) -> None:
        """Собрать содержимое секции: таблица, нижний ряд, привязки.

        Схема SECTION_M1 применена циклом панелей до этого вызова;
        таблица вставляется между её рядами и SECTION_M1_BOTTOM —
        поэтому нижняя схема применяется миксином, а не циклом.
        """
        self._m1_freqs: list[float] = []
        self._m1_table = M1Table(0, 3)
        self._m1_seq: dict | None = None   # активная последовательность S
        self._m1_seq_stop = False
        self._m1_hl_row: int | None = None   # подсвеченная строка прогона
        self._m1_table.setSizePolicy(QSizePolicy.Policy.Expanding,
                                     QSizePolicy.Policy.Expanding)
        self._setup_m1_table()
        self.sec_method_1.add_row_layout('', self._m1_table)
        self.sec_method_1.add_inputs(SECTION_M1_BOTTOM)
        self._wire_m1_controls()
        self._m1_acc_prog = AccProgress(self.sec_method_1.widgets['m1_accum'])

        # Размерность — заполнителем: amp_unit появится позже
        # (initialization_form_elements_fsva); заголовки обновятся
        # из _apply_state_params при первом опросе прибора
        self._m1_refresh_unit()
        self._m1_markers_state_changed()

    def _setup_m1_table(self) -> None:
        """Поведение таблицы: выделение строками, равные колонки, высота."""
        t = self._m1_table
        t.setStyleSheet(Style.TABLE_BOX)
        t.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setHighlightSections(False)   # заголовок не жирнеет при выделении
        vh = t.verticalHeader()
        vh.setVisible(True)              # стандартная нумерация строк
        vh.setHighlightSections(False)   # номер строки не жирнеет
        vh.setMinimumSectionSize(M1_ROW_H)
        vh.setDefaultSectionSize(M1_ROW_H)
        t.setMinimumHeight(500)
        t.cellDoubleClicked.connect(self._m1_on_cell_double_clicked)
        # Выделение строк мышкой — на графике результатов
        t.itemSelectionChanged.connect(self._m1_res_update_selection)
        t.delete_requested.connect(self._m1_delete_selected)

    def _wire_m1_controls(self) -> None:
        """Подсказки и обработчики кнопок; чекбоксы/спинбокс — без сигналов."""
        w = self.sec_method_1.widgets
        for key, tip in (
            ('m1_open', 'Выбрать файл для загрузки в таблицу'),
            ('m1_save', 'Сохранить файл с результатами измерений'),
            ('m1_clear', 'Очистить таблицу с результатами измерений'),
            ('m1_search', 'Посчитать тактовую'),
            ('m1_s', 'Измерить сигналы'),
            ('m1_n', 'Измерить шумы'),
            ('m1_stop', 'Остановить измерения'),
            ('m1_sel_only', 'Измерять только выделенные в таблице частоты'),
            ('m1_screens', 'Сохранять скриншот при измерении'),
            ('m1_accum', 'Количество накоплений трассы при измерении'),
            ('tb_ft', 'Тактовая частота: результат расчёта или ручной ввод'),
            ('m1_ft_step', 'Установить шаг CF равным тактовой частоте'),
            ('m1_harmonic', 'Перестроить анализатор на гармонику N'),
            ('m1_ft_copy', 'Скопировать тактовую частоту в буфер обмена'),
            ('m1_gen_list', 'Генератор списка гармоник тактовой частоты'),
        ):
            w[key].setToolTip(tip)
        w['m1_open'].clicked.connect(self._m1_open_clicked)
        w['m1_save'].clicked.connect(self._m1_save_clicked)
        w['m1_clear'].clicked.connect(self._m1_clear_clicked)
        w['m1_add_cf'].clicked.connect(self._m1_add_cf_clicked)
        w['m1_add_mrk'].clicked.connect(self._m1_add_marker_clicked)
        w['m1_add_df'].clicked.connect(self._m1_add_delta_clicked)
        w['m1_search'].clicked.connect(self._m1_search_clicked)
        w['m1_gen_list'].clicked.connect(self._m1_gen_list_clicked)
        w['m1_s'].clicked.connect(self._m1_s_clicked)
        w['m1_n'].clicked.connect(self._m1_n_clicked)
        w['m1_stop'].clicked.connect(self._m1_stop_clicked)

        self._m1_btn_delta = w['m1_add_df']
        self.tb_ft = w['tb_ft']
        self.tb_ft.freq_accepted.connect(self._m1_ft_accepted)
        self.m1_harmonic = w['m1_harmonic']
        self.m1_ft_copy = w['m1_ft_copy']
        self.m1_ft_step = w['m1_ft_step']
        self.m1_ft_step.setEnabled(False)
        self.m1_ft_step.clicked.connect(self._m1_ft_step_clicked)
        self.m1_ft_copy.setEnabled(False)
        self.m1_harmonic.setEnabled(False)
        self.m1_harmonic.valueChanged.connect(self._m1_harmonic_changed)
        self.m1_ft_copy.clicked.connect(self._m1_ft_copy_clicked)

    def _m1_ft_accepted(self, hz: float) -> None:
        """Подтверждённый ввод тактовой: нормализовать текст в поле.

        FreqLineEdit уже отдал значение в Гц; задача — показать его
        в стандартной форме с размерностью (как label_center) и
        разрешить копирование. Прибору ничего не шлём: новое Ft
        применит спинбокс гармоники при следующей смене N.
        """
        self._m1_set_ft(hz)

    def _m1_set_ft(self, hz: float) -> None:
        """Занести тактовую частоту (Гц) в tb_ft с размерностью."""
        self.tb_ft.setText(self._format_freq(hz))
        self.m1_ft_copy.setEnabled(True)
        self.m1_harmonic.setEnabled(True)
        self.m1_ft_step.setEnabled(True)

    def _m1_refresh_unit(self, *_args) -> None:
        """Заголовки колонок 2/3 — по кэшу _current_amp_unit.

        Источник — тот же, что у легенды маркеров: значение,
        подтверждённое прибором (update_state) или взятое из файла
        снимка (_load_screen_state). Комбобокс amp_unit отражает
        фактическую настройку прибора и при загрузке снимка осознанно
        не меняется — поэтому он лишь запасной источник, пока кэш
        ещё не заведён (до первого кадра).
        """
        if getattr(self, '_m1_table', None) is None:
            return   # settings_method_1 ещё не выполнялся
        unit = getattr(self, '_current_amp_unit', None)
        if not unit:
            combo = getattr(self, 'amp_unit', None)
            unit = combo.currentText().strip() if combo is not None else ''
        self._m1_table.setHorizontalHeaderLabels(
            ['Частота, МГц', f'Usn, {unit or "дБм"}', f'Un, {unit or "дБм"}'])

    def _m1_ft_copy_clicked(self) -> None:
        """Скопировать содержимое tb_ft (с размерностью) в буфер обмена."""
        hz = self._freq_text_to_hz(self.tb_ft)
        if hz:
            QApplication.clipboard().setText(f'{hz/1e6:.6f}'.replace('.', ','))

    # --- Ядро таблицы: добавление, поиск, форматирование ------------------

    @staticmethod
    def _m1_fmt_mhz(freq_mhz: float) -> str:
        """МГц: до шести знаков после запятой, хвостовые нули отброшены."""
        s = f'{freq_mhz:.6f}'
        if '.' in s:
            s = s.rstrip('0').rstrip('.')
        return s

    @staticmethod
    def _m1_fmt_amp(value: float) -> str:
        """Амплитудные колонки: два знака после запятой."""
        return f'{value:.2f}'

    def _m1_find(self, freq_mhz: float) -> int | None:
        """Индекс строки с частотой freq_mhz или None (список отсортирован)."""
        i = bisect_left(self._m1_freqs, freq_mhz)
        if i < len(self._m1_freqs) and self._m1_freqs[i] == freq_mhz:
            return i
        return None

    def _m1_add_row(self, freq_mhz: float, usn: str = '', un: str = '') -> int:
        """Вставить строку по возрастанию частоты; вернуть её индекс."""
        idx = bisect_left(self._m1_freqs, freq_mhz)
        self._m1_freqs.insert(idx, freq_mhz)
        t = self._m1_table
        t.insertRow(idx)
        align = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        freq_it = QTableWidgetItem(self._m1_fmt_mhz(freq_mhz))
        # Первый столбец нередактируем: частоты меняются только добавлением
        freq_it.setFlags(freq_it.flags() & ~Qt.ItemFlag.ItemIsEditable)
        freq_it.setTextAlignment(align)
        it_usn = QTableWidgetItem(usn)
        it_un = QTableWidgetItem(un)
        it_usn.setTextAlignment(align)
        it_un.setTextAlignment(align)
        t.setItem(idx, 0, freq_it)
        t.setItem(idx, 1, it_usn)
        t.setItem(idx, 2, it_un)
        self._results_refresh()
        return idx

    def _m1_select_row(self, idx: int) -> None:
        """Выделить строку idx целиком (сняв прочие выделения)."""
        t = self._m1_table
        t.clearSelection()
        t.setCurrentCell(idx, 0)
        t.selectRow(idx)

    def _m1_near_freq(self, freq_mhz: float) -> tuple[float, float] | None:
        """Ближайшая существующая частота в пределах M1_CLOSE_FREQ_VBW_MULT
        × VBW; None — близкой нет либо VBW не определена.

        VBW — кэш _vbw_hz (кадры прибора и загруженные снимки),
        метка label_vbw — только запасной источник: при снимке она
        не заполняется, и разбор текста вернул бы None.
        """
        vbw_hz = getattr(self, '_vbw_hz', None)
        if vbw_hz is None:
            vbw_hz = self._freq_text_to_hz(self.label_vbw)
        if vbw_hz is None:
            return None
        thr_mhz = vbw_hz * M1_CLOSE_FREQ_VBW_MULT / 1e6
        i = bisect_left(self._m1_freqs, freq_mhz)
        best: tuple[float, float] | None = None   # (diff, сосед)
        for j in (i - 1, i):
            if 0 <= j < len(self._m1_freqs):
                diff = abs(self._m1_freqs[j] - freq_mhz)
                if diff < thr_mhz and (best is None or diff < best[0]):
                    best = (diff, self._m1_freqs[j])
        return None if best is None else best

    def _m1_try_add(self, freq_hz: float, usn: str = '', un: str = '') -> bool:
        """Добавить частоту (Гц) с проверками дубликата и близости.

        При близкой частоте выбор из трёх действий: добавить новую
        строку рядом, заменить близкую новой (её уровень теряется)
        или отказаться.
        """
        freq_mhz = freq_hz / 1e6
        if self._m1_find(freq_mhz) is not None:
            QMessageBox.information(
                self, _M1_TITLE,
                f'Частота {self._m1_fmt_mhz(freq_mhz)} МГц '
                f'уже есть в таблице.')
            return False
        near = self._m1_near_freq(freq_mhz)
        if near is not None:
            diff_mhz, neighbor = near
            box = QMessageBox(self)
            box.setWindowTitle(_M1_TITLE)
            box.setText(
                f'Есть очень близкая частота '
                f'{self._m1_fmt_mhz(neighbor)} МГц\n'
                f'(разница {self._format_freq(diff_mhz * 1e6)}).\n\n'
                'Добавить новую частоту, заменить близкую или отказаться?')
            b_add = box.addButton('Добавить',
                                  QMessageBox.ButtonRole.AcceptRole)
            b_repl = box.addButton('Заменить',
                                   QMessageBox.ButtonRole.DestructiveRole)
            box.addButton('Нет', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is b_repl:
                idx = self._m1_find(neighbor)
                if idx is not None:
                    self._m1_table.removeRow(idx)
                    self._m1_freqs.pop(idx)
                    self._results_refresh()
                # замена = удалить близкую и продолжить добавление
            elif box.clickedButton() is not b_add:
                return False
        idx = self._m1_add_row(freq_mhz, usn, un)
        self._m1_select_row(idx)
        return True

    def _m1_clear_table(self) -> None:
        self._m1_freqs.clear()
        self._m1_table.setRowCount(0)
        self._results_refresh()

    # --- Кнопки добавления частот ------------------------------------------

    def _m1_add_cf_clicked(self) -> None:
        """+Fц: центральная частота графика — из диапазона оси X.

        Ось точнее метки CF: метка — округлённый текст (~3 знака МГц),
        ось несёт полную частоту в Гц. Метка — запасной источник,
        пока кадров от прибора ещё не было.
        """
        if (getattr(self, '_current_x_min', None) is not None
                and getattr(self, '_current_x_max', None) is not None):
            hz = (self._current_x_min + self._current_x_max) / 2
        else:
            hz = self._freq_text_to_hz(self.label_center)
        if hz is None:
            QMessageBox.warning(self, _M1_TITLE,
                                'Центральная частота не определена.')
            return
        self._m1_try_add(hz)

    def _m1_add_marker_clicked(self) -> None:
        """+Fмрк: частота активного маркера + амплитуда его трассы."""
        num = self._marker_active
        if num is None:
            QMessageBox.warning(self, _M1_TITLE,
                                'Нет активного маркера — включите М1 или М2.')
            return
        entry = self._marker_entries[num]
        if entry['freq'] is None:
            QMessageBox.warning(self, _M1_TITLE,
                                'У активного маркера не задана частота.')
            return
        freqs, levels = self._trace_data_for_peak(entry['trace_idx'])
        amp = self._amp_at_freq(entry['freq'], levels, freqs)
        self._m1_try_add(
            entry['freq'],
            '' if amp is None or amp != amp else self._m1_fmt_amp(amp))

    def _m1_add_delta_clicked(self) -> None:
        """+∆Fмрк: среднее частот М1/М2; кнопка активна лишь при обоих."""
        f1 = self._marker_entries[1]['freq']
        f2 = self._marker_entries[2]['freq']
        if f1 is None or f2 is None:
            return          # страховка: кнопка должна быть неактивна
        self._m1_try_add((f1 + f2) / 2)

    def _m1_harmonic_changed(self, value: float) -> None:
        """Спинбокс гармоники: перестроить прибор на N × Ft.

        Работает только при подключённом анализаторе: без прибора
        смена значения игнорируется молча — перестраивать нечего.
        """
        if getattr(self, '_trace_worker', None) is None:
            return
        ft_hz = self._freq_text_to_hz(self.tb_ft)
        if ft_hz is None or ft_hz <= 0:
            return
        self._send_cmd(f'set_cf:{ft_hz * value:.0f}')

    def _m1_markers_state_changed(self) -> None:
        """Хук маркеров: +∆Fмрк активна только при обоих маркерах."""
        if getattr(self, '_m1_btn_delta', None) is None:
            return   # settings_method_1 ещё не выполнялся

        def ready(n: int) -> bool:
            e = self._marker_entries[n]
            return (e['line'] is not None and e['line'].isVisible()
                    and e['freq'] is not None)

        self._m1_btn_delta.setEnabled(ready(1) and ready(2))

    # --- Очистка, удаление, двойной клик -----------------------------------

    def _m1_clear_clicked(self) -> None:
        if self._m1_table.rowCount() == 0:
            return
        if QMessageBox.question(
                self, 'Очистка таблицы',
                'Очистить таблицу с результатами измерений?') \
                is not QMessageBox.StandardButton.Yes:
            return
        self._m1_clear_table()

    def _m1_delete_selected(self) -> None:
        """Delete в таблице: удалить выделенные строки после подтверждения."""
        if self._m1_seq is not None:
            return   # во время измерения таблицу не трогаем

        rows = sorted({i.row() for i in self._m1_table.selectedIndexes()},
                      reverse=True)
        if not rows:
            return
        if QMessageBox.question(
                self, 'Удаление строк',
                f'Удалить выделенные строки ({len(rows)})?') \
                is not QMessageBox.StandardButton.Yes:
            return
        for r in rows:
            self._m1_table.removeRow(r)
            # параллельный список режется тем же порядком
            self._m1_freqs.pop(r)
        self._results_refresh()

    def _m1_on_cell_double_clicked(self, row: int, col: int) -> None:
        """Двойной клик по частоте: перестроить прибор на эту частоту."""
        if col != 0:
            return
        it = self._m1_table.item(row, 0)
        if it is None:
            return
        try:
            hz = float(it.text().replace(',', '.')) * 1e6
        except ValueError:
            return
        self._send_cmd(f'set_cf:{hz:.0f}')

    # --- Загрузка файла -----------------------------------------------------

    def _m1_open_clicked(self) -> None:
        """Загрузка результатов: при непустой таблице — добавить/заменить.

        Файл валидируется целиком до загрузки: пустой файл, строка не
        из трёх полей через \\t или нечисловые поля (кроме первой
        строки-заголовка) — отказ без частичной загрузки.
        """
        replace = True
        if self._m1_table.rowCount() > 0:
            box = QMessageBox(self)
            box.setWindowTitle('Загрузка результатов')
            box.setText('В таблице уже есть строки. Что сделать с файлом?')
            b_add = box.addButton('Добавить строки',
                                  QMessageBox.ButtonRole.AcceptRole)
            b_repl = box.addButton('Заменить',
                                   QMessageBox.ButtonRole.DestructiveRole)
            box.addButton('Отмена', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is b_add:
                replace = False
            elif box.clickedButton() is not b_repl:
                return
        rows = self._m1_read_file()
        if not rows:
            return
        if replace:
            self._m1_clear_table()
        added = skipped = 0
        first = None
        for f_mhz, usn, un in rows:
            if self._m1_find(f_mhz) is not None:
                skipped += 1
                continue
            idx = self._m1_add_row(f_mhz, usn, un)
            if first is None:
                first = idx
            added += 1
        if added:
            self._m1_select_row(first)
            self._results_expand()
        if skipped:
            QMessageBox.information(
                self, _M1_TITLE,
                f'Загружено строк: {added}. Пропущено дубликатов: {skipped}.')

    def _m1_read_file(self) -> list[tuple[float, str, str]]:
        """Выбрать и разобрать файл; [] — отмена/брак.

        Формат: одно–три числа через \\t в строке (одно — только
        частота, два — частота и Usn; хвост свыше трёх полей
        игнорируется); первая строка может быть заголовком (не числа —
        игнорируется). Кодировка: utf-8, при сбое — cp1251.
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
        if not any(ln.strip() for ln in lines):
            QMessageBox.warning(self, 'Загрузка результатов', 'Файл пуст.')
            return []
        rows = []
        for i, ln in enumerate(lines):
            parsed = self._m1_parse_row(ln.split('\t'))
            if parsed is None:
                if i == 0:
                    continue   # строка заголовков колонок — пропустить
                QMessageBox.warning(
                    self, 'Загрузка результатов',
                    f'Строка {i + 1}: ожидались одно–три числовых значения '
                    f'через табуляцию.\nЗагрузка прервана.')
                return []
            rows.append(parsed)
        return rows

    @staticmethod
    def _m1_parse_row(parts: list[str]) -> tuple | None:
        """(частота МГц, Usn, Un) или None.

        Правила разбора строки:
        - три числовых поля — частота и оба уровня (как раньше);
        - одно числовое поле — только частота, уровни пустые;
        - два числовых поля — частота и Usn, Un пустой;
        - хвостовые пустые поля ('4444\\t', '10\\t20\\t30\\t') не мешают:
          срезаются до разбора;
        - хвост свыше трёх полей игнорируется;
        - нечисловые значения среди первых трёх полей — брак (None).
        """
        # Хвостовые пустые поля не считаются данными: '4444\t' —
        # строка из одного значения
        while parts and not parts[-1].strip():
            parts.pop()
        vals = [p.strip().replace(',', '.') for p in parts[:3]]
        try:
            f = float(vals[0])
            usn = float(vals[1]) if len(vals) > 1 else None
            un = float(vals[2]) if len(vals) > 2 else None
        except ValueError:
            return None
        return (f,
                Method1Mixin._m1_fmt_amp(usn) if usn is not None else '',
                Method1Mixin._m1_fmt_amp(un) if un is not None else '')

    def _m1_ft_step_clicked(self) -> None:
        """→Шаг: тактовую из tb_ft — в поле шага CF и прибору."""
        hz = self._freq_text_to_hz(self.tb_ft)
        if not hz:
            return   # страховка: кнопка активна лишь при валидной Ft
        self.tb_cfstep.setText(self._format_freq(hz))
        self._send_cmd(f'cfstep_set:{hz:.0f}')

    # --- Сохранение файла ---------------------------------------------------

    def _m1_save_clicked(self) -> None:
        """Сохранить таблицу в TXT: строки через \\t (без шапки).

        Дробная часть — запятая (соглашение Excel/локали ru), в ячейках
        таблицы точка не трогается: конвертация только на этапе записи.
        Обратная загрузка понимает обе формы (_m1_parse_row заменяет
        запятую на точку) и строки-заголовки старых файлов — тоже.
        """
        t = self._m1_table
        if t.rowCount() == 0:
            QMessageBox.information(self, 'Сохранение результатов',
                                    'Таблица пуста — сохранять нечего.')
            return
        path, _ = QFileDialog.getSaveFileName(
            self, 'Сохранение результатов',
            os.path.join(self.work_dir(), 'method1.txt'),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        if not path.lower().endswith('.txt'):
            path += '.txt'

        def comma(cell: str) -> str:
            # Ячейка без точки — заголовочный текст, замены не боится:
            # запятых вне чисел в колонках 0–2 нет
            return cell.replace('.', ',')

        lines = []
        for r in range(t.rowCount()):
            lines.append('\t'.join(
                comma(t.item(r, c).text()
                      if t.item(r, c) is not None else '')
                for c in range(3)))
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')
        except OSError as exc:
            QMessageBox.warning(self, 'Сохранение результатов',
                                f'Файл не записан:\n{exc}')
            return

    def _m1_search_clicked(self) -> None:
        """Посчитать тактовую: интерактивный диалог по частотам.

        Выделено больше одной строки — расчёт только по выделенным,
        иначе — по всей таблице.
        """
        if not self._m1_freqs:
            QMessageBox.information(self, _M1_TITLE,
                                    'Таблица пуста — считать нечего.')
            return
        sel_rows = sorted({i.row()
                           for i in self._m1_table.selectedIndexes()})
        if len(sel_rows) > 1:
            freqs = sorted(self._m1_freqs[r] for r in sel_rows)
        else:
            freqs = sorted(self._m1_freqs)
        dlg = _M1SearchDialog(self, freqs)
        if dlg.exec() == QDialog.DialogCode.Accepted \
                and dlg._result is not None:
            self._m1_set_ft(dlg._result[0] * 1e6)

    # --------- Измерения СИГНАЛОВ -----------------------
    def _m1_s_clicked(self) -> None:
        """Измерить сигналы: максимум по N развёрткам в трассе 1."""
        self._m1_start_seq('S')

    def _m1_n_clicked(self) -> None:
        """Измерить шумы: детектор RMS, среднее по N развёрткам в трассе 2."""
        self._m1_start_seq('N')

    def _m1_start_seq(self, kind: str) -> None:
        """Общий запуск последовательности измерений S/N.

        Схема едина: Single, перестройка CF, пакет из N развёрток
        (кадр на каждую), уровень из буфера доп. трассы в столбец.
        Отличия S/N — в _M1_SEQ_CFG; для N дополнительно ставится
        детектор RMS (и возвращается по завершении).
        """
        cfg = self._M1_SEQ_CFG[kind]
        if getattr(self, '_m1_seq', None) is not None:
            return
        if self._measurement_running():
            QMessageBox.information(
                self, _M1_TITLE,
                'Идёт измерение другого метода — дождитесь окончания.')
            return
        if self._m1_table.rowCount() == 0:
            QMessageBox.information(self, _M1_TITLE,
                                    'Таблица пуста — измерять нечего.')
            return
        if self._trace_worker is None:
            QMessageBox.warning(self, _M1_TITLE,
                                'Анализатор не подключён.')
            return
        sel_only = self.sec_method_1.widgets['m1_sel_only'].isChecked()
        if sel_only:
            rows = sorted({i.row() for i in self._m1_table.selectedIndexes()})
            if not rows:
                QMessageBox.information(
                    self, _M1_TITLE,
                    'Галочка «Select» стоит, но строки не выделены.')
                return
        else:
            rows = list(range(self._m1_table.rowCount()))
        acc_text = self.sec_method_1.widgets[cfg['acc_key']] \
            .currentText().strip()
        if acc_text not in ADD_TRACE_MODE:
            QMessageBox.warning(
                self, _M1_TITLE,
                f'Неизвестный метод накопления: {acc_text or "—"}')
            return

        # Проверка покрытия частот диапазоном калибровки
        in_calib = self._m1_rows_in_calib(rows)
        if in_calib is not None and len(in_calib) < len(rows):
            if not in_calib:
                rng = self._current_tran_range
                QMessageBox.warning(
                    self, _M1_TITLE,
                    'Ни одна из выбранных частот не лежит в диапазоне '
                    f'применённой калибровки '
                    f'({self._format_freq(rng[0])} … '
                    f'{self._format_freq(rng[1])}).')
                return
            box = QMessageBox(self)
            box.setWindowTitle(_M1_TITLE)
            box.setText(
                f'Не все выбранные частоты лежат в диапазоне применённой '
                f'калибровки ({self._format_freq(self._current_tran_range[0])}'
                f' … {self._format_freq(self._current_tran_range[1])}).\n\n'
                f'В диапазоне: {len(in_calib)} из {len(rows)} частот.\n'
                'Измерить только частоты в диапазоне?')
            b_sub = box.addButton(
                'Только в диапазоне', QMessageBox.ButtonRole.AcceptRole)
            box.addButton('Отмена', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is not b_sub:
                return
            rows = in_calib

        if not self._m1_confirm(kind):
            return
        self._results_expand()

        self._m1_seq_stop = False
        m1 = self._marker_entries[1]
        self._m1_seq = {'kind': kind, 'col': cfg['col'], 'trace': cfg['trace'],
                        'rows': rows, 'idx': 0, 'freq_hz': None,
                        'phase': 'idle', 'watchdog': None,
                        'det_saved': self.combo_det.currentText(),
                        'acc_saved': self.combo_trace_acc.currentText(),
                        'acc_kind': ADD_TRACE_MODE[acc_text],
                        'radio_count': self.radio_count.isChecked(),
                        'trc_saved': {
                            t: (getattr(self, f'trc_{t}_on').currentText(),
                                getattr(self, f'trc_{t}_acc').currentText())
                            for t in (1, 2)},
                        'mrk1_saved': {
                            'on': (m1['line'] is not None
                                   and m1['line'].isVisible()),
                            'freq': m1['freq'],
                            'frac': m1['frac'],
                            'hold': m1['hold'],
                            'autopeak': m1['autopeak']}}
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
        self._m1_seq_lock_ui(True)
        # Блокируем элементы управления анализатором
        self._set_analyzer_controls_enabled(False)
        # Мышь над графиком — тоже под замок: пан/зум посреди прогона
        # послали бы set_cf/set_span поверх перестройки последовательности
        self.plotWidget.setMouseEnabled(x=False)
        # Кнопки подключения/отключения — тоже под замок:
        # разрыв соединения посреди прогона оставит прибор в Single
        # без шансов на восстановление
        if getattr(self, 'but_analyzer_conn', None) is not None:
            self.but_analyzer_conn.setEnabled(False)

        self._ensure_unpaused()

        # Single — явной командой: иначе INIT;*OPC? в Continuous
        # возвращается мгновенно и синхронизации нет
        self._send_cmd('sweep_mode:single')
        self._set_checked(self.radio_single, True)
        self._set_checked(self.radio_count, False)
        self._update_sweep_init()

        # Детектор измерения — из комбобокса этого типа измерений;
        # сохранённый детектор прибора вернём в _m1_finish
        det_name = self.sec_method_1.widgets[cfg['det_key']].currentText()
        det_code = DETECTORS_FSVA.get(det_name.strip())
        if det_code:
            self._send_cmd(f'det_set:{det_code}')

        # Доп. трасса: включить (чисто GUI). Вид накопления — явный,
        # из комбобокса измерений: буфер программы выполняет метод сам
        trc_on = getattr(self, f'trc_{cfg["trace"]}_on')
        trc_on.blockSignals(True)
        trc_on.setCurrentText(TRACE_ON)
        trc_on.blockSignals(False)
        self._acc_clear(cfg['trace'])
        # Явный вид — ПОСЛЕ _acc_clear (тот затирает kind в None)
        self._acc_entries()[cfg['trace']]['kind'] = \
            ADD_TRACE_MODE[acc_text]

        # Прибор на время прогона — Clear Write: иначе Max Hold на
        # приборе превращал бы каждый приходящий кадр в бегущий максимум,
        # и Average буфера усреднял бы максимумы. Метод честно считает
        # буфер по сырым кадрам.
        self._send_cmd('trace_acc_set:Clear Write')
        self._update_acc_legend()

        # Основную трассу скрыть на время измерения: сигнал чекбокса
        # сам вызовет on_main_visible_changed(False) — кривая спрячется,
        # легенда и маркеры пересоберутся. Прибору ничего не шлём.
        # На накопление скрытие не влияет: буферы копятся из кадров
        # независимо от видимости основной кривой.
        self.chk_main_visible.setChecked(False)

        self._trace_worker.state_ready.connect(self._m1_on_frame)
        self._trace_worker.sweeps_done.connect(self._m1_on_sweeps_done)
        QTimer.singleShot(0, self._m1_next_frequency)

    def _m1_confirm(self, kind: str) -> bool:
        """Подтверждение и сводка текущих настроек измерения."""
        cfg = self._M1_SEQ_CFG[kind]
        w = self.sec_method_1.widgets
        n = int(w['m1_accum'].value())
        span_hz = self._freq_text_to_hz(self.label_span)
        span_str = self._format_freq(span_hz) if span_hz is not None else '—'
        acc_text = w[cfg['acc_key']].currentText().strip()
        # Строка про частоты — по чекбоксу Select
        freqs_str = ('только выделенные'
                     if w['m1_sel_only'].isChecked() else 'вся таблица')
        # Строки про скриншоты и рабочую папку: папка показывается
        # только когда скриншоты сохраняются — иначе путь ни к чему
        if w['m1_screens'].isChecked():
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
        text = (f'Режим {cfg["title"]}.\n\n'
                f'Накоплений:\t{n}, {acc_text or "—"}\n'
                f'Детектор:\t{w[cfg["det_key"]].currentText() or "—"}\n'
                f'RBW/VBW\t{self._rbw_str or "—"}/{self._vbw_str or "—"}\n'
                f'Span\t\t{span_str}\n'
                f'Аттенюатор:\t{self.label_atten.text().strip() or "—"} дБ\n'
                f'Предусилитель:\t{self.combo_preamp.currentText() or "—"}\n'
                'Калибровка:\t'
                f'{self.transducer.currentText().strip() or "—"}\n'
                f'{screens_line}'
                f'{folder_line}'
                f'Частоты:\t{freqs_str}'
                '\n\n'
                'Приступить?')
        return QMessageBox.question(
            self, _M1_TITLE, text) is QMessageBox.StandardButton.Yes

    def _m1_on_sweeps_done(self) -> None:
        seq = self._m1_seq
        if seq is None or seq['phase'] != 'sweep':
            return
        if self._m1_seq_stop:
            self._m1_finish()
            return
        seq['phase'] = 'read'

    def _m1_next_frequency(self) -> None:
        """Очередная частота: только set_cf."""
        seq = self._m1_seq
        if seq is None:
            return
        if self._m1_seq_stop or seq['idx'] >= len(seq['rows']):
            self._m1_finish(done=True)
            return
        row = seq['rows'][seq['idx']]
        hz = self._m1_freqs[row] * 1e6      # таблица хранит МГц
        self._m1_set_row_highlight(row)
        seq['freq_hz'] = hz
        seq['phase'] = 'tune'
        self._send_cmd(f'set_cf:{hz:.0f}')
        self._m1_start_watchdog()

    def _m1_on_frame(self, state) -> None:
        """Полные кадры ведут фазы tune/sweep/read (quick-кадры мимо).

        tune: ждём кадр с подтверждённым центром → очищаем буфер
        трассы 1 и ставим пакет развёрток. sweep: кадры пакета
        накапливает буфер, сами они для машины не действия. read:
        первый полный кадр после sweeps_done — буфер готов, пишем
        уровень и переходим к следующей частоте.
        """
        seq = self._m1_seq
        if seq is None:
            return
        if not state.freqs or not state.levels:
            return   # quick_state или пустой кадр — для фаз не годится
        if self._m1_seq_stop:
            self._m1_finish()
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
            self._acc_clear(seq['trace'])
            self._acc_entries()[seq['trace']]['kind'] = seq['acc_kind']
            self._m1_show_other_trace()
            seq['phase'] = 'sweep'
            n = int(self.sec_method_1.widgets['m1_accum'].value())
            self._m1_acc_prog.start(n)
            self._trace_worker.send_command(f'sweep_batch:{n}')
            return

        if seq['phase'] == 'sweep':
            self._m1_acc_prog.step()
            return

        if seq['phase'] == 'read':
            freqs, levels = self._trace_data_for_peak(seq['trace'] + 1)
            if freqs is None or levels is None or not len(levels):
                return
            amp = self._amp_at_freq(seq['freq_hz'], levels, freqs)
            row = seq['rows'][seq['idx']]
            it = self._m1_table.item(row, seq['col'])
            if it is not None:
                it.setText('' if amp is None or amp != amp
                           else self._m1_fmt_amp(amp))
            self._results_refresh()
            self._m1_save_screenshot()
            seq['idx'] += 1
            seq['phase'] = 'idle'
            QTimer.singleShot(0, self._m1_next_frequency)

    def _m1_start_watchdog(self) -> None:
        """Таймер сбоя на весь шаг частоты: tune + N кадров."""
        seq = self._m1_seq
        old = seq.get('watchdog')
        if old is not None:
            old.stop()
            old.deleteLater()
        n = int(self.sec_method_1.widgets['m1_accum'].value())
        sec = self._m1_sweeptime_sec() or 0.1
        timeout_ms = max(10_000, int((n + 2) * sec * 1000 * 3) + 5_000)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(timeout_ms)
        timer.timeout.connect(self._m1_watchdog_fired)
        seq['watchdog'] = timer
        timer.start()

    def _m1_sweeptime_sec(self) -> float | None:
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

    def _m1_watchdog_fired(self) -> None:
        if self._m1_seq is not None:
            QMessageBox.warning(self, _M1_TITLE,
                                'Измерение не завершилось (таймаут).')
            self._m1_finish()

    def _m1_stop_clicked(self) -> None:
        """Стоп: прервать последовательность. Восстановить настройки:
        детектор, накопление прибора, режим развёртки,
        обе доп. трассы, видимость основной и маркер 1.
        """
        if self._m1_seq is not None:
            self._m1_seq_stop = True
            self._m1_finish()

    def _m1_finish(self, done: bool = False) -> None:
        seq, self._m1_seq = self._m1_seq, None
        self._m1_seq_stop = False
        if seq is None:
            return
        wd = seq.get('watchdog')
        if wd is not None:
            wd.stop()
            wd.deleteLater()
        worker = self._trace_worker
        if worker is not None:
            for sig, slot in ((worker.sweeps_done, self._m1_on_sweeps_done),
                              (worker.state_ready, self._m1_on_frame)):
                try:
                    sig.disconnect(slot)
                except TypeError:
                    pass
        self._m1_seq_lock_ui(False)
        self._m1_acc_prog.finish()
        self._m1_set_row_highlight(None)
        self._set_analyzer_controls_enabled(True)
        self.plotWidget.setMouseEnabled(x=True)
        if getattr(self, 'but_analyzer_conn', None) is not None:
            self.but_analyzer_conn.setEnabled(True)

        # Единственное приборное изменение сверх CF — режим развёртки:
        # возвращаем его явно (иначе INIT не ждёт развёртки в будущем
        # прогоне, а экран сейчас замер бы в Single)
        if seq['radio_count']:
            self._send_cmd('sweep_mode:cont')
        else:
            self._send_cmd('sweep_mode:single')
        self._set_checked(self.radio_count, seq['radio_count'])
        self._set_checked(self.radio_single, not seq['radio_count'])
        self._update_sweep_init()

        # Детектор прибора — вернуть то, что было до прогона
        code = DETECTORS_FSVA.get(seq['det_saved'])
        if code:
            self._send_cmd(f'det_set:{code}')
        else:
            print('[M1] детектор до измерения не определён, '
                  f'на приборе остался {seq["det_saved"] or "?"}')

        # Накопление прибора — вернуть то, что было до прогона
        code = TRACE_ACC.get(seq['acc_saved'])
        if code:
            self._send_cmd(f'trace_acc_set:{code}')
        else:
            print('[M1] накопление до измерения не определено, '
                  'на приборе остался Clear Write')

        # Трассы 1/2 — вернуть то, что было до прогона. Сигналы не
        # глушим: за комбобоксами команд прибору нет, а внутренняя
        # логика накопления должна узнать о выключении трассы.
        # Буферы очищаем: если трасса возвращается включённой, её
        # накопление должно начаться с чистого листа, а не продолжать
        # измерные максимумы/средние.
        for t, (on_txt, acc_txt) in seq['trc_saved'].items():
            getattr(self, f'trc_{t}_on').setCurrentText(on_txt)
            getattr(self, f'trc_{t}_acc').setCurrentText(acc_txt)
            self._acc_clear(t)
        self._update_acc_legend()
        # Основная трасса — на экран независимо от того, что было
        # до прогона (ваше требование: всегда True, без сохранения)
        self.chk_main_visible.setChecked(True)

        # Маркер 1 — вернуть то, что было до прогона. Кнопку М1 не трогаем:
        # clicked-семантика сохраняется, инвариант «кнопка нажата ⇔ линия
        # видна» не нарушается.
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

        if done:
            QMessageBox.information(
                self, _M1_TITLE,
                f'{self._M1_SEQ_CFG[seq["kind"]]["done"]}: '
                f'обработано частот — {len(seq["rows"])}.')

    def _m1_seq_lock_ui(self, locked: bool) -> None:
        w = self.sec_method_1.widgets
        for key in ('m1_open', 'm1_save', 'm1_clear',
                    'm1_add_cf', 'm1_add_mrk', 'm1_add_df', 'm1_search',
                    'm1_harmonic', 'm1_ft_copy', 'm1_gen_list',
                    'tb_ft', 'm1_ft_step',
                    'm1_s', 'm1_n', 'm1_accum',
                    'm1_sel_only', 'm1_screens', 'm1_det_s', 'm1_det_n',
                    'm1_acc_s', 'm1_acc_n'):
            w[key].setEnabled(not locked)
        # Секция маркеров: на время прогона глушится целиком, при
        # снятии замка возвращает штатную активность по состоянию
        self._set_markers_locked(locked)
        if not locked:
            ft_ok = self._freq_text_to_hz(self.tb_ft) is not None
            self.m1_ft_copy.setEnabled(ft_ok)
            self.m1_harmonic.setEnabled(ft_ok)
            self.m1_ft_step.setEnabled(ft_ok)
            # Зависимые кнопки: их активность определяется состоянием
            # (маркерами), а не снятием блокировки прогона
            self._m1_markers_state_changed()

    @staticmethod
    def _m1_file_freq(freq_hz: float) -> str:
        """МГц для имени файла снимка: как частота в таблице
        (_m1_fmt_mhz) — до шести знаков после запятой, хвостовые нули
        отброшены (937.56 → '937.56', 937.5 → '937.5').

        Прежнее отсечение до одного знака заставляло близкие частоты
        (937.51 и 937.59) писать и читать один файл '937.5.json' —
        пары сигнал/шум склеивались неверно.
        """
        return Method1Mixin._m1_fmt_mhz(freq_hz / 1e6)

    def _m1_save_screenshot(self) -> None:
        """Сохранить/дополнить снимок по частоте строки (галочка Screen).

        Файл '<частота>.json' в рабочей директории, имя — МГц как в
        таблице (_m1_file_freq, до шести знаков). Автоснимок несёт
        только измеряемую сейчас трассу: ни основной трассы (trace_0/
        trc_0_data), ни трассы другого прогона в нём нет. Если файл
        уже есть — чужая трасса сохранённого снимка не трогается:
        update() не изменяет ключи, отсутствующие в fresh.
        """
        if not self.sec_method_1.widgets['m1_screens'].isChecked():
            return
        seq = self._m1_seq
        if seq is None or seq['freq_hz'] is None:
            return
        path = os.path.join(self.work_dir(),
                            f'{self._m1_file_freq(seq["freq_hz"])}.json')
        fresh = self._build_json_payload(self._collect_export_data())

        # В снимок идёт только измеряемая трасса: основная и чужая
        # (другого прогона) — вычищаются ещё до ветвления слияния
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
                # Нечитаемый снимок не должен ронять измерение:
                # файл перезаписывается целиком
                print(f'[M1] снимок {path} не читается, перезаписываю: {exc}')

        if existing is None:
            payload = fresh
        else:
            payload = existing
            # Файлы старой версии могли содержать основную трассу —
            # вычищаем. Ключи чужой трассы из existing не удаляем:
            # fresh их не содержит, update() их сохранит как есть.
            payload.pop('trace_0', None)
            payload.pop('trc_0_data', None)
            payload.update(fresh)

        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
        except OSError as exc:
            print(f'[M1] снимок {path} не записан: {exc}')

        self._m1_save_png()

    def _m1_show_other_trace(self) -> None:
        """Показать чужую трассу из снимка на время прогона.

        При измерении N — трасса 1 из файла '<частота>.json' (прогон S),
        при измерении S — трасса 2 (прогон N). Режим трассы ставится
        в Hold именно в комбобоксе РЕЖИМА (trc_{n}_on): заморозку
        _update_acc_traces определяет по нему, комбобокс типа накопления
        на Hold не влияет. Файла или данных в нём нет — трасса
        выключается. Сигналы комбобокса глушатся: программная смена
        режима не должна ни сбрасывать буферы, ни трогать маркеры.
        """
        seq = self._m1_seq
        other = 3 - seq['trace']   # 1 при измерении N, 2 при измерении S
        self._acc_clear(other)
        combo_on = getattr(self, f'trc_{other}_on', None)
        if combo_on is None:
            return
        path = os.path.join(self.work_dir(),
                            f'{self._m1_file_freq(seq["freq_hz"])}.json')
        data, _, acc_code = [], None, None
        if os.path.exists(path):
            try:
                with open(path, encoding='utf-8') as f:
                    p = json.load(f)
                if isinstance(p, dict):
                    data = p.get(f'trc_{other}_data') or []
                    desc = p.get(f'trace_{other}') or {}
                    acc_code = desc.get('trc_acc')
            except (OSError, json.JSONDecodeError) as exc:
                # Кривая сравнения — вспомогательная функция: её сбой
                # не должен ронять измерение
                print(f'[M1] снимок {path} не читается: {exc}')

        combo_on.blockSignals(True)
        combo_on.setCurrentText(TRACE_HOLD if data else TRACE_OFF)
        combo_on.blockSignals(False)
        if not data:
            return
        self._load_hold_trace(
            other, [row[0] for row in data], [row[1] for row in data])
        # Вид накопления — из снимка: легенда чужой кривой покажет метод,
        # которым он был снят
        if acc_code in ADD_TRACE_MODE.values():
            self._acc_entries()[other]['kind'] = acc_code
        self._update_acc_legend()

    def _m1_set_row_highlight(self, row: int | None) -> None:
        """Подсветить строку row мягким жёлтым (None — снять подсветку).

        Фон ставится всем трём ячейкам строки; None в BackgroundRole
        возвращает ячейке обычный вид. Подсвеченной считается ровно
        одна строка — индекс хранится в _m1_hl_row и не потеряется,
        даже если ячейки перезаписывались значениями измерения.
        """
        t = self._m1_table
        if self._m1_hl_row is not None and self._m1_hl_row < t.rowCount():
            for c in range(3):
                it = t.item(self._m1_hl_row, c)
                if it is not None:
                    it.setData(Qt.ItemDataRole.BackgroundRole, None)
        self._m1_hl_row = None
        if row is None or row >= t.rowCount():
            return
        brush = QBrush(QColor(Style.M1_ROW_HIGHLIGHT))
        for c in range(3):
            it = t.item(row, c)
            if it is not None:
                it.setData(Qt.ItemDataRole.BackgroundRole, brush)
        self._m1_hl_row = row
        self._m1_res_update_selection()

    def _m1_save_png(self) -> None:
        """Скриншот графика рядом со снимком json (метод 1).

        Сохраняется, когда на графике обе доп. трассы с данными:
        измеряемая (её накопление из пакетов) и чужая (Hold-кривая,
        загруженная из снимка другого прогона) — то есть ровно в момент
        сравнения сигнал/шум. Имя '<частота>.png', как у json-снимка.
        """
        seq = self._m1_seq
        if seq is None or seq['freq_hz'] is None:
            return
        entries = self._acc_entries()
        if any(entries[n]['arr'] is None or entries[n]['curve'] is None
               for n in (1, 2)):
            return   # обе кривые сравнения на графике — редкий момент
        path = os.path.join(self.work_dir(),
                            f'{self._m1_file_freq(seq["freq_hz"])}.png')
        try:
            self.plotWidget.grab().save(path)
        except (OSError, RuntimeError) as exc:
            # Скриншот — вспомогательный продукт: сбой не должен
            # ронять измерение
            print(f'[M1] скриншот {path} не записан: {exc}')

    def _m1_rows_in_calib(self, rows: list[int]) -> list[int] | None:
        """Отфильтровать строки по диапазону применённой калибровки.

        Returns:
            None — проверка не нужна: калибровка не выбрана либо её
            границы ещё не пришли кадром (_current_tran_range пуст).
            list — индексы строк, частоты которых лежат в диапазоне
            калибровки (границы включительно).
        """
        rng = getattr(self, '_current_tran_range', None)
        if rng is None:
            return None
        lo, hi = rng
        return [r for r in rows if lo <= self._m1_freqs[r] * 1e6 <= hi]

    def _m1_insert_freqs(self, freqs: list[float]) -> tuple[int, int]:
        """Вставить частоты (МГц) в таблицу, пропуская дубликаты.

        Возвращает (добавлено, пропущено). Проверку близости не
        выполняем: список генерируется аналитически, диалог вопроса
        на каждую строку пакетной вставки не нужен.
        """
        first = None
        added = skipped = 0
        for f in freqs:
            if self._m1_find(f) is not None:
                skipped += 1
                continue
            idx = self._m1_add_row(f)
            if first is None:
                first = idx
            added += 1
        if first is not None:
            self._m1_select_row(first)
            self._results_expand()
        return added, skipped

    def _m1_gen_list_clicked(self) -> None:
        """Кнопка списка гармоник: открыть генератор."""
        _M1HarmonicDialog(self).exec()
