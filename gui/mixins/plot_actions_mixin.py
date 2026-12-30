import json
import os
import re

import numpy as np
from PyQt6.QtCore import QSize, Qt, QTimer
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (QDialog, QFileDialog, QMessageBox, QToolButton,
                             QVBoxLayout, QWidget)

from constants import (ADD_TRACE_MODE, DETECTORS_FSVA_REV, MARKER_TRACES,
                       TRACE_ACC_REV, TRACE_HOLD, TRACE_OFF, TRACE_ON)
from function import resource_path
from gui.styles import (COL_SPACING, COL_TOP, PLOT_ACTIONS_STRIP_W,
                        PLOT_BTN_GAP, PLOT_BTN_ICON_SIZE, PLOT_BTN_SIZE, Style)


class PlotActionsMixin:
    """Миксин: колонка кнопок поверх правого края основного графика.

    Кнопки — плавающий ребёнок plotWidget (приём как у панели шкалы
    водопада): живут в пустой полосе правого поля осей, внутри рамки
    графика, не входят ни в какой layout.
    """

    ACTIONS = (
        ('but_fullscreen', 'full_screen.png',
         'Развернуть график на весь экран (возврат — закрыть окно)'),
        ('but_screen', 'screen.png', 'Сохранить график в PNG'),
        ('but_export_file', 'to_txt.png', 'Экспорт трассы в TXT/JSON'),
        ('but_open_screen_data', 'open_screen.png', 'Открыть данные экрана'),
        ('but_pausa', 'pausa.png', 'Пауза'),
    )
    _FLT_TXT = 'Текст с разделителями (*.txt)'
    _FLT_JSON = 'JSON (*.json)'

    def settings_plot_actions(self) -> None:
        """Создать плавающую колонку кнопок поверх plotWidget.

        Вызывается после settings_plot: правое поле осей уже расширено
        под полосу кнопок (PLOT_ACTIONS_STRIP_W), геометрия виджета
        ещё нулевая — позиционирование делается в singleShot(0) и далее
        по каждому resize (eventFilter PlotMixin).
        """
        col = QWidget(self.plotWidget)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(COL_SPACING)
        self._paused = False
        self._fs_dialog: QDialog | None = None

        self._plot_action_btns = {}
        for name, icon_file, tip in self.ACTIONS:
            btn = QToolButton(col)
            btn.setObjectName(name)
            btn.setToolTip(tip)
            btn.setStyleSheet(Style.BUT_ICON)
            btn.setFixedSize(PLOT_BTN_SIZE, PLOT_BTN_SIZE)
            btn.setIcon(QIcon(resource_path(f'gui/icons/{icon_file}')))
            btn.setIconSize(QSize(PLOT_BTN_ICON_SIZE, PLOT_BTN_ICON_SIZE))
            if name == 'but_pausa':
                btn.setCheckable(True)
                btn.setIcon(self._pausa_icon())
                btn.toggled.connect(self._on_pausa_toggled)
            else:
                btn.clicked.connect(getattr(self, f'_{name}_clicked'))
            lay.addWidget(btn)
            self._plot_action_btns[name] = btn
        # Без addStretch: колонка ровно по высоте кнопок, не растягивается

        col.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        col.raise_()
        self._plot_actions_col = col
        QTimer.singleShot(0, self._place_plot_actions_col)

    def _pausa_icon(self) -> QIcon:
        """Иконка паузы: Off — pausa.png, On (нажата) — play.png."""
        icon = QIcon()
        icon.addPixmap(QPixmap(resource_path('gui/icons/pausa.png')),
                       QIcon.Mode.Normal, QIcon.State.Off)
        icon.addPixmap(QPixmap(resource_path('gui/icons/play.png')),
                       QIcon.Mode.Normal, QIcon.State.On)
        return icon

    def _on_pausa_toggled(self, checked: bool) -> None:
        """Переключение паузы кнопкой.

        Снятие с паузы в режиме «Мощность в канале»: если обзор прибора
        уже 1.2 ширины канала, сразу отправить set_span — иначе первый
        кадр вернёт узкое окно прибора, область канала вылезет за экран,
        а вид ещё и «прыгнет» назад после наших локальных растяжений.
        Источник обзора — label_span: на паузе опрос не пишет в поля,
        значит в поле лежит приборный спан на момент паузы.
        """
        self._paused = checked
        if not checked and getattr(self, '_chpower_mode', False):
            need = self._chpower_width_hz() * self.CHPOWER_SPAN_MARGIN
            span = self._freq_text_to_hz(self.label_span)
            if span is not None and span < need - 1.0:
                # Уже не на паузе (_paused выше) — _send_cmd безопасен
                self._send_cmd(f'set_span:{need:.0f}')

    def _set_paused(self, paused: bool) -> None:
        """Установить паузу, синхронизировав кнопку без рекурсии."""
        if self._paused == paused:
            return
        self._paused = paused
        btn = self._plot_action_btns.get('but_pausa')
        if btn is not None:
            btn.blockSignals(True)   # setChecked вызовет toggled — глушим
            btn.setChecked(paused)
            btn.blockSignals(False)

    def _ensure_unpaused(self) -> None:
        """Снять паузу при действии, влияющем на отображение."""
        self._set_paused(False)

    def _user_send(self, cmd: str) -> None:
        """Команда прибора, влияющая на отображение: сначала снять паузу.

        Пауза — только GUI: прибору ничего не запрещается, но любое
        пользовательское изменение параметров экрана её сбрасывает,
        иначе изменённое значение будет «заморожено» до снятия паузы.
        """
        self._ensure_unpaused()
        if self._trace_worker is not None:
            self._trace_worker.send_command(cmd)

    def _place_plot_actions_col(self) -> None:
        """Уложить колонку в пустую полосу правого поля осей.

        Полоса — последние PLOT_ACTIONS_STRIP_W пикселей ширины виджета.
        Кнопки центрируются в ней; рамка графика остаётся правее всех
        кликабельных зон, кнопки не её перекрывают.
        """
        col = getattr(self, '_plot_actions_col', None)
        if col is None:
            return
        w = self.plotWidget
        if w.width() < PLOT_ACTIONS_STRIP_W:
            col.setVisible(False)
            return
        strip_left = w.width() - PLOT_ACTIONS_STRIP_W
        x = strip_left + PLOT_BTN_GAP   # ровно PLOT_BTN_GAP от рамки
        col.setGeometry(x, COL_TOP, PLOT_BTN_SIZE,
                        col.sizeHint().height())
        col.setVisible(True)
        col.raise_()   # поверх рамки-накладки после её raise_ в settings_plot

    @staticmethod
    def _screen_freq_name(hz: float) -> str:
        """Частота (Гц) для имени файла PNG: МГц, до 3 знаков после
        запятой (разрешение 1 Гц), хвостовые нули отброшены."""
        mhz = hz / 1e6
        s = f'{mhz:.3f}'.rstrip('0').rstrip('.')
        return s or '0'

    def _but_screen_clicked(self) -> None:
        """Диалог сохранения графика в PNG: имя по умолчанию — центральная
        частота видимой области (пан/зум учтены) или, пока видимой
        области нет, центр окна прибора."""
        center_hz: float | None = None
        vb = self.plotWidget.getPlotItem().getViewBox()
        if self._current_y_min is not None:
            (x_min, x_max), _ = vb.viewRange()
            center_hz = (x_min + x_max) / 2
        if center_hz is None:
            if self._current_x_min is not None \
                    and self._current_x_max is not None:
                center_hz = (self._current_x_min + self._current_x_max) / 2
            else:
                center_hz = self._freq_text_to_hz(self.label_center)
        name = (f'{self._screen_freq_name(center_hz)}.png'
                if center_hz is not None else 'trace.png')
        path, _ = QFileDialog.getSaveFileName(
            self, 'Сохранить график',
            os.path.join(self.work_dir(), name), 'PNG (*.png)')
        if not path:
            return
        if not path.lower().endswith('.png'):
            path += '.png'
        self.plotWidget.grab().save(path)
        self._adopt_dialog_dir(path)

    def _collect_export_data(self) -> dict:
        """Собрать снимок кадра для экспорта: параметры + данные трасс.

        Возвращает сырые значения (Гц, дБ, коды прибора) — строки
        формируют рендеры TXT/JSON. Источники: кэш кадра PlotMixin,
        буферы AccTracesMixin, состояния маркеров MarkersMixin.
        """
        freqs = getattr(self, '_last_freqs', None)
        levels = getattr(self, '_last_levels', None)
        if freqs is None or levels is None or len(freqs) != len(levels):
            freqs = levels = None
        else:
            freqs = [self._round_hz(f) for f in freqs]

        traces = {}
        for n in (1, 2):
            mode = self._acc_mode(n)
            arr = fqs = None
            entry = getattr(self, '_acc_traces', {}).get(n)
            if mode != TRACE_OFF and entry is not None:
                arr = entry.get('arr')
                fqs = entry.get('freqs')
            traces[n] = {
                'on': mode != TRACE_OFF,
                'mode': mode,
                'acc_kind': self._acc_kind_text(n),
                'acc_code': entry.get('kind') if entry is not None else None,
                # Детектор трассы: свой кэш, иначе — детектор прибора
                'det': (entry.get('det') if entry is not None else None)
                or self._main_trace_det,
                'arr': arr if arr is not None and fqs is not None else None,
                'freqs': ([self._round_hz(f) for f in fqs]
                          if fqs is not None else None),
            }

        markers = {}
        for n in (1, 2):
            entry = getattr(self, '_marker_entries', {}).get(n, {})
            line = entry.get('line')
            markers[n] = {
                'on': line is not None and line.isVisible(),
                'trc': MARKER_TRACES[entry.get('trace_idx', 1) - 1],
                'freq': self._round_hz(entry.get('freq')),
            }
        tran_range = getattr(self, '_current_tran_range', None)
        return {
            'freq_start': self._round_hz(self._current_x_min),
            'freq_stop': self._round_hz(self._current_x_max),
            'span': (self._round_hz(self._current_x_max - self._current_x_min)
                     if self._current_x_min is not None else None),
            'rbw': self._round_hz(getattr(self, '_rbw_hz', None)),
            'vbw': self._round_hz(getattr(self, '_vbw_hz', None)),
            'det': self._main_trace_det,
            'acc': self._main_trace_acc,
            'traces': traces,
            'markers': markers,
            'ref_lvl': self._current_reflevel,
            'range': self._current_range,
            'amp_unit': self._current_amp_unit,
            'freqs': freqs,
            'levels': levels,
            # Легенда PA/калибровки: значения из кэша легенды графика
            'preamp': getattr(self, '_current_preamp', None),
            'tran_name': getattr(self, '_current_tran_name', None),
            'tran_start_hz': (self._round_hz(tran_range[0])
                              if tran_range else None),
            'tran_stop_hz': (self._round_hz(tran_range[1])
                             if tran_range else None),
        }

    def _acc_kind_text(self, num: int) -> str:
        """Текст вида накопления трассы num для экспорта/снимков.

        Явный вид (kind — метод 1 или загруженный снимок) — короткая
        форма 'Max'/'Min'/'Aver'/'Writ', как в легенде. Иначе — текст
        комбобокса трассы, как раньше.
        """
        entry = getattr(self, '_acc_traces', {}).get(num)
        if entry is not None and entry.get('kind') is not None:
            return entry['kind'].capitalize()
        combo = getattr(self, f'trc_{num}_acc', None)
        return combo.currentText() if combo is not None else ''

    def _next_trace_name(self) -> str:
        """Имя trace_NNNN, свободное в рабочей папке: max + 1.

        Расширение — по последнему экспорту в этой сессии (первый —
        txt). Считаются имена ровно вида trace_<числа>.<расширение>,
        регистр не важен; пропуски в нумерации не заполняются —
        имя только растёт, сохранённые файлы не затираются.
        """
        ext = 'json' if getattr(self, '_export_last_json', False) else 'txt'
        top = -1
        try:
            for fn in os.listdir(self.work_dir()):
                m = re.fullmatch(rf'trace_(\d+)\.{ext}', fn, re.IGNORECASE)
                if m:
                    top = max(top, int(m.group(1)))
        except OSError:
            pass   # папка недоступна — начнём с 0000, диалог решит конфликт
        return f'trace_{top + 1:04d}.{ext}'

    def _but_export_file_clicked(self) -> None:
        """Диалог экспорта кадра: TXT или JSON — по выбранному фильтру.

        Имя по умолчанию — первый свободный номер trace_NNNN (счётчик
        раздельный для txt и json). Стартовый фильтр подставляется
        под расширение предложенного имени: иначе Qt дописал бы к
        '.json' суффикс дефолтного фильтра '.txt'.
        """
        d = self._collect_export_data()
        proposed = 'json' if getattr(
            self, '_export_last_json', False) else 'txt'
        flt_init = self._FLT_JSON if proposed == 'json' else self._FLT_TXT
        path, flt = QFileDialog.getSaveFileName(
            self, 'Экспорт данных',
            os.path.join(self.work_dir(), self._next_trace_name()),
            f'{self._FLT_TXT};;{self._FLT_JSON}', flt_init)
        if not path:
            return
        want = self._export_format_from_dialog(path, flt, flt_init, proposed)
        self._export_last_json = want == 'json'
        if not path.lower().endswith(f'.{want}'):
            path += f'.{want}'
        if want == 'json':
            self._export_json(path, d)
        else:
            self._export_txt(path, d)

    def _export_format_from_dialog(
        self, path: str, flt: str, flt_init: str, proposed: str
    ) -> str:
        """Формат сохранения по диалогу; попутно снять дописку Qt.

        Дописка — это удвоенный хвост из двух известных расширений
        ('trace_0001.json.txt'): Qt приписывает к имени суффикс
        выбранного фильтра. Фильтр, оставленный пользователем без
        изменений, не авторитетнее расширения предложенного имени —
        пользователь имя не правил, значит хочет именно его формат.
        """
        want_ext = None
        if flt != flt_init:
            # Фильтр сменён вручную — выбор пользователя главнее имени
            want_ext = 'json' if 'JSON' in flt else 'txt'
            # На части платформ при смене фильтра дописка идёт поверх
            # предложенного имени ('.txt.json') — снимаем чужой хвост
            other = 'txt' if want_ext == 'json' else 'json'
            low = path.lower()
            if low.endswith(f'.{other}.{want_ext}'):
                path = path[:-len(f'.{other}.{want_ext}')] + f'.{want_ext}'
        else:
            low = path.lower()
            for a, b in (('.json', '.txt'), ('.txt', '.json')):
                if low.endswith(a + b):
                    path = path[:-len(b)]   # снять дописку Qt
                    break
            low = path.lower()
            if low.endswith('.json'):
                want_ext = 'json'
            elif low.endswith('.txt'):
                want_ext = 'txt'
            else:
                want_ext = proposed
        return want_ext

    @staticmethod
    def _fmt_opt(fmt, value) -> str:
        """Значение строкой или '—', если оно ещё не приходило."""
        return '—' if value is None else fmt(value)

    @staticmethod
    def _fmt_amp(v) -> str:
        """Амплитуда ячейкой: фиксированные 4 знака; NaN/None — пустая."""
        if v is None or v != v:   # NaN не равен сам себе
            return ''
        return f'{float(v):.4f}'

    @staticmethod
    def _round_hz(value) -> float | None:
        """Частота с точностью 1 Гц (квантуем округлением), None — как есть."""
        return None if value is None else float(round(value))

    def _export_txt(self, path: str, d: dict) -> None:
        """Записать кадр в TXT: параметры, затем столбцы через \\t."""
        fmt = self._format_freq
        det = d['det']
        acc = d['acc']
        det_txt = DETECTORS_FSVA_REV.get(det, det) if det else '—'
        acc_txt = TRACE_ACC_REV.get(acc, acc) if acc else '—'
        unit = d['amp_unit'] or '—'

        lines = [
            f'Начало диапазона: {self._fmt_opt(fmt, d["freq_start"])}',
            f'Конец диапазона: {self._fmt_opt(fmt, d["freq_stop"])}',
            f'Ширина обзора: {self._fmt_opt(fmt, d["span"])}',
            f'RBW / VBW: {self._fmt_opt(fmt, d["rbw"])} / '
            f'{self._fmt_opt(fmt, d["vbw"])}',
            f'Основная трасса: {det_txt}, {acc_txt}',
        ]
        for n in (1, 2):
            t = d['traces'][n]
            if t['on']:
                det_n = (DETECTORS_FSVA_REV.get(t['det'], t['det'])
                         if t['det'] else None)
                suffix = ' (hold)' if t['mode'] == TRACE_HOLD else ''
                lines.append(
                    f'Трасса {n}: {det_n or det_txt}, '
                    f'{t["acc_kind"] or "—"}{suffix}')
            else:
                lines.append(f'Трасса {n}: отсутствует')
        for n in (1, 2):
            m = d['markers'][n]
            if m['on'] and m['freq'] is not None:
                lines.append(
                    f'Маркер {n}: {m["trc"].lower()}, '
                    f'частота: {fmt(m["freq"])}')
            else:
                lines.append(f'Маркер {n}: отсутствует')
        ref, rng = d['ref_lvl'], d['range']
        lines.append(
            f'Ref lvl, range: '
            f'{f"{ref:g} {unit}" if ref is not None else "—"}, '
            f'{f"{rng:g} dB" if rng is not None else "—"}')
        lines.append('Графики:')

        # Столбцы: частота + основная + включённые трассы
        freqs, levels = d['freqs'], d['levels']
        cols = []
        if freqs is not None:
            cols.append(('частота, Hz',
                         [f'{f:.0f}' for f in freqs]))
            if levels is not None:
                cols.append((f'Основной, {unit}',
                             [self._fmt_amp(v) for v in levels]))
            for n in (1, 2):
                t = d['traces'][n]
                if t['on'] and t['arr'] is not None \
                        and self._trace_intersects(freqs, t):
                    cols.append(
                        (f'Трасса {n}, {unit}',
                         self._trace_txt_column(freqs, t)))

        if cols:
            lines.append('\t'.join(h for h, _ in cols))
            for row in zip(*(vals for _, vals in cols)):
                lines.append('\t'.join(row))

        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')

    def _trace_txt_column(self, main_freqs, t: dict) -> list[str]:
        """Столбец трассы для TXT: значения на сетке основной трассы.

        On-трасса лежит на сетке кадра — интерполяция возвращает
        значения точка-в-точку. Hold-трасса со своей (замороженной)
        сеткой: внутри её диапазона — линейная интерполяция, за
        пределами — пустая ячейка (данных нет).
        """
        fa = np.asarray(t['freqs'], dtype=float)
        la = np.asarray(t['arr'], dtype=float)
        if fa[0] > fa[-1]:               # интерполяция требует возрастания X
            fa, la = fa[::-1], la[::-1]

        # NaN в буфере — заполнить интерполяцией по валидным точкам,
        # иначе np.interp протащит NaN в середину диапазона
        if np.isnan(la).any():
            idx = np.arange(len(la))
            valid = np.isfinite(la)
            if not valid.any():
                return [''] * len(main_freqs)
            la = np.interp(idx, idx[valid], la[valid])

        targets = np.asarray(main_freqs, dtype=float)
        in_range = (targets >= fa[0]) & (targets <= fa[-1])
        vals = np.interp(targets[in_range], fa, la)

        col = [''] * len(targets)
        it = iter(vals)
        for i, ok in enumerate(in_range):
            if ok:
                col[i] = self._fmt_amp(next(it))
        return col

    @staticmethod
    def _trace_intersects(main_freqs, t: dict) -> bool:
        """Есть ли пересечение сетки трассы с окном основной трассы.

        Замороженная (hold) трасса, целиком ушедшая за экран, столбца
        в TXT не получает: колонка из одних пустых ячеек — визуальный
        шум. В JSON она сохраняется как раньше, без обрезки.
        """
        fa = t['freqs']
        lo, hi = (fa[0], fa[-1]) if fa[0] <= fa[-1] else (fa[-1], fa[0])
        return hi >= main_freqs[0] and lo <= main_freqs[-1]

    def _but_open_screen_data_clicked(self) -> None:
        """Выбрать файл снимка и загрузить его."""
        path, _ = QFileDialog.getOpenFileName(
            self, 'Загрузка снимка', self.work_dir(), 'JSON (*.json)')
        if not path:
            return
        self._load_screen_file(path)

    def _load_screen_file(self, path: str) -> None:
        """Загрузить снимок path на основной график."""
        if not path:
            return
        try:
            with open(path, encoding='utf-8') as f:
                payload = json.load(f)
            if not isinstance(payload, dict):
                raise ValueError('файл не содержит словаря')
            for key in ('freq_start_hz', 'freq_stop_hz'):
                if key not in payload:
                    raise ValueError(f'нет ключа {key}')
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            QMessageBox.warning(
                self, 'Открытие данных',
                f'Файл не читается как снимок экрана:\n{exc}')
            return
        self._apply_screen_data(payload)

    def _adopt_dialog_dir(self, path: str) -> None:
        """Рабочая директория следует за местом последнего сохранения.

        Решение в пользу «следует»: измерения обычно складываются в
        один каталог сессии, и повторные сохранения без блуждания по
        диску ценнее строгой привязки к кнопке. Если захотите строгую —
        удалите вызовы _adopt_dialog_dir, состояние изменит только она.
        """
        d = os.path.dirname(os.path.abspath(path))
        if d != self.work_dir():
            self._set_work_dir(d)

    def _apply_screen_data(self, p: dict) -> None:
        """Показать снимок из файла: трассы в Hold, основная — в паузе.

        Работает и без подключения прибора: данные берутся из файла,
        команды прибору не отправляются. Пауза устанавливается
        программно и снимается обычными путями (_user_send / мышь).
        """
        # Сигналы комбо/чекбоксов глушим на время загрузки: программные
        # изменения не должны ни снять паузу раньше времени, ни уйти
        # прибору командами
        blocked = [w for n in (1, 2)
                   for w in (getattr(self, f'trc_{n}_on', None),
                             getattr(self, f'trc_{n}_acc', None)) if w]
        blocked += [w for w in (self.combo_mrk_trace, self.chk_mrk_hold,
                                self.chk_mrk_autopeak) if w is not None]
        for w in blocked:
            w.blockSignals(True)
        try:
            self._load_screen_state(p)
        finally:
            for w in blocked:
                w.blockSignals(False)

    def _load_screen_state(self, p: dict) -> None:
        """Заполнить кэши, кривую, буферы и маркеры значениями файла."""
        # --- Окно X и Y-диапазон ---
        self._current_x_min = p.get('freq_start_hz')
        self._current_x_max = p.get('freq_stop_hz')
        self._current_reflevel = p.get('ref_lvl')
        self._current_range = p.get('range')
        if (
            self._current_reflevel is not None
            and self._current_range is not None
        ):
            self._current_y_max = self._current_reflevel
            self._current_y_min = self._current_reflevel - self._current_range

        # --- RBW/VBW и единицы: и отображение, и будущий экспорт ---
        self._rbw_hz = p.get('rbw_hz')
        self._vbw_hz = p.get('vbw_hz')
        self._rbw_str = (self._format_freq(self._rbw_hz)
                         if self._rbw_hz is not None else '')
        self._vbw_str = (self._format_freq(self._vbw_hz)
                         if self._vbw_hz is not None else '')
        self._current_amp_unit = p.get('ampl_unit')
        self._m1_refresh_unit()
        t0 = p.get('trace_0') or {}
        self._main_trace_det = t0.get('trc_det')
        self._main_trace_acc = t0.get('trc_acc')

        # --- Легенда PA/калибровки из снимка ---
        # Отсутствующие ключи (старые снимки) дают None: легенда
        # честно покажет пустоту, а не выдуманное состояние
        self._current_preamp = p.get('preamp')
        self._current_tran_name = p.get('tran_name')
        tr_start = p.get('tran_start_hz')
        tr_stop = p.get('tran_stop_hz')
        self._current_tran_range = (
            (tr_start, tr_stop)
            if tr_start is not None and tr_stop is not None else None)
        self._update_pa_tran_label()

        # --- Основная трасса: кривая и кэш ---
        data0 = p.get('trc_0_data') or []
        freqs = [row[0] for row in data0] or None
        levels = [row[1] for row in data0] or None
        self._last_freqs = freqs
        self._last_levels = levels
        self._curve.setData(freqs or [], levels or [])

        # --- Доп. трассы: включённые — строго в Hold ---
        self._load_acc_traces(p)

        # --- Маркеры ---
        if hasattr(self, '_marker_entries'):
            self._load_markers(p)

        # --- Перерисовать сетки/метки по загруженному окну ---
        vb = self.plotWidget.getPlotItem().getViewBox()
        self._updating_from_state = True
        if self._current_x_min is not None:
            vb.setRange(xRange=(self._current_x_min, self._current_x_max),
                        padding=0)
            self._update_x_grid(self._current_x_min, self._current_x_max)
        if self._current_y_min is not None:
            vb.setRange(yRange=(self._current_y_min, self._current_y_max),
                        padding=0)
            self._update_y_grid(self._current_y_min, self._current_y_max)
        self._updating_from_state = False
        if self._current_x_min is not None:
            self._update_info_labels(self._current_x_min, self._current_x_max)
        if hasattr(self, '_marker_entries'):
            self._markers_reposition()
            self._update_markers_legend()
        self._m1_refresh_unit()

        # Гасим взведённый до паузы дебаунс окна X: его выстрел после
        # _set_paused(True) снял бы паузу и перестроил прибор (set_cf/
        # set_span), затерев показанный Hold-кадр живым. Программная
        # смена окна — не пользовательское действие: прибору двигаться
        # незачем, и pending обязан не дожить до выстрела.
        self._x_debounce.stop()
        self._pending_x_range = None
        self._set_paused(True)

    def _load_acc_traces(self, p: dict) -> None:
        """Загрузить доп. трассы из файла: включённые — в Hold.

        Сигналы контроллов уже заглушены вызывающим кодом. Трассы
        очищаются явно (_acc_clear), а не через _reset_acc_traces:
        тот пропускает Hold-трассы, а при повторной загрузке файла
        именно они остались бы с кривой прошлого снимка.
        """
        hold_text = next(
            (t for t, v in ADD_TRACE_MODE.items() if v == TRACE_HOLD), None)
        for n in (1, 2):
            self._acc_clear(n)
            t = p.get(f'trace_{n}') or {}
            on = bool(t.get('on'))
            combo_on = getattr(self, f'trc_{n}_on', None)
            if combo_on is not None:
                combo_on.setCurrentText(TRACE_ON if on else TRACE_OFF)
            if not on:
                continue
            combo_acc = getattr(self, f'trc_{n}_acc', None)
            if combo_acc is not None:
                combo_acc.setCurrentText(hold_text or TRACE_HOLD)
            data = p.get(f'trc_{n}_data') or []
            if data:
                self._load_hold_trace(
                    n, [row[0] for row in data], [row[1] for row in data])
            # Детектор трассы: новое поле, у старых снимков — детектор
            # прибора на момент снимка
            self._acc_entries()[n]['det'] = (
                t.get('trace_det') or self._main_trace_det)
            # Вид накопления из снимка: код вида ('writ'/'max'/'min'/
            # 'aver') кладётся в kind — легенда покажет короткое имя
            # метода, которым снимок снят, а не состояние комбобокса
            code = t.get('trc_acc')
            if code in ADD_TRACE_MODE.values():
                self._acc_entries()[n]['kind'] = code
        self._update_acc_legend()

    def _load_markers(self, p: dict) -> None:
        """Загрузить маркеры из файла: on — с частотой и трассой."""
        for n in (1, 2):
            m = p.get(f'marker_{n}') or {}
            entry = self._marker_entries[n]
            entry['hold'] = False
            entry['autopeak'] = False
            on = bool(m.get('on')) and m.get('freq_hz') is not None
            if on:
                trc = m.get('trc')
                entry['trace_idx'] = (
                    MARKER_TRACES.index(trc) + 1
                    if trc in MARKER_TRACES else 1)
                entry['freq'] = m['freq_hz']
                # Программное включение: clicked молчит —
                # всю логику включения делает обработчик напрямую
                self._marker_btns[n].setChecked(True)
                self._on_m_btn_clicked(n, True)
            else:
                self._marker_btns[n].setChecked(False)
                self._on_m_btn_clicked(n, False)

    def _build_json_payload(self, d: dict) -> dict:
        """Собрать словарь снимка для JSON из собранных данных.

        Выделено из _export_json: тот же формат нужен и автоснимкам
        метода 1, которые дописываются в существующий файл.
        """
        det = d['det']
        traces = {}
        for n in (1, 2):
            t = d['traces'][n]
            acc_code = t.get('acc_code') or (
                ADD_TRACE_MODE.get(t['acc_kind']) if t['acc_kind'] else None)
            traces[f'trace_{n}'] = {
                'on': t['on'],
                'trc_det': det,
                'trace_det': t['det'],
                'trc_acc': acc_code,
            }
        markers = {}
        for n in (1, 2):
            m = d['markers'][n]
            markers[f'marker_{n}'] = {
                'on': m['on'] and m['freq'] is not None,
                'trc': m['trc'],
                'freq_hz': m['freq'] if m['on'] else None,
            }
        payload = {
            'freq_start_hz': d['freq_start'],
            'freq_stop_hz': d['freq_stop'],
            'span_hz': d['span'],
            'rbw_hz': d['rbw'],
            'vbw_hz': d['vbw'],
            'trace_0': {'on': d['freqs'] is not None,
                        'trc_det': det, 'trc_acc': d['acc']},
            **traces,
            **markers,
            'ref_lvl': d['ref_lvl'],
            'ampl_unit': d['amp_unit'],
            'range': d['range'],
            'preamp': d['preamp'],
            'tran_name': d['tran_name'],
            'tran_start_hz': d['tran_start_hz'],
            'tran_stop_hz': d['tran_stop_hz'],
        }
        for key, (f_arr, v_arr) in (
                ('trc_0_data', (d['freqs'], d['levels'])),
                ('trc_1_data', (d['traces'][1]['freqs'],
                                d['traces'][1]['arr'])),
                ('trc_2_data', (d['traces'][2]['freqs'],
                                d['traces'][2]['arr']))):
            payload[key] = ([[f, a] for f, a in zip(f_arr, v_arr)]
                            if f_arr is not None and v_arr is not None else [])
        return payload

    def _export_json(self, path: str, d: dict) -> None:
        """Записать кадр в JSON: коды прибора и сырые значения."""
        payload = self._build_json_payload(d)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)

    def _but_fullscreen_clicked(self) -> None:
        """Вход в полноэкранный режим графика.

        Тот же виджет переезжает в отдельное окно QDialog — копия не
        делается, вся сцена (маркеры, область канала, легенды) и поток
        кадров остаются живыми и идентичными. Обратный путь — закрытие
        окна: Esc или крестик (кнопка в полноэкране скрыта).
        """
        if self._fs_dialog is not None:
            # Страховка: кнопка в полноэкране скрыта, но если состояние
            # рассинхронизировалось — сначала вернуть виджет на место
            self._exit_fullscreen()
            return
        dlg = QDialog(self)
        dlg.setWindowTitle('График')
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(0, 0, 0, 0)
        # addWidget сам убирает plotWidget из layout_mid и меняет родителя
        lay.addWidget(self.plotWidget)
        dlg.finished.connect(self._exit_fullscreen)
        self._fs_dialog = dlg
        self._plot_action_btns['but_fullscreen'].setVisible(False)
        dlg.showFullScreen()
        self._fs_apply_line_width(self.FS_LINE_WIDTH_FACTOR)
        # Колонка кнопок и рамка — дети plotWidget, их геометрию
        # пересчитает eventFilter по Resize; singleShot — для первого
        # прохода, как при старте приложения
        QTimer.singleShot(0, self._place_plot_actions_col)

    def _exit_fullscreen(self) -> None:
        """Вернуть график в главный window: тот же слот layout_mid,
        тот же индекс 1 (между widget_4 и widget_6)."""
        dlg = self._fs_dialog
        if dlg is None:
            return
        self._fs_dialog = None
        dlg.finished.disconnect(self._exit_fullscreen)
        # insertWidget репарентит виджет обратно в widget_2
        self.layout_mid.insertWidget(1, self.plotWidget)
        dlg.deleteLater()
        self._plot_action_btns['but_fullscreen'].setVisible(True)
        self._fs_apply_line_width(1.0)
        QTimer.singleShot(0, self._place_plot_actions_col)
