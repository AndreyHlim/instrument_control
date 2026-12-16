Программа по управлению измерительными приборами по интерфейсу Ethernet для автоматизации проводимых с их помощью измерений

---

1. Для интерфейса программы используется Qt Designer и PyQt6
2. Для связи с приборами используется pyvisa и pyserial

---

Рассматриваемые измерительные приборы:
 - Анализатор спектра Rohde & Schwarz FSVA3013
 - Генератор низкочастотных сигналов Agilent 33220A


команда для сборки в exe файл:
pyinstaller --onefile --windowed --name "Палитра СИ" \
  --clean \
  --distpath build/dist \
  --workpath build/work \
  --specpath build \
  --add-data "../gui/interface.ui;gui" \
  --add-data "../gui/icons;gui/icons" \
  --add-data "../gui/icon.ico;gui" \
  --icon "../gui/icon.ico" \
  main.py
