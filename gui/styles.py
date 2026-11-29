"""Стили и константы оформления формы программы.

Единая точка правды по цветам, размерам и QSS-стилям. Блоки:
рамки/заголовки секций, цвета контролов, геометрия, шрифты,
настройки графика, функции стиля, шевроны SVG, словарь QSS-стилей.
"""
import tempfile
from enum import StrEnum
from pathlib import Path

from function import resource_path

# --- Рамки и заголовки секций ------------------------------------------

FRAME_RADIUS = 0
BORDER_COLOR = '#777777'      # рамки-хайлайты заголовков секций
HEADER_COLOR = '#2c3e50'      # цвет заголовков секций
HEADER_BG = '#e8eef5'         # фон полосы заголовка
HEADER_HOVER_BG = '#d0d1d3'   # фон полосы при наведении

# --- Цвета контролов ----------------------------------------------------

COLOR_BG = '#ffffff'          # фон полей ввода / комбобоксов
DISABLED_BG = '#c4c4c4'       # фон выключенных контролов
DISABLED_FG = '#777777'       # текст выключенных контролов
CTRL_ENABLE_TEXT = '#000000'  # текст активных контролов
BORDER_CTRL_COLOR = '#ababab'   # рамки полей, кнопок, комбобоксов
CTRL_HOVER_BG = '#bbbbbb'     # фон кнопок под курсором
CTRL_PRESSED_BG = '#d0d0d0'   # фон нажатых кнопок
SELECT_COLOR_BG = '#3399ff'   # выделение текста/элементов списков
CTRL_ALERT_COLOR = '#cc0000'  # сигнальный текст (дефолтная рабочая папка)

# --- Геометрия: кнопки панелей, отступы, высоты осей --------------------

PLOT_BTN_SIZE = 28            # квадрат кнопки панели действий, px
PLOT_BTN_ICON_SIZE = 20       # размер иконки внутри кнопки
PLOT_BTN_GAP = 4              # зазор кнопка↔рамка графика, px
PLOT_ACTIONS_STRIP_W = PLOT_BTN_SIZE + 2 * PLOT_BTN_GAP   # полоса справа
COL_TOP = 24                  # отступ верхней панели действий графика
COL_SPACING = 2               # зазор между кнопками в колонке
RES_AXIS_H = 14               # высота компактных осей графика результатов

# --- Маркеры: ярлычок и легенда ------------------------------------------

MARKER_LABEL_W = 24.0         # ширина ярлычка маркера
MARKER_LABEL_H = 15.0         # высота ярлычка
MARKER_LABEL_TIP = 9.0        # высота острия «домика»
MARKER_LABEL_Z = 20           # z-уровень ярлычка (поверх сетки и трасс)
MARKER_LABEL_FONT_SIZE = 9    # pt, шрифт текста ярлычка
MARKER_LINE_WIDTH = 1         # ширина вертикальной линии маркера
MARKER_LEGEND_OFF_X = 8.0     # отступ легенды от левого края полотна
MARKER_LEGEND_OFF_Y = 4.0     # отступ легенды от верхней кромки
MARKER_LEGEND_COL_GAP = 6.0   # зазор между колонками легенды маркеровs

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
    строка-хекс — фиксированный цвет.
    """
    from PyQt6.QtGui import QColor, QPalette
    from PyQt6.QtWidgets import QApplication
    if Style.PLOT_BACKGROUND == 'palette':
        return QApplication.instance().palette().color(
            QPalette.ColorRole.Window)
    return QColor(Style.PLOT_BACKGROUND)


# --- Шевроны секций: SVG-стрелки генерируются во временную папку ----------

def _make_arrow_svg(name: str, d: str, w: int, h: int) -> str:
    """Нарисовать шеврон в SVG с цветом заголовков и вернуть путь к файлу."""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">'
        f'<path d="{d}" stroke="{HEADER_COLOR}" stroke-width="0.5" '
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
        "min-height: 18px;"
        "max-height: 18px;"
        f"background-color: {COLOR_BG};"    # Белый фон под текстом
    )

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
    # Все QDoubleSpinBox
    SPIN_BOX = (
        "qproperty-alignment:"
        "'AlignHCenter|AlignVCenter';"
        "min-height: 18px;"
        "max-height: 18px;"
    )

    # --- Цвета трасс, маркеров, подсветки ----------------------------------

    MAIN_TRACE_COLOR = "#5353fd"    # основной график трассы
    ACC_TRACE_COLOR_1 = '#d9822b'   # кривая доп. трассы 1
    ACC_TRACE_COLOR_2 = '#4aa52f'   # кривая доп. трассы 2
    MARKER_COLOR_1 = "#b83dc4"      # маркер М1
    MARKER_COLOR_2 = "#00a0a0"      # маркер М2
    MARKER_LABEL_TEXT_COLOR = '#ffffff'   # текст ярлычка маркера
    M1_ROW_HIGHLIGHT = '#fff9c4'    # подсветка измеряемой строки таблицы

    # --- Цвета меток графика ------------------------------------------------

    PLOT_LABEL_COLOR = CTRL_ENABLE_TEXT     # метки CF/Span/Div/RBW-VBW
    PLOT_ERRORS_LABEL_COLOR = "#ff0000"   # UNCAL, OVLD, ... — индикация ошибок
    PLOT_BACKGROUND = 'palette'
