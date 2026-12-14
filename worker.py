import time

from PyQt6.QtCore import QObject, pyqtSignal

from dataclass import DeviceState
from instruments.fsva import RS_FSVA3013, Dim


class TraceWorker(QObject):
    """Рабочий поток: непрерывный опрос анализатора и выполнение команд.

    Живёт в собственном QThread (см. ConnectionMixin._start_trace_thread),
    циклически читает трассу, опрашивает параметры прибора по расписанию
    и выполняет команды из очереди. Результаты отдаёт сигналом
    state_ready, ошибки — error_occurred.

    Signals:
        state_ready(object): DeviceState с текущими данными трассы и
            значениями параметров. Эмитится полным кадром (после чтения
            трассы) либо быстрым кадром (quick_state — только параметры,
            затронутые командами пользователя).
        error_occurred(str): текст исключения из цикла run(); после
            ошибки делается пауза 1 с и цикл продолжается.
    """

    state_ready = pyqtSignal(object)
    error_occurred = pyqtSignal(str)
    sweeps_done = pyqtSignal()      # пакет sweep_batch исполнен

    def __init__(self, analyzer: RS_FSVA3013):
        """Подготовить воркер к запуску.

        Args:
            analyzer: уже созданный и подключённый объект анализатора
                (RS_FSVA3013). Владение ресурсом VISA остаётся за
                вызывающей стороной: воркер не закрывает соединение.

        Note:
            Реальный запуск — метод run(), вызываемый сигналом
            QThread.started после moveToThread.
        """
        super().__init__()
        self._analyzer = analyzer
        self._running = False
        self._commands: list[str] = []
        self._first_run = True

        # Как часто опрашивать каждый параметр (в итерациях цикла)
        self._poll_intervals = {
            'rbw_type': 50,     # каждые 50 кадров
            'rbw': 10,
            'vbw': 10,
            'rbw_auto': 30,
            'vbw_auto': 30,
            'span': 10,
            'center': 1,
            'freq_start': 10,
            'freq_stop': 10,
            'reflevel': 10,
            'amp_unit': 10,
            'atten': 20,
            'atten_auto': 50,
            'range': 50,
            'preamp': 50,
            'transducer': 100,
            'cfstep': 50,
            'det': 50,
            'trace_acc': 50,
            'sweep': 50,
            'sweep_count': 50,
            'sweeptime': 50,
            'sweeptime_auto': 50,
            'status_errors': 2,
        }
        self._counters = {k: 0 for k in self._poll_intervals}
        self._cmd_to_param = {
            'rbw_type_set': 'rbw_type', 'rbw_up': 'rbw', 'rbw_down': 'rbw',
            'vbw_up': 'vbw', 'vbw_down': 'vbw',
            'set_vbw': 'vbw',
            'vbw_auto_set': 'vbw_auto',
            'rbw_auto_set': 'rbw_auto',
            'span_up': ('span', 'freq_start', 'freq_stop'),
            'span_down': ('span', 'freq_start', 'freq_stop'),
            'cf_up': ('center', 'freq_start', 'freq_stop'),
            'cf_down': ('center', 'freq_start', 'freq_stop'),
            'reflvl_up': 'reflevel', 'reflvl_down': 'reflevel',
            'set_reflvl': 'reflevel',
            'amp_unit': 'amp_unit', 'transducer': 'transducer',
            'atten_up': ('atten', 'atten_auto'),
            'atten_down': ('atten', 'atten_auto'),
            'set_atten': ('atten', 'atten_auto'),
            'atten_auto_set': 'atten_auto',
            'ref_range_up': 'range', 'ref_range_down': 'range',
            'set_ref_range': 'range',
            'preamp': 'preamp', 'cfstep_set': 'cfstep',
            'set_cf': ('center', 'freq_start', 'freq_stop'),
            'set_span': ('span', 'freq_start', 'freq_stop'),
            'set_freq_start': ('freq_start', 'center', 'span'),
            'set_freq_stop': ('freq_stop', 'center', 'span'),
            'det_set': 'det', 'trace_acc_set': 'trace_acc',
            'sweep_count_set': 'sweep_count',
            'sweep_mode': 'sweep',
            'sweeptime_up': 'sweeptime',
            'sweeptime_down': 'sweeptime',
            'sweeptime_auto_on': 'sweeptime_auto',
            'set_rbw': 'rbw',
        }

    def run(self):
        """Основной цикл опроса прибора (выполняется в QThread).

        На каждой итерации:
        1. Выполняет все накопившиеся команды из очереди и формирует
           множество затронутых параметров.
        2. Для затронутых параметров делает немедленный опрос
           (quick_state) и эмитит его — интерфейс отреагирует на
           действия пользователя без ожидания полного кадра.
        3. Читает трассу (уровни и частоты), вычисляет максимум.
        4. Опрашивает параметры по расписанию _poll_intervals; на
           первой итерации — все сразу (счётчики предзаполняются).
        5. Эмитит полный DeviceState.

        Ошибки отдельных опросов не прерывают кадр: имя параметра и
        текст исключения печатаются в консоль. Ошибки на уровне трассы
        или выполнения команд эмитятся через error_occurred, после чего
        цикл делает паузу 1 с (первый запуск сбрасывается, чтобы в
        следующем кадре опросить все параметры заново).

        Note:
            Завершение — только через stop(): цикл крутится, пока
            self._running. Ожидание ответов прибора может задержать
            фактический выход из метода после stop().
        """
        self._running = True
        while self._running:
            try:
                affected_params = set()
                while self._commands:
                    cmd = self._commands.pop(0)
                    try:
                        self._execute_command(cmd)
                        base_cmd = cmd.split(':')[0]
                        param = self._cmd_to_param.get(base_cmd)
                        if param:
                            affected_params.update(
                                (param,) if isinstance(param, str) else param)
                    except Exception as e:
                        print(f'[WORKER] команда {cmd}: {e}')

                if affected_params:
                    quick_state = DeviceState()
                    for param in affected_params:
                        try:
                            self._poll_param(quick_state, param)
                            self._counters[param] = 0
                        except Exception as e:
                            print(f"[WORKER] quick poll {param}: {e}")
                    self.state_ready.emit(quick_state)

                state = DeviceState()
                state.levels = self._analyzer.get_trace_data_lvl(1)
                state.freqs = self._analyzer.get_trace_data_freq(1, dim=Dim.Hz)
                if state.levels:
                    state.marker_level = float(max(state.levels))

                failed = []
                for param in self._poll_intervals:
                    if self._first_run:
                        self._counters[param] = self._poll_intervals[param]
                    self._counters[param] += 1
                    if self._counters[param] >= self._poll_intervals[param]:
                        self._counters[param] = 0
                        try:
                            self._poll_param(state, param)
                        except Exception as e:
                            failed.append(f'{param}: {e}')

                self._first_run = False
                self.state_ready.emit(state)

                if failed:
                    print('[WORKER] Не опрошены:', '; '.join(failed))

            except Exception as e:
                self._first_run = True
                self.error_occurred.emit(str(e))
                time.sleep(1)  # не крутим цикл вхолостую

    def _poll_param(self, state: DeviceState, param: str):
        """Опросить один параметр прибора и записать его в состояние.

        Args:
            state: снимок DeviceState, в который пишется результат;
                при исключении поле останется None — кадр не пострадает.
            param: имя параметра из _poll_intervals, например 'rbw',
                'reflevel', 'transducer'.

        Raises:
            Любое исключение VISA/SCPI пробрасывается вызывающей
            стороне (run решает: печатать или эмитить ошибку).
        """
        if param == 'rbw_type':
            state.rbw_type = self._analyzer.get_type_filter_rbw()
        elif param == 'rbw':
            state.rbw = self._analyzer.get_rbw(dim=Dim.kHz)
        elif param == 'vbw':
            state.vbw = self._analyzer.get_vbw(dim=Dim.kHz)
        elif param == 'rbw_auto':
            state.rbw_auto = self._analyzer.is_rbw_auto_on()
        elif param == 'vbw_auto':
            state.vbw_auto = self._analyzer.is_vbw_auto_on()
        elif param == 'span':
            state.span = self._analyzer.get_span(dim=Dim.MHz)
        elif param == 'center':
            state.center = self._analyzer.get_cf(dim=Dim.MHz)
        elif param == 'freq_start':
            state.freq_start = self._analyzer.get_start_freq_span(dim=Dim.Hz)
        elif param == 'freq_stop':
            state.freq_stop = self._analyzer.get_stop_freq_span(dim=Dim.Hz)
        elif param == 'reflevel':
            state.reflevel = float(self._analyzer.get_reflvl())
        elif param == 'amp_unit':
            state.amp_unit = self._analyzer.get_amp_unit()
        elif param == 'transducer':
            if self._analyzer.on_corr_tran():
                state.transducer = self._analyzer.get_name_corr_tran()
                # Границы применённой калибровки в Гц (для легенды графика)
                state.tran_range = self._analyzer.get_range_tran(dim=Dim.Hz)
            else:
                state.transducer = 'Не выбрана (0 дБ)'
        elif param == 'atten':
            state.atten = self._analyzer.get_atten()
        elif param == 'atten_auto':
            state.atten_auto = self._analyzer.atten_is_auto_on()
        elif param == 'range':
            state.range_val = self._analyzer.get_ref_range()
        elif param == 'preamp':
            state.preamp = self._analyzer.get_preamp()
        elif param == 'cfstep':
            state.cfstep = self._analyzer.get_step_freq()
        elif param == 'det':
            state.det = self._analyzer.active_trc().get_trace_det_type()
        elif param == 'trace_acc':
            state.trace_acc = self._analyzer.active_trc().get_trace_acc_type()
        elif param == 'sweep':
            state.sweep_single = self._analyzer.is_run_single_on()
        elif param == 'sweep_count':
            state.sweep_count = self._analyzer.get_sweep_count()
        elif param == 'sweeptime':
            state.sweeptime = self._analyzer.get_sweeptime()
        elif param == 'sweeptime_auto':
            state.sweeptime_auto = self._analyzer.is_sweeptime_auto_on()
        elif param == 'status_errors':
            state.errors = self._analyzer.get_status_errors()

    def _execute_command(self, cmd: str):
        """Выполнить одну команду на приборе.

        Формат команды: '<имя>' для безаргументных действий
        ('rbw_up', 'atten_down') либо '<имя>:<значение>' — значение
        отделяется первым двоеточием и парсится по типу (str/int/float).

        Args:
            cmd: команда из очереди, например 'set_cf:1000000000.0',
                'rbw_auto_set:on', 'transducer:VULB9160 зав.№ 9160-3397'.

        Raises:
            ValueError: значение не распарсилось (например,
                'set_cf:abc').
            Любое исключение VISA/SCPI от драйвера анализатора.
        """
        if cmd.startswith(('set_span', 'set_cf', 'sweep_batch')):
            print(f'[M3SND] воркер исполняет: {cmd}')
        if cmd.startswith('rbw_type_set:'):
            val = cmd.split('rbw_type_set:', 1)[1]
            self._analyzer.set_type_filter_rbw(val)
        elif cmd == 'rbw_up':
            self._analyzer.rbw_up()
        elif cmd == 'rbw_down':
            self._analyzer.rbw_down()
        elif cmd == 'vbw_up':
            self._analyzer.vbw_up()
        elif cmd == 'vbw_down':
            self._analyzer.vbw_down()
        elif cmd.startswith('set_vbw:'):
            val = float(cmd.split('set_vbw:', 1)[1])
            self._analyzer.set_vbw(val, dim=Dim.Hz)
        elif cmd.startswith('rbw_auto_set:'):
            val = cmd.split('rbw_auto_set:', 1)[1] == 'on'
            self._analyzer.set_rbw_auto(val)
        elif cmd.startswith('vbw_auto_set:'):
            val = cmd.split('vbw_auto_set:', 1)[1] == 'on'
            self._analyzer.set_vbw_auto(val)
        elif cmd == 'span_up':
            self._analyzer.span_up()
        elif cmd == 'span_down':
            self._analyzer.span_down()
        elif cmd == 'cf_up':
            self._analyzer.cf_step(True)
        elif cmd == 'cf_down':
            self._analyzer.cf_step(False)
        elif cmd == 'reflvl_up':
            self._analyzer.set_reflvl_up(True)
        elif cmd == 'reflvl_down':
            self._analyzer.set_reflvl_up(False)
        elif cmd.startswith('set_reflvl:'):
            val = float(cmd.split('set_reflvl:', 1)[1])
            self._analyzer.set_reflvl(val)
        elif cmd.startswith('set_atten:'):
            val = int(float(cmd.split('set_atten:', 1)[1]))
            self._analyzer.set_atten(val)
        elif cmd.startswith('set_ref_range:'):
            val = float(cmd.split('set_ref_range:', 1)[1])
            self._analyzer.set_ref_range(val)
        elif cmd.startswith('amp_unit:'):
            val = cmd.split('amp_unit:', 1)[1]
            self._analyzer.set_amp_unit(val)
        elif cmd.startswith('transducer:'):
            val = cmd.split('transducer:', 1)[1]
            self._analyzer.set_corr_tran(val)
        elif cmd == 'ref_range_up':
            self._analyzer.ref_range_up(True)
        elif cmd == 'ref_range_down':
            self._analyzer.ref_range_up(False)
        elif cmd == 'atten_up':
            self._analyzer.atten_up(True)
        elif cmd == 'atten_down':
            self._analyzer.atten_up(False)
        elif cmd.startswith('atten_auto_set:'):
            val = cmd.split('atten_auto_set:', 1)[1] == 'on'
            self._analyzer.set_atten_auto(val)
        elif cmd.startswith('preamp:'):
            val = cmd.split('preamp:', 1)[1]
            self._analyzer.set_preamp(val)
        elif cmd.startswith('cfstep_set:'):
            val = float(cmd.split('cfstep_set:', 1)[1])
            self._analyzer.set_step_freq(step=val)
        elif cmd.startswith('set_cf:'):
            val = float(cmd.split('set_cf:', 1)[1])
            self._analyzer.set_cf(val, dim=Dim.Hz)
        elif cmd.startswith('set_span:'):
            val = float(cmd.split('set_span:', 1)[1])
            self._analyzer.set_span(val, dim=Dim.Hz)
        elif cmd.startswith('set_freq_start:'):
            val = float(cmd.split('set_freq_start:', 1)[1])
            self._analyzer.set_start_freq_span(val, dim=Dim.Hz)
        elif cmd.startswith('set_freq_stop:'):
            val = float(cmd.split('set_freq_stop:', 1)[1])
            self._analyzer.set_stop_freq_span(val, dim=Dim.Hz)
        elif cmd.startswith('det_set:'):
            val = cmd.split('det_set:', 1)[1]
            self._analyzer.set_unit_detector(val)
        elif cmd.startswith('trace_acc_set:'):
            val = cmd.split('trace_acc_set:', 1)[1]
            self._analyzer.set_type_trace(val)
        elif cmd.startswith('sweep_mode:'):
            val = cmd.split('sweep_mode:', 1)[1]
            if val == 'cont':
                self._analyzer.set_sweep_mode(True)
            elif val == 'single':
                self._analyzer.set_sweep_mode(False)
        elif cmd.startswith('sweep_count_set:'):
            val = int(cmd.split('sweep_count_set:', 1)[1])
            self._analyzer.set_sweep_count(val)
        elif cmd == 'sweeptime_up':
            self._analyzer.set_sweeptime_up(True)
        elif cmd == 'sweeptime_down':
            self._analyzer.set_sweeptime_up(False)
        elif cmd == 'sweeptime_auto_on':
            self._analyzer.auto_sweeptime_on()
        elif cmd == 'sweep_init':
            ok = self._analyzer.imm_emit()
            if not ok:
                print('[WORKER] INIT не подтверждён (*OPC?)')
        elif cmd.startswith('sweep_batch:'):
            n = int(cmd.split('sweep_batch:', 1)[1])
            t0 = time.time()
            for _ in range(n):
                if not self._running:
                    break
                ok = self._analyzer.imm_emit()
                if not ok:
                    print('[WORKER] INIT не подтверждён (*OPC?)')
                st = DeviceState()
                st.swept = True   # кадр после явного пинка, не опросный
                st.levels = self._analyzer.get_trace_data_lvl(1)
                st.freqs = self._analyzer.get_trace_data_freq(1, dim=Dim.Hz)
                try:
                    st.span = self._analyzer.get_span(dim=Dim.MHz)
                except Exception as e:
                    print(f'[WORKER] span в пачке: {e}')
                if st.levels:
                    st.marker_level = float(max(st.levels))
                self.state_ready.emit(st)
            print(f'[WORKER] sweep_batch:{n} исполнен за '
                  f'{time.time() - t0:.2f} с')
            self.sweeps_done.emit()
        elif cmd == 'auto_max_on':
            self._analyzer.active_mrk().peak_track(2)
        elif cmd == 'auto_max_off':
            self._analyzer.active_mrk().peak_track(0)
        elif cmd == 'mrk_to_cf':
            self._analyzer.active_mrk().freq_mrt_to_center()
        elif cmd.startswith('set_rbw:'):
            val = float(cmd.split('set_rbw:', 1)[1])
            self._analyzer.set_rbw(val, dim=Dim.Hz)
        else:
            print(f'[WORKER] Неизвестная команда: {cmd}')

    def send_command(self, command: str):
        """Поставить команду в очередь на выполнение (потокобезопасно).

        Вызывается из GUI-потока; добавление в список из нескольких
        потоков допустимо — dequeue идёт только в run() через pop(0).

        Args:
            command: строка команды в формате _execute_command.
        """
        if command.startswith(('set_span', 'set_cf', 'sweep_batch')):
            print(f'[M3SND] -> в очередь: {command}')
        self._commands.append(command)

    def stop(self):
        """Попросить основной цикл завершиться.

        Меняет только флаг _running: фактический выход из run()
        произойдёт после возврата текущей итерации, то есть с задержкой
        до одного полного опроса прибора. Ожидание — в
        ConnectionMixin._stop_trace_thread (quit + wait).
        """
        self._running = False
