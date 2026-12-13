import time

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QProgressBar

from instruments.mic_trigger import MicTrigger


class TrigMixin:
    """Миксин: секция «Акустический триггер».

    Владелец единственного MicTrigger программы: поток микрофона
    стартует при инициализации и слушает всегда. Индикатор уровня
    (полоса, как в Windows) и строка состояния обновляются таймером
    100 мс из last_db детектора — чтение float из аудиопотока
    безопасно. «Проверить»: трёхсекундное окно наблюдения — максимум
    уровня на частоте триггера и факт срабатывания детектора.

    Сигналы элементов связаны здесь вручную (карта scheme_signals
    для этой секции пока не заводится — элементов три).

    Автомат прогона метода 3 потребляет события через снапшот
    self._trig.events — см. method3 (следующий шаг).
    """

    def initialization_form_elements_trigger(self) -> None:
        """Ссылки, индикатор уровня, старт детектора, таймер."""
        w = self.sec_trig.widgets
        self.tb_trig_freq = w['tb_trig_freq']
        self.tb_trig_thr = w['tb_trig_thr']
        self.but_trig_check = w['but_trig_check']
        self.check_acoustic_trig = w['check_acoustic_trig']

        # Индикатор уровня + строка состояния в одном ряду: полоса и
        # метка живут в hbox, а он уже идёт как содержимое строки
        self.bar_trig_level = QProgressBar()
        self.bar_trig_level.setRange(0, 100)
        self.bar_trig_level.setTextVisible(False)
        self.bar_trig_level.setToolTip('Уровень бина триггерной частоты')
        self.lbl_trig_status = QLabel('Микрофон: …')
        trig_row = QHBoxLayout()
        trig_row.setContentsMargins(0, 0, 0, 0)
        trig_row.setSpacing(4)
        trig_row.addWidget(self.bar_trig_level, 2)   # полоса — 2/3 ширины
        trig_row.addWidget(self.lbl_trig_status, 1)  # статус — 1/3
        self.sec_trig.add_row_layout('Уровень', trig_row)

        self._trig = MicTrigger(freq_hz=self.tb_trig_freq.value(),
                                on_thr_dbfs=self.tb_trig_thr.value())
        try:
            self._trig.start()
        except Exception as e:
            # Триггер — факультативная функция: без микрофона программа
            # работает как раньше, честно напишем в статусе
            print(f'[TRIG] микрофон недоступен: {e}')

        self.but_trig_check.clicked.connect(self.on_trig_check)
        self.tb_trig_freq.valueChanged.connect(self.on_trig_freq_changed)
        self.tb_trig_thr.valueChanged.connect(self.on_trig_thr_changed)

        self._trig_check_deadline = None
        self._trig_check_max = -200.0
        self._tmr_trig = QTimer(self)
        self._tmr_trig.setInterval(100)
        self._tmr_trig.timeout.connect(self._trig_level_tick)
        self._tmr_trig.start()

    # --- Настройка детектора из секции ------------------------------------

    def on_trig_freq_changed(self, value: float) -> None:
        """Частота триггера — в детектор (множитель пересчитывается)."""
        self._trig.set_frequency(value)

    def on_trig_thr_changed(self, value: float) -> None:
        """Порог срабатывания; порог затихания — на 6 дБ ниже (штатно)."""
        self._trig.set_thresholds(value)

    # --- Индикация уровня ---------------------------------------------------

    def _trig_level_tick(self) -> None:
        """100 мс: уровень в полосу, состояние в строку, окно проверки."""
        db = self._trig.last_db
        if self._trig_check_deadline is not None:
            self._trig_check_max = max(self._trig_check_max, db)
            if time.monotonic() >= self._trig_check_deadline:
                self._trig_check_report()
                return
        if not self._trig.alive:
            self.bar_trig_level.setValue(0)
            self.lbl_trig_status.setText('микрофон: нет потока')
            return
        # Шкала полосы: −80…0 dBFS → 0…100
        self.bar_trig_level.setValue(max(0, min(100, int(
            round((db + 80.0) / 80.0 * 100.0)))))
        self.lbl_trig_status.setText(f'микрофон: ок · {db:.0f} dBFS')

    # --- Кнопка «Проверить» --------------------------------------------------

    def on_trig_check(self) -> None:
        """Трёхсекундное наблюдение: максимум уровня и факт триггера.

        Повторный клик во время проверки игнорируется. Сработавший
        во время проверки детектор не мешает: события вне прогона
        ни на что не влияют (автомат читает счётчик снапшотами).
        """
        if not self._trig.alive:
            QMessageBox.warning(
                self, 'Акустический триггер',
                'Поток микрофона не запущен.\n'
                'Проверьте устройство ввода по умолчанию в системе '
                'и перезапустите программу.')
            return
        if self._trig_check_deadline is not None:
            return   # проверка уже идёт
        self._trig_check_max = -200.0
        self._trig_check_events = self._trig.events
        self.but_trig_check.setEnabled(False)
        self._trig_check_deadline = time.monotonic() + 3.0

    def _trig_check_report(self) -> None:
        self._trig_check_deadline = None
        self.but_trig_check.setEnabled(True)
        mx = self._trig_check_max
        thr = self._trig.on_thr_dbfs
        fired = self._trig.events > self._trig_check_events
        if fired:
            txt = ('Тон слышен уверенно: триггер сработал.\n'
                   f'Уровень до {mx:.0f} dBFS при пороге {thr:.0f}.')
        elif mx >= thr:
            txt = ('Тон слышен громко, но короче 0,5 с — детектор не '
                   'сосчитал длительность.\nУдлините сигнал.')
        elif mx >= thr - 12:
            txt = (f'Тон слышен слабо ({mx:.0f} dBFS при пороге '
                   f'{thr:.0f}).\nПриблизьте источник или снизьте порог.')
        elif mx > -60:
            txt = (f'На частоте триггера мало энергии ({mx:.0f} dBFS).\n'
                   'Микрофон, похоже, жив — проверьте частоту источника.')
        else:
            txt = (f'Сигнала нет ({mx:.0f} dBFS).\nМикрофон молчит: '
                   'проверьте устройство ввода и включён ли источник.')
        QMessageBox.information(self, 'Акустический триггер', txt)
