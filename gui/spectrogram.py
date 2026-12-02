import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import (QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt,
                          QTimer, pyqtSignal)
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (QAbstractSpinBox, QApplication, QDoubleSpinBox,
                             QGridLayout, QSizePolicy, QToolButton,
                             QVBoxLayout, QWidget)

from function import resource_path
from gui.styles import (PLOT_ACTIONS_STRIP_W, PLOT_BTN_GAP, PLOT_BTN_ICON_SIZE,
                        PLOT_BTN_SIZE, SELECT_COLOR_BG, Style)


class Waterfall(QWidget):
    """Спектрограмма (водопад) трассы.

    Каждый кадр — одна строка на всю ширину. Новая строка появляется
    СВЕРХУ, старые сдвигаются вниз; за границей буфера строки пропадают.
    Цвет = уровень, дБ (шкала совпадает с осью Y графика).

    Режимы:
      live — строка добавляется по каждому кадру PlotWidget.

    Шкала цветов:
      авто   — COLOR_VMIN/COLOR_VMAX = None: шкала цветов повторяет
               шкалу экрана основного графика;
      ручная — границы задаются спинбоксами в поле слева от водопада
               (или классовыми константами COLOR_VMIN/COLOR_VMAX).
    """
    MODE_LIVE = 'live'

    # --- Настройка ---
    MODE = MODE_LIVE
    COLS = 1001         # ширина спектрограммы, колонок (частотных отсчётов)
    ROWS = 500          # глубина истории, строк
    VMIN = -120.0       # дБ: низ шкалы цветов (fallback)
    VMAX = 10.0         # дБ: верх шкалы цветов (fallback)
    COLORMAP = 'viridis'
    MARGIN_DB = 50.0
    COLOR_VMIN = None   # None = шкала цветов следует за шкалой экрана;
    COLOR_VMAX = None   # числа — своя (ручная) шкала цветов водопада
    COLOR_GAMMA = 1.0   # <1 — осветлить тёмный низ, >1 — усилить верх

    # --- Панель управления шкалой (слева от водопада) ---
    CONTROLS = True     # False — убрать панель совсем
    CTRL_WIDTH = 44     # ширина панели, px
    CTRL_MIN_W = 28
    SPIN_DECIMALS = 0           # знаков после запятой в спинбоксах
    SPIN_STEP = 5               # шаг изменения, дБ
    SPIN_RANGE = (-200, 200)    # допустимые границы, дБ

    # --- Кнопка редактора уровней ---
    LVL_BTN_TOP = 1     # отступ кнопки от верхней кромки водопада, px

    scaleChanged = pyqtSignal(float, float, bool)  # vmin, vmax, ручная?

    def __init__(self, main_plot=None, parent=None):
        super().__init__(parent)

        self._main_plot = main_plot  # pg.PlotWidget основного графика

        self._manual = (self.COLOR_VMIN is not None
                        or self.COLOR_VMAX is not None)
        self._last_scale = None      # последняя применённая шкала (авто)
        self._sync_pending = False   # пересинхронизация уже запланирована
        self._region = None     # активный редактор уровней (LinearRegionItem)
        self._region_applying = False  # защита от петли «регион → спинбоксы»

        self._lay = QGridLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)

        self.plot = pg.PlotWidget()
        self.set_background()
        self.plot.hideAxis('left')
        self.plot.hideAxis('bottom')
        self.plot.setMenuEnabled(False)

        vb = self.plot.getPlotItem().getViewBox()
        vb.setDefaultPadding(0)

        # Запретить любые изменения масштаба
        vb.setMouseEnabled(x=False, y=False)
        vb.disableAutoRange()

        pi = self.plot.getPlotItem()
        pi.hideButtons()            # скрыть кнопку автомасштаба
        vb.setMenuEnabled(False)    # запретить контекстное меню графика

        self._lay.addWidget(self.plot, 0, 0)

        self._img = pg.ImageItem(axisOrder='row-major')
        self.plot.addItem(self._img)
        self._img.setLevels([self.VMIN, self.VMAX])

        # Буфер и диапазоны — единым блоком после создания всех виджетов
        if self.COLS is not None:
            self._init_buffer(self.COLS)
        else:
            self._buf = None   # создадутся по первому кадру

        # Панель Min/Max шкалы цветов — до первого _sync_margins
        if self.CONTROLS:
            self._make_controls()
            self._make_level_btn()

        # Держать поля синхронными при любом изменении размеров
        if self._main_plot is not None:
            self._main_vb = self._main_plot.getPlotItem().vb
            self._main_vb.sigResized.connect(self._sync_margins)
            self._main_plot.destroyed.connect(self._on_main_plot_dead)
            QTimer.singleShot(0, self._sync_margins)  # после первого показа

        self._img.setLookupTable(self._make_lut())

    # ------------------------------------------------------------------
    # Панель Min/Max шкалы цветов (слева от водопада)
    # ------------------------------------------------------------------
    def _make_controls(self) -> None:
        """Панель «верх/низ шкалы цветов» в поле слева от водопада.

        Панель — плавающий виджет поверх водопада: она НЕ входит в layout
        и не влияет на совпадение водопада с сеткой основного графика.
        Располагается в пустой зоне слева (там, где у основного графика
        ось Y): верх шкалы — сверху, низ — снизу. Если поле уже панели —
        панель ложится лёгким оверлеем на левый край водопада.
        """
        self._ctrl = QWidget(self)
        lay = QVBoxLayout(self._ctrl)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(2)

        lo = self.COLOR_VMIN if self.COLOR_VMIN is not None else self.VMIN
        hi = self.COLOR_VMAX if self.COLOR_VMAX is not None else self.VMAX
        self.sp_min = self._make_spin(lo, 'Низ шкалы цветов водопада, дБ')
        self.sp_max = self._make_spin(hi, 'Верх шкалы цветов водопада, дБ')

        self.btn_auto = QToolButton()
        self.btn_auto.setText('Auto')
        self.btn_auto.setCheckable(True)
        self.btn_auto.setChecked(not self._manual)
        self.btn_auto.setToolTip(
            'Auto = авто: шкала цветов следует за шкалой экрана.\n'
            'Выключено — ручная шкала из полей выше и ниже.')
        self.btn_auto.setStyleSheet(Style.H_20_TOOL_CHECK)
        self.btn_auto.toggled.connect(self._on_auto_toggled)
        self.btn_auto.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay.addWidget(self.sp_max)
        lay.addStretch(1)
        lay.addWidget(self.btn_auto)
        lay.addStretch(1)
        lay.addWidget(self.sp_min)

        self.sp_min.valueChanged.connect(self._on_spin_changed)
        self.sp_max.valueChanged.connect(self._on_spin_changed)

        self._place_controls()

    def _make_spin(self, value: float, tip: str) -> QDoubleSpinBox:
        sb = QDoubleSpinBox()
        sb.setDecimals(self.SPIN_DECIMALS)
        sb.setSingleStep(self.SPIN_STEP)
        sb.setRange(*self.SPIN_RANGE)
        sb.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        sb.setKeyboardTracking(False)   # не дёргаться на каждом символе
        sb.setMinimumWidth(24)
        sb.lineEdit().setStyleSheet(Style.TEXT_BOX)
        sb.setToolTip(tip)
        sb.setValue(value)
        return sb

    def _set_spin(self, sb: QDoubleSpinBox, val: float) -> None:
        """Программно обновить спинбокс без срабатывания valueChanged."""
        lo, hi = self.SPIN_RANGE
        sb.blockSignals(True)
        sb.setValue(float(np.clip(val, lo, hi)))
        sb.blockSignals(False)

    def _sync_spinboxes(self, vmin, vmax) -> None:
        """Показать в спинбоксах текущую авто-шкалу (как на экране)."""
        if vmin is None or vmax is None:
            return
        self._set_spin(self.sp_min, vmin)
        self._set_spin(self.sp_max, vmax)

    def _on_spin_changed(self) -> None:
        """Ручное редактирование границы шкалы цветов."""
        lo, hi = self.sp_min.value(), self.sp_max.value()
        if hi - lo < 20:   # держим хотя бы 20 дБ между границами
            if self.sender() is self.sp_max:
                self._set_spin(self.sp_min, hi - 20)
            else:
                self._set_spin(self.sp_max, lo + 20)
            lo, hi = self.sp_min.value(), self.sp_max.value()

        self._apply_manual_levels(lo, hi)
        # Редактор на графике — подтянуть прямоугольник (без петли сигналов)
        if self._region is not None and not self._region_applying:
            self._region_applying = True
            try:
                self._region.setRegion((lo, hi))
            finally:
                self._region_applying = False

        self._manual = True
        self.btn_auto.blockSignals(True)
        self.btn_auto.setChecked(False)
        self.btn_auto.blockSignals(False)

        self.COLOR_VMIN, self.COLOR_VMAX = lo, hi
        self._img.setLevels([lo, hi])
        self.scaleChanged.emit(lo, hi, True)

    def _on_auto_toggled(self, checked: bool) -> None:
        self._manual = not checked
        if checked:
            # вернуться к авто: применить последнюю известную шкалу экрана
            if self._last_scale is not None:
                self._img.setLevels(list(self._last_scale))
                self._sync_spinboxes(*self._last_scale)
            self.scaleChanged.emit(self._last_scale[0] if self._last_scale
                                   else np.nan,
                                   self._last_scale[1] if self._last_scale
                                   else np.nan, False)
        else:
            self._on_spin_changed()

    def _place_controls(self, empty_left: int = None) -> None:
        """Уложить панель строго в пустую зону слева от данных водопада.

        Пустая зона — поле оси Y основного графика. Панель сжимается
        под неё и никогда не заходит на область данных; если зоны
        совсем нет (или она уже минимальной ширины) — панель прячется.
        """
        if not self.CONTROLS:
            return
        if empty_left is None:
            empty_left = self._lay.contentsMargins().left()
        width = min(self.CTRL_WIDTH, max(0, empty_left - 2))
        if width >= self.CTRL_MIN_W:
            self._ctrl.setGeometry(0, 0, width, self.height())
            self._ctrl.setVisible(True)
            self._ctrl.raise_()
        else:
            self._ctrl.setVisible(False)

    # ------------------------------------------------------------------
    # Кнопка редактора уровней: жизнь в секции «Водопад»
    # ------------------------------------------------------------------
    def _make_level_btn(self) -> None:
        """Кнопка редактора уровней водопада.

        Настоящего родителя кнопке даёт set_level_btn_host — секцию
        водопада: она шире водопада на правый отступ, и кнопка на
        дорожке колонки основного графика не клипается. До вызова
        set_level_btn_host кнопка спрятана.
        """
        btn = QToolButton(self)
        btn.setObjectName('but_wf_levels')
        btn.setCheckable(True)
        btn.setToolTip('Уровни водопада: редактор шкалы цветов\n'
                       '(прямоугольник на основном графике)')
        btn.setStyleSheet(Style.BUT_ICON)
        btn.setFixedSize(PLOT_BTN_SIZE, PLOT_BTN_SIZE)
        btn.setIcon(QIcon(resource_path('gui/icons/levels.png')))
        btn.setIconSize(QSize(PLOT_BTN_ICON_SIZE, PLOT_BTN_ICON_SIZE))
        btn.toggled.connect(self._on_level_btn_toggled)
        btn.hide()   # покажет _place_level_btn после первого расчёта полей
        self._lvl_btn = btn
        QTimer.singleShot(0, self._place_level_btn)

    def _on_level_btn_toggled(self, checked: bool) -> None:
        """Кнопка включает/выключает редактор; клик мимо полосы
        выключает его же через toggle_level_editor.
        """
        self.toggle_level_editor()

    def _place_level_btn(self) -> None:
        """Кнопка на дорожке колонки основного графика, у верха водопада.

        X — полоса кнопок plotWidget (PLOT_ACTIONS_STRIP_W / GAP),
        Y — верхняя кромка водопада; оба якоря переводятся в координаты
        родителя-секции через окно. Кнопка-потомок секции не клипается
        её отступами и едет вместе с секцией без ручных хуков.
        """
        btn = getattr(self, '_lvl_btn', None)
        if btn is None or self._main_plot is None:
            return
        host = btn.parentWidget()
        if host is None:
            return
        try:
            win = self.window()
            strip_left = self._main_plot.width() - PLOT_ACTIONS_STRIP_W
            strip_pt = self._main_plot.mapTo(
                win, QPoint(strip_left + PLOT_BTN_GAP, 0))
            wf_top = self.mapTo(win, QPoint(0, 0)).y()
        except RuntimeError:
            return
        x = host.mapFrom(win, strip_pt).x()
        y = host.mapFrom(win, QPoint(0, wf_top)).y() + self.LVL_BTN_TOP
        btn.setGeometry(x, y, PLOT_BTN_SIZE, PLOT_BTN_SIZE)
        btn.setVisible(self.isVisible())
        btn.raise_()

    def set_level_btn_host(self, host) -> None:
        """Переподчинить кнопку секции водопада.

        Секция шире водопада на правый отступ, поэтому кнопка-потомок
        секции не клипается его границей — приём тот же, что у колонки
        кнопок основного графика (плавающий QWidget внутри широкого
        контейнера). Жизнь кнопки (показ/скрытие при сворачивании
        секции, перемещение при перекомпоновке) Qt делает сам.
        """
        if getattr(self, '_lvl_btn', None) is None:
            return
        self._lvl_btn.setParent(host)
        self._lvl_btn.show()          # setParent прячет виджет — вернём
        QTimer.singleShot(0, self._place_level_btn)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._sync_margins()
        self._place_level_btn()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        btn = getattr(self, '_lvl_btn', None)
        if btn is not None:
            btn.hide()   # секция спрятала водопад — кнопка-сиблинг тоже

    # ------------------------------------------------------------------
    # Синхронизация полей водопада с графиком
    # ------------------------------------------------------------------
    def _sync_margins(self) -> None:
        """Запланировать пересчёт полей на конец текущего цикла событий.

        Сигналы изменения размеров приходят до того, как layout разложит
        виджеты: чтение геометрии «в момент сигнала» даёт устаревшие
        значения (водопад уже/ещё не того размера). Откладываем расчёт
        через singleShot(0): к моменту выполнения все события layout
        обработаны, геометрия консистентна.
        """
        if self._sync_pending:
            return
        self._sync_pending = True
        QTimer.singleShot(0, self._apply_margins)

    def _apply_margins(self) -> None:
        """Пересчитать поля водопада по актуальной геометрии.

        Область данных ViewBox основного графика переводится в координаты
        его виджета; полученные слева/справа отступы задаются водопаду.
        Если водопад живёт внутри контейнера с собственными полями
        (например, CollapsibleSection), смещение виджета относительно
        графика вычитается, чтобы данные водопада совпадали с сеткой.
        """
        self._sync_pending = False
        if self._main_plot is None:
            return
        r = self._main_plot.mapFromScene(
            self._main_vb.sceneBoundingRect()).boundingRect()
        left = max(0, int(r.left()))
        right = max(0, int(self._main_plot.width() - r.right()))

        # Смещение водопада относительно графика в координатах окна
        win = self.window()
        wf_pos = self.mapTo(win, QPoint(0, 0))
        main_pos = self._main_plot.mapTo(win, QPoint(0, 0))
        left -= wf_pos.x() - main_pos.x()
        right -= (main_pos.x() + self._main_plot.width())
        right += wf_pos.x() + self.width()

        self._lay.setContentsMargins(max(0, left), 0, max(0, right), 0)
        self._place_controls()
        self._place_level_btn()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._sync_margins()
        if getattr(self, '_ctrl', None) is not None:
            self._place_controls()
            self._place_level_btn()

    # ------------------------------------------------------------------
    # Буфер, LUT и кадры
    # ------------------------------------------------------------------
    def _make_lut(self) -> np.ndarray:
        """LUT колормапы с гамма-коррекцией.

        COLOR_GAMMA < 1 растягивает тёмный низ (слабые сигналы
        становятся различимее), > 1 — сжимает тёмное и усиливает верх.
        """
        cm = pg.colormap.get(self.COLORMAP)
        lut = cm.getLookupTable(0.0, 1.0, 256)
        if self.COLOR_GAMMA != 1.0:
            t = np.linspace(0.0, 1.0, 256) ** self.COLOR_GAMMA
            lut = (cm.map(t, mode='float') * 255).astype(np.ubyte)
        return lut

    def _init_buffer(self, cols: int) -> None:
        """Создать буфер заданной ширины и настроить вид под неё."""
        self._buf = np.full((self.ROWS, cols), np.nan, dtype=np.float32)
        vb = self.plot.getPlotItem().getViewBox()
        vb.setRange(xRange=(0, cols), yRange=(0, self.ROWS))
        vb.setLimits(xMin=0, xMax=cols, yMin=0, yMax=self.ROWS)
        self._img.setImage(self._buf, autoLevels=False)

    def _resample_buffer(self, cols: int) -> None:
        """Пересчитать буфер под новую ширину (смена числа точек прибора).

        История сохраняется: строки без NaN растягиваются/сжимаются
        по колонкам, пустые (NaN) остаются пустыми.
        """
        old = self._buf
        cols_old = old.shape[1]
        idx = np.linspace(0.0, cols_old - 1.0, cols)
        lo = np.clip(idx.astype(int), 0, cols_old - 1)
        hi = np.minimum(lo + 1, cols_old - 1)
        frac = (idx - lo).astype(np.float32)

        new = np.full((self.ROWS, cols), np.nan, dtype=np.float32)
        filled = ~np.isnan(old).all(axis=1)   # строки с данными
        if filled.any():
            new[filled] = (old[filled][:, lo] * (1.0 - frac)
                           + old[filled][:, hi] * frac)
        self._init_buffer(cols)
        self._buf = new
        self._img.setImage(self._buf, autoLevels=False)

    def set_background(self) -> None:
        """Фон водопада = фон окна программы (из палитры приложения)."""
        self.plot.setBackground(Style.PLOT_BACKGROUND)

    def set_scale(self, vmin: float, vmax: float) -> None:
        """Задать шкалу цветов в дБ (например, по reflevel/range графика).

        Действует только в авто-режиме; в ручном шкалу меняют спинбоксы.
        """
        if self._manual:
            return
        self._img.setLevels([vmin * 1.2, vmax * 0.8])
        self._last_scale = (vmin, vmax)
        self._sync_spinboxes(vmin, vmax)

    def clear(self) -> None:
        self._buf[:] = np.nan
        self._img.setImage(self._buf, autoLevels=False)

    def add_frame(self, levels, vmin=None, vmax=None) -> None:
        """Добавить строку по текущему кадру трассы.

        Строка вставляется только если все её уровни попадают
        в диапазон [vmin, vmax] (шкалу основного графика).

        Шкала цветов: в ручном режиме берётся из COLOR_VMIN/COLOR_VMAX,
        в авто — из vmin/vmax кадра (спинбоксы синхронизируются с ней).

        Args:
            levels: уровни, дБ (тот же массив, что уходит на кривую).
            vmin/vmax: границы шкалы этого кадра; None — не проверять.
        """
        if self.MODE != self.MODE_LIVE:
            return
        if levels is None or len(levels) == 0:
            return

        if self._manual:
            lv_min, lv_max = self.COLOR_VMIN, self.COLOR_VMAX
        else:
            lv_min, lv_max = vmin, vmax
        if lv_min is not None and lv_max is not None:
            self._img.setLevels([lv_min, lv_max])
            self._last_scale = (lv_min, lv_max)
            if not self._manual:
                self._sync_spinboxes(lv_min, lv_max)

        # Пересемплировать трассу в COLS точек
        n = len(levels)
        # Ширина ещё не задана (первый кадр) или изменилась
        if self._buf is None:
            self._init_buffer(n)
        elif n != self._buf.shape[1]:
            self._resample_buffer(n)

        cols = self._buf.shape[1]
        if n == cols:
            row = np.asarray(levels, dtype=np.float32)
        else:
            idx = np.linspace(0, n - 1, cols)
            row = np.interp(idx, np.arange(n), levels).astype(np.float32)

        # Фильтр «адекватности»: строка в шкале графика с запасом
        # MARGIN_DB за пределами (значения чуть выше reflevel
        # и чуть ниже дна экрана — тоже валидные данные)
        if vmin is not None and vmax is not None:
            eps = 1e-6   # допуск на погрешность float32 после интерполяции
            lo_limit = vmin - self.MARGIN_DB
            hi_limit = vmax + self.MARGIN_DB
            if (row.min() < lo_limit - eps) or (row.max() > hi_limit + eps):
                return

        # Сдвиг буфера и вставка новой строки сверху
        self._buf = np.roll(self._buf, -1, axis=0)
        self._buf[self.ROWS - 1] = row

        self._img.setImage(self._buf, autoLevels=False)

    # ------------------------------------------------------------------
    # Редактор уровней (полоса на основном графике)
    # ------------------------------------------------------------------
    def toggle_level_editor(self) -> bool:
        """Показать/убрать полупрозрачный прямоугольник уровней.

        Возвращает True — редактор включён. Пока редактор включён,
        Waterfall слушает нажатия на уровне приложения: клик мимо
        полосы — в любой точке программы — выключает редактор.
        """
        if self._region is not None:
            self._main_plot.viewport().removeEventFilter(self)
            self._main_plot.getPlotItem().removeItem(self._region)
            self._region = None
            on = False
        else:
            col = QColor(SELECT_COLOR_BG)
            col.setAlpha(38)
            self._region = pg.LinearRegionItem(
                [self.sp_min.value(), self.sp_max.value()],
                orientation='horizontal',
                brush=pg.mkBrush(col),
                pen=pg.mkPen(SELECT_COLOR_BG, width=1),
                hoverPen=pg.mkPen(SELECT_COLOR_BG, width=2),
                movable=True)
            self._region.sigRegionChanged.connect(self._on_region_changed)
            self._main_plot.getPlotItem().addItem(self._region)
            self._main_plot.viewport().installEventFilter(self)
            on = True
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)   # идемпотентно
            if on:
                app.installEventFilter(self)
        btn = getattr(self, '_lvl_btn', None)
        if btn is not None:
            btn.blockSignals(True)
            btn.setChecked(on)
            btn.blockSignals(False)
        return on

    def detach_level_editor(self) -> None:
        """Снять редактор уровней без обращения к главному графику.

        Безопасен после удаления PlotWidget: снимает фильтр, если график
        жив, и обнуляет ссылку на регион в любом случае.
        """
        if self._region is None:
            return
        try:
            self._main_plot.viewport().removeEventFilter(self)
            self._main_plot.getPlotItem().removeItem(self._region)
        except RuntimeError:
            pass
        self._region = None
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)

    def _on_main_plot_dead(self) -> None:
        """График уничтожен: обнулить ссылки на редактор уровней.

        Сигнал destroyed приходит, когда C++-объект уже разрушен,
        поэтому обращений к self._main_plot здесь нет — только
        собственное состояние.
        """
        self._region = None
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        btn = getattr(self, '_lvl_btn', None)
        if btn is not None:
            btn.blockSignals(True)
            btn.setChecked(False)
            btn.blockSignals(False)

    def _on_region_changed(self) -> None:
        """Регион подвинут мышью/колесом: применить уровни к спинбоксам."""
        if self._region_applying:
            return
        lo, hi = self._region.getRegion()
        if hi - lo < 20:   # как в _on_spin_changed: мин. 20 дБ между границами
            center = (lo + hi) / 2
            self._region_applying = True
            try:
                self._region.setRegion((center - 10, center + 10))
            finally:
                self._region_applying = False
            lo, hi = self._region.getRegion()
        self._apply_manual_levels(lo, hi)

    def _apply_manual_levels(self, lo: float, hi: float) -> None:
        """Применить ручную шкалу: спинбоксы, Auto отжать, уровни, сигнал."""
        self._manual = True
        self.btn_auto.blockSignals(True)
        self.btn_auto.setChecked(False)
        self.btn_auto.blockSignals(False)
        self._set_spin(self.sp_min, lo)
        self._set_spin(self.sp_max, hi)
        self.COLOR_VMIN, self.COLOR_VMAX = lo, hi
        self._img.setLevels([lo, hi])
        self.scaleChanged.emit(lo, hi, True)

    def eventFilter(self, obj, ev) -> bool:
        """Фильтр двух уровней: приложения (нажатия левой кнопки) и
        viewport основного графика (колесо над полосой).

        Нажатие мимо полосы редактора — где бы в программе оно ни
        случилось — выключает редактор. Событие при этом не съедается:
        график панирует, таблицы получают клики как обычно.
        """
        if self._region is None:
            return super().eventFilter(obj, ev)
        try:
            if ev.type() == QEvent.Type.MouseButtonPress \
                    and ev.button() == Qt.MouseButton.LeftButton:
                return self._on_global_press(obj, ev)
            # Дальше — только колесо на viewport основного графика
            if obj is not self._main_plot.viewport():
                return super().eventFilter(obj, ev)
            if ev.type() != QEvent.Type.Wheel:
                return super().eventFilter(obj, ev)
            scene_pos = self._main_plot.mapToScene(ev.position().toPoint())
            view_pt = self._main_vb.mapSceneToView(scene_pos)
            lo, hi = self._region.getRegion()
            if lo <= view_pt.y() <= hi:
                step = self.SPIN_STEP * ev.angleDelta().y() / 120.0
                center = (lo + hi) / 2
                half = max(10.0, (hi - lo) / 2 + step)
                self._region_applying = True
                try:
                    self._region.setRegion((center - half, center + half))
                finally:
                    self._region_applying = False
                self._apply_manual_levels(*self._region.getRegion())
                return True   # колесо над полосой — до зума ViewBox не доходит
            return super().eventFilter(obj, ev)
        except RuntimeError:
            # График уничтожен, а фильтры ещё числятся — молча отпускаем
            return False

    def _on_global_press(self, obj, ev) -> bool:
        """Нажатие ЛКМ где угодно: гасить редактор вне его полосы.

        Клик внутри полосы определяется по её экранному прямоугольнику
        (_band_global_rect) против globalPosition нажатия — без маппинга
        локальных координат клика, который на уровне приложения
        ненадёжен. Кнопка редактора исключена: QToolButton переключается
        на отпускании, и гашение на нажатии привело бы к повторному
        включению. Событие не съедается: график панирует, таблицы
        получают клики как обычно.
        """
        if obj is getattr(self, '_lvl_btn', None):
            return False
        rect = self._band_global_rect()
        if rect is not None and rect.contains(ev.globalPosition().toPoint()):
            return False   # клик внутри полосы — не гасим
        self.toggle_level_editor()
        return False

    def _band_global_rect(self) -> QRect | None:
        """Прямоугольник полосы редактора в координатах экрана.

        Углы полосы берутся в координатах ДАННЫХ (viewRange даёт
        именно их) и переводятся в сцену через ViewBox: viewRange —
        герцы и децибелы, а не пиксели, и прямой вызов mapFromScene
        по ним даёт мусорный прямоугольник. Затем сцена → виджет →
        экран; сверка с ev.globalPosition() не зависит от того,
        какому виджету Qt пересчитал локальные координаты клика.
        """
        if self._region is None:
            return None
        try:
            lo, hi = self._region.getRegion()
            (x0, x1), _ = self._main_vb.viewRange()
            tl = self._main_vb.mapViewToScene(QPointF(x0, hi))
            br = self._main_vb.mapViewToScene(QPointF(x1, lo))
            scene = QRectF(tl, br).normalized()
            r = self._main_plot.mapFromScene(scene).boundingRect()
            # Небольшой запас: края полосы — драггируемые линии,
            # клик по ним не должен гасить редактор
            r.adjust(-2, -2, 2, 2)
            top_left = self._main_plot.mapToGlobal(r.topLeft())
            return QRect(top_left, r.size())
        except RuntimeError:
            return None
