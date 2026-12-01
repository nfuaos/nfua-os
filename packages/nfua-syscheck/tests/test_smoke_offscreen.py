#!/usr/bin/env python3
"""M-152 & M-138 offscreen real-entrypoint smoke and no-double-scaling tests for nfua-syscheck."""
import json
import os
import subprocess
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_syscheck import wire  # noqa: E402,F401
from nfua_common.testing import offscreen  # noqa: E402

TMP = offscreen.setup(app="nfua-syscheck", model="B")

from nfua_syscheck import APP  # noqa: E402
from nfua_common import instance  # noqa: E402
from nfua_common.testing import qt_exit  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("smoke offscreen")


def _make_sysroot(base_dir):
    for rel, txt in (
        ("/proc/uptime", "3600.0 0.0\n"),
        ("/proc/vmstat", "oom_kill 0\n"),
        ("/proc/meminfo", "MemTotal:       16384000 kB\nMemAvailable:    8192000 kB\n"),
        ("/proc/net/route", "Iface\tDestination\tGateway\tFlags\neth0\t00000000\t010200C0\t0003\n"),
        ("/etc/resolv.conf", "nameserver 192.0.2.53\n"),
        ("/sys/class/net/eth0/operstate", "up\n"),
        ("/run/user/1000/syscheck_audio_sink", "alsa_output.pci-0000_00_1f.3.analog-stereo\n"),
    ):
        p = os.path.join(base_dir, rel.lstrip("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(txt)


def _launch_entrypoint_smoke(scale_str, use_cli_quit=False):
    with tempfile.TemporaryDirectory(prefix="nfua-sc-smoke-") as td:
        sr = os.path.join(td, "sysroot")
        rt = os.path.join(td, "run")
        hm = os.path.join(td, "home")
        os.makedirs(rt, mode=0o700, exist_ok=True)
        os.makedirs(hm, exist_ok=True)
        _make_sysroot(sr)

        env = dict(os.environ)
        for k in ("DISPLAY", "WAYLAND_DISPLAY", "QT_SCALE_FACTOR", "QT_ENABLE_HIGHDPI_SCALING",
                  "NFUA_SYSCHECK_SCALE", "NFUA_COMMON_ENV_SAVED"):
            env.pop(k, None)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["QT_SCREEN_SCALE_FACTORS"] = scale_str
        env["HOME"] = hm
        env["XDG_CONFIG_HOME"] = os.path.join(hm, ".config")
        env["XDG_CACHE_HOME"] = os.path.join(hm, ".cache")
        env["XDG_DATA_HOME"] = os.path.join(hm, ".local", "share")
        env["XDG_STATE_HOME"] = os.path.join(hm, ".local", "state")
        env["XDG_RUNTIME_DIR"] = rt
        env["NFUA_SYSROOT"] = sr

        sock = os.path.join(rt, "%s-%d.sock" % (APP, os.getuid()))
        proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "run.py"), "--tab", "2"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        status = None
        try:
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                rep = instance.ask(sock, "STATUS", timeout=0.4)
                if rep:
                    try:
                        status = json.loads(rep)
                        if status.get("visible"):
                            break
                    except ValueError:
                        pass
                time.sleep(0.05)

            t.ok(status is not None and status.get("visible") is True,
                 "M-152 run.py (%sx) starts GUI cleanly without NameError" % scale_str, status)
            if status is not None:
                t.eq(status.get("tab"), 2, "run.py --tab 2 selects tab 2 (%sx)" % scale_str)

            if use_cli_quit:
                rq = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--quit"],
                                    env=env, capture_output=True, text=True, timeout=5)
                t.eq(rq.returncode, 0, "run.py --quit exits 0 (%sx)" % scale_str, rq.stderr)
            else:
                qrep = instance.ask(sock, "QUIT", timeout=2.0)
                t.eq(qrep, "OK", "socket QUIT acknowledged (%sx)" % scale_str)

            out, err = proc.communicate(timeout=8)
        except Exception:
            proc.kill()
            out, err = proc.communicate(timeout=3)
            raise
        t.eq(proc.returncode, 0, "run.py exits 0 cleanly (%sx)" % scale_str, err or out)
        t.ok("NameError" not in err and "Traceback" not in err,
             "run.py stderr has no NameError or Traceback (%sx)" % scale_str, err)


