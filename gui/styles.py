"""Стили и константы оформления формы программы.

Единая точка правды по цветам, размерам и QSS-стилям. Блоки:
рамки/заголовки секций, цвета контролов, геометрия, шрифты,
настройки графика, функции стиля, шевроны SVG, словарь QSS-стилей.

«механизм тем»: палитра выбирается при импорте,
смена на ходу потребует перегенерации QSS и SVG
"""
import tempfile
from enum import StrEnum
from pathlib import Path

from function import resource_path
from gui.theme import LIGHT

# --- Тема ----------------------------------------------------------------

_COLORS_LIGHT = {
    'color_bg': '#ffffff',
    'window_bg': "#f5f5f5",
    'disabled_bg': '#c4c4c4',
    'disabled_fg': '#777777',
    'ctrl_enable_text': '#000000',
    'border_ctrl': '#ababab',
    'ctrl_hover_bg': "#bbbbbb",
    'ctrl_pressed_bg':  "#8ECE7F",  # '#d0d0d0',
    'select_bg': '#3399ff',
    'border': '#777777',
    'header_color': '#2c3e50',
    'header_bg': '#e8eef5',
    'header_hover_bg': '#d0d1d3',
    'plot_label_color': '#000000',
    'sound_on_bg': '#00b050',       # кнопка Вкл генератора: включено
    # --- Полотно графика: трассы, маркеры, метки ---
    'plot_errors': '#ff0000',       # UNCAL, OVLD, ... — индикация ошибок
    'plot_background': 'transparent',   # фон полотна ('palette' — системный)
    'main_trace': '#5353fd',        # основной график трассы
    'acc_trace_1': '#d9822b',       # кривая доп. трассы 1
    'acc_trace_2': '#4aa52f',       # кривая доп. трассы 2
    'marker_1': '#b83dc4',          # маркер М1
    'marker_2': '#00a0a0',          # маркер М2
    'marker_label_text': '#ffffff',  # текст ярлычка маркера
    'chpower_region': '#9ed2ff',    # область при маркере, измеряющем мощность
    'chpwr_legend': "#2f5d8a",
    'wf_marker': "#ff5100",    # линия на водопаде
    # --- таблица результатов ---
    'm1_row_highlight': '#fff9c4',  # подсветка измеряемой строки таблицы
    'gridline': '#ebebeb',   # сетка таблиц: светлее рамок контролов
}

_COLORS_DARK = {
    'color_bg': '#1e1e1e',          # фон полей/комбобоксов: чуть темнее окна —
                                    # поля «утоплены» в фон, а не выступают
    'window_bg': '#272727',
    'disabled_bg': '#2e2e2e',       # близко к фону поля, но светлее
    'disabled_fg': '#6e6e6e',       # читаемо на #2e2e2e, явно «выключено»
    'ctrl_enable_text': '#e0e0e0',  # не чистый белый — меньше резкости
    'border_ctrl': '#4a4a4a',       # рамки контролов: видимы, не кричат
    'ctrl_hover_bg': '#3a3a3a',
    'ctrl_pressed_bg': '#6D9E61',
    'select_bg': '#2f5d9e',         # приглушённый синий: на тёмном яркий
                                    # #3399ff слепит и «дешевит»
    'border': '#555555',            # рамки секций — светлее контролов
    'header_color': "#8bd3a3",      # заголовки секций: светлый текст
    'header_bg': '#313a44',         # тёмный вариант вашего #e8eef5
                                    # (тот же холодный синеватый тон)
    'header_hover_bg': '#3c4650',   # хайлайт заметен, но спокоен
    'plot_label_color': '#d0d0d0',
    'sound_on_bg': '#2ecc71',
    # --- Полотно графика: трассы, маркеры, метки ---
    'plot_errors': '#ff4444',       # чистый #ff0000 на тёмном вибрирует
    'plot_background': 'transparent',
    'main_trace': '#35c8ff',        # светлее исходного #5353fd — иначе
                                    # синяя кривая тоне́т в #272727
    'acc_trace_1': '#ffff26',       # оранжевый поднял яркость
    'acc_trace_2': '#00c913',       # зелёный тоже
    'marker_1': '#d95fd9',          # фиолетовый чуть светлее
    'marker_2': '#2fc4c4',          # бирюзовый чуть светлее
    'marker_label_text': '#ffffff',  # ярлык с цветной заливкой — белый ок
    'chpower_region': _COLORS_LIGHT['chpwr_legend'],    # канл измеряемой PWR
    'chpwr_legend': _COLORS_LIGHT['chpower_region'],
    'wf_marker': _COLORS_LIGHT['wf_marker'],
    # --- таблица результатов ---
    'm1_row_highlight': '#4a4426',  # тёмная горчица вместо светлой #fff9c4
    'gridline': '#3a3a3a',   # сетка таблиц: светлее рамок контролов
}

