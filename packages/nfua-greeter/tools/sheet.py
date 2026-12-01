#!/usr/bin/env python3
"""Contact sheet of pictures: tools/sheet.py OUT.png DIR name1 name2 ... (Qt offscreen, no display)."""
import os
import sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
from PyQt6.QtCore import QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter  # noqa: E402

app = QGuiApplication(sys.argv[:1])
out, folder, names = sys.argv[1], sys.argv[2], sys.argv[3:]
w, h, cols = 960, 540, 4 if len(names) > 6 else 2
rows = (len(names) + cols - 1) // cols
sheet = QImage(w * cols, (h + 30) * rows, QImage.Format.Format_RGB32)
sheet.fill(QColor("#202020"))
p = QPainter(sheet)
f = QFont("Arial")
f.setPixelSize(20)
p.setFont(f)
p.setPen(QColor("white"))
for i, n in enumerate(names):
    im = QImage(os.path.join(folder, n + ".png")).scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                          Qt.TransformationMode.SmoothTransformation)
    x, y = (i % cols) * w, (i // cols) * (h + 30)
    p.drawImage(x, y + 30, im)
    p.drawText(QRectF(x + 8, y, w, 30), Qt.AlignmentFlag.AlignVCenter, n)
p.end()
sheet.save(out)
print(out, sheet.width(), sheet.height())
