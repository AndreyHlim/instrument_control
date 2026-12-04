"""Схема секции метода измерений 2.

SECTION_M2 — верхняя часть (кнопки файлов, режим и положение),
применяется общим циклом панелей. SECTION_M2_BOTTOM — нижняя часть
(каналы S/N, кнопки измерений), применяется миксином метода ПОСЛЕ
добавления таблицы — иначе она встанет ниже этих рядов.

Радиокнопки в одном контейнере hbox образуют исключающую группу
автоматически (общий родитель). Тексты радиокнопок «Положение»
зависят от выбранного режима — их перезаписывает миксин (setText).
"""

from constants import DETECTORS_FSVA, TRACE_ACC
from gui.mixins.methods.settings import METHOD2
from gui.styles import Style

SECTION_M2 = [
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {
                'type': 'button',
                'key': 'm2_open',
                'icon': 'gui/icons/open_file.png',
                'style': Style.BUT_SQUARE,
            },
            {
                'type': 'button',
                'key': 'm2_save',
                'icon': 'gui/icons/save_file.png',
                'style': Style.BUT_SQUARE,
            },
            {
                'type': 'button',
                'key': 'm2_clear',
                'icon': 'gui/icons/clear.png',
                'style': Style.BUT_SQUARE,
            },
            {
                'type': 'button',
                'key': 'm2_clear_all',
                'icon': 'gui/icons/clear_all.png',
                'style': Style.BUT_SQUARE,
            },
            {'type': 'spacer'},
        ],
    },
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {
                'type': 'label',
                'key': 'm2_lbl_mode',
                'text': 'Измерение:',
            },
            {
                'type': 'radio',
                'key': 'm2_mode1',
                'text': METHOD2['mode1'],
                'checked': True,
            },
            {
                'type': 'radio',
                'key': 'm2_mode2',
                'text': METHOD2['mode2'],
            },
            {
                'type': 'radio',
                'key': 'm2_mode3',
                'text': METHOD2['mode3'],
            },
        ],
    },
    {
        'label': None,
        'type': 'hbox',
        'items': [
            {
                'type': 'label',
                'key': 'm2_lbl_pos',
                'text': 'Положение:',
            },
            {
                'type': 'radio',
                'key': 'm2_pos0',
                'text': METHOD2['pos_mode_1_2'][0],
                'checked': True,
            },
            {
                'type': 'radio',
                'key': 'm2_pos1',
                'text': METHOD2['pos_mode_1_2'][1],
            },
            {
                'type': 'radio',
                'key': 'm2_pos2',
                'text': METHOD2['pos_mode_1_2'][2],
            },
        ],
    },
]

SECTION_M2_BOTTOM = [
    {
        'type': 'grid',
        'label': None,
        'rows': [
            [
                {
                    'type': 'label',
                    'key': 'm2_lbl_det',
                    'text': 'Детектор:',
                    'span': 3,
                },
                {
                    'type': 'combo',
                    'key': 'm2_det',
                    'style': Style.COMBO_BOX,
                    'items': list(DETECTORS_FSVA),
                    'value': list(DETECTORS_FSVA)[1],
                    'span': 4,
                },
                {
                    'type': 'label',
                    'key': 'm2_lbl_acc',
                    'text': 'Накопление:',
                    'align': 'right',
                    'span': 3,
                },
                {
                    'type': 'combo',
                    'key': 'm2_acc',
                    'items': list(TRACE_ACC)[:4],
                    'value': 'Average',
                    'style': Style.COMBO_BOX,
                    'span': 3,
                },
            ],
            [
                {
                    'type': 'label',
                    'key': 'm2_lbl_rbw_s',
                    'text': 'RBW [Гц] S, N:',
                    'span': 3,
                },
                {
                    'type': 'combo',
                    'key': 'm2_rbw_s',
                    'items': [str(v) for v in METHOD2['rbw']],
                    'style': Style.COMBO_BOX,
                    'span': 2,
                },
                {
                    'type': 'combo',
                    'key': 'm2_rbw_n',
                    'items': [str(v) for v in METHOD2['rbw']],
                    'style': Style.COMBO_BOX,
                    'span': 2,
                },
                {
                    'type': 'label',
                    'key': 'm2_lbl_acc_count',
                    'text': 'Трасс:',
                    'align': 'right',
                    'span': 3,
                },
                {
                    'type': 'double',
                    'key': 'm2_acc_count',
                    'min': 1,
                    'max': 20,
                    'value': 10,
                    'decimals': 0,
                    'step': 1,
                    'style': Style.SPIN_BOX,
                    'span': 3,

                },
            ],
            [
                {
                    'type': 'button',
                    'key': 'm2_s',
                    'text': 'S',
                    'style': Style.H_20,
                    'span': 3,
                },
                {
                    'type': 'button',
                    'key': 'm2_n',
                    'text': 'N',
                    'style': Style.H_20,
                    'span': 2,
                },
                {
                    'type': 'button',
                    'key': 'm2_stop',
                    'text': 'Стоп',
                    'style': Style.H_20,
                    'span': 2,
                },
                {
                    'type': 'checkbox',
                    'key': 'm2_sel_only',
                    'text': 'Select',
                    'span': 3,
                },
                {
                    'type': 'checkbox',
                    'key': 'm2_screens',
                    'text': 'Screen',
                    'value': True,
                    'span': 3,
                },
            ],
        ],
    },
]
