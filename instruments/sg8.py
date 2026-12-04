class SG8:
    """Генератор ВЧ сигналов по COM-порту (pyserial, SCPI).

    Write-only команды (FREQ, POW, OUTPut) — короткие записи, идут
    из GUI-потока; единственный запрос (*IDN?) — только при
    подключении, до старта UI.
    """

    FREQ_MIN_HZ = 10e6
    FREQ_MAX_HZ = 8e9

    def __init__(
        self, port: str, baudrate: int = 115200, timeout: float = 1.0
    ):
        import serial
        self.ser = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=timeout,
        )

    def send(self, cmd: str) -> None:
        self.ser.write((cmd + '\n').encode('ascii'))

    def query(self, cmd: str) -> str:
        """Запрос-ответ; '' — прибор не ответил (сбой или медленный порт)."""
        self.ser.reset_input_buffer()
        self.send(cmd)
        return self.ser.readline().decode('ascii', errors='ignore').strip()

    def idn(self) -> str:
        return self.query('*IDN?')

    def set_freq_hz(self, hz: float) -> None:
        """Частота в Гц без суффикса — прибор понимает голое число как Гц."""
        self.send(f'FREQ {hz:.0f}')

    def set_power(self, dbm: float) -> None:
        self.send(f'POW {dbm:g}dBm')

    def output(self, on: bool) -> None:
        self.send('OUTPut:STATe ' + ('ON' if on else 'OFF'))

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception as e:
            print(f'[RFGEN] ошибка закрытия порта: {e}')