def sec_entrypoint_smoke():
    _launch_entrypoint_smoke("1", use_cli_quit=False)
    _launch_entrypoint_smoke("1.5", use_cli_quit=False)
    _launch_entrypoint_smoke("2", use_cli_quit=True)


def sec_scaling_and_no_double_scale():
    from PyQt6.QtGui import QImage
    from PyQt6.QtWidgets import QApplication, QLabel, QPushButton
    from nfua_syscheck.ui import app as ui_app, look

    # 1. Verify Look never double-scales when Qt DPR > 1.0
    lk_dpr2 = look.Look(2.0, dpr=2.0)
    t.eq(lk_dpr2.s, 1.0, "M-138: Look(2.0, dpr=2.0) does not double-scale")
    t.eq(lk_dpr2.px(20), 20, "M-138: Look.px(20) stays un-multiplied logical px when Qt DPR=2.0")

    lk_dpr15 = look.Look(1.5, dpr=1.5)
    t.eq(lk_dpr15.s, 1.0, "M-138: Look(1.5, dpr=1.5) does not double-scale")

    # 2. Verify build() keeps Qt DPR=1.0 and scales metrics once without double-scaling
    sr_tmp = tempfile.TemporaryDirectory(prefix="nfua-sc-ui-sr-")
    _make_sysroot(sr_tmp.name)
    old_sr = os.environ.get("NFUA_SYSROOT")
    os.environ["NFUA_SYSROOT"] = sr_tmp.name
    try:
        for sf in (1.0, 1.5, 2.0):
            os.environ["NFUA_SYSCHECK_SCALE"] = str(sf)
            qa, win = ui_app.build(scale_factor=sf, initial_tab=0)
            t.eq(qa.devicePixelRatio(), 1.0, "M-138: build() keeps Qt DPR=1.0 (%sx)" % sf)
            t.eq(win.lk.s, sf, "M-138: Look scale matches %sx" % sf)
            t.eq(qa.font().pixelSize(), win.lk.px(12), "M-138: app font pixelSize scaled once at %sx" % sf)
            t.ok(win.btn_close_proc.sizeHint().width() >= win.lk.px(120),
                 "M-138: button sizeHint scales proportionally at %sx" % sf,
                 (win.btn_close_proc.sizeHint().width(), win.lk.px(120)))
            row_hs = [win.nav.visualItemRect(win.nav.item(i)).height() for i in range(win.nav.count())]
            t.ok(all(h >= win.lk.px(38) for h in row_hs),
                 "M-192: sidebar row height >= 38 logical px at %sx" % sf, (row_hs, win.lk.px(38)))
            t.ok(all(not win.nav.item(i).icon().isNull() for i in range(win.nav.count())),
                 "M-192: sidebar icons loaded at %sx" % sf)
            win.close()
            QApplication.processEvents()

        # Verify _SafeMnemonicStyle installed by build() does not swallow '&' in QLabel or escaped QPushButton
        def _render(w):
            w.resize(260, 44)
            img = QImage(260, 44, QImage.Format.Format_ARGB32)
            img.fill(0)
            w.render(img)
            return img

        l_amp = ui_app._plain_label("Audio & Network", "h1", wrap=False)
        l_sp = ui_app._plain_label("Audio  Network", "h1", wrap=False)
        t.ok(_render(l_amp) != _render(l_sp), "M-192: QLabel heading renders '&' without mnemonic swallowing")
        b_amp = QPushButton("Check SMART && Packages")
        b_sp = QPushButton("Check SMART  Packages")
        t.ok(_render(b_amp) != _render(b_sp), "M-192: QPushButton renders escaped '&&' as '&'")
    finally:
        if old_sr is None:
            os.environ.pop("NFUA_SYSROOT", None)
        else:
            os.environ["NFUA_SYSROOT"] = old_sr
        sr_tmp.cleanup()


t.section(sec_entrypoint_smoke)
t.section(sec_scaling_and_no_double_scale)
qt_exit(t)
