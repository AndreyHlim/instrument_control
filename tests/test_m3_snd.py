"""Тесты автомата измерений по списку носителей (метод 3).

FakeTraceWorker эмулирует поведение прибора и воркера: кадры потоком
в Continuous, только по явным развёрткам в Single, попутный кадр
(снимок последней развёртки со старым окном) после каждой set_cf,
sweeps_done на каждый пакет. Спектр синтезируется: несущая и — при
«звучащем» тоне — пара боковых на отстройке частоты звука.

Ограничение заготовки: накопление буфера в fake не привязано к трассам
(в реале его ведёт фреймворк) — различие трасс 1/2 тут не проверяется,
проверяются уровни, порядок фаз и записи.
"""
import time

import numpy as np
import pytest
from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QComboBox, QListWidget, QMessageBox,
                             QPushButton, QTableWidget)

import gui.mixins.methods.method3_meas as m3m
from constants import TRACE_HOLD, TRACE_OFF, TRACE_ON
from gui.mixins.methods.method3_meas import Method3MeasMixin

# «Физика» имитатора анализатора
CARRIER_DBM = -20.0     # несущая
AM_DEPTH_DB = 40.0      # тон боковой ниже несущей
FLOOR_DBM = -95.0       # шумовой пол


# ------------------------------------------------------------------
# Fake-слой анализатора
# ------------------------------------------------------------------
class FakeState:
    """Кадр анализатора: та же структура, что у настоящего state.

    center воркер отдаёт в МГц (конвенция метода 2), freqs — в Гц.
    """

    def __init__(self, freqs, levels, center_hz, span_hz):
        self.freqs = freqs
        self.levels = levels
        self.center = center_hz / 1e6
        self.span = span_hz


class FakeCheckSin:
    """check_line_sin: лог setChecked — проверка владения полосами."""
    def __init__(self):
        self._checked = False
        self.log = []

    def isChecked(self):
        return self._checked

    def setChecked(self, on):
        self._checked = bool(on)
        self.log.append(bool(on))


class FakeSection:
    """Минимум sec_method_3: словарь widgets с чекбоксом полос.

    Настоящий widgets содержит десятки контролов — но из прогона
    _m3_snd_* секцию трогает только владение полосами (_m3_seq_lock_ui
    в тесте заглушен).
    """
    def __init__(self):
        self.widgets = {'check_line_sin': FakeCheckSin()}


class FakeTraceWorker(QObject):
    """Имитатор trace_worker: сигналы state_ready/sweeps_done,
    метод send_command — те же контракты, что у настоящего."""

    SWEEP_SEC = 0.02        # «время развёртки»
    CONT_MS = 50            # период потока кадров в Continuous

    state_ready = pyqtSignal(object)
    sweeps_done = pyqtSignal()

    def __init__(self):
        super().__init__()  # обязателен для QObject: без него
        # сигналы живут, а disconnect падает

        self.cf_hz = 100e6
        self.span_hz = 100e3
        self.rbw_hz = 1000.0
        self.sound_hz = None    # «звучащий» тон НЧ (None — выключен)
        self.silent = False     # True — кадры не шлём (тест watchdog)
        self.batch_freqs = None
        self.batch_avg = None
        self.rng = np.random.default_rng(42)
        self._cont = QTimer()
        self._cont.setInterval(self.CONT_MS)
        self._cont.timeout.connect(self._emit_frame)
        self._cont.start()

    # --- контракт GUI ---
    def send_command(self, cmd: str) -> None:
        if self.silent:
            return   # прибор «умер»: команд не слышим, кадров не шлём
        if cmd.startswith('set_cf:'):
            old = (self._grid(), self._levels(), self.cf_hz)
            self.cf_hz = float(cmd.split(':')[1])
            # Попутный кадр: снимок последней развёртки со старым окном
            # и заведомо чужим центром — как делает реальный прибор
            QTimer.singleShot(0, lambda: self.state_ready.emit(
                FakeState(old[0], old[1], old[2] - 10e6, self.span_hz)))
        elif cmd.startswith('set_span:'):
            self.span_hz = float(cmd.split(':')[1])
        elif cmd.startswith('sweep_mode:single'):
            self._cont.stop()
        elif cmd.startswith('sweep_mode:cont'):
            self._cont.start()
        elif cmd.startswith('sweep_batch:'):
            n = int(cmd.split(':')[1])
            frames = []
            for k in range(n):
                QTimer.singleShot(
                    int((k + 1) * self.SWEEP_SEC * 1000),
                    lambda: frames.append(self._levels())
                    or self.state_ready.emit(FakeState(
                        self._grid(), frames[-1], self.cf_hz,
                        self.span_hz)))
            QTimer.singleShot(
                int(n * self.SWEEP_SEC * 1000) + 50,
                lambda: self._batch_done(self._grid(), frames))

    # --- синтез спектра ---
    def _grid(self) -> np.ndarray:
        n = 801
        return np.linspace(self.cf_hz - self.span_hz / 2,
                           self.cf_hz + self.span_hz / 2, n)

    def _levels(self) -> np.ndarray:
        bf = self._grid()
        lv = np.full_like(bf, FLOOR_DBM)
        near = np.abs(bf - self.cf_hz) <= 1.0   # ровно бин несущей
        lv[near] = CARRIER_DBM
        if self.sound_hz is not None:
            for sign in (-1.0, 1.0):
                fc = self.cf_hz + sign * self.sound_hz
                sel = np.abs(bf - fc) <= self.rbw_hz
                lv[sel] = (CARRIER_DBM - AM_DEPTH_DB
                           + self.rng.uniform(-1.0, 1.0, int(sel.sum())))
        return lv

    def _emit_frame(self) -> None:
        if self.silent:
            return
        self.state_ready.emit(FakeState(self._grid(), self._levels(),
                                        self.cf_hz, self.span_hz))

    def _batch_done(self, bf, frames) -> None:
        if frames:
            self.batch_freqs = bf
            self.batch_avg = np.mean(np.vstack(frames), axis=0)
        self.sweeps_done.emit()
        # Полный кадр после пакета — как у реального воркера:
        # read-фаза ждёт его как триггер чтения буфера
        QTimer.singleShot(30, lambda: self.state_ready.emit(
            FakeState(self._grid(), self._levels(),
                      self.cf_hz, self.span_hz)))

    def stop(self) -> None:
        self._cont.stop()


