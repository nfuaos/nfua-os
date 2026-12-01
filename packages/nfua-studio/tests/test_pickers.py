"""The window's file pickers and the Presets page's file errors, offscreen.

nfua_common.qt.filedialog's open / folder / save return a str ("" when cancelled; a list with
multiple=True), not a Result: the 8 pickers (Change icon file / folder, Import / Export icon pack,
icon pack guide, Export / Import preset, Background picture) are driven through the library's own
wrappers with a stand-in for its Qt dialog (filedialog.qt_dialog, the seam it names for tests;
$NFUA_COMMON_FILEDIALOG=qt so no portal is asked), and once with stand-ins for the wrappers
themselves (a list as with multiple=True, a Result, a cancel). Rename / Edit / Delete of a preset
whose folder is read only or missing, or whose file is gone: a warning, no crash, the file as it
was. Every file job stays in the throwaway HOME (checked before any chmod / unlink)."""
import os
import shutil
import stat
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixtures   # noqa: E402
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
os.environ["NFUA_COMMON_FILEDIALOG"] = "qt"           # never the session's portal

from PyQt6.QtWidgets import QDialog, QLineEdit, QMessageBox   # noqa: E402

from nfua_common.qt import filedialog   # noqa: E402
from nfua_common.testing.check import Checks   # noqa: E402

W = fixtures.World()
P = W.make_pictures()
W.make_hook_app("nfua-fakebar")
from nfua_studio import presets, userlayer   # noqa: E402
presets.HOOK_PARTS[:] = [("bar", "Bar", "nfua-fakebar", ("height", "colour", "lock"), {"one_per_call": True})]
from nfua_studio.ui import app as appmod, dialogs, presetspage   # noqa: E402

t = Checks("pickers")
HOME = os.path.realpath(os.path.expanduser("~"))
OUT = os.path.join(W.base, "out")
os.makedirs(OUT, exist_ok=True)


def fenced(p):
    """Only paths inside the throwaway HOME are chmod-ed or removed here."""
    rp = os.path.realpath(p)
    if not rp.startswith(HOME + os.sep):
        raise SystemExit("FAIL fence: %s is outside the test's HOME" % p)
    return p


# ------------------------------------------------------------ the stand-in dialog
asked = []          # (mode, title, multiple) of every dialog the library was asked for
replies = []        # what the next dialogs answer: a path, a list, or None = Cancel


def stand_in_dialog(mode, parent=None, title="", folder=None, filters=None, current_filter=None, name=None,
                    multiple=False, accept_label=None, choices=None):
    asked.append((mode, title, multiple))
    r = replies.pop(0) if replies else None
    if r is None:
        return filedialog.Result(via="qt", cancelled=True)
    return filedialog.Result(paths=r if isinstance(r, list) else [r], via="qt")


filedialog.qt_dialog = stand_in_dialog

app, win = appmod.build()
seen = []
messages = []


def answer(dlg):
    seen.append(dlg)
    if isinstance(dlg, presetspage.EditDialog):
        dlg.try_accept()
        return dlg.result()
    if isinstance(dlg, QMessageBox):
        messages.append((dlg.icon(), dlg.text()))
        return QMessageBox.StandardButton.Yes
    return QDialog.DialogCode.Rejected


win.run_dialog = answer
dialogs.ask_text = lambda *_a, **_k: "Pack"


def lp_busy():
    lp = win.live_page
    return bool(getattr(lp, "syncing", False) or getattr(lp, "loading", False))


def kinds():
    return [type(d).__name__ for d in seen]


def fresh():
    del asked[:], replies[:], seen[:], messages[:]


# ------------------------------------------------------------ picked(): every form the library returns
t.eq(appmod.picked(""), None, "picked: '' (cancelled open / folder / save) = None")
t.eq(appmod.picked(None), None, "picked: None = None")
t.eq(appmod.picked([]), None, "picked: [] (cancelled multiple=True) = None")
t.eq(appmod.picked("/x/a.svg"), "/x/a.svg", "picked: a str is the path")
t.eq(appmod.picked(["/x/a.svg", "/x/b.svg"]), "/x/a.svg", "picked: a list (multiple=True) gives its first path")
t.eq(appmod.picked(filedialog.Result(paths=["/x/c.svg"])), "/x/c.svg", "picked: a Result (filedialog.ask) gives .paths[0]")
t.eq(appmod.picked(filedialog.Result(cancelled=True)), None, "picked: a cancelled Result = None")

# ------------------------------------------------------------ 1 Change icon from a file
win.select("calc.app")
fresh()
replies.append(P["good.svg"])
win.pick_file()
t.eq([a[0] for a in asked], ["open"], "Change icon: an Open dialog was asked")
cd = [d for d in seen if isinstance(d, dialogs.ChangeDialog)]
t.ok(cd and cd[0].icon.name == "good" and os.path.realpath(cd[0].icon.folder) == os.path.realpath(W.pics),
     "Change icon: the chosen file reaches the Change icon dialog", kinds())
