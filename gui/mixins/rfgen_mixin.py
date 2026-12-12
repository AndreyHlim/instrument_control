import serial.tools.list_ports
from PyQt6.QtWidgets import QMessageBox

from instruments.sg8 import SG8


class RfGenMixin:
    """Миксин: секция «Управление генератором ВЧ».

    Прибор — SG8 по COM-порту (pyserial). Частота и уровень отправляются
    прибору сразу при подтверждении значения, выход — по кнопке Вкл
    (она же применяет текущие частоту/уровень при старте — как у
    генератора НЧ). До подключения контролы заблокированы.

    Предполагается, что у окна есть self.sec_rfgen и строка подключения
    в self.sec_instr (combo_port_rfgen, combo_baud_rfgen, but_rfgen_conn).
    """

    def initialization_form_elements_rfgen(self) -> None:
        """Короткие ссылки, стартовое состояние, список COM-портов."""
        w = self.sec_rfgen.widgets
        self.rf_freq = w['rf_freq']
        self.rf_level = w['rf_level']
        self.but_rfgen_out = w['but_rfgen_out']

        self.combo_port_rfgen = self.sec_instr.widgets['combo_port_rfgen']
        self.combo_baud_rfgen = self.sec_instr.widgets['combo_baud_rfgen']
        self.but_rfgen_conn = self.sec_instr.widgets['but_rfgen_conn']
        self.btn_com_refresh = self.sec_instr.widgets['btn_com_refresh']
        self.btn_com_refresh.setToolTip('Обновить список COM-портов')
        self.btn_com_refresh.clicked.connect(self._refresh_com_ports)

        self._rfgen: SG8 | None = None
        self._rfgen_out_on = False

        self.rf_freq.setEnabled(False)
        self.rf_level.setEnabled(False)
        self.but_rfgen_out.setEnabled(False)
        self._refresh_com_ports()

    def _refresh_com_ports(self) -> None:
        """Перечитать COM-порты системы, сохраняя прежний выбор.

        Список обновляется при каждом отключении: порты появляются
        и исчезают (перетыкание USB), застой неверен.
        """
        ports = [p.device for p in serial.tools.list_ports.comports()]
        combo = self.combo_port_rfgen
        current = combo.currentText().strip()
        combo.blockSignals(True)
        combo.clear()
        if ports:
            combo.addItems(ports)
            if current in ports:
                combo.setCurrentText(current)
        else:
            combo.addItem('—')
        combo.blockSignals(False)

    def _set_rfgen_conn_state(self, connected: bool) -> None:
        if connected:
            self.but_rfgen_conn.setText(' Отключиться ')
            self.combo_port_rfgen.setEnabled(False)
            self.combo_baud_rfgen.setEnabled(False)
            self.btn_com_refresh.setEnabled(False)
            self.rf_freq.setEnabled(True)
            self.rf_level.setEnabled(True)
            self.but_rfgen_out.setEnabled(True)
        else:
            self.but_rfgen_conn.setText('Подключиться')
            self.combo_port_rfgen.setEnabled(True)
            self.combo_baud_rfgen.setEnabled(True)
            self.btn_com_refresh.setEnabled(True)
            self.rf_freq.setEnabled(False)
            self.rf_level.setEnabled(False)
            self.but_rfgen_out.setEnabled(False)
            self.but_rfgen_out.setChecked(False)
            self._rfgen_out_on = False

    def on_rfgen_connect(self) -> None:
        """Кнопка подключения генератора ВЧ (переключатель).

        При отключении выход гасится до закрытия порта: иначе прибор
        останется излучать после ухода программы.
        """
        if self._rfgen is not None:
            if self._rfgen_out_on:
                try:
                    self._rfgen.output(False)
                except Exception as e:
                    print(f'[RFGEN] выключение выхода: {e}')
            self._rfgen.close()
            self._rfgen = None
            self._set_rfgen_conn_state(False)
            self._refresh_com_ports()
            return

        port = self.combo_port_rfgen.currentText().strip()
        if not port or port == '—':
            QMessageBox.information(
                self, 'Генератор ВЧ',
                'COM-порты не найдены либо не выбраны.')
            return
        try:
            baud = int(self.combo_baud_rfgen.currentText().strip())
        except ValueError:
            baud = 115200
        try:
            self._rfgen = SG8(port, baud)
        except Exception as e:
            QMessageBox.critical(
                self, 'Ошибка',
                f'Не удалось открыть порт {port} ({baud} бод):\n{e}')
            self._rfgen = None
            return
        # Живая проверка прибора: порт может открыться и на чужом
        # устройстве (USB-переходник, другой прибор); *IDN? — единственный
        # запрос, блокирующий GUI. Нет ответа — подключение отменяется:
        # «что-то неизвестное» не должно жить под видом генератора
        idn = self._rfgen.idn()
        if not idn:
            self._rfgen.close()
            self._rfgen = None
            QMessageBox.critical(
                self, 'Генератор ВЧ',
                f'Порт {port} ({baud} бод) открыт, но прибор не ответил '
                'на запрос *IDN?.\nЭто не генератор SG8 — проверьте '
                'выбранный COM-порт.')
            return
        self._set_rfgen_conn_state(True)
        self.sec_rfgen._toggle(True)

    def on_rfgen_freq_changed(self, hz: float) -> None:
        """Подтверждённая частота: кламп в 10 МГц…8 ГГц и команда."""
        clamped = max(SG8.FREQ_MIN_HZ, min(SG8.FREQ_MAX_HZ, hz))
        self.rf_freq.setText(self._format_freq(clamped))
        if self._rfgen is None:
            return
        try:
            self._rfgen.set_freq_hz(clamped)
        except Exception as e:
            print(f'[RFGEN] частота: {e}')

    def on_rfgen_level_changed(self, value: float) -> None:
        """Смена уровня: спинбокс уже держит диапазон -8…22 дБм."""
        if self._rfgen is None:
            return
        try:
            self._rfgen.set_power(value)
        except Exception as e:
            print(f'[RFGEN] уровень: {e}')

    def on_rfgen_output_changed(self, checked: bool) -> None:
        """Вкл/выкл RF-выхода (нажимная кнопка).

        При старте применяются текущие частота и уровень: значения,
        введённые до подключения, не должны потеряться.
        """
        if self._rfgen is None:
            return
        if checked:
            hz = self._freq_text_to_hz(self.rf_freq)
            if hz is None or hz < SG8.FREQ_MIN_HZ:
                self.but_rfgen_out.setChecked(False)
                QMessageBox.warning(self, 'Генератор ВЧ',
                                    'Частота не задана или вне диапазона.')
                return
            try:
                self._rfgen.set_freq_hz(hz)
                self._rfgen.set_power(self.rf_level.value())
                self._rfgen.output(True)
            except Exception as e:
                print(f'[RFGEN] старт: {e}')
                self.but_rfgen_out.setChecked(False)
                QMessageBox.warning(
                    self, 'Генератор ВЧ',
                    'Не удалось включить выход (см. консоль).')
                return
        else:
            try:
                self._rfgen.output(False)
            except Exception as e:
                print(f'[RFGEN] стоп: {e}')
        self._rfgen_out_on = checked
