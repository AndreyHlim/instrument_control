"""Рендер графика результатов «Метода измерений 3».

Линия критерия — горизонтальный красный пунктир на уровне спинбокса
«Критерий». При активной секции метода 3 линия видна всегда; шкала Y
подстраивается: если критерий выше данных, верх шкалы поднимается
с запасом 5 единиц над критерием (критерий 30 → шкала до 35).

Кривая поиска — по таблице результатов сканирования: X — частота
(МГц, столбец 0), Y — ∆ (столбец 2); строки с пустым ∆ пропускаются.
Цвет — цвет основной трассы, без маркеров-символов. Ось X — от
минимальной до максимальной частоты таблицы, без запаса; вертикали
сетки — «21 линия (20 промежутков)» по диапазону оси (не по строкам таблицы).

Клик по полотну выделяет ближайшую по частоте строку таблицы;
выделенная строка отмечается вертикальной линией, над верхней
кромкой полотна — надпись с частотой, несущей и дельтой строки.

Подразумевается, что окно смешивает ResultsMixin и Method3Mixin.
Вызывается через диспетчер ResultsMixin (RES_RENDERERS).
"""

import math

import pyqtgraph as pg
from PyQt6.QtCore import Qt

from gui.styles import Style


class Method3ResultsMixin:
    """Рендер графика результатов «Метода измерений 3»."""

    def _m3_res_items(self) -> list:
        """Элементы метода 3: линия критерия, кривая, линия выделения.

        Ленивое создание с регистрацией в кэше: _results_reset
        удаляет зарегистрированные элементы и чистит кэш — при
        следующем refresh всё создаётся заново, без битых ссылок.
        """
        items = self._res_render_items.get(3)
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
        items = [crit, curve, sel_line]
        self._res_render_items[3] = items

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

        Только метод 3 и вне сканирования (_m3_seq — замок). Строка
        выбирается ближайшей по частоте: частоты строк могут идти не
        по возрастанию (файл мог быть загружен как есть), поэтому
        сравнивается расстояние до значения каждой строки. Выделение
        триггерит itemSelectionChanged — линия и надпись обновятся
        штатным путём. Двойной клик игнорируется: перестройку
        анализатора ведёт cellDoubleClicked таблицы.
        """
        if getattr(self, '_m3_seq', None) is not None:
            return   # идёт сканирование — мышь не меняет выделение
        if getattr(self, '_active_method_num', None) != 3:
            return
        if ev.button() != Qt.MouseButton.LeftButton or ev.double():
            return
        vb = self.results_plot.getPlotItem().getViewBox()
        if not vb.sceneBoundingRect().contains(ev.scenePos()):
            return   # клик мимо полотна (например, в полосу оси top)
        t = getattr(self, '_m3_results', None)
        if t is None or t.rowCount() == 0:
            return
        x = vb.mapSceneToView(ev.scenePos()).x()
        best, best_d = None, None
        for r in range(t.rowCount()):
            f = self._m3_parse_cell(t.item(r, 0))
            if f is None:
                continue
            d = abs(f - x)
            if best_d is None or d < best_d:
                best, best_d = r, d
        if best is not None:
            t.selectRow(best)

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
                or 3 not in self._res_render_items:
            return
        t = getattr(self, '_m3_results', None)
        if t is None:
            return
        sel_line = self._res_render_items[3][2]
        lbl = getattr(self, '_m3_res_label', None)
        row = self._m3_res_sel_row()
        freq = self._m3_parse_cell(t.item(row, 0)) \
            if row is not None else None
        if freq is None:
            sel_line.setVisible(False)
            if lbl is not None:
                lbl.setVisible(False)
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
        """
        crit, curve, _sel_line = self._m3_res_items()
        t = getattr(self, '_m3_results', None)
        crit_val = float(self.m3_criterion.value()) \
            if getattr(self, 'm3_criterion', None) is not None else 0.0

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