fresh()
replies.append(None)
t.ok(not win.pick_file() and not seen, "Change icon: Cancel = nothing happens", kinds())

# ------------------------------------------------------------ 2 Change icon from a folder
fresh()
set_dir = os.path.join(W.pics, "MySet")
replies.append(set_dir)
win.pick_folder()
t.eq([a[0] for a in asked], ["folder"], "Pick a folder: a Select Folder dialog was asked")
fd = [d for d in seen if isinstance(d, dialogs.FolderDialog)]
t.ok(fd and fd[0].model.icons, "Pick a folder: the chosen folder's icons are listed", kinds())
fresh()
replies.append(None)
t.ok(not win.pick_folder() and not seen, "Pick a folder: Cancel = nothing happens", kinds())

# ------------------------------------------------------------ 4 Export my icons (a pack to import below)
userlayer.write_user_choices({"calc.app": {"source": P["good.svg"]}})
win.reload_choices()
fresh()
pack = os.path.join(OUT, "my-pack.zip")
replies.append(pack)
res = win.export_pack(name="Pack")
t.ok(res and os.path.isfile(pack), "Export my icons: the pack is saved where the Save dialog said", res)
t.eq([a[0] for a in asked], ["save"], "Export my icons: a Save dialog was asked")
fresh()
replies.append(None)
t.ok(win.export_pack(name="Pack") is None and not messages, "Export my icons: Cancel = nothing saved, no message")

# ------------------------------------------------------------ 3 Import icon pack
fresh()
replies.append(pack)
win.import_pack()
t.ok(any(isinstance(d, dialogs.ImportDialog) for d in seen), "Import icon pack: the chosen pack is planned and shown",
     (kinds(), messages))
fresh()
replies.append(None)
t.ok(win.import_pack() is None and not seen, "Import icon pack: Cancel = nothing happens")

# ------------------------------------------------------------ 5 Icon pack guide
fresh()
guide_dest = os.path.join(OUT, "guide.html")
replies.append(guide_dest)
t.eq(win.save_guide(), guide_dest, "Icon pack guide: saved to the chosen file")
t.ok(os.path.isfile(guide_dest) and os.path.getsize(guide_dest) > 0, "Icon pack guide: the file is written")
fresh()
replies.append(None)
t.eq(win.save_guide(), None, "Icon pack guide: Cancel = nothing saved")

# ------------------------------------------------------------ 6 / 7 Export and import a preset
pp = win.presets_page
pp.reload()
pp.list.setCurrentRow(0)
fresh()
pdest = os.path.join(OUT, "default" + presets.EXT)
replies.append(pdest)
t.eq(pp.export_current(), pdest, "Export preset: saved to the chosen file")
t.ok(os.path.isfile(pdest), "Export preset: the file is written")
fresh()
replies.append(None)
t.eq(pp.export_current(), None, "Export preset: Cancel = nothing saved")
fresh()
replies.append(pdest)
imp = pp.import_file()
t.ok(imp and any(p for p, _d in presets.user_presets()), "Import preset: the chosen file is in the user's list", messages)
fresh()
replies.append(None)
t.eq(pp.import_file(), None, "Import preset: Cancel = nothing imported")

# ------------------------------------------------------------ 8 Background picture (Desktop page)
lp = win.live_page
end = time.monotonic() + 20
while lp_busy() and time.monotonic() < end:                  # its first read of the look is done
    app.processEvents()
    time.sleep(0.02)
fresh()
edit = QLineEdit()
replies.append(P["opaque.png"])
lp.browse("wallpaper", "image", edit)
t.eq(lp.scene.get("wallpaper", "image"), P["opaque.png"], "Background picture: the chosen picture is in the scene")
t.eq(edit.text(), P["opaque.png"], "Background picture: its field shows the path")
t.eq(asked[0][0] if asked else None, "open", "Background picture: an Open dialog was asked")
fresh()
edit2 = QLineEdit()
replies.append(None)
lp.browse("wallpaper", "image", edit2)
t.eq(edit2.text(), "", "Background picture: Cancel = the field stays as it was")
t.ok(all(not a[2] for a in asked), "no picker asks for several files (multiple=False)")

