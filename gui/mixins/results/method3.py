"""Миксин: секция «Метод измерений 3» — графики.

Полосы «Линии»: два вертикальных зелёных прямоугольника вокруг
Fцентр ± tb_freq_sin с полушириной 2×RBW — создаются лениво при
первом показе. Во время скана центр полос следует за пиком
накопленной трассы 1, вне скана — центр видимого окна. Вторая
кривая — уровень несущей со сдвигом вверх (зазор 10 дБ до кривой ∆).
"""

import math

import pyqtgraph as pg
from PyQt6.QtCore import Qt

from gui.styles import Style


class Method3ResultsMixin:
    """Миксин: секция «Метод измерений 3» — графики."""

    _NUM = 3          # номер метода
    _PREFIX = 'm3'    # префикс ключей виджетов секции

    # --- Хелперы ---------------------------------------------------

    def _msec(self):
        """Секция этого метода на окне."""
        return getattr(self.win, f'sec_method_{self._NUM}')

    def _mw(self, key: str):
        """Виджет секции по короткому имени ('scan_start', 'snd_play')."""
        return self._msec().widgets[f'{self._PREFIX}_{key}']

    def _mtitle(self) -> str:
        from gui.mixins.methods.settings import NAMES_METHODS
        return NAMES_METHODS.get(f'name_{self._NUM}',
                                 f'Метод измерений {self._NUM}')

    def _m3_criterion_changed(self, *_args) -> None:
        """Спинбокс критерия: перерисовать график и применить фильтр."""
        self._results_refresh()
        self._m3_apply_filter()

    def _m3_res_freqs(self) -> list[float]:
        """Частоты (МГц) из столбца 0 таблицы результатов сканирования."""
        t = self._m3_results
        out = []
        for r in range(t.rowCount()):
            v = self._m3_parse_cell(t.item(r, 0))
            if v is not None:
                out.append(v)
        return out

    def _m3_update_sin_regions(self) -> None:
        """Полосы «Линии»: два вертикальных зелёных прямоугольника вокруг
        Fцентр ± tb_freq_sin, полуширина 2 × RBW (по ТЗ).

        Полосы принадлежат экрану СВОЕГО метода: показываются только
        при активной секции этого метода; когда секция свёрнута под
        замком идущего скана/прогона — полосы продолжают следовать
        за пиком. Активен чужой метод — свои полосы прячутся: чекбокс
        этой секции и tb_freq_sin могли остаться включёнными, их
        сигналы не должны рисовать полосы поверх чужого экрана.
        CF берётся как центр видимого окна (кэш _current_x_min/max,
        совпадает с меткой CF), RBW — из кэша _rbw_hz (Гц). Нехватка
        данных (галочка снята, окно не приходило, RBW ещё не опрошен)
        — полосы скрыты. Полосы шире окна прибора обрезаются ViewBox
        молча — pyqtgraph делает это сам.
        """
        active = getattr(self, '_active_method_num', None)
        running = self._m3_seq is not None or self._m3_snd_seq is not None
        if active != self._NUM and not (active is None and running):
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        if not self._msec().widgets['check_line_sin'].isChecked():
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        if not self._m3_sin_regions:
            # Ленивое создание: до сборки графика addItem роняет
            brush = pg.mkBrush(0, 200, 0, 60)   # полупрозрачный зелёный
            pen = pg.mkPen(style=Qt.PenStyle.NoPen)   # рамки нет
            for _ in range(2):
                reg = pg.LinearRegionItem(
                    orientation='vertical', movable=False,
                    brush=brush, hoverBrush=brush,
                    pen=pen, hoverPen=pen)
                self.plotWidget.addItem(reg)
                self._m3_sin_regions.append(reg)

        # Центр полос: во время скана — пик накопленной трассы 1,
        # вне скана — центр видимого окна (как раньше)
        cf_hz = None
        if self._current_x_min is not None and self._current_x_max is not None:
            cf_hz = (self._current_x_min + self._current_x_max) / 2
        rbw_hz = getattr(self, '_rbw_hz', None)

        tb = getattr(self, 'tb_freq_sin', None)
        if tb is None:
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        fs_hz = tb.value()   # спинбокс НЧ-генерации — в Гц

        center_hz = cf_hz
        if center_hz is None or rbw_hz is None:
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        half = 2 * rbw_hz
        bands = ((center_hz - fs_hz - half, center_hz - fs_hz + half),
                 (center_hz + fs_hz - half, center_hz + fs_hz + half))
        for reg, (lo, hi) in zip(self._m3_sin_regions, bands):
            reg.setRegion((lo, hi))
            reg.show()

    def _m3_carrier_points(self) -> tuple[list[float], list[float]] | None:
        """Точки второй кривой: уровень несущей со сдвигом вверх.

        Сдвиг — константа: offset = 10 − min(cᵢ − Δᵢ), yᵢ = cᵢ + offset.
        По построению минимальный зазор между кривой несущей и кривой ∆
        равен ровно 10 дБ (в ближайшей точке), в остальных — больше.
        Форма кривой несущей сохраняется, значения таблицы не меняются.

        X — частоты столбца 0 (те же, что у кривой ∆). Строка участвует
        только при трёх числовых ячейках: частота, несущая, ∆. Офсет
        пересчитывается на каждый вызов — во время скана кривая «дышит»
        по вертикали (согласовано). Пустая таблица — None.
        """
        t = self._m3_results
        freqs, deltas, carrs = [], [], []
        for r in range(t.rowCount()):
            f = self._m3_parse_cell(t.item(r, 0))
            c = self._m3_parse_cell(t.item(r, 1))
            d = self._m3_parse_cell(t.item(r, 2))
            if f is None or c is None or d is None:
                continue
            freqs.append(f)
            deltas.append(d)
            carrs.append(c)
        if not freqs:
            return None
        offset = 10.0 - min(c - d for c, d in zip(carrs, deltas))
        return freqs, [c + offset for c in carrs]

    def _m3_res_items(self) -> list:
        """Элементы метода 3: линия критерия, кривая ∆, линия выделения,
        кривая несущей.

        Ленивое создание с регистрацией в кэше: _results_reset
        удаляет зарегистрированные элементы и чистит кэш — при
        следующем refresh всё создаётся заново, без битых ссылок.
        """
        items = self._res_render_items.get(self._NUM)
        if items is not None:
            return items
        crit = pg.InfiniteLine(
            angle=0, movable=False,
            pen=pg.mkPen(Style.PLOT_ERRORS_LABEL_COLOR, width=1,
                         style=Qt.PenStyle.DashLine))
        crit.setVisible(False)
        self.results_plot.addItem(crit)
        # Кривая без символов-маркеров: на тысячах точек круглешки
        # не нужны; antialias=False — чётче линия и быстрее отрисовка
        curve = self.results_plot.plot(
            [], [], pen=pg.mkPen(Style.ACC_TRACE_COLOR_2, width=0.5),
            antialias=False)
        curve.setSymbol(None)
        # Линия выделенной строки — как в методе 1
        sel_line = pg.InfiniteLine(
            angle=90, movable=False,
            pen=pg.mkPen(Style.MAIN_TRACE_COLOR, width=0.5))
        sel_line.setVisible(False)
        self.results_plot.addItem(sel_line)
        # Кривая несущей: тот же стиль, что у кривой ∆, цвет — трассы 1
        carr_curve = self.results_plot.plot(
            [], [], pen=pg.mkPen(Style.ACC_TRACE_COLOR_1, width=0.5),
            antialias=False)
        carr_curve.setSymbol(None)
        items = [crit, curve, sel_line, carr_curve]
        self._res_render_items[self._NUM] = items

        self._m3_res_ensure_label()
        return items

    def _m3_res_ensure_label(self) -> None:
        """Создать надпись выделенной строки и привязать обработчики.

        Надпись — сценическая (позиция в пикселях), как у метода 1:
        при пане/зуме полоса оси top не смещается, пересчитывать нужно
        только на изменение геометрии и диапазона. В _results_reset
        не удаляется, а прячется — ссылка живёт в self._m3_res_label.
        """
        if getattr(self, '_m3_res_label', None) is None:
            self._m3_res_label = pg.TextItem(
                text='', color=Style.MAIN_TRACE_COLOR, anchor=(0.5, 1))
            self._m3_res_label.setVisible(False)
            self.results_plot.scene().addItem(self._m3_res_label)
        if not getattr(self, '_m3_res_lbl_bound', False):
            vb = self.results_plot.getPlotItem().getViewBox()
            vb.sigResized.connect(self._m3_res_place_label)
            vb.sigRangeChanged.connect(self._m3_res_update_selection)
            self._m3_res_lbl_bound = True
        if not getattr(self, '_m3_res_sel_bound', False):
            self._m3_results.itemSelectionChanged.connect(
                self._m3_res_update_selection)
            self._m3_res_sel_bound = True
        if not getattr(self, '_m3_res_click_bound', False):
            self.results_plot.scene().sigMouseClicked.connect(
                self._m3_res_on_click)
            self._m3_res_click_bound = True

    def _m3_res_place_label(self) -> None:
        """Надпись: центр полосы оси top или край при уходе линии
        за видимую область (см. _m3_res_lbl_edge)."""
        lbl = getattr(self, '_m3_res_label', None)
        if lbl is None or not lbl.isVisible():
            return
        rect = self.results_plot.getPlotItem().getViewBox(
            ).sceneBoundingRect()
        edge = getattr(self, '_m3_res_lbl_edge', None)
        if edge == 'left':
            lbl.setPos(rect.left() + 2, rect.top() - 2)
        elif edge == 'right':
            lbl.setPos(rect.right() - 2, rect.top() - 2)
        else:
            lbl.setPos(rect.center().x(), rect.top() - 2)

    def _m3_res_on_click(self, ev) -> None:
        """Клик по полотну результатов: выделить ближайшую строку.

        только активный метод и вне сканирования (_m3_seq — замок). Строка
        выбирается ближайшей по частоте (скрытые строки пропускаются):
        частоты строк могут идти не по возрастанию (файл мог быть загружен
        как есть), поэтому сравнивается расстояние до значения каждой строки.
        Выделение триггерит itemSelectionChanged — линия и надпись обновятся
        штатным путём. Двойной клик игнорируется: перестройку
        анализатора ведёт cellDoubleClicked таблицы.
        """
        if getattr(self, '_m3_seq', None) is not None:
            return   # идёт сканирование — мышь не меняет выделение
        if getattr(self, '_active_method_num', None) != self._NUM:
            return
        if ev.button() != Qt.MouseButton.LeftButton or ev.double():
            return
        vb = self.results_plot.getPlotItem().getViewBox()
        if not vb.sceneBoundingRect().contains(ev.scenePos()):
            return   # клик мимо полотна (например, в полосу оси top)
        t = self._m3_results
        if t is None or t.rowCount() == 0:
            return
        x = vb.mapSceneToView(ev.scenePos()).x()
        best, best_d = None, None
        for r in range(t.rowCount()):
            f = self._m3_parse_cell(t.item(r, 0))
            if f is None or t.isRowHidden(r):
                continue
            d = abs(f - x)
            if best_d is None or d < best_d:
                best, best_d = r, d
        if best is not None:
            t.selectRow(best)

    def on_waterfall_row_clicked(self, freq_mhz: float) -> None:
        """Клик по водопаду в data: выделить ближайшую видимую строку.

        Строки ищутся только среди видимых (фильтр и «Объединять
        широкие» прячут строки setRowHidden). Выделение триггерит
        itemSelectionChanged — линия и надпись на графике результатов
        и прокрутка водопада обновятся штатным каскадом. Обратного
        захлопывания нет: прокрутка водопада сигналов таблицы не
        порождает.
        """
        if getattr(self, '_active_method_num', None) != self._NUM:
            return
        if getattr(self, '_m3_seq', None) is not None:
            return   # идёт сканирование — мышь не меняет выделение
        t = self._m3_results
        best, best_d = None, None
        for r in range(t.rowCount()):
            if t.isRowHidden(r):
                continue
            f = self._m3_parse_cell(t.item(r, 0))
            if f is None:
                continue
            d = abs(f - freq_mhz)
            if best_d is None or d < best_d:
                best, best_d = r, d
        if best is not None:
            t.selectRow(best)   # таблица сама подскроллит к строке

    def _m3_res_sel_row(self) -> int | None:
        """Индекс выделенной строки результатов (первая из выделенных)."""
        rows = sorted({i.row()
                       for i in self._m3_results.selectedIndexes()})
        return rows[0] if rows else None

    def _m3_res_update_selection(self) -> None:
        """Линия выделенной строки и надпись её значений над полотном.

        Молчит, если рендер ещё не создавался или сброшен (нет в
        _res_render_items) — линия появится при ближайшем refresh.
        Строка без частоты в столбце 0 линии не получает.
        """
        if getattr(self, '_res_render_items', None) is None \
                or self._NUM not in self._res_render_items:
            return
        t = self._m3_results
        if t is None:
            return
        sel_line = self._res_render_items[self._NUM][2]
        lbl = getattr(self, '_m3_res_label', None)
        row = self._m3_res_sel_row()
        freq = self._m3_parse_cell(t.item(row, 0)) \
            if row is not None else None
        if freq is None:
            sel_line.setVisible(False)
            if lbl is not None:
                lbl.setVisible(False)
            self.waterfall_show_freq(None)   # линию несущей тоже спрятать
            return

        # Линия — в координатах данных: x строки = её частота, МГц
        sel_line.setPos(freq)
        sel_line.setVisible(True)

        def cell(col: int) -> str:
            it = t.item(row, col)
            txt = it.text().strip() if it is not None else ''
            return txt if txt else '—'

        text = (f'F = {cell(0)} МГц    '
                f'Несущая = {cell(1)} dBm    ∆ = {cell(2)} dB')

        vb = self.results_plot.getPlotItem().getViewBox()
        x0, x1 = vb.viewRange()[0]
        rect = vb.sceneBoundingRect()
        if freq < x0:
            self._m3_res_lbl_edge = 'left'
            lbl.setAnchor((0, 1))
            lbl.setText('← ' + text)
            lbl.setPos(rect.left() + 2, rect.top() - 2)
        elif freq > x1:
            self._m3_res_lbl_edge = 'right'
            lbl.setAnchor((1, 1))
            lbl.setText(text + ' →')
            lbl.setPos(rect.right() - 2, rect.top() - 2)
        else:
            self._m3_res_lbl_edge = None
            lbl.setAnchor((0.5, 1))
            lbl.setText(text)
            lbl.setPos(rect.center().x(), rect.top() - 2)
        # Водопад: скан идёт — линию несущей не трогаем (окно следует
        # за свежими строками скана, выделение неактуально); вне скана —
        # прокрутка к частоте строки (в live — запоминание)
        if self._m3_seq is None:
            self.waterfall_show_freq(freq)
        else:
            self.waterfall_show_freq(None)
        lbl.setVisible(True)

    @staticmethod
    def _m3_res_xticks(lo: float, hi: float) -> list:
        """Тики оси X: 5–8 «красивых» значений по диапазону частот."""
        span = hi - lo
        if span <= 0:
            return []
        raw = span / 6
        mag = 10.0 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
        step = mag
        for k in (1, 2, 2.5, 5, 10):
            if mag * k >= raw:
                step = mag * k
                break
        first = math.ceil(lo / step) * step
        return [(v, f'{v:g}') for v in _frange(first, hi + step / 2, step)]

    def results_refresh_m3(self) -> None:
        """Перестроить линию критерия и кривую поиска; подогнать шкалу.

        Ось X — от минимальной до максимальной частоты таблицы
        (все строки, включая те, где ∆ пуст), без запаса по краям.
        Верх шкалы Y: max(данные, критерий), кратный 5; если критерий
        выше данных — с запасом 5 единиц над критерием (критерий 30
        при шкале 20 → шкала 35). Нижняя — ближайшее кратное 5 ниже
        данных (или 0 при пустой таблице).
        вторая кривая — уровни несущей (столбец 1) с константным сдвигом вверх:
        минимальный зазор до кривой ∆ — ровно 10 дБ
        """
        crit, curve, _sel_line, carr_curve = self._m3_res_items()
        t = self._m3_results
        crit_val = float(self._mw('criterion').value())

        xs: list[float] = []
        ys: list[float] = []
        freqs: list[float] = []   # все частоты таблицы — границы оси X
        if t is not None:
            for r in range(t.rowCount()):
                f = self._m3_parse_cell(t.item(r, 0))
                if f is None:
                    continue
                freqs.append(f)
                d = self._m3_parse_cell(t.item(r, 2))
                if d is not None:
                    xs.append(f)
                    ys.append(d)
        carr = self._m3_carrier_points()
        # Шкала Y: существующий масштаб не сжимаем — при уменьшении
        # критерия и уходе данных вниз шкала остаётся прежней.
        # Расширяем только если что-то (данные или линия критерия)
        # перестало помещаться: запас над линией — 5 единиц.
        prev_min, prev_max = self._res_y_min, self._res_y_max
        if ys:
            ymin = self._floor5(min(ys))
            ymax = self._ceil5(max(ys))
        else:
            ymin, ymax = 0.0, crit_val + 5
        if carr is not None:
            ymax = max(ymax, self._ceil5(max(carr[1])))
        if prev_min is not None:
            ymin = min(ymin, prev_min)
        if prev_max is not None:
            ymax = max(ymax, prev_max)
        if crit_val > ymax - 5:
            ymax = crit_val + 5
        self._res_y_min, self._res_y_max = ymin, ymax

        # Линия критерия — видна всегда при активном методе 3
        crit.setPos(crit_val)
        crit.setVisible(True)

        # Кривая поиска: X — частоты, Y — дельты
        curve.setData(xs, ys)
        # Кривая несущей: уровни из столбца 1, поднятые над кривой ∆
        if carr is not None:
            carr_curve.setData(carr[0], carr[1])
        else:
            carr_curve.setData([], [])

        vb = self.results_plot.getPlotItem().getViewBox()
        if freqs:
            lo, hi = min(freqs), max(freqs)
            if lo == hi:          # одна частота: иначе ось нулевой ширины
                lo, hi = lo - 0.5, hi + 0.5
            vb.disableAutoRange(axis=pg.ViewBox.XAxis)
            vb.setLimits(xMin=lo, xMax=hi)
            self.results_plot.setRange(
                xRange=(lo, hi), yRange=(ymin, ymax), padding=0)
            self.results_plot.getAxis('bottom').setTicks(
                [self._m3_res_xticks(lo, hi)])
            # Вертикали сетки: 20 равномерных по диапазону оси X
            step_v = (hi - lo) / 20
            grid_x = [lo + i * step_v for i in range(21)]
        else:
            vb.setLimits(xMin=0, xMax=1)
            vb.enableAutoRange(axis=pg.ViewBox.XAxis)
            self.results_plot.setXRange(0, 1, padding=0)
            self.results_plot.getAxis('bottom').setTicks([[]])
            grid_x = []
        self.results_plot.setRange(yRange=(ymin, ymax), padding=0)
        self.results_plot.showGrid(x=False, y=False)
        self._place_res_grid(grid_x, ymin, ymax)
        self.results_plot.getAxis('left').setTicks(
            [self._res_y_ticks(ymin, ymax)])
        self._m3_res_update_selection()


def _frange(start: float, stop: float, step: float) -> list:
    """range по float с шагом step (исключая stop)."""
    out = []
    v = start
    while v < stop:
        out.append(round(v, 6))
        v += step
    return out
