#!/usr/bin/env python3
"""The user's own icon choice in NFUA Studio (the library's icon choices file, step "user") wins for
the Run box's pictures: run.error (the 'was not found' box) and run.app (window icon, the picture
left of the text). Without a choice: the own drawing / the carried set picture, as before.
Hidden screen + sandbox HOME (tests/all.sh); the choices file is a throwaway ($NFUA_ICONS_FILE)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from sandbox import Sandbox  # noqa: E402

assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "hidden screen only"
sb = Sandbox()
for k, v in sb.env.items():
    if k not in ("PATH",):
        os.environ[k] = v
WORK = tempfile.mkdtemp(prefix="studio-icon-", dir=sb.root)
os.environ["NFUA_ICONS_FILE"] = os.path.join(WORK, "icons.json")

from nfua_common import scale  # noqa: E402
scale.qt_scaling_off("nfua-run")
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication.instance() or QApplication([])
import app as runapp  # noqa: E402
import appicon  # noqa: E402
from nfua_common import assets  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("run studio icon")


def picture(name, colour):
    """A plain square PNG folder "<WORK>/<name>/<name>_<z>.png" for every size (a Studio pick)."""
    folder = os.path.join(WORK, name)
    os.makedirs(folder, exist_ok=True)
    for z in (16, 20, 22, 24, 32, 40, 48, 64, 96, 128, 192, 256):
        img = QImage(z, z, QImage.Format.Format_ARGB32)
        img.fill(QColor(colour))
        img.save(os.path.join(folder, "%s_%d.png" % (name, z)))
    return os.path.join(folder, name)


def centre(img):
    return img.pixelColor(img.width() // 2, img.height() // 2).name()


# no choice: own drawing (red circle, white cross: the centre is the cross) / the carried picture
before_err = runapp.error_icon_image(32)
t.ok(centre(before_err) != "#00ff00", "no choice: the own error drawing", centre(before_err))
carried = appicon.image(32)
t.eq(runapp.run_icon_image(32).pixelColor(16, 16).name(), carried.pixelColor(16, 16).name(),
     "no choice: run.app = the carried set picture")

assets.write_user_choices({"run.error": {"source": picture("err-pick", "#00ff00")},
                           "run.app": {"source": picture("app-pick", "#0000ff")}})
t.eq(assets.resolve("run.error", 32, manifest=runapp.manifest()).step, "user", "the library sees the Studio choice")
t.eq(centre(runapp.error_icon_image(32)), "#00ff00", "run.error: the Studio choice is drawn")
t.eq(centre(runapp.run_icon_image(32)), "#0000ff", "run.app picture: the Studio choice is drawn")
ic = runapp.run_icon()
t.eq(ic.pixmap(48, 48).toImage().pixelColor(24, 24).name(), "#0000ff", "window icon: the Studio choice")

assets.write_user_choices({"run.error": None, "run.app": None})
t.ok(centre(runapp.error_icon_image(32)) != "#00ff00", "choice removed: own drawing again")
t.eq(runapp.run_icon_image(32).pixelColor(16, 16).name(), carried.pixelColor(16, 16).name(),
     "choice removed: the carried picture again")
t.eq(sb.ran(), [], "no stand-in program was started")
sb.cleanup()
from nfua_common import testing  # noqa: E402
testing.qt_exit(t)
