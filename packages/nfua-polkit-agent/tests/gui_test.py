#!/usr/bin/env python3
"""Hidden-screen PyQt6 UI & end-to-end daemon tests for `nfua-polkit-agent`."""
import json
import os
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
from nfua_common.qt import crash, mode as qmode, widgets  # noqa: E402
from nfua_common.testing import clipcheck, keys, qt_exit  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

mode_arg = sys.argv[1] if len(sys.argv) > 1 else "dark"
run_e2e = mode_arg == "dark" and "--no-e2e" not in sys.argv[2:]
t = Checks("gui %s" % mode_arg)

from PyQt6.QtCore import QCoreApplication, Qt, QTimer  # noqa: E402
from PyQt6.QtGui import QFont  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLineEdit  # noqa: E402
from nfua_polkit_agent import APP, OBJECT_PATH, agent  # noqa: E402
from nfua_polkit_agent.ui import dialog, look  # noqa: E402

with widgets.plain_platform_theme():
    qa = QApplication([APP])
qa.setApplicationName(APP)
crash.install(qa, APP)
qa.setFont(look.Look().font())

# ------------------------------------------------------------------ 1. Dialog visual & interactive checks (standard + destructive, 1.0x/1.5x/2.0x)
def make_sample_req(destructive=False, multi_user=False):
    cur_uid = os.getuid()
    idents = [("unix-user", {"uid": cur_uid})]
    if multi_user:
        idents.append(("unix-user", {"uid": 0}))
    if destructive:
        return agent.AuthRequest(
            action_id="io.github.nfuaos.diskmgmt.format",
            message="Format partition /dev/nvme0n1p3 as ext4 (all existing data will be erased)",
            icon_name="drive-harddisk",
            details={"program": "/usr/bin/nfua-diskmgmt", "device": "/dev/nvme0n1p3"},
            cookie="gui-destructive",
            identities=idents,
            invocation=None,
        )
    return agent.AuthRequest(
        action_id="io.github.nfuaos.settings.apply",
        message="Authentication is required to apply system settings",
        icon_name="preferences-system",
        details={"program": "/usr/bin/nfua-settings", "unit": "system-tuning"},
        cookie="gui-standard",
        identities=idents,
        invocation=None,
    )


def apply_mode(lk, pin_mode):
    c = look.table(pin_mode)
    look.use(pin_mode, c)
    qa.setPalette(qmode.palette("apps", pin_mode, c))
    qa.setStyleSheet(lk.qss())


def check_proportions(dlg, label):
    t.ok(418 <= dlg.width() <= 460, "%s: logical width ~420 px (got %d)" % (label, dlg.width()), dlg.width())
    t.ok(dlg.banner.height() <= 80, "%s: compact banner height <= 80 px (got %d)" % (label, dlg.banner.height()), dlg.banner.height())
    t.eq(dlg.secret_input.height(), 32, "%s: password input height == 32 px" % label)
    t.eq(dlg.eye_btn.height(), 32, "%s: eye toggle height == 32 px" % label)
    t.eq(dlg.kbd_pill.height(), 32, "%s: kbd layout pill height == 32 px" % label)
    t.ok(30 <= dlg.cancel_btn.height() <= 32, "%s: Cancel height 30-32 px (got %d)" % (label, dlg.cancel_btn.height()))
    t.ok(30 <= dlg.approve_btn.height() <= 32, "%s: Approve height 30-32 px (got %d)" % (label, dlg.approve_btn.height()))
    t.eq(dlg.cancel_btn.height(), dlg.approve_btn.height(), "%s: Cancel/Approve heights match" % label)
    # Verify non-overlapping horizontal geometry on password row & footer buttons
    t.ok(dlg.secret_input.geometry().right() < dlg.eye_btn.geometry().left(), "%s: input left of eyeBtn" % label)
    t.ok(dlg.eye_btn.geometry().right() < dlg.kbd_pill.geometry().left(), "%s: eyeBtn left of kbdPill" % label)
    t.ok(dlg.cancel_btn.geometry().right() < dlg.approve_btn.geometry().left(), "%s: Cancel left of Approve" % label)


