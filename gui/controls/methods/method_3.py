"""Схема секции метода измерений 3 (поиск сигналов).

SECTION_M3 — верхняя часть (заголовок «Настройки сканирования» и
критерий), применяется общим циклом панелей. Таблица диапазонов
вставляется миксином между SECTION_M3 и SECTION_M3_MID — она должна
стоять ниже критерия и выше кнопок сканирования. SECTION_M3_MID —
кнопки сканирования, «Результаты сканирования» (кнопки файлов,
чекбоксы). Таблица результатов вставляется миксином между
SECTION_M3_MID и SECTION_M3_BOTTOM. SECTION_M3_BOTTOM — заголовок
«Результаты измерений»; строка «список + таблица» добавляется
миксином целиком (кастомная компоновка).
"""

from constants import TRACE_ACC
from gui.styles import Style
from gui.mixins.methods.settings import METHOD3


SECTION_M3 = [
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
                'key': 'm3_criterion',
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

SECTION_M3_MID = [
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
                'key': 'm3_trace_mode',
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
                'key': 'm3_traces_count',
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
                'key': 'm3_scan_start',
                'text': 'Начать сканирование',
                'style': Style.H_20,
                # 'stretch': 1
                'span': 2,
            },
            {
                'type': 'button',
                'key': 'm3_scan_stop',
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
                'key': 'm3_res_open',
                'icon': 'gui/icons/open_file.png',
                'style': Style.BUT_SQUARE
            },
            {
                'type': 'button',
                'key': 'm3_res_save',
                'icon': 'gui/icons/save_file.png',
                'style': Style.BUT_SQUARE
            },
            {
                'type': 'button',
                'key': 'm3_res_clear',
                'icon': 'gui/icons/clear.png',
                'style': Style.BUT_SQUARE
            },
            {
                'type': 'button',
                'key': 'm3_to_meas',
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
                'key': 'm3_filter_criterion',
                'text': 'Фильтр по критерию',
                'stretch': 1
            },
            {
                'type': 'checkbox',
                'key': 'm3_merge_wide',
                'text': 'Объединять широкие',
                'stretch': 1
            },
        ],
    },
]

SECTION_M3_BOTTOM = [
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

SECTION_M3_SND = [
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {'type': 'label', 'text': 'S: (sound)', 'span': 1},
            {'type': 'label', 'text': 'Накопление:', 'span': 1},
            {
                'type': 'combo',
                'key': 'm3_snd_s_acc',
                'items': ['Максимум', 'Минимум', 'Средний'],
                'style': Style.COMBO_BOX,
                'span': 1,
            },
            {'type': 'label', 'text': 'кол-во:', 'align': 'right', 'span': 1},
            {
                'type': 'double',
                'key': 'm3_snd_s_count',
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
                'key': 'm3_snd_n_acc',
                'items': ['Максимум', 'Минимум', 'Средний'],
                'style': Style.COMBO_BOX,
                'span': 1,
            },
            {'type': 'label', 'text': 'кол-во:', 'align': 'right', 'span': 1},
            {
                'type': 'double',
                'key': 'm3_snd_n_count',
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
                'key': 'm3_snd_play',
                'text': 'Запуск измерения',
                'style': Style.H_20,
                'span': 2,
            },
            {
                'type': 'checkbox',
                'key': 'm3_snd_select',
                'text': 'Select',
            },
            {
                'type': 'checkbox',
                'key': 'm3_snd_type',
                'text': METHOD3['type'],
            },
            {'type': 'spacer'},
        ],
    },
]