light_theme = True if LIGHT is None else LIGHT
C = _COLORS_LIGHT if light_theme else _COLORS_DARK
WINDOW_BG = C['window_bg']

# --- Синонимы: прежние имена, значения из палитры ------------------------
# --- Рамки и заголовки секций ------------------------------------------
FRAME_RADIUS = 0
BORDER_COLOR = C['border']              # рамки-хайлайты заголовков секций
HEADER_COLOR = C['header_color']        # цвет заголовков секций
HEADER_BG = C['header_bg']              # фон полосы заголовка
HEADER_HOVER_BG = C['header_hover_bg']  # фон полосы при наведении
# --- Цвета контролов ----------------------------------------------------
COLOR_BG = C['color_bg']                    # фон полей ввода / комбобоксов
DISABLED_BG = C['disabled_bg']              # фон выключенных контролов
DISABLED_FG = C['disabled_fg']              # текст выключенных контролов
CTRL_ENABLE_TEXT = C['ctrl_enable_text']    # текст активных контролов
BORDER_CTRL_COLOR = C['border_ctrl']        # рамки полей, кнопок, комбобоксов
CTRL_HOVER_BG = C['ctrl_hover_bg']          # фон кнопок под курсором
CTRL_PRESSED_BG = C['ctrl_pressed_bg']      # фон нажатых кнопок
SELECT_COLOR_BG = C['select_bg']            # выделение текста/элементов
CTRL_ALERT_COLOR = C['plot_errors']         # сигнал (дефолтная рабочая папка)
SOUND_ON_BG = C['sound_on_bg']              # кнопка Вкл генератора: включено
CHPOWER_REGION_COLOR = C['chpower_region']  # область "мощность в канале"
CHPWR_LEG = C['chpwr_legend']

# --- Геометрия: кнопки панелей, отступы, высоты осей --------------------

PLOT_BTN_SIZE = 28            # квадрат кнопки панели действий, px
PLOT_BTN_ICON_SIZE = 24       # размер иконки внутри кнопки
PLOT_BTN_GAP = 4              # зазор кнопка↔рамка графика, px
PLOT_ACTIONS_STRIP_W = PLOT_BTN_SIZE + 2 * PLOT_BTN_GAP   # полоса справа
COL_TOP = 36                  # отступ верхней панели действий графика
COL_SPACING = 2               # зазор между кнопками в колонке
RES_AXIS_H = 14               # высота компактных осей графика результатов
M1_ROW_H = 20                 # высота строки таблицы метода 1, px
M1_SEARCH_DIALOG_MIN_W = 360  # диалог «Посчитать тактовую»
M1_SEARCH_DIALOG_MIN_H = 520
M2_HDR_H = M1_ROW_H + 2       # 18 px контента + 2 px рамок нативного

# --- Маркеры: ярлычок и легенда ------------------------------------------

MARKER_LABEL_W = 18.0         # ширина ярлычка маркера
MARKER_LABEL_H = 10.0         # высота ярлычка
MARKER_LABEL_TIP = 7.0        # высота острия «домика»
MARKER_LABEL_Z = 20           # z-уровень ярлычка (поверх сетки и трасс)
MARKER_LABEL_FONT_SIZE = 8    # pt, шрифт текста ярлычка
MARKER_LINE_WIDTH = 1         # ширина вертикальной линии маркера
MARKER_LEGEND_OFF_X = 8.0     # отступ легенды от левого края полотна
MARKER_LEGEND_OFF_Y = 4.0     # отступ легенды от верхней кромки
MARKER_LEGEND_COL_GAP = 6.0   # зазор между колонками легенды маркеров
PA_TRAN_LEGEND_OFF_Y = 14.0    # отступ легенды PA/калибровки над сеткой
PA_TRAN_LEGEND_GAP = '  \u00a0\u00a0  '   # зазор между PA и калибровкой

