#!/usr/bin/env python3
"""Wave C6a tests (stand-ins + private bus + offscreen/hidden Qt):
  1. Explicit VRR / G-SYNC toggle & portrait Rotation=... / ViewPortIn preservation (P1-1)
  2. Real HDMI 2.1 SCDC 0x54 / EDID 0x50 GPU i2c discovery, pixel clock + 0.87 FRL math, non-NVIDIA clean summary (P2-1, #5)
  3. Laptop Power & Sleep battery timeouts + lid-close dropdowns when laptop.has_battery() is True (P1-8 / P2-2)
  4. GeoClue2 D-Bus availability check disabling auto-timezone cleanly when absent (P2-2 / P1-8)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
assert os.environ.get("NFUA_SETTINGS_CALLS"), "sandbox call log required"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]

import fixtures  # noqa: E402
fixtures.seed(W)
os.environ.update(fixtures.seed_storage(W))
fixtures.seed_display(W)

import wire  # noqa: E402,F401
from nfua_common.qt import leave  # noqa: E402
from nfua_common.testing import gpu as fakegpu  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import app as appmod  # noqa: E402
import datetimepage  # noqa: E402
import display  # noqa: E402
import displaylink  # noqa: E402
import displaypage  # noqa: E402
import pagelist  # noqa: E402
import pages  # noqa: E402
import pages.laptop as laptop  # noqa: E402
import pages.system as system_pages  # noqa: E402
import project  # noqa: E402
import timedate  # noqa: E402

fails = checks = 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def make_edid_hdmi21(name="TEST4K160", max_frl=6, max_tmds_mhz=600, deep_color=True):
    """Build a valid 256-byte EDID with CTA-861 HDMI VSDB + HF-VSDB."""
    b0 = bytearray(128)
    b0[:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    b0[8:16] = b"\x05\xe3\x83\xb4\x01\x02\x03\x04"
    b0[20] = 0x80
    b0[54:72] = b"\x00\x00\x00\xfc\x00" + (name.encode("ascii") + b"\n" + b" " * 13)[:13]
    b0[126] = 1
    b0[127] = (-sum(b0[:127])) & 0xff

    b1 = bytearray(128)
    b1[0] = 0x02
    b1[1] = 0x03
    blocks = bytearray()
    # HDMI VSDB (tag 3, 0x03 0x0c 0x00, flags 0x38 = DC_36bit | DC_30bit, tmds/5)
    dc_byte = 0x38 if deep_color else 0x00
    vsdb = bytes([0x03, 0x0c, 0x00, 0x20, 0x00, dc_byte, max_tmds_mhz // 5])
    blocks.append((3 << 5) | len(vsdb))
    blocks.extend(vsdb)
    # HF-VSDB (tag 3, 0xd8 0x5d 0xc4, ver 1, tmds/5, scdc=0x80, frl<<4 | dc420)
    hf = bytes([0xd8, 0x5d, 0xc4, 0x01, max_tmds_mhz // 5, 0x80, (max_frl << 4) | (0x03 if deep_color else 0x00)])
    blocks.append((3 << 5) | len(hf))
    blocks.extend(hf)
    b1[2] = 4 + len(blocks)
    b1[4:4 + len(blocks)] = blocks
    b1[127] = (-sum(b1[:127])) & 0xff
    return bytes(b0 + b1)


# ================================================================ 1. VRR toggle, Xorg no-gsync, Portrait rotation
# Fresh distro: no *no-gsync* file -> no forced AllowGSYNCCompatible=Off, no false warning
xorg_dir = W + "/root/etc/X11/xorg.conf.d"
shutil.rmtree(xorg_dir, ignore_errors=True)
check("C6a fresh distro: xorg_vrr_block is False", display.xorg_vrr_block()["blocked"] is False)
mm_fresh = display.metamode_for(3840, 2160, 144, "HDMI-0")
check("C6a fresh distro: metamode_for omits AllowGSYNCCompatible=Off",
      "AllowGSYNCCompatible=Off" not in mm_fresh and "ViewPortIn=3840x2160" in mm_fresh, mm_fresh)

# Commented-out no-gsync file must NOT count as blocked
fixtures.w(xorg_dir + "/20-nvidia-no-gsync.conf", "# Option \"MetaModes\" \"HDMI-0: 3840x2160_144 {AllowGSYNCCompatible=Off}\"\n")
check("C6a commented-out no-gsync file is not active block", display.xorg_vrr_block()["blocked"] is False)
os.unlink(xorg_dir + "/20-nvidia-no-gsync.conf")

# False Xorg VRR warning removed
d_no_tok = {
    "compositor": False,
    "gsync": {"supported": True, "backend": "nvidia", "on": False},
    "outputs": [{"output": "HDMI-0", "current": {"w": 3840, "h": 2160, "rate": 160.0},
                 "modes": [{"w": 3840, "h": 2160, "rate": 160.0}], "range": (48, 160), "width_mm": 700, "height_mm": 390,
                 "name": "MON", "connection": "HDMI"}],
    "nv": {"CurrentMetaMode": "id=50 :: DPY-0: 3840x2160_160 @3840x2160 +0+0 {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}"},
}
check("C6a no false Xorg VRR warning when AllowGSYNCCompatible=Off absent", display.warnings(d_no_tok) == [], str(display.warnings(d_no_tok)))
t_no_tok = displaypage.lines(d_no_tok)
check("C6a no false 'NO AllowGSYNCCompatible=Off' on metamode line",
      "AllowGSYNCCompatible=Off" not in t_no_tok["metamode"] and "G-SYNC" not in t_no_tok["metamode"], t_no_tok["metamode"])

# Explicit user VRR toggle on Display page (fresh distro, native NVIDIA without `gsync` binary)
gsync_bin = W + "/bin/gsync"
gsync_bak = W + "/bin/gsync.c6a"
if os.path.exists(gsync_bin):
    os.rename(gsync_bin, gsync_bak)
try:
    st = json.loads(json.dumps(fixtures.DISPLAY))
    st["nv"]["AllowGSYNC"] = "1"
    st["nv"]["AllowGSYNCCompatible"] = "1"
    st["nv"]["CurrentMetaMode"] = "id=50 :: DPY-0: 3840x2160_160 @3840x2160 +0+0 {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}"
    fixtures.w(W + "/display.json", json.dumps(st))
    disp_items = {getattr(it, "key", None): it for it in system_pages.display()}
    check("C6a Display page exposes explicit display.vrr toggle", "display.vrr" in disp_items, str(list(disp_items)))
    check("C6a display.vrr reads On", disp_items["display.vrr"].get() is True)
    disp_items["display.vrr"].set(False)
    st_after = json.load(open(W + "/display.json"))
    check("C6a display.vrr toggle Off updates driver & saves user VRR pref",
          st_after["nv"]["AllowGSYNC"] == "0" and display.load_vrr_pref() is False
          and "AllowGSYNCCompatible=Off" in st_after["nv"]["CurrentMetaMode"], str(st_after["nv"]))
    disp_items["display.vrr"].set(True)
    st_after2 = json.load(open(W + "/display.json"))
    check("C6a display.vrr toggle On restores =On & saves True",
          st_after2["nv"]["AllowGSYNC"] == "1" and display.load_vrr_pref() is True
          and "AllowGSYNCCompatible=On" in st_after2["nv"]["CurrentMetaMode"], str(st_after2["nv"]))
    if os.path.exists(display.vrr_pref_file()):
        os.unlink(display.vrr_pref_file())
finally:
    if os.path.exists(gsync_bak) and not os.path.exists(gsync_bin):
        os.rename(gsync_bak, gsync_bin)

# System-level Xorg *no-gsync* block: reflected, never overwritten, never auto-re-enabled
xorg_cfg = xorg_dir + "/20-nvidia-no-gsync.conf"
xorg_body = 'Section "OutputClass"\n    Identifier "nvidia-no-gsync"\n    Option "MetaModes" "HDMI-0: 3840x2160_144 +0+0 {AllowGSYNCCompatible=Off}"\nEndSection\n'
fixtures.w(xorg_cfg, xorg_body)
check("C6a active xorg no-gsync detected", display.xorg_vrr_block()["blocked"] is True)
check("C6a xorg no-gsync active -> metamode_for keeps AllowGSYNCCompatible=Off",
      "AllowGSYNCCompatible=Off" in display.metamode_for(3840, 2160, 144, "HDMI-0"))
disp_blk_items = {getattr(it, "key", None): it for it in system_pages.display()}
check("C6a Display page reflects xorg.conf.d block cleanly",
      "display.vrr" in disp_blk_items and "xorg.conf.d" in (disp_blk_items["display.vrr"].desc or "").lower(),
      disp_blk_items.get("display.vrr") and disp_blk_items["display.vrr"].desc)
disp_blk_items["display.vrr"].set(True)
check("C6a toggling VRR on with xorg no-gsync does NOT modify 20-nvidia-no-gsync.conf and does NOT persist auto-enable pref",
      open(xorg_cfg).read() == xorg_body and display.load_vrr_pref() is None)
disp_blk_items["display.vrr"].set(False)
os.unlink(xorg_cfg)

# Portrait Rotation=... and ViewPortIn preservation in multi-monitor metamode rebuilds + project.py
st_port = json.loads(json.dumps(fixtures.DISPLAY))
st_port.pop("output", None)
st_port["outputs"] = [
    {"output": "HDMI-0", "name": "MAIN", "range": [48, 160], "modes": fixtures.DISPLAY_MODES, "mode": [3840, 2160, 159.98], "pos": [0, 0], "rotation": "normal"},
    {"output": "DP-2", "name": "PORTRAIT", "range": [48, 75], "modes": [[2560, 1440, 60.0], [1920, 1080, 75.0], [1920, 1080, 60.0]],
     "mode": [1920, 1080, 60.0], "pos": [3840, 0], "rotation": "left"},
]
st_port["primary"] = "HDMI-0"
st_port["nv"]["CurrentMetaMode"] = (
    "id=77 :: DPY-0: 3840x2160_160 @3840x2160 +0+0 {ViewPortIn=3840x2160, ViewPortOut=3840x2160+0+0}, "
    "DPY-1: 1920x1080_60 @1080x1920 +3840+0 {ViewPortIn=1080x1920, ViewPortOut=1920x1080+0+0, Rotation=left}"
)
fixtures.w(W + "/display.json", json.dumps(st_port))
rebuilt_p = display._build_nvidia_metamode(display.metamode(), "DP-2", 2560, 1440, 60)
check("C6a portrait Rotation=left and swapped ViewPortIn preserved on resolution change",
      "DPY-1: 2560x1440_60 @1440x2560 +3840+0 {ViewPortIn=1440x2560, ViewPortOut=2560x1440+0+0, Rotation=left}" in rebuilt_p
      and "DPY-0: 3840x2160_160 @3840x2160 +0+0" in rebuilt_p, rebuilt_p)
# Right and inverted rotations
inv_meta = "DPY-0: 1920x1080_60 @1920x1080 +0+0 {ViewPortIn=1920x1080, ViewPortOut=1920x1080+0+0, Rotation=inverted}"
rebuilt_inv = display._build_nvidia_metamode(inv_meta, "HDMI-0", 2560, 1440, 120)
check("C6a Rotation=inverted preserved on mode change",
      "DPY-0: 2560x1440_120 @2560x1440 +0+0 {ViewPortIn=2560x1440, ViewPortOut=2560x1440+0+0, Rotation=inverted}" == rebuilt_inv, rebuilt_inv)

outs_p = display.outputs()
check("C6a parse_xrandr reads rotation='left' from xrandr", outs_p[1]["rotation"] == "left", outs_p[1])
p_ext = project.plan("extend", outs_p, "HDMI-0")
mm_ext = project.metamode_of(p_ext)
check("C6a project.metamode_of preserves portrait Rotation=left and ViewPortIn=1440x2560",
      "DP-2: 2560x1440_60 @1440x2560 +3840+0 {ViewPortIn=1440x2560, ViewPortOut=2560x1440+0+0, Rotation=left}" in mm_ext, mm_ext)
xr_ext = project.xrandr_args_of(p_ext, outs_p, "HDMI-0")
check("C6a project.xrandr_args_of preserves --rotate left", "--rotate" in xr_ext and xr_ext[xr_ext.index("--rotate") + 1] == "left", str(xr_ext))
# Also when portrait monitor is main (extend places secondary at +1080+0, not +1920+0)
outs_pmain = [dict(outs_p[1], primary=True), dict(outs_p[0], primary=False)]
p_main_ext = project.plan("extend", outs_pmain, "DP-2")
check("C6a portrait main monitor extend offsets second screen by portrait width (1080)",
      p_main_ext[1]["x"] == 1080, str(p_main_ext))


# ================================================================ 2. Real HDMI 2.1 SCDC / EDID 0x50 / DSC / Non-NVIDIA
dl_root = W + "/dlroot"
os.environ["NFUA_DISPLAY_DEV_ROOT"] = dl_root
edid_4k = make_edid_hdmi21("U32G4U", max_frl=6, max_tmds_mhz=600, deep_color=True)
pci_dir = dl_root + "/sys/devices/pci0000:00/0000:2b:00.0"
card_dir = pci_dir + "/drm/card1"
conn_dir = card_dir + "/card1-HDMI-A-1"
os.makedirs(conn_dir, exist_ok=True)
os.makedirs(dl_root + "/sys/class/drm", exist_ok=True)
os.makedirs(dl_root + "/dev", exist_ok=True)
os.symlink("../../devices/pci0000:00/0000:2b:00.0/drm/card1/card1-HDMI-A-1", dl_root + "/sys/class/drm/card1-HDMI-A-1")
os.symlink("../../card1", conn_dir + "/device")
os.symlink("../../../0000:2b:00.0", card_dir + "/device")
fixtures.w(conn_dir + "/status", "connected\n")
with open(conn_dir + "/edid", "wb") as f:
    f.write(edid_4k)
# Create GPU-bound i2c-3 (other monitor), i2c-5 (matching EDID), plus unbound i2c-99 and non-GPU SMBus i2c-0
for bnum, bname in ((3, "NVIDIA i2c adapter 1"), (5, "NVIDIA i2c adapter 3")):
    idir = "%s/i2c-%d" % (pci_dir, bnum)
    os.makedirs(idir + "/i2c-dev/i2c-%d" % bnum, exist_ok=True)
    fixtures.w(idir + "/name", bname + "\n")
    fixtures.w("%s/dev/i2c-%d" % (dl_root, bnum), "")
fixtures.w(dl_root + "/dev/i2c-99", "")

# Mock low-level I2C_RDWR ioctl target + os.open for fake dev nodes
_orig_open = os.open
_orig_close = os.close
_orig_rdwr = displaylink._i2c_rdwr_read
_fake_fds = {}
_opened_paths = []
_fake_i2c_map = {
    dl_root + "/dev/i2c-3": {0x50: b"\x00\xff\xff\xff\xff\xff\xff\x00\x99\x99" + b"\x00" * 118},
    dl_root + "/dev/i2c-5": {
        0x50: edid_4k[:128],
        0x54: {0x01: 0x01, 0x31: 0x06, 0x40: 0x1f, 0x50: 0, 0x51: 0x80, 0x52: 0, 0x53: 0x80,
               0x54: 0, 0x55: 0x80, 0x57: 0, 0x58: 0x80, 0x59: 0, 0x5a: 0x80},
    },
}


def _mock_open(path, flags, *a, **kw):
    _opened_paths.append(str(path))
    if str(path) in _fake_i2c_map:
        fd = 9000 + len(_fake_fds)
        _fake_fds[fd] = str(path)
        return fd
    return _orig_open(path, flags, *a, **kw)


def _mock_close(fd):
    if fd in _fake_fds:
        _fake_fds.pop(fd, None)
        return None
    return _orig_close(fd)


def _mock_rdwr(fd, addr, reg, nbytes):
    if fd in _fake_fds:
        dev = _fake_i2c_map[_fake_fds[fd]]
        if addr == 0x50:
            return dev[0x50][reg:reg + nbytes]
        if addr == 0x54:
            regs = dev[0x54]
            return bytes(regs.get(reg + i, 0) for i in range(nbytes))
    return _orig_rdwr(fd, addr, reg, nbytes)


displaylink._i2c_rdwr_read = _mock_rdwr
os.open = _mock_open
os.close = _mock_close
try:
    # 2a) SCDC FRL6 live read at 4K 144Hz (1331.07 MHz) 8 bpc -> 31.95 Gbps < 41.76 Gbps -> Uncompressed
    rep_144_8 = displaylink.inspect(
        [{"output": "HDMI-0", "name": "U32G4U", "current": {"w": 3840, "h": 2160, "rate": 144.0, "pixel_clock_mhz": 1331.07}}],
        {"CurrentColorSpace": "0", "ColorRange": "0", "Dithering": "2", "CurrentDitheringDepth": "2"},
    )
    check("C6a NVIDIA EDID 0x50 bus discovery matched i2c-5 and never touched unbound i2c-99",
          rep_144_8["scdc"] is not None and rep_144_8["scdc"]["frl_code"] == 6
          and not any("i2c-99" in p for p in _opened_paths), (rep_144_8, _opened_paths))
    check("C6a 4K 144Hz 8bpc live FRL6 (31.95 Gbps < 41.76) -> Uncompressed",
          rep_144_8["badge"] == "Uncompressed" and abs(rep_144_8["raw_gbps"] - 31.94568) < 0.05, rep_144_8)

    # 2b) 4K 160Hz (1401.6 MHz) 10 bpc -> 42.05 Gbps > 48 * 0.87 (41.76) -> DSC Active even with FRL6 live!
    rep_160_10 = displaylink.inspect(
        [{"output": "HDMI-0", "name": "U32G4U", "current": {"w": 3840, "h": 2160, "rate": 160.0, "pixel_clock_mhz": 1401.60}}],
        {"CurrentColorSpace": "0", "ColorRange": "0", "Dithering": "2", "CurrentDitheringDepth": "3"},
    )
    check("C6a 4K 160Hz 10bpc (42.05 Gbps > 41.76 Gbps FRL6 payload) -> DSC Active",
          rep_160_10["badge"] == "DSC Active" and rep_160_10["dsc_active"] is True
          and abs(rep_160_10["raw_gbps"] - 42.048) < 0.05, rep_160_10)

    # 2c) Stuck/invalid SCDC 0x54 (e.g. Sink Version 0x41 instead of 0x01) -> rejected cleanly, falls back to EDID caps
    _fake_i2c_map[dl_root + "/dev/i2c-5"][0x54] = {k: 0x41 for k in range(0x60)}
    rep_160_auto = displaylink.inspect(
        [{"output": "HDMI-0", "name": "U32G4U", "current": {"w": 3840, "h": 2160, "rate": 160.0, "pixel_clock_mhz": 1401.60}}],
        {"CurrentColorSpace": "0", "ColorRange": "0", "Dithering": "2", "CurrentDitheringDepth": "0"},
    )
    check("C6a invalid SCDC 0x01=0x41 never reports false Cable Errors",
          rep_160_auto["scdc"] is None and rep_160_auto["badge"] != "Cable Errors", rep_160_auto)
    check("C6a 4K 160Hz Auto depth with scdc=None -> DSC Likely (never green Uncompressed)",
          rep_160_auto["badge"] == "DSC Likely" and rep_160_auto["tone"] == "warn"
          and rep_160_auto["dsc_active"] is True, rep_160_auto)

    # 2d) 4K 144Hz unverified (scdc=None, permission denied or unavailable) -> Unverified Link (never green Uncompressed!)
    rep_144_unver = displaylink.inspect(
        [{"output": "HDMI-0", "name": "U32G4U", "current": {"w": 3840, "h": 2160, "rate": 144.0, "pixel_clock_mhz": 1331.07}}],
        {"CurrentColorSpace": "0", "ColorRange": "0", "Dithering": "2", "CurrentDitheringDepth": "2"},
    )
    check("C6a 4K 144Hz near FRL ceiling with scdc=None -> Unverified Link (not green Uncompressed)",
          rep_144_unver["badge"] == "Unverified Link" and rep_144_unver["tone"] == "warn", rep_144_unver)

    # 2e) 1080p 60Hz (148.5 MHz) with scdc=None -> clearly low bandwidth -> Uncompressed
    rep_1080 = displaylink.inspect(
        [{"output": "HDMI-0", "name": "U32G4U", "current": {"w": 1920, "h": 1080, "rate": 60.0, "pixel_clock_mhz": 148.50}}],
        {"CurrentColorSpace": "0", "ColorRange": "0", "Dithering": "2", "CurrentDitheringDepth": "2"},
    )
    check("C6a 1080p 60Hz low bandwidth with scdc=None -> Uncompressed",
          rep_1080["badge"] == "Uncompressed" and rep_1080["tone"] == "ok", rep_1080)
finally:
    displaylink._i2c_rdwr_read = _orig_rdwr
    os.open = _orig_open
    os.close = _orig_close

# 2f) AMD / Intel / VM display: omit bogus "RGB (assumed) · Unknown" (P2-1)
os.environ["NFUA_DISPLAY_DEV_ROOT"] = W + "/vmroot"
rep_vm = displaylink.inspect(
    [{"output": "Virtual-1", "current": {"w": 1920, "h": 1080, "rate": 60.0, "pixel_clock_mhz": 148.50}, "props": {}}],
    {},
)
check("C6a P2-1 VM/AMD/Intel omits RGB (assumed) and Unknown",
      "RGB (assumed)" not in rep_vm["summary"] and "Unknown" not in rep_vm["summary"]
      and rep_vm["color_space"] == "" and rep_vm["dither_depth"] == "", rep_vm)

# AMD/Intel KMS `max bpc: 10` prop uses real 10 bpc wire depth
rep_amd = displaylink.inspect(
    [{"output": "DP-1", "current": {"w": 3840, "h": 2160, "rate": 160.0, "pixel_clock_mhz": 1401.60}, "props": {"max bpc": "10"}}],
    {},
)
check("C6a KMS max bpc=10 sets bpc=10 and real pixel clock Gbps",
      rep_amd["bpc"] == 10 and rep_amd["dither_depth"] == "10 bpc (max)" and abs(rep_amd["raw_gbps"] - 42.048) < 0.05, rep_amd)
os.environ.pop("NFUA_DISPLAY_DEV_ROOT", None)


# ================================================================ UI setup for Display, Power & Date/Time checks
qapp = appmod.make_app()
# Verify DisplayModeBlock never displays "RGB (assumed)" or "Unknown" on VM/AMD
blk_vm = displaypage.DisplayModeBlock(None)
blk_vm._update_link({"link": rep_vm})
check("C6a P2-1 DisplayModeBlock link_summary omits RGB (assumed) / Unknown",
      "RGB (assumed)" not in blk_vm.link_summary.text() and "Unknown" not in blk_vm.link_summary.text(),
      blk_vm.link_summary.text())
blk_vm.close()


# ================================================================ 3. Laptop Power & Sleep Battery + Lid Dropdowns (P1-8 / P2-2)
POWER_SET = {"button": "ask", "sleep_button": "nothing", "display_off": 10, "display_off_battery": 5,
             "display_method": "dpms", "sleep_after": 30, "sleep_after_battery": 15,
             "lid": "sleep", "lid_battery": "sleep", "wakeup_password": True, "theme": "follow"}
fixtures.hook(W, "nfua-power", POWER_SET, command="nfua-power",
              extra={"can_suspend": "yes", "can_hibernate": "yes", "plan": "balanced"})

# Desktop (no battery): battery/lid controls hidden
ps_dir = W + "/root/sys/class/power_supply"
shutil.rmtree(ps_dir, ignore_errors=True)
check("C6a desktop has_battery() is False", laptop.has_battery() is False)
desk_keys = [getattr(it, "key", None) for it in system_pages.power_sleep()]
check("C6a desktop Power & sleep omits battery/lid dropdowns",
      "power.display_off" in desk_keys and "power.sleep_after" in desk_keys
      and not ({"power.display_off_battery", "power.sleep_after_battery", "power.lid", "power.lid_battery"} & set(desk_keys)),
      str(desk_keys))

# Laptop (BAT0 present): battery display/sleep + lid dropdowns shown & functional
fixtures.w(ps_dir + "/BAT0/type", "Battery\n")
fixtures.w(ps_dir + "/BAT0/status", "Discharging\n")
fixtures.w(ps_dir + "/BAT0/capacity", "80\n")
check("C6a laptop has_battery() is True", laptop.has_battery() is True)
reg = pages.registry()
# Keyword completeness check on laptop registry (pagelist contract)
pl_entries = {e["name"]: e for e in pagelist.entries(reg)}
ps_words = set(pl_entries["powersleep"]["keywords"].split())
missing_kw = []
for it in next(p for c in reg.categories for p in c.pages if p.id == "powersleep").build():
    if it.kind != "note":
        missing_kw += [x for x in pagelist.words(it.label, it.keywords).split() if x not in ps_words]
check("C6a laptop powersleep page keywords match all controls", not missing_kw, str(missing_kw))

win = appmod.SettingsWindow(reg)
win.resize(1130, 800)
win.show()
QTest.qWaitForWindowExposed(win)
win.open_page("powersleep")
QTest.qWait(150)

def pick_combo(key, data):
    iw = win.widget_for(key)
    i = iw.control.findData(data)
    iw.control.setCurrentIndex(i)
    iw.control.activated.emit(i)
    QTest.qWait(100)

for k in ("power.display_off_battery", "power.display_off", "power.sleep_after_battery",
          "power.sleep_after", "power.lid_battery", "power.lid"):
    check("C6a laptop Power & sleep has %s" % k, win.widget_for(k) is not None and win.widget_for(k).control is not None, k)

pick_combo("power.display_off_battery", 3)
pick_combo("power.sleep_after_battery", 10)
pick_combo("power.lid_battery", "hibernate")
pick_combo("power.lid", "nothing")
hk = json.load(open(W + "/hooks/nfua-power.json"))["settings"]
check("C6a laptop Power & sleep dropdowns persist through nfua-power --set",
      hk["display_off_battery"] == 3 and hk["sleep_after_battery"] == 10
      and hk["lid_battery"] == "hibernate" and hk["lid"] == "nothing", str(hk))
shutil.rmtree(ps_dir, ignore_errors=True)


# ================================================================ 4. GeoClue2 D-Bus availability (P2-2 / P1-8)
# Private bus WITHOUT org.freedesktop.GeoClue2 (timedate1 + AccountsService only)
FD = W + "/fakelocale_nogc"
fixtures.w(FD + "/accounts.json", json.dumps({"Language": "en_US", "Languages": [], "FormatsLocale": "en_US.UTF-8"}))
fixtures.w(FD + "/timedate.json", json.dumps({"Timezone": "UTC", "LocalRTC": False, "CanNTP": True, "NTP": True, "NTPSynchronized": True}))
sock_nogc = W + "/run-sysbus-nogc.sock"
xrd_nogc = W + "/run-xdg-nogc"
os.makedirs(xrd_nogc, mode=0o700, exist_ok=True)
bus_env = dict(os.environ, XDG_RUNTIME_DIR=xrd_nogc, QT_NO_XDG_DESKTOP_PORTAL="1")
bus_nogc = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--nopidfile", "--address=unix:path=" + sock_nogc,
                             "--print-address=1"], stdout=subprocess.PIPE, text=True, env=bus_env)
addr_nogc = bus_nogc.stdout.readline().strip()
svc_code = """
import json, os, sys
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
XML = '''<node>
 <interface name="org.freedesktop.timedate1">
  <method name="ListTimezones"><arg type="as" direction="out"/></method>
  <property name="Timezone" type="s" access="read"/>
  <property name="LocalRTC" type="b" access="read"/>
  <property name="CanNTP" type="b" access="read"/>
  <property name="NTP" type="b" access="read"/>
  <property name="NTPSynchronized" type="b" access="read"/>
 </interface>
</node>'''
def call(c, s, p, i, m, par, inv):
    if m == "ListTimezones":
        inv.return_value(GLib.Variant("(as)", (["UTC", "Europe/Kyiv"],)))
