"""Тесты автомата измерений по списку носителей (метод 4).

Архитектура теста
=================
Тестируется Method4Ctrl над окном-заглушкой FakeWin — по той же схеме,
что test_m3_snd.py. Контроллер держит своё состояние (seq, списки
носителей, данные строк), оконные ресурсы (worker, контролы, маркеры)
достаёт прозрачным прокси через self.win. Из этого следуют два правила:

1. Всё, что контроллер наследует из соседних миксинов и что прогону
   измерений не нужно (_mcfg_init, _m3_seq_lock_ui, _m3_sweeptime_sec,
   _m3_update_sin_regions), патчится на КЛАССЕ Method4Ctrl — иначе
   поиск атрибута найдёт реальную реализацию в MRO раньше заглушки
   окна, а она читает состояние скана/конфигурации, которого в тесте нет.
2. Собственное состояние контроллера задаётся в фикстуре явно
   (ctrl._m3_snd_seq = None и пр.) — до первого присваивания прокси
   тянет атрибут из окна, а окно его не знает.

Что эмулирует фейк
==================
FakeTraceWorker воспроизводит контракт настоящего воркера: сигналы
state_ready/sweeps_done, метод send_command. Поведение прибора:

- Continuous — кадры потоком раз в CONT_MS; Single — только кадры
  явных развёрток sweep_batch (темп накопления задаёт прибор, а не
  опросный цикл воркера);
- после каждого set_cf — попутный кадр: снимок последней развёртки
  со старым окном и заведомо чужим центром, swept=False. Фазы автомата
  обязаны его игнорировать (гейтинг по swept и fresh) — это проверка
  на живую помеху реального прибора, а не упрощение;
- sweeps_done — по завершении каждого пакета, затем полный кадр как
  триггер чтения буфера.

Спектр синтезируется: несущая на центре окна (CARRIER_DBM) и — при
«звучащем» тоне — пара боковых на отстройке частоты звука
(CARRIER_DBM - AM_DEPTH_DB), плюс шумовой пол FLOOR_DBM.

Отличия метода 4 от метода 3, учтённые здесь
============================================
- строки — звуковые ДИАПАЗОНЫ (_m4_rows: lo/hi/tones): спан 3·Fк,
  области «Линии» на границах строки на весь цикл строки;
- Трасса 2 (шум) копится ОДНИМ пакетом в начале строки и замирает
  в Hold до конца строки; Трасса 1 копится через ВСЕ тон-пакеты строки
  без очистки между пакетами — поэтому фейк ведёт посильные буферы
  накопления на трассу (в m3-фейке пакеты независимы, и этого не было);
- Usn — максимум агрегата по всем точкам строки, Un — уровень Трассы 2
  на частоте максимума Usn;
- RBW 100 Гц, а не 1000: полосы боковых имеют полуширину 2·RBW,
  при 1000 Гц и нижней границе диапазона 900 Гц полоса наезжает
  на несущую, и «тон» перестаёт быть различим от пика несущей.

Ограничения заготовки
=====================
- Накопление буфера в фейке — посильная имитация (пошиночная
  агрегация списком кадров); точную семантику буферов фреймворка
  тест не воспроизводит.
- Экспорт снимков (PNG/JSON) от FakePlotItem всегда падает — контракт
  «ошибка снимка не роняет прогон» работает, содержимое снимков здесь
  не проверяется (строки '[M4SND] snapshot не сохранён' в консоли —
  штатная норма).
- Сетка теста — linspace 801 точка; совпадение «тона ровно на бин»
  в ней приближённое, поэтому допуски в проверках значений ±2 дБ.
"""
import tempfile
import time

import numpy as np
import pytest
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt6.QtWidgets import (QApplication, QComboBox, QLabel, QListWidget,
                             QMessageBox, QPushButton, QTableWidget, QWidget)

import gui.mixins.methods.method4_meas as m4m
from constants import TRACE_OFF, TRACE_ON
from gui.mixins.methods.method4_ctrl import Method4Ctrl

# «Физика» имитатора анализатора.
# CARRIER_DBM: уровень несущей — «сильный» пик, по которому пинг-фазы
#   центруют окно (уверенно выше пола на 75 дБ).
# AM_DEPTH_DB: тон боковой на 40 дБ ниже несущей — тестируемый сигнал
#   слабее пика, но на 75 дБ выше шумового пола: гарантия, что ни одна
#   фаза не перепутает тон с несущей, а пол — с сигналом.
# FLOOR_DBM: шумовой пол — значение фазы «звук выключен» (Un).
CARRIER_DBM = -20.0     # несущая
AM_DEPTH_DB = 40.0      # тон боковой ниже несущей
FLOOR_DBM = -95.0       # шумовой пол


# ------------------------------------------------------------------
# Fake-слой анализатора
# ------------------------------------------------------------------
class FakeState:
    """Кадр анализатора: тот же контракт, что у настоящего state.

    Единицы — критичный момент: center и span воркер отдаёт в МГц
    (конвенция воркера метода 2, унаследованная всеми методами),
    freqs — в Гц. Ошибка в единицах — классический источник «чужого
    окна»: _m3_snd_window_bad умножает span на 1e6, и если фейк кладёт
    в span герцы, каждый кадр признаётся чужим и фазы уходят в доборки.
    Поэтому тут span_hz делится на 1e6, как у настоящего воркера.

    swept — признак «кадр завершённой развёртки». Только такие кадры
    читают фазы автомата (гейтинг по fresh + swept): попутные снимки
    прибора и опросные кадры Continuous несут несогласованную с фазой
    сетку, и судить по ним центровку нельзя.
    """

    def __init__(self, freqs, levels, center_hz, span_hz, swept=True):
        self.freqs = freqs
        self.levels = levels
        self.center = center_hz / 1e6
        self.span = span_hz / 1e6
        self.swept = swept


