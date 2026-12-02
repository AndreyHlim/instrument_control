
from PyQt6 import uic
from PyQt6.QtGui import QColor, QIcon, QPalette
from PyQt6.QtWidgets import QMainWindow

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
from gui.mixins.results_mixin import ResultsMixin
from gui.mixins.signals_mixin import SignalsMixin
from gui.mixins.singen_mixin import SingenMixin
from gui.mixins.state_mixin import StateMixin
from gui.mixins.waterfall_mixin import WaterfallMixin
from gui.mixins.workdir_mixin import WorkDirMixin
from gui.styles import CTRL_ENABLE_TEXT, WINDOW_BG, Style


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


class MainWindow(
    QMainWindow, PanelsMixin, WaterfallMixin, ResultsMixin, PlotMixin,
    PlotActionsMixin, StateMixin, ControlsMixin, MarkersMixin,
    ConnectionMixin, SignalsMixin, AccTracesMixin, WorkDirMixin, SingenMixin,
    Method1ResultsMixin, Method2Mixin, Method1Mixin,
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
        self.signal_connection()

    def closeEvent(self, event):
        self._stop_trace_thread()
        if self._singen_playing:
            self._singen_stop_src()
        if self._analyzer is not None:
            self._analyzer.close()
        self._set_analyzer_controls_enabled(False)
        event.accept()
