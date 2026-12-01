#!/usr/bin/env python3
"""Mouse Properties > Pointers: "Add from file…" and "Remove" (brief settings-pointer-themes-add.md, M1), with a
sandbox HOME and stand-in themes made here: good archives (.tar.gz, .tar.xz, .zip, a folder, a pack of two) install
into ~/.local/share/icons + the ~/.icons link and show in the scheme list; unsafe ones are refused with a reason
(path traversal, absolute path, a link out, a huge file, a non-cursor file in cursors/, no arrow, too many files,
a device-like entry); exec bits are cleared; Remove only for themes added here, never NFUA-Cursors* / system / in
use; a Claude session neither adds nor removes. No network, no real icons folder."""
import faulthandler
faulthandler.dump_traceback_later(300, exit=True)      # a hang shows where (never the 400 s timeout)
import io
import os
import stat
import subprocess
import sys
import tarfile
import zipfile

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(k)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.seed_mouse(W)
import pointerthemes as pt  # noqa: E402
import xcursor  # noqa: E402

HOME = os.environ["HOME"]
SRC = W + "/src"
fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def theme_folder(base, name, arrow=True, extra=None):
    d = os.path.join(base, name)
    if arrow:
        fixtures.cursor_file(d + "/cursors/default", (24, 32), 0xffff8800)
        os.symlink("default", d + "/cursors/left_ptr")
    fixtures.cursor_file(d + "/cursors/pointer", (24,), 0xff0088ff)
    fixtures.w(d + "/index.theme", "[Icon Theme]\nName=%s Pointers\n" % name)
    for rel, data in (extra or {}).items():
        fixtures.w(os.path.join(d, rel), data)
    return d


def make_tar(path, folder, mode="w:gz", tweak=None):
    with tarfile.open(path, mode) as tf:
        tf.add(folder, arcname=os.path.basename(folder))
        if tweak:
            tweak(tf)
    return path


def refused(path, word):
    try:
        f = pt.read(path)
        f.cleanup()
        return "accepted"
    except pt.Refused as e:
        return "" if word in str(e) else str(e)


# ---------------------------------------------------------------- good inputs
a = theme_folder(SRC, "Papaya")
os.chmod(a + "/index.theme", 0o755)                  # an exec bit that must not survive
r = pt.read(make_tar(W + "/papaya.tar.gz", a))
check("tar.gz: one theme read, its cursors counted", [t.name for t in r.themes] == ["Papaya"] and r.themes[0].count == 2,
      str(r.themes))
name = pt.install(r.themes[0])
r.cleanup()
dest = pt.user_icons() + "/Papaya"
check("installed into ~/.local/share/icons/Papaya with the marker and the ~/.icons link",
      name == "Papaya" and os.path.isfile(dest + "/cursors/default") and os.path.isfile(dest + "/" + pt.MARKER)
      and os.path.realpath(HOME + "/.icons/Papaya") == os.path.realpath(dest))
check("no exec bit survives", not (os.stat(dest + "/index.theme").st_mode & 0o111))
check("the alias link is kept inside the theme", os.path.islink(dest + "/cursors/left_ptr")
      and os.readlink(dest + "/cursors/left_ptr") == "default")
check("the scheme list shows it", "Papaya" in dict(xcursor.themes()))
check("the temp folder is gone", r.tmp is None)

b = theme_folder(SRC, "Slate")
os.remove(b + "/index.theme")
z = W + "/slate.zip"
with zipfile.ZipFile(z, "w") as zf:
    for root_, _d, files in os.walk(b):
        for fn in files:
            p = os.path.join(root_, fn)
            if os.path.islink(p):
                zi = zipfile.ZipInfo(os.path.relpath(p, SRC))
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, os.readlink(p))
            else:
                zf.write(p, os.path.relpath(p, SRC))
