import json
import os

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import (QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt,
                          QTimer, pyqtSignal)
from PyQt6.QtGui import QColor, QFont, QIcon
from PyQt6.QtWidgets import (QAbstractSpinBox, QApplication, QDoubleSpinBox,
                             QFileDialog, QGridLayout, QMessageBox,
                             QSizePolicy, QToolButton, QVBoxLayout, QWidget)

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
    MODE_DATA = 'data'

    # --- Режим data (история накопленных трасс) ---
    DATA_MAX_ROWS = 20000    # предел истории data, строк
    DATA_SCROLL_ROWS = 10    # строк за один оборот колеса
    DATA_LEVEL_LIMIT = 1e20  # уровни выше — служебный мусор прибора → NaN
    DATA_ROWS = 40         # высота окна данных (у live — ROWS)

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
    rowClicked = pyqtSignal(float)   # частота строки, МГц (клик в data)
    carrierTextChanged = pyqtSignal(str)    # в заголовок секции
    rowDoubleClicked = pyqtSignal(int)      # строка истории (двойной клик)

    def __init__(self, main_plot=None, parent=None):
        super().__init__(parent)

        self._main_plot = main_plot  # pg.PlotWidget основного графика

        self._manual = (self.COLOR_VMIN is not None
                        or self.COLOR_VMAX is not None)
        self._last_scale = None      # последняя применённая шкала (авто)
        self._sync_pending = False   # пересинхронизация уже запланирована
        self._region = None     # активный редактор уровней (LinearRegionItem)
        self._region_applying = False  # защита от петли «регион → спинбоксы»

        # --- Режимы live/data ---
        self._mode = self.MODE          # текущий режим отображения
        self._data_buf = None           # история data: (DATA_MAX_ROWS, cols)
        self._data_n = 0                # строк в истории сейчас
        self._data_top = self.DATA_ROWS - 1   # индекс верхней строки окна
        self._data_follow = True        # окно следует за свежими строками
        self._mode_btn = None
        self._data_loaded = False   # история загружена из файла

        self._data_freqs: list[float | None] = []   # частота строки, МГц
        self._pending_freq_mhz: float | None = None  # запомнено в live
        self._carrier_row: int | None = None   # строка несущей в data
        self._data_carr_hz: list[float | None] = []
        # фактическая частота несущей строки, Гц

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
            self._make_mode_btn()
            self._make_scroll_btns()
            self._make_io_btns()

        # Держать поля синхронными при любом изменении размеров
        if self._main_plot is not None:
            self._main_vb = self._main_plot.getPlotItem().vb
            self._main_vb.sigResized.connect(self._sync_margins)
            self._main_plot.destroyed.connect(self._on_main_plot_dead)
            QTimer.singleShot(0, self._sync_margins)  # после первого показа

        self._img.setLookupTable(self._make_lut())

        # Линия несущей (data): горизонтальная пунктирная поверх полотна
        self._carrier_line = pg.InfiniteLine(
            angle=0, movable=False,
            pen=pg.mkPen(Style.WATERFALL_MARKER_COLOR, width=1.5,
                         style=Qt.PenStyle.DashLine))
        self._carrier_line.setZValue(10)
        self._carrier_line.setVisible(False)
        self.plot.addItem(self._carrier_line)

        # Маркер-кружочек на линии несущей: ставится кликом по линии,
        # цвет — как у линии
        self._marker = pg.ScatterPlotItem(
            size=7, symbol='o', pxMode=True,
            pen=pg.mkPen(Style.WATERFALL_MARKER_COLOR, width=1),
            brush=pg.mkBrush(Style.WATERFALL_MARKER_COLOR))
        self._marker.setZValue(11)
        self._marker.setVisible(False)
        self.plot.addItem(self._marker)
        self._marker_col: float | None = None   # X маркера в колонках истории

        # Подпись диапазона видимой области (data): белая при обеих темах
        # — фон водопада всегда тёмный, тема на него не влияет
        self._range_text = pg.TextItem(
            '', color=(255, 255, 255, 220), anchor=(1, 1))
        self._range_text.setZValue(12)   # поверх несущей и маркера
        f = QFont()
        f.setPointSize(9)
        self._range_text.setFont(f)
        self._range_text.setVisible(False)
        self.plot.addItem(self._range_text)

        self._data_franges: list[tuple[float, float] | None] = []
        # края частотной сетки строки, Гц: (f0, f1) | None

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
    # Управляющие кнопки: жизнь в секции «Водопад»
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

    def _make_mode_btn(self) -> None:
        """Кнопка режима водопада (live/data) — под кнопкой уровней.

        Приём тот же, что у кнопки уровней: настоящий родитель — секция
        водопада (set_level_btn_host), позиция — дорожка колонки кнопок
        основного графика. checked = data; иконка показывает текущий
        режим. Иконки: gui/icons/waterfall_life.png и waterfall_data.png.
        """
        btn = QToolButton(self)
        btn.setObjectName('but_wf_mode')
        btn.setCheckable(True)
        btn.setChecked(False)   # старт в live
        btn.setFixedSize(PLOT_BTN_SIZE, PLOT_BTN_SIZE)
        btn.setStyleSheet(Style.BUT_ICON)
        btn.setToolTip('Водопад: live — кадры в реальном времени;\n'
                       'data — история накопленных трасс (скан метода 3),\n'
                       'прокрутка колесом мыши')
        btn.setIconSize(QSize(PLOT_BTN_ICON_SIZE, PLOT_BTN_ICON_SIZE))
        btn.toggled.connect(self._on_mode_toggled)
        self._mode_btn = btn
        self._update_mode_icon()
        btn.hide()   # покажет _place_level_btn
        QTimer.singleShot(0, self._place_level_btn)

    def _make_scroll_btns(self) -> None:
        """Кнопки прокрутки истории data: «вверх» и «вниз».

        Приём кнопки режима: настоящий родитель — секция водопада
        (set_level_btn_host), позиция — дорожка колонки кнопок
        основного графика, ниже кнопки режима. Видимы только в data —
        видимость правит _place_level_btn и set_mode.
        """
        self._wf_btn_top = QToolButton(self)
        self._wf_btn_top.setObjectName('but_wf_scroll_up')
        self._wf_btn_top.setToolTip(
            'Водопад (data): к свежим строкам — в конец истории;\n'
            'достигнув конца, окно снова следует за новыми строками')
        self._wf_btn_top.setStyleSheet(Style.BUT_ICON)
        self._wf_btn_top.setFixedSize(PLOT_BTN_SIZE, PLOT_BTN_SIZE)
        self._wf_btn_top.setIcon(QIcon(resource_path('gui/icons/up.png')))
        self._wf_btn_top.setIconSize(
            QSize(PLOT_BTN_ICON_SIZE, PLOT_BTN_ICON_SIZE))
        self._wf_btn_top.clicked.connect(self._scroll_to_newest)
        self._wf_btn_bot = QToolButton(self)
        self._wf_btn_bot.setObjectName('but_wf_scroll_down')
        self._wf_btn_bot.setToolTip(
            'Водопад (data): к старейшим строкам — в начало истории')
        self._wf_btn_bot.setStyleSheet(Style.BUT_ICON)
        self._wf_btn_bot.setFixedSize(PLOT_BTN_SIZE, PLOT_BTN_SIZE)
        self._wf_btn_bot.setIcon(QIcon(resource_path('gui/icons/down.png')))
        self._wf_btn_bot.setIconSize(
            QSize(PLOT_BTN_ICON_SIZE, PLOT_BTN_ICON_SIZE))
        self._wf_btn_bot.clicked.connect(self._scroll_to_oldest)

    def _make_io_btns(self) -> None:
        """Кнопки «открыть/сохранить» истории водопада.

        Приём кнопок прокрутки: настоящий родитель — секция водопада
        (set_level_btn_host), позиция — дорожка колонки кнопок
        основного графика между кнопкой режима и прокруткой.
        История data живёт независимо от режима — кнопки видны
        всегда (в live загрузка наполнит историю, показ — при
        переключении в data).
        """
        self._wf_btn_open = QToolButton(self)
        self._wf_btn_open.setObjectName('but_wf_open')
        self._wf_btn_open.setToolTip('Открыть историю водопада из файла')
        self._wf_btn_open.setStyleSheet(Style.BUT_ICON)
        self._wf_btn_open.setFixedSize(PLOT_BTN_SIZE, PLOT_BTN_SIZE)
        self._wf_btn_open.setIcon(
            QIcon(resource_path('gui/icons/open_file.png')))
        self._wf_btn_open.setIconSize(
            QSize(PLOT_BTN_ICON_SIZE, PLOT_BTN_ICON_SIZE))
        self._wf_btn_open.clicked.connect(self._wf_open_clicked)
        self._wf_btn_save = QToolButton(self)
        self._wf_btn_save.setObjectName('but_wf_save')
        self._wf_btn_save.setToolTip('Сохранить историю водопада в файл')
        self._wf_btn_save.setStyleSheet(Style.BUT_ICON)
        self._wf_btn_save.setFixedSize(PLOT_BTN_SIZE, PLOT_BTN_SIZE)
        self._wf_btn_save.setIcon(
            QIcon(resource_path('gui/icons/save_file.png')))
        self._wf_btn_save.setIconSize(
            QSize(PLOT_BTN_ICON_SIZE, PLOT_BTN_ICON_SIZE))
        self._wf_btn_save.clicked.connect(self._wf_save_clicked)

    def _wf_save_clicked(self) -> None:
        """Кнопка «save»: data-история — в JSON.

        На строку: номинал частоты (МГц), края сетки (Гц), фактическая
        несущая (Гц), уровни (NaN → None, 4 знака — файл длинной
        истории заметно легче, точность выше нужной). Пустая история —
        сообщение, файла нет.
        """
        if self._data_n == 0 or self._data_buf is None:
            QMessageBox.information(
                self, 'Сохранение водопада',
                'История водопада пуста — сохранять нечего.')
            return
        win = self.window()
        base = win.work_dir() if callable(
            getattr(win, 'work_dir', None)) else ''
        path, _ = QFileDialog.getSaveFileName(
            self, 'Сохранение истории водопада',
            os.path.join(base, 'Водопад'), 'JSON (*.json)')
        if not path:
            return
        if not path.lower().endswith('.json'):
            path += '.json'
        rows = []
        for i in range(self._data_n):
            fr = self._data_franges[i] if i < len(self._data_franges) else None
            rows.append({
                'freq_mhz': self._data_freqs[i],
                'f0_hz': fr[0] if fr is not None else None,
                'f1_hz': fr[1] if fr is not None else None,
                'carr_hz': (self._data_carr_hz[i]
                            if i < len(self._data_carr_hz) else None),
                'levels': [None if not np.isfinite(v) else round(float(v), 2)
                           for v in self._data_buf[i]],
            })
        payload = {'cols': int(self._data_buf.shape[1]), 'rows': rows}
        try:
            with open(path, 'w', encoding='utf-8') as fh:
                json.dump(payload, fh, ensure_ascii=False,
                          separators=(',', ':'))
        except OSError as exc:
            QMessageBox.warning(self, 'Сохранение водопада',
                                f'Файл не записан:\n{exc}')
            return
        if callable(getattr(win, '_adopt_dialog_dir', None)):
            win._adopt_dialog_dir(path)

    def _wf_open_clicked(self) -> None:
        """Кнопка «open»: JSON — в data-историю, с заменой текущей.

        Файл разбирается целиком во временные списки: невалидная строка
        посреди файла — отказ без частичной загрузки. При непустой
        истории — подтверждение замены. Число строк сверх DATA_MAX_ROWS
        — берутся самые свежие (как при переполнении истории скана).
        Сетка строки, если её длина не совпадает с cols файла,
        ресемплируется штатным путём; при следующем add_data_frame
        история пересемплируется под текущую ширину прибора сама.
        """
        win = self.window()
        base = win.work_dir() if callable(
            getattr(win, 'work_dir', None)) else ''
        path, _ = QFileDialog.getOpenFileName(
            self, 'Загрузка истории водопада', base, 'JSON (*.json)')
        if not path:
            return
        try:
            with open(path, encoding='utf-8') as fh:
                payload = json.load(fh)
            if not isinstance(payload, dict):
                raise ValueError('файл не содержит словаря')
            cols = payload.get('cols')
            rows = payload.get('rows')
            if not isinstance(cols, int) or cols <= 0 \
                    or not isinstance(rows, list):
                raise ValueError('нет ключей cols/rows или они не того типа')
            freqs: list = []
            franges: list = []
            carrs: list = []
            buf_rows: list[np.ndarray] = []
            for i, r in enumerate(rows):
                if not isinstance(r, dict):
                    raise ValueError(f'строка {i + 1} — не словарь')
                lv = r.get('levels')
                if not isinstance(lv, list):
                    raise ValueError(f'строка {i + 1}: нет levels')
                arr = np.asarray(
                    [np.nan if v is None else float(v) for v in lv],
                    dtype=float)
                if arr.size != cols:
                    idx = np.linspace(0, arr.size - 1, cols)
                    good = np.isfinite(arr)
                    if good.all():
                        arr = np.interp(idx, np.arange(arr.size), arr)
                    elif good.any():
                        arr = np.interp(idx, np.arange(arr.size)[good],
                                        arr[good])
                    else:
                        arr = np.full(cols, np.nan)
                buf_rows.append(arr.astype(np.float32))
                f0, f1 = r.get('f0_hz'), r.get('f1_hz')
                franges.append((float(f0), float(f1))
                               if f0 is not None and f1 is not None else None)
                freqs.append(r.get('freq_mhz'))
                carrs.append(r.get('carr_hz'))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            QMessageBox.warning(
                self, 'Открытие водопада',
                f'Файл не читается как история водопада:\n{exc}')
            return
        if self._data_n and QMessageBox.question(
                self, 'Открытие водопада',
                'Заменить текущую историю водопада содержимым файла?') \
                is not QMessageBox.StandardButton.Yes:
            return
        n = len(buf_rows)
        if n > self.DATA_MAX_ROWS:
            cut = n - self.DATA_MAX_ROWS
            buf_rows = buf_rows[cut:]
            freqs, franges, carrs = freqs[cut:], franges[cut:], carrs[cut:]
            n = self.DATA_MAX_ROWS
        self._data_buf = np.full((self.DATA_MAX_ROWS, cols), np.nan,
                                 dtype=np.float32)
        if n:
            self._data_buf[:n] = buf_rows
        self._data_n = n
        self._data_freqs = freqs
        self._data_franges = franges
        self._data_carr_hz = carrs
        self._data_loaded = True
        self._carrier_hide()
        self._data_top = max(n - 1, self.DATA_ROWS - 1)
        self._data_follow = True
        self._data_limits()
        # Загрузка из live — сразу в data: история только что
        # наполнена, показывать её логичнее там, а не хранить до
        # ручного переключения
        if self._mode != self.MODE_DATA:
            self.set_mode(self.MODE_DATA)
        else:
            self._data_show()
        if callable(getattr(win, '_adopt_dialog_dir', None)):
            win._adopt_dialog_dir(path)

    def _update_mode_icon(self) -> None:
        """Иконка кнопки режима = текущий режим."""
        name = ('waterfall_data.png' if self._mode == self.MODE_DATA
                else 'waterfall_life.png')
        self._mode_btn.setIcon(
            QIcon(resource_path(f'gui/icons/{name}')))

    def _on_mode_toggled(self, checked: bool) -> None:
        self.set_mode(self.MODE_DATA if checked else self.MODE_LIVE)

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

        m = getattr(self, '_mode_btn', None)
        if m is not None:
            m.setGeometry(x, y + PLOT_BTN_SIZE + PLOT_BTN_GAP,
                          PLOT_BTN_SIZE, PLOT_BTN_SIZE)
            m.setVisible(self.isVisible())
            m.raise_()

        vis_data = self._mode == self.MODE_DATA
        for i, (attr, vis) in enumerate((
                ('_wf_btn_open', True),
                ('_wf_btn_save', vis_data),
                ('_wf_btn_top', vis_data),
                ('_wf_btn_bot', vis_data))):
            btn = getattr(self, attr, None)
            if btn is not None:
                b_y = y + (i + 2) * (PLOT_BTN_SIZE + PLOT_BTN_GAP)
                btn.setGeometry(x, b_y, PLOT_BTN_SIZE, PLOT_BTN_SIZE)
                btn.setVisible(vis and self.isVisible())
                btn.raise_()

    def set_level_btn_host(self, host) -> None:
        """Переподчинить кнопки секции водопада (уровни + режим)."""
        if getattr(self, '_lvl_btn', None) is None:
            return
        self._lvl_btn.setParent(host)
        self._lvl_btn.show()          # setParent прячет виджет — вернём
        if getattr(self, '_mode_btn', None) is not None:
            self._mode_btn.setParent(host)
            self._mode_btn.show()
        for attr in ('_wf_btn_top', '_wf_btn_bot',
                     '_wf_btn_open', '_wf_btn_save'):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setParent(host)
                btn.show()   # setParent прячет виджет — вернём
        QTimer.singleShot(0, self._place_level_btn)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._sync_margins()
        self._place_level_btn()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        for attr in ('_lvl_btn', '_mode_btn',
                     '_wf_btn_top', '_wf_btn_bot',
                     '_wf_btn_open', '_wf_btn_save'):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.hide()   # секция спрятала водопад — кнопки-сиблинги тоже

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
        if self._mode != self.MODE_LIVE:
            return   # data: кадры PlotWidget live-кадр не рисуют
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
        # Колесо в data над полотном водопада — прокрутка истории
        if self._mode == self.MODE_DATA and obj is self.plot.viewport():
            if ev.type() == QEvent.Type.Wheel:
                return self._on_data_wheel(ev)
            if (ev.type() == QEvent.Type.MouseButtonPress
                    and ev.button() == Qt.MouseButton.LeftButton):
                return self._on_data_click(ev)
            if (ev.type() == QEvent.Type.MouseButtonDblClick
                    and ev.button() == Qt.MouseButton.LeftButton):
                return self._on_data_dblclick(ev)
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

    def _on_data_click(self, ev) -> bool:
        """Клик по водопаду в data: линия несущей с маркером сразу.

        Любая строка истории под курсором: горизонтальная линия
        появляется на ней, кружочек — в точке клика. Строка с частотой
        дополнительно уходит сигналом в таблицу (выделение строки и
        вертикаль на графике результатов — прежнее поведение). Строка
        live-переноса (без частоты) тоже получает линию и маркер,
        только без выделения таблицы. Клик мимо истории — молча съеден.
        """
        vb = self.plot.getPlotItem().getViewBox()
        scene = self.plot.mapToScene(ev.position().toPoint())
        pt = vb.mapSceneToView(scene)
        row = int(pt.y())
        n1 = self._data_top + 1
        n0 = max(0, n1 - self.DATA_ROWS)
        if row < n0 or row >= min(n1, self._data_n):
            return True
        self._set_carrier(row, pt.x())
        f = self._data_freqs[row]
        if f is not None and not self._data_loaded:
            self.rowClicked.emit(f)   # таблица и график — штатный каскад
        return True

    def _set_carrier(self, row: int, x: float | None) -> None:
        """Линия несущей на строке row, маркер — в колонке x.

        Один вход для клика по водопаду; show_freq делает то же через
        _data_show. Маркер без x не ставится (клик из таблицы).
        """
        self._carrier_row = row
        self._pending_freq_mhz = None
        self._carrier_line.setPos(row + 0.5)
        self._carrier_line.setVisible(True)
        if x is not None:
            cols = self._data_buf.shape[1]
            self._marker_col = min(max(x, 0.0), float(cols))
            self._marker.setData(
                [{'pos': (self._marker_col, row + 0.5)}])
            self._marker.setVisible(True)
        self._marker_refresh_text()

    def _marker_refresh_text(self) -> None:
        """Надпись заголовка: несущая + данные маркера.

        Отклонение — от ФАКТИЧЕСКОЙ частоты несущей строки (carr_hz,
        пик точки скана): маркер у видимого пика даёт около нуля,
        дрейф генератора в число не попадает. Нет carr_hz — опора
        номинал. Частота маркера: колонка X — центр пикселя col−0.5,
        сетка линейна между краями (f0, f1) строки.
        """
        row = self._carrier_row
        if row is None or row >= self._data_n:
            self.carrierTextChanged.emit('')
            return
        f = self._data_freqs[row]
        if f is None:
            self.carrierTextChanged.emit('')
            return
        col = self._marker_col
        if col is None:
            self.carrierTextChanged.emit(f'{f:.0f} МГц')
            return
        cols = self._data_buf.shape[1]
        idx = min(max(int(round(col - 0.5)), 0), cols - 1)
        val = float(self._data_buf[row, idx])
        lvl = f'{val:.2f}' if np.isfinite(val) else '—'
        fr = self._data_franges[row] if row < len(self._data_franges) else None
        if fr is not None and cols > 1:
            f0, f1 = fr
            t = (col - 0.5) / (cols - 1)
            fmark = f0 + (f1 - f0) * t
            carr = self._data_carr_hz[row] \
                if row < len(self._data_carr_hz) else None
            ref = carr if carr is not None else f * 1e6
            dev = int(round(fmark - ref))
            self.carrierTextChanged.emit(
                f'{f:.0f} МГц, {lvl} dBm ({dev:+.0f} Гц)')
        else:
            self.carrierTextChanged.emit(f'{f:.0f} МГц, {lvl} dBm')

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

