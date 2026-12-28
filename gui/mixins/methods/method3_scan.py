"""Миксин: секция «Метод измерений 3» — режим сканирования.

Автомат на сигналах worker (state_ready/sweeps_done): генератор ВЧ
идёт по номинальной сетке (начало диапазона + k×шаг), анализатор
встаёт на прошлый фактический пик + шаг (цепочка фактических частот —
сигнал не уходит из спана при дрейфе), поисковый пинг уточняет центр
на фактическом пике, N развёрток накапливают трассу
(среднее/максимум/минимум) — штатная Трасса 1: Hold между точками,
On на время пакета; после скана остаётся в Hold с кривой на экране;
строка пишется в таблицу; НЧ-генерация включается на время скана,
после скана развёртка возвращается в Continuous.

Вычисление ∆ по боковой полосе — три режима (_M3_DELTA_MODE):
'span', 'am', 'onoff' (описание в комментарии к константе).
"""

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QAbstractItemView, QMessageBox, QTableWidgetItem

from constants import ADD_TRACE_MODE, TRACE_HOLD, TRACE_ON
from gui.mixins.methods.method3 import _CENTER
from instruments.sg8 import SG8

# Что пишет столбец «∆, dB»:
#   'span' — текущий вариант: тон над полом полосы — максимум
#            в средней трети полосы (30% ширины 4·RBW), среднее
#            в краевых 70% той же полосы
#   'am'   — тест классики: Lc − Lsb (глубина АМ: 100 % = 6.02 дБ,
#            10 % = 26 дБ); перевод в проценты: m = 2·10^((Lsb−Lc)/20)
#   'onoff' — разница «вкл−выкл»: Lsb − медиана трассы (пол).
#            0 дБ = боковая в шуме, растёт с заметностью модуляции
M3_PING_SPAN_HZ = 100_000   # широкий спан поиска первой частоты
_M3_TRACE_LIMIT = 1e20    # уровни выше — служебный мусор прибора ('9.91E37')
_M3_SETTLE_FRAMES = 1     # чистых кадров выждать после перестройки
_M3_PING_MAX_TRIES = 8     # попыток пинга на точку (мусор + пик у края)
_M3_PING_EDGE_FRAC = 0.05  # пик ближе 5% ширины окна к краю — подозрителен
_M3_FIRST_WAIT_MS = 2000   # пауза первой точки: перестройка + широкий спан
_M3_BOUNDARY_WAIT_MS = 1000     # выдержка на стыке диапазонов

# доля средней части полосы боковой (30% ширины
# 4·RBW), где ищется максимум; оставшиеся 70% —
# края, где ищется среднее (пол полосы)
_M3_BAND_CORE_FRAC = 0.30


