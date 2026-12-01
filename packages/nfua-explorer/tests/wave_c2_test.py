"""Wave C2-2C regression tests (offscreen, throwaway HOME, stand-ins only):
- M-24: PDF page-1 thumbnailer (real pdftoppm, absent fallback, malformed header, timeout, huge stdout, PNG bomb)
- M-31: Empty Recycle Bin sound via nfua-sound --play empty_trash (clean, error skip, headless fallback, standalone dialog)
- M-47 #2: Double-click .ovpn -> nfua-network --import-vpn (respects explicit association, fallback when absent, WireGuard .conf context menu)
- M-122 #3: double_click_up option in config/Folder Options, empty viewport double-click in Details/Icon/List views, safe guards
    python3 tests/wave_c2_test.py        (exit 1 on failure; V=1 prints every check)"""
import json
import os
import pwd
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix="nfx-c2-", dir=os.path.join(REAL_HOME, ".cache"))
H = SB + "/home"
for d in (".local/share/applications", ".local/share/Trash/files", ".local/share/Trash/info",
          ".config/nfua/explorer", ".cache", "files/sub", "files/sub2"):
    os.makedirs(H + "/" + d, exist_ok=True)
os.makedirs(SB + "/bin", exist_ok=True)
os.makedirs(SB + "/run", mode=0o700, exist_ok=True)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON")
                or os.path.join(REAL_HOME, "Claude", "nfua-common"))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app="nfua-explorer", sandbox=False)

LOG = SB + "/calls.log"
SOUND = SB + "/bin/nfua-sound"
NET = SB + "/bin/nfua-network"
GIO = SB + "/bin/gio"
OPENED = SB + "/opened.log"
MIME_MODE = SB + "/mime_mode"

