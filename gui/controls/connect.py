from gui.styles import Style

# ВЫПАДАЮЩИЙ СПИСОК ЭЛЕМЕНТОВ ДЛЯ ПОДКЛЮЧЕНИЯ К ПРИБОРАМ
SECTION_INSTR = [
    # Анализатор FSVA3013
    {
        'label': 'Анализатор',
        'widgets': [
            {
                "type": "text_box",
                "key": "tb_ip_analyzer",
                "text": '10.255.0.100',
                "stretch": 2,
                "style": Style.TEXT_BOX,
            },
            {
                'type': 'button',
                "key": "but_analyzer_conn",
                "text": 'Подключиться',
                "stretch": 1,
                "style": Style.H_20,
            },
            {
                'type': 'button',
                "key": "but_analyzer_web",
                "icon": "gui/icons/browser.png",
                "stretch": 1,
                "style": Style.BUT_SQUARE,
            },
        ]
    },
    # НЧ Генератор Agilent 33220a
    {
        'label': 'IP ген. НЧ',
        'widgets': [
            {
                "type": "text_box",
                "key": "tb_ip_singen",
                "text": '10.255.0.236',
                "stretch": 2,
                "style": Style.TEXT_BOX,
            },
            {
                'type': 'button',
                "key": "but_singen_conn",
                "text": 'Подключиться',
                "stretch": 1,
                "style": Style.H_20,
            },
            {
                'type': 'button',
                "key": "but_singen_web",
                "icon": "gui/icons/browser.png",
                "stretch": 1,
                "style": Style.BUT_SQUARE,
            },
        ]
    },
    # Генератор ВЧ: COM-порт и скорость обмена
    {
        'label': 'Порт ген. ВЧ',
        'widgets': [
            {
                "type": "combo",
                "key": "combo_port_rfgen",
                "items": [],
                "stretch": 1,
                "style": Style.COMBO_BOX,
            },
            {
                "type": "combo",
                "key": "combo_baud_rfgen",
                "items": ['9600', '19200', '38400', '57600', '115200',
                          '230400', '460800', '921600'],
                "value": '115200',
                "stretch": 1,
                "style": Style.COMBO_BOX,
            },
            {
                'type': 'button',
                "key": "but_rfgen_conn",
                "text": 'Подключиться',
                "stretch": 1,
                "style": Style.H_20,
            },
            {
                'type': 'button',
                'key': 'btn_com_refresh',
                "icon": "gui/icons/refresh.png",
                "style": Style.BUT_SQUARE,
            },
        ]
    },
]
