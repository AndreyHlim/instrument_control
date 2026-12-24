"""Схема контролов секции «Метод измерений 4».

Структура секции идентична методу 3: MID (критерий, полосы, накопление,
запуск скана), BOTTOM (файлы результатов, перенос), звуки (пакеты S/N,
запуск прогона, «Select»). Разница только в заголовках таблицы звуков
и в шаблоне звуков — тот приходит из METHOD4['sounds_ranges'], не из GUI.
"""

from constants import TRACE_ACC
from gui.styles import Style

SECTION_M4 = [
    {
        'type': 'label',
        'text': 'Настройки сканирования',
        'style': Style.LBL_BOLD,
    },
    {
        'label': 'Критерий:',
        'type': 'hbox',
        'items': [
            {
                'type': 'double',
                'key': 'm4_criterion',
                'min': 0, 'max': 50,
                'decimals': 0,
                'step': 1,
                'value': 10,
                'suffix': ' dB',
                'style': Style.SPIN_BOX,
                'stretch': 1,
            },
            {
                'type': 'checkbox',
                'key': 'check_line_sin',
                'text': 'Линии',
            },
        ],
    },
]

SECTION_M4_MID = [
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {
                'type': 'label',
                'text': 'Накопление:',
                'span': 1,
            },
            {
                'type': 'combo',
                'key': 'm4_trace_mode',
                'items': list(TRACE_ACC)[:4],
                'style': Style.COMBO_BOX,
                'span': 1,
            },
            {
                'type': 'label',
                'text': 'Количество:',
                'align': 'right',
                'span': 1,
            },
            {
                'label': 'Трасс:',
                'type': 'double',
                'key': 'm4_traces_count',
                'decimals': 0,
                'min': 1,
                'max': 20,
                'value': 5,
                'style': Style.SPIN_BOX,
                'span': 1,
            },
        ],
    },
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {
                'type': 'button',
                'key': 'm4_scan_start',
                'text': 'Начать сканирование',
                'style': Style.H_20,
                # 'stretch': 1
                'span': 2,
            },
            {
                'type': 'button',
                'key': 'm4_scan_stop',
                'text': 'Стоп',
                'style': Style.H_20,
                # 'stretch': 1
                'span': 2,
            },
        ],
    },
    {
        'type': 'label',          # пустая строка-разделитель
        'text': '',
        'style': Style.LBL_ROW,
    },
    {
        'type': 'label',
        'text': 'Результаты сканирования',
        'style': Style.LBL_BOLD,
    },
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {
                'type': 'button',
                'key': 'm4_res_open',
                'icon': 'gui/icons/open_file.png',
                'style': Style.BUT_SQUARE
            },
            {
                'type': 'button',
                'key': 'm4_res_save',
                'icon': 'gui/icons/save_file.png',
                'style': Style.BUT_SQUARE
            },
            {
                'type': 'button',
                'key': 'm4_res_clear',
                'icon': 'gui/icons/clear.png',
                'style': Style.BUT_SQUARE
            },
            {
                'type': 'button',
                'key': 'm4_to_meas',
                'text': 'В измерения',
                'style': Style.H_20
            },
            {'type': 'spacer'},
        ],
    },
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {
                'type': 'checkbox',
                'key': 'm4_filter_criterion',
                'text': 'Фильтр по критерию',
                'stretch': 1
            },
            {
                'type': 'checkbox',
                'key': 'm4_merge_wide',
                'text': 'Объединять широкие',
                'stretch': 1
            },
        ],
    },
]

SECTION_M4_BOTTOM = [
    {
        'type': 'label',          # пустая строка-разделитель
        'text': '',
        'style': Style.LBL_ROW,
    },
    {
        'type': 'label',
        'text': 'Результаты измерений',
        'style': Style.LBL_BOLD,
    },
]

SECTION_M4_SND = [{
        'label': None,
        'type': 'hbox',
        'items': [
            {'type': 'label', 'text': 'S: (sound)', 'span': 1},
            {'type': 'label', 'text': 'Накопление:', 'span': 1},
            {
                'type': 'combo',
                'key': 'm4_snd_s_acc',
                'items': ['Максимум', 'Минимум', 'Средний'],
                'value': 'Максимум',
                'style': Style.COMBO_BOX,
                'span': 1,
                'enabled': False,
            },
            {'type': 'label', 'text': 'кол-во:', 'align': 'right', 'span': 1},
            {
                'type': 'double',
                'key': 'm4_snd_s_count',
                'decimals': 0, 'min': 1, 'max': 20, 'step': 1, 'value': 10,
                'style': Style.SPIN_BOX,
                'span': 1,
            },
        ],
    },
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {'type': 'label', 'text': 'N: (mute)', 'span': 1},
            {'type': 'label', 'text': 'Накопление:', 'span': 1},
            {
                'type': 'combo',
                'key': 'm4_snd_n_acc',
                'items': ['Максимум', 'Минимум', 'Средний'],
                'style': Style.COMBO_BOX,
                'span': 1,
            },
            {'type': 'label', 'text': 'кол-во:', 'align': 'right', 'span': 1},
            {
                'type': 'double',
                'key': 'm4_snd_n_count',
                'decimals': 0, 'min': 1, 'max': 20, 'step': 1, 'value': 10,
                'style': Style.SPIN_BOX,
                'span': 1,
            },
        ],
    },
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {
                'type': 'button',
                'key': 'm4_snd_play',
                'text': 'Запуск измерения',
                'style': Style.H_20,
                'span': 2,
            },
            {
                'type': 'checkbox',
                'key': 'm4_snd_select',
                'text': 'Select',
            },
            {'type': 'spacer'},
        ],
    },
]
