
import ctypes
import sys

from PyQt6 import uic
from PyQt6.QtCore import QEvent, QObject
from PyQt6.QtGui import QColor, QIcon, QPalette
from PyQt6.QtWidgets import QMainWindow, QWidget

from function import resource_path
from gui.mixins.acc_traces_mixin import AccTracesMixin
from gui.mixins.connection_mixin import ConnectionMixin
from gui.mixins.controls_mixin import ControlsMixin
from gui.mixins.markers_mixin import MarkersMixin
from gui.mixins.methods.method1 import Method1Mixin
from gui.mixins.methods.method2 import Method2Mixin
from gui.mixins.panels_mixin import PanelsMixin
from gui.mixins.plot_actions_mixin import PlotActionsMixin
from gui.mixins.plot_mixin import PlotMixin
from gui.mixins.results.method1 import Method1ResultsMixin
from gui.mixins.results.method2 import Method2ResultsMixin
from gui.mixins.results_mixin import ResultsMixin
from gui.mixins.rfgen_mixin import RfGenMixin
from gui.mixins.signals_mixin import SignalsMixin
from gui.mixins.singen_mixin import SingenMixin
from gui.mixins.state_mixin import StateMixin
from gui.mixins.trig_mixin import TrigMixin
from gui.mixins.waterfall_mixin import WaterfallMixin
from gui.mixins.workdir_mixin import WorkDirMixin
from gui.styles import CTRL_ENABLE_TEXT, WINDOW_BG, Style, light_theme

_DWM_DARK_ATTRS = (20, 19)   # 19 — старые сборки Win10


def set_titlebar_dark(win, dark: bool) -> None:
    """Тёмный заголовок окна (Windows 10 19041+ / 11).

    Повторные вызовы безвредны; на других ОС — no-op.
    """
    if sys.platform != 'win32':
        return
    try:
        dwm = ctypes.windll.dwmapi
    except (AttributeError, OSError):
        return
    flag = ctypes.c_int(1 if dark else 0)
    for attr in _DWM_DARK_ATTRS:
        if dwm.DwmSetWindowAttribute(int(win.winId()), attr,
                                     ctypes.byref(flag),
                                     ctypes.sizeof(flag)) == 0:
            break


class _TitlebarThemeFilter(QObject):
    """Красит заголовок каждого открывающегося окна под тему.

    Покрывает всё сразу: диалоги методов, QMessageBox, любые будущие
    окна — вызывать вручную ничего не нужно. Light-тема явно пишет
    флаг 0: система гарантирует светлый заголовок, а не «как повезёт».
    """
    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() != QEvent.Type.Show:
            return super().eventFilter(watched, event)
        if not isinstance(watched, QWidget):
            return super().eventFilter(watched, event)
        if watched.isWindow():
            set_titlebar_dark(watched, not light_theme)
        return super().eventFilter(watched, event)


def _colorref(c: QColor) -> int:
    """QColor → COLORREF (0x00BBGGRR — порядок байт у Windows обратный)."""
    return c.red() | (c.green() << 8) | (c.blue() << 16)


def apply_titlebar_theme(win) -> None:
    """Красить заголовок окна под тему (Windows 10 19041+/11).

    Атрибут 20 (DWMWA_USE_IMMERSIVE_DARK_MODE) — тёмный заголовок;
    на старых сборках Win10 он числился под номером 19 — пробуем оба.
    Атрибуты 35/36 (цвет фона и текста заголовка) — только Win11:
    красим заголовок точно в палитру приложения.
    На других ОС и старых Windows — тихий no-op.
    """
    if sys.platform != 'win32':
        return
    try:
        dwm = ctypes.windll.dwmapi
    except (AttributeError, OSError):
        return
    hwnd = int(win.winId())
    dark = not light_theme
    flag = ctypes.c_int(1 if dark else 0)
    for attr in (20, 19):
        if dwm.DwmSetWindowAttribute(hwnd, attr,
                                     ctypes.byref(flag),
                                     ctypes.sizeof(flag)) == 0:
            break
    if dark:
        for attr, color in ((35, WINDOW_BG), (36, CTRL_ENABLE_TEXT)):
            value = ctypes.c_uint(_colorref(QColor(color)))
            dwm.DwmSetWindowAttribute(hwnd, attr,
                                      ctypes.byref(value),
                                      ctypes.sizeof(value))


