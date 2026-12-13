"""Миксин: секция «Метод измерений 3» — измерения по списку носителей.

Блок «Результаты измерений»: список частот (носителей) и таблица
звуков. Список наполняется кнопкой «Перенести в измерения» или
файлом; выделение строки списка показывает данные носителя в таблице
и ставит частоту в tb_freq_sin; двойной клик — перестройка
анализатора. Правки ячеек таблицы звуков пишутся в данные активного
носителя.
"""
import math
import os
import time

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QFileDialog, QListWidgetItem, QMessageBox,
                             QTableWidgetItem)

from constants import (ADD_TRACE_MODE, TRACE_ACC, TRACE_HOLD, TRACE_OFF,
                       TRACE_ON)
from function import resource_path
from gui.mixins.methods.method3 import _M3_TITLE

_CENTER = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
# --- автомат измерений по списку -------------------------------------------

_M3_SND_FRAMES = 10         # накоплений на пакет (развитки прибора)
_M3_SND_CF_WAIT_MS = 1500   # выдержка после перестройки пары приборов
_M3_SND_AUD_WAIT_MS = 400   # выдержка после смены спана
_M3_SND_AUD_ON_WAIT_MS = 1200  # выдержка после ВКЛЮЧЕНИЯ звука: открытие
# звукового потока и вывод тона на устройство идут дольше команды —
# первый кадр пакета не должен ловить разгон тона
_M3_SND_STALL_MS = 5000     # watchdog: кадры не приходят дольше — стоп
_M3_SND_CORE_FRAC = 0.30


