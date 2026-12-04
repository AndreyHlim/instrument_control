from PyQt6.QtWidgets import QMainWindow


def callbacks_map_conn(form: QMainWindow):
    """Сопоставить элементам управления сигналы для ПОДКЛЮЧЕНИЯ К ПРИБОРАМ."""

    return {
        # Анализатор
        "but_analyzer_conn": form.on_analyzer_connect,
        "but_analyzer_web": lambda: form.open_analyzer_web(None),

        # НЧ генератор: кнопки живут в секции подключения, сигналы —
        # здесь; остальная логика генератора — в scheme_signals/singen
        "but_singen_conn": form.on_singen_connect,
        "but_singen_web": lambda: form.open_analyzer_web(
            form.tb_ip_singen.text().strip()),
        # Генератор ВЧ: кнопка подключения в секции «Подключение»
        "but_rfgen_conn": form.on_rfgen_connect,
    }
