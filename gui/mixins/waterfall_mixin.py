from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QFontMetrics
from PyQt6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout

from gui.controls.controls import CollapsibleSection
from gui.spectrogram import Waterfall
from gui.styles import FONT_SIZE_CTRL, PLOT_LABEL_FONT_FAMILY, Style
from gui.waterfall_history import WaterfallHistory


class WaterfallMixin:
    """Миксин: панель спектрограммы (водопада) под основным графиком.

    Предполагается, что у окна есть:
    - self.widget_6 (контейнер под графиком из .ui-файла);
    - self.plotWidget (PlotWidget основного графика — PlotMixin).
    """

    WATERFALL_COLLAPSED = True   # True — стартовать свёрнутым

    def settings_waterfall(self) -> None:
        layout = self.widget_6.layout()
        if layout is None:
            layout = QVBoxLayout(self.widget_6)
            layout.setContentsMargins(0, 0, 0, 0)

        self._waterfall = Waterfall(main_plot=self.plotWidget)
        self._waterfall.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._waterfall.setMinimumHeight(150)

        self.sec_waterfall = CollapsibleSection("Водопад")
        self.sec_waterfall.add_row_layout('', self._waterfall)
        self._waterfall.set_level_btn_host(self.sec_waterfall)
        # Надпись несущей — в заголовок секции, по центру: прозрачная
        # для мыши, цветом линии несущей, шрифт как у контролов
        self._wf_freq_text = ''
        self._wf_freq_lbl = QLabel('', self.sec_waterfall)
        self._wf_freq_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._wf_freq_lbl.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._wf_freq_lbl.setStyleSheet(
            f"color: {Style.WATERFALL_MARKER_COLOR};"
            f"font-family: '{PLOT_LABEL_FONT_FAMILY}';"
            f"font-size: {FONT_SIZE_CTRL}pt;"
            "background: transparent;")
        self._waterfall.carrierTextChanged.connect(self._wf_freq_changed)
        self.sec_waterfall.header_button.toggled.connect(
            lambda _c: self._wf_freq_changed(self._wf_freq_text))
        # Пересчёт позиции надписи при изменении размеров секции
        self.sec_waterfall.installEventFilter(self)
        if hasattr(self, 'on_waterfall_row_clicked'):
            self._waterfall.rowClicked.connect(
                self.on_waterfall_row_clicked)
        if hasattr(self, 'on_waterfall_row_dbl_clicked'):
            self._waterfall.rowDoubleClicked.connect(
                self.on_waterfall_row_dbl_clicked)
        self.sec_waterfall._toggle(not self.WATERFALL_COLLAPSED)
        layout.addWidget(self.sec_waterfall)

    def add_waterfall_frame(self, levels, vmin=None, vmax=None) -> None:
        """Добавить строку в водопад по текущему кадру трассы.

        Прокладка между PlotMixin (кадры из update_state) и Waterfall:
        все вызовы идут через неё, PlotMixin не знает устройство
        водопада. Будущие режимы и условия добавления строк меняются
        здесь, не трогая PlotMixin.
        """
        self._waterfall.add_frame(levels, vmin=vmin, vmax=vmax)

    def add_waterfall_data_frame(self, levels, freq_mhz=None,
                                 freqs=None, carr_hz=None) -> None:
        """Добавить строку в data-историю водопада (скан метода).

        freq_mhz — номинал точки, МГц; freqs — сетка, Гц; carr_hz —
        фактическая частота несущей, Гц (опора отклонения маркера).
        Вызов идёт с контроллера, но через делегирование self здесь —
        окно: историю выбирает контроллер, чей скан идёт (_m3_seq/
        _m4_seq); у объекта со своей _wf_hist — его история. Если
        прикреплена чужая (смену секции сделали посреди скана), запись
        в свою идёт без переключения экрана — данные не теряются.
        """
        wf = getattr(self, '_waterfall', None)
        if wf is None:
            return
        hist = getattr(self, '_wf_hist', None)
        if hist is None:
            # self — окно: владелец — контроллер с идущим сканом,
            # без сканов — прикреплённая история
            for name in ('_m4', '_m3'):
                ctrl = getattr(self, name, None)
                if ctrl is not None \
                        and getattr(ctrl, '_m3_seq', None) is not None:
                    hist = getattr(ctrl, '_wf_hist', None)
                    break
            else:
                hist = getattr(wf, '_hist', None)
        if hist is None:
            return
        if hist is getattr(wf, '_hist', None):
            wf.add_data_frame(levels, freq_mhz=freq_mhz, freqs=freqs,
                              carr_hz=carr_hz)
            return
        cols = wf._buf.shape[1] if wf._buf is not None else wf.COLS
        if cols is None:
            return
        hist.ensure(cols)
        hist.append(levels, freq_mhz=freq_mhz, freqs=freqs, carr_hz=carr_hz)

    def waterfall_show_freq(self, freq_mhz: float | None) -> None:
        """Прокрутить водопад к частоте строки результатов (data).

        В live водопад частоту запоминает сам: при переключении кнопкой
        окно откроется на ней. None — спрятать линию несущей.
        """
        wf = getattr(self, '_waterfall', None)
        if wf is not None:
            wf.show_freq(freq_mhz)

    def set_waterfall_mode(self, data: bool) -> None:
        """Переключить вид водопада: data / live (на случай вызова извне)."""
        self._waterfall.set_mode(
            self._waterfall.MODE_DATA if data
            else self._waterfall.MODE_LIVE)

    def waterfall_attach(self, ctrl) -> None:
        """Прикрепить историю контроллера к водопаду.

        У контроллера лениво создаётся своя WaterfallHistory; владелец —
        номер метода контроллера (_NUM). Пустая история переводит водопад
        в live, непустая — в data (поведение set_history).
        """
        wf = getattr(self, '_waterfall', None)
        if wf is None:
            return
        hist = getattr(ctrl, '_wf_hist', None)
        if hist is None:
            hist = WaterfallHistory()
            ctrl._wf_hist = hist
        wf.set_history(hist, f'm{getattr(ctrl, "_NUM", "")}')

    def waterfall_owner(self) -> int | None:
        """Номер метода-владельца прикреплённой истории
        (для роутинга кликов).
        """
        wf = getattr(self, '_waterfall', None)
        return wf.owner_num() if wf is not None else None

    def waterfall_trim_data(self, freq_mhz: float) -> None:
        """Согласовать историю водопада с перезаписью таблицы сканом."""
        wf = getattr(self, '_waterfall', None)
        if wf is not None:
            wf.trim_data_from(freq_mhz)

    def waterfall_clear_data(self) -> None:
        """Очистить data-историю водопада (таблица очищена целиком)."""
        wf = getattr(self, '_waterfall', None)
        if wf is not None:
            wf.clear_data()

    def _wf_freq_changed(self, text: str) -> None:
        """Текст несущей в заголовке: только при раскрытой секции."""
        self._wf_freq_text = text
        lbl = getattr(self, '_wf_freq_lbl', None)
        if lbl is None:
            return
        expanded = self.sec_waterfall.header_button.isChecked()
        lbl.setText(text if expanded else '')
        self._place_wf_freq_lbl()

    def _place_wf_freq_lbl(self) -> None:
        """Надпись по центру полосы заголовка секции."""
        lbl = getattr(self, '_wf_freq_lbl', None)
        if lbl is None:
            return
        hdr = self.sec_waterfall.header_button.height()
        if hdr <= 0:
            return   # геометрии ещё нет — пересчитает eventFilter
        fm = QFontMetrics(lbl.font())
        w = fm.horizontalAdvance(lbl.text()) + 4
        h = 16
        lbl.setGeometry(
            (self.sec_waterfall.width() - w) // 2,
            max(0, (hdr - h) // 2), max(w, 20), h)
        lbl.raise_()

    def eventFilter(self, obj, ev) -> bool:
        if obj is getattr(self, 'sec_waterfall', None) \
                and ev.type() == QEvent.Type.Resize:
            self._place_wf_freq_lbl()
        return super().eventFilter(obj, ev)

    def waterfall_row_curve(self, row: int):
        """Кривая строки истории водопада: (x, y) или None."""
        wf = getattr(self, '_waterfall', None)
        if wf is not None:
            return wf.data_row_curve(row)
        return None