open(SOUND, "w").write(f'''#!/usr/bin/env python3
import json, sys
open({LOG!r}, "a").write(json.dumps(["sound"] + sys.argv[1:]) + "\\n")
''')
open(NET, "w").write(f'''#!/usr/bin/env python3
import json, sys
open({LOG!r}, "a").write(json.dumps(["network"] + sys.argv[1:]) + "\\n")
''')
open(GIO, "w").write(f'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[:1] == ["mime"]:
    mime = a[1] if len(a) > 1 else ""
    mode = open({MIME_MODE!r}).read().strip() if os.path.exists({MIME_MODE!r}) else "default"
    if mime == "application/x-openvpn-profile":
        if mode == "explicit":
            print("Default application for \\"application/x-openvpn-profile\\": custom-vpn.desktop")
            print("Registered applications:\\n\\tcustom-vpn.desktop")
        elif mode == "none":
            print("No default applications for \\"application/x-openvpn-profile\\"")
        else:
            print("Default application for \\"application/x-openvpn-profile\\": nfua-notepad.desktop")
            print("Registered applications:\\n\\tnfua-notepad.desktop")
    elif mime == "text/plain":
        print("Default application for \\"text/plain\\": nfua-notepad.desktop")
    else:
        print("No default applications for \\"%s\\"" % mime)
    sys.exit(0)
if a[:1] == ["open"]:
    open({OPENED!r}, "a").write(json.dumps(["gio-open"] + a[1:]) + "\\n")
    sys.exit(0)
sys.exit(0)
''')
for p in (SOUND, NET, GIO):
    os.chmod(p, 0o755)

# Minimal desktop entries in sandbox XDG_DATA_HOME
open(H + "/.local/share/applications/nfua-notepad.desktop", "w").write(
    "[Desktop Entry]\nType=Application\nName=Notepad\nExec=true %f\nMimeType=text/plain;\n"
)
open(H + "/.local/share/applications/custom-vpn.desktop", "w").write(
    "[Desktop Entry]\nType=Application\nName=Custom VPN\nExec=true %f\nMimeType=application/x-openvpn-profile;\n"
)
open(H + "/.config/mimeapps.list", "w").write(
    "[Default Applications]\ntext/plain=nfua-notepad.desktop\n"
)

T = os.path.realpath(H + "/files")
CFGF = SB + "/cfg.json"
json.dump({"pins": [T], "view": "details"}, open(CFGF, "w"))

os.environ.update(
    HOME=H,
    XDG_DATA_HOME=H + "/.local/share",
    XDG_DATA_DIRS="/usr/local/share:/usr/share",
    XDG_CONFIG_HOME=H + "/.config",
    XDG_CACHE_HOME=H + "/.cache",
    XDG_RUNTIME_DIR=SB + "/run",
    QT_QPA_PLATFORM="offscreen",
    NFUA_EXPLORER_CONFIG=CFGF,
    NFUA_EXPLORER_SERVER=SB + "/server.sock",
    NFUA_EXPLORER_FENCE=T,
    PATH=SB + "/bin:/usr/bin:/bin",
)
sys.path.insert(0, ROOT)

import core, widgets as W, explorer as X, extras as XT, hooks as HK, options as OPT, openwith as OW, panels as PN
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QImage, QMouseEvent
from PyQt6.QtWidgets import QApplication, QLineEdit, QMenu, QMessageBox

app = QApplication([])
app.setStyle("Fusion")
core.init_async()
cfg = core.load_config()
X.__dict__["CFG"] = cfg
W.THUMB_DIR = SB + "/thumbs"

ok, count, failed = True, 0, []


def check(n, c, x=""):
    global ok, count
    ok &= bool(c)
    count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get("V"):
        print("PASS" if c else "FAIL", n, "" if c else repr(x)[:500], flush=True)


def pump(t=0.25, cond=None):
    e = time.monotonic() + t
    while time.monotonic() < e:
        app.processEvents()
        time.sleep(0.005)
        if cond and cond():
            return True
    return bool(cond and cond())


def read_calls(path=LOG):
    try:
        return [json.loads(l) for l in open(path)]
    except OSError:
        return []


def clear_logs():
    for p in (LOG, OPENED):
        try:
            os.unlink(p)
        except OSError:
            pass


def make_pdf(path, pages=1):
    """Build a valid multi-page PDF without external tools."""
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        ("2 0 obj\n<< /Type /Pages /Kids [%s] /Count %d >>\nendobj\n"
         % (" ".join(f"{3 + i * 2} 0 R" for i in range(pages)), pages)).encode(),
    ]
    for i in range(pages):
        p_id = 3 + i * 2
        c_id = p_id + 1
        objs.append(
            f"{p_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 280] "
            f"/Contents {c_id} 0 R >>\nendobj\n".encode()
        )
        stream = b"0.1 0.4 0.8 rg 20 20 160 240 re f"
        objs.append(
            f"{c_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode()
            + stream + b"\nendstream\nendobj\n"
        )
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for o in objs:
        offs.append(len(out))
        out += o
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offs:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    open(path, "wb").write(out)


# ==============================================================================
# 1. M-24: PDF page-1 thumbnails (real pdftoppm, absent fallback, malformed/timeout/bomb)
# ==============================================================================
PDF_DIR = T + "/pdfs"
os.makedirs(PDF_DIR, exist_ok=True)
good_pdf = PDF_DIR + "/sample.pdf"
multi_pdf = PDF_DIR + "/multi.pdf"
bad_pdf = PDF_DIR + "/malformed.pdf"
empty_pdf = PDF_DIR + "/empty.pdf"
huge_pdf = PDF_DIR + "/oversize.pdf"

make_pdf(good_pdf, pages=1)
make_pdf(multi_pdf, pages=3)
open(bad_pdf, "wb").write(b"NOT_A_PDF_HEADER_AT_ALL" * 20)
open(empty_pdf, "wb").write(b"")
with open(huge_pdf, "wb") as f:
    f.write(b"%PDF-1.4\n")
    f.truncate(W.THUMB_MAX_PDF_BYTES + 1)

real_pdftoppm = shutil.which("pdftoppm")
check("M-24: pdftoppm installed on system for PDF thumbnail test", bool(real_pdftoppm), real_pdftoppm)
if real_pdftoppm:
    W.PDFTOPPM = real_pdftoppm
    check("M-24: can_thumb('pdf') is True when pdftoppm present", W.can_thumb("pdf") is True)
    img1 = W._load_thumb(good_pdf)
    check("M-24: real 1-page PDF renders page-1 QImage within bounds",
          isinstance(img1, QImage) and not img1.isNull() and 0 < img1.width() <= 320 and 0 < img1.height() <= 320,
          (None if img1 is None else (img1.width(), img1.height())))
    img_multi = W._load_thumb(multi_pdf)
    check("M-24: multi-page PDF renders page 1 cleanly",
          isinstance(img_multi, QImage) and not img_multi.isNull() and 0 < img_multi.height() <= 320)
    # Check model generates thumbnail in icon view
    m = W.FileModel(cfg)
    m.thumbs = True
    m.set_entries(core.list_dir(PDF_DIR))
    m.data(m.index(m.row_of(good_pdf), 0), Qt.ItemDataRole.DecorationRole)
    pump(5, lambda: (good_pdf, m.entry(m.index(m.row_of(good_pdf), 0)).mtime) not in m._pending)
    ent_good = m.entry(m.index(m.row_of(good_pdf), 0))
    check("M-24: FileModel populates cached thumbnail for .pdf",
          bool(m._thumbs.get((good_pdf, ent_good.mtime))), m._thumbs)

check("M-24: malformed PDF header rejected cleanly", W._load_thumb(bad_pdf) is None)
check("M-24: empty PDF rejected cleanly", W._load_thumb(empty_pdf) is None)
check("M-24: oversized PDF rejected cleanly", W._load_thumb(huge_pdf) is None)

# Graceful fallback when pdftoppm is absent
orig_pdf_bin = W.PDFTOPPM
W.PDFTOPPM = None
check("M-24: can_thumb('pdf') False when pdftoppm absent", W.can_thumb("pdf") is False)
check("M-24: _load_thumb falls back to None cleanly when pdftoppm absent", W._load_thumb(good_pdf) is None)

# Timeout & huge-output & PNG-bomb unit tests via fake pdftoppm
FAKE_PDF_TIMEOUT = SB + "/bin/fake_pdftoppm_timeout"
open(FAKE_PDF_TIMEOUT, "w").write("#!/bin/sh\nsleep 5\n")
os.chmod(FAKE_PDF_TIMEOUT, 0o755)
W.PDFTOPPM = FAKE_PDF_TIMEOUT
t0 = time.monotonic()
res_to = W._pdf_page1(good_pdf, 320, timeout=0.2)
dt_to = time.monotonic() - t0
check("M-24: hung pdftoppm killed cleanly at timeout", res_to is None and dt_to < 1.5, (res_to, dt_to))

FAKE_PDF_FLOOD = SB + "/bin/fake_pdftoppm_flood"
open(FAKE_PDF_FLOOD, "w").write("#!/usr/bin/env python3\nimport sys\nsys.stdout.buffer.write(b'A' * 262144)\n")
os.chmod(FAKE_PDF_FLOOD, 0o755)
W.PDFTOPPM = FAKE_PDF_FLOOD
orig_max_stdout = W.THUMB_PDF_MAX_STDOUT
W.THUMB_PDF_MAX_STDOUT = 32768
check("M-24: huge stdout from pdftoppm killed and rejected", W._pdf_page1(good_pdf, 320, timeout=2) is None)
W.THUMB_PDF_MAX_STDOUT = orig_max_stdout

def _png_bomb_bytes(w, h):
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00" * 16)) + chunk(b"IEND", b"")

FAKE_PDF_BOMB = SB + "/bin/fake_pdftoppm_bomb"
bomb_b = _png_bomb_bytes(100000, 100000)
open(FAKE_PDF_BOMB, "w").write(f"#!/usr/bin/env python3\nimport sys\nsys.stdout.buffer.write({bomb_b!r})\n")
os.chmod(FAKE_PDF_BOMB, 0o755)
W.PDFTOPPM = FAKE_PDF_BOMB
check("M-24: PNG dimension bomb from pdftoppm rejected cleanly", W._pdf_page1(good_pdf, 320, timeout=2) is None)
W.PDFTOPPM = orig_pdf_bin


# ==============================================================================
# 2. ExplorerWindow setup for M-31, M-47, M-122
# ==============================================================================
w = X.ExplorerWindow(cfg, ("dir", T))
w.resize(1000, 620)
w.show()
X.WINDOWS.append(w) if w not in X.WINDOWS else None
pump(0.8)

MENUS = []
QMenu.exec = lambda self, *a: MENUS.append(self)
w.message = lambda title, text="", kind="info", buttons=None: (
    QMessageBox.StandardButton.Yes if "Recycle Bin?" in text else QMessageBox.StandardButton.No
)

# ==============================================================================
# M-31: Empty Recycle Bin sound
# ==============================================================================
clear_logs()
open(H + "/.local/share/Trash/files/t1.txt", "w").write("trash")
open(H + "/.local/share/Trash/info/t1.txt.trashinfo", "w").write(
    "[Trash Info]\nPath=/tmp/t1.txt\nDeletionDate=2026-11-29T01:00:00\n"
)
w.trash_empty()
pump(2, lambda: any(c[:2] == ["sound", "--play"] for c in read_calls()))
check("M-31: clean trash_empty invokes nfua-sound --play empty_trash",
      ["sound", "--play", "empty_trash"] in read_calls(), read_calls())

clear_logs()
orig_empty = XT.empty_trash
XT.empty_trash = lambda: ["failed to remove item"]
w.trash_empty()
pump(0.4)
XT.empty_trash = orig_empty
check("M-31: trash_empty with errors does NOT play empty_trash sound",
      not any(c[0] == "sound" for c in read_calls()), read_calls())

# Standalone RecycleBinPropertiesDialog._empty_now
clear_logs()
orig_q = QMessageBox.question
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
dlg_rb = PN.RecycleBinPropertiesDialog(cfg, parent=w)
dlg_rb._empty_now()
pump(1, lambda: ["sound", "--play", "empty_trash"] in read_calls())
QMessageBox.question = orig_q
dlg_rb.close()
check("M-31: standalone RecycleBinPropertiesDialog._empty_now plays empty_trash sound",
      ["sound", "--play", "empty_trash"] in read_calls(), read_calls())

# Missing nfua-sound fallback
os.chmod(SOUND, 0o644)
check("M-31: play_event_sound falls back safely when nfua-sound is unavailable",
      core.play_event_sound("empty_trash") is False)
os.chmod(SOUND, 0o755)


# ==============================================================================
# M-47 #2: Double-click .ovpn & WireGuard .conf context menu
# ==============================================================================
VPN_DIR = T + "/vpn"
os.makedirs(VPN_DIR, exist_ok=True)
ovpn = VPN_DIR + "/office.ovpn"
wg_conf = VPN_DIR + "/wg0.conf"
plain_conf = VPN_DIR + "/app.conf"
open(ovpn, "w").write("client\ndev tun\nremote 192.0.2.10 1194\n")
open(wg_conf, "w").write("[Interface]\nPrivateKey = AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=\n"
                        "Address = 192.0.2.2/24\n[Peer]\nEndpoint = 192.0.2.1:51820\n")
open(plain_conf, "w").write("setting=1\nother=2\n")

w.navigate(("dir", VPN_DIR))
pump(0.5, lambda: w.model.rowCount() >= 3)

clear_logs()
open(MIME_MODE, "w").write("default")
w.open_entry(core.make_entry(ovpn))
pump(1, lambda: ["network", "--import-vpn", ovpn] in read_calls())
check("M-47: opening .ovpn with default text/plain fallback launches nfua-network --import-vpn",
      ["network", "--import-vpn", ovpn] in read_calls() and not read_calls(OPENED),
      (read_calls(), read_calls(OPENED)))

# Respect explicit desktop association for application/x-openvpn-profile
clear_logs()
open(MIME_MODE, "w").write("explicit")
w.open_entry(core.make_entry(ovpn))
pump(1, lambda: ["gio-open", ovpn] in read_calls(OPENED))
check("M-47: opening .ovpn with explicit desktop association respects it",
      ["gio-open", ovpn] in read_calls(OPENED) and not any(c[0] == "network" for c in read_calls()),
      (read_calls(), read_calls(OPENED)))
open(MIME_MODE, "w").write("default")

# WireGuard .conf: double-click does NOT hijack to VPN import; context menu DOES offer Import VPN...
clear_logs()
w.open_entry(core.make_entry(wg_conf))
pump(1, lambda: ["gio-open", wg_conf] in read_calls(OPENED))
check("M-47: opening WireGuard .conf keeps normal file association (not forced import)",
      ["gio-open", wg_conf] in read_calls(OPENED) and not any(c[0] == "network" for c in read_calls()),
      (read_calls(), read_calls(OPENED)))

w.select_paths([wg_conf])
MENUS.clear()
r_wg = w.model.row_of(wg_conf)
w._view_context(w.file_view(), w.file_view().visualRect(w.model.index(r_wg, 0)).center())
imp_wg = next((a for a in MENUS[-1].actions() if a.text() == "Import VPN..."), None)
check("M-47: WireGuard .conf context menu offers Import VPN...", imp_wg is not None)
if imp_wg:
    clear_logs()
    imp_wg.trigger()
    pump(1, lambda: ["network", "--import-vpn", wg_conf] in read_calls())
    check("M-47: WireGuard .conf Import VPN... launches nfua-network --import-vpn",
          ["network", "--import-vpn", wg_conf] in read_calls(), read_calls())

w.select_paths([plain_conf])
MENUS.clear()
r_pl = w.model.row_of(plain_conf)
w._view_context(w.file_view(), w.file_view().visualRect(w.model.index(r_pl, 0)).center())
imp_pl = next((a for a in MENUS[-1].actions() if a.text() == "Import VPN..."), None)
check("M-47: plain .conf context menu does NOT offer Import VPN...", imp_pl is None)

# .ovpn when nfua-network is absent falls back cleanly
os.chmod(NET, 0o644)
clear_logs()
w.open_entry(core.make_entry(ovpn))
pump(1, lambda: ["gio-open", ovpn] in read_calls(OPENED))
check("M-47: .ovpn falls back to desktop open when nfua-network unavailable",
      ["gio-open", ovpn] in read_calls(OPENED), read_calls(OPENED))
os.chmod(NET, 0o755)


# ==============================================================================
# M-122 #3: double_click_up option & empty space double-click in views
# ==============================================================================
check("M-122: double_click_up defaults to True in core.DEFAULTS and hooks.KEYS",
      core.DEFAULTS.get("double_click_up") is True and HK.KEYS["double_click_up"].default is True)

opt_dlg = OPT.OptionsDialog(cfg, "general", apply=lambda ch: X.apply_settings(cfg, ch))
check("M-122: Folder Options exposes double_click_up (checked by default)",
      "double_click_up" in opt_dlg.boxes and opt_dlg.values()["double_click_up"] is True)
opt_dlg.boxes["double_click_up"][0].setChecked(False)
opt_dlg.apply()
check("M-122: Folder Options unchecking double_click_up persists False",
      cfg.get("double_click_up") is False and json.load(open(CFGF)).get("double_click_up") is False)
opt_dlg.restore_defaults(OPT.GENERAL_KEYS)
opt_dlg.apply()
check("M-122: Folder Options Restore Defaults restores double_click_up=True",
      cfg.get("double_click_up") is True)
opt_dlg.close()

def send_dblclick(view, pt):
    ev = QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(pt), QPointF(pt),
                     Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(view.viewport(), ev)
    pump(0.25)

# Details view: empty space double-click goes up; item double-click does not go up via empty handler
sub = T + "/sub"
open(sub + "/item.txt", "w").write("hi")
w.set_view("details")
w.navigate(("dir", sub))
pump(0.4, lambda: w.model.rowCount() >= 1)
empty_pt = QPoint(w.file_view().viewport().width() - 30, w.file_view().viewport().height() - 30)
send_dblclick(w.file_view(), empty_pt)
check("M-122: DetailsView double-click empty space navigates to parent",
      w.loc == ("dir", T), w.loc)

# Large icons view: empty space double-click goes up
w.set_view("large")
w.navigate(("dir", sub))
pump(0.4, lambda: w.model.rowCount() >= 1)
empty_pt = QPoint(w.file_view().viewport().width() - 30, w.file_view().viewport().height() - 30)
send_dblclick(w.file_view(), empty_pt)
check("M-122: IconView (large) double-click empty space navigates to parent",
      w.loc == ("dir", T), w.loc)

# List view: empty space double-click goes up
w.set_view("list")
w.navigate(("dir", sub))
pump(0.4, lambda: w.model.rowCount() >= 1)
empty_pt = QPoint(w.file_view().viewport().width() - 30, w.file_view().viewport().height() - 30)
send_dblclick(w.file_view(), empty_pt)
check("M-122: IconView (list) double-click empty space navigates to parent",
      w.loc == ("dir", T), w.loc)

# Guard: double-clicking an item does NOT go up
w.navigate(("dir", sub))
pump(0.4, lambda: w.model.rowCount() >= 1)
item_pt = w.file_view().visualRect(w.model.index(0, 0)).center()
send_dblclick(w.file_view(), item_pt)
check("M-122: double-clicking an item never triggers go_up", w.loc == ("dir", sub), w.loc)

# Guard: active inline editor (EditingState / QLineEdit) does NOT go up
w.file_view().edit(w.model.index(0, 0))
pump(0.1)
ed = w.file_view().viewport().findChild(QLineEdit)
check("M-122: inline editor opened for guard test", ed is not None and w.file_view().state() == W.QAbstractItemView.State.EditingState)
send_dblclick(w.file_view(), empty_pt)
check("M-122: double-click during EditingState does NOT trigger go_up", w.loc == ("dir", sub), w.loc)
if ed is not None:
    ed.close()
pump(0.1)

# Guard: selection_mode (checkboxes) item click does not trigger go_up; empty space still works
w.toggle_selection_mode(True)
send_dblclick(w.file_view(), item_pt)
check("M-122: selection_mode double-click on item does NOT go up", w.loc == ("dir", sub), w.loc)
w.toggle_selection_mode(False)

# Guard: disabled option double_click_up=False does not go up
X.apply_settings(cfg, {"double_click_up": False})
send_dblclick(w.file_view(), empty_pt)
check("M-122: double-click empty space does nothing when double_click_up=False", w.loc == ("dir", sub), w.loc)
X.apply_settings(cfg, {"double_click_up": True})

# Guard: non-navigable views (This PC, Network root) never go up
w.navigate(X.PC)
pump(0.3)
send_dblclick(w.pane.details, QPoint(200, 200))
check("M-122: This PC does not trigger go_up", w.loc == X.PC, w.loc)
w.navigate(("net",))
pump(0.3)
send_dblclick(w.file_view(), empty_pt)
check("M-122: Network root ('net',) does not trigger go_up", w.loc == ("net",), w.loc)

w.close()
pump(0.2)
shutil.rmtree(SB, ignore_errors=True)
print("%d checks, errors %d -> %s" % (count, len(failed), "ALL OK" if ok else "FAILED: " + "; ".join(failed)), flush=True)
testing.qt_exit(0 if ok else 1)