# Model A: Look.px never multiplies logical px on top of Qt's DPR
for test_scale in (1.0, 1.5, 2.0):
    lk = look.Look(test_scale)
    t.eq(lk.px(420), 420, "Look(%.1f).px(420) stays 420 logical px (no double-scaling)" % test_scale)
    apply_mode(lk, mode_arg)
    for font_name in (None, "Liberation Sans"):
        orig_font = qa.font()
        if font_name:
            f = QFont(orig_font)
            f.setFamily(font_name)
            qa.setFont(f)
        try:
            dlg = dialog.PolkitAuthDialog(lk, make_sample_req(destructive=(test_scale == 1.5), multi_user=True), demo=True)
            dlg.show()
            QApplication.processEvents()
            tag = "%.1fx %s %s" % (test_scale, mode_arg, font_name or "default")
            check_proportions(dlg, tag)
            bad = clipcheck.find_clipped(dlg, tolerance_px=1, include_labels=True)
            t.eq(bad, [], "no clipped controls at %s" % tag, bad)
            dlg.details_btn.setChecked(True)
            QApplication.processEvents()
            bad_exp = clipcheck.find_clipped(dlg, tolerance_px=1, include_labels=True)
            t.eq(bad_exp, [], "no clipped controls with Details expanded at %s" % tag, bad_exp)
            dlg.close()
            dlg.deleteLater()
            QApplication.processEvents()
        finally:
            qa.setFont(orig_font)

# Interactive controls check at current display DPR
lk2 = look.Look()
apply_mode(lk2, mode_arg)

# Standard vs Destructive banner property & label
dlg_std = dialog.PolkitAuthDialog(lk2, make_sample_req(destructive=False, multi_user=False), demo=True)
dlg_std.show()
QApplication.processEvents()
t.eq(dlg_std.banner.property("destructive"), "false", "standard action uses accent banner")
t.eq(dlg_std.identity_combo, None, "single identity hides dropdown")
t.ok(dlg_std.identity_label is not None, "single identity shows static user label")

# Eye toggle
t.eq(dlg_std.secret_input.echoMode(), QLineEdit.EchoMode.Password, "password masked by default")
dlg_std.eye_btn.click()
QApplication.processEvents()
t.eq(dlg_std.secret_input.echoMode(), QLineEdit.EchoMode.Normal, "eye toggle reveals password")
dlg_std.eye_btn.click()
QApplication.processEvents()
t.eq(dlg_std.secret_input.echoMode(), QLineEdit.EchoMode.Password, "eye toggle masks password again")

# Details expand/collapse
t.ok(not dlg_std.details_pane.isVisible(), "details collapsed initially")
dlg_std.details_btn.click()
QApplication.processEvents()
t.ok(dlg_std.details_pane.isVisible(), "details expands on click")

# Demo approve shows preview message cleanly
dlg_std.secret_input.setText("preview-pw")
dlg_std.approve_btn.click()
QApplication.processEvents()
t.ok(dlg_std.info_banner.isVisible(), "demo approve displays preview info banner")
t.eq(dlg_std.secret_input.text(), "", "demo approve clears input field")

# Live keyboard layout pill & Caps Lock on hidden Xvfb
keys.layouts("us,ua")
keys.group(0)
time.sleep(0.05)
QApplication.processEvents()
dlg_std._kbd._layouts = ["us", "ua"]
dlg_std._kbd.refresh(emit=True)
t.eq(dlg_std.kbd_pill.text(), "EN", "layout pill shows EN on group 0")

dlg_std.kbd_pill.click()
time.sleep(0.08)
QApplication.processEvents()
t.eq(dlg_std.kbd_pill.text(), "UA", "clicking layout pill cycles to UA")

keys.group(0)
time.sleep(0.05)
QApplication.processEvents()

# Toggle Caps Lock via real X11 key press on hidden display
keys.target(int(dlg_std.winId()))
keys.press("capslock")
deadline = time.monotonic() + 2.0
while not dlg_std.caps_warn.isVisible() and time.monotonic() < deadline:
    QApplication.processEvents()
    time.sleep(0.02)
