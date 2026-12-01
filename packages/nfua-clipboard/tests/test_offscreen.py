#!/usr/bin/env python3
"""Offscreen tests (no X server): store, capture, paste data and the flyout's keys/painting.
    QT_QPA_PLATFORM=offscreen python3 tests/test_offscreen.py     (all.sh sets this)"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ["QT_QPA_PLATFORM"] = "offscreen"     # not setdefault: Claude shells export xcb + :0
os.environ.pop("DISPLAY", None)
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)  # XFCE exports a global "2": it would stack with QT_SCALE_FACTOR
os.environ.setdefault("QT_SCALE_FACTOR", "2")

from PyQt6.QtCore import QMimeData, QPoint, Qt, QUrl
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv[:1])

import capture
import store
from popup import Popup, text_lines, _font

results = []
TMP = tempfile.mkdtemp(prefix="nfuaclip-test-", dir=os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"))


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if not ok and detail != "" else ""), flush=True)


def new_store(name, **kw):
    return store.Store(os.path.join(TMP, name), **kw).load()


def text_md(t):
    md = QMimeData()
    md.setText(t)
    return md


def add(st, md):
    it, pl, th, pending = capture.capture(md)
    if pending is not None:
        th = capture.finish_image(it, pending)
    return st.add(it, pl, th, keep_time=pending is not None)


def type_text(w, s):
    from PyQt6.QtCore import QEvent
    from PyQt6.QtGui import QKeyEvent
    for ch in s:
        for typ in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(w, QKeyEvent(typ, 0, Qt.KeyboardModifier.NoModifier, ch))


def image(w, h, color="#336699"):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    return img


# ------------------------------------------------------------------ capture
it, pl, _, _ = capture.capture(text_md("Привіт 😀"))
check("text captured as UTF-8", it.kind == "text" and pl["text/plain"] == "Привіт 😀".encode())
md = text_md("secret!"); md.setData("x-kde-passwordManagerHint", b"secret")
try:
    capture.capture(md); check("secret skipped", False)
except capture.Skip as e:
    check("secret skipped", str(e) == "secret")
md = text_md("secret!"); md.setData("x-kde-passwordManagerHint", b"SECRET\x00\n")
try:
    capture.capture(md); check("normalized SECRET\\x00\\n skipped", False)
except capture.Skip as e:
    check("normalized SECRET\\x00\\n skipped", str(e) == "secret")
md = text_md("secret!"); md.setData("application/x-kde-passwordManagerHint", b"SECRET\x00\n")
try:
    capture.capture(md); check("application/x-kde-passwordManagerHint skipped", False)
except capture.Skip as e:
    check("application/x-kde-passwordManagerHint skipped", str(e) == "secret")
md = text_md("not secret"); md.setData("x-kde-passwordManagerHint", b"other")
check("other password-manager hints are kept", capture.capture(md)[0].kind == "text")
for label, md in (("empty", QMimeData()), ("whitespace only", text_md("   \n"))):
    try:
        capture.capture(md); check(f"{label} skipped", False)
    except capture.Skip:
        check(f"{label} skipped", True)
try:
    capture.capture(text_md("x" * (capture.TEXT_CAP + 1))); check("text over 16 MB skipped", False)
except capture.Skip:
    check("text over 16 MB skipped", True)
md = QMimeData(); md.setHtml("<b>bold</b>"); md.setText("bold")
it, pl, _, _ = capture.capture(md)
check("rich text keeps html", it.kind == "text" and b"<b>bold</b>" in pl["text/html"])
md = QMimeData()
md.setUrls([QUrl.fromLocalFile("/tmp/a b.txt"), QUrl.fromLocalFile("/tmp/Папка")])
md.setData("x-special/gnome-copied-files", b"cut\nfile:///tmp/a%20b.txt")
it, pl, _, _ = capture.capture(md)
check("file list: paths decoded, cut flag", it.kind == "files" and it.files == ["/tmp/a b.txt", "/tmp/Папка"] and it.cut,
      (it.kind, it.files, it.cut))
md = QMimeData(); md.setUrls([QUrl("https://example.com/x")]); md.setText("https://example.com/x")
check("web links stay text", capture.capture(md)[0].kind == "text")
md = QMimeData(); md.setImageData(image(800, 600))
it, pl, th, pending = capture.capture(md)
check("picture (application/x-qt-image) captured with thumbnail", it.kind == "image" and it.w == 800 and th
      and list(pl) == ["image/png"])
md = QMimeData(); png = capture.ItemMime({"image/png": b""})  # placeholder
img = image(1000, 500, "#aa0000")
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.OpenModeFlag.WriteOnly); img.save(buf, "PNG")
md = QMimeData(); md.setData("image/png", bytes(ba))
it, pl, th, pending = capture.capture(md)
check("raw image/png is decoded later (off the GUI thread)", pending == bytes(ba) and th is None and it.key == "")
th = capture.finish_image(it, pending)
check("finish_image fills size, key, thumbnail", it.w == 1000 and it.h == 500 and it.key and th.startswith(b"\x89PNG"))
md2 = QMimeData(); md2.setImageData(img)
it2, *_ = capture.capture(md2)
check("same picture re-encoded has the same key", it2.key == it.key)

# ------------------------------------------------------------------ paste data
m = capture.ItemMime({"text/plain": "Ґ".encode(), "text/html": b"<i>x</i>"})
check("paste data: text + html", m.text() == "Ґ" and m.html() == "<i>x</i>" and m.hasFormat("text/plain;charset=utf-8"))
m = capture.ItemMime({"image/png": bytes(ba)})
check("paste data: picture offered as image/png and decodable for other formats",
      m.hasImage() and bytes(m.data("image/png")) == bytes(ba) and not m.imageData().isNull()
      and m.imageData().size().width() == 1000)
uris = b"file:///tmp/a%20b.txt\r\n"
m = capture.ItemMime({"text/uri-list": uris, "x-special/gnome-copied-files": b"copy\nfile:///tmp/a%20b.txt"})
check("paste data: file list", [u.toLocalFile() for u in m.urls()] == ["/tmp/a b.txt"]
      and bytes(m.data("x-special/gnome-copied-files")).startswith(b"copy"))

# ------------------------------------------------------------------ store
st = new_store("s1")
for i in range(30):
    add(st, text_md(f"item {i}"))
check("keeps the newest 25", len(st.items()) == 25 and st.items()[0].preview == "item 29"
      and st.items()[-1].preview == "item 5")
check("old items' data deleted", len(os.listdir(st.data_dir)) == 25)
_, new = add(st, text_md("item 10"))
check("duplicate moves to the top, no copy", not new and st.items()[0].preview == "item 10" and len(st.items()) == 25)
st.pin(st.items()[5], True)
pinned_txt = [i.preview for i in st.items() if i.pinned]
check("pinned item listed first", st.items()[0].pinned and st.items()[0].preview == pinned_txt[0])
for i in range(30):
    add(st, text_md(f"more {i}"))
check("pinned item survives being pushed out", any(i.pinned for i in st.items()) and
      len([i for i in st.items() if not i.pinned]) == 25)
st.clear()
check("Clear all keeps only pinned", [i.preview for i in st.items()] == pinned_txt)
st.save()
st2 = new_store("s1")
check("pinned item survives a reload", [(i.preview, i.pinned) for i in st2.items()] == [(pinned_txt[0], True)])
check("reloaded data readable", st2.read_formats(st2.items()[0])["text/plain"] == pinned_txt[0].encode())
os.makedirs(os.path.join(st2.data_dir, "orphan123"))
st3 = new_store("s1")
check("orphan data folders removed on load", not os.path.exists(os.path.join(st3.data_dir, "orphan123")))
check("history folder is private (0700)", (os.stat(st3.path).st_mode & 0o777) == 0o700)
st3.delete(st3.items()[0])
check("delete removes item and data", not st3.items() and not os.listdir(st3.data_dir))

big = "Рядок тексту\n" * 400000          # ~9.6 MB
st4 = new_store("s4")
t = time.perf_counter()
it, _ = add(st4, text_md(big))
ms = (time.perf_counter() - t) * 1000
check("multi-MB text stored intact", st4.read_formats(it)["text/plain"] == big.encode(), f"{ms:.0f} ms")
print(f"     9.6 MB text capture+store: {ms:.0f} ms", flush=True)

st5 = new_store("s5", image_budget=3 << 20)
for i in range(6):
    noise = QImage(800, 800, QImage.Format.Format_RGB32)
    noise.fill(QColor(i * 30, 100, 200))
    for y in range(0, 800, 3):
        for x in range(0, 800, 37):
            noise.setPixel(x, y, (x * y * (i + 7)) & 0xFFFFFF)
    md = QMimeData(); md.setImageData(noise)
    add(st5, md)
total = sum(i.size for i in st5.items() if i.kind == "image")
check("unpinned pictures trimmed to the size budget", total <= (3 << 20) and len(st5.items()) >= 1,
      (total, len(st5.items())))

# corrupted index -> empty history, no crash
st6 = new_store("s6")
add(st6, text_md("x")); st6.save()
with open(st6.index_path, "w") as f:
    f.write("{broken")
r6 = new_store("s6")
check("corrupted index without .bak loads as empty and reports recovered=none",
      r6.items() == [] and r6.recovered == "none", (r6.items(), r6.recovered))
check("corrupted index kept as index.json.corrupt", os.path.exists(st6.index_path + ".corrupt"))
# second corruption must not clobber existing index.json.corrupt
with open(st6.index_path + ".corrupt", "w") as f:
    f.write("first-corrupt")
with open(st6.index_path, "w") as f:
    f.write("{broken2")
new_store("s6")
check("second corrupt index does not clobber existing index.json.corrupt",
      open(st6.index_path + ".corrupt").read() == "first-corrupt")

# AUD-14: missing index.json while .bak exists -> recover from .bak, never drop data/
st_miss = new_store("s_miss_bak")
add(st_miss, text_md("miss 1")); st_miss.save()
add(st_miss, text_md("miss 2")); st_miss.save()
extra_dir = os.path.join(st_miss.data_dir, "abcdef0123456789")
os.makedirs(extra_dir, exist_ok=True)
open(os.path.join(extra_dir, "f0"), "wb").write(b"unindexed")
os.unlink(st_miss.index_path)
r_miss = new_store("s_miss_bak")
check("missing index with .bak recovers from .bak",
      len(r_miss.items()) == 1 and r_miss.items()[0].preview == "miss 1" and r_miss.recovered == "backup",
      (len(r_miss.items()), r_miss.recovered))
check("missing index with .bak never deletes data/ items", os.path.isdir(extra_dir))

# AUD-14: missing index.json with no .bak while data/ is non-empty -> never run _drop_orphans()
st_nobak = new_store("s_miss_nobak")
add(st_nobak, text_md("keep data"))
os.makedirs(os.path.join(st_nobak.data_dir, "0123456789abcdef"), exist_ok=True)
r_nobak = new_store("s_miss_nobak")
check("missing index without .bak and non-empty data/ loads empty with recovered=none",
      r_nobak.items() == [] and r_nobak.recovered == "none", (r_nobak.items(), r_nobak.recovered))
check("missing index without .bak never deletes data/ items",
      len(os.listdir(st_nobak.data_dir)) == 2, os.listdir(st_nobak.data_dir))

# AUD-14: save() keeps index.json intact while updating .bak, and survives replace failure
st_save = new_store("s_save")
add(st_save, text_md("v1")); st_save.save()
add(st_save, text_md("v2"))
real_replace = os.replace
seen_during_tmp = []
def spy_replace(src, dst):
    if dst == st_save.index_path:
        seen_during_tmp.append((os.path.exists(st_save.index_path), os.path.exists(st_save.index_path + ".bak")))
        raise OSError("simulated replace failure")
    return real_replace(src, dst)
os.replace = spy_replace
try:
    st_save.save()
    check("failed save raises", False)
except OSError:
    check("failed save keeps existing index.json and valid .bak",
          seen_during_tmp == [(True, True)] and os.path.exists(st_save.index_path)
          and len(new_store("s_save").items()) == 1, seen_during_tmp)
finally:
    os.replace = real_replace

# ------------------------------------------------------------------ store robustness (crash pass 2026-11-11)
import json as _json
st10 = new_store("s10")
for i in range(5):
    add(st10, text_md(f"robust {i}"))
st10.pin(st10.items()[2], True)
st10.save()
add(st10, text_md("robust 5")); st10.save()             # index.json.bak = previous good index
idx = st10.index_path
raw = open(idx).read()
open(idx, "w").write(raw[: len(raw) // 2])
dirs_before = set(os.listdir(st10.data_dir))
r = new_store("s10")
check("truncated index: history recovered from index.json.bak", len(r.items()) >= 5 and r.recovered == "backup",
      (len(r.items()), r.recovered))
check("truncated index: no data folder deleted", dirs_before <= set(os.listdir(r.data_dir)))
check("truncated index kept as index.json.corrupt", os.path.exists(idx + ".corrupt"))
check("pinned item survives a damaged index", any(i.pinned for i in r.items()))
r.save()
doc = _json.load(open(idx))
outside = os.path.join(TMP, "outside-dir"); os.makedirs(outside); open(os.path.join(outside, "keep"), "w").write("x")
doc["items"] += [{"id": "../outside-dir", "kind": "text", "formats": [["text/plain", "f0", 1]]},
                 {"id": "", "kind": "text"}, "junk", {"id": "abcdef0123456789", "time": "x", "formats": "y"},
                 {"id": "1234567890abcdef", "kind": "text", "formats": [["text/plain", "../../etc/passwd", 1]]}]
victim = doc["items"][0]["id"]
shutil.rmtree(os.path.join(r.data_dir, victim))
_json.dump(doc, open(idx, "w"))
r2 = new_store("s10")
check("hostile / broken index entries skipped, others kept", len(r2.items()) == len(r.items()) - 1, (len(r2.items()), len(r.items())))
check("item whose data folder is gone is dropped", r2.get(victim) is None)
for it in list(r2.items()):
    r2.delete(it)
check("deleting everything never touches folders outside the history", os.path.exists(os.path.join(outside, "keep")))
try:
    r2.item_dir("../x"); check("bad ids refused as paths", False)
except ValueError:
    check("bad ids refused as paths", True)
# disk full while writing an item: nothing half-written stays, the error reaches the caller
import builtins
st11 = new_store("s11")
real_open = builtins.open
def full_open(path, mode="r", *a, **k):
    if "wb" in mode and str(path).endswith("f1"):
        raise OSError(28, "No space left on device")
    return real_open(path, mode, *a, **k)
builtins.open = full_open
md = QMimeData(); md.setHtml("<b>x</b>"); md.setText("two formats")
try:
    add(st11, md); check("disk full: error reported", False)
except OSError:
    check("disk full: error reported", True)
finally:
    builtins.open = real_open
check("disk full: no half-written item left", not os.listdir(st11.data_dir) and not st11.items(), os.listdir(st11.data_dir))

# ------------------------------------------------------------------ Clear all is restorable (2026-11-12)
st12 = new_store("s12")
for i in range(6):
    add(st12, text_md(f"keep me {i}"))
st12.pin(st12.items()[0], True)
n = st12.clear()
check("Clear all moves the unpinned items aside", n == 5 and len(st12.items()) == 1 and
      len(st12.cleared_batches()) == 1 and st12.cleared_batches()[0][1] == 5)
check("cleared items' data is kept, not deleted",
      len(os.listdir(st12.cleared_batches()[0][0])) == 6)              # 5 folders + items.json
st12.save()
st12 = new_store("s12")                                                 # survives a restart
add(st12, text_md("keep me 3"))                                         # copied again meanwhile
back = st12.restore_cleared()
texts = sorted(i.preview for i in st12.items())
check("Restore brings the cleared items back (no duplicate of one copied again)",
      back == 4 and texts == sorted(f"keep me {i}" for i in range(6)), (back, texts))
check("restored items paste", all(st12.read_formats(i).get("text/plain") for i in st12.items()))
check("restored batch is used up", st12.cleared_batches() == [])
for k in range(7):
    add(st12, text_md(f"batch {k}"))
    st12.clear()
check("only the last 5 Clear all batches are kept", len(st12.cleared_batches()) == 5)
check("cleared batches never count as orphan data", not any(n == "cleared" for n in os.listdir(st12.data_dir)))
p12 = Popup(st12)
for i in list(st12.items()):
    if not i.pinned:
        st12.delete(i)
p12.reload()
restored = []
p12.restoreRequested.connect(lambda: restored.append(1))
check("after Clear all the header link reads Restore", p12._header_link() == ("Restore", True), p12._header_link())
p12.open_at(QPoint(10, 10))
cr = p12._clear_rect().center()
QTest.mouseMove(p12, cr)
QTest.mouseClick(p12, Qt.MouseButton.LeftButton, pos=cr)
check("clicking Restore asks for a restore", restored == [1])
p12.close()

# ------------------------------------------------------------------ settings keys (outside hooks)
import settings as _S
from nfua_common import cli as _cli
_S.parse = lambda k, v: _cli.parse(_S.KEYS, k, v)   # cli.Bad is a ValueError
_cf = os.path.join(TMP, "cfg-settings.json")
check("settings: defaults equal today's behaviour",
      _S.effective({}) == {"history_size": 25, "pinned_limit": 100, "size_budget_mb": 256, "persistence": True,
                           "excluded_apps": [], "position": "tray", "emoji_position": "mouse"})
check("settings: bad value in the file falls back to the default",
      _S.effective({"history_size": 0, "pinned_limit": "x", "persistence": 3, "position": "moon",
                    "excluded_apps": {"x": 1}}) == _S.effective({}))
for k, v, want in (("history_size", "40", 40), ("persistence", "off", False), ("persistence", "TRUE", True),
                   ("position", "Mouse", "mouse"), ("excluded_apps", "Firefox, keepassxc", ["Firefox", "keepassxc"]),
                   ("excluded_apps", '["a","b"]', ["a", "b"]), ("size_budget_mb", "16", 16)):
    check(f"settings: parse {k}={v}", _S.parse(k, v) == want)
for k, v in (("history_size", "0"), ("history_size", "501"), ("history_size", "x"), ("pinned_limit", "-1"),
             ("size_budget_mb", "8"), ("persistence", "maybe"), ("position", "left"), ("nope", "1"),
             ("excluded_apps", "[1]"), ("excluded_apps", "[bad")):
    try:
        _S.parse(k, v)
        ok = False
    except ValueError:
        ok = True
    check(f"settings: reject {k}={v}", ok)
open(_cf, "w").write('{"position": "mouse", "klipper": 1}')
_S.write("history_size", 7, _cf)
_d = _json.load(open(_cf))
check("settings: write merges, keeps other keys, leaves no temp file",
      _d == {"position": "mouse", "klipper": 1, "history_size": 7}
      and not [n for n in os.listdir(TMP) if n.startswith("cfg-settings.json.") and not n.endswith(".lock")])
st_l = new_store("s_limits", max_recent=3, max_pinned=2)
for i in range(6):
    add(st_l, text_md(f"limit {i}"))
check("Store max_recent from the setting", len([i for i in st_l.items() if not i.pinned]) == 3)
its = st_l.items()
check("Store max_pinned from the setting",
      st_l.pin(its[0]) and st_l.pin(its[1]) and not st_l.pin(its[2]) and its[2].pinned is False)

# ------------------------------------------------------------------ picture -> its file in Screenshots
import shotfile
_shots = os.path.join(TMP, "Screenshots"); os.makedirs(_shots)
shotfile.SHOT_DIR = _shots
def _noise(seed, w=3840, h=2160):
    im = QImage(w, h, QImage.Format.Format_RGB32); im.fill(QColor(seed * 30 % 256, 80, 160))
    for y in range(0, h, 97):
        for x in range(0, w, 131):
            im.setPixel(x, y, (x * y * (seed + 3)) & 0xFFFFFF)
    return im
real, decoy = _noise(1), _noise(2)
real.save(os.path.join(_shots, "Snip_real.png")); decoy.save(os.path.join(_shots, "Snip_decoy.png"))
_noise(1, 800, 600).save(os.path.join(_shots, "Snip_small.png")); real.save(os.path.join(_shots, "Snip_real.jpg"), "JPEG", 70)
st12 = new_store("s12")
md = QMimeData(); md.setImageData(real); it12, _ = add(st12, md)
t = time.perf_counter(); got = shotfile.find(st12, it12); ms = (time.perf_counter() - t) * 1000
check("picture item: its Screenshots file found by pixels (decoy + other size + jpeg ignored)",
      got == os.path.join(_shots, "Snip_real.png"), (got, f"{ms:.0f} ms"))
print(f"     4K lookup with 3 candidates: {ms:.0f} ms", flush=True)
t = time.perf_counter(); shotfile.find(st12, it12); ms2 = (time.perf_counter() - t) * 1000
check("second lookup is cached", it12.file and ms2 < 5, f"{ms2:.1f} ms")
st12.save(); check("cached path survives a reload", new_store("s12").get(it12.id).file == got)
os.remove(got); it12.file = got
check("file gone -> not found (no stale path)", shotfile.find(st12, it12) == "")
md = QMimeData(); md.setText("plain text"); it13, _ = add(st12, md)
check("text items have no file location", shotfile.find(st12, it13) == "")
p12 = Popup(st12); paths = []; p12.copyPathRequested.connect(paths.append)
check("menu signal exists for Copy file location", hasattr(p12, "copyPathRequested"))

# ------------------------------------------------------------------ text preview lines
f = _font(14)
lines, more = text_lines("one\ntwo\nthree\nfour", f, 300, 3)
check("3-line preview, ellipsis when more follows", lines[:2] == ["one", "two"] and lines[2].startswith("three")
      and lines[2].endswith("…") and more, lines)
lines, more = text_lines("short", f, 300, 3)
check("short text: one line", lines == ["short"] and not more)
lines, more = text_lines("слово " * 200, f, 300, 3)
check("long paragraph wraps to 3 lines", len(lines) == 3 and more and lines[2].endswith("…"), lines)
lines, more = text_lines("\tindented\r\nwin", f, 300, 3)
check("tabs and CRLF", lines == ["indented", "win"] or lines == ["    indented", "win"], lines)

# ------------------------------------------------------------------ popup
st7 = new_store("s7")
for i in range(25):
    add(st7, text_md(f"Текст номер {i}\nдругий рядок"))
md = QMimeData(); md.setImageData(image(1920, 1080)); add(st7, md)
md = QMimeData(); md.setUrls([QUrl.fromLocalFile(f"/tmp/f{i}.txt") for i in range(6)]); add(st7, md)
st7.pin([i for i in st7.items() if i.preview.startswith("Текст номер 3\n")][0], True)
pp = Popup(st7)
pasted, deleted, cleared = [], [], []
pp.pasteRequested.connect(pasted.append)
pp.deleteRequested.connect(lambda it: (deleted.append(it), st7.delete(it), pp.reload()))
pp.clearRequested.connect(lambda: (cleared.append(1), st7.clear(), pp.reload()))
t = time.perf_counter()
pp.open_at(QPoint(100, 100))
pm = pp.grab()
ms = (time.perf_counter() - t) * 1000
N = len(st7.items())
check("flyout with 25 cards lays out and paints", not pm.isNull() and N == 25 and len(pp.cards) == N, (N, f"{ms:.1f} ms"))
print(f"     open_at + first paint (offscreen): {ms:.1f} ms", flush=True)
if os.environ.get("SHOTS"):
    pm.save(os.path.join(os.environ["SHOTS"], "flyout.png"))
check("pinned card first", pp.cards[0].item.pinned)
check("height capped", pp.height() <= 520)
QTest.keyClick(pp, Qt.Key.Key_Down)
QTest.keyClick(pp, Qt.Key.Key_Down)
check("Down moves the selection", pp.sel == 2)
QTest.keyClick(pp, Qt.Key.Key_End)
check("End selects the last card and scrolls to it", pp.sel == N - 1 and pp.scroll == pp._max_scroll() > 0)
QTest.keyClick(pp, Qt.Key.Key_Home)
check("Home goes back", pp.sel == 0 and pp.scroll == 0)
QTest.keyClick(pp, Qt.Key.Key_Return)
check("Enter requests a paste of the selected item", pasted and pasted[-1] is pp.cards[0].item)
type_text(pp, "НОМЕР 1")
check("typing filters (case-insensitive, Cyrillic)", pp.filter == "НОМЕР 1" and
      all("номер 1" in c.item.preview for c in pp.cards) and len(pp.cards) == len([i for i in st7.items() if "номер 1" in i.preview]) > 5, len(pp.cards))
QTest.keyClick(pp, Qt.Key.Key_Backspace)
QTest.keyClick(pp, Qt.Key.Key_Backspace)
check("Backspace edits the filter", pp.filter == "НОМЕР" and len(pp.cards) == N - 2)
type_text(pp, "zzz")
check("no match shows nothing", pp.cards == [])
pp.grab()
pp.open_at(QPoint(100, 100))
check("reopening clears the filter", pp.filter == "" and len(pp.cards) == N)
QTest.keyClick(pp, Qt.Key.Key_Down)
victim = pp.cards[1].item
QTest.keyClick(pp, Qt.Key.Key_Delete)
check("Delete key deletes the selected item", deleted and deleted[-1] is victim and pp.isVisible())
# mouse: click the second card
c = pp.cards[1]
pos = QPoint(60, c.y - pp.scroll + c.h // 2)
QTest.mouseMove(pp, pos)
QTest.mouseClick(pp, Qt.MouseButton.LeftButton, pos=pos)
check("clicking a card pastes it", pasted[-1] is c.item)
cr = pp._clear_rect().center()
QTest.mouseMove(pp, cr)
QTest.mouseClick(pp, Qt.MouseButton.LeftButton, pos=cr)
check("header Clear all", cleared and all(c.item.pinned for c in pp.cards) and len(pp.cards) == 1)
QTest.keyClick(pp, Qt.Key.Key_Escape)
check("Esc closes", not pp.isVisible())

# ------------------------------------------------------------------ scrolling
from PyQt6.QtCore import QEvent, QPointF
from PyQt6.QtGui import QMouseEvent, QWheelEvent


def mouse(w, typ, pos, button=Qt.MouseButton.LeftButton, buttons=None, mods=Qt.KeyboardModifier.NoModifier):
    if buttons is None:
        buttons = button if typ != QEvent.Type.MouseButtonRelease else Qt.MouseButton.NoButton
    gp = QPointF(w.mapToGlobal(pos))
    QApplication.sendEvent(w, QMouseEvent(typ, QPointF(pos), gp, button, buttons, mods))


def wheel(w, pos, angle=0, pixel=0):
    gp = QPointF(w.mapToGlobal(pos))
    QApplication.sendEvent(w, QWheelEvent(QPointF(pos), gp, QPoint(0, pixel), QPoint(0, angle),
                                          Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                          Qt.ScrollPhase.NoScrollPhase, False))


P, M, R = QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease
st9 = new_store("s9")
for i in range(25):
    add(st9, text_md(f"Scroll item {i}\nline two\nline three"))
p9 = Popup(st9)
got = []
p9.pasteRequested.connect(got.append)
p9.open_at(QPoint(10, 10))
ms = p9._max_scroll()
check("list is scrollable", ms > 300, ms)
track, thumb = p9._sb_rects()
x = p9.width() - 6
mouse(p9, M, QPoint(x, thumb.center().y()), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)
check("hovering the right edge widens the scrollbar", p9._sb_hover and p9._sb_rects()[0].width() == 8)
y0 = thumb.center().y()
mouse(p9, P, QPoint(x, y0))
mouse(p9, M, QPoint(x, y0 + (track.height() - thumb.height()) // 2))
check("dragging the thumb halfway scrolls halfway", abs(p9.scroll - ms / 2) <= ms * 0.03, (p9.scroll, ms))
mouse(p9, M, QPoint(x, y0 + 5000))
check("dragging past the end stops at the end", p9.scroll == ms)
mouse(p9, M, QPoint(x - 200, y0 - 5000))
check("thumb drag keeps working when the mouse leaves the bar", p9.scroll == 0)
mouse(p9, R, QPoint(x - 200, 100))
check("releasing ends the drag without pasting", p9._sb_drag is None and not got)
track, thumb = p9._sb_rects()
mouse(p9, P, QPoint(x, track.bottom() - 2)); mouse(p9, R, QPoint(x, track.bottom() - 2))
check("clicking the track jumps there", p9.scroll == ms and not got, p9.scroll)
p9._scroll_to(0)
c = p9.cards[2]
pt = QPoint(80, c.y + c.h // 2)
mouse(p9, P, pt)
mouse(p9, M, pt - QPoint(0, 150))
check("dragging the list scrolls it", p9.scroll == 150, p9.scroll)
mouse(p9, R, pt - QPoint(0, 150))
check("a drag never pastes", not got)
p9._scroll_to(0)
mouse(p9, P, pt); mouse(p9, M, pt + QPoint(0, 3)); mouse(p9, R, pt + QPoint(0, 3))
check("a click that wobbles 3 px still pastes", len(got) == 1 and got[0] is c.item)
p9.open_at(QPoint(10, 10))
mouse(p9, P, pt, Qt.MouseButton.MiddleButton); mouse(p9, M, pt - QPoint(0, 90), Qt.MouseButton.MiddleButton)
mouse(p9, R, pt - QPoint(0, 90), Qt.MouseButton.MiddleButton)
check("middle-button drag scrolls too", p9.scroll == 90, p9.scroll)
p9._scroll_to(0)
wheel(p9, pt, angle=-120)
check("one wheel notch = 72 px", p9.scroll == 72, p9.scroll)
wheel(p9, pt, angle=-40); wheel(p9, pt, angle=-40); wheel(p9, pt, angle=-40)
check("small high-resolution wheel steps add up", p9.scroll == 144, p9.scroll)
wheel(p9, pt, pixel=-33)
check("touchpad scrolls by exact pixels", p9.scroll == 177, p9.scroll)
p9.open_at(QPoint(10, 10))
QTest.keyClick(p9, Qt.Key.Key_PageDown)
first = p9.sel
check("PageDown jumps about a screenful", first >= 3 and p9.cards[first].y - p9.scroll + p9.cards[first].h <= p9.height(), first)
for _ in range(20):
    QTest.keyClick(p9, Qt.Key.Key_PageDown)
check("PageDown reaches the last card", p9.sel == len(p9.cards) - 1 and p9.scroll == ms)
QTest.keyClick(p9, Qt.Key.Key_PageUp)
check("PageUp goes back", p9.sel < len(p9.cards) - 1)
type_text(p9, "item 1")
QTest.keyClick(p9, Qt.Key.Key_End)
check("End works while filtering", p9.sel == len(p9.cards) - 1)
p9.open_at(QPoint(10, 10))
p9._scroll_to(130)
v = p9._viewport()
check("cards are clipped inside the frame (1 px) and above the bottom band",
      v.left() == 1 and v.right() == p9.width() - 2 and v.bottom() == p9.height() - 2 - 6)
img = p9.grab().toImage()
dpr = img.devicePixelRatio()
edge = img.pixelColor(int(60 * dpr), int((p9.height() - 3) * dpr)).name()
check("nothing drawn in the bottom band", edge == "#202020", edge)
check("a card's cut-off part is not clickable", p9._hit(QPoint(60, p9.height() - 3)) is None)
p9.close()

# timing of reload + paint with 25 items, 20 rounds
st8 = new_store("s8")
for i in range(25):
    add(st8, text_md(("Lorem ipsum dolor sit amet " * 20) + str(i)))
p8 = Popup(st8)
times = []
for _ in range(20):
    t = time.perf_counter()
    p8.open_at(QPoint(10, 10))
    p8.grab()
    times.append((time.perf_counter() - t) * 1000)
    p8.close()
times.sort()
check("open + paint under 20 ms (offscreen, median)", times[10] < 20, times[10])
print(f"     25 long text cards: median {times[10]:.1f} ms, max {times[-1]:.1f} ms", flush=True)

# M-122 #5: 1-9 number-key paste of visible items + Shift+Enter / Shift+Click plain-text paste
st10 = new_store("s10")
for i in range(12):
    md_i = QMimeData()
    md_i.setHtml(f"<b>rich {i}</b>")
    md_i.setText(f"rich {i}")
    add(st10, md_i)
p10 = Popup(st10)
got_norm, got_plain = [], []
p10.pasteRequested.connect(got_norm.append)
p10.pastePlainRequested.connect(got_plain.append)
p10.open_at(QPoint(10, 10))
QTest.keyClick(p10, Qt.Key.Key_1)
check("1 key pastes 1st visible item", len(got_norm) == 1 and got_norm[-1].preview == "rich 11",
      [x.preview for x in got_norm])
QTest.keyClick(p10, Qt.Key.Key_3)
check("3 key pastes 3rd visible item", len(got_norm) == 2 and got_norm[-1].preview == "rich 9",
      [x.preview for x in got_norm])
QTest.keyClick(p10, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
check("Shift+Enter emits pastePlainRequested", len(got_plain) == 1 and got_plain[-1].preview == "rich 11",
      [x.preview for x in got_plain])
c0 = p10.cards[1]
pt10 = QPoint(40, c0.y - p10.scroll + c0.h // 2)
mouse(p10, P, pt10, mods=Qt.KeyboardModifier.ShiftModifier)
mouse(p10, R, pt10, mods=Qt.KeyboardModifier.ShiftModifier)
check("Shift+Click emits pastePlainRequested on clicked card", len(got_plain) == 2 and got_plain[-1].preview == "rich 10",
      [x.preview for x in got_plain])
# Clipboard._plain_payload strips rich HTML leaving only text/plain
from clipboard import Daemon as _ClipDaemon
plain_pl = _ClipDaemon._plain_payload({"text/html": b"<b>bold</b>", "text/plain": b"bold"}, st10.items()[0])
check("_plain_payload strips text/html down to text/plain only", plain_pl == {"text/plain": b"bold"}, plain_pl)
p10.close()

# M-110: xutil.blocked() checks CLAUDE*, ANTIGRAVITY_*, AGY_*
import xutil as _xutil
_saved_xenv = dict(os.environ)
try:
    for _k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
        os.environ.pop(_k, None)
    os.environ["DISPLAY"] = ":0"
    os.environ.pop("XDOTOOL_REAL_INPUT", None)
    check("xutil.blocked() False when no agent vars", not _xutil.blocked())
    for _v in ("CLAUDECODE", "CLAUDE_SESSION", "ANTIGRAVITY_AGENT", "AGY_TOKEN"):
        os.environ[_v] = "1"
        check(f"xutil.blocked() True when {_v}=1 on :0", _xutil.blocked())
        os.environ.pop(_v, None)
finally:
    os.environ.clear()
    os.environ.update(_saved_xenv)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{sum(results)}/{len(results)} passed")
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.qt_exit(0 if all(results) else 1)
