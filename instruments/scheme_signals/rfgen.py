from PyQt6.QtWidgets import QMainWindow


def callbacks_map_rfgen(form: QMainWindow):
    """Сигналы секции генератора ВЧ: поля шлют прибору при подтверждении.

    Комбобоксы порта/скорости сигналов не требуют — читаются при
    подключении. Кнопка подключения живёт в секции «Подключение»
    и остаётся в ведении connect-схемы.
    """
    return {
        'rf_freq': form.on_rfgen_freq_changed,
        'rf_level': form.on_rfgen_level_changed,
        'but_rfgen_out': form.on_rfgen_output_changed,
    }
