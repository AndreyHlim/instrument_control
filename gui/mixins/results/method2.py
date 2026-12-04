import os

import pyqtgraph as pg
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMessageBox

from gui.mixins.methods.settings import METHOD2
from gui.styles import Style


class Method2ResultsMixin:
    """Рендер графика результатов «Метода измерений 2».

    Полностью повторяет механику метода 1: две линии по точкам
    (с кружками-маркерами) в цветах доп. трасс 1 и 2, ось X —
    порядковые номера строк (частоты метода 2 неравномерны, поэтому
    ось частотой не делаем), шкала Y — кратные 5 вне данных.

    Отличия от метода 1 только в данных и надписи:
    - колонки читаются из _m2_data активного режима и положения;
    - надпись показывает частоту в герцах (_format_freq) и уровни
      с подписями заголовков текущего режима (header_table_N);
    - двойной клик загружает снимок {режим}_{положение}_{частота}.json.

    Подразумевается, что окно смешивает ResultsMixin и Method2Mixin.
    Вызывается через диспетчер ResultsMixin (RES_RENDERERS).
    """

    RES_SYMBOL = 'o'
    RES_SYMBOL_SIZE = 3

    def _m2_res_items(self) -> list:
        """Элементы метода 2: кривые и линия выделения (лениво, с кэшем)."""
        items = self._res_render_items.get(2)
        if items is not None:
            return items
        c1 = self.results_plot.plot(
            [], [], pen=pg.mkPen(Style.ACC_TRACE_COLOR_1, width=1),
            symbol=self.RES_SYMBOL, symbolSize=self.RES_SYMBOL_SIZE,
            symbolBrush=Style.ACC_TRACE_COLOR_1,
            symbolPen=pg.mkPen(Style.ACC_TRACE_COLOR_1, width=0.5))
        c2 = self.results_plot.plot(
            [], [], pen=pg.mkPen(Style.ACC_TRACE_COLOR_2, width=1),
            symbol=self.RES_SYMBOL, symbolSize=self.RES_SYMBOL_SIZE,
            symbolBrush=Style.ACC_TRACE_COLOR_2,
            symbolPen=pg.mkPen(Style.ACC_TRACE_COLOR_2, width=0.5))
        sel_line = pg.InfiniteLine(
            angle=90, movable=False,
            pen=pg.mkPen(Style.MAIN_TRACE_COLOR, width=1.5))
        sel_line.setVisible(False)
        self.results_plot.addItem(sel_line)
        items = [c1, c2, sel_line]
        self._res_render_items[2] = items

        self._m2_res_ensure_label()
        return items

    def _m2_res_ensure_label(self) -> None:
        """Надпись уровней — как в методе 1: сценическая, на ресайз и
        смену диапазона; клики по полотну — выбор строки/снимок."""
        if getattr(self, '_m2_res_label', None) is None:
            self._m2_res_label = pg.TextItem(
                text='', color=Style.MAIN_TRACE_COLOR, anchor=(0.5, 1))
            self._m2_res_label.setVisible(False)
            self.results_plot.scene().addItem(self._m2_res_label)
        if not getattr(self, '_m2_res_lbl_bound', False):
            self.results_plot.getPlotItem().getViewBox().sigResized.connect(
                self._m2_res_place_label)
            self.results_plot.getPlotItem(
            ).getViewBox().sigRangeChanged.connect(
                self._m2_res_update_selection)
            self._m2_res_lbl_bound = True
        if not getattr(self, '_m2_res_click_bound', False):
            self.results_plot.scene().sigMouseClicked.connect(
                self._m2_res_on_click)
            self._m2_res_click_bound = True

    def _m2_res_place_label(self) -> None:
        """Надпись уровней: центр полосы оси top или край при уходе."""
        lbl = getattr(self, '_m2_res_label', None)
        if lbl is None or not lbl.isVisible():
            return
        rect = self.results_plot.getPlotItem().getViewBox(
            ).sceneBoundingRect()
        edge = getattr(self, '_m2_res_lbl_edge', None)
        if edge == 'left':
            lbl.setPos(rect.left() + 2, rect.top() - 2)
        elif edge == 'right':
            lbl.setPos(rect.right() - 2, rect.top() - 2)
        else:
            lbl.setPos(rect.center().x(), rect.top() - 2)

    def _m2_res_load_snapshot(self, ev) -> None:
        """Двойной клик: загрузить снимок строки на основной график.

        Имя файла — по соглашению метода 2: {режим}_{положение}_{частота}.json,
        частота — из METHOD2['freqs'] (Гц) в форме имени снимка.
        """
        vb = self.results_plot.getPlotItem().getViewBox()
        if not vb.sceneBoundingRect().contains(ev.scenePos()):
            return
        row = max(0, min(len(METHOD2['freqs']) - 1, int(round(
            vb.mapSceneToView(ev.scenePos()).x() - 1))))
        freq_hz = float(METHOD2['freqs'][row])
        path = self._m2_snap_path(freq_hz, self._m2_mode, self._m2_pos, 'json')
        if not os.path.exists(path):
            QMessageBox.information(
                self, 'Метод измерений 2',
                f'Снимок для {self._format_freq(freq_hz)} не найден:\n'
                f'{os.path.normpath(path)}')
            return
        self._load_screen_file(path)

    def _m2_res_on_click(self, ev) -> None:
        """Клик по полотну результатов: выделить ближайшую строку.

        Только метод 2 и вне прогона S/N (_m2_seq — замок).
        """
        if getattr(self, '_m2_seq', None) is not None:
            return
        if getattr(self, '_active_method_num', None) != 2:
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        if ev.double():
            self._m2_res_load_snapshot(ev)
            return
        vb = self.results_plot.getPlotItem().getViewBox()
        if not vb.sceneBoundingRect().contains(ev.scenePos()):
            return
        n = len(METHOD2['freqs'])
        x = vb.mapSceneToView(ev.scenePos()).x()
        row = max(0, min(n - 1, int(round(x - 1))))
        self._m2_table.clearSelection()
        self._m2_table.setCurrentCell(row, 0)
        self._m2_table.selectRow(row)

    def results_refresh_m2(self) -> None:
        """Перестроить кривые по данным активного режима и положения.

        Данные — _m2_data (режим, положение), а не текст ячеек: модель
        и таблица синхронны, читаем из модели. Шкала Y и сетка — как
        в методе 1.
        """
        c1, c2, _sel_line = self._m2_res_items()
        axis_bottom = self.results_plot.getAxis('bottom')
        rows = self._m2_data[(self._m2_mode, self._m2_pos)]

        x = list(range(1, len(rows) + 1))
        y1 = [float(v.replace(',', '.')) if v else None for v, _ in rows]
        y2 = [float(v.replace(',', '.')) if v else None for _, v in rows]

        nums = [v for v in (y1 + y2) if v is not None]
        if not nums:
            if self._res_y_min is None:
                c1.setData([], [])
                c2.setData([], [])
                axis_bottom.setTicks([[(i, str(i)) for i in x]])
                self._m2_res_update_selection()
                return
            ymin, ymax = self._res_y_min, self._res_y_max
        else:
            ymin = self._floor5(min(nums))
            ymax = self._ceil5(max(nums))

        self._res_y_min, self._res_y_max = ymin, ymax

        c1.setData(x, [v if v is not None else ymin for v in y1])
        c2.setData(x, [v if v is not None else ymin for v in y2])
        axis_bottom.setTicks([[(i, str(i)) for i in x]])
        self.results_plot.getPlotItem().getViewBox().setLimits(
            xMin=1, xMax=len(rows))
        self.results_plot.setRange(
            xRange=(1, len(rows)), yRange=(ymin, ymax), padding=0)
        self.results_plot.showGrid(x=False, y=False)
        self._place_res_grid(x, ymin, ymax)
        self.results_plot.getAxis('left').setTicks(
            [self._res_y_ticks(ymin, ymax)])
        self._m2_res_update_selection()

    # --- Выделенная строка: линия и надпись уровней -----------------------

    def _m2_res_sel_row(self) -> int | None:
        """Индекс строки: подсветка прогона приоритетнее выделения."""
        n = len(METHOD2['freqs'])
        hl = getattr(self, '_m2_hl_row', None)
        if hl is not None and hl < n:
            return hl
        rows = sorted({i.row() for i in self._m2_table.selectedIndexes()})
        return rows[0] if rows and rows[0] < n else None

    def _m2_res_update_selection(self) -> None:
        """Линия выделенной строки и надпись её значений над полотном."""
        if getattr(self, '_res_render_items', None) is None \
                or 2 not in self._res_render_items:
            return
        sel_line = self._res_render_items[2][2]
        row = self._m2_res_sel_row()
        if row is None:
            sel_line.setVisible(False)
            lbl = getattr(self, '_m2_res_label', None)
            if lbl is not None:
                lbl.setVisible(False)
            return

        sel_line.setPos(row + 1)
        sel_line.setVisible(True)

        unit = getattr(self, '_current_amp_unit', None)
        if not unit:
            combo = getattr(self, 'amp_unit', None)
            unit = combo.currentText().strip() if combo is not None else ''

        idx = ('mode1', 'mode2', 'mode3').index(self._m2_mode) + 1
        headers = METHOD2[f'header_table_{idx}']
        v1, v2 = self._m2_data[(self._m2_mode, self._m2_pos)][row]

        def cell(v: str) -> str:
            return v if v else '—'

        lbl = self._m2_res_label
        text = (f'F = {self._format_freq(float(METHOD2["freqs"][row]))}    '
                f'{headers[1]} = {cell(v1)} {unit or "—"}    '
                f'{headers[2]} = {cell(v2)} {unit or "—"}')
        delta = self._m2_delta_text(row)
        if delta:
            text += f'    {delta}'

        vb = self.results_plot.getPlotItem().getViewBox()
        x0, x1 = vb.viewRange()[0]
        rect = vb.sceneBoundingRect()
        sel_x = row + 1
        if sel_x < x0:
            self._m2_res_lbl_edge = 'left'
            lbl.setAnchor((0, 1))
            lbl.setText('← ' + text)
            lbl.setPos(rect.left() + 2, rect.top() - 2)
        elif sel_x > x1:
            self._m2_res_lbl_edge = 'right'
            lbl.setAnchor((1, 1))
            lbl.setText(text + ' →')
            lbl.setPos(rect.right() - 2, rect.top() - 2)
        else:
            self._m2_res_lbl_edge = None
            lbl.setAnchor((0.5, 1))
            lbl.setText(text)
            lbl.setPos(rect.center().x(), rect.top() - 2)
        lbl.setVisible(True)
