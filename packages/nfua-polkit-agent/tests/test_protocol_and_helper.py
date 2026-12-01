#!/usr/bin/env python3
"""Protocol, classification, helper, and private-D-Bus unit tests (runs under nfua_offscreen)."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(TESTS, "fakes"))

from nfua_polkit_agent import wire  # noqa: E402,F401
from nfua_common.testing import qt_exit  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_polkit_agent import OBJECT_PATH, agent, classify, helper  # noqa: E402

t = Checks("protocol and helper")

# ------------------------------------------------------------------ 1. Action classification & identities
t.ok(classify.is_destructive("org.freedesktop.udisks2.modify-device"), "udisks2.modify-device is destructive")
t.ok(classify.is_destructive("org.freedesktop.udisks2.filesystem-mount-system"), "udisks2.filesystem-mount-system is destructive")
t.ok(classify.is_destructive("io.github.nfuaos.diskmgmt.format"), "diskmgmt.format is destructive")
t.ok(classify.is_destructive("io.github.nfuaos.restore.apply"), "restore.apply is destructive")
t.ok(classify.is_destructive("io.github.nfuaos.devmgr.disable"), "devmgr.disable is destructive")
t.ok(classify.is_destructive("io.github.nfuaos.sysprop.grub-update"), "grub update is destructive")
t.ok(not classify.is_destructive("org.freedesktop.packagekit.package-install", "Install software"), "package install is standard")
t.ok(not classify.is_destructive("io.github.nfuaos.firewall.enable", "Turn on firewall"), "firewall toggle is standard")

t.eq(classify.friendly_app_name("io.github.nfuaos.diskmgmt.format"), "NFUA Diskmgmt", "friendly app from nfuaos action id")
t.eq(
    classify.friendly_app_name("org.example.tool.run", {"program": "/usr/bin/nfua-settings"}),
    "nfua-settings",
    "friendly app from details program",
)

cur_uid = os.getuid()
idents = classify.resolve_identities([
    ("unix-user", {"uid": 0}),
    ("unix-user", {"uid": cur_uid}),
])
t.eq(len(idents), 2, "resolved two unique identities")
t.eq(idents[0]["uid"], cur_uid, "current user sorted first")
t.eq(idents[1]["username"], "root", "root resolved second")

rows = classify.format_details("io.github.nfuaos.diskmgmt.format", {"device": "/dev/nvme0n1p3", "polkit.caller": "app"})
t.eq(rows[0], ("Action ID", "io.github.nfuaos.diskmgmt.format"), "details first row is Action ID")
t.ok(("Device", "/dev/nvme0n1p3") in rows, "details includes formatted device key")

# X-1 / J-4: requester executable resolution, pkexec env unwrapping, polkit.message classification
t.eq(
    classify.friendly_app_name(
        "org.freedesktop.policykit.exec",
        {"program": "/usr/bin/env", "command-line": "/usr/bin/env FOO=bar -u BAZ /tmp/custom-tool --flag"},
    ),
    "custom-tool",
    "friendly_app_name unwraps pkexec env instead of showing ENV",
)
t.ok(
    classify.is_destructive("io.github.nfuaos.helper.run", "", {"polkit.message": "Wipe disk /dev/sdb"}),
    "is_destructive inspects details['polkit.message']",
)
req_self = classify.resolve_requester({"polkit.subject-pid": str(os.getpid()), "command-line": "/usr/bin/env /bin/true"})
t.eq(req_self["pid"], os.getpid(), "resolve_requester extracts subject PID")
t.eq(req_self["exe"], os.path.realpath(sys.executable), "resolve_requester reads /proc/<pid>/exe")
t.eq(req_self["command_line"], "/usr/bin/env /bin/true", "resolve_requester preserves full command-line")
for bad_pid in ("²", "١٢٣", "-5", "0", "abc"):
    req_bad = classify.resolve_requester({"polkit.subject-pid": bad_pid})
    t.eq((req_bad["pid"], req_bad["exe"]), (None, ""), "resolve_requester ignores invalid/non-ASCII PID %r" % bad_pid)
rows_req = classify.format_details("org.freedesktop.policykit.exec", {"polkit.subject-pid": str(os.getpid())})
t.ok(any(k == "Requester" and req_self["exe"] in v for k, v in rows_req), "format_details includes Requester executable row", rows_req)

# ------------------------------------------------------------------ 2. Qt event loop setup (offscreen)
from PyQt6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qa = QApplication.instance() or QApplication(["nfua-polkit-agent-test"])

work = tempfile.mkdtemp(prefix="nfua-polkit-proto-")
os.environ["NFUA_POLKIT_TEST"] = "1"
os.environ["NFUA_HARNESS"] = os.environ.get("NFUA_HARNESS") or "offscreen"
fake_helper_script = os.path.join(TESTS, "fakes", "fake_helper.py")
os.chmod(fake_helper_script, 0o755)

# ------------------------------------------------------------------ 3. HelperSession via QProcess stand-in
helper_log = os.path.join(work, "helper.log")
os.environ["FAKE_HELPER_LOG"] = helper_log
os.environ["FAKE_HELPER_PATH"] = fake_helper_script
os.environ["NFUA_POLKIT_HELPER_PATH"] = fake_helper_script
os.environ["FAKE_HELPER_SECRET"] = "top-secret-pw-99"
os.environ.pop("NFUA_POLKIT_HELPER_SOCKET", None)


def run_helper_session(username, cookie, secret=None, mode="password", timeout_ms=4000, auto_reply=None, cancel_after_ms=None):
    os.environ["FAKE_HELPER_MODE"] = mode
    sess = helper.HelperSession()
    result = []
    prompts = []
    errors = []
    infos = []
    loop = QEventLoop()

    def on_prompt(echo_on, text):
        prompts.append((echo_on, text))
        if auto_reply is not None:
            sess.submit_response(auto_reply(echo_on, text))

    def on_done(ok, err):
        result.append((ok, err))
        loop.quit()

    sess.prompt_requested.connect(on_prompt)
    sess.error_message.connect(errors.append)
    sess.info_message.connect(infos.append)
    sess.completed.connect(on_done)
    QTimer.singleShot(timeout_ms, loop.quit)
    if cancel_after_ms is not None:
        QTimer.singleShot(cancel_after_ms, lambda: sess.cancel(emit=True))
    sess.start(username, cookie, initial_secret=secret)
    loop.exec()
    return result, prompts, errors, infos


res, pr, errs, _ = run_helper_session("tester", "cookie-ok", secret="top-secret-pw-99")
t.eq(res, [(True, "")], "QProcess helper succeeds with valid secret", res)

res, pr, errs, _ = run_helper_session("tester", "cookie-bad", secret="wrong-pw")
t.eq(len(res), 1, "QProcess helper finishes on wrong secret")
t.ok(res[0][0] is False, "QProcess helper rejects wrong secret")
t.ok("Authentication failure" in res[0][1], "PAM_ERROR_MSG propagated on failure", res)

res, pr, errs, _ = run_helper_session(
    "tester",
    "cookie-2fa",
    secret="top-secret-pw-99",
    mode="2fa",
    auto_reply=lambda echo_on, _txt: "654321" if echo_on else "",
)
t.eq(res, [(True, "")], "QProcess helper handles 2FA ECHO_ON follow-up prompt")
t.eq(len(pr), 1, "2FA requested 1 follow-up prompt")
t.ok(pr[0][0] is True, "2FA follow-up prompt was ECHO_ON")

# Zero secret leakage check
with open(helper_log, encoding="utf-8") as f:
    log_text = f.read()
t.ok("top-secret-pw-99" not in log_text, "helper log contains zero secret text")
t.ok("wrong-pw" not in log_text, "helper log contains zero wrong secret text")

# Cancel kills hanging helper cleanly (no leftover child process)
t0 = time.monotonic()
res, _, _, _ = run_helper_session("tester", "cookie-hang", secret="x", mode="hang", cancel_after_ms=120)
dt = time.monotonic() - t0
t.eq(len(res), 1, "Cancel on hanging helper completed loop", res)
t.ok(res[0][0] is False and dt < 2.0, "Cancel terminated hanging helper promptly", (res, dt))

# Timeout handling
os.environ["NFUA_POLKIT_HELPER_TIMEOUT_MS"] = "180"
res, _, _, _ = run_helper_session("tester", "cookie-timeout", secret="x", mode="hang", timeout_ms=3000)
os.environ.pop("NFUA_POLKIT_HELPER_TIMEOUT_MS", None)
t.eq(len(res), 1, "Timed-out helper finishes cleanly")
t.ok(res[0][0] is False and "timed out" in res[0][1].lower(), "Helper timeout reported cleanly", res)

# P1 #1 regression: reject \n, \r, \x00 in username, cookie, initial_secret, and _write_line()
with open(helper_log, encoding="utf-8") as f:
    log_before = f.read()

for bad_user in ("alice\nroot", "alice\rroot", "alice\x00root", "alice\n"):
    r_bad, _, _, _ = run_helper_session(bad_user, "valid-cookie", secret="top-secret-pw-99")
    t.ok(r_bad and r_bad[0][0] is False and "invalid" in r_bad[0][1].lower(), "Rejects newline/NUL in username: %r" % bad_user, r_bad)

for bad_cookie in ("ck\ninject", "ck\rinject", "ck\x00inject", "ck\n"):
    r_bad, _, _, _ = run_helper_session("tester", bad_cookie, secret="top-secret-pw-99")
    t.ok(r_bad and r_bad[0][0] is False and "invalid" in r_bad[0][1].lower(), "Rejects newline/NUL in cookie: %r" % bad_cookie, r_bad)

for bad_sec in ("pw\x00tail", "pw\ninject", "pw\rinject"):
    r_bad, _, _, _ = run_helper_session("tester", "valid-cookie", secret=bad_sec)
    t.ok(r_bad and r_bad[0][0] is False and "invalid" in r_bad[0][1].lower(), "Rejects newline/NUL in initial_secret", r_bad)

with open(helper_log, encoding="utf-8") as f:
    log_after = f.read()
t.eq(log_after, log_before, "Invalid username/cookie/secret never invoked helper binary")

# Also reject \x00 and \n in submit_response() / _write_line() during interactive PAM prompt
r_bad_resp, pr_bad_resp, _, _ = run_helper_session(
    "tester",
    "cookie-bad-resp",
    secret="top-secret-pw-99",
    mode="2fa",
    auto_reply=lambda _echo_on, _txt: "654321\x00extra",
)
t.ok(r_bad_resp and r_bad_resp[0][0] is False and "invalid" in r_bad_resp[0][1].lower(), "submit_response rejects NUL byte", r_bad_resp)

r_bad_nl, _, _, _ = run_helper_session(
    "tester",
    "cookie-bad-nl",
    secret="top-secret-pw-99",
    mode="2fa",
    auto_reply=lambda _echo_on, _txt: "654321\nextra",
)
t.ok(r_bad_nl and r_bad_nl[0][0] is False and "invalid" in r_bad_nl[0][1].lower(), "submit_response rejects newline injection", r_bad_nl)

# P1 #2 regression: NFUA_POLKIT_BUS_ADDRESS & NFUA_POLKIT_FORCE_PROCESS_SUBJECT ignored outside test mode
from nfua_polkit_agent import is_test_mode  # noqa: E402
saved_env = {
    k: os.environ.get(k)
    for k in ("NFUA_POLKIT_TEST", "NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_POLKIT_BUS_ADDRESS",
              "NFUA_POLKIT_FORCE_PROCESS_SUBJECT", "XDG_SESSION_ID")
}
try:
    os.environ["NFUA_POLKIT_BUS_ADDRESS"] = "unix:path=/tmp/fake-bus"
    os.environ["NFUA_POLKIT_FORCE_PROCESS_SUBJECT"] = "1"
    os.environ["XDG_SESSION_ID"] = "42"

    os.environ.pop("NFUA_POLKIT_TEST", None)
    t.ok(not is_test_mode(), "is_test_mode False when NFUA_POLKIT_TEST unset")
    t.eq(agent.PolkitAgentService().bus_address, None, "NFUA_POLKIT_BUS_ADDRESS ignored without NFUA_POLKIT_TEST")
    t.eq(agent._resolve_session_id(None), "42", "NFUA_POLKIT_FORCE_PROCESS_SUBJECT ignored without NFUA_POLKIT_TEST")

    os.environ["NFUA_POLKIT_TEST"] = "1"
    os.environ.pop("NFUA_HARNESS", None)
    os.environ["NFUA_HIDDEN_DISPLAY"] = ":0"
    t.ok(not is_test_mode(), "is_test_mode False when NFUA_HIDDEN_DISPLAY=:0 and no harness")
    t.eq(agent.PolkitAgentService().bus_address, None, "NFUA_POLKIT_BUS_ADDRESS ignored on :0 without harness")
    t.eq(agent._resolve_session_id(None), "42", "NFUA_POLKIT_FORCE_PROCESS_SUBJECT ignored on :0 without harness")

    os.environ["NFUA_HIDDEN_DISPLAY"] = ":105"
    t.ok(is_test_mode(), "is_test_mode True with NFUA_POLKIT_TEST=1 and non-:0 NFUA_HIDDEN_DISPLAY")
    t.eq(agent.PolkitAgentService().bus_address, "unix:path=/tmp/fake-bus", "NFUA_POLKIT_BUS_ADDRESS honored in test mode")
    t.eq(agent._resolve_session_id(None), None, "NFUA_POLKIT_FORCE_PROCESS_SUBJECT honored in test mode")

    # X-4 / J-3: packaged entry under /usr/ never honors test switches even with harness/env flags set
    os.environ["NFUA_HARNESS"] = "hidden"
    t.ok(not is_test_mode(entry="/usr/bin/nfua-polkit-agent"), "packaged /usr/bin entry ignores NFUA_POLKIT_TEST and harness")
    t.ok(not is_test_mode(entry="/usr/lib/nfua/nfua-polkit-agent/run.py"), "packaged /usr/lib entry ignores NFUA_POLKIT_TEST and harness")
finally:
    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

# J-5: harden_memory sets RLIMIT_CORE=0 and PR_SET_DUMPABLE=0, and HelperSession wipes bytearray buffers
harden_probe = subprocess.run(
    [
        sys.executable,
        "-c",
        (
            "import ctypes, resource, sys; "
            "sys.path.insert(0, %r); "
            "import nfua_polkit_agent.wire; "
            "from nfua_polkit_agent import harden_memory; "
            "ok = harden_memory(force=True); "
            "lim = resource.getrlimit(resource.RLIMIT_CORE); "
            "dump = ctypes.CDLL('libc.so.6').prctl(3, 0, 0, 0, 0); "
            "print(ok, lim[0], lim[1], dump); "
            "sys.exit(0 if (ok and lim == (0, 0) and dump == 0) else 1)"
        ) % ROOT,
    ],
    capture_output=True,
    text=True,
    timeout=5,
)
t.eq(harden_probe.returncode, 0, "harden_memory(force=True) sets RLIMIT_CORE=(0,0) and PR_SET_DUMPABLE=0", harden_probe.stdout + harden_probe.stderr)

# P1: packaged /usr/ entry must harden even when NFUA_HARNESS=1 and NFUA_HIDDEN_DISPLAY are set
harden_pkg_env = dict(os.environ, NFUA_HARNESS="1", NFUA_HIDDEN_DISPLAY=":105")
harden_pkg_probe = subprocess.run(
    [
        sys.executable,
        "-c",
        (
            "import ctypes, resource, sys; "
            "sys.path.insert(0, %r); "
            "import nfua_polkit_agent.wire; "
            "from nfua_polkit_agent import harden_memory; "
            "ok = harden_memory(entry='/usr/bin/nfua-polkit-agent'); "
            "lim = resource.getrlimit(resource.RLIMIT_CORE); "
            "dump = ctypes.CDLL('libc.so.6').prctl(3, 0, 0, 0, 0); "
            "print(ok, lim[0], lim[1], dump); "
            "sys.exit(0 if (ok and lim == (0, 0) and dump == 0) else 1)"
        ) % ROOT,
    ],
    env=harden_pkg_env,
    capture_output=True,
    text=True,
    timeout=5,
)
t.eq(harden_pkg_probe.returncode, 0, "harden_memory(entry='/usr/bin/...') never skips under NFUA_HARNESS=1", harden_pkg_probe.stdout + harden_pkg_probe.stderr)

secret_buf = bytearray(b"top-secret-pw-99")
res_wipe, _, _, _ = run_helper_session("tester", "cookie-wipe", secret=secret_buf)
t.eq(res_wipe, [(True, "")], "HelperSession accepts mutable bytearray secret")
t.eq(secret_buf, bytearray(len(secret_buf)), "HelperSession zero-wipes bytearray secret buffer after send")

# ------------------------------------------------------------------ 4. HelperSession via Unix socket stand-in
sock_path = os.path.join(work, "agent-helper.sock")
os.environ.pop("NFUA_POLKIT_HELPER_PATH", None)
os.environ["NFUA_POLKIT_HELPER_SOCKET"] = sock_path

sock_records = []


def _socket_server():
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    srv.listen(4)
    srv.settimeout(5.0)
    try:
        for _ in range(2):
            conn, _ = srv.accept()
            f = conn.makefile("rwb", buffering=0)
            user = f.readline().decode().rstrip("\r\n")
            cookie = f.readline().decode().rstrip("\r\n")
            sock_records.append((user, cookie))
            f.write(b"PAM_PROMPT_ECHO_OFF Password:\n")
            pw = f.readline().decode().rstrip("\r\n")
            if pw == "sock-pass-1":
                f.write(b"SUCCESS\n")
            else:
                f.write(b"PAM_ERROR_MSG Socket PAM denied.\nFAILURE\n")
            f.close()
            conn.close()
    finally:
        srv.close()


srv_thr = threading.Thread(target=_socket_server, daemon=True)
srv_thr.start()
time.sleep(0.05)

res, _, _, _ = run_helper_session("sockuser", "sock-cookie-1", secret="sock-pass-1")
t.eq(res, [(True, "")], "Socket helper protocol succeeds", res)
res, _, _, _ = run_helper_session("sockuser", "sock-cookie-2", secret="bad")
t.ok(res and res[0][0] is False and "Socket PAM denied" in res[0][1], "Socket helper failure propagated", res)
srv_thr.join(timeout=2.0)
t.eq(sock_records, [("sockuser", "sock-cookie-1"), ("sockuser", "sock-cookie-2")], "Socket helper received username + cookie lines")

# ------------------------------------------------------------------ 5. Private D-Bus Authority + PolkitAgentService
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
t.ok(bus_addr.startswith("unix:"), "Private dbus-daemon started", bus_addr)

from gi.repository import Gio  # noqa: E402
from fake_authority import FakeAuthority  # noqa: E402

auth_conn = Gio.DBusConnection.new_for_address_sync(
    bus_addr,
    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
    None,
    None,
)
authority = FakeAuthority(auth_conn)
t.ok(authority.start(), "FakeAuthority owns org.freedesktop.PolicyKit1 on private bus")

svc = agent.PolkitAgentService(bus_address=bus_addr)
ready_reqs = []
cancelled_cookies = []
svc.request_ready.connect(ready_reqs.append)
svc.request_cancelled.connect(cancelled_cookies.append)
t.ok(svc.start(), "PolkitAgentService started on private bus")
deadline = time.monotonic() + 3.0
while (not svc.registered or len(authority.registrations) < 1) and time.monotonic() < deadline:
    QCoreApplication.processEvents()
    time.sleep(0.01)
t.ok(svc.registered, "PolkitAgentService registered on private bus", svc.last_error)
t.eq(len(authority.registrations), 1, "FakeAuthority recorded RegisterAuthenticationAgent")
reg = authority.registrations[0]
t.eq(reg["object_path"], OBJECT_PATH, "Registered object path matches spec")

# Queue 2 requests: first completes, second arrives sequentially, then CancelAuthentication cancels 2nd
dbus_outcomes = []


def _on_dbus_reply(key):
    def _cb(src, res_obj):
        try:
            src.call_finish(res_obj)
            dbus_outcomes.append((key, "ok", ""))
        except Exception as e:
            dbus_outcomes.append((key, "err", str(e)))
    return _cb


authority.begin_auth_async(
    reg["sender"],
    OBJECT_PATH,
    "io.github.nfuaos.settings.apply",
    "Apply settings",
    "",
    {"program": "/usr/bin/nfua-settings"},
    "c-1",
    [("unix-user", {"uid": cur_uid})],
    _on_dbus_reply("c-1"),
)
authority.begin_auth_async(
    reg["sender"],
    OBJECT_PATH,
    "io.github.nfuaos.diskmgmt.format",
    "Format disk",
    "",
    {"device": "/dev/nvme0n1p3"},
    "c-2",
    [("unix-user", {"uid": cur_uid})],
    _on_dbus_reply("c-2"),
)

deadline = time.monotonic() + 3.0
while (len(ready_reqs) < 1 or svc.pending_count < 1) and time.monotonic() < deadline:
    QCoreApplication.processEvents()
    time.sleep(0.01)

t.eq(len(ready_reqs), 1, "First request dispatched immediately while second waits in queue")
t.eq(svc.pending_count, 1, "Second request is queued")
svc.finish_request(ready_reqs[0], True)

deadline = time.monotonic() + 3.0
while len(ready_reqs) < 2 and time.monotonic() < deadline:
    QCoreApplication.processEvents()
    time.sleep(0.01)

t.eq(len(ready_reqs), 2, "Second request dispatched after first completed")
t.eq(ready_reqs[1].cookie, "c-2", "Second request cookie matches")
authority.cancel_auth(reg["sender"], OBJECT_PATH, "c-2", callback=lambda *_a: None)

deadline = time.monotonic() + 3.0
while len(dbus_outcomes) < 2 and time.monotonic() < deadline:
    QCoreApplication.processEvents()
    time.sleep(0.01)

t.eq(cancelled_cookies, ["c-2"], "CancelAuthentication emitted request_cancelled")
t.ok(("c-1", "ok", "") in dbus_outcomes, "First D-Bus BeginAuthentication completed with success", dbus_outcomes)
c2_out = [x for x in dbus_outcomes if x[0] == "c-2"]
t.ok(c2_out and c2_out[0][1] == "err" and "Cancelled" in c2_out[0][2], "Second D-Bus BeginAuthentication returned PolicyKit1.Error.Cancelled", dbus_outcomes)

# P2 #2 regression: rogue D-Bus sender on same bus is rejected cleanly
from gi.repository import GLib  # noqa: E402
rogue_conn = Gio.DBusConnection.new_for_address_sync(
    bus_addr,
    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
    None,
    None,
)
rogue_outcomes = []


def _rogue_cb(tag):
    def _cb(src, res_obj):
        try:
            src.call_finish(res_obj)
            rogue_outcomes.append((tag, "ok", ""))
        except Exception as e:
            rogue_outcomes.append((tag, "err", str(e)))
    return _cb


rogue_conn.call(
    reg["sender"],
    OBJECT_PATH,
    "org.freedesktop.PolicyKit1.AuthenticationAgent",
    "BeginAuthentication",
    GLib.Variant("(sssa{ss}sa(sa{sv}))", ("io.github.nfuaos.fake", "Spoof", "", {}, "rogue-c", [("unix-user", {"uid": GLib.Variant("u", cur_uid)})])),
    None,
    Gio.DBusCallFlags.NONE,
    2000,
    None,
    _rogue_cb("begin"),
)
rogue_conn.call(
    reg["sender"],
    OBJECT_PATH,
    "org.freedesktop.PolicyKit1.AuthenticationAgent",
    "CancelAuthentication",
    GLib.Variant("(s)", ("rogue-c",)),
    None,
    Gio.DBusCallFlags.NONE,
    2000,
    None,
    _rogue_cb("cancel"),
)
deadline = time.monotonic() + 2.0
while len(rogue_outcomes) < 2 and time.monotonic() < deadline:
    QCoreApplication.processEvents()
    time.sleep(0.01)
t.eq(len(rogue_outcomes), 2, "Both rogue D-Bus calls completed with replies", rogue_outcomes)
t.ok(all(kind == "err" and "Unauthorized" in msg for _tag, kind, msg in rogue_outcomes), "Rogue sender rejected on BeginAuthentication and CancelAuthentication", rogue_outcomes)
t.eq(len(ready_reqs), 2, "Rogue BeginAuthentication never dispatched a prompt")
rogue_conn.close_sync(None)

svc.stop()
deadline = time.monotonic() + 2.0
while len(authority.unregistrations) < 1 and time.monotonic() < deadline:
    QCoreApplication.processEvents()
    time.sleep(0.01)
t.eq(len(authority.unregistrations), 1, "UnregisterAuthenticationAgent called on stop()")
authority.stop()
bus_proc.terminate()
bus_proc.wait(timeout=3)
shutil.rmtree(work, ignore_errors=True)

qt_exit(t)