# ------------------------------------------------------------------
# Хост-окно: заглушки всего, кроме тестируемого миксина
# ------------------------------------------------------------------
class FakeSpin:
    """tb_freq_sin без диапазона (диапазон в тесте не проверяем)."""
    def __init__(self, value=1000.0):
        self._v = float(value)

    def value(self):
        return self._v

    def setValue(self, v):
        self._v = float(v)


class FakeCheck:
    def __init__(self):
        self._c = False

    def isChecked(self):
        return self._c

    def setChecked(self, on):
        self._c = bool(on)


class FakePlot:
    def setMouseEnabled(self, *a, **k):
        pass


class FakeAccProg:
    def __init__(self):
        self.started = False
        self.steps = 0

    def start(self, n):
        self.started = True
        self.steps = 0

    def step(self):
        self.steps += 1

    def finish(self):
        self.started = False


class Host(QObject, Method3MeasMixin):
    """Минимальное «окно» под контракт миксина прогона.

    QObject — потому что миксин создаёт watchdog как QTimer(self):
    у настоящего окна self — QObject, и таймер должен переживать так же.
    """

    def __init__(self):
        super().__init__()   # QObject.__init__ — обязателен
        self._m3_seq = None
        self._m3_snd_seq = None
        self._m3_suppress = False
        self._m3_active_carrier = None
        self._m3_carriers = []
        self._m3_sounds = []
        self._m3_carrier_data = {}
        self._rbw_hz = 1000.0
        self._rfgen = object()
        self._rfgen_out_on = True
        self._singen_playing = False
        self._trace_worker = FakeTraceWorker()
        self.cmd_log = []
        self.rfgen_log = []
        self.singen_log = []
        # Контролы: настоящие Qt — их поведение совпадает с окном
        self._m3_sounds_list = QListWidget()
        self._m3_sounds_table = QTableWidget(len(self._m3_sounds), 3)
        self._m3_snd_btn_play = QPushButton()
        self._m3_snd_btn_open = QPushButton()
        self._m3_snd_btn_save = QPushButton()
        self._m3_snd_btn_clear = QPushButton()
        self.but_sound_on = QPushButton()
        self.tb_freq_sin = FakeSpin()
        self.label_span = '100.000 kHz'
        self.plotWidget = FakePlot()
        self.radio_single = FakeCheck()
        self.radio_count = FakeCheck()
        self.combo_trace_acc = QComboBox()
        self.combo_trace_acc.addItem('Clear Write')
        self.trc_1_on = QComboBox()
        self.trc_2_on = QComboBox()
        self.trc_1_acc = QComboBox()
        self.trc_2_acc = QComboBox()
        self.sec_method_3 = FakeSection()
        for cb in (self.trc_1_on, self.trc_2_on):
            cb.addItems([TRACE_ON, TRACE_HOLD, TRACE_OFF])
        self._m3_acc_prog = FakeAccProg()
        self._traces = {t: {'kind': None, 'curve': None, 'arr': None}
                        for t in (1, 2)}

    # --- заглушки фреймворка ---
    def _send_cmd(self, cmd):
        self.cmd_log.append(cmd)
        self._trace_worker.send_command(cmd)   # fake = прибор: шлём ему

    def on_rfgen_freq_changed(self, hz):
        self.rfgen_log.append(hz)

    def on_singen_output_changed(self, on):
        self._singen_playing = bool(on)
        # fake-анализатор должен знать, звучит ли тон — как реальный:
        # боковые полосы появляются только при включённом выходе
        self._trace_worker.sound_hz = (
            self.tb_freq_sin.value() if on else None)
        self.singen_log.append((bool(on), self.tb_freq_sin.value()))

    def _results_expand(self):
        """В GUI раскрывает секцию результатов; тесту раскрывать нечего."""
        pass

    def _set_checked(self, w, on):
        w.setChecked(on)

    def _update_sweep_init(self):
        pass

    def _m3_seq_lock_ui(self, locked):
        pass

    def _set_analyzer_controls_enabled(self, on):
        pass

    def _ensure_unpaused(self):
        pass

    def _m3_sweeptime_sec(self):
        return 0.05

    def _acc_clear(self, t):
        pass

    def _acc_entries(self):
        return self._traces

    def _update_acc_legend(self):
        pass

    def _m3_clean_levels(self, arr):
        return np.asarray(arr, dtype=float)

    def _m3_center_confirmed(self, state, cf_hz):
        c = getattr(state, 'center', None)
        if c is None:
            return True
        freqs = getattr(state, 'freqs', None)
        span = abs(freqs[-1] - freqs[0]) if freqs is not None \
            and len(freqs) else 0
        tol = max(1.0, span * 1e-4)
        return abs(c * 1e6 - cf_hz) <= tol

    def _trace_data_for_peak(self, t):
        w = self._trace_worker
        if getattr(w, 'batch_avg', None) is None:
            return None, None
        return w.batch_freqs, w.batch_avg.copy()

    def _freq_text_to_hz(self, text):
        txt = str(text).strip().replace(',', '.')
        for suf, mult in (('GHz', 1e9), ('MHz', 1e6),
                          ('kHz', 1e3), ('Hz', 1.0)):
            if txt.endswith(suf):
                return float(txt[:-len(suf)]) * mult
        return float(txt)

    def _m1_fmt_mhz(self, f):
        return f'{f:g}'

    def _m3_parse_cell(self, item):
        try:
            return float(item.text().replace(',', '.'))
        except (AttributeError, ValueError):
            return None


