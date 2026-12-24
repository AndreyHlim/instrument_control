"""История data-режима водопада: контейнер строк без графической части.

Владеет контроллер метода (3/4): у каждого своя история — сканы не
смешиваются, trim/clear/загрузка из файла действуют только на свою.
Виджет Waterfall рисует прикреплённую историю (set_history).

Буфер ленивый: аллоцируется при первом ensure — неиспользуемый метод
не тратит память (20000×1001×4 байта ≈ 80 МБ на одну историю).
"""

import numpy as np


class WaterfallHistory:
    """История накопленных трасс (data-режим водопада) одного метода."""

    DATA_MAX_ROWS = 20000    # предел истории, строк
    DATA_ROWS = 40           # высота окна данных (live — 500, у виджета)
    DATA_LEVEL_LIMIT = 1e20  # уровни выше — служебный мусор прибора → NaN

    def __init__(self) -> None:
        self.buf = None                 # (DATA_MAX_ROWS, cols), float32
        self.n = 0                      # строк в истории сейчас
        self.top = self.DATA_ROWS - 1   # верх окна данных (индекс строки)
        self.follow = True              # окно следует за свежими строками
        self.loaded = False             # история загружена из файла
        self.freqs: list = []       # номинал строки, МГц (None — live-перенос)
        self.franges: list = []         # края сетки строки (f0, f1), Гц
        self.carrs: list = []           # фактическая несущая строки, Гц

    # ------------------------------------------------------------------
    # Наполнение и жизнь истории
    # ------------------------------------------------------------------
    def ensure(self, cols: int) -> None:
        """Создать буфер или пересемплировать под новую ширину.

        Смена числа точек прибора — редкое событие: строки с данными
        растягиваются/сжимаются по колонкам, пустые остаются пустыми.
        """
        if self.buf is not None and self.buf.shape[1] == cols:
            return
        old, old_n = self.buf, self.n
        self.buf = np.full((self.DATA_MAX_ROWS, cols), np.nan,
                           dtype=np.float32)
        if old is not None and old_n:
            filled = old[:old_n]
            idx = np.linspace(0, filled.shape[1] - 1, cols)
            lo = np.clip(idx.astype(int), 0, filled.shape[1] - 1)
            hi = np.minimum(lo + 1, filled.shape[1] - 1)
            frac = (idx - lo).astype(np.float32)
            self.buf[:old_n] = (filled[:, lo] * (1.0 - frac)
                                + filled[:, hi] * frac)

    def append(self, levels, freq_mhz: float | None = None,
               freqs=None, carr_hz: float | None = None) -> None:
        """Добавить строку в историю.

        levels — уровни дБ; чистка мусора прибора и ресемплинг под
        ширину буфера — здесь. freq_mhz — номинал точки, МГц; freqs —
        сетка строки, Гц (края идут в franges); carr_hz — фактическая
        несущая, Гц. Инвариант: len(freqs) == len(franges) ==
        len(carrs) == n.
        """
        if self.buf is None:
            return   # ширины ещё нет — виджет вызовет ensure первым
        arr = np.asarray(levels, dtype=float)
        arr = np.where(np.isfinite(arr)
                       & (np.abs(arr) < self.DATA_LEVEL_LIMIT),
                       arr, np.nan)
        n = arr.size
        if n == 0:
            return
        cols = self.buf.shape[1]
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

        if self.n >= self.DATA_MAX_ROWS:
            # Предел истории: старейшая строка выбрасывается —
            # вместе с её частотой, сеткой и несущей
            self.buf[:-1] = self.buf[1:]
            self.buf[-1] = arr
            self.freqs.pop(0)
            self.franges.pop(0)
            self.carrs.pop(0)
        else:
            self.buf[self.n] = arr
            self.n += 1
        self.freqs.append(freq_mhz)
        self.carrs.append(carr_hz)
        self.franges.append(fr)

    def trim_from(self, freq_mhz: float) -> None:
        """Вырезать строки с частотой >= freq_mhz (перезапись таблицы).

        Строки live-переноса (частота None) сохраняются — к таблице
        они не привязаны. Окно сбрасывается на свежий край.
        """
        if self.loaded:
            return   # загруженная из файла история сканом не режется
        keep = [i for i, f in enumerate(self.freqs)
                if f is None or f < freq_mhz]
        if len(keep) == self.n:
            return
        if not keep:
            self.clear()
            return
        self.buf[:len(keep)] = self.buf[keep]
        self.buf[len(keep):self.n] = np.nan
        self.freqs = [self.freqs[i] for i in keep]
        self.franges = [self.franges[i] for i in keep]
        self.carrs = [self.carrs[i] for i in keep]
        self.n = len(keep)
        self.top = max(self.n - 1, self.DATA_ROWS - 1)
        self.follow = True

    def clear(self) -> None:
        """Очистить историю полностью (live-буфер виджета не затрагивается)."""
        self.n = 0
        self.top = self.DATA_ROWS - 1
        self.follow = True
        self.loaded = False
        self.freqs = []
        self.franges = []
        self.carrs = []
        if self.buf is not None:
            self.buf[:] = np.nan

    def empty(self) -> bool:
        """Истории нет ни накопленной, ни загруженной."""
        return self.n == 0 and not self.loaded

    # ------------------------------------------------------------------
    # JSON (формат файлов — прежний, без изменений)
    # ------------------------------------------------------------------
    def save_rows(self) -> list[dict] | None:
        """Строки истории в формате JSON-файла; None — сохранять нечего."""
        if self.n == 0 or self.buf is None:
            return None
        rows = []
        for i in range(self.n):
            fr = self.franges[i] if i < len(self.franges) else None
            rows.append({
                'freq_mhz': self.freqs[i],
                'f0_hz': fr[0] if fr is not None else None,
                'f1_hz': fr[1] if fr is not None else None,
                'carr_hz': (self.carrs[i] if i < len(self.carrs)
                            else None),
                'levels': [None if not np.isfinite(v)
                           else round(float(v), 2) for v in self.buf[i]],
            })
        return rows

    def load_rows(self, rows: list[dict]) -> None:
        """Залить историю списком строк файла (валидация — до вызова).

        rows — уже разобранные и отресемплированные под общий cols
        словари. Списки частот выравниваются под число строк.
        """
        if len(rows) > self.DATA_MAX_ROWS:
            cut = len(rows) - self.DATA_MAX_ROWS
            rows = rows[cut:]
        n = len(rows)
        cols = len(rows[0]['levels']) if rows else 1
        self.buf = np.full((self.DATA_MAX_ROWS, cols), np.nan,
                           dtype=np.float32)
        for i, r in enumerate(rows):
            arr = np.asarray([np.nan if v is None else float(v)
                              for v in r['levels']], dtype=float)
            self.buf[i] = arr.astype(np.float32)
        self.n = n
        self.freqs = [r.get('freq_mhz') for r in rows]
        self.franges = [((float(r['f0_hz']), float(r['f1_hz']))
                         if r.get('f0_hz') is not None
                         and r.get('f1_hz') is not None else None)
                        for r in rows]
        self.carrs = [r.get('carr_hz') for r in rows]
        self.loaded = all(f is None for f in self.freqs)
        self.top = max(n - 1, self.DATA_ROWS - 1)
        self.follow = True
