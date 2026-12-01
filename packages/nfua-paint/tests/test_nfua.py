"""The new names: settings copied once from the old folder, the shared symbol slots drawn
without a bundled symbol font, the app icon slot, and install.py in a fake home (new command,
old commands kept as links, undo puts everything back)."""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import QColor, QImage, QPainter, check, summary  # noqa: E402

import ui  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAINT = os.path.join(REPO, "paint.py")


def clean_env(home):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NFUA_PAINT", "XDG_", "DISPLAY"))}
    env.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share",
               XDG_CACHE_HOME=home + "/.cache", QT_QPA_PLATFORM="offscreen")
    return env


def status(home):
    p = subprocess.run([sys.executable, PAINT, "--status"], env=clean_env(home), capture_output=True,
                       text=True, timeout=30)
    return json.loads(p.stdout)


def migration():
    with tempfile.TemporaryDirectory() as home:
        old = os.path.join(home, ".config", "win10paint")
        os.makedirs(old)
        with open(os.path.join(old, "config.json"), "w") as f:
            json.dump({"grid": True, "jpeg_quality": 77}, f)
        st = status(home)
        new = os.path.join(home, ".config", "nfua", "paint", "config.json")
        check("migration: the old settings are in the new folder", st["config"] == new and os.path.isfile(new), st["config"])
        check("migration: values arrive", st["settings"]["grid"] is True and st["settings"]["jpeg_quality"] == 77)
        check("migration: the old folder stays", os.path.isfile(os.path.join(old, "config.json")))
        with open(new) as f:
            data = json.load(f)
        data["jpeg_quality"] = 55
        with open(new, "w") as f:
            json.dump(data, f)
        with open(os.path.join(old, "config.json"), "w") as f:
            json.dump({"jpeg_quality": 11}, f)
        check("second start: the new copy is kept, the old one not read again",
              status(home)["settings"]["jpeg_quality"] == 55)
    with tempfile.TemporaryDirectory() as home:
        st = status(home)
        check("fresh account: defaults, nothing created in the old place",
              st["settings"]["jpeg_quality"] == 92 and not os.path.exists(os.path.join(home, ".config", "win10paint")))


def slots():
    from nfua_common import assets
    m = assets.load(os.path.join(REPO, "assets", "slots.json"))
    check("slot manifest has no problems", assets.check(os.path.join(REPO, "assets", "slots.json"))["problems"] == [])
    r = m.resolve("paint.app", 48)
    check("paint.app resolves to our picture", r.kind == "file" and os.path.isfile(r.path), r)
    for g in (ui.G_UNDO, ui.G_REDO, ui.G_CHECK, ui.G_CANCEL, ui.G_ZOOM_IN, ui.G_ZOOM_OUT, ui.G_SWAP):
        img = QImage(40, 40, QImage.Format.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        ok = ui.draw_glyph(p, g, 20, 20, 16, QColor("#ffffff"))
        p.end()
        ink = any(img.pixelColor(x, y).alpha() for x in range(40) for y in range(40))
        check("symbol " + g + " draws", ok and ink)
    a = QImage(40, 40, QImage.Format.Format_ARGB32)
    b = QImage(40, 40, QImage.Format.Format_ARGB32)
    for im, mirror in ((a, False), (b, True)):
        im.fill(0)
        p = QPainter(im)
        ui.draw_glyph(p, ui.G_UNDO, 20, 20, 16, QColor("#ffffff"), mirror=mirror)
        p.end()
    check("mirrored undo differs from undo (redo)", a != b)
    tracked = subprocess.run(["git", "-C", REPO, "ls-files"], capture_output=True, text=True).stdout.split()
    check("no font file or bundled symbol font in the repo", not [t for t in tracked if t.endswith((".ttf", ".otf"))])


def installer():
    with tempfile.TemporaryDirectory() as home:
        bin_dir = os.path.join(home, ".local", "bin")
        os.makedirs(bin_dir)
        for old in ("win10paint", "paint"):
            os.symlink(PAINT, os.path.join(bin_dir, old))
        apps = os.path.join(home, ".local", "share", "applications")
        os.makedirs(apps)
        olddesk = os.path.join(apps, "win10paint.desktop")
        with open(olddesk, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Paint\nExec=x\n")
        env = clean_env(home)
        env["NFUA_COMMON_INSTALL_FENCE"] = home
        p = subprocess.run([sys.executable, os.path.join(REPO, "install.py")], env=env, capture_output=True,
                           text=True, timeout=120)
        check("install.py runs in the fake home", p.returncode == 0, p.stdout[-300:] + p.stderr[-300:])
        launcher = os.path.join(bin_dir, "nfua-paint")
        check("new command nfua-paint is an executable launcher", os.access(launcher, os.X_OK) and "paint.py" in open(launcher).read())
        check("old links left alone (not repointed, not removed)", all(os.path.realpath(os.path.join(bin_dir, o)) == PAINT
                                                                      for o in ("win10paint", "paint")))
        desk = open(os.path.join(apps, "nfua-paint.desktop")).read()
        check("desktop entry: StartupWMClass and Icon nfua-paint", "StartupWMClass=nfua-paint" in desk and "Icon=nfua-paint" in desk)
        check("old menu entry left alone", "NoDisplay" not in open(olddesk).read())
        sizes = [d for d in os.listdir(os.path.join(home, ".local", "share", "icons", "hicolor"))
                 if os.path.isfile(os.path.join(home, ".local", "share", "icons", "hicolor", d, "apps", "nfua-paint.png"))]
        check("icons installed in every size", len(sizes) == 7, sizes)
        p = subprocess.run([sys.executable, os.path.join(REPO, "install.py"), "--undo"], env=env, capture_output=True,
                           text=True, timeout=120)
        check("undo runs", p.returncode == 0, p.stdout[-300:] + p.stderr[-300:])
        check("undo: old links as they were", all(os.path.realpath(os.path.join(bin_dir, o)) == PAINT
                                                      for o in ("win10paint", "paint")))
        check("undo: new files gone", not os.path.lexists(launcher) and not os.path.exists(os.path.join(apps, "nfua-paint.desktop")))
        check("undo: old menu entry as it was", "NoDisplay" not in open(olddesk).read())


def installer_fresh():
    with tempfile.TemporaryDirectory() as home:
        env = clean_env(home)
        env["NFUA_COMMON_INSTALL_FENCE"] = home
        p = subprocess.run([sys.executable, os.path.join(REPO, "install.py")], env=env, capture_output=True,
                           text=True, timeout=120)
        bin_dir = os.path.join(home, ".local", "bin")
        apps = os.path.join(home, ".local", "share", "applications")
        check("fresh install runs", p.returncode == 0, p.stdout[-300:] + p.stderr[-300:])
        check("fresh install creates no old command", sorted(os.listdir(bin_dir)) == ["nfua-paint"], os.listdir(bin_dir))
        check("fresh install creates no old menu entry", not os.path.lexists(os.path.join(apps, "win10paint.desktop")))
        st = subprocess.run([sys.executable, os.path.join(REPO, "install.py"), "--status"], env=env,
                            capture_output=True, text=True, timeout=120)
        check("--status names no old command", "win10paint" not in st.stdout and "/paint " not in st.stdout, st.stdout[-300:])


def main():
    migration()
    installer_fresh()
    slots()
    installer()
    return summary("nfua names")


if __name__ == "__main__":
    from common import leave
    leave(main())