r = pt.read(z)
n = pt.install(r.themes[0])
r.cleanup()
check(".zip (with an alias link, no index.theme): installed, index.theme written",
      n == "Slate" and os.path.isfile(pt.user_icons() + "/Slate/index.theme")
      and os.path.islink(pt.user_icons() + "/Slate/cursors/left_ptr"))
pack = W + "/pack"
theme_folder(pack, "Pack One")
theme_folder(pack, "Pack Two")
r = pt.read(make_tar(W + "/pack.tar.xz", pack, "w:xz"))
check("a .tar.xz with two themes: both read", sorted(t.name for t in r.themes) == ["Pack One", "Pack Two"], str(r.themes))
r.cleanup()
r = pt.read(theme_folder(SRC, "Folder Theme"))
check("a folder is read the same way", [t.name for t in r.themes] == ["Folder Theme"])
r.cleanup()

# ---------------------------------------------------------------- unsafe or wrong inputs
bad = theme_folder(SRC, "Evil")


def add_member(name, data=b"x", kind=tarfile.REGTYPE, link=""):
    def tw(tf):
        ti = tarfile.TarInfo(name)
        ti.type = kind
        ti.linkname = link
        ti.size = len(data) if kind == tarfile.REGTYPE else 0
        tf.addfile(ti, io.BytesIO(data) if kind == tarfile.REGTYPE else None)
    return tw


cases = (
    ("path traversal (../)", add_member("Evil/../../escape.txt"), "leaves its folder"),
    ("absolute path", add_member("/tmp/abs.txt"), "leaves its folder"),
    ("a link out of the archive", add_member("Evil/cursors/out", kind=tarfile.SYMTYPE, link="../../../../etc/passwd"),
     "points out of it"),
    ("an absolute link", add_member("Evil/cursors/abs", kind=tarfile.SYMTYPE, link="/etc/passwd"), "points out of it"),
    ("a device-like entry", add_member("Evil/fifo", kind=tarfile.FIFOTYPE), "not a file, folder or link"),
    ("a huge file", add_member("Evil/big.bin", b"\0" * (pt.MAX_FILE + 1)), "too big"),
    ("a non-cursor file in cursors/", add_member("Evil/cursors/wait", b"#!/bin/sh\nrm -rf ~\n"), "not a cursor file"),
)
for label, tw, word in cases:
    res = refused(make_tar(W + "/evil-%d.tar.gz" % cases.index((label, tw, word)), bad, tweak=tw), word)
    check("refused: %s" % label, res == "", res)
noarrow = theme_folder(SRC, "NoArrow", arrow=False)
check("refused: no arrow pointer", refused(make_tar(W + "/noarrow.tar.gz", noarrow), "no arrow") == "")
many = W + "/many"
theme_folder(many, "Many")
for i in range(pt.MAX_FILES + 5):
    fixtures.w("%s/Many/extra/%d.txt" % (many, i), "x")
check("refused: too many files", refused(make_tar(W + "/many.tar.gz", many + "/Many"), "too many files") == "")
check("refused: something that is no archive", refused(W + "/mouse-state.json", "choose a pointer theme") == "")
zi = zipfile.ZipInfo("E/cursors/out")
zi.external_attr = (stat.S_IFLNK | 0o777) << 16
with zipfile.ZipFile(W + "/evil2.zip", "w") as zf:
    zf.writestr(zi, "../../../../etc/passwd")
check("refused: a zip with a link out", refused(W + "/evil2.zip", "points out of it") == "")
with zipfile.ZipFile(W + "/evil3.zip", "w") as zf:
    zf.writestr("../evil.txt", "x")
check("refused: a zip path leaving its folder", refused(W + "/evil3.zip", "leaves its folder") == "")
check("nothing of the refused archives reached the icons folder", sorted(os.listdir(pt.user_icons())) ==
      ["Papaya", "Slate"], str(os.listdir(pt.user_icons())))

