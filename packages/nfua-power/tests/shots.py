"""Pictures of every page in both looks at 200 % (run inside nfua_hidden --scale 2).
    python3 tests/shots.py OUTDIR [SUFFIX]     SUFFIX: "-laptop" when a stand-in laptop UPower runs"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import power  # noqa: E402
import ui  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

out = sys.argv[1]
suffix = sys.argv[2] if len(sys.argv) > 2 else ""
os.makedirs(out, exist_ok=True)
app = ui.make_app()
f = ui.follow_theme(app)
win = ui.PowerOptions("plans", follow=f)
win.resize(940, 640)
win.show()
for m in ("dark", "light"):
    power.send_settings({"theme": m})
    f.set_pin(m)
    for page in ("plans", "edit", "buttons"):
        win.navigate(page)
        if page == "plans":
            win.show_extra = True
            win.refresh()
        for _ in range(5):
            app.processEvents()
        p = os.path.join(out, "nfua-power-%s%s-%s.png" % (page, suffix, m))
        win.grab().save(p)
        print(p)