# ------------------------------------------------------------------
    # Режимы: live / data
    # ------------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        """Переключить режим водопада: live ↔ data.

        live — строки добавляются по кадрам PlotWidget (как раньше);
        data — показывается накопленная история add_data_frame
        (накопленные трассы сканов, например метода 3), колесо мыши
        прокручивает окно истории. История копится независимо от
        режима; первое переключение в data переносит в неё текущий
        live-буфер — полотно не пустое. Повторный вызов с тем же
        режимом — тихий выход.
        """
        if mode not in (self.MODE_LIVE, self.MODE_DATA):
            return
        if mode == self._mode:
            return
        self._mode = mode
        vb = self.plot.getPlotItem().getViewBox()
        cols = self._buf.shape[1] if self._buf is not None else None
        if mode == self.MODE_DATA:
            self.plot.viewport().installEventFilter(self)
            if cols is not None:
                self._data_ensure(cols)
            self._data_top = max(self._data_n - 1, self.DATA_ROWS - 1)
            self._data_follow = True
            self._data_limits()
            self._data_show()
            # Запомненный в live запрос: окно сразу на нужную частоту
            pend = self._pending_freq_mhz
            self._pending_freq_mhz = None
            if pend is not None:
                self.show_freq(pend)
        else:
            self.plot.viewport().removeEventFilter(self)
            self._carrier_hide()
            if cols is not None:
                vb.setLimits(xMin=0, xMax=cols, yMin=0, yMax=self.ROWS)
                vb.setRange(xRange=(0, cols), yRange=(0, self.ROWS),
                            padding=0)
                self._img.setImage(self._buf, autoLevels=False)
                self._img.setRect(QRectF(0, 0, cols, self.ROWS))
                self._range_text.setVisible(False)
        if self._mode_btn is not None:
            self._mode_btn.blockSignals(True)
            self._mode_btn.setChecked(mode == self.MODE_DATA)
            self._mode_btn.blockSignals(False)
            self._update_mode_icon()
            self._place_level_btn()
            vis = self._mode == self.MODE_DATA
            for attr in ('_wf_btn_top', '_wf_btn_bot'):
                btn = getattr(self, attr, None)
                if btn is not None:
                    btn.setVisible(vis and self.isVisible())

    def _data_ensure(self, cols: int) -> None:
        """История data: создать или пересоздать под текущую ширину.

        Смена числа точек прибора — редкое событие: история
        ресемплируется по колонкам тем же механизмом, что _resample_buffer.
        """
        if self._data_buf is not None and self._data_buf.shape[1] == cols:
            return
        old, old_n = self._data_buf, self._data_n
        self._data_buf = np.full((self.DATA_MAX_ROWS, cols), np.nan,
                                 dtype=np.float32)
        if old is not None and old_n:
            filled = old[:old_n]
            idx = np.linspace(0, filled.shape[1] - 1, cols)
            lo = np.clip(idx.astype(int), 0, filled.shape[1] - 1)
            hi = np.minimum(lo + 1, filled.shape[1] - 1)
            frac = (idx - lo).astype(np.float32)
            self._data_buf[:old_n] = (filled[:, lo] * (1.0 - frac)
                                      + filled[:, hi] * frac)
        if self._marker_col is not None:
            self._marker_col = None
            self._marker.setVisible(False)

    def _data_limits(self) -> None:
        """Пределы прокрутки data: окно не выходит за историю."""
        if self._data_buf is None:
            return
        vb = self.plot.getPlotItem().getViewBox()
        vb.setLimits(xMin=0, xMax=self._data_buf.shape[1],
                     yMin=0, yMax=max(self._data_n, self.DATA_ROWS))

    def _data_show(self) -> None:
        """Показать окно истории data: срез буфера → ImageItem.

        Окно — self.DATA_ROWS строк, верхушка — self._data_top.
        Свежие строки сверху: rect ставит срез на свои индексы оси Y.
        """
        if self._data_buf is None:
            return
        top = self._data_top
        n0 = max(0, top + 1 - self.DATA_ROWS)
        n1 = top + 1
        cols = self._data_buf.shape[1]
        self._img.setImage(self._data_buf[n0:n1], autoLevels=False)
        self._img.setRect(QRectF(0, n0, cols, n1 - n0))
        vb = self.plot.getPlotItem().getViewBox()
        vb.setRange(xRange=(0, cols), yRange=(n0, n1), padding=0)
        self._carrier_update(n0, n1)
        self._carrier_update(n0, n1)
        self._update_range_label()

    def _update_range_label(self) -> None:
        """Подпись частотного диапазона видимого окна (только data).

        Частоты — у видимых сейчас строк (n0…n1); строки live-переноса
        без частоты пропускаются, диапазон считается по оставшимся.
        Ни одной частоты — подпись скрыта. Позиция — правый нижний
        угол области данных; обновляется при каждой перерисовке окна
        (_data_show), поэтому прокрутка и новые строки ведут её сами.
        """
        if self._mode != self.MODE_DATA:
            self._range_text.setVisible(False)
            return
        n1 = self._data_top + 1
        n0 = max(0, n1 - self.DATA_ROWS)
        fs = [f for f in self._data_freqs[n0:min(n1, self._data_n)]
              if f is not None]
        if not fs or self._data_buf is None:
            self._range_text.setVisible(False)
            return
        self._range_text.setText(f'{min(fs):.0f} - {max(fs):.0f} МГц')
        self._range_text.setPos(self._data_buf.shape[1], n0)
        self._range_text.setVisible(True)

    def show_freq(self, freq_mhz: float | None) -> None:
        """Прокрутка водопада к частоте; в live — только запоминание.

        В live: частота запоминается (_pending_freq_mhz) — при
        переключении кнопкой в data окно сразу откроется на ней.
        В data: строка с частотой freq_mhz. Повторы частоты в истории
        (перезапись таблицы) разрешаются в пользу самой свежей; если
        подходящая строка уже видна в окне — окно стоит на месте,
        иначе окно центрируется на строке (свежая строка — верх окна,
        поэтому top = row + DATA_ROWS // 2). None — спрятать линию.
        """
        if freq_mhz is None:
            self._carrier_hide()
            return
        if self._data_loaded:
            return
        if self._mode != self.MODE_DATA:
            self._pending_freq_mhz = freq_mhz
            return
        cands = [i for i, f in enumerate(self._data_freqs)
                 if f is not None and abs(f - freq_mhz) < 1e-6]
        if not cands:
            self._carrier_hide()
            return
        n1 = self._data_top + 1
        n0 = max(0, n1 - self.DATA_ROWS)
        in_win = [i for i in cands if n0 <= i < n1]
        if in_win:
            # Каскад от таблицы не должен стирать маркер, поставленный
            # кликом по водопаду: если строка несущей уже видна и её
            # частота совпадает — оставляем её
            if (self._carrier_row is not None
                    and self._carrier_row in in_win):
                row = self._carrier_row
            else:
                row = max(in_win)
        else:
            row = max(cands)    # самая свежая вне окна — центрируем
            top = row + self.DATA_ROWS // 2
            hi_max = max(self._data_n - 1, self.DATA_ROWS - 1)
            self._data_top = min(max(top, self.DATA_ROWS - 1), hi_max)
            self._data_follow = (self._data_top == hi_max)
            self._data_limits()
        if row != self._carrier_row:
            self._marker_col = None
            self._marker.setVisible(False)
        self._carrier_row = row
        self._pending_freq_mhz = None
        self._data_show()   # линия обновится и без сдвига окна

    def trim_data_from(self, freq_mhz: float) -> None:
        """Вырезать из data-истории строки с частотой >= freq_mhz.

        Перезапись таблицы сканом («Перезаписать» в _m3_results_trim):
        таблица теряет строки от f_start и выше — история водопада
        теряет те же частоты. Строки live-переноса (частоты None)
        сохраняются: к таблице они не привязаны и кликабельности
        не дают. Строки после вырезания сдвигаются вверх — окно
        сбрасывается на свежий край, линия несущей прячется.
        """
        if self._data_loaded:
            return   # загруженная из файла история сканом не режется
        keep = [i for i, f in enumerate(self._data_freqs)
                if f is None or f < freq_mhz]
        if len(keep) == self._data_n:
            return
        if not keep:
            self.clear_data()
            return
        self._data_buf[:len(keep)] = self._data_buf[keep]
        self._data_buf[len(keep):self._data_n] = np.nan
        self._data_freqs = [self._data_freqs[i] for i in keep]
        self._data_franges = [self._data_franges[i] for i in keep]
        self._data_carr_hz = [self._data_carr_hz[i] for i in keep]
        self._data_n = len(keep)
        self._data_top = max(self._data_n - 1, self.DATA_ROWS - 1)
        self._data_follow = True
        self._carrier_hide()
        if self._mode == self.MODE_DATA:
            self._data_limits()
            self._data_show()

    def _carrier_update(self, n0: int, n1: int) -> None:
        """Линия и маркер несущей: видимы, пока строка в видимом окне.

        Y линии — центр строки (row + 0.5) в координатах буфера:
        срез _data_show ставит строку row на свои индексы оси Y, поэтому
        линия и маркер едут вместе с историей при прокрутке. Ушла за
        окно — прячутся вместе с надписью заголовка.
        """
        row = self._carrier_row
        vis = (row is not None and n0 <= row < n1
               and row < self._data_n)
        self._carrier_line.setVisible(vis)
        self._marker.setVisible(vis and self._marker_col is not None)
        if not vis or row is None:
            self.carrierTextChanged.emit('')
            return
        self._carrier_line.setPos(row + 0.5)
        self._marker_refresh_text()

    def _carrier_hide(self) -> None:
        """Спрятать линию, маркер и надпись (в live или без данных)."""
        self._carrier_row = None
        self._marker_col = None
        if getattr(self, '_carrier_line', None) is not None:
            self._carrier_line.setVisible(False)
        if getattr(self, '_marker', None) is not None:
            self._marker.setVisible(False)
        self.carrierTextChanged.emit('')

    def add_data_frame(self, levels, freq_mhz: float | None = None,
                       freqs=None, carr_hz: float | None = None) -> None:
        """Добавить строку в data-историю (например, скан метода 3).

        freq_mhz — частота точки, МГц (номинал скана). freqs — сетка
        частот строки, Гц (state.freqs точки скана): по краям сетки
        считается частота маркера-кружочка. None — строка без
        привязки (live-перенос).
        carr_hz — фактическая частота несущей строки, Гц (пик точки
        скана): опора отклонения маркера. Инвариант: len(_data_freqs)
        == len(_data_franges) == len(_data_carr_hz) == _data_n.
        """
        if levels is None or len(levels) == 0:
            return
        arr = np.asarray(levels, dtype=float)
        arr = np.where(np.isfinite(arr)
                       & (np.abs(arr) < self.DATA_LEVEL_LIMIT),
                       arr, np.nan)
        n = arr.size
        if n == 0:
            return
        cols = self._buf.shape[1] if self._buf is not None else self.COLS
        if cols is None:
            return
        self._data_ensure(cols)
        if n != cols:
            idx = np.linspace(0, n - 1, cols)
            good = np.isfinite(arr)
            if good.all():
                arr = np.interp(idx, np.arange(n), arr)
            elif good.any():
                arr = np.interp(idx, np.arange(n)[good], arr[good])
            else:
                arr = np.full(cols, np.nan)
        arr = arr.astype(np.float32)
        fr = (float(freqs[0]), float(freqs[-1])) \
            if freqs is not None and len(freqs) >= 2 else None

        if self._data_n >= self.DATA_MAX_ROWS:
            # Предел истории: старейшая строка выбрасывается —
            # вместе с её частотой и сеткой
            self._data_buf[:-1] = self._data_buf[1:]
            self._data_buf[-1] = arr
            self._data_freqs.pop(0)
            self._data_franges.pop(0)
            self._data_carr_hz.pop(0)
        else:
            self._data_buf[self._data_n] = arr
            self._data_n += 1
        self._data_freqs.append(freq_mhz)
        self._data_carr_hz.append(carr_hz)
        self._data_franges.append(fr)
        if self._mode == self.MODE_DATA:
            if self._data_follow:
                self._data_top = max(self._data_n - 1, self.DATA_ROWS - 1)
            self._data_limits()
            self._data_show()

    def clear_data(self) -> None:
        """Очистить data-историю (live-буфер не затрагивается)."""
        self._data_n = 0
        self._data_top = self.DATA_ROWS - 1
        self._data_follow = True
        self._data_loaded = False
        self._data_freqs = []          # инвариант — при любом режиме
        self._data_franges = []
        self._data_carr_hz = []
        if self._data_buf is not None:
            self._data_buf[:] = np.nan
        if self._mode == self.MODE_DATA:
            self._data_limits()
            self._data_show()
            self._carrier_hide()

    def _on_data_wheel(self, ev) -> bool:
        """Колесо в data: сдвиг окна истории. Вверх — к свежим строкам,
        вниз — в прошлое. Дойдя до верха, окно снова следует за новыми
        строками (follow). Событие съедается — зум ViewBox в data не нужен.
        """
        delta = ev.angleDelta().y()
        n = self._data_n
        hi_max = max(n - 1, self.DATA_ROWS - 1)
        step = self.DATA_SCROLL_ROWS if delta > 0 else -self.DATA_SCROLL_ROWS
        new_top = min(max(self._data_top + step, self.DATA_ROWS - 1), hi_max)
        self._data_follow = (new_top == hi_max)
        if new_top != self._data_top:
            self._data_top = new_top
            self._data_show()
        return True

    def _scroll_to_newest(self) -> None:
        """Кнопка «up»: окно в конец истории, follow включён.

        То же, что дойти колесом до верха: свежие строки сверху,
        окно снова следует за новыми строками.
        """
        if self._mode != self.MODE_DATA:
            return
        hi_max = max(self._data_n - 1, self.DATA_ROWS - 1)
        self._data_top = hi_max
        self._data_follow = True
        self._data_limits()
        self._data_show()

    def _scroll_to_oldest(self) -> None:
        """Кнопка «down»: окно в начало истории, follow выключен.

        Строки с индексами 0…DATA_ROWS−1 — старейшая строка снизу.
        Пока окно не сдвинуто колесом или «up», за новыми строками
        не следует — просмотр истории не сбрасывается.
        """
        if self._mode != self.MODE_DATA:
            return
        self._data_top = self.DATA_ROWS - 1
        self._data_follow = False
        self._data_limits()
        self._data_show()

    def _on_data_dblclick(self, ev) -> bool:
        """Двойной клик по водопаду в data: строка под курсором — окну.

        Строка целиком (уровни, сетка) уходит сигналом rowDoubleClicked —
        окно грузит её в трассу. Линия несущей и маркер ставятся
        как при одиночном клике: первое нажатие пары их уже поставило,
        _set_carrier идемпотентен. Клик мимо истории — молча съеден.
        """
        vb = self.plot.getPlotItem().getViewBox()
        scene = self.plot.mapToScene(ev.position().toPoint())
        pt = vb.mapSceneToView(scene)
        row = int(pt.y())
        n1 = self._data_top + 1
        n0 = max(0, n1 - self.DATA_ROWS)
        if row < n0 or row >= min(n1, self._data_n):
            return True
        self._set_carrier(row, pt.x())
        if not self._data_loaded:
            self.rowDoubleClicked.emit(row)
        return True

    def data_row_curve(self, row: int):
        """Кривая строки истории: (x, y) для основного графика или None.

        x — частоты, МГц: сетка строки в истории не хранится целиком
        (только края f0/f1) — восстанавливается линейной сеткой между
        краями, той же, по которой уровни распределялись по колонкам
        при ресемплинге строки. y — уровни с NaN (мусор прибора):
        pyqtgraph рвёт кривую на разрывах. None — строка вне истории
        или без частотной сетки (live-перенос).
        """
        if self._data_buf is None or not (0 <= row < self._data_n):
            return None
        fr = self._data_franges[row] if row < len(self._data_franges) else None
        if fr is None:
            return None
        f0, f1 = fr
        cols = self._data_buf.shape[1]
        x = np.linspace(f0, f1, cols)
        y = self._data_buf[row].astype(float)
        return x, y
