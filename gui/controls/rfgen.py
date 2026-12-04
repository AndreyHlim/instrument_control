"""Схема секции «Управление генератором ВЧ».

SECTION_RFGEN — частота, уровень и выход ВЧ-генератора.
"""

from gui.styles import Style

SECTION_RFGEN = [
    {
        'label': None,
        'widgets': [
            {
                "type": "label",
                "text": "Частота",
                "style": Style.LBL_ROW,
                "align": "center",
            },
            {
                "type": "freq_edit",
                "key": "rf_freq",
                "text": "1 ГГц",
                "style": Style.TEXT_BOX,
            },
            {
                "type": "label",
                "text": "Уровень",
                "align": "center",
                "style": Style.LBL_ROW,
            },
            {
                "type": "double",
                "key": "rf_level",
                "min": -8,
                "max": 22,
                "value": 0,
                "decimals": 1,
                "step": 0.5,
                "suffix": " dBm",
                "style": Style.SPIN_BOX,
            },
            {
                "type": "button",
                "key": "but_rfgen_out",
                "text": "Вкл",
                "checkable": True,
                "style": Style.BUT_SOUND_ON,
            },
        ],
    },
]
