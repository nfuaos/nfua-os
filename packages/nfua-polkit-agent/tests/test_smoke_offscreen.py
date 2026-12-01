#!/usr/bin/env python3
"""M-138 & M-152 offscreen scaling, geometry proportion, and `run.py` launch smoke tests."""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(TESTS, "fakes"))

from nfua_polkit_agent import wire  # noqa: E402,F401
from nfua_common import instance  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402


def _clean_offscreen_env(home_dir, runtime_dir, scale_str):
    env = dict(os.environ)
    for k in (
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "QT_SCALE_FACTOR",
        "QT_ENABLE_HIGHDPI_SCALING",
        "QT_AUTO_SCREEN_SCALE_FACTOR",
        "NFUA_POLKIT_AGENT_SCALE",
        "NFUA_COMMON_ENV_SAVED",
        "SESSION_MANAGER",
        "DBUS_SESSION_BUS_ADDRESS",
        "DBUS_SESSION_BUS_PID",
    ):
        env.pop(k, None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_SCREEN_SCALE_FACTORS"] = scale_str
    env["QT_NO_XDG_DESKTOP_PORTAL"] = "1"
    env["HOME"] = home_dir
    env["XDG_CONFIG_HOME"] = os.path.join(home_dir, ".config")
    env["XDG_CACHE_HOME"] = os.path.join(home_dir, ".cache")
    env["XDG_DATA_HOME"] = os.path.join(home_dir, ".local", "share")
    env["XDG_STATE_HOME"] = os.path.join(home_dir, ".local", "state")
    env["XDG_RUNTIME_DIR"] = runtime_dir
    env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nonexistent/nfua-polkit-smoke"
    for d in (
        env["HOME"],
        env["XDG_CONFIG_HOME"],
        env["XDG_CACHE_HOME"],
        env["XDG_DATA_HOME"],
        env["XDG_STATE_HOME"],
        env["XDG_RUNTIME_DIR"],
    ):
        os.makedirs(d, exist_ok=True)
    os.chmod(env["XDG_RUNTIME_DIR"], 0o700)
    return env


def _probe_geometry_worker(scale_str):
    """Run inside a clean subprocess with QT_SCREEN_SCALE_FACTORS=scale_str."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import QApplication, QLabel
    from nfua_common.qt import mode as qmode, widgets
    from nfua_common.testing import clipcheck, qt_exit
    from nfua_polkit_agent import APP, agent
    from nfua_polkit_agent.ui import dialog, look

    t = Checks("offscreen %sx" % scale_str)
    with widgets.plain_platform_theme(drop_gl=True):
        qa = QApplication([APP])
    qa.setApplicationName(APP)

    expected_dpr = float(scale_str)
    t.eq(qa.devicePixelRatio(), expected_dpr, "Qt Model A DPR matches %sx" % scale_str)

    lk = look.Look(expected_dpr)
    t.eq(lk.s, 1.0, "Look keeps Model A logical scale 1.0 at %sx" % scale_str)
    t.eq(lk.px(420), 420, "Look.px(420) stays 420 logical px at %sx" % scale_str)
    qa.setFont(lk.font())

    c = look.table("dark")
    look.use("dark", c)
    qa.setPalette(qmode.palette("apps", "dark", c))
    qa.setStyleSheet(lk.qss())

    uid = os.getuid()
    req_std = agent.AuthRequest(
        action_id="io.github.nfuaos.settings.apply",
        message="Authentication is required to apply system configuration changes",
        icon_name="preferences-system",
        details={"program": "/usr/bin/nfua-settings", "unit": "system-tuning"},
        cookie="smoke-std",
        identities=[("unix-user", {"uid": uid})],
        invocation=None,
    )
    req_dst = agent.AuthRequest(
        action_id="io.github.nfuaos.diskmgmt.format",
        message="Format partition /dev/nvme0n1p3 as ext4 (all existing data on this volume will be erased)",
        icon_name="drive-harddisk",
        details={"program": "/usr/bin/nfua-diskmgmt", "device": "/dev/nvme0n1p3"},
        cookie="smoke-dst",
        identities=[("unix-user", {"uid": uid}), ("unix-user", {"uid": 0})],
        invocation=None,
    )

    for variant, req in (("standard", req_std), ("destructive", req_dst)):
        for font_name in (None, "Liberation Sans"):
            orig_font = qa.font()
            if font_name:
                f = QFont(orig_font)
                f.setFamily(font_name)
                qa.setFont(f)
            try:
                dlg = dialog.PolkitAuthDialog(lk, req, demo=True)
                dlg.show()
                QApplication.processEvents()

                tag = "%sx %s %s" % (scale_str, variant, font_name or "default")
                t.ok(418 <= dlg.width() <= 450, "%s: width ~420 logical px (got %d)" % (tag, dlg.width()), dlg.width())
                t.ok(dlg.banner.height() <= 80, "%s: compact banner height <= 80 (got %d)" % (tag, dlg.banner.height()))
                t.eq(dlg.secret_input.height(), 32, "%s: secret_input height == 32" % tag)
                t.eq(dlg.eye_btn.height(), 32, "%s: eye_btn height == 32" % tag)
                t.eq(dlg.kbd_pill.height(), 32, "%s: kbd_pill height == 32" % tag)
                t.ok(30 <= dlg.cancel_btn.height() <= 32, "%s: cancel_btn height 30-32 (got %d)" % (tag, dlg.cancel_btn.height()))
                t.ok(30 <= dlg.approve_btn.height() <= 32, "%s: approve_btn height 30-32 (got %d)" % (tag, dlg.approve_btn.height()))
                t.eq(dlg.cancel_btn.height(), dlg.approve_btn.height(), "%s: Cancel/Approve heights equal" % tag)

                # Non-overlapping bounds
                t.ok(dlg.banner.geometry().bottom() < dlg.card.geometry().top(), "%s: banner above card" % tag)
                t.ok(dlg.card.geometry().bottom() < dlg.prompt_label.geometry().top(), "%s: card above prompt" % tag)
                t.ok(dlg.secret_input.geometry().right() < dlg.eye_btn.geometry().left(), "%s: input left of eyeBtn" % tag)
                t.ok(dlg.eye_btn.geometry().right() < dlg.kbd_pill.geometry().left(), "%s: eyeBtn left of kbdPill" % tag)
                t.ok(dlg.cancel_btn.geometry().right() < dlg.approve_btn.geometry().left(), "%s: cancel left of approve" % tag)

                bad = clipcheck.find_clipped(dlg, tolerance_px=1, include_labels=True)
                t.eq(bad, [], "%s: zero clipped controls/labels (collapsed)" % tag, bad)

                dlg.details_btn.setChecked(True)
                QApplication.processEvents()
                bad_exp = clipcheck.find_clipped(dlg, tolerance_px=1, include_labels=True)
                t.eq(bad_exp, [], "%s: zero clipped controls/labels (Details expanded)" % tag, bad_exp)

                dlg.close()
                dlg.deleteLater()
                QApplication.processEvents()
            finally:
                qa.setFont(orig_font)

    # PlainText enforcement on untrusted/dynamic QLabels (HTML payload injection regression)
    html_payload = "<img src=x><b>Alert</b>"
    req_html = agent.AuthRequest(
        action_id="io.github.nfuaos.settings.apply",
        message=html_payload,
        icon_name="preferences-system",
        details={"program": "/usr/bin/<b>evil</b>", "target": html_payload},
        cookie="smoke-html",
        identities=[("unix-user", {"uid": uid})],
        invocation=None,
    )
    hdlg = dialog.PolkitAuthDialog(lk, req_html, demo=True)
    hdlg._on_pam_prompt(False, html_payload)
    hdlg._on_pam_error(html_payload)
    hdlg._on_pam_info(html_payload)
    detail_labels = hdlg.details_pane.findChildren(QLabel)
    t.ok(len(detail_labels) >= 2, "%sx HTML test: detail labels populated" % scale_str)
    for wname, lbl in [
        ("app_badge", hdlg.app_badge),
        ("msg_label", hdlg.msg_label),
        ("identity_label", hdlg.identity_label),
        ("prompt_label", hdlg.prompt_label),
        ("error_banner", hdlg.error_banner),
        ("info_banner", hdlg.info_banner),
    ]:
        t.eq(lbl.textFormat(), Qt.TextFormat.PlainText, "%sx %s uses PlainText" % (scale_str, wname))
    t.ok(all(dl.textFormat() == Qt.TextFormat.PlainText for dl in detail_labels),
         "%sx detail key/value labels use PlainText" % scale_str)
    t.eq(hdlg.msg_label.text(), html_payload, "%sx msg_label keeps HTML payload literal" % scale_str)
    t.eq(hdlg.error_banner.text(), html_payload, "%sx error_banner keeps HTML payload literal" % scale_str)
    hdlg.close()
    hdlg.deleteLater()
    QApplication.processEvents()

    # X-1 / J-4: polkit.message, requester executable (/proc/<pid>/exe), and pkexec command-line rendering
    req_x1 = agent.AuthRequest(
        action_id="org.freedesktop.policykit.exec",
        message="Authentication is required to run a program as another user",
        icon_name="preferences-system",
        details={
            "program": "/usr/bin/env",
            "command-line": "/usr/bin/env FOO=1 /usr/local/bin/example-tool --apply",
            "polkit.message": "Run example-tool as administrator",
            "polkit.subject-pid": str(os.getpid()),
        },
        cookie="smoke-x1",
        identities=[("unix-user", {"uid": uid})],
        invocation=None,
    )
    xdlg = dialog.PolkitAuthDialog(lk, req_x1, demo=True)
    xdlg.show()
    QApplication.processEvents()
    t.eq(xdlg.app_badge.text(), "EXAMPLE-TOOL", "%sx X-1 unwraps pkexec env in app_badge" % scale_str)
    t.eq(xdlg.msg_label.text(), "Run example-tool as administrator", "%sx X-1 promotes polkit.message over generic prompt" % scale_str)
    t.ok(xdlg.requester_label is not None and os.path.realpath(sys.executable) in xdlg.requester_label.text(), "%sx X-1 shows requester /proc/<pid>/exe" % scale_str)
    t.ok(xdlg.command_label is not None and "/usr/local/bin/example-tool --apply" in xdlg.command_label.text(), "%sx X-1 shows full pkexec command" % scale_str)
    t.eq(xdlg.requester_label.textFormat(), Qt.TextFormat.PlainText, "%sx requester_label uses PlainText" % scale_str)
    t.eq(xdlg.command_label.textFormat(), Qt.TextFormat.PlainText, "%sx command_label uses PlainText" % scale_str)
    bad_x1 = clipcheck.find_clipped(xdlg, tolerance_px=1, include_labels=True)
    t.eq(bad_x1, [], "%sx X-1 dialog has zero clipped controls/labels" % scale_str, bad_x1)
    xdlg.close()
    xdlg.deleteLater()
    QApplication.processEvents()

    qt_exit(t)


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker":
        _probe_geometry_worker(sys.argv[2])
        return

    t = Checks("smoke offscreen")

    # 1. M-152 CLI smoke checks (--help, --version, --status)
    with tempfile.TemporaryDirectory(prefix="nfua-polkit-smoke-") as work:
        env = _clean_offscreen_env(os.path.join(work, "home"), os.path.join(work, "run"), "2")

        r_help = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--help"], env=env, capture_output=True, text=True, timeout=5)
        t.eq(r_help.returncode, 0, "run.py --help exits 0", r_help.stderr)
        t.ok("--daemon" in r_help.stdout and "--demo" in r_help.stdout, "run.py --help lists flags")

        r_ver = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--version"], env=env, capture_output=True, text=True, timeout=5)
        t.eq(r_ver.returncode, 0, "run.py --version exits 0", r_ver.stderr)
        t.ok("nfua-polkit-agent" in r_ver.stdout, "run.py --version prints app name")

        r_st = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--status"], env=env, capture_output=True, text=True, timeout=5)
        t.eq(r_st.returncode, 0, "run.py --status exits 0", r_st.stderr)
        t.eq(json.loads(r_st.stdout).get("running"), False, "run.py --status reports stopped JSON")

        # 2. M-152 run.py --demo offscreen launch smoke across 1x, 1.5x, 2x
        for scale_str, extra in (("1", []), ("1.5", []), ("2", ["--destructive"])):
            senv = _clean_offscreen_env(os.path.join(work, "h-" + scale_str), os.path.join(work, "r-" + scale_str), scale_str)
            proc = subprocess.Popen(
                [sys.executable, os.path.join(ROOT, "run.py"), "--demo"] + extra,
                env=senv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            time.sleep(0.55)
            alive = proc.poll() is None
            t.ok(alive, "run.py --demo stays running offscreen at %sx" % scale_str)
            proc.terminate()
            _out, err = proc.communicate(timeout=5)
            t.ok("NameError" not in err and "Traceback" not in err, "run.py --demo clean stderr at %sx" % scale_str, err)

    # 3. M-138 offscreen geometry & proportion regression at 100%, 150%, 200% DPR
    for scale_str in ("1", "1.5", "2"):
        with tempfile.TemporaryDirectory(prefix="nfua-polkit-prop-") as wdir:
            penv = _clean_offscreen_env(os.path.join(wdir, "home"), os.path.join(wdir, "run"), scale_str)
            r = subprocess.run(
                [sys.executable, os.path.realpath(__file__), "--worker", scale_str],
                env=penv,
                capture_output=True,
                text=True,
                timeout=30,
            )
            t.eq(r.returncode, 0, "offscreen proportion worker at %sx passed (rc=%d)" % (scale_str, r.returncode), r.stdout + "\n" + r.stderr)
            t.ok("0 failed" in r.stdout, "offscreen proportion worker at %sx reported 0 failed" % scale_str, r.stdout.strip().splitlines()[-1:] or "")

    # 4. M-152 run.py --daemon offscreen launch + BeginAuthentication + --quit smoke at 1.5x and 2x
    from gi.repository import Gio, GLib  # noqa: E402
    from fake_authority import FakeAuthority  # noqa: E402
    from nfua_polkit_agent import OBJECT_PATH  # noqa: E402

    ctx = GLib.MainContext.default()

    def _pump_glib():
        while ctx.pending():
            ctx.iteration(False)

    for scale_str in ("1.5", "2"):
        with tempfile.TemporaryDirectory(prefix="nfua-polkit-dsmoke-") as work:
            bus_conf = os.path.join(work, "bus.conf")
            with open(bus_conf, "w", encoding="utf-8") as f:
                f.write(
                    '<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"\n'
                    ' "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n'
                    '<busconfig><type>session</type><listen>unix:tmpdir=%s</listen>\n'
                    '<policy context="default"><allow send_destination="*" eavesdrop="true"/>'
                    '<allow eavesdrop="true"/><allow own="*"/><allow user="*"/></policy></busconfig>\n' % work
                )
            bus_proc = subprocess.Popen(
                ["dbus-daemon", "--config-file=" + bus_conf, "--nofork", "--print-address"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            bus_addr = bus_proc.stdout.readline().strip()
            auth_conn = Gio.DBusConnection.new_for_address_sync(
                bus_addr,
                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None,
                None,
            )
            authority = FakeAuthority(auth_conn)
            authority.start()

            sock_override = os.path.join(work, "agent.sock")
            denv = _clean_offscreen_env(os.path.join(work, "home"), os.path.join(work, "run"), scale_str)
            denv["NFUA_POLKIT_TEST"] = "1"
            denv["NFUA_HARNESS"] = "offscreen"
            denv["NFUA_POLKIT_BUS_ADDRESS"] = bus_addr
            denv["NFUA_POLKIT_AGENT_SERVER"] = sock_override
            denv["NFUA_POLKIT_HELPER_PATH"] = os.path.join(TESTS, "fakes", "fake_helper.py")

            dproc = subprocess.Popen(
                [sys.executable, os.path.join(ROOT, "run.py"), "--daemon"],
                env=denv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                deadline = time.monotonic() + 8.0
                st = None
                while time.monotonic() < deadline:
                    _pump_glib()
                    ans = instance.ask(sock_override, "STATUS", timeout=0.5)
                    if ans:
                        st = json.loads(ans)
                        if st.get("registered") and authority.registrations:
                            break
                    time.sleep(0.03)
                t.ok(
                    bool(st and st.get("running") and st.get("registered") and authority.registrations),
                    "run.py --daemon registered offscreen at %sx" % scale_str,
                    st,
                )

                if authority.registrations:
                    reg_sender = authority.registrations[0]["sender"]
                    authority.begin_auth_async(
                        reg_sender,
                        OBJECT_PATH,
                        "io.github.nfuaos.settings.apply",
                        "Offscreen smoke auth",
                        "",
                        {"program": "/usr/bin/nfua-settings"},
                        "smoke-c-" + scale_str,
                        [("unix-user", {"uid": os.getuid()})],
                        lambda *_a: None,
                    )
                    deadline = time.monotonic() + 5.0
                    shown = False
                    while time.monotonic() < deadline:
                        _pump_glib()
                        ans = instance.ask(sock_override, "STATUS", timeout=0.5)
                        if ans and json.loads(ans).get("visible"):
                            shown = True
                            break
                        time.sleep(0.03)
                    t.ok(shown, "run.py --daemon builds & shows dialog offscreen at %sx" % scale_str)

                rq = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--quit"], env=denv, capture_output=True, text=True, timeout=5)
                t.eq(rq.returncode, 0, "run.py --quit exits 0 offscreen at %sx" % scale_str)
                _out, err = dproc.communicate(timeout=5)
                t.eq(dproc.returncode, 0, "run.py --daemon exits 0 cleanly at %sx" % scale_str, err)
                t.ok("NameError" not in err and "Traceback" not in err, "run.py --daemon stderr clean at %sx" % scale_str, err)
            finally:
                if dproc.poll() is None:
                    dproc.kill()
                    dproc.wait(timeout=3)
                authority.stop()
                bus_proc.terminate()
                bus_proc.wait(timeout=3)

    sys.exit(t.finish())


if __name__ == "__main__":
    main()
