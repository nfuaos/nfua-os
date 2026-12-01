#!/usr/bin/python3
"""0.2.12: launcher icons that follow icons.json (nfua_common.launchers) in a throwaway HOME:
stand-in apps folder, stand-in icon set, stand-in hicolor tree and installer records. The real
~/.local/share/icons is checked unchanged at the end. No display (Qt offscreen for scaling)."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import hashlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("launchers")
REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BASE = os.path.join(os.environ.get("XDG_CACHE_HOME") or "/nonexistent", "launchers-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="launch-", dir=BASE)
REAL_ICONS = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "share", "icons")


def tree_sig(root):
    out = []
    for d, _dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            try:
                st = os.lstat(p)
                out.append((p, st.st_size, st.st_mtime_ns))
            except OSError:
                pass
    return sorted(out)


REAL_BEFORE = tree_sig(REAL_ICONS)

HOME = os.path.join(TMP, "home")
ENV = {"HOME": HOME, "XDG_DATA_HOME": os.path.join(HOME, ".local", "share"),
       "XDG_CONFIG_HOME": os.path.join(HOME, ".config"), "XDG_STATE_HOME": os.path.join(HOME, ".local", "state"),
       "NFUA_ICONS_FILE": os.path.join(HOME, ".config", "nfua", "shell", "icons.json"),
       "NFUA_APPS_DIR": os.path.join(TMP, "apps"), "NFUA_ASSETS_DIR": os.path.join(TMP, "sets")}
os.environ.update(ENV)
for k in ("NFUA_TEST_REAL_HOME",):
    os.environ.pop(k, None)

from nfua_common import assets, launchers as L  # noqa: E402

L._qt()
from PyQt6.QtCore import QBuffer, QIODevice  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402


def png(px, colour):
    img = QImage(px, px, QImage.Format.Format_ARGB32)
    img.fill(QColor(colour))
    b = QBuffer()
    b.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(b, "PNG")
    return bytes(b.data())


def w(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def r(p):
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        return None


def sha(b):
    return hashlib.sha256(b).hexdigest()


SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#%s"/></svg>\n'
APPS = ENV["NFUA_APPS_DIR"]
HC = os.path.join(ENV["XDG_DATA_HOME"], "icons", "hicolor")


def manifest(folder, app, slot_extra):
    slot = {"id": app + ".app", "where": "stand-in launcher", "sizes": [16, 32, 48, 256], "current": None,
            "origin": "ours", "source": None, "fallback": None, "tint": False}
    slot.update(slot_extra)
    w(os.path.join(APPS, folder, "assets", "slots.json"),
      json.dumps({"format": 1, "app": app, "root": "..", "slots": [slot]}))


# app foo: a sized set in icons/app + its SVG (like the shell apps)
for z, c in ((16, "#ff0000"), (32, "#00ff00"), (256, "#0000ff")):
    w(os.path.join(APPS, "nfua-foo", "icons", "app", "app-foo_%d.png" % z), png(z, c))
w(os.path.join(APPS, "nfua-foo", "icons", "app", "app-foo.svg"), SVG % "0000ff")
manifest("nfua-foo", "foo", {"current": "icons/app/app-foo_256.png"})
manifest("nfua-bar", "bar", {"fallback": "fluent:paint_brush"})              # glyph / nothing: skipped
manifest("nfua-tnt", "tnt", {"current": "icons/app/t.png", "tint": True})    # tinted: skipped
w(os.path.join(APPS, "nfua-tnt", "icons", "app", "t.png"), png(16, "#ffffff"))
manifest("nfua-foo-dev", "foo", {"current": "icons/app/app-foo_256.png"})     # a worktree: not an app
# a stand-in icon set for the user's choice
for z, c in ((16, "#123456"), (32, "#234567"), (48, "#345678")):
    w(os.path.join(ENV["NFUA_ASSETS_DIR"], "Set", "png-full", "pic_%d.png" % z), png(z, c))

# what the apps' installers put there before
OLD = {}
for d, px in (("16x16", 16), ("32x32", 32), ("48x48", 48), ("16x16@2", 32)):
    OLD[d] = png(px, "#777777")
    w(os.path.join(HC, d, "apps", "nfua-foo.png"), OLD[d])
OLD["scalable"] = (SVG % "777777").encode()
w(os.path.join(HC, "scalable", "apps", "nfua-foo.svg"), OLD["scalable"])
BAR_OLD = png(16, "#888888")
w(os.path.join(HC, "16x16", "apps", "nfua-bar.png"), BAR_OLD)
w(os.path.join(HC, "16x16", "apps", "nfua-tnt.png"), BAR_OLD)
w(os.path.join(HC, "48x48", "apps", "nfua-foo-dev.png"), BAR_OLD)
REC = os.path.join(ENV["XDG_CONFIG_HOME"], "nfua-foo", "install-state.json")
f16 = os.path.join(HC, "16x16", "apps", "nfua-foo.png")
w(REC, json.dumps({"files": {f16: {"before": {"kind": "absent"}, "ours": sha(OLD["16x16"])},
                             "/elsewhere/x": {"before": {"kind": "absent"}, "ours": "abc"}}}))
FOO = {d: os.path.join(HC, d, "apps", "nfua-foo.png") for d in ("16x16", "32x32", "48x48", "16x16@2")}
FOO["scalable"] = os.path.join(HC, "scalable", "apps", "nfua-foo.svg")


def snapshot():
    return {d: r(p) for d, p in FOO.items()}


# ---------------------------------------------------------------- finding apps
found = [(os.path.basename(f), m.app) for f, m in L.manifests()]
t.eq(found, [("nfua-bar", "bar"), ("nfua-foo", "foo"), ("nfua-tnt", "tnt")], "apps with a launcher slot; -dev worktrees left out")
tg, bad = L.targets()
t.eq(sorted(x[0] for x in tg), ["nfua-bar", "nfua-foo", "nfua-tnt"], "installed icon names of the found apps")
t.eq(L.targets(["foo"])[0][0][0], "nfua-foo", "an app picked by its app name")
t.eq(L.targets(["nfua-foo"])[0][0][0], "nfua-foo", "... by its folder / icon name")
t.ok(L.targets(["nope"])[1], "an unknown app is named as a problem")

# ---------------------------------------------------------------- plan only
res = L.refresh_launcher_icons(["foo"], plan=True)
t.eq(res["changed"], 5, "plan: 4 PNG sizes + the SVG would change")
t.eq(snapshot(), OLD, "plan: nothing written")
t.ok(not os.path.exists(L.state_folder()), "plan: no state folder")

# ---------------------------------------------------------------- refresh from the manifest's current set
res = L.refresh_launcher_icons()
t.eq(res["changed"], 5, "refresh: changed 5")
app = os.path.join(APPS, "nfua-foo", "icons", "app")
t.eq(r(FOO["16x16"]), r(os.path.join(app, "app-foo_16.png")), "16 px: the set's own 16 px file, byte for byte")
t.eq(r(FOO["32x32"]), r(os.path.join(app, "app-foo_32.png")), "32 px: the set's own 32 px file")
t.eq(L.png_size(r(FOO["48x48"])), (48, 48), "48 px (no such file): scaled to 48 x 48")
t.eq(r(FOO["16x16@2"]), r(os.path.join(app, "app-foo_32.png")), "16x16@2 holds 32 px pictures")
t.eq(r(FOO["scalable"]), r(os.path.join(app, "app-foo.svg")), "the installed SVG kept in step with the picture's SVG")
skipped = {s["icon"]: s["why"] for s in res["skipped"]}
t.ok("glyph" in skipped.get("nfua-bar", "") or "none" in skipped.get("nfua-bar", ""), "a glyph / no-picture slot is named and skipped: %r" % skipped.get("nfua-bar"))
t.ok("tinted" in skipped.get("nfua-tnt", ""), "a tinted slot is named and skipped")
t.eq(r(os.path.join(HC, "16x16", "apps", "nfua-bar.png")), BAR_OLD, "the skipped app's file is left as installed (never blank)")
t.eq(r(os.path.join(HC, "48x48", "apps", "nfua-foo-dev.png")), BAR_OLD, "the worktree's name is not touched")
rec = json.load(open(REC))
t.eq(rec["files"][f16]["ours"], sha(r(FOO["16x16"])), "the app installer's record follows the new bytes (its --undo still works)")
t.eq(rec["files"]["/elsewhere/x"]["ours"], "abc", "other records unchanged")
t.ok(all(p.startswith(ENV["XDG_DATA_HOME"] + os.sep) for p in res["written"]), "every write is under the user's data folder")
t.eq(L.refresh_launcher_icons()["changed"], 0, "second refresh: changed 0 (only changed bytes are written)")
AFTER1 = snapshot()

# ---------------------------------------------------------------- the user's choice (icons.json)
assets.set_user_choice("foo.app", "Set/pic")
res = L.refresh_launcher_icons()
setd = os.path.join(ENV["NFUA_ASSETS_DIR"], "Set", "png-full")
t.eq(r(FOO["16x16"]), r(os.path.join(setd, "pic_16.png")), "user choice: 16 px from the chosen set")
t.eq(r(FOO["48x48"]), r(os.path.join(setd, "pic_48.png")), "user choice: 48 px from the chosen set")
t.eq(r(FOO["16x16@2"]), r(os.path.join(setd, "pic_32.png")), "user choice: @2 = the set's 32 px")
t.ok(r(FOO["scalable"]) is None, "the old SVG is removed (the chosen picture has no SVG); kept for undo")
t.ok(FOO["scalable"] in res["removed"], "... and listed as removed")
w(os.path.join(ENV["NFUA_ASSETS_DIR"], "Set", "svg", "pic.svg"), SVG % "abcdef")
assets.clear_user_choice("foo.app")
assets.set_user_choice("foo.app", "Set/svg/pic.svg")
res = L.refresh_launcher_icons()
t.eq(r(FOO["scalable"]), (SVG % "abcdef").encode(), "an SVG pick: scalable written as it is")
t.eq(L.png_size(r(FOO["32x32"])), (32, 32), "an SVG pick: PNG sizes rendered from it")

# ---------------------------------------------------------------- CLI
env = dict(os.environ, PYTHONPATH=REPO)
out = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--refresh-launchers", "foo", "--plan"],
                     capture_output=True, text=True, env=env, cwd=TMP, timeout=60)
t.eq(out.stdout.strip().splitlines()[-1:], ["would change: 0"], "CLI --plan: the last line says the count (%s)" % out.stderr.strip()[-200:])
assets.clear_user_choice("foo.app")
out = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--refresh-launchers", "foo"],
                     capture_output=True, text=True, env=env, cwd=TMP, timeout=60)
t.ok(out.stdout.strip().endswith("changed: 5") and out.returncode == 0, "CLI: back to the manifest's picture, 'changed: 5' (%r)" % out.stdout[-120:])
t.eq(snapshot(), AFTER1, "... the same files as the first refresh")
out = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--refresh-launchers", "--json"],
                     capture_output=True, text=True, env=env, cwd=TMP, timeout=60)
t.eq(json.loads(out.stdout)["changed"], 0, "CLI --json: changed 0")

# ---------------------------------------------------------------- install_launcher_icon (a first install)
res = assets.install_launcher_icon("foo", "nfua-foo-extra", sizes=[24])
p24 = os.path.join(HC, "24x24", "apps", "nfua-foo-extra.png")
t.eq(L.png_size(r(p24)), (24, 24), "install_launcher_icon: a new name at a given size")
t.eq(L.load_state()["names"].get("nfua-foo-extra", {}).get("slot"), "foo.app", "... the pair is remembered")
t.ok("nfua-foo-extra" in [x[0] for x in L.targets()[0]], "... and refreshed with the rest")
res = assets.install_launcher_icon("nope", "x")
t.ok(res["changed"] == 0 and res["skipped"], "an unknown app: nothing written, named")

# ---------------------------------------------------------------- undo
w(FOO["32x32"], png(32, "#010203"))                                   # changed by someone else since
res = L.undo_launcher_icons(plan=True)
t.ok(res["changed"] > 0 and snapshot()["16x16"] == AFTER1["16x16"], "undo --plan: nothing restored yet")
res = L.undo_launcher_icons()
now = snapshot()
t.eq(now["16x16"], OLD["16x16"], "undo: 16 px back to the installer's file")
t.eq(now["scalable"], OLD["scalable"], "undo: the removed SVG is back")
t.eq(now["16x16@2"], OLD["16x16@2"], "undo: @2 back")
t.eq(L.png_size(now["32x32"]), (32, 32), "undo: a file changed by someone else is left alone")
t.ok(any(x["path"] == FOO["32x32"] for x in res["left"]), "... and named")
t.ok(r(p24) is None, "undo: a file that was absent is removed again")
t.eq(json.load(open(REC))["files"][f16]["ours"], sha(OLD["16x16"]), "undo: the installer's record names its own bytes again")
t.eq(L.undo_launcher_icons()["changed"], 0, "second undo: nothing left to restore")

# ---------------------------------------------------------------- the real tree
t.eq(tree_sig(REAL_ICONS), REAL_BEFORE, "the real ~/.local/share/icons is untouched")
t.ok(not os.path.exists(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local", "state", "nfua", "launcher-icons", "backup", "x"))
     and HOME != pwd.getpwuid(os.getuid()).pw_dir, "the state folder is the throwaway HOME's")
rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
from nfua_common import testing  # noqa: E402
testing.qt_exit(rc)
