from PyQt6 import sip
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QFormLayout, QFrame, QHBoxLayout, QLabel,
                             QMessageBox, QPushButton, QScrollArea,
                             QSizePolicy, QSpacerItem, QToolButton,
                             QVBoxLayout, QWidget)

from gui.controls import fsva3013_ctrl as FSVA
from gui.controls.connect import SECTION_INSTR
from gui.controls.controls import CollapsibleSection
from gui.controls.methods.method_1 import SECTION_M1
from gui.controls.methods.method_2 import SECTION_M2
from gui.controls.methods.method_3 import SECTION_M3
from gui.controls.methods.method_4 import SECTION_M4
from gui.controls.rfgen import SECTION_RFGEN
from gui.controls.singen import SECTION_SINGEN
from gui.controls.trig import SECTION_TRIG
from gui.mixins.methods.method3_ctrl import Method3Ctrl
from gui.mixins.methods.method4_ctrl import Method4Ctrl
from gui.mixins.methods.settings import NAMES_METHODS, TYPE_METHODS
from gui.styles import Style


class PanelsMixin:
    """Миксин: инициализация трёх панелей окна (левая, средняя, правая).

    Левая — секции управления (CollapsibleSection), средняя — графики
    (настройка конкретного графика живёт в PlotMixin), правая — заготовка.
    """
    RIGHT_PANEL_MIN_W = 360   # развёрнутая панель
    RIGHT_PANEL_MAX_W = 360

    def settings_panels(self) -> None:
        """Инициализировать все панели окна. Одна точка входа из main."""
        self.settings_left_panel()
        self.settings_mid_panel()
        self.settings_right_panel()

    def settings_left_panel(self) -> None:
        """Создать и наполнить сворачивающиеся секции левой панели.

        Секции живут в собственном контейнере внутри QScrollArea:
        когда сумма раскрытых секций выше окна, появляется вертикальная
        прокрутка вместо сжатия контролов. layout_left из .ui остаётся
        пустым и служит только посадочным местом области прокрутки.
        """
        form = self.findChild(QFormLayout, 'layout_left')
        form.setSpacing(5)

        holder = form.parentWidget()    # formLayoutWidget из .ui
        parent = holder.parentWidget()  # «widget» — контейнер левой панели
        if parent.layout() is None:
            lay = QVBoxLayout(parent)
            lay.setContentsMargins(5, 5, 5, 5)
            lay.setSpacing(0)
            lay.addWidget(holder)

        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        self.sec_instr = CollapsibleSection("Подключение к приборам")
        self.sec_instr.add_inputs(SECTION_INSTR)
        self.sec_instr._toggle(True)

        self.sec_rfgen = CollapsibleSection("Управление генератором ВЧ")
        self.sec_rfgen.add_inputs(SECTION_RFGEN)
        self.sec_rfgen._toggle(False)

        self.sec_singen = CollapsibleSection("Управление генератором НЧ")
        self.sec_singen.add_inputs(SECTION_SINGEN)
        self.sec_singen._toggle(False)

        self.sec_trig = CollapsibleSection("Акустический триггер")
        self.sec_trig.add_inputs(SECTION_TRIG)
        self.sec_trig._toggle(False)

        self.sec_ampl = CollapsibleSection("Амплитуда")
        self.sec_ampl.add_inputs(FSVA.SECTION_AMP)
        self.sec_ampl._toggle(False)

        self.sec_freq = CollapsibleSection("Частота")
        self.sec_freq.add_inputs(FSVA.SECTION_FREQ)
        self.sec_freq._toggle(False)

        self.sec_rbw = CollapsibleSection("RBW, VBW")
        self.sec_rbw.add_inputs(FSVA.SECTION_RBW)
        self.sec_rbw._toggle(False)

        self.sec_sweep = CollapsibleSection("Sweep")
        self.sec_sweep.add_inputs(FSVA.SECTION_SWEEP)
        self.sec_sweep._toggle(False)

        self.sec_traces = CollapsibleSection("Traces")
        self.sec_traces.add_inputs(FSVA.SECTION_TRACES)
        self.sec_traces._toggle(False)

        self.sec_mrk = CollapsibleSection("Markers")
        self.sec_mrk.add_inputs(FSVA.SECTION_MRK)
        self.sec_mrk._toggle(False)

        for sec in (self.sec_instr, self.sec_rfgen, self.sec_singen,
                    self.sec_trig, self.sec_ampl, self.sec_freq, self.sec_rbw,
                    self.sec_sweep, self.sec_traces, self.sec_mrk):
            lay.addWidget(sec)

        # Всё лишнее место — в пустую строку: секции прижаты к верху
        spacer = QSpacerItem(
            20, 0,
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        lay.addSpacerItem(spacer)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setStyleSheet(Style.SCROLL_AREA)
        area.setWidget(content)
        form.addRow(area)

    def settings_mid_panel(self) -> None:
        """Настроить среднюю панель: графики и сопутствующие элементы."""
        self.settings_results()    # <- от ResultsMixin
        self.settings_plot()       # <- от PlotMixin
        self.settings_plot_actions()
        self.settings_markers()    # <- от MarkersMixin
        self.settings_waterfall()  # <- от WaterfallMixin

    def settings_right_panel(self) -> None:
        """Свернуть правую панель под кнопку-стрелку (как секции слева).

        layout_right из .ui пуст и не может быть «переложен» на другой
        виджет — Qt запрещает переносить родительский лейаут. Удаляем
        его и создаём заново с тем же именем внутри контейнера, который
        скрывается кнопкой. Будущие секции добавляются в
        self.layout_right как раньше.
        """
        old = self.widget_3.layout()
        if old is not None:
            sip.delete(old)

        content = QWidget()
        self.layout_right = QFormLayout(content)
        self.layout_right.setObjectName('layout_right')
        self.layout_right.setContentsMargins(0, 4, 0, 4)
        self.layout_right.setHorizontalSpacing(0)
        self.layout_right.setVerticalSpacing(4)

        header = QHBoxLayout()
        header.setContentsMargins(0, 4, 0, 4)
        header.setSpacing(4)

        self.but_right_toggle = QToolButton()
        self.but_right_toggle.setCheckable(True)
        self.but_right_toggle.setChecked(True)
        self.but_right_toggle.setArrowType(Qt.ArrowType.DownArrow)
        self.but_right_toggle.setStyleSheet(Style.BUTTON_HEADER)

        self.lbl_right_header = QLabel('Методы измерений')
        self.lbl_right_header.setStyleSheet(Style.LABEL_HEADER_SECTION)

        header.addWidget(self.but_right_toggle)
        header.addWidget(self.lbl_right_header)
        header.addStretch()

        header_container = QWidget()
        header_container.setLayout(header)
        header_container.setStyleSheet(Style.CONTAINER_HEADER)

        lay = QVBoxLayout(self.widget_3)
        lay.setContentsMargins(0, 5, 5, 0)
        lay.setSpacing(2)
        lay.addWidget(header_container, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(content)

        self._right_content = content

        self.but_right_toggle.toggled.connect(self._toggle_right_panel)
        self._toggle_right_panel(True)

        # Переключатели вида измерений
        self._build_type_buttons_row()

        # Рабочая директория — перед секциями методов (WorkDirMixin)
        self._build_workdir_row()

        # Секции методов (будущие измерения)
        self._create_method_sections()

        self._apply_method_visibility()   # стартовая видимость секций

        # Всё лишнее место — в пустую строку ниже секций (прижать к верху)
        spacer = QSpacerItem(
            20, 0,
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self.layout_right.setItem(
            self.layout_right.rowCount(),
            QFormLayout.ItemRole.SpanningRole, spacer)
        self._right_spacer = spacer

        header_container.mousePressEvent = lambda event: (
            self.but_right_toggle.setChecked(
                not self.but_right_toggle.isChecked()))

    def _toggle_right_panel(self, checked: bool) -> None:
        """Показать/скрыть правую панель по горизонтали (к правому краю)."""
        self._right_content.setVisible(checked)
        self.lbl_right_header.setVisible(checked)
        if checked:
            self.widget_3.setMinimumWidth(self.RIGHT_PANEL_MIN_W)
            self.widget_3.setMaximumWidth(self.RIGHT_PANEL_MAX_W)
            self.but_right_toggle.setArrowType(Qt.ArrowType.RightArrow)
        else:
            self.widget_3.setMinimumWidth(0)
            self.widget_3.setMaximumWidth(
                self.but_right_toggle.sizeHint().width() + 8)
            self.but_right_toggle.setArrowType(Qt.ArrowType.LeftArrow)

    def _create_method_sections(self) -> None:
        """Создать секции методов измерений на правой панели.

        Секции стартуют свёрнутыми и образуют эксклюзивную группу:
        раскрытая секция гасит остальные. Атрибуты sec_method_N
        сохраняются на окне — их читают миксины методов.
        """
        self._method_group: list[CollapsibleSection] = []
        for num, (title, schema) in enumerate(
                ((self._method_title(1), SECTION_M1),
                 (self._method_title(2), SECTION_M2),
                 (self._method_title(3), SECTION_M3),
                 (self._method_title(4), SECTION_M4),
                 ), start=1):
            section = self._add_method_section(title)
            section.add_inputs(schema)
            setattr(self, f'sec_method_{num}', section)
            self._method_group.append(section)
            # Активный метод графика результатов — раскрытая секция
            section.header_button.toggled.connect(
                lambda checked, n=num: self._set_active_method(n, checked))

        # Метод 1: таблица и обработчики (Method1Mixin)
        self.settings_method_1()
        # Метод 2: таблица и обработчики (Method2Mixin)
        self.settings_method_2()
        # Метод 3: контроллер — состояние и механика в объекте
        self._m3 = Method3Ctrl(self)
        self._m3.settings_method()
        # Метод 4:
        self._m4 = Method4Ctrl(self)   # после создания секции
        self._m4.settings_method()

    def _add_method_section(self, title: str) -> CollapsibleSection:
        """Создать одну секцию метода: свёрнутая, прижата к верху панели."""
        section = CollapsibleSection(title)
        section.set_exclusive_group(self._method_group)
        section._toggle(False)
        self.layout_right.addWidget(section)
        return section

    @staticmethod
    def _method_title(num: int) -> str:
        """Название секции метода N: NAMES_METHODS['name_N'] или
        «Метод измерений N», если ключа нет."""
        return NAMES_METHODS.get(f'name_{num}', f'Метод измерений {num}')

    # -------------------------------------------------------------------------
    # ----- Выбор методов измерений -------------------------------------------
    # -------------------------------------------------------------------------

    def _build_type_buttons_row(self) -> None:
        """Строка переключателей вида измерений (над «Рабочей папкой»).

        Группа 1 — эксклюзивная пара (ровно одна нажата всегда): клик по
        одной отжимает соседнюю; клик по единственной нажатой возвращается.
        Группа 2 — пара с минимумом «одна нажата»: клик по нажатой кнопке
        при отжатой соседней переносит нажатие на соседнюю; при нажатой
        соседней — просто снимается.
        Кросс-правило: при нажатой кнопке 1 группы 1 комбинация «нажата
        только кнопка 1 группы 2» запрещена — кнопка 2 группы 2
        дожимается автоматически.
        На время измерений переключение блокируется (_type_click_locked).
        Старт: А2+Б1
        """
        self._btn_guard = False   # глушитель рекурсии toggled-обработчиков
        self._method_visible = {}

        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)

        self._btn_g1 = []
        for i, text in enumerate(
            TYPE_METHODS.get('key1', ['Методы 1', 'Методы 2'])[:2]
        ):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setStyleSheet(Style.H_20_CHECK)
            b.setToolTip('Вид измерений — переключатель')
            b.toggled.connect(
                lambda checked, k=i: self._on_g1_toggled(k, checked))
            self._btn_g1.append(b)
            h.addWidget(b)

        h.addSpacing(8)

        self._btn_g2 = []
        for i, text in enumerate(
            TYPE_METHODS.get('key2', ['Тип 1', 'Тип 2'])[:2]
        ):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setStyleSheet(Style.H_20_CHECK)
            b.setToolTip('Область измерений — допускаются обе')
            b.toggled.connect(
                lambda checked, k=i: self._on_g2_toggled(k, checked))
            self._btn_g2.append(b)
            h.addWidget(b)

        h.addStretch(1)
        self.layout_right.addWidget(row)

        # Стартовое состояние: А2 + Б1 (№40) — кросс-правило (А1) не
        # задействовано, состояние валидно как есть. setChecked БЕЗ
        # глушителя: обработчики отработают (эксклюзив и кросс-правило
        # здесь — no-op), их вызов _apply_method_visibility безопасен —
        # секций ещё нет, метод выйдет по раннему return
        self._btn_g1[1].setChecked(True)
        self._btn_g2[0].setChecked(True)

    def _type_click_locked(self, btn) -> bool:
        """Клик по кнопке вида во время измерения — откат и сообщение.

        Откат — setChecked в исходное состояние под глушителем: без него
        toggled снова вошёл бы в обработчик и менял бы состояние.
        """
        if not self._measurement_running():
            return False
        self._btn_guard = True
        btn.setChecked(not btn.isChecked())
        self._btn_guard = False
        QMessageBox.information(
            self, 'Методы измерений',
            'Идёт измерение — переключение вида недоступно.')
        return True

    def _on_g1_toggled(self, idx: int, checked: bool) -> None:
        """Группа 1: эксклюзив, ровно одна нажата.

        Нажатие одной отжимает соседнюю; снятие единственной нажатой
        возвращается (состояний «ни одной» нет). Кросс-правило группы 2
        применяется в обоих ветках — оно инвариант состояния.
        """
        if self._btn_guard:
            return
        btn = self._btn_g1[idx]
        if self._type_click_locked(btn):
            return
        self._btn_guard = True
        try:
            if checked:
                other = 1 - idx
                if self._btn_g1[other].isChecked():
                    self._btn_g1[other].setChecked(False)
            else:
                btn.setChecked(True)   # единственную не снять — вернуть
            if self._btn_g1[0].isChecked() \
                    and self._btn_g2[0].isChecked() \
                    and not self._btn_g2[1].isChecked():
                self._btn_g2[1].setChecked(True)
        finally:
            self._btn_guard = False
        self._apply_method_visibility()

    def _on_g2_toggled(self, idx: int, checked: bool) -> None:
        """Группа 2: минимум одна нажата всегда.

        Нажатие свободно (обе могут стоять). Снятие: при отжатой соседней
        нажатие переходит на неё (единственную снять нельзя — снимающий
        клик отжимает её и нажимает соседнюю); при нажатой соседней —
        просто снимается. Кросс-правило: при нажатой А1 клик по Б2 в
        состоянии «нажаты обе» игнорируется — иначе возникла бы
        запрещённая комбинация А1 + только Б1.
        """
        if self._btn_guard:
            return
        btn = self._btn_g2[idx]
        if self._type_click_locked(btn):
            return
        self._btn_guard = True
        try:
            if not checked:
                other = 1 - idx
                if not self._btn_g2[other].isChecked():
                    self._btn_g2[other].setChecked(True)
            if self._btn_g1[0].isChecked() \
                    and self._btn_g2[0].isChecked() \
                    and not self._btn_g2[1].isChecked():
                self._btn_g2[1].setChecked(True)
        finally:
            self._btn_guard = False
        self._apply_method_visibility()

    def _apply_method_visibility(self) -> None:
        """Показать секции методов, чьи минимальные условия выполнены.

        М1 и М2 — А2 и Б1; М3 — А2 и Б2; М4 — А1 и Б2 (№39 —
        предположение об опечатке в ТЗ, подтвердить). Скрытие раскрытой
        секции сворачивает её; если раскрытых не осталось — раскрывается
        первая видимая: _active_method_num не должен указывать на
        скрытый метод. Состояние видимости ведётся явно (_method_visible):
        isVisible() до первого показа окна всегда False — по нему
        стартовое скрытие не сработало бы.
        """
        if not getattr(self, '_method_group', None):
            return
        g1_first = self._btn_g1[0].isChecked()
        b1 = self._btn_g2[0].isChecked()
        b2 = self._btn_g2[1].isChecked()
        vis = {1: not g1_first and b1,
               2: not g1_first and b1,
               3: not g1_first and b2,
               4: g1_first and b2}
        hidden_expanded = False
        expanded = None
        for num, sec in enumerate(self._method_group, start=1):
            show = vis[num]
            was = self._method_visible.get(num, True)
            if not show and was:
                if sec.header_button.isChecked():
                    # Скрыть раскрытую: свернуть — обработчик секции
                    # снимет её как активный метод
                    sec.header_button.setChecked(False)
                    hidden_expanded = True
                sec.setVisible(False)
            elif show:
                sec.setVisible(True)
                if sec.header_button.isChecked():
                    expanded = num
            self._method_visible[num] = show
        if hidden_expanded and expanded is None:
            for num, sec in enumerate(self._method_group, start=1):
                if vis[num]:
                    sec.header_button.setChecked(True)
                    break