# ------------------------------------------------------------ stand-ins for the wrappers themselves
real = (filedialog.open, filedialog.folder, filedialog.save)
try:
    filedialog.open = lambda *_a, **_k: [P["good.svg"], P["colour.svg"]]      # as with multiple=True
    t.eq(win.ask_open("x", None), P["good.svg"], "ask_open: a list answer gives its first path")
    filedialog.open = lambda *_a, **_k: filedialog.Result(paths=[P["colour.svg"]])
    t.eq(win.ask_open("x", None), P["colour.svg"], "ask_open: a Result answer gives .paths[0]")
    filedialog.open = lambda *_a, **_k: ""
    t.eq(win.ask_open("x", None), None, "ask_open: '' = cancelled")
    filedialog.folder = lambda *_a, **_k: set_dir
    t.eq(win.ask_folder("x"), set_dir, "ask_folder: the str answer is the folder")
    filedialog.folder = lambda *_a, **_k: ""
    t.eq(win.ask_folder("x"), None, "ask_folder: '' = cancelled")
    filedialog.save = lambda *_a, **_k: pdest
    t.eq(win.ask_save("x", "n", None), pdest, "ask_save: the str answer is the file")
    filedialog.save = lambda *_a, **_k: ""
    t.eq(win.ask_save("x", "n", None), None, "ask_save: '' = cancelled")
finally:
    filedialog.open, filedialog.folder, filedialog.save = real

# ------------------------------------------------------------ Rename / Edit / Delete: file errors
lib = fenced(presets.library_dir())


def own_row(name):
    pp.reload(select=name)
    path, data = pp.current()
    return path if data and data.get("name") == name else None


def call(fn, *a):
    """FN(*A) -> (value, None) or (None, the exception it let through)."""
    try:
        return fn(*a), None
    except Exception as e:   # noqa: BLE001 (the test reports what escaped)
        return None, e


d = dict(presets.builtin_default(), name="Mine")
d.pop("builtin", None)
mine = presets.store_preset(d)
t.ok(own_row("Mine") == mine, "a preset of the user's own is selected")
before = open(mine, "rb").read()
writable = os.access(lib, os.W_OK)
os.chmod(fenced(lib), 0o555)
try:
    ro = not os.access(lib, os.W_OK)
    if not ro:
        t.ok(True, "NOT TESTED read-only folder: this user can write a 0555 folder")
    else:
        fresh()
        v, e = call(pp.rename, "Other")
        t.ok(e is None and v is None, "Rename, read-only folder: no crash, nothing renamed", repr(e))
        t.ok(messages and messages[-1][0] == QMessageBox.Icon.Warning and "Not renamed" in messages[-1][1],
             "Rename, read-only folder: a warning says why", messages)
        t.ok("Not renamed" in pp.status.text(), "Rename: the page says so too", pp.status.text())
        fresh()
        own_row("Mine")
        v, e = call(pp.edit_current)
        t.ok(e is None and v is None, "Edit, read-only folder: no crash, nothing saved", repr(e))
        t.ok(messages and "Not saved" in messages[-1][1], "Edit, read-only folder: a warning says why", messages)
        fresh()
        own_row("Mine")
        v, e = call(pp.delete_current)
        t.ok(e is None and v is False, "Delete, read-only folder: no crash, not deleted", repr(e))
        t.ok(messages and "Not deleted" in messages[-1][1], "Delete, read-only folder: a warning says why", messages)
        t.eq(open(mine, "rb").read(), before, "the preset file is unchanged")
finally:
    os.chmod(fenced(lib), 0o755 if writable else 0o555)

# the file was removed behind the page's back
own_row("Mine")
os.unlink(fenced(mine))
fresh()
v, e = call(pp.delete_current)
t.ok(e is None and v is False, "Delete, file gone: no crash", repr(e))
t.ok(messages and messages[-1][0] == QMessageBox.Icon.Warning and "Not deleted" in messages[-1][1],
     "Delete, file gone: a warning says why", messages)
t.ok("Mine" not in [pp.list.item(i).text() for i in range(pp.list.count())], "the gone preset leaves the list")

# a missing folder that cannot be made again (its parent is read only)
mine = presets.store_preset(d)
own_row("Mine")
parent = fenced(os.path.dirname(lib))
shutil.rmtree(fenced(lib))
mode0 = stat.S_IMODE(os.stat(parent).st_mode)
os.chmod(parent, 0o555)
try:
    if os.access(parent, os.W_OK):
        t.ok(True, "NOT TESTED missing folder: this user can write a 0555 folder")
    else:
        fresh()
        v, e = call(pp.rename, "Other")
        t.ok(e is None and v is None, "Rename, missing folder: no crash", repr(e))
        t.ok(messages and "Not renamed" in messages[-1][1], "Rename, missing folder: a warning says why", messages)
        t.ok(not os.path.exists(lib), "Rename, missing folder: nothing was made")
finally:
    os.chmod(parent, mode0)

t.eq(W.real_unchanged(), [], "the real user's icon files were not touched")
end = time.monotonic() + 20
while (pp.busy or lp_busy()) and time.monotonic() < end:     # the page's own reads end before the window goes
    app.processEvents()
    time.sleep(0.02)
win.close()
from nfua_common import testing   # noqa: E402
testing.qt_exit(t)
