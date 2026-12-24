"""Миксин: секция «Метод измерений 4» — графики.

Наследует Method3ResultsMixin целиком: кривая ∆, кривая несущей,
линия и надпись выделенной строки, тики и шкалы — одинаковые (таблица
результатов сканирования у метода 4 та же, что у метода 3).

Области «Линии» (check_line_sin) — свои в обоих состояниях:
- во время прогона — области текущей строки автомата (snd_lo/snd_hi
  от несущей cf_hz, полуширина 2·RBW); стоят на месте весь цикл
  строки, переставляются _m4_row_start на новую строку;
- вне прогона — области выделенной строки таблицы звуков от центра
  окна, с той же полушириной 2·RBW; строка не выделена или RBW не
  определён — области скрыты.
"""

import pyqtgraph as pg
from PyQt6.QtCore import Qt

from gui.mixins.results.method3 import Method3ResultsMixin


class Method4ResultsMixin(Method3ResultsMixin):
    """Миксин: секция «Метод измерений 4» — графики."""

    _NUM = 4          # номер метода
    _PREFIX = 'm4'    # префикс ключей виджетов секции

    def _m3_update_sin_regions(self) -> None:
        """Полосы «Линии»: ветка прогона и ветка простоя метода 4.

        Обе ветки рисуют одинаковые по смыслу области — от центра окна
        на границы звукового диапазона с полушириной 2·RBW; различается
        только источник диапазона: в прогоне — текущая строка автомата,
        вне прогона — выделенная строка таблицы звуков.
        """
        if self._m3_seq is not None:
            super()._m3_update_sin_regions()
            return
        seq = self._m3_snd_seq
        if seq is not None and seq.get('snd_lo') is not None:
            # Прогон: области строки автомата
            if not self._msec().widgets['check_line_sin'].isChecked():
                for reg in self._m3_sin_regions:
                    reg.hide()
                return
            if not self._m3_sin_regions:
                self._m3_sin_regions_make()
            self._m4_show_bands(seq['snd_lo'], seq['snd_hi'])
            return
        # Вне прогона: области выделенной строки таблицы звуков
        if not self._msec().widgets['check_line_sin'].isChecked():
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        t = self._m3_sounds_table
        row = t.currentRow()
        if not 0 <= row < len(self._m4_rows):
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        if not self._m3_sin_regions:
            self._m3_sin_regions_make()
        r = self._m4_rows[row]
        self._m4_show_bands(r['lo'], r['hi'])

    def _m4_show_bands(self, lo: float, hi: float) -> None:
        """Показать две области диапазона [lo, hi] от центра окна.

        Левая: [Fнс − hi − 2·RBW, Fнс − lo + 2·RBW]; правая:
        [Fнс + lo − 2·RBW, Fнс + hi + 2·RBW]. Fнс — центр видимого
        окна; окно или RBW не определены — области скрыты.
        """
        cf_hz = None
        if self._current_x_min is not None \
                and self._current_x_max is not None:
            cf_hz = (self._current_x_min + self._current_x_max) / 2
        rbw_hz = getattr(self, '_rbw_hz', None)
        if cf_hz is None or rbw_hz is None:
            for reg in self._m3_sin_regions:
                reg.hide()
            return
        half = 2.0 * rbw_hz
        bands = ((cf_hz - hi - half, cf_hz - lo + half),
                 (cf_hz + lo - half, cf_hz + hi + half))
        for reg, (b_lo, b_hi) in zip(self._m3_sin_regions, bands):
            reg.setRegion((b_lo, b_hi))
            reg.show()

    def _m3_sin_regions_make(self) -> None:
        """Ленивое создание двух полос «Линии» на полотне.

        Локальная копия логики метода 3 (в базовом миксине создание
        осталось инлайном — вынесем в базу после релиза). Области —
        вертикальные, немобильные, зелёная заливка 60/255, без обводки;
        добавляются на plotWidget. До сборки графика не вызывается —
        единственный вызов из _m3_update_sin_regions.
        """
        brush = pg.mkBrush(0, 200, 0, 60)
        pen = pg.mkPen(style=Qt.PenStyle.NoPen)
        for _ in range(2):
            reg = pg.LinearRegionItem(
                orientation='vertical', movable=False,
                brush=brush, hoverBrush=brush,
                pen=pen, hoverPen=pen)
            self.plotWidget.addItem(reg)
            self._m3_sin_regions.append(reg)

    def results_refresh_m4(self) -> None:
        """Перестроить график результатов метода 4.

        Таблица результатов и вид графика общие с методом 3 —
        построитель общий, данные и полотно общие.
        """
        self.results_refresh_m3()