class Method3ScanMixin:
    """Миксин: секция «Метод измерений 3» — сканирование."""

    _NUM = 3          # номер метода
    _PREFIX = 'm3'    # префикс ключей виджетов секции

    # --- Хелперы ---------------------------------------------------

    def _msec(self):
        """Секция этого метода на окне."""
        return getattr(self.win, f'sec_method_{self._NUM}')

    def _mw(self, key: str):
        """Виджет секции по короткому имени ('scan_start', 'snd_play')."""
        return self._msec().widgets[f'{self._PREFIX}_{key}']

    def _mk(self, key: str) -> str:
        """Полное имя ключа виджета ('snd_select' → 'm3_snd_select')."""
        return f'{self._PREFIX}_{key}'

    def _mtitle(self) -> str:
        from gui.mixins.methods.settings import NAMES_METHODS
        return NAMES_METHODS.get(f'name_{self._NUM}',
                                 f'Метод измерений {self._NUM}')

    def _m3_scan_ranges(self) -> list[tuple[float, float, float]]:
        """Заполненные строки таблицы диапазонов: (начало, конец, шаг), МГц."""
        t = self._m3_ranges
        out = []
        for r in range(t.rowCount()):
            s = self._m3_parse_cell(t.item(r, 0))
            e = self._m3_parse_cell(t.item(r, 1))
            st = self._m3_parse_cell(t.item(r, 2))
            if s is not None and e is not None and st is not None and st > 0:
                out.append((s, e, st))
        return out

    def _m3_markers_off(self) -> None:
        """Выключить оба маркера перед сканом.

        Скан маркерами не пользуется, прежние состояния и позиции не
        запоминаются: после финиша маркеры остаются выключенными, даже
        если до старта были включены. Активный маркер гасится последним
        — штатный обработчик успевает корректно снять его из активных,
        прежде чем не станет активных вовсе.
        """
        order = [n for n in (1, 2) if n != self._marker_active]
        if self._marker_active is not None:
            order.append(self._marker_active)
        for num in order:
            if self._marker_btns[num].isChecked():
                self._on_m_btn_clicked(num, False)

    def _m3_scan_start_clicked(self) -> None:
        """Начать сканирование: проверки → автомат на сигналах worker.

        Проверки: анализатор подключён; генератор ВЧ подключён и его
        выход включён; таблица диапазонов полна, а её частоты внутри
        10 МГц…8 ГГц (пределы SG8). Затем: включение НЧ-генерации
        (если сигнал ещё не звучал — исходное
        состояние запоминается и восстанавливается по завершении),
        очистка таблицы результатов, выключение маркеров, замок UI и старт.
        Снимок диапазонов берётся на старте — правки таблицы в ходе
        скана на текущий прогон не влияют.
        """
        if self._m3_seq is not None:
            return
        if self.win._measurement_running():
            QMessageBox.information(
                self.win, self._mtitle(),
                'Идёт измерение другого метода — дождитесь окончания.')
            return
        if self._trace_worker is None:
            QMessageBox.information(
                self.win, self._mtitle(), 'Анализатор не подключён.')
            return
        if self._rfgen is None:
            QMessageBox.information(
                self.win, self._mtitle(), 'Генератор ВЧ не подключён.')
            return
        if not self._rfgen_out_on:
            QMessageBox.information(
                self.win, self._mtitle(), 'Выход генератора ВЧ выключен.')
            return
        ranges = self._m3_scan_ranges()
        if not ranges or len(ranges) != self._m3_ranges.rowCount():
            QMessageBox.information(
                self.win, self._mtitle(),
                'Таблица диапазонов пуста или содержит неполные строки.')
            return
        for s, e, _st in ranges:
            if s * 1e6 < SG8.FREQ_MIN_HZ or e * 1e6 > SG8.FREQ_MAX_HZ:
                QMessageBox.information(
                    self.win, self._mtitle(),
                    f'Диапазон {self._m1_fmt_mhz(s)}…'
                    f'{self._m1_fmt_mhz(e)} МГц вне пределов генератора '
                    f'(10 МГц…8 ГГц).')
                return

        w = self._msec().widgets

        # Вид накопления: резолв ДО включения НЧ и очистки таблицы —
        # при браке (или отмене в подтверждении) ничего не меняем
        kind_text = w[self._mk('trace_mode')].currentText()
        kind_code = ADD_TRACE_MODE.get(kind_text)
        if kind_code is None:
            QMessageBox.warning(
                self.win, self._mtitle(),
                f'Неизвестный режим накопления «{kind_text}» — '
                'сканирование не запущено.')
            return

        if not self._m3_confirm(ranges):
            return

        # Своя история — прикрепляем ДО trim/очистки: все операции
        # водопада ниже (trim, clear) действуют только на неё
        self.waterfall_attach(self)

        # Сохранение/перезапись результатов: спросить ДО любых изменений —
        # отмена в диалоге не оставляет включённой НЧ-генерации и полос
        if not self._m3_results_trim(ranges[0][0]):
            return

        # Загруженная из файла история не доживает до скана: новое
        # измерение пишет свою, свежую — старая файловая только путала бы
        # клики (флаг loaded у истории). Очищаем здесь — до этой точки
        # водопад ещё цел
        if self._wf_hist.loaded:
            self.waterfall_clear_data()

        # Открываем секцию с графиком-водопадом
        self.sec_waterfall._toggle(True)

        # Полосы «Линии» включаются на время скана: setChecked(True)
        # триггерит _m3_update_sin_regions — во время скана полосы
        # сразу начнут следовать за пиком накопленной трассы
        w['check_line_sin'].setChecked(True)

        # НЧ-генерация: звучавший до скана сигнал не глушим по завершении
        self._m3_singen_restore = self._singen_playing
        if not self._singen_playing:
            # Кнопка «Вкл» — нажимная: состояние ставим программно
            # (clicked при setChecked не срабатывает), обработчик — явно
            self.but_sound_on.setChecked(True)
            self.on_singen_output_changed(True)
            if not self._singen_playing:
                self._m3_singen_restore = False
                return   # сообщение о сбое уже показано обработчиком

        self._m3_markers_off()
        self.set_waterfall_mode(True)   # водопад — в режим данных
        self._results_expand()

        self._acc_entries()[1]['kind'] = None
        if self._acc_mode(1) != TRACE_ON:
            self.trc_1_on.setCurrentText(TRACE_ON)
        self._acc_reset(1)
        # До первого пакета кривая не должна показывать старые данные
        entry = self._acc_entries()[1]
        if entry['curve'] is not None:
            entry['curve'].setData([], [])
        self.trc_1_on.setCurrentText(TRACE_HOLD)

        self._m3_seq_stop = False
        self._m3_seq = {'ranges': ranges, 'ri': 0,
                        'freq_mhz': None,    # заданная частота точки, МГц
                        'f_nom_mhz': None,
                        'freq_hz': None,
                        'peak_hz': None,     # центр после поискового пинга
                        'phase': 'idle', 'watchdog': None,
                        'n': int(w[self._mk('traces_count')].value()),
                        'got': 0,           # счётчик кадров пакета
                        'freqs': None,      # сетка текущей точки, Гц
                        'points': 0,
                        'anlz_hz': None,
                        'kind': kind_code}    # КОД ('max'/'min'/...), не текст
        seq = self._m3_seq
        self._m3_seq_lock_ui(True)
        self._set_analyzer_controls_enabled(False)
        # Мышь над графиком — под замок: пан/зум посреди скана послали бы
        # set_cf/set_span поверх перестройки последовательности
        self.plotWidget.setMouseEnabled(x=False)
        if getattr(self, 'but_analyzer_conn', None) is not None:
            self.but_analyzer_conn.setEnabled(False)
        self._ensure_unpaused()

        # Синхронизация комбобокса Трассы 1: текст метода 3 может
        # отличаться от текстов trc_1_acc — ищем элемент с тем же КОДОМ
        for i in range(self.trc_1_acc.count()):
            if ADD_TRACE_MODE.get(self.trc_1_acc.itemText(i)) == kind_code:
                if self.trc_1_acc.currentText() != self.trc_1_acc.itemText(i):
                    self.trc_1_acc.setCurrentText(self.trc_1_acc.itemText(i))
                break

        self._trace_worker.state_ready.connect(self._m3_on_frame)
        self._trace_worker.sweeps_done.connect(self._m3_on_sweeps_done)
        # Первая точка — поиск широким спаном: на высоких частотах
        # ошибка генератора может вывести сигнал за рабочий спан
        span0 = self._freq_text_to_hz(self.label_span)
        if span0 is not None and span0 < M3_PING_SPAN_HZ:
            seq['span_restore_hz'] = span0
            self._send_cmd(f'set_span:{M3_PING_SPAN_HZ:.0f}')
        else:
            seq['span_restore_hz'] = None
        QTimer.singleShot(0, self._m3_next_frequency)

    def _m3_scan_stop_clicked(self) -> None:
        """Стоп: прервать скан, выключить НЧ, восстановить настройки."""
        if self._m3_seq is not None:
            self._m3_seq_stop = True
            self._m3_finish()

    def _m3_next_frequency(self) -> None:
        """Очередная точка: генератор — по номинальной сетке, анализатор —
        по цепочке фактических пиков (на стыке диапазонов — по номиналу).

        Генератор: очередная номинальная частота (предыдущий номинал +
        шаг диапазона; для первой точки — начало диапазона). Центр
        анализатора: прошлый ФАКТИЧЕСКИЙ пик + шаг — окно сдвигается
        на шаг от того места, где сигнал реально стоял, поэтому при
        дрейфе частоты сигнал не уходит за пределы спана (ТЗ). На стыке
        диапазонов цепочка пиков рвётся (генератор прыгает на начало
        нового диапазона) — центр ставится на номинал генератора с перенесённым
        смещением (nom_dev_hz): измеренная ошибка пары не должна выбрасывать
        сигнал из окна. Точке даётся выдержка _M3_BOUNDARY_WAIT_MS: перестройка
        генератора (смена полосы) и оседание анализатора до первого
        измерения. Для первой точки скана анализатор встаёт на номинал
        начала.
        """
        seq = self._m3_seq
        if seq is None:
            return
        if self._m3_seq_stop:
            self._m3_finish()
            return
        if seq.get('freq_mhz') is None:
            seq['freq_mhz'] = seq['ranges'][seq['ri']][0]
        seq['f_nom_mhz'] = seq['freq_mhz']
        seq['freq_hz'] = seq['freq_mhz'] * 1e6
        step_hz = seq['ranges'][seq['ri']][2] * 1e6
        boundary = seq.pop('new_range', False)
        prev_peak = seq.get('peak_hz')   # фактический центр прошлой точки
        if boundary:
            # Стык: цепочка пиков рвётся (сигнал прыгает на начало нового
            # диапазона), но измеренное смещение «фактический пик − номинал»
            # переносится — без него ошибка генератора (десятки–сотни кГц
            # на высоких частотах) уводит сигнал от центра окна, и точка
            # на стыке теряется
            dev = seq.pop('nom_dev_hz', None)
            seq['anlz_hz'] = seq['freq_hz'] \
                + (dev if dev is not None else 0.0)
            print(f'[M3] стык диапазонов: центр '
                  f'{self._m1_fmt_mhz(seq["anlz_hz"] / 1e6)} МГц '
                  f'(перенос смещения {dev / 1e3:+.1f} кГц)'
                  if dev is not None else
                  f'[M3] стык диапазонов: центр '
                  f'{self._m1_fmt_mhz(seq["anlz_hz"] / 1e6)} МГц')
        elif prev_peak is None:
            seq['anlz_hz'] = seq['freq_hz']
        else:
            seq['anlz_hz'] = prev_peak + step_hz
        seq['peak_hz'] = None
        seq['ping_tries'] = 0
        first = seq['points'] == 0
        if first:
            seq['phase'] = 'first_wait'
        elif boundary:
            seq['phase'] = 'bound_wait'
        else:
            seq['phase'] = 'tune'
        # Частота — через штатный обработчик поля rf_freq: текст поля
        # показывает реальную частоту в течение всего скана, кламп
        # к 10 МГц…8 ГГц и команда прибору — те же, что при ручном вводе
        self.on_rfgen_freq_changed(seq['freq_hz'])
        self._send_cmd(f'set_cf:{seq["anlz_hz"]:.0f}')
        if first:
            QTimer.singleShot(_M3_FIRST_WAIT_MS,
                              lambda: self._m3_first_ping(seq))
        elif boundary:
            QTimer.singleShot(_M3_BOUNDARY_WAIT_MS,
                              lambda: self._m3_bound_go(seq))
        self._m3_start_watchdog(boundary=boundary)

    @staticmethod
    def _m3_center_confirmed(state, target_hz: float) -> bool:
        """Кадр подтверждает перестройку: центр ≈ target (как в методе 1).

        center приходит из воркера в МГц; при его отсутствии — середина
        сетки трассы. Допуск — максимум 1 Гц и миллионная доля span.
        """
        center = state.center * 1e6 if state.center is not None \
            else (state.freqs[0] + state.freqs[-1]) / 2
        span = abs(state.freqs[-1] - state.freqs[0])
        tol = max(1.0, span * 1e-6)
        return abs(center - target_hz) <= tol

    def _m3_on_frame(self, state) -> None:
        """Полные кадры ведут фазы точки (quick-кадры мимо).

        Развёртку ведёт сам автомат: в Single прибор сам не разворачивает,
        поэтому каждый шаг выдержки — явная развёртка (sweep_batch:1);
        пассивное ожидание кадров в Single приводило к deadlock: кадр
        с подтверждённым центром оказывался последним до отправки
        sweep_batch, и фаза висела до watchdog. Исключение — первая
        точка до переключения в Single: скан стартует в Continuous,
        там кадры приходят естественным потоком, без драйва.

        first_wait: фиксированная пауза 5 с (перестройка анализатора
        и прогрев на широком спане) — кадры автомат не ведут.
        first_read: поисковый пинг первой точки по широкому спану
        (Continuous). Кадр с подтверждённым центром и данными в трассе:
        пик → в центр анализатора, развёртка переводится в Single —
        и остаётся в нём до конца скана. Мусорный кадр или кадр без
        данных — ждём следующий из Continuous; лимит _M3_PING_MAX_TRIES
        попыток, затем стоп.
        tune: кадр с подтверждённым центром (генератор и анализатор на
        номинале; неполное подтверждение — повторная развёртка) →
        выдержка с драйвом. ping_settle: кадр № _M3_SETTLE_FRAMES —
        поисковый пинг: пик → в центр анализатора. Мусорный кадр или пик
        у края (_M3_PING_EDGE_FRAC ширины окна) — повторная развёртка;
        лимит _M3_PING_MAX_TRIES, затем стоп (нет данных) либо пик у края
        принимается: лучше неидеальный центр, чем остановка скана.
        acc_tune: подтверждение центра на пике (с драйвом при отказе)
        → возврат рабочего спана первой точки → выдержка с драйвом.
        acc_settle: _M3_SETTLE_FRAMES чистых кадров → Трасса 1 из Hold
        в On (смена текста триггерит сброс буфера накопления), пакет
        из N развёрток, kind накопления ставится из seq['kind'] явным
        присваиванием после смены режима — переключение Hold↔On глушит kind,
        сигнал от trc_1_acc при совпадении текстов не срабатывает,
        счёт k/Kв спинбоксе. sweep/read: каждый полный
        кадр — точка в накопление штатной Трассы 1; read добирает
        последний кадр пакета, точка завершается ровно на N накоплениях.
        """
        seq = self._m3_seq
        if seq is None:
            return
        if not state.freqs or not state.levels:
            return   # quick_state или пустой кадр — для фаз не годится
        if self._m3_seq_stop:
            self._m3_finish()
            return
        levels = self._m3_clean_levels(state.levels)

        if seq['phase'] in ('first_wait', 'bound_wait'):
            return   # фиксированная пауза — кадры автомат не ведут

        if seq['phase'] == 'first_read':
            if not self._m3_center_confirmed(state, seq['anlz_hz']):
                seq['ping_tries'] = seq.get('ping_tries', 0) + 1
                if seq['ping_tries'] > _M3_PING_MAX_TRIES:
                    QMessageBox.warning(
                        self.win, self._mtitle(),
                        'Анализатор не перестроился на начальную '
                        'частоту — сканирование остановлено.')
                    self._m3_finish()
                    return
                return   # Continuous сам даст следующий кадр
            seq['ping_tries'] = 0
            if not np.isfinite(levels).any():
                seq['ping_tries'] = seq.get('ping_tries', 0) + 1
                if seq['ping_tries'] > _M3_PING_MAX_TRIES:
                    QMessageBox.warning(
                        self.win, self._mtitle(),
                        'Трасса не содержит данных — '
                        'сканирование остановлено.')
                    self._m3_finish()
                    return
                return
            i = int(np.nanargmax(levels))
            seq['peak_hz'] = float(state.freqs[i])
            self._send_cmd(f'set_cf:{seq["peak_hz"]:.0f}')
            self._m3_set_single()
            seq['phase'] = 'acc_tune'
            return

        if seq['phase'] == 'tune':
            if not self._m3_center_confirmed(state, seq['anlz_hz']):
                self._trace_worker.send_command('sweep_batch:1')
                return
            seq['phase'] = 'ping_settle'
            seq['settle'] = 0
            self._trace_worker.send_command('sweep_batch:1')
            return

        if seq['phase'] == 'ping_settle':
            peak = None
            if np.isfinite(levels).any():
                i = int(np.nanargmax(levels))
                peak = float(state.freqs[i])
                f0, f1 = state.freqs[0], state.freqs[-1]
                margin = (f1 - f0) * _M3_PING_EDGE_FRAC
                good = (f0 + margin) <= peak <= (f1 - margin)
            else:
                good = False
            if not good:
                seq['ping_tries'] = seq.get('ping_tries', 0) + 1
                if seq['ping_tries'] > _M3_PING_MAX_TRIES:
                    if peak is None:
                        QMessageBox.warning(
                            self.win, self._mtitle(),
                            'Трасса не содержит данных — '
                            'сканирование остановлено.')
                        self._m3_finish()
                        return
                    # Пик так и остался у края — принимаем его: лучше
                    # неидеальный центр, чем остановка скана
                else:
                    self._trace_worker.send_command('sweep_batch:1')
                    return
            seq['peak_hz'] = peak
            self._send_cmd(f'set_cf:{seq["peak_hz"]:.0f}')
            seq['phase'] = 'acc_tune'
            return

        if seq['phase'] == 'acc_tune':
            if not self._m3_center_confirmed(state, seq['peak_hz']):
                self._trace_worker.send_command('sweep_batch:1')
                return
            # Первый центрированный пик: широкий спан отработал —
            # вернуть рабочий; центр остаётся на пике
            restore = seq.pop('span_restore_hz', None)
            if restore is not None:
                self._send_cmd(f'set_span:{restore:.0f}')
            seq['phase'] = 'acc_settle'
            seq['settle'] = 0
            seq['ping_tries'] = 0   # счёт пинга не должен добивать выдержку
            self._trace_worker.send_command('sweep_batch:1')
            return

        if seq['phase'] == 'acc_settle':
            if not np.isfinite(levels).any():
                seq['ping_tries'] = seq.get('ping_tries', 0) + 1
                if seq['ping_tries'] > _M3_PING_MAX_TRIES:
                    QMessageBox.warning(
                        self.win, self._mtitle(),
                        'Трасса не содержит данных — '
                        'сканирование остановлено.')
                    self._m3_finish()
                    return
                self._trace_worker.send_command('sweep_batch:1')
                return
            seq['ping_tries'] = 0
            seq['settle'] += 1
            if seq['settle'] < _M3_SETTLE_FRAMES:
                self._trace_worker.send_command('sweep_batch:1')
                return
            # Выдержка окончена: Трасса 1 из Hold — в On (смена текста
            # триггерит сброс буфера), пакет из ровно N развёрток;
            # счёт кадров ведёт автомат (seq['got'])
            if self._acc_mode(1) != TRACE_ON:
                self.trc_1_on.setCurrentText(TRACE_ON)
            else:
                self._acc_reset(1)
            # kind — ПОСЛЕ смены режима: переключение Hold↔On сбрасывает
            # буфер и глушит kind; явная установка последней строкой
            # гарантирует вид накопления независимо от поведения
            # обработчиков смены режима и от текста в trc_1_acc
            self._acc_entries()[1]['kind'] = seq['kind']
            self._m3_acc_prog.start(seq['n'])
            seq['got'] = 0
            seq['freqs'] = state.freqs
            seq['phase'] = 'sweep'
            self._trace_worker.send_command(f'sweep_batch:{seq["n"]}')
            return

        if seq['phase'] == 'sweep':
            seq['freqs'] = state.freqs
            seq['got'] += 1
            self._m3_acc_prog.step()
            if seq['got'] >= seq['n']:
                self._m3_point_finish(seq)
            return

        if seq['phase'] == 'read':
            if seq['got'] < seq['n']:
                seq['freqs'] = state.freqs
                seq['got'] += 1
                self._m3_acc_prog.step()
                if seq['got'] < seq['n']:
                    return
            self._m3_point_finish(seq)

    def _m3_first_ping(self, seq) -> None:
        """Первая точка: пауза истекла — развёртка для поискового пинга.

        seq передаётся замыканием: если за паузу скан остановили и
        запустили заново, старый таймер увидит чужой seq и уйдёт мимо.
        """
        if seq is None or seq is not self._m3_seq:
            return
        seq['phase'] = 'first_read'

    def _m3_bound_go(self, seq) -> None:
        """Стык диапазонов: выдержка истекла — точка живёт как обычная.

        Защита seq is self._m3_seq — как в _m3_first_ping: за паузу скан
        могли остановить и запустить заново, старый таймер уйдёт мимо.
        """
        if seq is None or seq is not self._m3_seq:
            return
        if seq['phase'] == 'bound_wait':
            seq['phase'] = 'tune'

    def _m3_on_sweeps_done(self) -> None:
        """Пакет развёрток отработал: накопление → чтение.

        Фазы ping_sweep/ping_read упразднены: поисковый пинг — это
        кадр № _M3_SETTLE_FRAMES ping_settle, отдельного пакета для него
        больше нет.
        """
        seq = self._m3_seq
        if seq is None:
            return
        if seq['phase'] == 'sweep':
            seq['phase'] = 'read'

    def _m3_start_watchdog(self, boundary: bool = False) -> None:
        """Таймер сбоя на всю точку: перестройка + пинг + N накоплений."""
        seq = self._m3_seq
        old = seq.get('watchdog')
        if old is not None:
            old.stop()
            old.deleteLater()
        sec = self._m3_sweeptime_sec() or 0.1
        extra = _M3_FIRST_WAIT_MS if seq['points'] == 0 else 0
        if boundary:
            extra += _M3_BOUNDARY_WAIT_MS
        timeout_ms = max(10_000, int((seq['n'] + 3) * sec * 1000 * 3)
                         + 5_000 + extra)
        timer = QTimer(self.win)
        timer.setSingleShot(True)
        timer.setInterval(timeout_ms)
        timer.timeout.connect(self._m3_watchdog_fired)
        seq['watchdog'] = timer
        timer.start()

    def _m3_sweeptime_sec(self) -> float | None:
        """Время развёртки из метки ('10 мс', '1.5 с') в секундах."""
        mult = {'с': 1.0, 'мс': 1e-3, 'мкс': 1e-6, 'нс': 1e-9}
        parts = self.label_sweeptime.text().strip().split()
        if len(parts) != 2 or parts[1] not in mult:
            return None
        try:
            val = float(parts[0].replace(',', '.'))
        except ValueError:
            return None
        return val * mult[parts[1]]

    def _m3_watchdog_fired(self) -> None:
        seq = self._m3_seq
        if seq is None:
            return
        parts = [f'Фаза: {seq["phase"]}']
        if seq.get('anlz_hz') is not None:
            parts.append(
                f'цель ЦА: {self._m1_fmt_mhz(seq["anlz_hz"] / 1e6)} МГц')
        if seq.get('freq_hz') is not None:
            parts.append(
                f'генератор: {self._m1_fmt_mhz(seq["freq_hz"] / 1e6)} МГц')
        if seq.get('peak_hz') is not None:
            parts.append(
                f'пик пинга: {self._m1_fmt_mhz(seq["peak_hz"] / 1e6)} МГц')
        QMessageBox.warning(
            self.win, self._mtitle(),
            'Сканирование не завершилось (таймаут).\n'
            + ', '.join(parts) + '.')
        self._m3_finish()

    def _m3_point_finish(self, seq: dict) -> None:
        """Точка готова: пик по буферу Трассы 1, строка, следующая F.

        Порядок строгий: фаза → 'next' (барьер от повторного входа
        попутных кадров пакета), чтение пика из накопления Трассы 1,
        и только затем накопление замораживается (Hold — смена текста
        триггерит сброс буфера). Если буфер пуст — NaN-заглушка: строка
        всё равно пишется с нулевым уровнем, скан не встаёт.
        """
        seq['phase'] = 'next'
        entry = self._acc_entries()[1]
        tr = entry['arr'] if entry['arr'] is not None \
            else np.full(len(seq['freqs']), np.nan)

        if np.isfinite(tr).any():
            i = int(np.nanargmax(tr))
            carr = float(tr[i])
        else:
            # Сигнал заведомо выше шума; страховка, чтобы скан не встал
            i = int(np.argmax(np.nan_to_num(tr, nan=-np.inf)))
            carr = 0.0
        f_peak_hz = float(seq['freqs'][i])
        seq['points'] += 1
        # Смещение «фактический пик − номинал» точки: переносится на
        # первую точку следующего диапазона — ошибка пары
        # «генератор/анализатор» не должна выбрасывать сигнал из окна
        seq['nom_dev_hz'] = f_peak_hz - seq['f_nom_mhz'] * 1e6

        try:
            if self._delta_mode == 'am':
                delta = self._m3_point_am_delta(seq, f_peak_hz, carr)
            elif self._delta_mode == 'onoff':
                delta = self._m3_point_onoff_delta(seq, f_peak_hz)
            else:
                delta = self._m3_point_delta(seq, f_peak_hz)
        except Exception:
            import traceback
            traceback.print_exc()
            delta = 0.0
        self._m3_append_result_row(seq['f_nom_mhz'], carr,
                                   f_peak_hz / 1e6, delta)
        # Водопад data: накопленная трасса точки — та самая, по которой
        # считалась ∆ — уходит в историю водопада. Копится при любом
        # режиме; в data видна сразу, в live — после переключения кнопкой
        self.add_waterfall_data_frame(self._m3_clean_levels(tr),
                                      freq_mhz=seq['f_nom_mhz'],
                                      freqs=seq['freqs'],
                                      carr_hz=f_peak_hz)

        # Пакет отработал — заморозить накопление: кадры между точками
        # и на перестройках в трассу не попадают (кривая остаётся
        # на экране до первого пакета следующей точки)
        if self._acc_mode(1) != TRACE_HOLD:
            self.trc_1_on.setCurrentText(TRACE_HOLD)

        start, end, step = seq['ranges'][seq['ri']]
        # Следующая номинальная частота — от НОМИНАЛА текущей точки,
        # а не от фактического пика: генератор идёт по сетке
        # «начало + k×шаг», дробные пики не должны его уводить
        nxt = seq['f_nom_mhz'] + step
        if nxt > end + 1e-9:
            seq['ri'] += 1
            if seq['ri'] >= len(seq['ranges']):
                self._m3_finish(done=True)
                return
            start2, _end2, step2 = seq['ranges'][seq['ri']]
            if abs(start2 - seq['f_nom_mhz']) < 1e-6:
                # Стыкующиеся диапазоны: граница уже измерена как последняя
                # точка строки k (её конец == начало строки k+1) — дубли
                # не создаём, сетка продолжается шагом нового диапазона.
                # Выдержку сохраняем: генератор всё равно перестраивается
                # (возможна смена полосы) — физический стык никуда не делся
                nxt = seq['f_nom_mhz'] + step2
                seq['new_range'] = True
            else:
                nxt = start2
                seq['new_range'] = True
        else:
            seq['new_range'] = False
        seq['freq_mhz'] = nxt
        QTimer.singleShot(0, self._m3_next_frequency)

    def _m3_point_delta(self, seq: dict, f_peak_hz: float) -> float:
        """Максимальная дельта точки: тон полосы над её полом.

        Полосы те же, что рисует _m3_update_sin_regions: центр —
        фактический пик накопленной трассы (f_peak_hz), смещение —
        частота НЧ-генерации tb_freq_sin, полная ширина — 4·RBW
        (полуширина 2·RBW). Максимум ищется только в средней части
        полосы (доля _M3_BAND_CORE_FRAC ширины, центр ровно на f ± F —
        там стоит тон боковой): краевые участки ловят шум и завышали
        бы выбор полосы. Рабочей становится полоса с бо́льшим ядром;
        среднее берётся в оставшихся краевых (1 − _M3_BAND_CORE_FRAC)
        ТОЙ ЖЕ рабочей полосы — это пол, над которым выступает тон,
        ∆ = ядро − пол. Если в ядро не попала ни одна точка сетки
        (редкая развёртка), максимум — в ближайшей к центру полосы
        точке; если краевые пусты — среднее по всей полосе. Полоса без
        конечных значений пропускается; обе пусты или нет RBW/tb — 0.
        """
        tr = self._acc_entries()[1].get('arr')
        freqs = seq.get('freqs')
        if tr is None or freqs is None or len(tr) != len(freqs):
            return 0.0
        freqs = np.asarray(freqs, dtype=np.float64)

        clean = self._m3_clean_levels(tr)
        if not np.isfinite(clean).any():
            return 0.0

        rbw_hz = getattr(self, '_rbw_hz', None)
        tb = getattr(self, 'tb_freq_sin', None)
        if rbw_hz is None or tb is None:
            return 0.0
        fs_hz = tb.value()
        half = 2 * rbw_hz
        # Полуширина ядра: 30% полной ширины полосы (2·half) — по 15%
        # с каждой стороны центра; края 70% — по 35% с каждой стороны
        core_half = half * _M3_BAND_CORE_FRAC

        best = None   # (vmax, delta) рабочей полосы
        for sign in (-1.0, 1.0):
            fc = f_peak_hz + sign * fs_hz
            sel = (freqs >= fc - half) & (freqs <= fc + half)
            if not sel.any():
                continue
            band = clean[sel]
            bf = freqs[sel]
            ok = np.isfinite(band)
            if not ok.any():
                continue
            band, bf = band[ok], bf[ok]
            # Максимум — только в ядре (|f − fc| ≤ core_half)
            incore = np.abs(bf - fc) <= core_half
            if incore.any():
                vmax = float(band[incore].max())
            else:
                # Сетка редка и ядро пусто: ближайшая к fc точка —
                # тон стоит ровно на fc, шум поодаль не нужен
                vmax = float(band[int(np.argmin(np.abs(bf - fc)))])
            # Пол — среднее краевых участков той же полосы
            outer = ~incore
            if outer.any():
                vmin = float(band[outer].mean())
            else:
                vmin = float(band.min())
            if best is None or vmax > best[0]:
                best = (vmax, vmax - vmin)
        return best[1] if best is not None else 0.0

    def _m3_point_am_delta(self, seq: dict, f_peak_hz: float,
                           carr: float) -> float:
        """Тест: глубина АМ по боковым полосам (классический аппарат).

        Для чистой тональной АМ боковые лежат на f ± F с уровнем
        m·Ac/2, отсюда Lc − Lsb = 20·lg(2/m). Lc — уровень несущей
        (пик накопленной трассы, carr), Lsb — максимум трассы в полосе
        F ± 2·RBW той стороны, где боковая выше. Полоса без конечных
        значений пропускается; обе пусты или нет RBW/tb — 0.
        Асимметрия боковых (лево≠право) — признак паразитной ЧМ/ФМ:
        печатаю в консоль, если расходятся больше чем на 3 дБ.
        """
        tr = self._acc_entries()[1].get('arr')
        freqs = seq.get('freqs')
        if tr is None or freqs is None or len(tr) != len(freqs):
            return 0.0
        clean = self._m3_clean_levels(tr)
        if not np.isfinite(clean).any():
            return 0.0
        freqs = np.asarray(freqs, dtype=np.float64)

        rbw_hz = getattr(self, '_rbw_hz', None)
        tb = getattr(self, 'tb_freq_sin', None)
        if rbw_hz is None or tb is None:
            return 0.0
        fs_hz = tb.value()
        half = 2 * rbw_hz

        lsb_l = lsb_r = None
        for sign, slot in ((-1.0, 'l'), (1.0, 'r')):
            lo = f_peak_hz + sign * fs_hz - half
            hi = f_peak_hz + sign * fs_hz + half
            vals = clean[(freqs >= lo) & (freqs <= hi)]
            vals = vals[np.isfinite(vals)]
            if vals.size == 0:
                continue
            vmax = float(vals.max())
            if slot == 'l':
                lsb_l = vmax
            else:
                lsb_r = vmax
        lsb = None
        for v in (lsb_l, lsb_r):
            if v is not None and (lsb is None or v > lsb):
                lsb = v
        if lsb is None:
            return 0.0
        if lsb_l is not None and lsb_r is not None \
                and abs(lsb_l - lsb_r) > 3.0:
            print(f'[M3][AM] боковые расходятся: лев {lsb_l:.1f}, '
                  f'прав {lsb_r:.1f} — возможна паразитная ЧМ/ФМ')
        return carr - lsb

    def _m3_point_onoff_delta(self, seq: dict, f_peak_hz: float) -> float:
        """∆ как разница «модуляция вкл − выкл»: боковая над шумовым полом.

        Пол оцениваю медианой трассы с исключением окрестностей несущей
        и обеих боковых (±2·RBW вокруг каждой): медиана считается по
        заведомо шумовым точкам, пики на пол не влияют даже при широком
        RBW/сглаживании. Если после исключения точек меньше 10 — откат
        к медиане всей трассы (узкий спан, где вырезано почти всё).
        Боковая — максимум обеих полос ±F шириной 4×RBW. Пол и боковая
        из одного кадра. Нет RBW/tb, трассы или конечных значений — 0.
        """
        tr = self._acc_entries()[1].get('arr')
        freqs = seq.get('freqs')
        if tr is None or freqs is None or len(tr) != len(freqs):
            return 0.0
        clean = self._m3_clean_levels(tr)
        finite = np.isfinite(clean)
        if not finite.any():
            return 0.0
        rbw_hz = getattr(self, '_rbw_hz', None)
        tb = getattr(self, 'tb_freq_sin', None)
        if rbw_hz is None or tb is None:
            return 0.0
        fs_hz = tb.value()
        half = 2 * rbw_hz
        freqs = np.asarray(freqs, dtype=np.float64)

        lsb = None
        for sign in (-1.0, 1.0):
            lo = f_peak_hz + sign * fs_hz - half
            hi = f_peak_hz + sign * fs_hz + half
            vals = clean[(freqs >= lo) & (freqs <= hi)]
            vals = vals[np.isfinite(vals)]
            if vals.size == 0:
                continue
            vmax = float(vals.max())
            if lsb is None or vmax > lsb:
                lsb = vmax
        if lsb is None:
            return 0.0

        # Пол: медиана по точкам вне окрестностей несущей и боковых
        excl = np.zeros(freqs.shape, dtype=bool)
        for center in (f_peak_hz, f_peak_hz - fs_hz, f_peak_hz + fs_hz):
            excl |= (freqs >= center - half) & (freqs <= center + half)
        keep = finite & ~excl
        if keep.sum() >= 10:
            floor = float(np.median(clean[keep]))
        else:
            floor = float(np.median(clean[finite]))
        return lsb - floor

    def _m3_append_result_row(self, f_nom_mhz: float, carr: float,
                              f_actual_mhz: float, delta: float) -> None:
        """Добавить строку результатов: номинал, уровень по объединённой
        трассе, ∆ по боковой полосе.

        UserRole столбца 0 — фактическая частота пика (МГц): двойной
        клик по строке уводит анализатор на фактическую частоту.
        После добавления — пересчёт видимости и перерисовка графика.
        """
        t = self._m3_results
        r = t.rowCount()
        t.insertRow(r)
        for c, txt in enumerate((self._m1_fmt_mhz(f_nom_mhz),
                                 f'{carr:.2f}', f'{delta:.2f}')):
            it = QTableWidgetItem(txt)
            it.setTextAlignment(_CENTER)
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            if c == 0:
                it.setData(Qt.ItemDataRole.UserRole, f_actual_mhz)
            t.setItem(r, c, it)
        self._m3_apply_filter()
        self._results_refresh()

    def _m3_finish(self, done: bool = False) -> None:
        """Завершение скана (край диапазонов, «Стоп» или таймаут): зачистка.

        Отключаются сигналы worker, снимается замок UI, развёртка
        безусловно возвращается в Continuous (если стоп пришёл ещё до
        первого пинга, Single не включался — повторная команда безвредна),
        НЧ-генерация выключается — но только если скан включил её сам;
        звучавший до скана сигнал не трогается. Трасса 1 остаётся в Hold
        с кривой последней точки на экране. Маркеры не возвращаются:
        скан их выключил на старте и не запоминал — после финиша они
        остаются выключенными даже если до старта были включены.
        """
        seq, self._m3_seq = self._m3_seq, None
        self._m3_seq_stop = False
        if seq is None:
            return
        wd = seq.get('watchdog')
        if wd is not None:
            wd.stop()
            wd.deleteLater()
        worker = self._trace_worker
        if worker is not None:
            for sig, slot in ((worker.sweeps_done, self._m3_on_sweeps_done),
                              (worker.state_ready, self._m3_on_frame)):
                try:
                    sig.disconnect(slot)
                except TypeError:
                    pass
        self._m3_seq_lock_ui(False)
        self._m3_acc_prog.finish()
        self._set_analyzer_controls_enabled(True)

        # Трасса 1 — заморозить: после скана накопление не продолжается,
        # кривая остаётся на экране (рабочая трасса скана)
        if self._acc_mode(1) != TRACE_HOLD:
            self.trc_1_on.setCurrentText(TRACE_HOLD)

        self.plotWidget.setMouseEnabled(x=True)
        if getattr(self, 'but_analyzer_conn', None) is not None:
            self.but_analyzer_conn.setEnabled(True)

        # Развёртка — всегда Continuous,
        # без возврата трасса остаётся замёршей на последнем кадре
        self._send_cmd('sweep_mode:cont')
        self._set_checked(self.radio_count, True)
        self._set_checked(self.radio_single, False)
        self._update_sweep_init()

        # Широкий спан первой точки не успел вернуться — вернуть
        restore = seq.get('span_restore_hz')
        if restore is not None:
            self._send_cmd(f'set_span:{restore:.0f}')

        # НЧ-генерация: выключить только то, что включил скан
        if not getattr(self, '_m3_singen_restore', False) \
                and self._singen_playing:
            self.but_sound_on.setChecked(False)
            self.on_singen_output_changed(False)
        self._m3_singen_restore = False

        self._results_refresh()
        if done:
            QMessageBox.information(
                self.win, self._mtitle(),
                f'Сканирование завершено: обработано точек — '
                f'{seq["points"]}.')

    def _m3_seq_lock_ui(self, locked: bool) -> None:
        """Замок секции на время скана: таблица результатов и настройки.

        Секция маркеров глушится целиком (_set_markers_locked) —
        маркеры на время скана выключены (_m3_markers_off), включать
        их посреди скана нельзя: автомат на них не рассчитан.
        Программные _move_marker_to замок не проверяют — их вызовов
        в скане больше нет.
        Комбобоксы Трассы 1 тоже под замком: она — рабочая трасса
        скана, пользовательская смена режима (Off) или типа накопления
        посреди точки уронила бы сбор данных. Программные setCurrentText
        от автомата не блокируются — setEnabled на сигналы не влияет.
        """
        w = self._msec().widgets
        for short in ('scan_start', 'res_open', 'res_save',
                      'res_clear', 'to_meas', 'criterion',
                      'traces_count', 'trace_mode',
                      'filter_criterion', 'merge_wide'):
            w[self._mk(short)].setEnabled(not locked)
        for combo in (getattr(self, 'trc_1_on', None),
                      getattr(self, 'trc_1_acc', None)):
            if combo is not None:
                combo.setEnabled(not locked)

        # Таблица диапазонов: редактирование — под замок на время скана.
        # Таблица остаётся видимой и прокручиваемой, ячейки — не правятся
        if locked:
            self._m3_ranges_edit_saved = self._m3_ranges.editTriggers()
            self._m3_ranges.setEditTriggers(
                QAbstractItemView.EditTrigger.NoEditTriggers)
        else:
            self._m3_ranges.setEditTriggers(
                getattr(self, '_m3_ranges_edit_saved',
                        QAbstractItemView.EditTrigger.DoubleClicked))

        # Поле частоты генератора под замком: пользовательский ввод
        # посреди скана увёл бы генератор с сетки. Программные вызовы
        # on_rfgen_freq_changed от автомата работают и на заблокированном
        # виджете — setEnabled на setText не влияет
        rf = getattr(self, 'rf_freq', None)
        if rf is not None:
            rf.setEnabled(not locked)

        # Отключение приборов посреди скана убило бы генерацию —
        # кнопки отключения генераторов ВЧ и НЧ под замком
        for btn in (getattr(self, 'but_rfgen_conn', None),
                    getattr(self, 'but_singen_conn', None)):
            if btn is not None:
                btn.setEnabled(not locked)
        # Кнопки открытия/сохранения истории водопада — под общий замок:
        # во время скана история data пополняется автоматом, диалоги
        # файлов поверх него неуместны. После финиша разблокируются
        wf = getattr(self, '_waterfall', None)
        if wf is not None:
            for attr in ('_wf_btn_open', '_wf_btn_save'):
                btn = getattr(wf, attr, None)
                if btn is not None:
                    btn.setEnabled(not locked)
        self._set_markers_locked(locked)

        # Кнопки списка носителей — под общий замок на время скана
        # (и прогона: _m3_snd_lock_ui вызывает этот метод первым).
        # Guard'ы save_freq/save_all уже смотрят _m3_seq/_m3_snd_seq —
        # замок лишь убирает мёртво-активные кнопки с глаз
        for btn in (getattr(self, '_m3_snd_btn_open', None),
                    getattr(self, '_m3_snd_btn_save', None),
                    getattr(self, '_m3_snd_btn_clear', None),
                    getattr(self, '_m3_snd_btn_add', None),
                    getattr(self, '_m3_snd_btn_save_freq', None),
                    getattr(self, '_m3_snd_btn_save_all', None)):
            if btn is not None:
                btn.setEnabled(not locked)

    def _m3_clean_levels(self, levels) -> np.ndarray:
        """Уровни кадра: служебные значения прибора → NaN.

        FSVA в момент перестройки отдаёт в трассе значения вида
        9.91E37 («данных нет») — они перебивали и поиск пика (мусорная
        точка у края обзора уводила маркер 2 на границу окна), и
        максимум накопления (в таблицу попадало 9.0e36). Всё, что выше
        _M3_TRACE_LIMIT по модулю, бракуется: реальные уровни не бывают
        больше сотен дБм/В.
        """
        arr = np.asarray(levels, dtype=float)
        return np.where(np.isfinite(arr) & (np.abs(arr) < _M3_TRACE_LIMIT),
                        arr, np.nan)

    def _m3_confirm(self, ranges) -> bool:
        """Подтверждение и сводка настроек сканирования (как в методе 1)."""
        w = self._msec().widgets
        span_hz = self._freq_text_to_hz(self.label_span)
        fs_hz = getattr(self, 'tb_freq_sin').value()
        span_str = self._format_freq(span_hz) if span_hz is not None else '—'
        text = (
            f'Диапазон:\t{self._m1_fmt_mhz(ranges[0][0])} — '
            f'{self._m1_fmt_mhz(ranges[-1][1])} МГц\n'
            f'RBW:\t\t{self._rbw_str or "—"}\n'
            f'Span:\t\t{span_str}\n'
            f'Звук:\t\t{fs_hz:g} Гц\n'
            f'Рабочая папка:\t{self.work_dir()}\n'
            f'Накопление:\t{int(w[self._mk("traces_count")].value())} '
            f'трассы {w[self._mk("trace_mode")].currentText()}\n'
            f'Аттенюатор:\t{self.label_atten.text().strip() or "—"} дБ\n'
            f'Предусилитель:\t{self.combo_preamp.currentText() or "—"}\n'
            f'Калибровка:\t{self.transducer.currentText().strip() or "—"}\n'
            '\n\nПриступить?')
        return QMessageBox.question(
            self.win, self._mtitle(), text) is QMessageBox.StandardButton.Yes

    def _m3_set_single(self) -> None:
        """Перевести развёртку в Single — перед накоплением первой точки.

        Единой командой: иначе INIT;*OPC? в Continuous возвращается
        мгновенно и синхронизации нет (как в методе 1). С этого места
        и до конца скана прибор остаётся в Single — фазы tune/acc_tune
        опираются на явные sweep_batch.
        """
        self._send_cmd('sweep_mode:single')
        self._set_checked(self.radio_single, True)
        self._set_checked(self.radio_count, False)
        self._update_sweep_init()

    def _m3_results_trim(self, f_start_mhz: float) -> bool:
        """Сохранить/перезаписать результаты перед новым сканом.

        Если в таблице есть строки с частотами от f_start_mhz и выше,
        новый скан начнёт писать в уже занятый интервал — спрашиваю.
        «Перезаписать»: удалить строки с частотой >= f_start_mhz —
        результаты ниже новой начальной частоты остаются нетронутыми,
        скан допишет таблицу ниже. «Очистить таблицу»: убрать всё.
        «Отмена»: скан не запускается (False). Пустая таблица или нет
        строк в зоне перезаписи — True без вопросов.
        """
        t = self._m3_results
        if t.rowCount() == 0:
            return True
        freqs = []
        for r in range(t.rowCount()):
            it = t.item(r, 0)
            v = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
            if v is None:
                v = self._m3_parse_cell(it)
            freqs.append(v)
        overlap = [r for r, v in enumerate(freqs)
                   if v is not None and v >= f_start_mhz - 1e-6]
        if not overlap:
            return True
        # f2 — последняя частота в таблице (для текста сообщения)
        f2 = next((v for v in reversed(freqs) if v is not None), None)
        box = QMessageBox(self.win)
        box.setWindowTitle(self._mtitle())
        if f2 is not None and f2 > f_start_mhz:
            box.setText(
                f'Частотный диапазон от {self._m1_fmt_mhz(f_start_mhz)} '
                f'до {self._m1_fmt_mhz(f2)} МГц уже имеет результаты '
                'в таблице.\nПерезаписать их?')
        else:
            box.setText(
                f'Результаты с частот от {self._m1_fmt_mhz(f_start_mhz)} '
                'МГц уже есть в таблице.\nПерезаписать их?')
        b_rew = box.addButton('Перезаписать', QMessageBox.ButtonRole.YesRole)
        b_clear = box.addButton('Очистить таблицу',
                                QMessageBox.ButtonRole.NoRole)
        box.addButton('Отмена', QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if box.clickedButton() is b_clear:
            t.setRowCount(0)
            self.waterfall_clear_data()      # водопад — тоже
            self._results_refresh()
            return True
        if clicked is b_rew:
            for r in reversed(overlap):
                t.removeRow(r)
            self._m3_apply_filter()
            self.waterfall_trim_data(f_start_mhz)
            self._results_refresh()
            return True
        return False   # «Отмена» и всё прочее