# ---------------------------------------------------------------- names, Remove, the gate
r = pt.read(make_tar(W + "/papaya2.tar.gz", a))
n2 = pt.install(r.themes[0])
check("a second Papaya without replace: kept both (Papaya-2)", n2 == "Papaya-2", n2)
n3 = pt.install(r.themes[0], replace=True)
r.cleanup()
check("replace=True replaces a theme added here", n3 == "Papaya")
fixtures.cursor_file(HOME + "/.icons/NFUA-Cursors/cursors/default", (24,), 0xffffffff)
r = pt.read(theme_folder(SRC + "/x", "NFUA-Cursors"))
n4 = pt.install(r.themes[0], replace=True)
r.cleanup()
check("a theme named like the shell's own is never replaced (installed under a free name)", n4 == "User-NFUA-Cursors"
      and os.path.isfile(HOME + "/.icons/NFUA-Cursors/cursors/default"), n4)
check("Remove: refused for NFUA-Cursors, for TestOne (not added here), for the scheme in use",
      pt.removable("NFUA-Cursors") and pt.removable("TestOne") and pt.removable("Papaya", in_use="Papaya")
      and pt.removable("Papaya", in_use="TestOne") is None)
pt.remove("Papaya-2")
check("Remove: the folder and its ~/.icons link are gone", not os.path.exists(pt.user_icons() + "/Papaya-2")
      and not os.path.lexists(HOME + "/.icons/Papaya-2"))
os.environ["CLAUDECODE"] = "1"
try:
    r = pt.read(make_tar(W + "/papaya3.tar.gz", a))
    try:
        pt.install(r.themes[0], name="Gated")
        gated = False
    except Exception as e:
        gated = "automation session" in str(e)
    r.cleanup()
    try:
        pt.remove("Slate")
        gated_rm = False
    except Exception as e:
        gated_rm = "automation session" in str(e)
finally:
    os.environ.pop("CLAUDECODE")
check("an automation session neither adds nor removes", gated and gated_rm and os.path.isdir(pt.user_icons() + "/Slate")
      and not os.path.exists(pt.user_icons() + "/Gated"))

# ---------------------------------------------------------------- the Pointers tab
from PyQt6.QtTest import QTest  # noqa: E402
import mouseprops  # noqa: E402
qapp = mouseprops.make_app()
win = mouseprops.MouseWindow("pointers")
win.resize(520, 640)
win.show()
QTest.qWaitForWindowExposed(win)
QTest.qWait(200)
check("the tab has Add from file (archive / folder) and Remove", win.add_btn.menu() is not None
      and len(win.add_btn.menu().actions()) == 2 and win.remove_btn is not None)
check("Remove is off for the scheme in use (TestOne, not added here)", not win.remove_btn.isEnabled())
added = win.add_path(make_tar(W + "/sunset.tar.gz", theme_folder(SRC, "Sunset")))
QTest.qWait(100)
check("Add from file: added, chosen as the scheme (applied with OK / Apply), the message says so",
      added == ["Sunset"] and win.scheme.currentData() == "Sunset" and win.pending.get("cursor_theme") == "Sunset"
      and "Choose Apply or OK" in win.message.text(), win.message.text())
check("... Remove is on for it", win.remove_btn.isEnabled())
win.grab().save(os.path.join(ROOT, "shots", "pointers-add.png"))
answers = []
again = win.add_path(W + "/sunset.tar.gz", ask=lambda nm: answers.append(nm) or None)
check("the same name again asks Replace / Keep both; Cancel adds nothing", answers == ["Sunset"] and again == [])
bad_msg = win.add_path(W + "/evil2.zip")
check("a refused archive: a red line with the reason, nothing added", bad_msg == [] and "points out of it" in win.message.text()
      and win.message.objectName() == "err", win.message.text())
ok = win._remove_picked(confirm=True)
QTest.qWait(100)
check("Remove: gone from the list and the folder", ok and win.scheme.findData("Sunset") < 0
      and not os.path.exists(pt.user_icons() + "/Sunset") and "Removed Sunset" in win.message.text(), win.message.text())
win.close()
print("pointerthemes: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.stdout.flush()
os._exit(1 if fails else 0)
