import threading

import numpy as np

try:
    import sounddevice as sd
except ImportError:
    sd = None   # jack-источник недоступен; внешний работает и без него


class SoundCardSine:
    """Непрерывный тональный синус с аудиовыхода (jack) компьютера.

    Замена внешнего НЧ-генератора: сигнал рендерится в коллбэке
    sounddevice, частота и амплитуда меняются на лету без щелчков —
    коллбэк читает параметры из защищённого состояния, фаза при смене
    частоты не сбрасывается.

    Амплитуда задаётся в вольтах пик-пик — единая семантика с
    Agilent33220A.set_amplitude. Пик синуса = Vpp/2; пересчёт в
    float-сэмплы идёт через FULL_SCALE_PEAK_V: сколько вольт пика даёт
    полный масштаб (1.0 float) конкретной карты и микшера ОС. Значение
    по умолчанию (1 В) — типичный линейный выход; для точной амплитуды
    константу калибруют вольтметром на конкретном железе.
    """

    SAMPLERATE = 48000
    CHANNELS = 1
    FULL_SCALE_PEAK_V = 1.0   # 1.0 float ≈ 1 В пика; калибруется по месту

    def __init__(self, device=None):
        """Подготовить источник.

        Args:
            device: имя или индекс устройства sounddevice; None —
                устройство по умолчанию системы.
        """
        self._device = device
        self._lock = threading.Lock()
        self._freq = 1000.0
        self._amp = 0.0          # пик, доли полного масштаба 0…1
        self._phase = 0.0
        self._stream = None

    def _callback(self, outdata, frames, _time, status) -> None:
        if status:
            print(f'[SOUND] {status}')
        with self._lock:
            freq, amp, phase = self._freq, self._amp, self._phase
            self._phase = (
                phase + 2.0 * np.pi * freq * frames / self.SAMPLERATE
            ) % (2.0 * np.pi)
        inc = 2.0 * np.pi * freq / self.SAMPLERATE
        outdata[:, 0] = amp * np.sin(phase + inc * np.arange(frames))

    def set_frequency(self, hz: float) -> None:
        """Задать частоту синуса (Гц); действует и во время звучания."""
        hz = min(max(float(hz), 1.0), self.SAMPLERATE / 2)
        with self._lock:
            self._freq = hz

    def set_amplitude_vpp(self, vpp: float) -> None:
        """Задать амплитуду в вольтах пик-пик (как у 33220A)."""
        peak = max(0.0, float(vpp)) / 2.0   # пик = Vpp/2
        with self._lock:
            self._amp = min(peak / self.FULL_SCALE_PEAK_V, 1.0)

    def start(self) -> None:
        """Запустить воспроизведение с уже заданными параметрами."""
        if sd is None:
            raise RuntimeError(
                'Модуль sounddevice не установлен (pip install sounddevice)')
        if self._stream is not None:
            return
        with self._lock:
            self._phase = 0.0
        self._stream = sd.OutputStream(
            samplerate=self.SAMPLERATE, channels=self.CHANNELS,
            dtype='float32', device=self._device, callback=self._callback)
        self._stream.start()

    def stop(self) -> None:
        """Остановить воспроизведение; параметры сохраняются."""
        if self._stream is None:
            return
        stream, self._stream = self._stream, None
        try:
            stream.stop()
            stream.close()
        except Exception as e:
            print(f'[SOUND] остановка: {e}')

    @property
    def is_playing(self) -> bool:
        return self._stream is not None
