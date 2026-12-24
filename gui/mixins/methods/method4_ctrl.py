from gui.mixins.methods.method4 import Method4GuiMixin
from gui.mixins.methods.method4_meas import Method4MeasMixin
from gui.mixins.methods.method4_scan import Method4ScanMixin
from gui.mixins.results.method4 import Method4ResultsMixin


class Method4Ctrl(Method4GuiMixin, Method4MeasMixin,
                  Method4ScanMixin, Method4ResultsMixin):
    """Контроллер секции «Метод измерений 4».

    MRO: GUI → прогон → скан → графики. Оконные ресурсы (worker,
    трассы, маркеры, водопад) — прозрачный прокси: присваивания оседают
    на контроллере, чужое — достаётся из окна.
    """

    def __init__(self, win):
        self.win = win
        self.sec_method_4 = win.sec_method_4
        self._mcfg_init()

    def __getattr__(self, name):
        """Оконные ресурсы — прозрачный прокси (как в Method3Ctrl)."""
        if name.startswith('__'):
            raise AttributeError(name)
        return getattr(self.win, name)