# --- Шрифты --------------------------------------------------------------

PLOT_LABEL_FONT_FAMILY = 'Segoe UI'
PLOT_LABEL_FONT_SIZE = 10     # pt, метка ошибок индикации
FONT_SIZE_CTRL = 9            # pt, элементы управления
PLOT_LABEL_FONT_BOLD = True

# --- Настройки основного графика ------------------------------------------

PLOT_GRID_COLOR = (120, 120, 120, 40)   # сетка главного графика
PLOT_GRID_WIDTH = 1

PLOT_N_HGRID_LINES = 20       # горизонтальных линий сетки
PLOT_N_VGRID_LINES = 9        # вертикальных

# --- Таблицы результатов ---------------------------------------------------

GRIDLINE_COLOR = C['gridline']
# Цвета индикаторов заполненности таблиц: полный / начат / пуст
M2_IND_COLORS = {
    'full': '#a8d08d',    # светло-зелёный: оба столбца заполнены
    'part': '#f8cbad',    # светло-оранжевый: измерения начаты
    'empty': '#d9d9d9',   # серый: данных нет
}


# --- Функции стиля ---------------------------------------------------------

def plot_grid_pen():
    """Пен линий сетки главного графика (единственная точка стиля)."""
    import pyqtgraph as pg
    from PyQt6.QtCore import Qt
    return pg.mkPen(color=PLOT_GRID_COLOR, width=PLOT_GRID_WIDTH,
                    style=Qt.PenStyle.SolidLine)


def plot_background_color():
    """Цвет фона полотна графика.

    'palette' — цвет окна из системной палитры (поддержка тем),
    строка-хекс — фиксированный цвет,
    'transparent' — прозрачный: под полотном виден фон окна/секции
    (сам подстраивается под тему, палитру не трогает).
    """
    from PyQt6.QtGui import QColor, QPalette
    from PyQt6.QtWidgets import QApplication
    if Style.PLOT_BACKGROUND == 'palette':
        return QApplication.instance().palette().color(
            QPalette.ColorRole.Window)
    return QColor(Style.PLOT_BACKGROUND)


def plot_export_color():
    """Непрозрачный цвет фона полотна для экспорта PNG.

    'transparent' на экране — окно под полотном, но в файле альфа-канал
    подставляет подложку просмотрщика. Для экспорта берём цвет окна
    текущей темы; 'palette' — цвет из системной палитры.
    """
    from PyQt6.QtGui import QColor, QPalette
    from PyQt6.QtWidgets import QApplication
    if Style.PLOT_BACKGROUND == 'palette':
        return QApplication.instance().palette().color(
            QPalette.ColorRole.Window)
    if Style.PLOT_BACKGROUND == 'transparent':
        return QColor(WINDOW_BG)
    return QColor(Style.PLOT_BACKGROUND)


# --- Шевроны секций: SVG-стрелки генерируются во временную папку ----------

def _make_arrow_svg(name: str, d: str, w: int, h: int) -> str:
    """Нарисовать шеврон в SVG с цветом заголовков и вернуть путь к файлу."""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">'
        f'<path d="{d}" stroke="{C["plot_label_color"]}" stroke-width="0.5" '
        'fill="none" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    )
    path = Path(tempfile.gettempdir()) / "analyzer_styles" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(svg, encoding="utf-8")
    return str(path).replace("\\", "/")


_ARROW = resource_path("gui/icons/combo_arrow.svg").replace("\\", "/")
_ARROW_DOWN = _make_arrow_svg(
    "arrow_down.svg", d="M0.75 0.5 L3 2.75 L5.25 0.5", w=6, h=3)
