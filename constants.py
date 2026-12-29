RBW_TYPES_FILTER = ['Normal (3dB)', 'CISPR (6dB)', 'Cannel',
                    'RRC', '5-Pole', 'MIL (6dB)']

FREQ_DIM = {
    'ГГц': 1e9,
    'МГц': 1e6,
    'кГц': 1e3,
    'Гц': 1.0,
}

AMP_UNITS = ['dBm', 'dBµV', 'dBmV', 'V', 'W',
             'dBV', 'dBµV/Hz', 'dBmV/Hz', 'dBµV/m', 'dBµA/m']

PREAMP_VAL = ['Off', '15 dB', '30 dB']

SIGNAL_FORMS = ['SINusoid', 'SQUare', 'RAMP',
                'NRAMp', 'TRIangle', 'NOISe']

DETECTORS_FSVA = {
    'Auto Peak': 'APE',
    'Positive Peak': 'POS',
    'Negative Peak': 'NEG',
    'RMS': 'RMS',
    'Average': 'AVER',
    'Sample': 'SAMP',
    'Quasi-Peak': 'QPE',
}
DETECTORS_FSVA_REV = {v: k for k, v in DETECTORS_FSVA.items()}

TRACE_ACC = {
    'Clear Write': 'WRIT',
    'Max Hold': 'MAXH',
    'Min Hold': 'MINH',
    'Average': 'AVER',
    'View': 'VIEW',
    'Blank': 'BLAN',
}
TRACE_ACC_REV = {v: k for k, v in TRACE_ACC.items()}

ANT_NAMES = {
    "''": 'Не выбрана (0 дБ)',
    "'VULB-9160'": 'VULB9160 зав.№ 9160-3397',
    "'P6-59-886'": 'П6-59 зав.№ 886',
    "'P6-59-885'": 'П6-59 зав.№ 885',
    "'P6-70'": 'П6-70 магнитная',
    "'P6-71'": 'П6-71 электрическая',
    "'TK-16M-136'": 'Токосъёмник ТК-16М sn 136',
}

ADD_TRACE = ['Максимум', 'Минимум', 'Средний']

ADD_TRACE_MODE = {
    'Максимум': 'max',
    'Минимум': 'min',
    'Средний': 'aver',
    # Тексты комбобоксов измерений S/N (метод 1): прямые соответствия
    # тем же видам буфера. Словарь используется только в прямую сторону:
    # обратных поисков «вид → текст» больше нет, дубли кодов не мешают
    'Clear Write': 'writ',
    'Max Hold': 'max',
    'Min Hold': 'min',
    'Average': 'aver',
}

# Режимы дополнительных трасс: Off — нет, On — копит и рисует,
# Hold — заморожена, но отображается (аналог View на анализаторе)
TRACE_MODES = ('Off', 'On', 'Hold')
TRACE_OFF, TRACE_ON, TRACE_HOLD = TRACE_MODES

MARKER_TRACES = ['Основная трасса', 'Трасса 1', 'Трасса 2']

DEFAULT_PATH = r"X:\ScreenShots"

# Метод измерений 1: предупреждение о близких частотах при добавлении.
# Порог близости — доля от текущей VBW (полоса разрешения по видео)
M1_CLOSE_FREQ_VBW_MULT = 10

# Перевод мощности канала дБм → дБмкВ: дБмкВ = дБм + 10·lg(R) + 90.
# 50 Ом анализатора: 10·lg(50) = 17, смещение +107.
CHPOWER_DBMV_OFFSET = 107.0
CHPOWER_UNIT = 'дБмкВ'
