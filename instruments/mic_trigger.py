import math
import time
from collections import deque

import numpy as np
import sounddevice as sd
from PyQt6.QtCore import QObject, pyqtSignal


class MicTrigger(QObject):
    """Акустический триггер внешнего сигнала: постоянный слушатель микрофона.

    Детектирует тон заданной частоты длительностью не менее min_duration_s.
    Два независимых фильтра:

      Длительность — счётчик подряд идущих блоков с амплитудой бина
      ≥ on_thr_dbfs; набрал n_on (~0.5 с) — длительность набрана.

      Частота — когерентность бинов. Для тона ровно на freq_hz бин
      каждого блока — одно и то же комплексное число, их сумма по окну
      coh_window_s растёт как m·A; для тона со сдвигом фаза бинов
      проворачивается и сумма гасится. Отношение R = |сумма| / сумма
      модулей ≈ 1 — «свой» тон, R мал — чужой (или шум). При
      coh_window_s = 0.12 с (6 блоков) лепесток окна ≈ ±5 Гц:
      порог coherence 0.4 пропускает ≈ ±5 Гц, всё дальше — отбраковка
      (счётчик rejected).

    Автомат: idle — копится длительность; при run ≥ n_on и R ≥ coherence —
    триггер, переход в fired. fired — замок до затихания: n_quiet блоков
    подряд ниже off_thr_dbfs — возврат в idle (гистерезис порогов и
    замок переживают реверберацию: один звук — один триггер).

    Пороги — dBFS (0 — цифровой максимум). Сигнал trigger_fired уходит
    в GUI-поток через очередь Qt: callback живёт в потоке PortAudio.
    """

    trigger_fired = pyqtSignal()
    LOOPBACK_HINTS = ('stereo mix', 'loopback', 'sound mapper')

    def __init__(self, freq_hz: float = 3333.0,
                 min_duration_s: float = 0.5,
                 samplerate: int = 48000, blocksize: int = 1024,
                 on_thr_dbfs: float = -40.0, off_thr_dbfs: float = -46.0,
                 quiet_s: float = 0.15,
                 coherence: float = 0.4, coh_window_s: float = 0.12,
                 device=None, parent=None):
        super().__init__(parent)
        self.freq_hz = freq_hz
        self.samplerate = samplerate
        self.blocksize = blocksize
        self.on_thr_dbfs = on_thr_dbfs
        self.off_thr_dbfs = off_thr_dbfs
        self._coherence = coherence
        self._device = device     # индекс устройства ввода или None
        self.device_name = ''     # имя устройства — для статуса в GUI

        # Блоков на длительность (~0.5 с) и на затихание (~0.15 с)
        self._n_on = max(1, round(min_duration_s * samplerate / blocksize))
        self._n_quiet = max(1, round(quiet_s * samplerate / blocksize))
        # Окно когерентности: короткое, задаёт полосу по частоте
        self._n_coh = max(1, round(coh_window_s * samplerate / blocksize))

        # Поворачивающий множитель бина: exp(2j·π·f/FS·n)
        n = np.arange(blocksize)
        self._w = np.exp(2j * np.pi * (freq_hz / samplerate) * n)

        self._state = 'idle'      # 'idle' | 'fired'
        self._run = 0             # счётчик блоков выше порога (длительность)
        self._quiet = 0           # счётчик тихих блоков в 'fired'
        self._coh_hist = deque(maxlen=self._n_coh)   # бины окна когерентности

        self.events = 0           # срабатывания (тесты, UI)
        self.rejected = 0         # прогоны достаточной длины, но чужой частоты
        self.last_db = -200.0     # уровень бина последнего блока, dBFS
        self._stream = None

    # --- Жизненный цикл ---------------------------------------------------

    @staticmethod
    def input_devices() -> list[tuple[int, str]]:
        """Устройства ввода системы: список (индекс, имя)."""
        out = []
        for i, info in enumerate(sd.query_devices()):
            if int(info.get('max_input_channels', 0)) > 0:
                out.append((i, str(info['name'])))
        return out

    @staticmethod
    def rescan() -> None:
        """Перечитать устройства: PortAudio кэширует список на момент
        инициализации, подключённое после старта устройство в него
        само не попадает. Терминация и повторная инициализация
        заставляют пересканировать шину."""
        sd._terminate()
        sd._initialize()

    def start(self) -> None:
        """Начать слушать. Повторный вызов безвреден.

        Устройство — явное (self._device) либо ввод по умолчанию.
        Перед открытием проверяем, что устройство — настоящий вход
        (max_input_channels > 0); имя с признаком стереомикса/loopback
        печатаем предупреждением в консоль — уровни от выхода системы
        выглядят как живой микрофон и вводят в заблуждение.
        """
        if self._stream is not None:
            return
        dev = self._device
        if dev is None:
            # Ввод по умолчанию; при отсутствии — первое настоящее
            # устройство ввода (подключение микрофона после старта
            # не всегда меняет устройство по умолчанию)
            try:
                dev = sd.query_devices(kind='input')['index']
            except Exception:
                devices = self.input_devices()
                if not devices:
                    raise RuntimeError(
                        'в системе нет ни одного устройства ввода: '
                        'подключите микрофон и нажмите «Обновить»')
                dev = devices[0][0]
                print(f'[MICTRG] ввод по умолчанию не задан — '
                      f'использую первое устройство: '
                      f'«{devices[0][1]}» (#{dev})')
        info = sd.query_devices(int(dev))
        if int(info.get('max_input_channels', 0)) <= 0:
            raise RuntimeError(
                f'«{info["name"]}» не является устройством ввода')
        self.device_name = str(info['name'])
        if any(h in self.device_name.lower() for h in self.LOOPBACK_HINTS):
            print(f'[MICTRG] предупреждение: устройство ввода — '
                  f'«{self.device_name}». Это микс ВЫХОДА системы, '
                  'не микрофон: уровни будут от того, что играет выход.')
        self._stream = sd.InputStream(
            device=int(dev),
            samplerate=self.samplerate, blocksize=self.blocksize,
            channels=1, dtype='float32', callback=self._on_audio)
        self._stream.start()

    def stop(self) -> None:
        """Перестать слушать; повторный вызов безвреден."""
        if self._stream is None:
            return
        try:
            self._stream.stop()
            self._stream.close()
        finally:
            self._stream = None

    @property
    def alive(self) -> bool:
        """Поток микрофона запущен и слушает."""
        return self._stream is not None

    def set_frequency(self, freq_hz: float) -> None:
        """Сменить целевую частоту детектора на лету.

        Поворачивающий множитель пересчитывается, накопления
        (счётчик длительности и окно когерентности) сбрасываются —
        они относятся к прежней частоте.
        """
        self.freq_hz = float(freq_hz)
        n = np.arange(self.blocksize)
        self._w = np.exp(2j * np.pi * (self.freq_hz / self.samplerate) * n)
        self._run = 0
        self._quiet = 0
        self._coh_hist.clear()

    def set_thresholds(self, on_dbfs: float,
                       off_dbfs: float | None = None) -> None:
        """Пороги срабатывания; off по умолчанию — на 6 дБ ниже on."""
        self.on_thr_dbfs = on_dbfs
        self.off_thr_dbfs = (on_dbfs - 6.0) if off_dbfs is None else off_dbfs

    # --- Аудио-поток --------------------------------------------------------

    def _on_audio(self, indata, frames, tinfo, status) -> None:
        if status:
            print(f'[MICTRG] статус потока: {status}')
        try:
            block = indata[:, 0]
            x = complex(np.dot(self._w, block))
            amp = 2.0 * abs(x) / self.blocksize
            self.last_db = 20.0 * math.log10(amp) if amp > 0 else -200.0
            self._coh_hist.append(x)
            self._advance(x, self.last_db)
        except Exception as e:
            print(f'[MICTRG] ошибка обработчика: {e}')

    def _advance(self, x: complex, db: float) -> None:
        """Шаг автомата на одном блоке (см. докстринг класса)."""
        if self._state == 'fired':
            if db < self.off_thr_dbfs:
                self._quiet += 1
                if self._quiet >= self._n_quiet:
                    self._state = 'idle'
                    self._run = 0
            else:
                self._quiet = 0
            return
        # idle
        if db < self.on_thr_dbfs:
            self._run = 0
            return
        self._run += 1
        if self._run < self._n_on:
            return
        # Длительность набрана: проверка когерентности по частоте
        mags = sum(abs(v) for v in self._coh_hist)
        if mags <= 0:
            return
        ratio = abs(sum(self._coh_hist)) / mags
        if ratio < self._coherence:
            self.rejected += 1   # уровень есть, частота чужая — не триггер
            return
        self._run = 0
        self._quiet = 0
        self._state = 'fired'
        self.events += 1
        self.trigger_fired.emit()


def _selftest() -> None:
    """Прогон без GUI: пищать 3333 Гц в микрофон, смотреть консоль."""
    t = MicTrigger()
    last_ev, last_rej = t.events, t.rejected
    t.start()
    print(f'Слушаю {t.freq_hz:g} Гц (полоса ≈ ±5 Гц), '
          f'порог {t.on_thr_dbfs:g} dBFS. Ctrl+C — выход.')
    try:
        while True:
            time.sleep(0.2)
            if t.events != last_ev or t.rejected != last_rej:
                print(f'{time.strftime("%X")} — триггеров {t.events}, '
                      f'отбраковано по частоте {t.rejected} '
                      f'(уровень блока {t.last_db:.0f} dBFS)')
                last_ev, last_rej = t.events, t.rejected
    except KeyboardInterrupt:
        t.stop()


if __name__ == '__main__':
    _selftest()
