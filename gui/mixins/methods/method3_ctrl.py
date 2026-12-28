from gui.mixins.methods.method3 import Method3GuiMixin
from gui.mixins.methods.method3_meas import Method3MeasMixin
from gui.mixins.methods.method3_scan import Method3ScanMixin
from gui.mixins.results.method3 import Method3ResultsMixin


class Method3Ctrl(Method3GuiMixin, Method3MeasMixin,
                  Method3ScanMixin, Method3ResultsMixin):

    def __init__(self, win):
        self.win = win
        self.sec_method_3 = win.sec_method_3
        self._m3_snd_seq = None   # замок прогона: до первого присваивания
        self._mcfg_init()

    def __getattr__(self, name):
        """Оконные ресурсы (worker, трассы, маркеры, водопад) — прозрачный
        прокси. Присваивания оседают на контроллере, чужое — достаётся
        из окна."""
        if name.startswith('__'):
            raise AttributeError(name)
        return getattr(self.win, name)