class FakeMarker:
    """Кривая/подпись маркера: достаточно setVisible/isVisible.

    _m3_snd_marker_to_sideband прячет «второй» маркер и показывает
    свой — тест проверяет не графику, а то, что метод вызывает
    _move_marker_to(1, freq) с частотой снимка (поле freq записи 1).
    """

    def __init__(self):
        self._visible = False

    def setVisible(self, on):
        self._visible = bool(on)

    def isVisible(self):
        return self._visible


class FakeCheckSin:
    """check_line_sin: лог setChecked — проверка владения полосами.

    Прогон включает полосы «Линии» на старте (это же делает скан) и
    возвращает исходное состояние на финише — регресс бага «полосы не
    включаются при старте измерений». Лог setChecked даёт точную
    последовательность: одна пара [True, False] на прогон.
    """

    def __init__(self):
        self._checked = False
        self.log = []

    def isChecked(self):
        return self._checked

    def setChecked(self, on):
        self._checked = bool(on)
        self.log.append(bool(on))

    def setEnabled(self, on):
        pass


class FakeCheck:
    """Универсальный чекбокс/радиокнопка без сигналов.

    clicked от программного setChecked не срабатывает — это совпадает
    с поведением настоящих Qt-кнопок и активно используется кодом
    прогона (обработчики зовутся явно, визуал ставится отдельно).
    """

    def __init__(self):
        self._c = False

    def isChecked(self):
        return self._c

    def setChecked(self, on):
        self._c = bool(on)

    def setEnabled(self, on):
        pass


class FakeSpin:
    """Спинбокс без диапазона (диапазон в тесте не проверяем).

    value/setValue достаточно: контроль диапазонов — работа валидатора
    GUI, не автомата. setEnabled нужен замку UI.
    """

    def __init__(self, value=1000.0):
        self._v = float(value)

    def value(self):
        return self._v

    def setValue(self, v):
        self._v = float(v)

    def setEnabled(self, on):
        pass


class FakePlotItem:
    """plotItem полотна: заголовок прогона («Частота … Мгц, Звук … Гц»)
    пишется setTitle — тест не проверяет его содержимое, но метод
    обязан не падать на нём до конца прогона."""

    def __init__(self):
        self.titles = []

    def setTitle(self, t):
        self.titles.append(t)


class FakePlot:
    """Полотно без графики: заголовок и запрет мыши на замке.

    backgroundBrush/setBackground вызываются экспортёром снимков;
    их реальный смысл (непрозрачный фон на время экспорта) тестом
    не проверяется — экспорт и так падает раньше (см. модульный
    докстринг, «Ограничения заготовки»).
    """

    def __init__(self):
        self.plotItem = FakePlotItem()

    def setMouseEnabled(self, *a, **k):
        pass

    def backgroundBrush(self):
        return object()

    def setBackground(self, b):
        pass


class FakeAccProg:
    """Индикатор накопления: start(n) на пакет, step() на каждый кадр
    пакета, finish() на финише прогона. Тестом не проверяется по
    счётчикам — важен только контракт (не падает, шаги не лезут в
    чужие пакеты), иначе интеграционный прогон бы ронялся."""

    def __init__(self):
        self.started = False
        self.steps = 0

    def start(self, n):
        self.started = True
        self.steps = 0

    def step(self):
        self.steps += 1

    def finish(self):
        self.started = False


def _acc_combo() -> QComboBox:
    """Комбобокс вида накопления с русскими названиями — как в UI.

    _m3_snd_set_acc_combo ищет элемент по TRACE_ACC; без настоящих
    элементов findText вернёт −1 и комбобокс молча не изменится —
    контракту это не противоречит, но агрегацию пошиночно тест берёт
    из _traces[t]['kind'], а не из текста комбобокса.
    """
    cb = QComboBox()
    cb.addItems(['Максимум', 'Минимум', 'Средний'])
    return cb


class FakeSingenSection:
    """Секция НЧ: радиокнопка источника + раскрытие (шаг 6.1 ТЗ).

    set_expanded логируется — тест не проверяет его, но контракт
    «прогон раскрывает секцию НЧ» легко превратить в assert при
    необходимости (set_expanded на True в момент старта строки).
    """

    def __init__(self):
        self.widgets = {'radio_src_ext': FakeCheck()}
        self.expanded_log = []

    def set_expanded(self, on):
        self.expanded_log.append(bool(on))


class FakeWidgets(dict):
    """Словарь виджетов секции: отсутствующий ключ — заглушка на месте.

    Реальный замок скана (_m3_seq_lock_ui в MRO контроллера) перебирает
    ключи, которых тестовая секция не держит ('m3_scan_start' и др.).
    Вместо перечисления их всех (и игры в догонялки при правках
    замка) любой запрос возвращает FakeCheck: setChecked и setEnabled
    есть, isChecked для замка не важен.
    """

    def __missing__(self, key):
        self[key] = FakeCheck()
        return self[key]


