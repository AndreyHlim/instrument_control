class AccProgress:
    """Ход накопления '<done>/<n>' в спинбоксе (QSpinBox/QDoubleSpinBox).

    Один экземпляр на метод измерений, создаётся при сборке секции.
    start() — на каждой частоте прогона, step() — на каждый полный
    кадр пакета, finish() — в любом выходе из прогона (финал, Стоп,
    таймаут): путь один, сброс префикса общий.
    """

    def __init__(self, spinbox) -> None:
        self._sb = spinbox
        self._n = 0
        self._done = 0

    def start(self, n: int) -> None:
        """Начать пакет на очередной частоте: '0/<n>'."""
        self._n = n
        self._done = 0
        self._reserve(n)
        self._show()

    def step(self) -> None:
        """Очередной полный кадр пакета: '1/<n>', '2/<n>', …

        Кадры сверх n (пограничные на стыке свипов или пришедшие после
        конца пакета до смены фазы) индикацию не наращивают: максимум
        показа — ровно 'n/n'.
        """
        if self._done >= self._n:
            return
        self._done += 1
        self._show()

    def finish(self) -> None:
        """Прогон окончен — снять префикс, в поле снова чистое n."""
        self._sb.setPrefix('')

    def _reserve(self, n: int) -> None:
        """Ширина поля — на самый широкий показ '<n>/<n>'.

        Minimum не даёт раскладке перетасовывать ширины при смене
        префикса: sizeHint с префиксом и без него теперь ниже минимума,
        и ряд держит распределение стабильным на каждом кадре.
        """
        sb = self._sb
        sb.setPrefix(f'{n}/')          # самый широкий вид: '<n>/<n>'
        hint = sb.sizeHint().width()
        sb.setPrefix('')
        sb.setMinimumWidth(max(sb.minimumWidth(), hint))

    def _show(self) -> None:
        self._sb.setPrefix(f'{self._done}/')
