#!/usr/bin/python3
"""Runs INSIDE a hidden session (tests/test_hidden.sh): qt.spinbox_css (0.2.6) on a real X screen
under xfwm4, a QSpinBox and a QTimeEdit in dark and light, through testing.spin_check (button and
arrow colours, contrast, size, clicks, hover, disabled)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import os
import sys

from nfua_common import theme
from nfua_common.testing import spin_check
from nfua_common.testing.check import Checks

t = Checks("hidden spin boxes")
if os.environ["DISPLAY"] in (":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: not inside a hidden session")

from PyQt6.QtCore import QEventLoop, QTime, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication, QSpinBox, QTimeEdit, QVBoxLayout, QWidget  # noqa: E402

from nfua_common import qt as nq  # noqa: E402


def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QApplication(["hidden-spin"])
shots = os.path.join(os.environ["W"], "spin-shots")
os.makedirs(shots, exist_ok=True)
for mode in ("dark", "light"):
    c = theme.table_for(mode)
    old = "QWidget { background:%s; color:%s; } QAbstractSpinBox { background:%s; border:1px solid %s; }" % (
        c["window"], c["text"], c["field"], c["field_border"])
    new = old + nq.spinbox_css(mode)
    for kind in ("spin", "time"):
        page = QWidget()
        box = QSpinBox() if kind == "spin" else QTimeEdit()
        if kind == "spin":
            box.setRange(0, 10)
            box.setValue(5)
        else:
            box.setTime(QTime(12, 0))
        QVBoxLayout(page).addWidget(box)
        page.resize(320, 70)
        page.show()
        spin(250)
        spin_check.check(t, box, page, c, 1, page.setStyleSheet, old, new, shots, "%s-%s" % (mode, kind), spin, "%s %s" % (mode, kind))
        page.close()
        page.deleteLater()
        spin(50)
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
