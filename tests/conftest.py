import sys
from pathlib import Path

# Корень проекта — в sys.path, чтобы тесты импортировали пакет напрямую
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _slot_excepthook(etype, value, tb):
    raise value   # PyQt по умолчанию молча глушит процесс — не даём


sys.excepthook = _slot_excepthook
