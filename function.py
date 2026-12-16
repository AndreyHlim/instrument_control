import os
import sys


def resource_path(relative_path):
    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)


def data_path(relative_path: str) -> str:
    """Путь к редактируемым данным: рядом с exe, иначе внутри сборки."""
    if getattr(sys, 'frozen', False):
        beside_exe = os.path.join(os.path.dirname(sys.executable),
                                  relative_path)
        if os.path.exists(beside_exe):
            return beside_exe
        return os.path.join(sys._MEIPASS, relative_path)
    base_path = os.path.dirname(os.path.abspath(__file__))
    print(f'\t[data_path]: возвращаю {os.path.join(base_path, relative_path)}')
    return os.path.join(base_path, relative_path)
