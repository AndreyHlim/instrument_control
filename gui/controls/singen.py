"""Схема секции «Управление генератором НЧ».

SECTION_SINGEN — управление источником сигнала. Первый ряд — выбор
источника: аудиоразъём компьютера (jack) или внешний IP-генератор
(Agilent 33220A). Две радиокнопки в одном контейнере образуют
исключающую группу автоматически.
"""

from constants import SIGNAL_FORMS
from gui.styles import Style

SECTION_SINGEN = [
    {
        "label": "Источник\t",
        "widgets": [
            {
                "type": "radio",
                "key": "radio_src_jack",
                "text": "Аудиовыход ПК",
                "checked": True,
                "stretch": 2,
            },
            {
                "type": "radio",
                "key": "radio_src_ext",
                "text": "IP генератор",
                "stretch": 1,
            },
        ],
    },
    {
        "type": "grid",
        "label": None,
        "rows": [
            [
                {
                    "type": "label",
                    "text": "Частота",
                    "style": Style.LBL_ROW,
                    "align": "center",
                },
                {
                    "type": "double",
                    "key": "tb_freq_sin",
                    "min": 100,
                    "max": 20000,
                    "value": 1000,
                    "decimals": 0,
                    "suffix": " Гц",
                    "style": Style.SPIN_BOX,
                    "span": 1,
                },
                {
                    "type": "label",
                    "text": "Напряжение",
                    "align": "center",
                    "style": Style.LBL_ROW,
                    "span": 1,
                },
                {
                    "type": "double",
                    "key": "tb_lvl_sound",
                    "min": 0,
                    "max": 4,
                    "value": 0.1,
                    "step": 0.1,
                    "suffix": " В",
                    "style": Style.SPIN_BOX,
                    "span": 1,
                },
            ],
            [
                {
                    "type": "label",
                    "text": "Форма",
                    "style": Style.LBL_ROW,
                    "align": "center",
                },
                {
                    "type": "combo",
                    "key": "combo_form_sound",
                    "items": SIGNAL_FORMS,
                    "style": Style.COMBO_BOX,
                    "span": 2,
                },
                {
                    "type": "button",
                    "key": "but_sound_on",
                    "text": "Вкл",
                    "checkable": True,
                    "style": Style.BUT_SOUND_ON,
                    "span": 1,
                },
            ],
        ],
    },
]
