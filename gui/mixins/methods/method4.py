"""Миксин: секция «Метод измерений 4» — настройки GUI и элементы.

Наследует Method3GuiMixin целиком: таблицы диапазонов и результатов
сканирования, список носителей, привязки и загрузка — те же. Отличия:
конфиг METHOD4; строки таблицы звуков — по диапазонам
METHOD4['ranges_sounds'] (кортеж: начало, конец, значение, шаг);
первый столбец строки — «значение» из третьего элемента кортежа;
тон внутри строки перестраивается по точкам (начало → конец с шагом,
конечная частота включается всегда).

Требует от method3.py: settings_method (общая сборка секции) и
_m3_sections() (схемы своего метода).
"""

from gui.controls.methods.method_4 import (SECTION_M4_BOTTOM, SECTION_M4_MID,
                                           SECTION_M4_SND)
from gui.mixins.methods.method3 import Method3GuiMixin


class Method4GuiMixin(Method3GuiMixin):
    """Миксин: секция «Метод измерений 4» — GUI и элементы секции."""

    _NUM = 4          # номер метода
    _PREFIX = 'm4'    # префикс ключей виджетов секции

    def _mcfg_init(self) -> None:
        """Конфиг метода 4: строки-диапазоны, значения, точки тона.

        Каждая строка таблицы звуков — диапазон METHOD4
        ['ranges_sounds']: (начало, конец, значение, шаг). «Значение»
        — в первый столбец таблицы и в имена снимков; тон внутри
        строки перестраивается по точкам _m4_range_tones.
        Критерий (criteria) питает спинбокс секции, в файле результата
        не участвует.
        """
        from gui.mixins.methods.settings import METHOD4
        self._mcfg = METHOD4
        self._m4_rows = []
        for r in METHOD4.get('ranges_sounds', []):
            try:
                lo, hi, val, st = (float(r[0]), float(r[1]),
                                   float(r[2]), float(r[3]))
            except (TypeError, ValueError, IndexError):
                continue
            if st <= 0 or hi < lo:
                continue
            self._m4_rows.append({
                'label': val,             # столбец 0 и имя снимка
                'lo': lo, 'hi': hi,       # границы звукового диапазона, Гц
                'tones': self._m4_range_tones(lo, hi, st),
            })
        # Первый столбец таблицы звуков — «значения» кортежей
        self._m3_sounds = [row['label'] for row in self._m4_rows]
        self._m3_snd_dir = METHOD4.get('folder_name', '')
        self._delta_mode = 'span'

    @staticmethod
    def _m4_range_tones(lo: float, hi: float, st: float) -> list[float]:
        """Точки перестройки тона строки: lo, lo+st, …, hi (Гц).

        Конечная частота включается всегда: если шаг на неё не
        попадает, последний шаг прижимается к концу
        (100→1000 с шагом 300 → 100, 400, 700, 1000).
        """
        tones = []
        v = lo
        while True:
            tones.append(v)
            if v >= hi - 1e-9:
                break
            v += st
            if v > hi - 1e-9:
                v = hi
        return tones

    def _m3_sections(self) -> tuple:
        """Схемы секции метода 4."""
        return SECTION_M4_MID, SECTION_M4_BOTTOM, SECTION_M4_SND

    def _m3_snd_fmt(self, f_hz: float) -> str:
        """Текст первого столбца таблицы звуков: целые герцы."""
        return f'{f_hz:g}'

    def _m3_snd_table_h(self, rows: int | None = None) -> int:
        """Строк много: высота — на 7 строк, остальное — прокрутка."""
        return super()._m3_snd_table_h(7)

    def _m3_sounds_selection_changed(self) -> None:
        """Выделение строки таблицы звуков: значение — в tb_freq_sin
        (как в методе 3) и перерисовка областей «Линии» по строке."""
        super()._m3_sounds_selection_changed()
        self._m3_update_sin_regions()