# ------------------------------------------------------------------
# Фикстуры
# ------------------------------------------------------------------
@pytest.fixture(scope='session')
def app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def host(app, monkeypatch):
    """Окно-заглушка с быстрыми выдержками и перехваченными диалогами."""
    monkeypatch.setattr(m3m, '_M3_SND_CF_WAIT_MS', 50)
    monkeypatch.setattr(m3m, '_M3_SND_AUD_WAIT_MS', 10)
    monkeypatch.setattr(m3m, '_M3_SND_AUD_ON_WAIT_MS', 30)
    monkeypatch.setattr(QMessageBox, 'question',
                        staticmethod(
                            lambda *a, **k: QMessageBox.StandardButton.Yes))
    messages = []
    monkeypatch.setattr(QMessageBox, 'warning',
                        staticmethod(
                            lambda *a: messages.append(str(a[2]))
                            or QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(QMessageBox, 'information',
                        staticmethod(
                            lambda *a: messages.append(str(a[2]))
                            or QMessageBox.StandardButton.Ok))

    h = Host()
    h._m3_carriers = [100.0, 200.0]           # МГц
    h._m3_sounds = [1000.0, 2000.0, 5000.0]   # Гц
    h._m3_carrier_data = {
        f: [[None, None] for _ in h._m3_sounds] for f in h._m3_carriers}
    for f in h._m3_carriers:
        h._m3_sounds_list.addItem(f'{f:g}')
        w = h._m3_sounds_list.item(h._m3_sounds_list.count() - 1)
        w.setData(Qt.ItemDataRole.UserRole, f)
        w.setData(Qt.ItemDataRole.UserRole + 1, f)
        h._messages = messages
    yield h
    if h._m3_snd_seq is not None:
        h._m3_snd_finish(done=False)
    h._trace_worker.stop()


def wait_until(cond, app, timeout_s=20.0):
    """Крутить event loop до условия (без pytest-qt)."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


# ------------------------------------------------------------------
# Юнит-тесты математики ядра
# ------------------------------------------------------------------
def _unit_host(app):
    h = Host()
    h._m3_sounds = [10e3]
    h.tb_freq_sin.setValue(10e3)
    return h


def test_core_value_off_picks_side(app):
    h = _unit_host(app)
    cf, fs, rbw = 100e6, 10e3, 1e3
    bf = np.linspace(cf - 50e3, cf + 50e3, 1001)
    lv = np.full_like(bf, FLOOR_DBM)
    lv[np.abs(bf - (cf + fs)) <= rbw] = -20.0
    lv[np.abs(bf - (cf - fs)) <= rbw] = -40.0
    seq = {'cf_hz': cf, 'rbw_hz': rbw, 'bf': bf, 'side': None}
    v = h._m3_snd_core_value(lv, 'off', seq)
    assert seq['side'] == 1.0
    assert abs(v - (-20.0)) < 1.0
    v_on = h._m3_snd_core_value(lv, 'on', seq)
    assert abs(v_on - (-20.0)) < 1.0


def test_core_value_nan_side_skipped(app):
    h = _unit_host(app)
    cf, fs, rbw = 100e6, 10e3, 1e3
    bf = np.linspace(cf - 50e3, cf + 50e3, 1001)
    lv = np.full_like(bf, FLOOR_DBM)
    lv[np.abs(bf - (cf - fs)) <= rbw] = -40.0
    lv[np.abs(bf - (cf + fs)) <= rbw] = np.nan
    seq = {'cf_hz': cf, 'rbw_hz': rbw, 'bf': bf, 'side': None}
    assert h._m3_snd_core_value(lv, 'off', seq) == -40.0
    assert seq['side'] == -1.0


def test_core_value_no_bands(app):
    h = _unit_host(app)
    bf = np.linspace(0.0, 100.0, 11)     # сетка вне полос
    lv = np.full_like(bf, FLOOR_DBM)
    seq = {'cf_hz': 100e6, 'rbw_hz': 1e3, 'bf': bf, 'side': None}
    assert h._m3_snd_core_value(lv, 'off', seq) != h._m3_snd_core_value(
        lv, 'off', seq)   # NaN всегда не равен NaN — обе стороны пусты


# ------------------------------------------------------------------
# Интеграционный тест полного прогона
# ------------------------------------------------------------------
def test_full_run_two_carriers(app, host):
    h = host
    h._m3_snd_play_clicked()
    assert wait_until(lambda: h._m3_snd_seq is None, app, timeout_s=30), \
        'Прогон не завершился за 30 с — см. фазу seq перед падением'

    # Предупреждений нет (watchdog молчал, перестройки прошли)
    assert h._messages == [], h._messages

    # Значения: столбец 2 (вкл) — тон −60 дБм, столбец 3 (выкл) — пол
    for carrier in h._m3_carriers:
        for row in h._m3_carrier_data[carrier]:
            v_on, v_off = row
            assert v_on is not None and abs(v_on - (CARRIER_DBM
                                                    - AM_DEPTH_DB)) < 2, \
                f'{carrier}: вкл {v_on}'
            assert v_off is not None and abs(v_off - FLOOR_DBM) < 2, \
                f'{carrier}: выкл {v_off}'

    # Порядок: для каждого звука сначала off (False), затем on (True)
    log = h.singen_log
    for f in h._m3_sounds:
        idx = [i for i, (on, fr) in enumerate(log)
               if fr == f and on is False and i + 1 < len(log)
               and log[i + 1] == (True, f)]
        assert idx, f'Нет пары выкл→вкл для {f} Гц'

    # Звук после прогона выключен, частота НЧ восстановлена
    assert log[-1][0] is False

    # Прибор восстановлен: Continuous и исходный спан
    assert 'sweep_mode:cont' in h.cmd_log
    assert any(cmd == 'set_span:100000' for cmd in h.cmd_log)


def test_sin_regions_owned_by_run(app, host):
    """Прогон включает полосы «Линии» на старте и возвращает исходное
    состояние чекбокса на финише (регресс бага «полосы не включаются
    при старте измерений»)."""
    h = host
    chk = h.sec_method_3.widgets['check_line_sin']
    chk.setChecked(False)          # исходно полосы скрыты — как у бага
    chk.log.clear()
    h._m3_snd_play_clicked()
    assert wait_until(lambda: h._m3_snd_seq is None, app, timeout_s=30), \
        'Прогон не завершился за 30 с'
    assert chk.log == [True, False], chk.log
    assert not chk.isChecked()


def test_watchdog_stops_run(app, host, monkeypatch):
    h = host
    monkeypatch.setattr(m3m, '_M3_SND_STALL_MS', 200)
    h._m3_sweeptime_sec = lambda: None   # чтобы max() взял патч константы
    h._trace_worker.silent = True
    h._m3_snd_play_clicked()
    assert wait_until(lambda: h._m3_snd_seq is None, app, timeout_s=10), \
        'Watchdog не остановил прогон без кадров'
    assert any('перестал передавать кадры' in m for m in h._messages), \
        h._messages
