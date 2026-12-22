import sys
import traceback

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap, QIcon
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
                             QPushButton, QSplashScreen, QVBoxLayout)

from function import resource_path


def _log_excepthook(etype, value, tb):
    with open('crash.log', 'a', encoding='utf-8') as f:
        f.write(traceback.format_exception(etype, value, tb)[-1] + '\n')
    sys.__excepthook__(etype, value, tb)


sys.excepthook = _log_excepthook


class _ThemeDialog(QDialog):
    """Выбор темы до загрузки главного окна.

    Системный стиль без QSS — сознательно: тема ещё не выбрана,
    перекрашивать диалог нечем и незачем.
    """

    def __init__(self):
        super().__init__()
        self.setWindowTitle('Тема оформления')
        self.setWindowIcon(QIcon(resource_path('gui/icon.ico')))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel('Запустить в светлой или тёмной теме?'))
        row = QHBoxLayout()
        self.b_light = QPushButton('Светлая')
        self.b_dark = QPushButton('Тёмная')
        row.addWidget(self.b_light)
        row.addWidget(self.b_dark)
        lay.addLayout(row)
        self._light: bool | None = None
        self.b_light.clicked.connect(lambda: self._pick(True))
        self.b_dark.clicked.connect(lambda: self._pick(False))

    def _pick(self, light: bool) -> None:
        self._light = light
        self.accept()


def main():
    app = QApplication(sys.argv)

    dlg = _ThemeDialog()
    # Сплеш загрузчика — topmost-окно и остаётся на экране до конца
    # распаковки и запуска нашего кода. Поднимем диалог над ним,
    # чтобы вопрос о теме был виден поверх картинки
    dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    if dlg.exec() != QDialog.DialogCode.Accepted or dlg._light is None:
        return   # закрыли крестом — программы нет

    from gui import theme
    theme.LIGHT = dlg._light

    # Сначала подкладываем замену — Qt-сплеш с той же картинкой и
    # тем же размером, — и только потом гасим сплеш загрузчика:
    # без пустого кадра, подмена визуально незаметна. Без
    # processEvents Qt-сплеш не успел бы отрисоваться до close()
    splash = QSplashScreen(QPixmap(resource_path('gui/splash.png')))
    splash.show()
    app.processEvents()

    try:
        import pyi_splash
        pyi_splash.close()   # теперь можно: замена уже на экране
    except Exception:
        pass

    # Первый импорт gui.styles случится где-то в этих строках —
    # уже с выбранным LIGHT: палитра, QSS и шевроны соберутся верно.
    # Всё время тяжёлых импортов (numpy, pyqtgraph, ~20 миксинов)
    # на экране сплеш — пустых секунд нет
    from gui.main_window import MainWindow, apply_window_bg
    apply_window_bg(app)
    win = MainWindow()
    win.setWindowTitle('Палитра СИ')
    win.show()
    splash.finish(win)   # сплеш живёт, пока главное окно не отрисуется

    sys.exit(app.exec())


if __name__ == '__main__':
    main()
