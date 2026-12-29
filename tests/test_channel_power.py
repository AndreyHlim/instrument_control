"""Юнит-тесты мощности в канале (MarkersMixin._channel_power_dbm).

Тестируется копия алгоритма — формула изолирована от Qt. Контракт
функции: (levels, freqs, center_hz, width_hz) -> дБм | None.
"""
import numpy as np
import pytest


def channel_power_dbm(levels, freqs, center_hz, width_hz):
    """Точная копия алгоритма из MarkersMixin._channel_power_dbm."""
    if freqs is None or levels is None or len(freqs) != len(levels):
        return None
    if len(freqs) < 2 or width_hz <= 0:
        return None
    fa = np.asarray(freqs, dtype=float)
    la = np.asarray(levels, dtype=float)
    if fa[0] > fa[-1]:
        fa, la = fa[::-1], la[::-1]
    df = fa[1] - fa[0]
    if df <= 0:
        return None
    lo = center_hz - width_hz / 2.0
    hi = center_hz + width_hz / 2.0
    w = np.minimum(fa + df / 2.0, hi) - np.maximum(fa - df / 2.0, lo)
    mask = w > 0.0
    if not mask.any():
        return None
    if np.isnan(la[mask]).any():
        return None
    covered = float(w[mask].sum())
    if covered < width_hz - df:
        return None
    ch_mw = float(np.sum(10.0 ** (la[mask] / 10.0) * w[mask])) / df
    if ch_mw <= 0:
        return None
    return 10.0 * np.log10(ch_mw)


GRID = np.arange(0.0, 1.0e6 + 1.0, 1.0e3)     # 0…1 МГц, шаг 1 кГц
CENTER, W = 500e3, 100e3                      # канал 100 кГц в центре


def test_cw_tone_width_independent():
    """CW-тон внутри канала: полная мощность не зависит от ширины."""
    tone = np.full(len(GRID), -100.0)
    tone[500] = -10.0
    t1 = channel_power_dbm(tone, GRID, CENTER, W)
    t2 = channel_power_dbm(tone, GRID, CENTER, 2 * W)
    assert t1 == pytest.approx(-10.0, abs=0.05)   # пол шума вносит ~-80
    assert t2 == pytest.approx(t1, abs=0.1)


def test_noise_grows_with_width():
    """Плоский шум: расширение канала в 2 раза — ровно +3 дБ;
    уровень канала = уровень бина + 10·lg(W/df)."""
    noise = np.full(len(GRID), -90.0)
    p1 = channel_power_dbm(noise, GRID, CENTER, W)
    assert p1 == pytest.approx(-90.0 + 10 * np.log10(W / 1e3), abs=0.01)
    p2 = channel_power_dbm(noise, GRID, CENTER, 2 * W)
    assert p2 - p1 == pytest.approx(10 * np.log10(2.0), abs=0.01)


def test_cw_tone_half_on_edge():
    """Тон на границе канала: половина бина в канале — минус 3 дБ."""
    tone = np.full(len(GRID), -100.0)
    tone[450] = -10.0            # бин на краю канала 450…550 кГц
    got = channel_power_dbm(tone, GRID, CENTER, W)
    assert got == pytest.approx(-13.01, abs=0.1)


def test_channel_outside_data_none():
    """Канал вне сетки данных — None."""
    lv = np.full(len(GRID), -90.0)
    assert channel_power_dbm(lv, GRID, 5.0e6, W) is None


def test_nan_in_channel_none_outside_ok():
    """NaN внутри канала — None; NaN вне канала измерению не мешает."""
    lv = np.full(len(GRID), -90.0)
    assert channel_power_dbm(lv, GRID, CENTER, W) == pytest.approx(-70.0)
    lv[520] = np.nan
    assert channel_power_dbm(lv, GRID, CENTER, W) is None
    lv2 = np.full(len(GRID), -90.0)
    lv2[100] = np.nan          # вне канала
    assert channel_power_dbm(lv2, GRID, CENTER, W) == pytest.approx(-70.0)


def test_descending_grid_same_result():
    """Сетка по убыванию частот даёт тот же результат."""
    lv = np.full(len(GRID), -90.0)
    assert channel_power_dbm(lv, GRID[::-1], CENTER, W) \
        == pytest.approx(channel_power_dbm(lv, GRID, CENTER, W))


def test_degenerate_inputs_none():
    """Нулевая ширина, одиночная точка, несовпадение длин — None."""
    lv = np.full(len(GRID), -90.0)
    assert channel_power_dbm(lv, GRID, CENTER, 0.0) is None
    assert channel_power_dbm([-90.0], [500e3], 500e3, W) is None
    assert channel_power_dbm(lv[:-1], GRID, CENTER, W) is None


def test_maxhold_ge_aver():
    """Свойство трасс: интеграл мощности по max-hold не меньше, чем
    по aver (канал по шуму: пик каждого бина ≥ среднего каждого бина)."""
    rng = np.random.default_rng(42)
    aver = np.zeros(len(GRID))
    maxhold = np.full(len(GRID), -1e9)
    for _ in range(16):
        r = -90.0 + rng.normal(0.0, 2.0, len(GRID))
        aver += r / 16.0
        maxhold = np.maximum(maxhold, r)
    pa = channel_power_dbm(aver, GRID, CENTER, W)
    pm = channel_power_dbm(maxhold, GRID, CENTER, W)
    assert pm >= pa