class FakeSection:
    """sec_method_4: контролы, которых касаются прогон и замок.

    Явно заданы только ключи, которые ЧИТАЕТ тестируемый код:
    snd_select (выбор носителей), snd_s_acc/snd_n_acc (вид накопления),
    snd_s_count/snd_n_count (развёрток на пакет — 2, чтобы пакет
    укладывался в ~50 мс фейкового времени развёртки), snd_type
    (полоса/узкополосный — в математику не входит), check_line_sin
    (полосы «Линии», лог-версия). Остальные ключи добираются
    FakeWidgets автоматически.
    """

    def __init__(self, prefix: str = 'm4'):
        self.widgets = FakeWidgets({
            'check_line_sin': FakeCheckSin(),
            f'{prefix}_snd_select': FakeCheck(),
            f'{prefix}_snd_s_acc': _acc_combo(),
            f'{prefix}_snd_n_acc': _acc_combo(),
            f'{prefix}_snd_s_count': FakeSpin(2),   # развёрток на пакет
            f'{prefix}_snd_n_count': FakeSpin(2),
            f'{prefix}_snd_type': FakeCheck(),
        })


class FakeTraceWorker(QObject):
    """Имитатор trace_worker. Отличие от m3-фейка: посильные буферы
    накопления на трассу — метод 4 копит Трассу 1 через все тон-пакеты
    строки, без очистки между пакетами.

    Тайминги подобраны под watchdog: SWEEP_SEC = 20 мс на кадр,
    пакет из 2 кадров — 90 мс с запасом до done;Continuous-поток
    50 мс. Внутренние выдержки прогона патчатся до 10 мс (фикстура),
    полный прогон 2 носителя × 2 строки укладывается в единицы секунд
    при лимите wait_until 30 с.
    """

    SWEEP_SEC = 0.02
    CONT_MS = 50

    state_ready = pyqtSignal(object)
    sweeps_done = pyqtSignal()

    def __init__(self):
        super().__init__()  # обязателен для QObject: без него
        # сигналы живут, а disconnect в финишах падает

        self.cf_hz = 100e6
        self.span_hz = 100e3
        self.rbw_hz = 100.0     # допуск боковых в синтезе — как RBW теста
        self.sound_hz = None    # «звучащий» тон НЧ (None — выключен)
        self.silent = False     # True — кадры не шлём (тест watchdog)
        self.batch_freqs = None
        self.batch_avg = None
        self.acc_trace = None               # какая трасса копит пакет
        self.trace_bufs = {1: [], 2: []}    # [(freqs, batch_avg), ...]
        self.rng = np.random.default_rng(42)   # детерминизм: шум тона
        # повторяем между запусками — допуски проверок валидны всегда

        self._cont = QTimer(self)   # parent — переживает test teardown
        self._cont.setInterval(self.CONT_MS)
        self._cont.timeout.connect(self._emit_frame)
        self._cont.start()

    def acc_reset(self, t: int) -> None:
        """_acc_clear(t) окна: трасса t начинает копить заново.

        Вызывается на «шумовой пакет» (очистка Трассы 2) и на первый
        тон-пакет строки (очистка Трассы 1). Служебные развёртки фаз
        очистку НЕ вызывают — копить начинает только пакет.
        """
        self.acc_trace = t
        self.trace_bufs[t] = []

    def send_command(self, cmd: str) -> None:
        """Контракт GUI→воркер. Роутинг по префиксу команды — как у
        настоящего воркера, без частичного парсинга аргументов."""
        if self.silent:
            return   # прибор «умер»: команд не слышим, кадров не шлём
        if cmd.startswith('set_cf:'):
            old = (self._grid(), self._levels(), self.cf_hz)
            self.cf_hz = float(cmd.split(':')[1])
            # Попутный кадр: снимок последней развёртки со старым окном
            # и заведомо чужим центром (−10 МГц от нового центра) — как
            # делает реальный прибор. swept=False: это НЕ кадр развёртки,
            # фазы его не читают и fresh не расходуют. На смене носителя
            # (без смены спана) такой кадр прошёл бы страж окна и
            # перецентрировал автомат на старую несущую — гейтинг
            # swept защищает и от этого.
            QTimer.singleShot(0, lambda: self.state_ready.emit(
                FakeState(old[0], old[1], old[2] - 10e6, self.span_hz,
                          swept=False)))
        elif cmd.startswith('set_span:'):
            self.span_hz = float(cmd.split(':')[1])
        elif cmd.startswith('sweep_mode:single'):
            self._cont.stop()
        elif cmd.startswith('sweep_mode:cont'):
            self._cont.start()
        elif cmd.startswith('sweep_batch:'):
            n = int(cmd.split(':')[1])
            frames = []
            for k in range(n):
                QTimer.singleShot(
                    int((k + 1) * self.SWEEP_SEC * 1000),
                    lambda: frames.append(self._levels())
                    or self.state_ready.emit(FakeState(
                        self._grid(), frames[-1], self.cf_hz,
                        self.span_hz)))
            QTimer.singleShot(
                int(n * self.SWEEP_SEC * 1000) + 50,
                lambda: self._batch_done(self._grid(), frames))

    def _grid(self) -> np.ndarray:
        """Сетка окна: 801 точка на спане — как у прибора (типовая
        развёртка). Линейная, без неровных бинов."""
        n = 801
        return np.linspace(self.cf_hz - self.span_hz / 2,
                           self.cf_hz + self.span_hz / 2, n)

    def _levels(self) -> np.ndarray:
        """Спектр кадра: пол + несущая + боковые (при звучащем тоне).

        Несущая — ровно один бин (|bf − cf| ≤ 1 Гц): узкий пик, чтобы
        nanargmax пинг-фаз находил центр окна однозначно. Боковые —
        «тумбы» шириной 2·RBW вокруг fc ± sound_hz: этого достаточно
        для ядра полосы 30 % (полуширина 0,3·RBW), оно всегда внутри.
        Шум внутри тумбы — ±1 дБ uniform от ГПСЧ с фиксированным
        seed — не даёт вырождаться «среднему» и «максимуму».
        """
        bf = self._grid()
        lv = np.full_like(bf, FLOOR_DBM)
        near = np.abs(bf - self.cf_hz) <= 1.0   # ровно бин несущей
        lv[near] = CARRIER_DBM
        if self.sound_hz is not None:
            for sign in (-1.0, 1.0):
                fc = self.cf_hz + sign * self.sound_hz
                sel = np.abs(bf - fc) <= self.rbw_hz
                lv[sel] = (CARRIER_DBM - AM_DEPTH_DB
                           + self.rng.uniform(-1.0, 1.0, int(sel.sum())))
        return lv

    def _emit_frame(self) -> None:
        """Опросный кадр Continuous. swept неявно True: поток прибора
        несёт полную развёртку, а фазы в Continuous автомат не входит
        (см. send_command: sweep_mode:single останавливает поток)."""
        if self.silent:
            return
        self.state_ready.emit(FakeState(self._grid(), self._levels(),
                                        self.cf_hz, self.span_hz))

    def _batch_done(self, bf, frames) -> None:
        """done пачки: буфер пакета в batch_avg, сигнал done, затем
        через 30 мс полный кадр как триггер read-фазы.

        Порядок важен: read-фаза ждёт кадр ПОСЛЕ done — как реальный
        воркер. Кадр идёт с fresh=0 (фаза уже прочитала) и должен
        пройти мимо гейтинга, не расходуя свежесть будущего пакета.
        """
        if frames:
            self.batch_freqs = bf
            self.batch_avg = np.mean(np.vstack(frames), axis=0)
            if self.acc_trace is not None:
                self.trace_bufs[self.acc_trace].append((bf, self.batch_avg))
        self.sweeps_done.emit()
        QTimer.singleShot(30, lambda: self.state_ready.emit(
            FakeState(self._grid(), self._levels(),
                      self.cf_hz, self.span_hz)))

    def stop(self) -> None:
        """Остановка Continuous-цикла — разборка фикстуры, чтобы таймер
        не тикал между тестами (уровень шума таймеров в состоянии
        соседних тестов портит детерминизм)."""
        self._cont.stop()