t.ok(dlg_std.caps_warn.isVisible(), "Caps Lock ON warning appears when Caps Lock toggled")
keys.press("capslock")
deadline = time.monotonic() + 2.0
while dlg_std.caps_warn.isVisible() and time.monotonic() < deadline:
    QApplication.processEvents()
    time.sleep(0.02)
t.ok(not dlg_std.caps_warn.isVisible(), "Caps Lock ON warning hides when Caps Lock turned off")

dlg_std.close()
dlg_std.deleteLater()
QApplication.processEvents()

# Destructive + multi-identity check + P2 #1 ECHO_ON masking reset check
dlg_dst = dialog.PolkitAuthDialog(lk2, make_sample_req(destructive=True, multi_user=True), demo=True)
dlg_dst.show()
QApplication.processEvents()
t.eq(dlg_dst.banner.property("destructive"), "true", "destructive action uses amber warning banner")
t.ok(dlg_dst.identity_combo is not None and dlg_dst.identity_combo.count() == 2, "multi-identity shows selector")

dlg_dst._on_pam_prompt(True, "One-time token:")
QApplication.processEvents()
t.eq(dlg_dst.secret_input.echoMode(), QLineEdit.EchoMode.Normal, "PAM_PROMPT_ECHO_ON reveals input")
t.ok(not dlg_dst.eye_btn.isChecked(), "PAM_PROMPT_ECHO_ON does not check user eye toggle")
t.ok(not dlg_dst.eye_btn.isEnabled(), "eye toggle disabled during PAM_PROMPT_ECHO_ON")

dlg_dst._on_helper_completed(False, "Invalid one-time token.")
QApplication.processEvents()
t.eq(dlg_dst.prompt_label.text(), "Password:", "failed ECHO_ON resets prompt to Password:")
t.eq(dlg_dst.secret_input.echoMode(), QLineEdit.EchoMode.Password, "failed ECHO_ON resets secret_input to Password masking")
t.ok(not dlg_dst.eye_btn.isChecked() and dlg_dst.eye_btn.isEnabled(), "failed ECHO_ON resets and re-enables eye toggle")

dlg_dst.close()
dlg_dst.deleteLater()
QApplication.processEvents()

