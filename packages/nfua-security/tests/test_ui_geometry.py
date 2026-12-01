"""Offscreen 150% / 200% geometry + no-button-clipping + M-138 scaling + run.py launch smoke tests (M-151, M-152).

Run through the suite (nfua_noscreen): never touches :0, the real home or the real system."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))

from nfua_security import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402

testing.require_harness()
for _k in automation.keys():
    os.environ.pop(_k, None)

import standins  # noqa: E402


def _probe_env(work, scale_str):
    w = standins.World(work)
    env = w.env("mixed")
    env["PATH"] = env["PATH"] + ":/usr/bin:/bin"
    env.update(
        QT_QPA_PLATFORM="offscreen",
        QT_SCREEN_SCALE_FACTORS=str(scale_str),
        QT_NO_XDG_DESKTOP_PORTAL="1",
        DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent/nfua-common-no-bus",
        XDG_RUNTIME_DIR=os.path.join(work, "run"),
        NFUA_SECURITY_TEST="1",
        NFUA_SECURITY_OPENED=os.path.join(work, "opened.jsonl"),
        NFUA_SECURITY_TIMEOUT="5",
        NFUA_SHELL_THEME="dark",
        NFUA_HARNESS=os.environ.get("NFUA_HARNESS", "test_ui_geometry"),
        NFUA_COMMON=os.environ["NFUA_COMMON"],
    )
    os.makedirs(env["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)
    for k in ("QT_SCALE_FACTOR", "QT_ENABLE_HIGHDPI_SCALING", "NFUA_SECURITY_SCALE",
              "DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORMTHEME"):
        env.pop(k, None)
    return env


def _run_probe(scale_str):
    from PyQt6.QtCore import QEventLoop, QTimer
    from PyQt6.QtWidgets import QLabel, QPushButton
    from nfua_security import checks, probes
    from nfua_security.ui import app as appmod

    app, win = appmod.build()
    win.show()

    def spin(ms=60):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    tiles = checks.run_all(probe=probes.Probe())
    # Inject synthetic WARN/OFF/BAD variants so every tightened CTA label is tested on a Home tile.
    extra_tiles = {
        "firewall": checks.tile("firewall", checks.WARN, "Off", fix=checks.action("Turn on Firewall", "nfua-firewall", "--page", "onoff")),
        "updates": checks.tile("updates", checks.WARN, "14 security updates waiting", fix=checks.action("App Installer", "nfua-install", "--page", "updates")),
        "restore": checks.tile("restore", checks.WARN, "System protection is off", fix=checks.action("System Protection", "nfua-sysprop", "--tab", "protection")),
        "backup": checks.tile("backup", checks.WARN, "Last backup was 20 days ago", fix=checks.action("Backup and Restore", "nfua-backup")),
        "account": checks.tile("account", checks.OFF, "Automatic sign-in on (optional)", fix=checks.action("Sign-in options", "nfua-settings", "--page", "signin")),
        "firmware": checks.tile("firmware", checks.WARN, "1 firmware update available", fix=checks.action("Device Manager", "nfua-devmgr", "--view", "drivers")),
        "antivirus": checks.tile("antivirus", checks.OFF, "None installed (optional)", fix=checks.action("Install ClamAV", "nfua-install", "--page", "browse", "--package", "clamav")),
        "mitigations": checks.tile("mitigations", checks.OFF, "Off (max performance mode)", fix=checks.action("Performance", "nfua-settings", "--page", "performance")),
    }
    win.checking = False
    for tl in tiles:
        tl = extra_tiles.get(tl["id"], tl)
        win.tiles[tl["id"]] = tl
        win.tiles_w[tl["id"]].show_tile(tl)
    win.lay_tiles(appmod.COLUMNS, force=True)
    win.show_headline()
    spin(80)

    def check_btn(btn, ctx):
        return {
            "ctx": ctx,
            "text": btn.text(),
            "hint_w": btn.sizeHint().width(),
            "width": btn.width(),
            "hint_h": btn.sizeHint().height(),
            "height": btn.height(),
        }

    layouts = []
    for logical_w, want_cols in ((appmod.WIN_DEFAULT_W, 3), (920, 2), (700, 1), (appmod.WIN_DEFAULT_W, 3)):
        win.resize(win.lk.px(logical_w), win.lk.px(appmod.WIN_DEFAULT_H))
        spin(100)
        tile_widths = {a: win.tiles_w[a].width() for a in checks.ORDER}
        btns = []
        for b in (win.again, win.theme_btn, win.about_btn):
            if b.isVisible():
                btns.append(check_btn(b, "hdr@%d" % logical_w))
        for a, tw in win.tiles_w.items():
            for b in (tw.button, tw.dismiss_btn):
                if b.isVisible():
                    btns.append(check_btn(b, "tile:%s@%d" % (a, logical_w)))
        layouts.append({
            "logical_w": logical_w,
            "want_cols": want_cols,
            "cols": win.columns,
            "hbar": win.home_scroll.horizontalScrollBar().isVisible(),
            "tile_widths": tile_widths,
            "buttons": btns,
        })

    # Also test remaining CTA labels ("Set up a backup", "Set a password", "Install fwupd", "NFUA Firewall", "User Accounts")
    alt_ctas = [
        ("firewall", checks.WARN, checks.action("NFUA Firewall", "nfua-firewall", "--page", "onoff")),
        ("backup", checks.WARN, checks.action("Set up a backup", "nfua-backup")),
        ("account", checks.BAD, checks.action("Set a password", "nfua-accounts", "--page", "password")),
        ("firmware", checks.OFF, checks.action("Install fwupd", "nfua-install", "--page", "browse", "--package", "fwupd")),
        ("account", checks.WARN, checks.action("User Accounts", "nfua-accounts")),
    ]
    alt_btns = []
    win.resize(win.lk.px(appmod.WIN_DEFAULT_W), win.lk.px(appmod.WIN_DEFAULT_H))
    spin(80)
    for a, st, fx in alt_ctas:
        tl = checks.tile(a, st, "Test status", fix=fx)
        win.tiles[a] = tl
        win.tiles_w[a].show_tile(tl)
        spin(40)
        for b in (win.tiles_w[a].button, win.tiles_w[a].dismiss_btn):
            if b.isVisible():
                alt_btns.append(check_btn(b, "alt:%s:%s" % (a, fx["label"])))

    area_btns = []
    for a in checks.ORDER:
        win.go(a)
        spin(40)
        for b in win.area_scroll.findChildren(QPushButton):
            if b.isVisible() and b.objectName() in ("fix", "dismissBtn"):
                area_btns.append(check_btn(b, "area:%s" % a))
    win.go("home")
    spin(40)

    home_labels = [lb.text() for lb in win.home_scroll.findChildren(QLabel) if lb.isVisible()]
    out = {
        "dpr": app.devicePixelRatio(),
        "lk_s": win.lk.s,
        "min_tile_px": win.lk.px(appmod.TILE_MIN_W),
        "layouts": layouts,
        "alt_btns": alt_btns,
        "area_btns": area_btns,
        "has_escaped_heading": "Security && system checks" in home_labels,
        "unescaped_labels": [tx for tx in home_labels if "&&" not in tx and "&" in tx],
    }
    print(json.dumps(out))
    return 0


def _main():
    from nfua_common.testing.check import Checks
    t = Checks("ui-geometry")
    work = tempfile.mkdtemp(prefix="nfua-security-geom-")
    try:
        for scale_str in ("1.5", "2"):
            s_work = os.path.join(work, "probe-" + scale_str)
            os.makedirs(s_work, exist_ok=True)
            env = _probe_env(s_work, scale_str)
            p = subprocess.run([sys.executable, __file__, "--probe"], env=env,
                               capture_output=True, text=True, timeout=60)
            t.eq(p.returncode, 0, "offscreen probe at %s%% exited cleanly" % int(float(scale_str) * 100), p.stderr)
            data = json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}
            t.eq(data.get("dpr"), 1.0, "M-138: %s%% Qt devicePixelRatio is 1.0 (no double scaling)" % int(float(scale_str) * 100))
            t.eq(data.get("lk_s"), float(scale_str), "M-138: %s%% Look scale matches QT_SCREEN_SCALE_FACTORS" % int(float(scale_str) * 100))
            t.ok(data.get("has_escaped_heading"), "%s%% home heading uses escaped 'Security && system checks'" % int(float(scale_str) * 100))
            t.eq(data.get("unescaped_labels"), [], "%s%% no unescaped ampersands in home labels" % int(float(scale_str) * 100))

            min_px = data.get("min_tile_px", 0)
            for lay in data.get("layouts", []):
                lw = lay["logical_w"]
                t.eq(lay["cols"], lay["want_cols"], "%s%% width %d -> %d columns" % (int(float(scale_str) * 100), lw, lay["want_cols"]))
                t.ok(not lay["hbar"], "%s%% width %d has no horizontal scrollbar" % (int(float(scale_str) * 100), lw))
                too_narrow = {a: w for a, w in lay["tile_widths"].items() if w < min_px}
                t.eq(too_narrow, {}, "%s%% width %d all tiles >= %d px" % (int(float(scale_str) * 100), lw, min_px))
                clipped = [b for b in lay["buttons"] if b["hint_w"] > b["width"] or b["hint_h"] > b["height"]]
                t.eq(clipped, [], "%s%% width %d zero clipped tile/header buttons" % (int(float(scale_str) * 100), lw))
                t.ok(len(lay["buttons"]) >= 11, "%s%% width %d checked all visible buttons (%d)" % (int(float(scale_str) * 100), lw, len(lay["buttons"])))

            alt_clipped = [b for b in data.get("alt_btns", []) if b["hint_w"] > b["width"] or b["hint_h"] > b["height"]]
            t.eq(alt_clipped, [], "%s%% zero clipped alternate CTA buttons" % int(float(scale_str) * 100))
            area_clipped = [b for b in data.get("area_btns", []) if b["hint_w"] > b["width"] or b["hint_h"] > b["height"]]
            t.eq(area_clipped, [], "%s%% zero clipped area-page CTA buttons" % int(float(scale_str) * 100))

        # Offscreen run.py launch smoke test (M-152) at 150% and 200%
        run_py = os.path.join(HERE, "run.py")
        for scale_str in ("1.5", "2"):
            r_work = os.path.join(work, "smoke-" + scale_str)
            os.makedirs(r_work, exist_ok=True)
            env = _probe_env(r_work, scale_str)
            log_path = os.path.join(r_work, "app.log")
            proc = subprocess.Popen([sys.executable, run_py], env=env,
                                    stdout=subprocess.DEVNULL, stderr=open(log_path, "w"))
            try:
                st = {}
                deadline = time.monotonic() + 20.0
                while time.monotonic() < deadline:
                    q = subprocess.run([sys.executable, run_py, "--status"], env=env,
                                       capture_output=True, text=True, timeout=10)
                    try:
                        st = json.loads(q.stdout)
                    except ValueError:
                        st = {}
                    if st.get("running") and st.get("painted") and not st.get("checking") and len(st.get("tiles", {})) == 10:
                        break
                    time.sleep(0.1)
                t.ok(st.get("running") and st.get("painted"), "M-152: run.py offscreen launch painted at %s%%" % int(float(scale_str) * 100), st)
                t.eq(len(st.get("tiles", {})), 10, "M-152: run.py checked all 10 areas at %s%%" % int(float(scale_str) * 100))
                q_rc = subprocess.run([sys.executable, run_py, "--quit"], env=env,
                                      capture_output=True, text=True, timeout=10).returncode
                t.eq(q_rc, 0, "M-152: run.py --quit at %s%%" % int(float(scale_str) * 100))
                try:
                    rc = proc.wait(10)
                except subprocess.TimeoutExpired:
                    rc = None
                t.eq(rc, 0, "M-152: run.py exited cleanly at %s%%" % int(float(scale_str) * 100))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(5)
            log = open(log_path).read() if os.path.exists(log_path) else ""
            t.ok("Traceback" not in log, "M-152: no traceback in run.py stderr at %s%%" % int(float(scale_str) * 100), log[-500:])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return t.finish()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        sys.exit(_run_probe(os.environ.get("QT_SCREEN_SCALE_FACTORS", "2")))
    sys.exit(_main())