class FakeFreqSpin:
    """tb_freq_sin: смена частоты при играющем звуке доезжает до
    анализатора — боковые полосы идут за тоном, как в реале.

    Дешёвая имитация сигнального провода valueChanged → сиген → прибор.
    Без неё перестройка тона внутри строки (шаги 6.1 и повторные
    set_cf) оставляла бы боковые на частоте первого тона — тест верил
    бы маркеру зря.
    """

    def __init__(self, win):
        self._v = 1000.0
        self._win = win

    def value(self):
        return self._v

    def setValue(self, v):
        self._v = float(v)
        if self._win._singen_playing:
            self._win._trace_worker.sound_hz = self._v

    def setEnabled(self, on):
        pass


# ------------------------------------------------------------------
# Окно-заглушка
# ------------------------------------------------------------------
class FakeWin(QWidget):
    """Окно под контракт Method4Ctrl: состояние контроллера — на нём,
    оконные ресурсы — здесь.

    QWidget, а не QObject: QMessageBox требует QWidget-родителя
    (self.win в диалогах прогона), QTimer(self.win) довольствуется
    QObject-свойствами, которые QWidget наследует. QApplication к этому
    моменту поднят (fixture 'app' идёт раньше 'ctrl').

    Все контролы здесь настоящие Qt, где их поведение важно (QComboBox
    с сигналами currentTextChanged — трассы), и фейки, где важен только
    контракт. Заглушки фреймворка внизу — те, что зовёт прогон.
    """

    def __init__(self):
        super().__init__()
        self._m3_seq = None              # замок скана — на окне
        self._rbw_hz = 100.0            # полосы 4·RBW не наезжают на несущую
        self._rfgen = object()
        self._rfgen_out_on = True
        self._singen_playing = False
        self._m3_snd_dir = 'Meas'
        self._root_dir = tempfile.mkdtemp()
        self._trace_worker = FakeTraceWorker()
        self.cmd_log = []
        self.rfgen_log = []
        self.singen_log = []

        # Контролы: настоящие Qt — их поведение совпадает с окном
        self._m3_sounds_list = QListWidget()
        self._m3_sounds_table = QTableWidget(0, 3)
        self._m3_snd_btn_play = QPushButton()
        self._m3_snd_btn_open = QPushButton()
        self._m3_snd_btn_save = QPushButton()
        self._m3_snd_btn_clear = QPushButton()
        self._m3_snd_btn_add = QPushButton()
        self.but_sound_on = QPushButton()
        self.but_rfgen_out = FakeCheck()
        self.tb_freq_sin = FakeFreqSpin(self)
        self.tb_lvl_sound = FakeSpin(1.0)
        self.label_span = '100.000 kHz'   # исходный спан, восстановится
        self.label_atten = QLabel('0')
        self.plotWidget = FakePlot()
        self.radio_single = FakeCheck()
        self.radio_count = FakeCheck()
        self.combo_trace_acc = QComboBox()
        self.combo_trace_acc.addItem('Clear Write')
        self.combo_det = QComboBox()
        self.combo_preamp = QComboBox()
        self.transducer = QComboBox()
        self.chk_main_visible = FakeCheck()
        self.chk_mrk_hold = FakeCheck()
        self.combo_mrk_trace = QComboBox()
        self.trc_1_on = QComboBox()
        self.trc_2_on = QComboBox()
        self.trc_1_acc = _acc_combo()
        self.trc_2_acc = _acc_combo()
        for cb in (self.trc_1_on, self.trc_2_on):
            cb.addItems([TRACE_ON, 'Hold', TRACE_OFF])
        self.sec_method_4 = FakeSection('m4')
        self.sec_singen = FakeSingenSection()
        self._m3_acc_prog = FakeAccProg()
        self._traces = {t: {'kind': None, 'curve': None, 'arr': None}
                        for t in (1, 2)}

        # Триггерные контролы замка (методу нужен только setEnabled)
        for name in ('tb_trig_freq', 'tb_trig_thr', 'but_trig_check',
                     'check_acoustic_trig', 'but_trig_refresh'):
            setattr(self, name, FakeCheck())

        # Маркеры: записи с живыми line/label — ленивое создание фазой
        # не выполняется, логика marker_to_sideband идёт штатно
        self._marker_entries = {
            i: {'hold': False, 'trace_idx': 2, 'line': FakeMarker(),
                'label': FakeMarker(), 'freq': None, 'frac': 0.5}
            for i in (1, 2)}
        self._marker_btns = {1: FakeCheck(), 2: FakeCheck()}
        self._current_x_min = None
        self._current_x_max = None

    # --- заглушки фреймворка ---
    def _measurement_running(self) -> bool:
        """Другое измерение не идёт — прогон разрешён всегда."""
        return False

    def work_dir(self) -> str:
        """Рабочая папка теста: снимки пишутся сюда (и молча падают)."""
        return self._root_dir

    def _send_cmd(self, cmd) -> None:
        """Прибор — тот же фейк: лог + прямая маршрутизация."""
        self.cmd_log.append(cmd)
        self._trace_worker.send_command(cmd)

    def on_rfgen_freq_changed(self, hz) -> None:
        """Обработчик rf_freq: лог перестроек генератора ВЧ."""
        self.rfgen_log.append(hz)

    def on_rfgen_output_changed(self, on) -> None:
        """Генерация включается программно (шаг 0 ТЗ) — fake ставит
        флаг, автомату важен только он."""
        self._rfgen_out_on = bool(on)

    def on_singen_output_changed(self, on) -> None:
        """НЧ вкл/выкл: лог + оповещение fake-анализатора.

        Боковые полосы появляются только при включённом выходе — как
        у реального прибора, подключённого к сигену кабелем.
        """
        self._singen_playing = bool(on)
        self._trace_worker.sound_hz = (
            self.tb_freq_sin.value() if on else None)
        self.singen_log.append((bool(on), self.tb_freq_sin.value()))

    def _results_expand(self) -> None:
        """В GUI раскрывает секцию результатов; тесту раскрывать нечего."""
        pass

    def _set_checked(self, w, on) -> None:
        w.setChecked(on)

    def _update_sweep_init(self) -> None:
        """Обновление лейбла Single/Cont — в тесте пусто."""
        pass

    def _set_analyzer_controls_enabled(self, on) -> None:
        pass

    def _ensure_unpaused(self) -> None:
        pass

    def _acc_clear(self, t) -> None:
        """Очистка буфера трассы t — фейк ведёт накопление честно."""
        self._trace_worker.acc_reset(t)

    def _acc_entries(self):
        return self._traces

    def _update_acc_legend(self) -> None:
        pass

    def _m3_clean_levels(self, arr):
        """Очистка уровней кадра от артефактов прибора (валидация NaN
        и пр.) — фейк отдаёт чистые массивы, идентичность достаточно."""
        return np.asarray(arr, dtype=float)

    def _trace_data_for_peak(self, idx):
        """Буфер трассы (idx 2 → Трасса 1, idx 3 → Трасса 2),
        агрегированный пошиночно по виду накопления (kind из _traces).

        idx 2/3 — не опечатка: read-фазы метода 4 зовут этот хелпер
        смещёнными индексами (трасса t читается как idx t+1).
        Aggregation — пошиночно по всем кадрам буфера, а не усреднение
        последнего: метод 4 копит Трассу 1 через все тон-пакеты строки.
        """
        w = self._trace_worker
        t = idx - 1
        buf = w.trace_bufs.get(t) or []
        if not buf:
            return None, None
        kind = (self._traces.get(t) or {}).get('kind') or 'max'
        arrs = np.vstack([a for _, a in buf])
        if kind == 'max':
            agg = arrs.max(axis=0)
        elif kind == 'min':
            agg = arrs.min(axis=0)
        else:
            agg = arrs.mean(axis=0)
        return buf[-1][0], agg

    def _freq_text_to_hz(self, text) -> float:
        """Разбор текста спана ('100.000 kHz') в герцы — тот же
        формат, что в лейбле окна."""
        txt = str(text).strip().replace(',', '.')
        for suf, mult in (('GHz', 1e9), ('MHz', 1e6),
                          ('kHz', 1e3), ('Hz', 1.0)):
            if txt.endswith(suf):
                return float(txt[:-len(suf)]) * mult
        return float(txt)

    def _m1_fmt_mhz(self, f) -> str:
        return f'{f:g}'

    def _m3_snd_fmt(self, f) -> str:
        return f'{f:g}'

    def _m3_parse_cell(self, item):
        try:
            return float(item.text().replace(',', '.'))
        except (AttributeError, ValueError):
            return None

    def _disable_autopeak(self, i) -> None:
        pass

    def _activate_marker(self, i) -> None:
        pass

    def _create_marker_item(self, i) -> None:
        e = self._marker_entries[i]
        e['line'] = e['line'] or FakeMarker()
        e['label'] = e['label'] or FakeMarker()

    def _move_marker_to(self, i, hz) -> None:
        """Сдвиг маркера i на частоту hz — тест проверяет поле freq."""
        self._marker_entries[i]['freq'] = hz

    def _on_all_off(self) -> None:
        pass