class Method3MeasMixin:
    """Миксин: секция «Метод измерений 3» — измерения по списку."""

    def _m3_snd_delete_requested(self) -> None:
        """Delete в списке частот: удалить носитель и его данные.

        Вне прогона «Запуск» (замок _m3_snd_seq). Носитель удаляется
        из списка и словаря данных; данные остальных носителей не
        трогаются — ключом данных служит частота, индексы не важны.
        Если удалён активный носитель, активным становится соседний
        (следующий, у конца — предыдущий), иначе активность снимается.
        """
        if self._m3_snd_seq is not None:
            return
        row = self._m3_sounds_list.currentRow()
        if not 0 <= row < len(self._m3_carriers):
            return
        freq = self._m3_carriers[row]
        if QMessageBox.question(
                self, 'Удаление частоты',
                f'Удалить частоту {self._m1_fmt_mhz(freq)} МГц '
                'и результаты её измерений?') \
                is not QMessageBox.StandardButton.Yes:
            return

        del self._m3_carrier_data[freq]
        was_active = self._m3_active_carrier == freq
        self._m3_sounds_list.takeItem(row)
        del self._m3_carriers[row]

        if not self._m3_carriers:
            self._m3_active_carrier = None
            self._m3_fill_sounds_table(None)
            return
        # Активный носитель: соседний на месте удалённого, у конца —
        # предыдущий; если удаляли неактивный — активность сохранена
        if was_active:
            self._m3_active_carrier = self._m3_carriers[min(
                row, len(self._m3_carriers) - 1)]
            self._m3_sounds_list.setCurrentRow(
                min(row, self._m3_sounds_list.count() - 1))

    def _m3_snd_list_double_clicked(self, item) -> None:
        """Двойной клик по частоте списка: выделить и перестроить.

        Строка становится текущей — таблица звуков показывает данные
        этого носителя, частота уходит в tb_freq_sin. Анализатор
        перестраивается на фактическую частоту из UserRole + 1 (её
        пишет «В измерения» из таблицы результатов; при отсутствии —
        номинал из UserRole). Генератор ВЧ — на номинальную частоту,
        через штатный обработчик rf_freq. Вне сканирования (_m3_seq)
        и прогона измерений (_m3_snd_seq).
        """
        if self._m3_seq is not None or self._m3_snd_seq is not None:
            return
        row = self._m3_sounds_list.row(item)
        if row < 0:
            return
        self._m3_sounds_list.setCurrentRow(row)
        f_nom = item.data(Qt.ItemDataRole.UserRole)
        if f_nom is None:
            f_nom = self._m3_parse_cell(item)
        if f_nom is None:
            return
        f_actual = item.data(Qt.ItemDataRole.UserRole + 1)
        if f_actual is None:
            f_actual = f_nom
        self._send_cmd(f'set_cf:{f_actual * 1e6:.0f}')
        self.on_rfgen_freq_changed(f_nom * 1e6)

    @staticmethod
    def _m3_read_freq_file(path: str) -> list[float] | None:
        """Файл списка частот: одно число в строке (МГц).

        Первая строка может быть текстовой (заголовок) — игнорируется;
        в остальных ровно одно числовое значение. Нечисловая строка
        после первой — отказ без частичной загрузки. Кодировка:
        utf-8, при сбое — cp1251. Возврат None — брак/отмена.
        """
        try:
            try:
                with open(path, encoding='utf-8') as f:
                    lines = f.read().splitlines()
            except UnicodeDecodeError:
                with open(path, encoding='cp1251') as f:
                    lines = f.read().splitlines()
        except OSError as exc:
            QMessageBox.warning(None, 'Загрузка файла',
                                f'Файл не читается:\n{exc}')
            return None
        rows = []
        for i, ln in enumerate(lines):
            txt = ln.strip()
            if not txt:
                continue
            try:
                v = float(txt.replace(',', '.'))
            except ValueError:
                if i == 0:
                    continue   # строка-заголовок
                QMessageBox.warning(
                    None, 'Загрузка файла',
                    f'Строка {i + 1}: ожидалось одно числовое значение.\n'
                    f'Содержимое строки: {txt!r}\nЗагрузка прервана.')
                return None
            if math.isfinite(v) and v > 0:
                rows.append(v)
            else:
                QMessageBox.warning(
                    None, 'Загрузка файла',
                    f'Строка {i + 1}: значение должно быть '
                    f'положительным числом.\n'
                    f'Содержимое строки: {txt!r}\nЗагрузка прервана.')
                return None
        return rows

    def _m3_to_meas_clicked(self) -> None:
        """«В измерения»: частота выделенной строки результатов —
        новым носителем в список.

        Нет выделения — сообщение; частота уже в списке — сообщение
        об ошибке, дубликат не создаётся. Добавленный носитель
        выделяется — таблица сразу показывает его результаты.
        UserRole элемента — номинальная частота (текст столбца 0);
        UserRole + 1 — фактический пик из UserRole таблицы (двойной
        клик уводит анализатор на фактическую частоту, генератор —
        на номинальную). Для носителей из файла фактической нет —
        обе частоты совпадают.
        """
        if self._m3_snd_seq is not None:
            return
        rows = sorted({i.row() for i in self._m3_results.selectedIndexes()})
        if len(rows) != 1:
            QMessageBox.information(
                self, _M3_TITLE,
                'Выделите одну строку в результатах сканирования.')
            return
        it = self._m3_results.item(rows[0], 0)
        freq = self._m3_parse_cell(it)
        if freq is None:
            return
        if freq in self._m3_carriers:
            QMessageBox.warning(
                self, _M3_TITLE,
                f'Частота {self._m1_fmt_mhz(freq)} МГц '
                'уже есть в списке.')
            return
        self._m3_carriers.append(freq)
        self._m3_carrier_data[freq] = [[None, None]
                                       for _ in self._m3_sounds]
        lst_item = QListWidgetItem(self._m1_fmt_mhz(freq))
        lst_item.setData(Qt.ItemDataRole.UserRole, freq)
        f_actual = it.data(Qt.ItemDataRole.UserRole) \
            if it is not None else None
        if f_actual is not None:
            lst_item.setData(Qt.ItemDataRole.UserRole + 1, f_actual)
        self._m3_sounds_list.addItem(lst_item)
        self._m3_sounds_list.setCurrentRow(self._m3_sounds_list.count() - 1)

    def _m3_snd_play_clicked(self) -> None:
        """Кнопка «Запуск»: автомат измерений по списку носителей.

        Повторный клик по кнопке останавливает прогон. Для каждого
        носителя: анализатор — на фактическую частоту (UserRole+1, при
        отсутствии — номинал), поисковый пинг ставит пик несущей в центр;
        генератор ВЧ — на номинал через штатный обработчик rf_freq.
        Далее по каждой строке таблицы звуков: спан анализатора — 5·F,
        частота звука — в tb_freq_sin (герцы). Сначала пакет Трассы 2
        (звук выключен): среднее ядра полосы 4·RBW на отстройке ±F —
        в третий столбец; затем пакет Трассы 1 (звук включён): максимум
        ядра той же полосы — во второй. Накопление и отрисовку ведут
        штатные буферы трасс (как в методах 1 и 2), прибор — Clear Write.
        """
        if self._m3_snd_seq is not None:
            self._m3_snd_stop_clicked()
            return
        if self._m3_seq is not None:
            QMessageBox.information(self, _M3_TITLE,
                                    'Идёт сканирование — дождитесь окончания.')
            return
        if not self._m3_carriers:
            QMessageBox.information(self, _M3_TITLE,
                                    'Список частот пуст.')
            return
        if not self._m3_sounds:
            QMessageBox.information(self, _M3_TITLE,
                                    'Таблица звуков пуста.')
            return
        if getattr(self, '_rfgen', None) is None or not self._rfgen_out_on:
            QMessageBox.information(
                self, _M3_TITLE,
                'Подключите генератор ВЧ и включите его RF-выход.')
            return

        # RBW: полоса 4·RBW и ядро 30 % считаются по ней — тот же
        # источник, что у _m3_point_delta скана
        rbw_hz = getattr(self, '_rbw_hz', None)
        if rbw_hz is None or rbw_hz <= 0:
            QMessageBox.information(self, _M3_TITLE,
                                    'Не удалось определить RBW анализатора.')
            return

        # Триггер-режим: микрофон жив и триггерная частота не совпадает
        # ни с одной звуковой таблицы — иначе собственный тон триггернёт
        # прогон (когерентность на совпадающей частоте проходит)
        trig = getattr(self, '_trig', None)
        self._m3_snd_trig = (trig is not None and trig.alive
                             and self.check_acoustic_trig.isChecked())
        if self._m3_snd_trig:
            ftrig = trig.freq_hz
            clash = [f'{f:g} Гц' for f in self._m3_sounds
                     if abs(f - ftrig) < 10]
            if clash:
                QMessageBox.warning(
                    self, _M3_TITLE,
                    f'Триггерная частота {ftrig:g} Гц совпадает со '
                    f'звуковой ({", ".join(clash)}).\n'
                    'Смените триггерную частоту — прогон отменён.')
                return

        ans = QMessageBox.question(
            self, _M3_TITLE,
            f'Измерить {len(self._m3_carriers)} носителей '
            f'по {len(self._m3_sounds)} звуков?\n'
            'Существующие результаты будут перезаписаны.')
        if ans != QMessageBox.StandardButton.Yes:
            return

        # НЧ: прогон полностью владеет звуком. Звучавший до прогона
        # сигнал гасится и восстанавливается по завершении
        self._m3_singen_restore = self._singen_playing
        self._m3_snd_singen_freq_restore = self.tb_freq_sin.value()
        if self._singen_playing:
            self.but_sound_on.setChecked(False)
            self.on_singen_output_changed(False)

        # Полосы «Линии»: включаются на время прогона, как при скане;
        # исходное состояние чекбокса восстановит финиш
        sec = getattr(self, 'sec_method_3', None)
        if sec is not None:
            self._m3_sin_restore = \
                sec.widgets['check_line_sin'].isChecked()
            sec.widgets['check_line_sin'].setChecked(True)

        self._m3_snd_span_restore = self._freq_text_to_hz(self.label_span)

        self._results_expand()

        seq = {
            'carriers': list(self._m3_carriers),
            'ci': 0, 'si': 0,
            'phase': 'ping_wait',
            'bf': None,
            'stamp': time.monotonic(),
            'rbw_hz': rbw_hz,
            'single': False,    # Single включается перед первым пакетом
            # Режимы трасс на время прогона — прогону, вернёт _m3_snd_finish
            'trc_saved': {t: (getattr(self, f'trc_{t}_on').currentText(),
                              getattr(self, f'trc_{t}_acc').currentText())
                          for t in (1, 2)},
            'acc_kind': ADD_TRACE_MODE.get(
                self.combo_trace_acc.currentText().strip()),
            'first': True,   # первая фаза 'off' ждёт стартового сигнала
        }
        self._m3_snd_seq = seq
        self._send_cmd('trace_acc_set:Clear Write')

        # Watchdog: лимит затишья — минимум 5 с, при длинном sweeptime —
        # до трёх развёрток
        wd_ms = _M3_SND_STALL_MS
        st = self._m3_sweeptime_sec()
        if st is not None:
            wd_ms = max(wd_ms, int(st * 1000 * 3) + 1000)
        seq['stall_ms'] = wd_ms
        seq['wd'] = QTimer(self)
        seq['wd'].setInterval(wd_ms)
        seq['wd'].timeout.connect(self._m3_snd_watchdog)
        seq['wd'].start()

        self._trace_worker.state_ready.connect(self._m3_snd_on_frame)
        self._trace_worker.sweeps_done.connect(self._m3_snd_on_sweeps_done)
        if self._m3_snd_trig:
            trig.trigger_fired.connect(self._m3_snd_on_trigger)
        self._ensure_unpaused()
        self._m3_snd_lock_ui(True)
        self._m3_snd_carrier(0)

    def _m3_snd_stop_clicked(self) -> None:
        """Стоп прогона — тот же эффект, что повторный клик по «Запуск»."""
        if self._m3_snd_seq is None:
            return
        self._m3_snd_finish(done=False)

    def _m3_snd_carrier(self, ci: int) -> None:
        """Перестроить пару приборов на носитель ci и уточнить центр.

        Строка списка становится текущей — таблица звуков сразу
        показывает данные носителя. Анализатор — как при двойном клике:
        фактическая частота из UserRole + 1 (при отсутствии — номинал),
        генератор ВЧ — номинал через rf_freq. Трасса 1 — ON с чистым
        буфером (живая кривая под пингом), Трасса 2 — OFF. После
        выдержки — поисковый пинг: пик трассы становится центром
        анализатора, чтобы боковые полосы легли точно на тона.
        """
        seq = self._m3_snd_seq
        f_nom = seq['carriers'][ci]
        item = self._m3_sounds_list.item(ci)
        self._m3_sounds_list.setCurrentRow(ci)
        self._m3_fill_sounds_table(f_nom)
        f_actual = item.data(Qt.ItemDataRole.UserRole + 1) \
            if item is not None else None
        if f_actual is None:
            f_actual = f_nom
        seq['cf_hz'] = f_actual * 1e6
        seq['phase'] = 'ping_wait'   # попутные кадры от set_cf — мимо
        self._m3_snd_set_trace(1, TRACE_ON)
        self._acc_clear(1)
        self._m3_snd_set_trace(2, TRACE_OFF)
        self._acc_clear(2)
        self._send_cmd(f'set_cf:{seq["cf_hz"]:.0f}')
        self.on_rfgen_freq_changed(f_nom * 1e6)
        seq['si'] = 0
        QTimer.singleShot(_M3_SND_CF_WAIT_MS,
                          lambda: self._m3_snd_ping_ready(seq))

    def _m3_snd_ping_ready(self, seq) -> None:
        """Выдержка носителя истекла: фаза пинга, уточнение центра.

        В Continuous кадры идут потоком; в Single (со второго носителя)
        кадр добирается явной развёрткой sweep_batch:1. Защита
        seq is self._m3_snd_seq — как в _m3_first_ping скана: за паузу
        прогон могли остановить и запустить заново.
        """
        if seq is None or seq is not self._m3_snd_seq:
            return
        seq['tries'] = 0
        seq['phase'] = 'ping'
        seq['stamp'] = time.monotonic()
        if seq.get('single'):
            self._m3_snd_batch(1)

    def _m3_snd_start_sound(self) -> None:
        """Фаза «звук выключен» для текущей строки таблицы звуков.

        Спан анализатора — 5·F, частота звука — в поле НЧ (герцы), звук
        выключен. Пакет off стартует не по таймеру, а по первому кадру
        с подтверждённым центром и полным окном 5·F: команда set_span
        доходит до прибора раньше развёртки, и сетка кадра — единственный
        честный признак нового окна. В Single кадр добирается
        sweep_batch:1.
        """
        seq = self._m3_snd_seq
        seq['phase'] = 'span_wait'
        seq['side'] = None
        seq['tries'] = 0
        f_snd = self._m3_sounds[seq['si']]   # герцы
        seq['span_hz'] = f_snd * 5.0
        self._send_cmd(f'set_span:{f_snd * 5.0:.0f}')
        self._m3_snd_audio_freq(f_snd)
        self._m3_snd_audio_output(False)
        seq['stamp'] = time.monotonic()
        if seq.get('single'):
            self._m3_snd_batch(1)

    def _m3_snd_after(self, kind: str) -> None:
        """Отложенный переход фазы; после останова таймеры игнорируются."""
        seq = self._m3_snd_seq
        if seq is None:
            return
        seq['stamp'] = time.monotonic()
        if kind == 'cf':
            self._m3_snd_start_sound()

    def _m3_snd_start_packet(self, phase: str) -> None:
        """Начать пакет фазы: 'off' — Трасса 2 (звук выключен),
        'on' — Трасса 1 (звук включён).

        Измеряемая трасса включается (ON) с чистым буфером; у 'off'
        Трасса 1 гасится (OFF), у 'on' Трасса 2 остаётся в Hold — её
        кривая «выкл» видна на графике рядом с измеряемой. Развёртка —
        Single с явной пачкой sweep_batch:n: темп накопления задаёт
        sweeptime прибора. Режим накопления буфера — как выбран
        в общем комбобоксе накопления.
        """
        seq = self._m3_snd_seq
        seq['tries'] = 0
        seq['stamp'] = time.monotonic()
        self._m3_snd_set_single()
        if phase == 'off':
            seq['phase'] = 'sweep_off'
            self._m3_snd_set_trace(1, TRACE_OFF)
            self._acc_clear(1)
            self._m3_snd_set_trace(2, TRACE_ON)
            self._acc_clear(2)
            trc = 2
        else:
            seq['phase'] = 'sweep_on'
            self._m3_snd_set_trace(2, TRACE_HOLD)
            self._m3_snd_set_trace(1, TRACE_ON)
            self._acc_clear(1)
            trc = 1
        if seq.get('acc_kind') is not None:
            self._acc_entries()[trc]['kind'] = seq['acc_kind']
        self._m3_acc_prog.start(_M3_SND_FRAMES)
        if getattr(self, '_m3_snd_trig', False):
            # Триггер-режим: развёртки идут потоком batch:1, фазу
            # завершает внешний сигнал (см. _m3_snd_on_trigger).
            # 'off' первой строки: накопление начнётся по стартовому
            # сигналу (trig_on=False); 'on' и последующие 'off' —
            # накопление идёт с мгновения старта фазы
            seq['trig_end'] = False
            if phase == 'off':
                seq['trig_on'] = not seq.pop('first', False)
            else:
                seq['trig_on'] = True
            seq['packet_id'] = self._m3_snd_batch(1)
            return
        seq['packet_id'] = self._m3_snd_batch(_M3_SND_FRAMES)

    def _m3_snd_set_trace(self, t: int, mode: str) -> None:
        """Режим трассы t без побочных сигналов комбобокса.

        blockSignals: программная смена режима не должна сбрасывать
        буферы и трогать маркеры (конвенция метода 2); легенду
        обновляем вручную.
        """
        combo = getattr(self, f'trc_{t}_on')
        combo.blockSignals(True)
        combo.setCurrentText(mode)
        combo.blockSignals(False)
        self._update_acc_legend()

    def _m3_snd_batch(self, n: int) -> int:
        """Отправить пакет развёрток; вернуть его порядковый номер.

        sweeps_done воркер шлёт на каждый пакет, в том числе на
        служебные batch:1 фаз ожидания — их done прилетает уже в фазе
        пакета. Поэтому чтение буфера открывается только по done того
        пакета, чей номер записан в seq['packet_id'].
        """
        seq = self._m3_snd_seq
        seq['batch'] = seq.get('batch', 0) + 1
        self._trace_worker.send_command(f'sweep_batch:{n}')
        return seq['batch']

    def _m3_snd_on_sweeps_done(self) -> None:
        """Пачка развёрток отработана: фаза чтения буфера."""
        seq = self._m3_snd_seq
        if seq is None:
            return
        seq['seen'] = seq.get('seen', 0) + 1
        if seq.get('packet_id') is None or seq['seen'] != seq['packet_id']:
            return   # done служебного или предыдущего пакета — мимо
        seq['packet_id'] = None   # потреблён — повторный done не сработает
        if getattr(self, '_m3_snd_trig', False):
            if seq['phase'] == 'sweep_off':
                if seq.get('trig_end'):
                    seq['phase'] = 'read_off'
                else:
                    seq['packet_id'] = self._m3_snd_batch(1)
            elif seq['phase'] == 'sweep_on':
                if seq.get('trig_end'):
                    seq['phase'] = 'read_on'
                else:
                    seq['packet_id'] = self._m3_snd_batch(1)
            return
        if seq['phase'] == 'sweep_off':
            seq['phase'] = 'read_off'
        elif seq['phase'] == 'sweep_on':
            seq['phase'] = 'read_on'

    def _m3_snd_on_trigger(self) -> None:
        """Внешний акустический сигнал — границы фаз триггер-режима.

        Детектор слушает всегда, автомат принимает сигнал только в фазах
        накопления: остальные фазы (ping, span_wait, паузы) сигнал мимо.
        Первый сигнал прогона стартует накопление 'off' (сброс буфера:
        до него копился мусор периода ожидания); каждый следующий
        заканчивает текущую фазу — доигрывает последняя развёртка, её
        done переводит фазу в чтение, дальше цепочка идёт сама.
        """
        seq = self._m3_snd_seq
        if seq is None or not getattr(self, '_m3_snd_trig', False):
            return
        if seq['phase'] not in ('sweep_off', 'sweep_on'):
            return
        seq['stamp'] = time.monotonic()
        if not seq.get('trig_on'):
            # Стартовый сигнал: буфер чист, накопление начато
            seq['trig_on'] = True
            self._acc_clear(2 if seq['phase'] == 'sweep_off' else 1)
            return
        if not seq.get('trig_end'):
            # Конечный сигнал: больше развёрток не посылаем — их
            # доигранный done уведёт фазу в чтение
            seq['trig_end'] = True

    def _m3_snd_set_single(self) -> None:
        """Развёртка в Single — один раз на прогон, перед первой пачкой.

        Кадры фаз on/off идут только по явным развёрткам sweep_batch:1:
        темп накопления задаёт время развёртки прибора, а не темп
        Continuous — 10 накоплений остаются 10 развёртками при любом
        спане.
        """
        seq = self._m3_snd_seq
        if seq.get('single'):
            return
        self._send_cmd('sweep_mode:single')
        self._set_checked(self.radio_single, True)
        self._set_checked(self.radio_count, False)
        self._update_sweep_init()
        seq['single'] = True

    def _m3_snd_on_frame(self, state) -> None:
        """Полные кадры ведут фазы прогона (quick-кадры — мимо).

        'ping': пик трассы — в центр анализатора. 'span_wait': кадр
        с подтверждённым центром и полным окном 5·F открывает пакет off
        (смена спана доходит до прибора позже команды — фактическая
        сетка кадра честно показывает окно развёртки). 'sweep_*': кадры
        пакета копят буфер, сами для машины не действия.
        'read_off'/'read_on': первый полный кадр после пакета — буфер
        готов, значение пишется в таблицу.
        """
        seq = self._m3_snd_seq
        if seq is None:
            return
        bf = getattr(state, 'freqs', None)
        lv = getattr(state, 'levels', None)
        if bf is None or lv is None or not len(bf) or not len(lv):
            return   # quick-кадр или пустой кадр — для фаз не годится
        if seq['phase'] == 'ping':
            self._m3_snd_ping_frame(state, seq)
            return
        if seq['phase'] == 'span_wait':
            seq['stamp'] = time.monotonic()
            bf, levels = self._m3_snd_frame_arrays(state)
            if bf is None or levels is None \
                    or not self._m3_center_confirmed(state, seq['cf_hz']) \
                    or not np.isfinite(levels).any() \
                    or (seq.get('span_hz') is not None
                        and float(bf[-1] - bf[0]) < seq['span_hz'] * 0.95):
                seq['tries'] = seq.get('tries', 0) + 1
                if seq['tries'] > 8:
                    QMessageBox.warning(
                        self, _M3_TITLE,
                        'Анализатор не перестроился — прогон остановлен.')
                    self._m3_snd_finish(done=False)
                    return
                if seq.get('single'):
                    self._m3_snd_batch(1)
                return
            self._m3_snd_start_packet('off')
            return
        if seq['phase'] in ('sweep_off', 'sweep_on'):
            seq['stamp'] = time.monotonic()
            self._m3_acc_prog.step()
            return
        if seq['phase'] == 'read_off':
            seq['stamp'] = time.monotonic()
            freqs, levels = self._trace_data_for_peak(3)
            if freqs is None or levels is None or not len(levels):
                return
            seq['phase'] = 'pause_off'
            seq['bf'] = np.asarray(freqs, dtype=float)
            value = self._m3_snd_core_value(
                np.asarray(levels, dtype=float), 'off', seq)
            self._m3_snd_write_cell(2, value)
            self._m3_snd_set_trace(2, TRACE_HOLD)
            self._m3_snd_audio_output(True)
            QTimer.singleShot(_M3_SND_AUD_ON_WAIT_MS,
                              lambda: self._m3_snd_start_packet('on'))
            return
        if seq['phase'] == 'read_on':
            seq['stamp'] = time.monotonic()
            freqs, levels = self._trace_data_for_peak(2)
            if freqs is None or levels is None or not len(levels):
                return
            seq['phase'] = 'pause_on'
            seq['bf'] = np.asarray(freqs, dtype=float)
            value = self._m3_snd_core_value(
                np.asarray(levels, dtype=float), 'on', seq)
            self._m3_snd_write_cell(1, value)
            self._m3_snd_set_trace(1, TRACE_HOLD)
            self._m3_snd_audio_output(False)
            self._m3_snd_next()

    def _m3_snd_ping_frame(self, state, seq: dict) -> None:
        """Кадр фазы 'ping': несущий пик — в центр анализатора.

        Центр не подтвердился или трасса пуста — повторная развёртка
        (в Continuous — просто ждать следующий кадр); лимит 8 — идём
        с прежним центром, не останавливая прогон. Пик найден — set_cf
        на него, seq['cf_hz'] обновляется: боковые полосы и область
        ядра отсчитываются от фактической несущей. Выдержка — на оседание
        перестройки, кадры фазы 'ping_wait' отбрасываются.
        """
        seq['stamp'] = time.monotonic()
        if not self._m3_center_confirmed(state, seq['cf_hz']):
            seq['tries'] = seq.get('tries', 0) + 1
            if seq['tries'] > 8:
                self._m3_snd_ping_done(seq)
                return
            if seq.get('single'):
                self._trace_worker.send_command('sweep_batch:1')
            return
        bf, levels = self._m3_snd_frame_arrays(state)
        if bf is None or levels is None or not np.isfinite(levels).any():
            seq['tries'] = seq.get('tries', 0) + 1
            if seq['tries'] > 8:
                self._m3_snd_ping_done(seq)
                return
            if seq.get('single'):
                self._trace_worker.send_command('sweep_batch:1')
            return
        seq['tries'] = 0
        i = int(np.nanargmax(levels))
        seq['cf_hz'] = float(bf[i])
        seq['phase'] = 'ping_wait'
        self._send_cmd(f'set_cf:{seq["cf_hz"]:.0f}')
        QTimer.singleShot(_M3_SND_CF_WAIT_MS,
                          lambda: self._m3_snd_after('cf'))

    def _m3_snd_ping_done(self, seq: dict) -> None:
        """
        Пинг не удался — идти с прежним центром
        (прогон не останавливаем)."""
        seq['phase'] = 'ping_wait'
        QTimer.singleShot(_M3_SND_CF_WAIT_MS,
                          lambda: self._m3_snd_after('cf'))

    def _m3_snd_frame_arrays(self, state) -> tuple[np.ndarray | None,
                                                   np.ndarray | None]:
        """Частоты (Гц) и уровни кадра — та же выборка, что в скане."""
        bf = getattr(state, 'freqs', None)
        levels = getattr(state, 'levels', None)
        if bf is None or levels is None or not len(bf) or not len(levels):
            return None, None   # quick-кадр или пустой кадр — мимо
        levels = self._m3_clean_levels(np.asarray(levels, dtype=float))
        if levels.size == 0:
            return None, None
        return np.asarray(bf, dtype=float), levels

    def _m3_snd_core_value(self, levels: np.ndarray, phase: str,
                           seq: dict) -> float:
        """Уровень боковой полосы из буфера трассы.

        Полосы — по одной на сторону: центр cf ± F (частота звука из
        tb_freq_sin), полная ширина 4·RBW, ядро — центральные 30 %.
        Фаза 'off' (в буфере Трассы 2): рабочая сторона — максимум ядра
        среди левой и правой полос (запоминается в seq['side']), её
        среднее — в третий столбец. Фаза 'on' (в буфере Трассы 1):
        максимум ядра полосы той же стороны — во второй столбец.
        """
        fc = seq['cf_hz']
        fs_hz = self.tb_freq_sin.value()
        half = 2.0 * seq['rbw_hz']
        core_half = half * _M3_SND_CORE_FRAC
        bf = seq.get('bf')
        if bf is None:
            return float('nan')

        def band_core(sign: float) -> tuple[np.ndarray, float] | None:
            """Ядро полосы стороны sign: (значения, максимум) или None."""
            fc_sb = fc + sign * fs_hz
            sel = np.abs(bf - fc_sb) <= half
            if not sel.any():
                return None
            lv = levels[sel]
            sub = bf[sel]
            ok = np.isfinite(lv)
            if not ok.any():
                return None
            lv, sub = lv[ok], sub[ok]
            incore = np.abs(sub - fc_sb) <= core_half
            core = lv[incore] if incore.any() \
                else lv[[int(np.argmin(np.abs(sub - fc_sb)))]]
            core = core[np.isfinite(core)]
            if core.size == 0:
                return None
            return core, float(core.max())

        if phase == 'off':
            best = None   # (core-массив, максимум, знак стороны)
            for sign in (-1.0, 1.0):
                res = band_core(sign)
                if res is None:
                    continue
                core, vmax = res
                if best is None or vmax > best[1]:
                    best = (core, vmax, sign)
            if best is None:
                return float('nan')
            seq['side'] = best[2]
            return float(best[0].mean())
        # Фаза 'on': та же полоса (та же сторона), что выбрала off
        sign = seq.get('side')
        res = band_core(sign) if sign is not None else None
        if res is None:
            for s in (-1.0, 1.0):
                res = band_core(s)
                if res is not None:
                    break
        if res is None:
            return float('nan')
        return res[1]

    def _m3_snd_write_cell(self, col: int, value: float) -> None:
        """Записать один результат: в данные носителя и ячейку таблицы.

        col: 1 — второй столбец (звук включён), 2 — третий (выключен).
        Запись под глушителем: itemChanged не должен трактовать её как
        пользовательскую правку. NaN/None — пустая ячейка.
        """
        seq = self._m3_snd_seq
        f_nom = seq['carriers'][seq['ci']]
        self._m3_carrier_data[f_nom][seq['si']][col - 1] = value
        t = self._m3_sounds_table
        if 0 <= seq['si'] < t.rowCount():
            self._m3_suppress = True
            txt = '' if value is None or value != value else f'{value:.1f}'
            it = t.item(seq['si'], col)
            if it is None:
                it = QTableWidgetItem()
                it.setTextAlignment(_CENTER)
                t.setItem(seq['si'], col, it)
            it.setText(txt)
            self._m3_suppress = False

    def _m3_snd_next(self) -> None:
        """Следующий звук или следующий носитель; конец списка — финиш."""
        seq = self._m3_snd_seq
        seq['si'] += 1
        if seq['si'] < len(self._m3_sounds):
            self._m3_snd_start_sound()
            return
        seq['ci'] += 1
        if seq['ci'] < len(seq['carriers']):
            self._m3_snd_carrier(seq['ci'])
            return
        self._m3_snd_finish(done=True)

    def _m3_snd_finish(self, done: bool) -> None:
        """Финиш прогона: погасить звук, снять замок, вернуть настройки."""
        seq = self._m3_snd_seq
        if seq is None:
            return
        self._m3_snd_seq = None
        worker = self._trace_worker
        if worker is not None:
            for sig, slot in ((worker.state_ready, self._m3_snd_on_frame),
                              (worker.sweeps_done,
                               self._m3_snd_on_sweeps_done)):
                try:
                    sig.disconnect(slot)
                except TypeError:
                    pass   # не был подключён — не страшно
        if getattr(self, '_m3_snd_trig', False):
            trig = getattr(self, '_trig', None)
            if trig is not None:
                try:
                    trig.trigger_fired.disconnect(self._m3_snd_on_trigger)
                except TypeError:
                    pass
        self._m3_snd_trig = False
        wd = seq.get('wd')
        if wd is not None:
            wd.stop()
        self._m3_acc_prog.finish()
        self._m3_snd_lock_ui(False)
        self._send_cmd('sweep_mode:cont')
        self._set_checked(self.radio_count, True)
        self._set_checked(self.radio_single, False)
        self._update_sweep_init()
        self._m3_snd_audio_output(False)
        # Режим накопления прибора — вернуть по общему комбобоксу
        code = TRACE_ACC.get(self.combo_trace_acc.currentText().strip())
        if code:
            self._send_cmd(f'trace_acc_set:{code}')
        # Трассы — вернуть то, что было до прогона; буферы очистить
        for t, (on_txt, acc_txt) in seq['trc_saved'].items():
            self._m3_snd_set_trace(t, on_txt)
            getattr(self, f'trc_{t}_acc').setCurrentText(acc_txt)
            self._acc_clear(t)
        self._update_acc_legend()
        # Восстановить то, что было до прогона: спан и НЧ
        restore = getattr(self, '_m3_snd_span_restore', None)
        if restore is not None:
            self._send_cmd(f'set_span:{restore:.0f}')
        self._m3_snd_span_restore = None
        f_snd = getattr(self, '_m3_snd_singen_freq_restore', None)
        if f_snd is not None:
            self.tb_freq_sin.setValue(f_snd)
        self._m3_snd_singen_freq_restore = None
        sec = getattr(self, 'sec_method_3', None)
        if sec is not None \
                and getattr(self, '_m3_sin_restore', None) is not None:
            sec.widgets['check_line_sin'].setChecked(self._m3_sin_restore)
        self._m3_sin_restore = None
        if self._m3_singen_restore:
            self._m3_snd_audio_output(True)
        self._m3_singen_restore = None

    def _m3_snd_watchdog(self) -> None:
        """Кадры не приходят дольше _M3_SND_STALL_MS — остановить прогон.

        Метка seq['stamp'] обновляется на каждом кадре и каждой смене
        фазы, поэтому выдержки не считаются затишьем.
        """
        seq = self._m3_snd_seq
        if seq is None:
            return
        if time.monotonic() - seq['stamp'] > seq['stall_ms'] / 1000:
            QMessageBox.warning(
                self, _M3_TITLE,
                'Анализатор перестал передавать кадры — прогон остановлен.')
            self._m3_snd_finish(done=False)

    def _m3_snd_lock_ui(self, locked: bool) -> None:
        """Замок на время прогона: скан-контролы, список, таблица, кнопки.

        Кнопка «Запуск» остаётся активной — она же «Стоп»: иконка
        меняется play.png ↔ stop.png без надписей.
        """
        self._m3_seq_lock_ui(locked)
        self._set_analyzer_controls_enabled(not locked)
        self.plotWidget.setMouseEnabled(x=not locked)
        self._m3_sounds_list.setEnabled(not locked)
        self._m3_sounds_table.setEnabled(not locked)
        self._m3_snd_btn_open.setEnabled(not locked)
        self._m3_snd_btn_save.setEnabled(not locked)
        self._m3_snd_btn_clear.setEnabled(not locked)
        self.but_sound_on.setEnabled(not locked)
        self._m3_snd_btn_play.setIcon(QIcon(resource_path(
            'gui/icons/stop.png' if locked else 'gui/icons/play.png')))
        self._m3_snd_btn_play.setToolTip(
            'Остановить прогон измерений' if locked
            else 'Запуск измерения по списку')
        for name in ('tb_trig_freq', 'tb_trig_thr', 'but_trig_check',
                     'check_acoustic_trig'):
            w = getattr(self, name, None)
            if w is not None:
                w.setEnabled(not locked)

    def _m3_snd_audio_freq(self, hz: float) -> None:
        """Частота звука — в поле tb_freq_sin: сигнал поля ведёт
        генератор НЧ тем же путём, что ручной ввод."""
        self.tb_freq_sin.setValue(hz)

    def _m3_snd_audio_output(self, on: bool) -> None:
        """Вкл/выкл НЧ — как кнопка «Вкл»: визуал кнопки + обработчик.

        clicked от программного setChecked не срабатывает — обработчик
        зовём явно (конвенция SingenMixin).
        """
        self.but_sound_on.setChecked(on)
        self.on_singen_output_changed(on)

    def _m3_snd_save_freq_clicked(self) -> None:
        """«Сохранить частоту» — заглушка."""

    def _m3_snd_save_all_clicked(self) -> None:
        """«Сохранить все» — заглушка."""

    def _m3_snd_open_clicked(self) -> None:
        """Открыть txt со списком частот: заменить или дополнить список.

        Если в списке уже есть частоты — диалог: «Заменить», «Добавить»
        или «Отмена». Замена стирает носители и их данные измерений;
        добавление вливает только новые частоты — дубликаты и файла,
        и списка пропускаются. После замены активен первый носитель,
        после добавления — первый из добавленных.
        """
        path, _ = QFileDialog.getOpenFileName(
            self, 'Загрузка списка', self.work_dir(),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        freqs = self._m3_read_freq_file(path)
        if freqs is None:
            return
        if not freqs:
            QMessageBox.information(
                self, 'Загрузка списка',
                'В файле нет частот — список не изменён.')
            return

        replace = True
        if self._m3_carriers:
            box = QMessageBox(self)
            box.setWindowTitle('Загрузка списка')
            box.setText('В списке уже есть частоты. Заменить их '
                        'частотами из файла или добавить к имеющимся?')
            b_replace = box.addButton(
                'Заменить', QMessageBox.ButtonRole.YesRole)
            b_add = box.addButton(
                'Добавить', QMessageBox.ButtonRole.NoRole)
            box.addButton('Отмена', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is b_add:
                replace = False
            elif box.clickedButton() is not b_replace:
                return   # «Отмена»: список не трогаем

        self._m3_suppress = True
        first_new_row = None
        added: list[float] = []
        skipped: list[float] = []
        if replace:
            self._m3_sounds_list.clear()
            self._m3_carriers = []
            self._m3_carrier_data = {}
        for f in freqs:
            if f in self._m3_carriers:
                if f not in skipped:
                    skipped.append(f)
                continue
            self._m3_carriers.append(f)
            self._m3_carrier_data[f] = [[None, None]
                                        for _ in self._m3_sounds]
            lst_item = QListWidgetItem(self._m1_fmt_mhz(f))
            lst_item.setData(Qt.ItemDataRole.UserRole, f)
            self._m3_sounds_list.addItem(lst_item)
            added.append(f)
            if first_new_row is None:
                first_new_row = self._m3_sounds_list.count() - 1
        self._m3_suppress = False

        if replace:
            if self._m3_carriers:
                self._m3_sounds_list.setCurrentRow(0)
            else:
                self._m3_active_carrier = None
                self._m3_fill_sounds_table(None)
        elif first_new_row is not None:
            self._m3_sounds_list.setCurrentRow(first_new_row)

        if skipped:
            # Столбик частот — в порядке следования в файле,
            # без повторов (в файле могут быть дублей и по две)
            lines = '\n'.join(f'  {self._m1_fmt_mhz(f)}' for f in skipped)
            head = ('Пропущены частоты, уже имеющиеся в списке:\n'
                    if self._m3_carriers else
                    'В файле нет частот:\n')
            QMessageBox.information(
                self, 'Загрузка списка',
                f'Новых частот добавлено: {len(added)}\n\n' + head + lines)
        elif not added:
            QMessageBox.information(
                self, 'Загрузка списка',
                'В файле нет новых частот — все уже есть в списке.')
        else:
            QMessageBox.information(
                self, 'Загрузка списка',
                f'Новых частот добавлено: {len(added)}')

    def _m3_snd_save_clicked(self) -> None:
        """Сохранить список частот в txt: по одному на строку.

        Частота — точное значение из UserRole элемента (полная точность,
        без округления _m1_fmt_mhz); при отсутствии UserRole — текст
        элемента (элементы, созданные старым кодом без UserRole).
        Формат совпадает с _m3_read_freq_file — сохранённый список
        загружается без потерь.
        """
        if self._m3_sounds_list.count() == 0:
            QMessageBox.information(self, 'Сохранение списка',
                                    'Список пуст — сохранять нечего.')
            return
        path, _ = QFileDialog.getSaveFileName(
            self, 'Сохранение списка',
            os.path.join(self.work_dir(), 'Список частот'),
            'Текст с разделителями (*.txt)')
        if not path:
            return
        if not path.lower().endswith('.txt'):
            path += '.txt'
        lines = []
        for i in range(self._m3_sounds_list.count()):
            it = self._m3_sounds_list.item(i)
            v_full = it.data(Qt.ItemDataRole.UserRole)
            lines.append(str(v_full) if v_full is not None else it.text())
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')
        except OSError as exc:
            QMessageBox.warning(self, 'Сохранение списка',
                                f'Файл не записан:\n{exc}')

    def _m3_snd_clear_clicked(self) -> None:
        """Очистить список носителей и удалить все результаты."""
        if not self._m3_carriers:
            return
        if QMessageBox.question(
                self, 'Очистка списка',
                'Очистить список частот и удалить все результаты '
                'измерений?') is not QMessageBox.StandardButton.Yes:
            return
        self._m3_suppress = True
        self._m3_sounds_list.clear()
        self._m3_suppress = False
        self._m3_carriers = []
        self._m3_carrier_data = {}
        self._m3_active_carrier = None
        self._m3_fill_sounds_table(None)

    def _m3_sounds_item_changed(self, item) -> None:
        """Правка ячейки измерений: записать в данные активного носителя.

        Столбец 0 нередактируем (шаблон METHOD3). Без активного
        носителя править нечего — ячейки и так пустые.
        """
        if self._m3_suppress or self._m3_active_carrier is None:
            return
        row, col = item.row(), item.column()
        if col == 0 or row >= len(self._m3_sounds):
            return
        self._m3_carrier_data[self._m3_active_carrier][row][col - 1] = \
            self._m3_parse_cell(item)

    def _m3_sounds_selection_changed(self) -> None:
        """Выделенная строка звуков → частота в tb_freq_sin.

        Вне прогона, запущенного кнопкой «Запуск» (замок _m3_snd_seq).
        """
        if getattr(self, '_m3_snd_seq', None) is not None:
            return
        t = self._m3_sounds_table
        row = t.currentRow()
        if row < 0:
            return
        v = self._m3_parse_cell(t.item(row, 0))
        if v is not None:
            self.tb_freq_sin.setValue(v)

    def _m3_fill_sounds_table(self, carrier: float | None) -> None:
        """Залить таблицу звуков активного носителя (или пустую).

        Столбец 0 — шаблон METHOD3, нередактируемый: частота звука
        едина для всех носителей. Столбцы 1–2 — данные носителя;
        без носителя — пустые.
        """
        st = self._m3_sounds_table
        self._m3_suppress = True
        st.setRowCount(0)
        rows = (self._m3_carrier_data.get(carrier)
                if carrier is not None else None)
        for r, f in enumerate(self._m3_sounds):
            st.insertRow(r)
            it = QTableWidgetItem(self._m1_fmt_mhz(f))
            it.setTextAlignment(_CENTER)
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            st.setItem(r, 0, it)
            for c in (1, 2):
                v = rows[r][c - 1] if rows is not None else None
                e = QTableWidgetItem('' if v is None else str(v))
                e.setTextAlignment(_CENTER)
                st.setItem(r, c, e)
        self._m3_suppress = False

    def _m3_list_selection_changed(self) -> None:
        """Выделение строки списка: показать данные её носителя.

        Вне прогона «Запуск» (замок _m3_snd_seq). Пустое выделение
        (после очистки) — таблица показывает строки-звуки без значений.
        """
        if self._m3_snd_seq is not None:
            return
        row = self._m3_sounds_list.currentRow()
        if 0 <= row < len(self._m3_carriers):
            self._m3_active_carrier = self._m3_carriers[row]
        else:
            self._m3_active_carrier = None
        self._m3_fill_sounds_table(self._m3_active_carrier)