def prop(c, s, p, i, n):
    if n == "Timezone": return GLib.Variant("s", "UTC")
    if n in ("CanNTP", "NTP", "NTPSynchronized"): return GLib.Variant("b", True)
    return GLib.Variant("b", False)
node = Gio.DBusNodeInfo.new_for_xml(XML)
conn = Gio.DBusConnection.new_for_address_sync(sys.argv[1], Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
conn.register_object("/org/freedesktop/timedate1", node.interfaces[0], call, prop, None)
Gio.bus_own_name_on_connection(conn, "org.freedesktop.timedate1", Gio.BusNameOwnerFlags.NONE, lambda *a: print("ready", flush=True), None)
GLib.MainLoop().run()
"""
svc_nogc = subprocess.Popen([sys.executable, "-c", svc_code, addr_nogc], stdout=subprocess.PIPE, text=True, env=bus_env)
assert svc_nogc.stdout.readline().strip() == "ready"
orig_sysbus = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS")
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = addr_nogc
try:
    check("C6a geoclue_available() is False when org.freedesktop.GeoClue2 absent on D-Bus",
          timedate.geoclue_available() is False)
    try:
        timedate.locate(timeout=2)
        loc_err = ""
    except timedate.TimeError as e:
        loc_err = str(e)
    check("C6a timedate.locate fails cleanly when GeoClue2 absent", "GeoClue2" in loc_err, loc_err)

    # Even if datetime.json had auto_timezone=true, DateTimeWidget disables toggle and keeps zone enabled
    timedate.set_auto_timezone(True)
    win.open_page("dateandtime")
    QTest.qWait(150)
    dw = win.widget_for("datetime").control
    check("C6a DateTimeWidget disables auto-timezone toggle with informative note when GeoClue2 absent",
          not dw.auto.isEnabled() and not dw.auto.isChecked() and dw.zone.isEnabled()
          and "GeoClue2" in dw.auto_note.text(),
          (dw.auto.isEnabled(), dw.auto.isChecked(), dw.zone.isEnabled(), dw.auto_note.text()))
    dw.flip_auto(True)
    check("C6a flip_auto(True) when GeoClue2 absent keeps toggle off & disabled",
          not dw.auto.isEnabled() and not dw.auto.isChecked() and "GeoClue2" in dw.auto_note.text(), dw.auto_note.text())
    timedate.set_auto_timezone(False)
finally:
    if orig_sysbus is not None:
        os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = orig_sysbus
    else:
        os.environ.pop("DBUS_SYSTEM_BUS_ADDRESS", None)
    svc_nogc.kill()
    bus_nogc.kill()

for w2 in QApplication.topLevelWidgets():
    w2.close()
    w2.deleteLater()
print("wavec6a: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
QTest.qWait(100)
leave.leave(1 if fails else 0, threads=appmod.page_workers())