# ------------------------------------------------------------------
# Фикстуры
# ------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _patch_ctrl_init(monkeypatch):
    """Отстрелить у контроллера всё, что не относится к прогону.

    Каждый патч — на КЛАССЕ: поиск атрибута найдёт его в собственном
    __dict__ класса раньше, чем реальную реализацию в базовых миксинах.
    Патч на инстансе не сработал бы для методов, объявленных в базах.

    - _mcfg_init: контроллер при создании грузит конфигурацию; тестам
      _mcfg не нужен (write_result не тестируется).
    - _m3_seq_lock_ui: замок скана читает состояние скана (_m3_ranges
      и пр.), которого в тесте нет; прогонам измерений замок скана
      не нужен.
    - _m3_sweeptime_sec: фиксированное время развёртки — с ним watchdog
      считается как max(_M3_SND_STALL_MS, 3·sweeptime); в тесте
      watchdog: только константа (см. test_watchdog_stops_run).
    - _m3_update_sin_regions: полосы «Линии» — графический слой окна;
      в тесте регионов нет, а автомат их выставлять не обязан.
    """
    monkeypatch.setattr(Method4Ctrl, '_mcfg_init', lambda self: None)
    monkeypatch.setattr(Method4Ctrl, '_m3_seq_lock_ui',
                        lambda self, locked: None)
    monkeypatch.setattr(Method4Ctrl, '_m3_sweeptime_sec', lambda self: 0.05)
    monkeypatch.setattr(Method4Ctrl, '_m3_update_sin_regions',
                        lambda self: None)