_ARROW_RIGHT = _make_arrow_svg(
    "arrow_right.svg", d="M0.5 0.75 L2.75 3 L0.5 5.25", w=3, h=6)
_ARROW_LEFT = _make_arrow_svg(
    "arrow_left.svg", d="M4.6 0.6 L2.3 2.5 L4.6 4.4", w=4, h=5)
_ARROW_UP = _make_arrow_svg(
    "arrow_up.svg", d="M0.75 2.75 L3 0.5 L5.25 2.75", w=6, h=3)


class Style(StrEnum):
    """Управление стилями для элементов управления формы программы.

    QSS-блоки, сгруппированные по назначению: секции, поля ввода,
    кнопки, комбобоксы, чекбоксы/спинбоксы, цвета трасс и меток.
    """

    # --- Секции ---------------------------------------------------------

    # Подпись заголовка секции
    LABEL_HEADER_SECTION = (
        f'font-weight: bold; color: {HEADER_COLOR};'
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "background-color: transparent;border: none;"
    )
    # Кнопка-стрелка заголовка (шевроны — сгенерированные SVG)
    BUTTON_HEADER = (
        "QToolButton {"
        "border: none;padding: 0px;"
        "background-color: transparent;"
        "}"
        "QToolButton:hover { background-color: transparent; }"
        "QToolButton:pressed { background-color: transparent; }"
        "QToolButton:focus { background-color: transparent; }"
        f"QToolButton::down-arrow {{ image: url(\"{_ARROW_DOWN}\"); }}"
        f"QToolButton::right-arrow {{ image: url(\"{_ARROW_RIGHT}\"); }}"
        f"QToolButton::left-arrow {{ image: url(\"{_ARROW_LEFT}\"); }}"
    )
    # Полоса-контейнер заголовка (хайлайт при наведении)
    CONTAINER_HEADER = (
        "QWidget {"
        "background-color: transparent;"
        "border: 1px solid transparent;"
        "padding: 2px 4px 2px 4px;"
        "}"
        "QWidget:hover {"
        f"border: 1px solid {BORDER_COLOR};"
        f"background-color: {HEADER_HOVER_BG};"
        "}"
    )
    WIDGET_SECTION = '.QWidget { border: none; }'

    # Рамка секции
    FRAME_BORDER = f'1px solid {BORDER_COLOR}'

    # --- Поля ввода и подписи -------------------------------------------

    # Поля QLineEdit для ввода значений
    TEXT_BOX = (
        "QLineEdit {"
        f"color: {CTRL_ENABLE_TEXT};"   # Цвет шрифта
        f"background-color: {COLOR_BG};"    # Фон
        f"border: 1px solid {BORDER_CTRL_COLOR};"    # Рамка
        "border-radius: 0px;"           # Скругления углов
        "padding: 0px 2px;"
        "min-height: 18px;max-height: 18px;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        f"selection-background-color: {SELECT_COLOR_BG};"
        f"selection-color: {COLOR_BG};"
        "qproperty-alignment: 'AlignHCenter|AlignVCenter';"  # Центровка
        "}"
        "QLineEdit:disabled {"
        f"color: {DISABLED_FG};"
        f"background-color: {DISABLED_BG};"
        f"border-color: {BORDER_CTRL_COLOR};"
        "}"
    )
    # Подписи к полям в секциях
    LBL_ROW = (
        "qproperty-alignment: 'AlignLeft|AlignVCenter';"
        f"color: {CTRL_ENABLE_TEXT};"     # Цвет шрифта
        "background-color: transparent;"  # Фон — прозрачный
        "border: none;"                   # Без рамки
        "min-height: 18px;"               # Высота (строки полей выровнены)
        "max-height: 18px;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"        # Тип шрифта
        f"font-size: {FONT_SIZE_CTRL}pt;"                  # Размер шрифта
    )
    # Label в рамке (отображение значений)
    LBL_BORDER = (
        "qproperty-alignment: 'AlignHCenter|AlignVCenter'; "
        f"border: 1px solid {BORDER_CTRL_COLOR}; "     # Тонкая серая рамка
        f"color: {CTRL_ENABLE_TEXT};"
        "min-height: 18px;"
        "max-height: 18px;"
        f"background-color: {COLOR_BG};"    # Белый фон под текстом
    )

    LBLW_LIKE_BUT_SQUARE = "min-width: 22px; max-width: 22px;"
    # --- Кнопки -----------------------------------------------------------

    # Квадратные кнопки 18x18
    BUT_SQUARE = (
        "QPushButton {"
        f"color: {CTRL_ENABLE_TEXT};"
        "background-color: transparent;"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 1px;"
        "padding: 0px 1px;"
        "min-height: 18px; max-height: 18px;"
        "min-width: 18px; max-width: 18px;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "}"
        "QPushButton:hover { "
        f"background-color: {CTRL_HOVER_BG}; "
        "}"
        "QPushButton:pressed { "
        f"background-color: {CTRL_PRESSED_BG};"
        "}"
        "QPushButton:disabled {"
        f"color: {DISABLED_FG};"
        f"background-color: {DISABLED_BG};"
        f"border-color: {BORDER_CTRL_COLOR};"
        "}"
    )
    # Кнопки высотой в строку контролов
    H_20 = (
        "QPushButton {"
        f"color: {CTRL_ENABLE_TEXT};"
        "background-color: transparent;"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 0px;"
        "padding: 0px 8px;"
        "min-height: 18px;max-height: 18px;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "}"
        "QPushButton:hover { "
        f"background-color: {CTRL_HOVER_BG}; "
        "}"
        "QPushButton:pressed { "
        f"background-color: {CTRL_PRESSED_BG}; "
        "}"
        "QPushButton:disabled {"
        f"color: {DISABLED_FG};"
        f"background-color: {DISABLED_BG};"
        f"border-color: {BORDER_CTRL_COLOR};"
        "}"
    )

    # Checkable-кнопки (Маркер 1/2): нажатое состояние видно явно
    H_20_CHECK = H_20 + (
        "QPushButton:checked {"
        f"background-color: {CTRL_PRESSED_BG};"
        f"color: {CTRL_ENABLE_TEXT};"
        "}"
        "QPushButton:checked:hover {"
        f"background-color: {CTRL_PRESSED_BG};"
        "}"
    )

    # Нажимная кнопка Вкл генератора НЧ: во включённом состоянии —
    # ярко-зелёный фон, чёрный текст (контраст на зелёном)
    BUT_SOUND_ON = H_20 + (
        "QPushButton:checked {"
        f"background-color: {SOUND_ON_BG};"
        "color: #000000;"
        "}"
        "QPushButton:checked:hover {"
        f"background-color: {SOUND_ON_BG};"
        "}"
    )

    # Кнопки «Вал → CF-шаг» (узкая) и «Span → CF-шаг» (широкая)
    VAL_CFSTEP_TO_SPAN = (
        "QPushButton {"
        f"color: {CTRL_ENABLE_TEXT};"
        "background-color: transparent;"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 0px;"
        "padding: 0px;"
        "min-height: 18px;max-height: 18px;"
        "min-width: 45px;max-width: 45px;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "}"
        "QPushButton:disabled {"
        f"color: {DISABLED_FG};"
        f"background-color: {DISABLED_BG};"
        f"border-color: {BORDER_CTRL_COLOR};"
        "}"
        "QPushButton:hover { "
        f"background-color: {CTRL_HOVER_BG}; "
        "}"
        "QPushButton:pressed { "
        f"background-color: {CTRL_PRESSED_BG}; "
        "}"
    )
    BUT_SPAN_TO_STEPCF = VAL_CFSTEP_TO_SPAN.replace(
        "min-width: 45px;max-width: 45px;",
        "min-width: 66px;max-width: 66px;"
    )
    # Квадратные кнопки только с иконкой (панель справа от графика)
    BUT_ICON = (
        "QToolButton {"
        "background-color: transparent;"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 1px;"
        "padding: 0px;"
        "}"
        "QToolButton:hover { "
        f"background-color: {CTRL_HOVER_BG}; "
        "}"
        "QToolButton:pressed { "
        f"background-color: {CTRL_PRESSED_BG}; "
        "}"
        "QToolButton:checked { "
        f"background-color: {CTRL_PRESSED_BG}; "
        "}"
        "QToolButton:disabled {"
        f"color: {DISABLED_FG};"
        f"background-color: {DISABLED_BG};"
        f"border-color: {BORDER_CTRL_COLOR};"
        "}"
    )

    # --- Комбобоксы -------------------------------------------------------

    COMBO_BOX = (
        "QComboBox {"
        f"background-color: {COLOR_BG};"
        f"color: {CTRL_ENABLE_TEXT};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 0px;"
        "padding: 0px 0px 0px 6px;"      # правый отступ меньше — место стрелке
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "min-height: 18px;max-height: 18px;"
        "}"
        "QComboBox:disabled {"
        f"color: {DISABLED_FG};"
        f"background-color: {DISABLED_BG};"
        f"border-color: {BORDER_CTRL_COLOR};"
        "}"
        "QComboBox::drop-down {"
        "subcontrol-origin: padding;"
        "subcontrol-position: center right;"
        "width: 18px;"
        "background: transparent;"
        "}"
        "QComboBox::down-arrow {"
        f'image: url("{_ARROW}");'
        "}"
        "QComboBox QAbstractItemView {"
        f"background-color: {COLOR_BG};"
        f"color: {CTRL_ENABLE_TEXT};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        f"selection-background-color: {SELECT_COLOR_BG};"
        f"selection-color: {COLOR_BG};"
        "}"
    )

    # --- Чекбоксы и спинбоксы ----------------------------------------------

    CHECKBOX = (
        "QCheckBox {"
        f"color: {CTRL_ENABLE_TEXT};"
        "background-color: transparent;"
        "border: none;"
        "padding: 0px 0px 0px 4px;"
        "min-height: 20px; max-height: 20px;"
        "min-width: 18px; max-width: 18px;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "}"
        "QCheckBox:pressed { "
        f"background-color: {CTRL_PRESSED_BG}; "
        "}"
        "QCheckBox:disabled {"
        f"color: {DISABLED_FG};"
        f"background-color: {DISABLED_BG};"
        "}"
    )

    # Радиокнопки (выбор источника генератора НЧ): у выключенной —
    # тусклый текст; индикатор остаётся нарисованным Qt
    RADIO_BUTTON = (
        "QRadioButton {"
        f"color: {CTRL_ENABLE_TEXT};"
        "background-color: transparent;"
        "border: none;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "min-height: 18px; max-height: 18px;"
        "}"
        "QRadioButton:disabled {"
        f"color: {DISABLED_FG};"
        "}"
    )

    MIC_LVL_BAR = "min-height: 20px;max-height: 20px;"

    # Чекбоксы секционных схем (дефолт из _create_single_widget):
    # прозрачный фон, высота 18 px — вровень с метками LBL_ROW и
    # спинбоксами; выключенный — тусклый текст без фона.
    # Не путать с CHECKBOX (квадратная «кнопка-флажок» с индикатором
    # и заливкой :pressed) — тот для крупных управляющих чекбоксов.
    CHECKBOX_TEXT = (
        "QCheckBox {"
        f"color: {CTRL_ENABLE_TEXT};"
        "background-color: transparent;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "min-height: 18px; max-height: 18px;"
        "}"
        "QCheckBox:disabled {"
        f"color: {DISABLED_FG};"
        "}"
    )

    # Все QDoubleSpinBox (и QSpinBox — на будущее)
    SPIN_BOX = (
        "QDoubleSpinBox, QSpinBox {"
        "qproperty-alignment: 'AlignHCenter|AlignVCenter';"
        f"background-color: {COLOR_BG};"
        f"color: {CTRL_ENABLE_TEXT};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "min-height: 18px; max-height: 18px;"
        "padding-right: 16px;"          # резерв под кнопки стрелок
        "}"
        "QDoubleSpinBox QLineEdit, QSpinBox QLineEdit {"
        "background: transparent;"
        "border: none;"
        f"color: {CTRL_ENABLE_TEXT};"
        "}"
        # Плоские кнопки стрелок: прозрачные, без рамок — объём уходит
        "QDoubleSpinBox::up-button, QSpinBox::up-button,"
        "QDoubleSpinBox::down-button, QSpinBox::down-button {"
        "background: transparent;"
        "border: none;"
        "width: 16px;"
        "}"
        "QDoubleSpinBox::up-button:hover, QSpinBox::up-button:hover,"
        "QDoubleSpinBox::down-button:hover, QSpinBox::down-button:hover {"
        f"background-color: {CTRL_HOVER_BG};"
        "}"
        "QDoubleSpinBox::up-button:pressed, QSpinBox::up-button:pressed,"
        "QDoubleSpinBox::down-button:pressed, QSpinBox::down-button:pressed {"
        f"background-color: {CTRL_PRESSED_BG};"
        "}"
        # Стрелки — те же шевроны, что и в комбобоксе
        "QDoubleSpinBox::up-arrow, QSpinBox::up-arrow {"
        f'image: url("{_ARROW_UP}");'
        "}"
        "QDoubleSpinBox::down-arrow, QSpinBox::down-arrow {"
        f'image: url("{_ARROW_DOWN}");'
        "}"
    )

    # --- Цвета трасс, маркеров, подсветки ----------------------------------

    MAIN_TRACE_COLOR = C['main_trace']
    ACC_TRACE_COLOR_1 = C['acc_trace_1']
    ACC_TRACE_COLOR_2 = C['acc_trace_2']
    MARKER_COLOR_1 = C['marker_1']
    MARKER_COLOR_2 = C['marker_2']
    WATERFALL_MARKER_COLOR = C['wf_marker']   # линия на водопаде
    MARKER_LABEL_TEXT_COLOR = C['marker_label_text']
    M1_ROW_HIGHLIGHT = C['m1_row_highlight']

    # --- Квадраты-индикаторы цвета трасс (секция Traces) ---------------
    # Некликабельная метка размером BUT_SQUARE (18×18) с заливкой
    # цветом соответствующей кривой на графике
    SWATCH_MAIN = (
        "QLabel {"
        f"background-color: {MAIN_TRACE_COLOR};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 1px;"
        "min-height: 18px; max-height: 18px;"
        "min-width: 18px; max-width: 18px;"
        "}"
    )
    SWATCH_TRC_1 = (
        "QLabel {"
        f"background-color: {ACC_TRACE_COLOR_1};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 1px;"
        "min-height: 18px; max-height: 18px;"
        "min-width: 18px; max-width: 18px;"
        "}"
    )
    SWATCH_TRC_2 = (
        "QLabel {"
        f"background-color: {ACC_TRACE_COLOR_2};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 1px;"
        "min-height: 18px; max-height: 18px;"
        "min-width: 18px; max-width: 18px;"
        "}"
    )

    # --- Цвета меток графика ------------------------------------------------

    PLOT_LABEL_COLOR = C['plot_label_color']
    PLOT_ERRORS_LABEL_COLOR = C['plot_errors']
    PLOT_BACKGROUND = C['plot_background']

    # --- Метки с акцентом ---------------------------------------------------
    # Жирная метка результата (Ft в диалоге поиска тактовой)
    LBL_BOLD = (
        f"color: {PLOT_LABEL_COLOR};"
        "font-weight: bold;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
    )

    # Список (генератор гармоник метода 1)
    LIST_BOX = (
        "QListWidget {"
        f"background-color: {COLOR_BG};"
        f"color: {CTRL_ENABLE_TEXT};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        f"selection-background-color: {SELECT_COLOR_BG};"
        f"selection-color: {COLOR_BG};"
        "}"
    )

    # Таблица результатов (метод 1: главная и в диалоге поиска тактовой)
    TABLE_BOX_BASE = (
        "QTableWidget {"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        f"background-color: {COLOR_BG};"
        f"color: {CTRL_ENABLE_TEXT};"
        f"selection-background-color: {SELECT_COLOR_BG};"
        f"selection-color: {COLOR_BG};"
        f"gridline-color: {GRIDLINE_COLOR};"
        "}"
    )
    # Тёмная тема: заголовки красим сами — системного «родного» вида нет
    TABLE_BOX_HDR_DARK = (
        "QHeaderView::section {"
        f"background-color: {HEADER_BG};"
        f"color: {PLOT_LABEL_COLOR};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 0px;"
        "padding: 0px 2px;"
        "min-height: 18px;"
        "max-height: 18px;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        f"font-weight: bold;"
        "}"
        "QTableCornerButton::section {"
        f"background-color: {HEADER_BG};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "}"
    )

    TABLE_BOX = TABLE_BOX_BASE + (
        TABLE_BOX_HDR_DARK if not light_theme else "")

    # --- Диалоги: QMessageBox и QDialog без собственного QSS ---------------
    # Нативный стиль Windows игнорирует палитру — диалоги красим QSS
    DIALOG_BOX = (
        "QMessageBox, QDialog {"
        f"background-color: {WINDOW_BG};"
        "}"
        "QMessageBox QLabel {"
        f"color: {CTRL_ENABLE_TEXT};"
        "background: transparent;"
        "}"
        "QMessageBox QPushButton {"
        f"color: {CTRL_ENABLE_TEXT};"
        f"background-color: {COLOR_BG};"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 0px;"
        "padding: 0px 14px;"
        "min-height: 22px; max-height: 22px;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "}"
        "QMessageBox QPushButton:hover {"
        f"background-color: {CTRL_HOVER_BG};"
        "}"
        "QMessageBox QPushButton:pressed {"
        f"background-color: {CTRL_PRESSED_BG};"
        "}"
    )

    # Checkable QToolButton («Auto» водопада)
    H_20_TOOL_CHECK = (
        "QToolButton {"
        f"color: {CTRL_ENABLE_TEXT};"
        "background-color: transparent;"
        f"border: 1px solid {BORDER_CTRL_COLOR};"
        "border-radius: 0px;"
        "padding: 0px 2px;"
        f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
        f"font-size: {FONT_SIZE_CTRL}pt;"
        "}"
        "QToolButton:hover { "
        f"background-color: {CTRL_HOVER_BG}; "
        "}"
        "QToolButton:pressed { "
        f"background-color: {CTRL_PRESSED_BG}; "
        "}"
        # checked — последним: при равной специфичности побеждает
        # позднее правило, и hover на включённой кнопке не перекрасит её
        "QToolButton:checked {"
        f"background-color: {SELECT_COLOR_BG};"
        f"color: {COLOR_BG};"
        f"border-color: {SELECT_COLOR_BG};"
        "}"
        "QToolButton:checked:hover {"
        f"background-color: {SELECT_COLOR_BG};"
        "}"
    )

    # --- Область прокрутки левой панели -----------------------------------

    SCROLL_AREA = (
        "QScrollArea { border: none; background: transparent; }"
        # Контейнер контента и вьюпорт — прозрачные: фон окна сквозь
        "QScrollArea > QWidget > QWidget { background: transparent; }"
        "QScrollBar:vertical {"
        f"background: {WINDOW_BG};"
        "width: 10px; margin: 0px;"
        "}"
        "QScrollBar::handle:vertical {"
        f"background: {BORDER_CTRL_COLOR};"
        "border-radius: 2px; min-height: 30px;"
        "}"
        "QScrollBar::handle:vertical:hover {"
        f"background: {CTRL_HOVER_BG};"
        "}"
        "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {"
        "height: 0px;"
        "}"
        "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {"
        f"background: {WINDOW_BG};"
        "}"
    )

    def chpower_region_brush():
        """Кисть области «Мощность в канале»: полупрозрачная, тема-aware.

        Альфа 0.3 — трасса под заливкой остаётся различимой; цвет берётся
        из палитры текущей темы (светлая — светло-голубой, тёмная —
        приглушённый синий).
        """
        from PyQt6.QtGui import QBrush, QColor
        c = QColor(CHPOWER_REGION_COLOR)
        c.setAlphaF(0.3)
        return QBrush(c)

    def chpower_region_pen():
        """Границы области канала: тот же цвет без альфы, тонкая линия."""
        import pyqtgraph as pg
        from PyQt6.QtCore import Qt
        return pg.mkPen(color=CHPOWER_REGION_COLOR, width=1,
                        style=Qt.PenStyle.SolidLine)