def apply_window_bg(app) -> None:
    """Фон, текст и стили диалогов приложения — из палитры стилей."""
    bg = QColor(WINDOW_BG)
    fg = QColor(CTRL_ENABLE_TEXT)
    pal = app.palette()
    pal.setColor(QPalette.ColorRole.Window, bg)
    pal.setColor(QPalette.ColorRole.Base, bg)
    pal.setColor(QPalette.ColorRole.WindowText, fg)
    pal.setColor(QPalette.ColorRole.ButtonText, fg)
    pal.setColor(QPalette.ColorRole.Text, fg)
    app.setPalette(pal)
    app.setStyleSheet(Style.DIALOG_BOX)
    app.installEventFilter(_TitlebarThemeFilter(app))


class MainWindow(
    QMainWindow, PanelsMixin, WaterfallMixin, ResultsMixin, PlotMixin,
    PlotActionsMixin, StateMixin, ControlsMixin, MarkersMixin,
    ConnectionMixin, SignalsMixin, AccTracesMixin, WorkDirMixin, SingenMixin,
    TrigMixin, RfGenMixin, Method1ResultsMixin, Method2ResultsMixin,
    Method2Mixin, Method1Mixin
):
    def __init__(self):
        super().__init__()
        ui_path = resource_path("gui/interface.ui")
        self.setWindowIcon(QIcon(resource_path('gui/icon.ico')))
        uic.loadUi(ui_path, self)

        self.preparation_workdir()
        self.settings_panels()
        self.preparation_variables()
        self.initialization_form_elements_connect()
        self.initialization_form_elements_fsva()
        self.initialization_form_elements_singen()
        self.initialization_form_elements_trigger()
        self.initialization_form_elements_rfgen()
        self.signal_connection()

    def closeEvent(self, event):
        self._stop_trace_thread()
        if self._singen_playing:
            self._singen_stop_src()
        if self._analyzer is not None:
            self._analyzer.close()
        if self._rfgen is not None:
            if self._rfgen_out_on:
                try:
                    self._rfgen.output(False)
                except Exception:
                    pass
            self._rfgen.close()
            self._rfgen = None
        self._set_analyzer_controls_enabled(False)
        event.accept()

    def results_refresh_m3(self) -> None:
        self._m3.results_refresh_m3()

    def results_refresh_m4(self) -> None:
        self._m4.results_refresh_m4()

    def on_waterfall_row_dbl_clicked(self, row: int) -> None:
        """Двойной клик по водопаду: строку обрабатывает владелец истории.

        Владелец — метод, чья история прикреплена к водопаду; без
        прикрепления (историй ещё не было) — активный метод, а при
        закрытых секциях — метод 3 (прежнее поведение).
        """
        owner = self.waterfall_owner() or self._active_method_num
        ctrl = getattr(self, f'_m{owner}', None) if owner else self._m3
        if ctrl is not None:
            ctrl.on_waterfall_row_dbl_clicked(row)

    def on_waterfall_row_clicked(self, freq_mhz: float) -> None:
        """Клик по водопаду: подсвечивает таблицу владельца истории.

        Роутинг — по владельцу прикреплённой истории, а не бродкастом:
        после сканов обоих методов клик по строкам истории m4 подсвечивает
        таблицу m4. Контроллер сам гасит вызов, если его секция не активна
        (guard на _active_method_num внутри остаётся страховкой).
        """
        owner = self.waterfall_owner() or self._active_method_num
        ctrl = getattr(self, f'_m{owner}', None) if owner else self._m3
        if ctrl is not None:
            ctrl.on_waterfall_row_clicked(freq_mhz)

    def _m3_update_sin_regions(self) -> None:
        """Полосы «Линии»: обслуживает тот метод, у которого идёт скан
        или прогон; при простое — активный (раскрытый) метод."""
        for name in ('_m4', '_m3'):
            ctrl = getattr(self, name, None)
            if ctrl is not None and (ctrl._m3_seq is not None
                                     or ctrl._m3_snd_seq is not None):
                ctrl._m3_update_sin_regions()
                return
        # Ничего не идёт — простой: рисует активная секция
        active = getattr(self, '_active_method_num', None)
        ctrl = getattr(self, f'_m{active}', None) if active else None
        if ctrl is not None:
            ctrl._m3_update_sin_regions()
