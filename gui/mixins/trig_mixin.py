import time

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                             QPushButton, QSizePolicy)

from function import resource_path
from gui.styles import Style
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
        self._trig_cal = None          # смещение: SPL = dBFS + смещение
        self.but_trig_cal = w['but_trig_cal']
        self.but_trig_cal.clicked.connect(self.on_trig_calibrate)

        # Индикатор уровня: строка «Уровень» — кнопка обновления рядом
        # с заголовком и полоса; строка состояния — отдельным рядом ниже
        self.bar_trig_level = QProgressBar()
        self.bar_trig_level.setRange(0, 100)
        self.bar_trig_level.setTextVisible(False)
        self.bar_trig_level.setToolTip('Уровень бина триггерной частоты')
        self.bar_trig_level.setStyleSheet(Style.MIC_LVL_BAR)
        self.lbl_trig_status = QLabel('Микрофон: …')
        # Метка не должна раздувать панель под длинное имя устройства:
        # ширину берёт из раскладки, длинный текст переносится,
        # минимальная ширина — нулевая
        self.lbl_trig_status.setWordWrap(True)
        self.lbl_trig_status.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_trig_status.setMinimumWidth(0)
        self.but_trig_fire = QPushButton('Trigger')
        self.but_trig_fire.setStyleSheet(Style.H_20)
        self.but_trig_fire.setToolTip(
            'Принудительно сообщить автомату прогона, что сигнал '
            'триггера получен — эквивалент акустического сигнала')
        self.but_trig_fire.clicked.connect(self.on_trig_fire)
        self.but_trig_refresh = QPushButton()
        self.but_trig_refresh.setIcon(
            QIcon(resource_path('gui/icons/refresh.png')))
        self.but_trig_refresh.setToolTip(
            'Перезапустить поток микрофона — например, '
            'если устройство подключено после старта программы')
        self.but_trig_refresh.clicked.connect(self.on_trig_refresh)
        self.but_trig_refresh.setStyleSheet(Style.BUT_SQUARE)
        trig_row = QHBoxLayout()
        trig_row.setContentsMargins(0, 0, 0, 0)
        trig_row.setSpacing(2)
        trig_row.addWidget(self.bar_trig_level, 1)   # полоса тянется
        trig_row.addWidget(self.but_trig_fire)
        trig_row.addWidget(self.but_trig_refresh)
        self.sec_trig.add_row_layout('Уровень', trig_row)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(4)
        status_row.addWidget(self.lbl_trig_status, 1)
        self.sec_trig.add_row_layout('', status_row)

        self._trig = MicTrigger(freq_hz=self.tb_trig_freq.value(),
                                on_thr_dbfs=self.tb_trig_thr.value())
        try:
            self._trig.start()
        except Exception as e:
            # Триггер — факультативная функция: без микрофона программа
            # работает как раньше, честно напишем в статусе
            print(f'[TRIG] микрофон недоступен: {e}')
            self.lbl_trig_status.setText(f'микрофон: нет потока ({e})')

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
        """Порог из спинбокса (единицы отображения) — в dBFS детектора."""
        if self._trig_cal is not None:
            value -= self._trig_cal   # SPL → dBFS
        self._trig.set_thresholds(value)

    # --- Единицы: dBFS → SPL после калибровки ------------------------------

    def _trig_db_display(self, db: float) -> tuple[float, str]:
        """Показание в единицах отображения: (значение, подпись единиц).

        Без калибровки — dBFS как есть; с калибровкой — SPL.
        """
        if self._trig_cal is None:
            return db, 'dBFS'
        return db + self._trig_cal, 'дБ SPL'

    # --- Индикация уровня ---------------------------------------------------

    def _trig_level_tick(self) -> None:
        """100 мс: уровень в полосу, состояние в строку, окно проверки."""
        db = self._trig.last_db
        ctrl = getattr(self, '_m3', None)
        seq = getattr(ctrl, '_m3_snd_seq', None) \
            if ctrl is not None else None
        if seq is not None and getattr(ctrl, '_m3_snd_trig', False):
            if seq['phase'] in ('sweep_off', 'sweep_on'):
                state = 'накопление' if seq.get('trig_on') else 'жду сигнал'
                self.lbl_trig_status.setText(f'микрофон: {state}')
            else:
                self.lbl_trig_status.setText('микрофон: подготовка')
        if self._trig_check_deadline is not None:
            self._trig_check_max = max(self._trig_check_max, db)
            if getattr(self, '_trig_cal_mode', False):
                self._trig_check_sum += db
                self._trig_check_n += 1
            if time.monotonic() >= self._trig_check_deadline:
                self._trig_check_report()
                return
        if not self._trig.alive:
            self.bar_trig_level.setValue(0)
            self.lbl_trig_status.setText('микрофон: нет потока')
            return
        disp, unit = self._trig_db_display(db)
        # Шкала полосы: −80…+14 dBFS → 0…100 (окно видно и в SPL)
        self.bar_trig_level.setValue(max(0, min(100, int(
            round((db + 80.0) / 94.0 * 100.0)))))
        name = self._trig_short_name(getattr(self._trig, 'device_name', ''))
        self.lbl_trig_status.setText(
            f'микрофон: ок ({name}). {disp:.0f} {unit}')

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

    # --- Кнопка «Калибровка» -----------------------------------------------

    def on_trig_calibrate(self) -> None:
        """Трёхсекундное усреднение уровня бина → смещение в SPL.

        Работает на текущей триггерной частоте: смещение честно только
        для неё. Повторная калибровка перезаписывает смещение — так
        же правится ошибка. Порог пересобирается: спинбокс остался в
        прежних единицах, а детектору нужен dBFS с новым смещением.
        """
        if not self._trig.alive:
            QMessageBox.warning(
                self, 'Акустический триггер',
                'Поток микрофона не запущен — калибровка невозможна.')
            return
        if self._trig_check_deadline is not None:
            return
        self._trig_cal_mode = True   # окно «Проверить» работает на нас
        self._trig_check_max = -200.0
        self._trig_check_sum = 0.0
        self._trig_check_n = 0
        self.but_trig_cal.setEnabled(False)
        self._trig_check_deadline = time.monotonic() + 3.0

    def on_trig_refresh(self) -> None:
        """Перезапустить поток микрофона: устройство подключено после старта.

        Работает с тем же экземпляром MicTrigger — счётчики событий
        сохраняются, ссылки на детектор (прогон метода 3) остаются
        действительными. Частота и пороги в объекте уже установлены —
        обновление их не трогает. Перед стартом пересканируются
        устройства PortAudio. При неудаче старта ошибка остаётся
        в статусе секции до следующей попытки.
        """
        self._trig.stop()
        self._trig.device_name = ''
        self._trig_error = None
        try:
            MicTrigger.rescan()
        except Exception as e:
            print(f'[TRIG] пересканирование устройств не удалось: {e}')
        try:
            self._trig.start()
        except Exception as e:
            print(f'[TRIG] микрофон недоступен: {e}')
            self._trig_error = str(e)

    def _trig_check_report(self) -> None:
        self._trig_check_deadline = None
        self.but_trig_check.setEnabled(True)
        if getattr(self, '_trig_cal_mode', False):
            self._trig_cal_mode = False
            self.but_trig_cal.setEnabled(True)
            n = max(1, self._trig_check_n)
            mean = self._trig_check_sum / n
            self._trig_cal = 94.0 - mean
            self.on_trig_thr_changed(self.tb_trig_thr.value())
            QMessageBox.information(
                self, 'Акустический триггер',
                f'Калибровка выполнена: средний уровень {mean:.1f} dBFS\n'
                f'принят за 94 дБ SPL.\n'
                f'Смещение: {self._trig_cal:+.1f} дБ.\n\n'
                'Показания секции теперь в дБ SPL (на этой частоте).\n'
                'Если сменится усиление микрофона (ползунок Windows) —\n'
                'перекалибруйте.')
            return
        mx = self._trig_check_max
        disp, unit = self._trig_db_display(mx)
        thr_disp, _ = self._trig_db_display(self._trig.on_thr_dbfs)
        fired = self._trig.events > self._trig_check_events
        if fired:
            txt = (f'Тон слышен уверенно: триггер сработал.\n'
                   f'Уровень до {disp:.0f} {unit} при пороге '
                   f'{thr_disp:.0f}.')
        elif mx >= self._trig.on_thr_dbfs:
            txt = ('Тон слышен громко, но короче 0,5 с — детектор не '
                   'сосчитал длительность.\nУдлините сигнал.')
        elif mx >= self._trig.on_thr_dbfs - 12:
            txt = (f'Тон слышен слабо ({disp:.0f} {unit} при пороге '
                   f'{thr_disp:.0f}).\nПриблизьте источник или снизьте '
                   'порог.')
        elif mx > -60:
            txt = (f'На частоте триггера мало энергии ({disp:.0f} '
                   f'{unit}).\nМикрофон, похоже, жив — проверьте '
                   'частоту источника.')
        else:
            txt = (f'Сигнала нет ({disp:.0f} {unit}).\nМикрофон молчит: '
                   'проверьте устройство ввода и включён ли источник.')
        QMessageBox.information(self, 'Акустический триггер', txt)

    @staticmethod
    def _trig_short_name(name: str) -> str:
        """Короткое имя устройства для статуса: до скобки или порезано."""
        base = name.split(' (', 1)[0]
        return base if len(base) <= 28 else base[:27] + '…'

    def on_trig_fire(self) -> None:
        """«Trigger»: программная подача сигнала триггера.

        Тот же путь, что у реального акустического сигнала: событие
        проходит фильтр фаз — вне триггер-режима
        и вне фаз накопления (подготовка, центровка) сигнал игнорируется,
        в фазе накопления делает ровно то, что сделал бы звук: стартует
        накопление или завершает текущую фазу. Вне прогона нажать можно,
        но прогоню это просто проглотит.
        """
        ctrl = getattr(self, '_m3', None)
        seq = getattr(ctrl, '_m3_snd_seq', None) \
            if ctrl is not None else None
        if seq is None:
            print('[TRIG] Trigger: прогон не запущен — сигнал не нужен')
            return
        phase = seq.get('phase')
        if phase in ('sweep_off', 'sweep_on'):
            print(f'[TRIG] Trigger: программный сигнал в фазе {phase}')
        else:
            print(f'[TRIG] Trigger: фаза {phase} — сигнал проигнорирован')
        self._m3._m3_snd_on_trigger()
