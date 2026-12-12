from PyQt6.QtWidgets import QMessageBox

from instruments.agilent_33220a import Agilent33220A
from instruments.sound_card_sine import SoundCardSine


class SingenMixin:
    """Миксин: секция «Управление генератором НЧ».

    Два источника сигнала: аудиоразъём компьютера (jack, SoundCardSine)
    и внешний Agilent 33220A по IP. Источник выбирается радиокнопками;
    «внешний» недоступен, пока генератор не подключён кнопкой
    but_singen_conn. Частота и напряжение маршрутизируются активному
    источнику, форма сигнала — только внешнему (jack даёт чистые
    синусы). but_sound_on общий.

    Переключение источника заблокировано на всё время звучания
    (обе радиокнопки гасятся включением but_sound_on).

    Команды внешнему генератору идут напрямую из GUI-потока: write-only
    SCPI-записи коротки, worker-поток генератору не нужен (в отличие
    от непрерывного опроса анализатора).

    Предполагается, что у окна есть:
    - self.sec_singen (PanelsMixin.settings_left_panel);
    - self.sec_instr — tb_ip_singen, but_singen_conn, but_singen_web;
    - self.open_analyzer_web (ConnectionMixin).

    Сигналы элементов секции подключаются в SignalsMixin по карте
    instruments.scheme_signals.singen.callbacks_map_singen; здесь
    вручную связаны только кнопки секции подключения.
    """

    def initialization_form_elements_singen(self) -> None:
        """Короткие ссылки и стартовое состояние секции.

        Вызывается из MainWindow после initialization_form_elements_fsva.
        Стартовый источник — jack: работает без всяких подключений.
        """
        w = self.sec_singen.widgets
        self.radio_src_jack = w['radio_src_jack']
        self.radio_src_ext = w['radio_src_ext']
        self.tb_freq_sin = w['tb_freq_sin']
        if getattr(self, '_m3_sin_wire_pending', False):
            self._m3_sin_wire_pending = False
            self.tb_freq_sin.valueChanged.connect(
                self._m3_update_sin_regions)
        self.tb_lvl_sound = w['tb_lvl_sound']
        self.combo_form_sound = w['combo_form_sound']
        self.but_sound_on = w['but_sound_on']

        self.tb_ip_singen = self.sec_instr.widgets['tb_ip_singen']
        self.but_singen_conn = self.sec_instr.widgets['but_singen_conn']
        self.but_singen_web = self.sec_instr.widgets['but_singen_web']

        self._singen: Agilent33220A | None = None
        self._jack = SoundCardSine()
        self._singen_src = 'jack'      # 'jack' | 'ext'
        self._singen_playing = False   # звучание активного источника

        self.radio_src_ext.setEnabled(False)   # нет подключения
        self._apply_singen_src_limits()

    # --- Подключение внешнего генератора ---------------------------------

    def on_singen_connect(self) -> None:
        """Кнопка подключения генератора (переключатель).

        Подключение: создать Agilent33220A и разблокировать «внешний
        IP генератор». Отключение: если звучал внешний сигнал —
        остановить его (штатный путь on_singen_output_changed(False)),
        закрыть прибор и вернуть источник на jack: Вкл не должен висеть
        на мёртвом приборе.
        """
        ip = self.tb_ip_singen.text().strip()
        if not ip:
            return
        if self._singen is not None:
            if self._singen_playing and self._singen_src == 'ext':
                # clicked не эмитится программным setChecked — глушим
                # сигнал и снимаем блокировку радио явным вызовом
                self.but_sound_on.setChecked(False)   # визуальный откат
                self.on_singen_output_changed(False)  # стоп + разблокировка
            try:
                self._singen.close()
            except Exception as e:
                print(f'[SINGEN] ошибка закрытия: {e}')
            self._singen = None
            # включение триггерит on_singen_src_changed
            self.radio_src_jack.setChecked(True)
            self.radio_src_ext.setEnabled(False)
            self.but_singen_conn.setText('Подключиться')
            self.tb_ip_singen.setEnabled(True)
            return
        try:
            self._singen = Agilent33220A(ip)
        except Exception as e:
            QMessageBox.critical(
                self, 'Ошибка',
                f'Не удалось подключиться к генератору по адресу {ip}\n{e}')
            return
        self.but_singen_conn.setText(' Отключиться ')
        self.tb_ip_singen.setEnabled(False)
        if not self._singen_playing:
            self.radio_src_ext.setEnabled(True)
            # Успех подключения: раскрыть секцию генератора НЧ и сразу
            # выбрать внешний источник. setChecked(True) снимет jack —
            # toggled(False) от radio_src_jack вызовет
            # on_singen_src_changed(False): _singen_src='ext' и лимиты
            # (4 В, форма) применятся штатным путём, вручную их дёргать
            # не нужно
            self.sec_singen._toggle(True)
            self.radio_src_ext.setChecked(True)

    # --- Выбор источника --------------------------------------------------

    def on_singen_src_changed(self, checked: bool) -> None:
        """Переключение источника.

        Подключена только radio_src_jack (конвенция connect_callbacks
        для радиогрупп): checked=True — jack, False — внешний. Источник
        выводится из самого флага, опрашивать кнопки не нужно.
        Пока звучит сигнал, обе радиокнопки заблокированы
        (on_singen_output_changed) — смены источника на лету нет.
        """
        self._singen_src = 'jack' if checked else 'ext'
        self._apply_singen_src_limits()

    def _apply_singen_src_limits(self) -> None:
        """Ограничения активного источника: максимум напряжения и форма.

        Jack: максимум 1 В (полный масштаб линейного выхода), форма
        недоступна. Внешний: до 4 В (Vpp), форма доступна. Понижение
        максимума применяется спинбоксом само — QDoubleSpinBox
        прижимает текущее значение к новому максимуму.
        """
        if self._singen_src == 'jack':
            self.tb_lvl_sound.setMaximum(1.0)
            self.combo_form_sound.setEnabled(False)
        else:
            self.tb_lvl_sound.setMaximum(4.0)
            self.combo_form_sound.setEnabled(True)

    # --- Маршрутизация значений в активный источник -----------------------

    def on_singen_freq_changed(self, value: float) -> None:
        """Смена частоты: активному источнику, но только пока звучит.

        При выключенном сигнале значения просто ждут включения —
        дёргать прибор и звуковую карту нечего.
        """
        if not self._singen_playing:
            return
        if self._singen_src == 'jack':
            self._jack.set_frequency(value)
            return
        try:
            self._singen.set_frequency(value)
        except Exception as e:
            print(f'[SINGEN] частота: {e}')

    def on_singen_lvl_changed(self, value: float) -> None:
        """Смена напряжения: активному источнику, пока звучит."""
        if not self._singen_playing:
            return
        if self._singen_src == 'jack':
            self._jack.set_amplitude_vpp(value)
            return
        try:
            self._singen.set_amplitude(value)
        except Exception as e:
            print(f'[SINGEN] амплитуда: {e}')

    def on_singen_form_changed(self, text: str) -> None:
        """Форма сигнала: только внешний источник.

        При звучании применяется на лету; при выключенном сигнале
        запоминать не нужно — старт применит текущее значение
        комбобокса.
        """
        if self._singen_src != 'ext' or self._singen is None:
            return
        if self._singen_playing:
            try:
                self._singen.set_function(text)
            except Exception as e:
                print(f'[SINGEN] форма: {e}')

    # --- Общий старт/стоп сигнала -----------------------------------------

    def on_singen_output_changed(self, checked: bool) -> None:
        """Вкл/выкл сигнала — нажимная кнопка обоих источников.

        clicked срабатывает только от пользователя: программные
        setChecked не эмитят его. Все программные вызовы — явные:
        стоп при отключении генератора (on_singen_connect). Откат при
        неудачном старте происходит здесь же.
        """
        started = self._singen_start_src() if checked else True
        self._singen_playing = checked and started
        if checked and not started:
            self.but_sound_on.setChecked(False)
            QMessageBox.warning(
                self, 'Генератор НЧ',
                'Не удалось запустить источник сигнала (см. консоль).')
        if not self._singen_playing:
            self._singen_stop_src()
        self.radio_src_jack.setEnabled(not self._singen_playing)
        self.radio_src_ext.setEnabled(
            not self._singen_playing and self._singen is not None)

    def _singen_start_src(self) -> bool:
        """Старт сигнала на активном источнике; False — старт не удался."""
        freq = self.tb_freq_sin.value()
        vpp = self.tb_lvl_sound.value()
        if self._singen_src == 'jack':
            try:
                self._jack.set_frequency(freq)
                self._jack.set_amplitude_vpp(vpp)
                self._jack.start()
            except Exception as e:
                print(f'[SOUND] старт: {e}')
                return False
            return True
        try:
            self._singen.set_frequency(freq)
            self._singen.set_amplitude(vpp)
            self._singen.set_function(self.combo_form_sound.currentText())
            self._singen.output_on()
        except Exception as e:
            print(f'[SINGEN] старт: {e}')
            return False
        return True

    def _singen_stop_src(self) -> None:
        """Стоп сигнала активного источника."""
        if self._singen_src == 'jack':
            self._jack.stop()
            return
        if self._singen is not None:
            try:
                self._singen.output_off()
            except Exception as e:
                print(f'[SINGEN] стоп: {e}')
