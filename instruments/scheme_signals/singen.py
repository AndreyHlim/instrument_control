from PyQt6.QtWidgets import QMainWindow


def callbacks_map_singen(form: QMainWindow):
    """Сопоставить элементам секции генератора НЧ сигналы управления.

    Радиогруппа источника: подключается только radio_src_jack —
    toggled придёт при любом переключении группы (True — jack,
    False — внешний). but_singen_conn / but_singen_web живут в секции
    подключения и остаются в ведении connect-схемы.
    """
    return {
        'radio_src_jack': form.on_singen_src_changed,
        'tb_freq_sin': form.on_singen_freq_changed,
        'tb_lvl_sound': form.on_singen_lvl_changed,
        'combo_form_sound': form.on_singen_form_changed,
        'but_sound_on': form.on_singen_output_changed,
    }