@pytest.fixture(scope='session')
def app():
    """QApplication один на сессию: поднимается до FakeWin (Qt требует
    QApp до создания виджетов)."""
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def ctrl(app, monkeypatch):
    """Контроллер над окном-заглушкой.

    Быстрые выдержки (10 мс вместо 500/300) — прогон 2 носителя ×
    2 строки укладывается в единицы секунд. Перехваченные диалоги:
    question → всегда Yes; exec() (диалог сводки настроек прогона) →
    Yes; warning/information — в лог messages (тест полного прогона
    ожидает ПУСТОЙ лог: watchdog молчал, перестройки прошли).

    Состояние: 2 носителя (100, 200 МГц), два звуковых диапазона
    в формате METHOD4['ranges_sounds'] — кортеж
    (начало Гц, конец Гц, значение для таблицы, шаг Гц):
    (900, 1100, 1000, 100) — тона 900..1100 с шагом 100;
    (4000, 5000, 4500, 500) — тона 4000..5000 с шагом 500.
    Строки _m4_rows строятся тем же путём, что строил бы сеттингс:
    тона от lo до hi ВКЛЮЧИТЕЛЬНО с шагом step.

   UserRole элементов списка: номинальная и фактическая частота
    носителя (User+1) — как их пишет «В измерения» из таблицы
    результатов; в тесте обе совпадают.
    """
    monkeypatch.setattr(m4m, '_M3_SND_SETTLE_MS', 10)
    monkeypatch.setattr(m4m, '_M3_SND_AUD_ON_WAIT_MS', 10)
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(QMessageBox, 'exec',
                        lambda self, *a, **k: QMessageBox.StandardButton.Yes)
    messages = []
    monkeypatch.setattr(QMessageBox, 'warning', staticmethod(
        lambda *a, **k: messages.append(str(a[2]))
        or QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(QMessageBox, 'information', staticmethod(
        lambda *a, **k: messages.append(str(a[2]))
        or QMessageBox.StandardButton.Ok))

    win = FakeWin()
    ctrl = Method4Ctrl(win)
    ctrl._mcfg = {}
    ctrl._m3_snd_seq = None   # до первого присваивания прокси тянул бы из окна
    ctrl._m3_carriers = [100.0, 200.0]           # МГц
    ranges = [
        (900.0, 1100.0, 1000.0, 100.0),
        (4000.0, 5000.0, 4500.0, 500.0),
    ]
    ctrl._m3_sounds = [r[2] for r in ranges]
    ctrl._m4_rows = [
        {'lo': lo, 'hi': hi,
         'tones': [lo + k * step
                   for k in range(int(round((hi - lo) / step)) + 1)]}
        for lo, hi, _disp, step in ranges
    ]
    ctrl._m3_carrier_data = {
        f: [[None, None] for _ in ctrl._m3_sounds]
        for f in ctrl._m3_carriers}
    ctrl._m3_active_carrier = None
    for f in ctrl._m3_carriers:
        win._m3_sounds_list.addItem(f'{f:g}')
        item = win._m3_sounds_list.item(win._m3_sounds_list.count() - 1)
        item.setData(Qt.ItemDataRole.UserRole, f)
        item.setData(Qt.ItemDataRole.UserRole + 1, f)
    win._messages = messages
    yield ctrl
    if ctrl._m3_snd_seq is not None:
        # Прогон завис (тест упал) — корректно разобрать замок, чтобы
        # не протащить worker-соединения в следующий тест
        ctrl._m3_snd_finish(done=False)
    win._trace_worker.stop()


def wait_until(cond, app, timeout_s=20.0):
    """Крутить event loop до условия (без pytest-qt).

    Прогон полностью живёт на QTimer/singleShot — event loop должен
    реально крутиться. Возврат False — «не дождались»: тест падает
    С ПОЯСНЕНИЕМ, что смотреть (фазу seq перед падением), — не молча.
    """
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


# ------------------------------------------------------------------
# Юнит-тесты математики
# ------------------------------------------------------------------
def _unit_ctrl(app):
    """Минимальный контроллер для юнит-тестов математики: окно нужно
    только ради tb_freq_sin (частота тона в _m4_band_value)."""
    win = FakeWin()
    win.tb_freq_sin.setValue(10e3)
    return Method4Ctrl(win)


def test_band_value_right_side(app):
    """Правая полоса: тон в диапазоне — агрегат и частота бина.

    Постановка: сетка ±7,5 кГц вокруг cf=100 МГц (3001 точка —
    шаг 5 Гц, тон шире RBW), в правой полосе (cf + 1000 Гц) тон
    на −60 дБм, в левой (cf − 1100 Гц) — на −70 дБм. seq указывает
    диапазон snd_lo/snd_hi 900..1100: правильная полоса правой
    стороны обязана захватить бин 1000 и НЕ захватить бин −1100
    (он за краем диапазона 1100).

    Проверки:
    - v ≈ −60 дБм (±1 дБ — допуск шума ±1 дБ вокруг значения тумбы);
    - f в пределах RBW от фактической частоты тона — маркер обязан
      встать на бин значения, а не на центр полосы.
    """
    h = _unit_ctrl(app)
    cf, rbw = 100e6, 100.0
    seq = {'cf_hz': cf, 'rbw_hz': rbw, 'snd_lo': 900.0, 'snd_hi': 1100.0}
    bf = np.linspace(cf - 7500, cf + 7500, 3001)
    lv = np.full_like(bf, FLOOR_DBM)
    lv[np.abs(bf - (cf + 1000.0)) <= rbw] = -60.0
    lv[np.abs(bf - (cf - 1100.0)) <= rbw] = -70.0
    v, f = h._m4_band_value(bf, lv, seq)
    assert v is not None and abs(v - (-60.0)) < 1.0
    assert f is not None and abs(f - (cf + 1000.0)) <= rbw


def test_band_value_best_of_sides(app):
    """Две стороны: агрегат 'max' берёт лучшую.

    Тон только в ЛЕВОЙ полосе (cf − 1000 Гц) на −50 дБм; правая пуста.
    Метод обязан найти тон в левой (не зациклиться на правой по
    умолчанию) и вернуть частоту, привязанную к левой. Контрпример,
    который ловит этот тест: реализация, всегда выбирающая правую
    сторону, вернула бы (None, None) или пол.
    """
    h = _unit_ctrl(app)
    cf, rbw = 100e6, 100.0
    seq = {'cf_hz': cf, 'rbw_hz': rbw, 'snd_lo': 900.0, 'snd_hi': 1100.0}
    bf = np.linspace(cf - 7500, cf + 7500, 3001)
    lv = np.full_like(bf, FLOOR_DBM)
    lv[np.abs(bf - (cf - 1000.0)) <= rbw] = -50.0   # левая сильнее
    v, f = h._m4_band_value(bf, lv, seq)
    assert abs(v - (-50.0)) < 1.0
    assert abs(f - (cf - 1000.0)) <= rbw


def test_band_value_empty_bands(app):
    """Сетка вне полос — (None, None), не NaN.

    Сетка 0..100 Гц при cf 100 МГц: обе полосы пусты. Контракт метода —
    кортеж (None, None), а не NaN: None проверяется `is None` и
    семантически отличается от «считано, но значение плохое». NaN
    в значении ломал бы проверку `is not None` в интеграционном прогоне
    — метод обязан отличать «нет данных» от «есть плохие данные».
    """
    h = _unit_ctrl(app)
    seq = {'cf_hz': 100e6, 'rbw_hz': 100.0,
           'snd_lo': 900.0, 'snd_hi': 1100.0}
    bf = np.linspace(0.0, 100.0, 11)
    lv = np.full_like(bf, FLOOR_DBM)
    assert h._m4_band_value(bf, lv, seq) == (None, None)


def test_dbm_to_uv(app):
    """Конверсия дБм → мкВ: 0 дБм = 10**(0.05·107) ≈ 223 872,1 мкВ.

    Опорная точка вычислена независимо (логарифмическое определение
    дБм на нагрузке 50 Ом); конверсия идёт по стандартной формуле.
    Допуск ±1 мкВ — на погрешность float. Смысл: файл результата
    (столбец напряжения) читается регуляторами — ошибка масштаба тут
    не «глючит», а даёт неверные официальные значения.
    """
    h = _unit_ctrl(app)
    assert abs(h._m4_dbm_to_uv(0.0) - 223872.1) < 1.0


# ------------------------------------------------------------------
# Интеграционный тест полного прогона
# ------------------------------------------------------------------
def test_full_run_two_carriers(app, ctrl):
    """Полный прогон 2 носителя × 2 строки, от «Запуск» до финиша.

    Что проверяется (в порядке assert'ов):

    1. Завершение. wait_until следит за _m3_snd_seq is None — прогон
       дошёл до финала (или до watchdog). 30 с — с большим запасом;
       фактический прогон занимает единицы секунд.
    2. Чистота прогонов. messages пуст — ни одного warning/information:
       watchdog молчал, перестройки прошли, «Используйте» и пр. не
       выскакивали. Первое падение при debug-цикле также покажет
       здесь сообщение, но уже осмысленное.
    3. Значения. Usn (первый столбец) — тон −60 дБм (CARRIER_DBM −
       AM_DEPTH_DB), максимум по всем точкам строки; Un (второй) —
       шумовой пол. Допуск ±2 дБ: шум тона ±1 дБ, плюс зазор на
       сетку. Если Un окажется на −60, а Usn на полу — перепутаны
       порядок фаз on/off (или столбцов).
    4. Порядок звука. Одно включение на строку каждого носителя,
       на начальной частоте диапазона (row['tones'][0]); ожидаемая
       последовательность — [900, 4000] × [носитель 1, носитель 2] =
       [900, 4000, 900, 4000]. Это же — проверка «прогон не
       переигрывает строки» (нет двойных включений) и «тоны идут
       по протоколу» (первый, а не средний).
    5. Звук выключен в конце. log[-1][0] is False: НЧ прогон
       возвращает исходное состояние (было выключено — выключилось).
    6. Прибор восстановлен: Continuous в cmd_log и исходный спан
       100 000 Гц (set_span:100000) — прогон обязан вернуть то,
       что взял.
    """
    h = ctrl
    h._m3_snd_play_clicked()
    assert wait_until(lambda: h._m3_snd_seq is None, app, timeout_s=30), \
        'Прогон не завершился за 30 с — см. фазу seq перед падением'

    assert h.win._messages == [], h.win._messages

    for carrier in h._m3_carriers:
        for r, (usn, un) in enumerate(h._m3_carrier_data[carrier]):
            assert usn is not None \
                and abs(usn - (CARRIER_DBM - AM_DEPTH_DB)) < 2, \
                f'{carrier}, строка {r}: Usn {usn}'
            assert un is not None and abs(un - FLOOR_DBM) < 2, \
                f'{carrier}, строка {r}: Un {un}'

    log = h.win.singen_log
    expected_ons = [row['tones'][0]
                    for _ in h._m3_carriers for row in h._m4_rows]
    on_freqs = [fr for on, fr in log if on]
    assert on_freqs == expected_ons, (on_freqs, expected_ons, log)
    assert log[-1][0] is False

    assert 'sweep_mode:cont' in h.win.cmd_log
    assert any(cmd == 'set_span:100000' for cmd in h.win.cmd_log)


def test_sin_regions_owned_by_run(app, ctrl):
    """Полосы «Линии» — на прогоне, исходное состояние — на финише.

    Регресс бага «полосы не включаются при старте измерений»: чекбокс
    полос изначально выключен; прогон обязан включить его на старте
    (области _m3_update_sin_regions — на самом деле их ставит
    _m4_row_start, но чекбокс включает старт) и вернуть исходное
    выключенное состояние на финише. Лог [True, False] даёт точную
    пару — «включил ровно один раз, выключил ровно один раз»; лишние
    True в логе означали бы, что прогон дёргает полосы в цикле строки.

    Примечание: сами области _m3_update_sin_regions патчатся в
    autouse-фикстуре — здесь проверяется владение чекбоксом, а не
    геометрия полос.
    """
    h = ctrl
    chk = h.win.sec_method_4.widgets['check_line_sin']
    chk.setChecked(False)          # исходно полосы скрыты — как у бага
    chk.log.clear()
    h._m3_snd_play_clicked()
    assert wait_until(lambda: h._m3_snd_seq is None, app, timeout_s=30), \
        'Прогон не завершился за 30 с'
    assert chk.log == [True, False], chk.log
    assert not chk.isChecked()


def test_watchdog_stops_run(app, ctrl, monkeypatch):
    """Watchdog: прибор умер — прогон не висит, а корректно останавливается.

    Постановка: silent=True — воркер «мёртв»: команды не слышит,
    кадров не шлёт, done не шлёт. _M3_SND_STALL_MS патчится до 200 мс
    (настоящий — 5000 мс: тест не ждёт 5 секунд); _m3_sweeptime_sec
    возвращает None, чтобы watchdog-интервал считался max(STALL, —),
    т. е. ровно патченной константой, а не 3·sweeptime.

    Проверки:
    - seq закончился (finish(done=False) вызван) в пределах 10 с —
      это В ДВЕСТИ раз быстрее, чем без патча, и всё равно с запасом;
    - в messages попало именно «перестал передавать кадры» — не «какая
      другая» ошибка (например, что прогон упал, а не стопнулся).
    Смысл: пользователь не должен вешать GUI при отрубе прибора.
    """
    h = ctrl
    monkeypatch.setattr(m4m, '_M3_SND_STALL_MS', 200)
    h._m3_sweeptime_sec = lambda: None   # чтобы max() взял патч константы
    h.win._trace_worker.silent = True
    h._m3_snd_play_clicked()
    assert wait_until(lambda: h._m3_snd_seq is None, app, timeout_s=10), \
        'Watchdog не остановил прогон без кадров'
    assert any('перестал передавать кадры' in m for m in h.win._messages), \
        h.win._messages
