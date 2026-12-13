"""Схема секции «Акустический триггер».

SECTION_TRIG — микрофонный триггер внешнего сигнала: частота,
порог, кнопка проверки и индикатор уровня. Чекбокс «Ждать внешний
сигнал» зарезервирован под режим прогона метода 3 (автомат по
внешним сигналам) — врезка идёт следующим шагом.

Индикатор уровня и строка состояния добавляются в секцию из кода
(TrigMixin): прогресс-бару нужны живые ссылки — в декларативной
схеме их не выразить.
"""

from gui.styles import Style

SECTION_TRIG = [
    {
        'type': 'grid',
        'rows': [
            [
                {
                    'type': 'label',
                    'text': 'Частота',
                    'style': Style.LBL_ROW,
                    'align': 'center',
                    'span': 2,
                },
                {
                    'type': 'double',
                    'key': 'tb_trig_freq',
                    'min': 100,
                    'max': 20000,
                    'value': 3333,
                    'decimals': 0,
                    'suffix': ' Гц',
                    'style': Style.SPIN_BOX,
                    'span': 2,
                },
                {
                    'type': 'label',
                    'text': 'Порог',
                    'style': Style.LBL_ROW,
                    'align': 'right',
                    'span': 2,
                },
                {
                    'type': 'double',
                    'key': 'tb_trig_thr',
                    'min': -90,
                    'max': 0,
                    'value': -40,
                    'decimals': 0,
                    'suffix': ' dB',
                    'style': Style.SPIN_BOX,
                    'span': 2,
                },
                {
                    'type': 'button',
                    'key': 'but_trig_check',
                    'text': 'Проверить',
                    'style': Style.H_20,
                    'span': 3,
                },
            ],
            [
                {
                    'type': 'checkbox',
                    'key': 'check_acoustic_trig',
                    'text': 'Ждать внешний акустический сигнал',
                    'span': 8,
                },
                {
                    'type': 'button',
                    'key': 'but_trig_cal',
                    'text': 'Калибровка',
                    'style': Style.H_20,
                    'span': 3,
                },
            ],
        ],
    }
]