# ------------------------------------------------------------------ 2. Live End-to-End Daemon + Private Bus + Stand-in Helper
if run_e2e:
    work = tempfile.mkdtemp(prefix="nfua-polkit-e2e-")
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

    from gi.repository import Gio  # noqa: E402
    from fake_authority import FakeAuthority  # noqa: E402

    auth_conn = Gio.DBusConnection.new_for_address_sync(
        bus_addr,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None,
        None,
    )
    authority = FakeAuthority(auth_conn)
    authority.start()

    sock_override = os.path.join(work, "daemon.sock")
    fake_helper = os.path.join(TESTS, "fakes", "fake_helper.py")
    daemon_env = dict(os.environ)
    daemon_env["NFUA_POLKIT_BUS_ADDRESS"] = bus_addr
    daemon_env["NFUA_POLKIT_AGENT_SERVER"] = sock_override
    daemon_env["NFUA_POLKIT_TEST"] = "1"
    daemon_env["NFUA_POLKIT_HELPER_PATH"] = fake_helper
    daemon_env["FAKE_HELPER_SECRET"] = "e2e-valid-pass"
    daemon_env.pop("NFUA_POLKIT_HELPER_SOCKET", None)

    daemon_proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "run.py"), "--daemon"],
        env=daemon_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    deadline = time.monotonic() + 8.0
    st = None
    while time.monotonic() < deadline:
        QApplication.processEvents()
        ans = instance.ask(sock_override, "STATUS", timeout=1.0)
        if ans:
            st = json.loads(ans)
            if st.get("registered"):
                break
        time.sleep(0.03)

    t.ok(st is not None and st.get("running") and st.get("registered"), "daemon running and registered on private bus", st)
    t.eq(st.get("visible"), False, "daemon starts idle with zero visible windows")
    t.eq(st.get("tray_icon"), False, "daemon exposes zero ghost tray icons")
    t.eq(len(authority.registrations), 1, "FakeAuthority saw daemon registration")

    reg_sender = authority.registrations[0]["sender"]
    outcomes = []

    def _done(tag):
        def _cb(src, res_obj):
            try:
                src.call_finish(res_obj)
                outcomes.append((tag, "ok"))
            except Exception as e:
                outcomes.append((tag, str(e)))
        return _cb

    # Pump GLib main loop inside Qt while daemon handles BeginAuthentication
    authority.begin_auth_async(
        reg_sender,
        OBJECT_PATH,
        "io.github.nfuaos.settings.apply",
        "Authenticate for settings test",
        "",
        {"program": "/usr/bin/nfua-settings"},
        "e2e-cookie-1",
        [("unix-user", {"uid": os.getuid()})],
        _done("e2e-1"),
    )

    deadline = time.monotonic() + 5.0
    visible_now = False
    while time.monotonic() < deadline:
        QApplication.processEvents()
        ans = instance.ask(sock_override, "STATUS", timeout=1.0)
        if ans and json.loads(ans).get("visible"):
            visible_now = True
            break
        time.sleep(0.03)
    t.ok(visible_now, "daemon built and showed dialog on BeginAuthentication")

    # Wrong password keeps dialog visible, then correct password succeeds
    keys.target(0)
    time.sleep(0.15)
    keys.type_text("wrong-pass\n")
    time.sleep(0.35)
    ans = instance.ask(sock_override, "STATUS", timeout=1.0)
    t.ok(ans and json.loads(ans).get("visible") is True, "dialog stays open after wrong password for retry")

    keys.type_text("e2e-valid-pass\n")
    deadline = time.monotonic() + 5.0
    while not outcomes and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.03)

    t.eq(outcomes, [("e2e-1", "ok")], "BeginAuthentication completed with D-Bus success after valid password", outcomes)
    time.sleep(0.1)
    ans = instance.ask(sock_override, "STATUS", timeout=1.0)
    t.ok(ans and json.loads(ans).get("visible") is False, "dialog destroyed back to idle after auth success")

    # Test CancelAuthentication from daemon side
    authority.begin_auth_async(
        reg_sender,
        OBJECT_PATH,
        "io.github.nfuaos.diskmgmt.format",
        "Format drive",
        "",
        {},
        "e2e-cookie-cancel",
        [("unix-user", {"uid": os.getuid()})],
        _done("e2e-cancel"),
    )
    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline:
        QApplication.processEvents()
        ans = instance.ask(sock_override, "STATUS", timeout=1.0)
        if ans and json.loads(ans).get("visible"):
            break
        time.sleep(0.03)

    authority.cancel_auth(reg_sender, OBJECT_PATH, "e2e-cookie-cancel")
    deadline = time.monotonic() + 4.0
    while len(outcomes) < 2 and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.03)
    t.ok(len(outcomes) == 2 and "Cancelled" in outcomes[1][1], "CancelAuthentication dismissed dialog cleanly", outcomes)

    # CLI --status and --quit
    st_cli = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--status"], env=daemon_env, capture_output=True, text=True, timeout=5)
    t.eq(st_cli.returncode, 0, "--status CLI exits 0")
    t.ok(json.loads(st_cli.stdout).get("running") is True, "--status CLI prints live daemon JSON")

    q_cli = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--quit"], env=daemon_env, capture_output=True, text=True, timeout=5)
    t.eq(q_cli.returncode, 0, "--quit CLI exits 0")
    daemon_proc.wait(timeout=5)
    t.eq(daemon_proc.returncode, 0, "daemon exited cleanly after --quit")

    # --demo --destructive smoke test
    demo_proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "run.py"), "--demo", "--destructive"], env=daemon_env)
    time.sleep(0.4)
    t.ok(demo_proc.poll() is None, "--demo --destructive stays open until dismissed")
    demo_proc.terminate()
    demo_proc.wait(timeout=4)

    authority.stop()
    bus_proc.terminate()
    bus_proc.wait(timeout=3)
    shutil.rmtree(work, ignore_errors=True)

qt_exit(t)
