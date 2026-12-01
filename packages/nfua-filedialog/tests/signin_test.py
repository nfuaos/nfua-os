#!/usr/bin/env python3
"""signin.sh (nfua-filedialog-signin, run from ~/.xsessionrc at every sign-in) with stand-in
systemctl / loginctl only: the real portal, the real systemd user manager and logind are never
asked to change anything (a stand-in named `systemctl` / `loginctl` is also first on PATH, so even
a bare call reaches a recorder). Cases: portal units left from an earlier session are stopped and
reset, nothing running = nothing done, a failed backend only reset, another graphical session of
the user in use = nothing touched, a closing one ignored, no session id = nothing touched, a
hanging stop does not hold the sign-in up, a Claude session only prints the plan."""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import fdwire                                         # noqa: E402,F401  (library path)
fdwire.setup()
from nfua_common import automation                  # noqa: E402
from nfua_common.testing import offscreen           # noqa: E402
TMP = offscreen.setup(app="nfua-filedialog", sandbox=True)
from nfua_common.testing.check import Checks         # noqa: E402

t = Checks("nfua-filedialog signin")
SCRIPT = os.path.join(HERE, "signin.sh")
W = os.path.join(os.path.expanduser("~"), "signin-test")
os.makedirs(W, exist_ok=True)
FAKEBIN = os.path.join(W, "bin")
os.makedirs(FAKEBIN, exist_ok=True)
CALLS = os.path.join(W, "calls.txt")          # every stand-in call, one per line
UNITS = os.path.join(W, "units.txt")          # what `systemctl --user list-units` answers
SESS = os.path.join(W, "sessions")            # loginctl: sessions/<id> = show-session text; sessions/list = ids
os.makedirs(SESS, exist_ok=True)

FAKE_SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >> "%s"
case " $* " in
  *" list-units "*) cat "%s" 2>/dev/null ;;
  *" stop "*) [ -n "$FAKE_STOP_HANG" ] && sleep 30 ;;
esac
exit 0
""" % (CALLS, UNITS)
FAKE_LOGINCTL = """#!/bin/sh
echo "loginctl $*" >> "%s"
case "$1" in
  show-user) cat "%s/list" 2>/dev/null ;;
  show-session) cat "%s/$2" 2>/dev/null ;;
esac
exit 0
""" % (CALLS, SESS, SESS)
for name, text in (("systemctl", FAKE_SYSTEMCTL), ("loginctl", FAKE_LOGINCTL)):
    p = os.path.join(FAKEBIN, name)
    with open(p, "w") as f:
        f.write(text)
    os.chmod(p, 0o755)

BASE = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
BASE.update(PATH=FAKEBIN + os.pathsep + os.environ.get("PATH", ""),
            NFUA_FILEDIALOG_SYSTEMCTL=os.path.join(FAKEBIN, "systemctl"),
            NFUA_FILEDIALOG_LOGINCTL=os.path.join(FAKEBIN, "loginctl"),
            NFUA_FILEDIALOG_SIGNIN_LOG=os.path.join(W, "signin.log"),
            NFUA_FILEDIALOG_SIGNIN_TIMEOUT="2", XDG_SESSION_ID="7")
ROWS = {
    "portal": "xdg-desktop-portal.service loaded active running Portal service",
    "gtk": "xdg-desktop-portal-gtk.service loaded active running Portal service (GTK/GNOME implementation)",
    "gtk_failed": "xdg-desktop-portal-gtk.service loaded failed failed Portal service (GTK/GNOME implementation)",
    "ours": "nfua-filedialog.service loaded active running File dialog (xdg-desktop-portal FileChooser backend)",
    "ours_off": "nfua-filedialog.service loaded inactive dead File dialog (xdg-desktop-portal FileChooser backend)",
}


def setup(units=(), sessions=None):
    """units: keys of ROWS; sessions: {id: show-session text} (this session 7 is always there)."""
    for p in (CALLS, os.path.join(W, "signin.log")):
        if os.path.exists(p):
            os.unlink(p)
    with open(UNITS, "w") as f:
        f.write("".join(ROWS[u] + "\n" for u in units))
    sessions = dict({"7": "Type=x11\nClass=user\nState=active\n"}, **(sessions or {}))
    for n in os.listdir(SESS):
        os.unlink(os.path.join(SESS, n))
    with open(os.path.join(SESS, "list"), "w") as f:
        f.write(" ".join(sorted(sessions)) + "\n")
    for sid, text in sessions.items():
        with open(os.path.join(SESS, sid), "w") as f:
            f.write(text)


def run(env=None, args=()):
    t0 = time.monotonic()
    r = subprocess.run(["/bin/sh", SCRIPT] + list(args), env=env or BASE, capture_output=True, text=True, timeout=60)
    return r, time.monotonic() - t0


def calls():
    try:
        return open(CALLS).read().splitlines()
    except OSError:
        return []


def acts():
    """The changing calls (stop / reset-failed / start / restart / kill)."""
    return [c for c in calls() if c.startswith("systemctl") and any(
        " %s " % w in c + " " for w in ("stop", "reset-failed", "start", "restart", "kill"))]


def logged():
    try:
        return open(os.path.join(W, "signin.log")).read()
    except OSError:
        return ""


# 1. a re-login: frontend + GTK backend + our backend left from the earlier session
setup(["portal", "gtk", "ours"], {"3": "Type=x11\nClass=user\nState=closing\n"})
r, dt = run()
t.eq(r.returncode, 0, "exit 0", r.stderr)
t.eq(acts(), ["systemctl --user stop xdg-desktop-portal.service xdg-desktop-portal-gtk.service nfua-filedialog.service",
              "systemctl --user reset-failed xdg-desktop-portal.service xdg-desktop-portal-gtk.service nfua-filedialog.service"],
     "re-login: the portal units of the earlier session are stopped and reset (a closing session ignored)", calls())
lc = [c for c in calls() if " list-units " in c]
t.ok(lc and "xdg-desktop-portal.service" in lc[0] and "xdg-desktop-portal-*.service" in lc[0] and "nfua-filedialog.service" in lc[0]
     and "xdg-document-portal" not in lc[0] and "permission" not in lc[0],
     "only the display-bound portal units are looked at (not the document portal / permission store)", lc)
t.ok("stopped: xdg-desktop-portal.service xdg-desktop-portal-gtk.service nfua-filedialog.service" in logged(),
     "one log line says what was stopped", logged())

# 2. the first sign-in after boot: nothing runs
setup(["ours_off"])
r, _ = run()
t.eq((r.returncode, acts()), (0, []), "nothing running: nothing stopped or reset", calls())
t.ok("nothing to do" in logged(), "logged: nothing to do", logged())

# 3. the GTK backend failed with the old X server, nothing else runs: only reset
setup(["gtk_failed", "ours_off"])
run()
t.eq(acts(), ["systemctl --user reset-failed xdg-desktop-portal-gtk.service"], "a failed backend is only reset", calls())

# 4. another graphical session of this user is still in use: its portal is left alone
for state in ("active", "online"):
    setup(["portal", "gtk"], {"9": "Type=x11\nClass=user\nState=%s\n" % state})
    r, _ = run()
    t.eq((r.returncode, acts()), (0, []), "another x11 session %s: nothing stopped" % state, calls())
    t.ok("skipped: graphical session 9" in logged(), "logged: skipped because of session 9", logged())
setup(["portal"], {"4": "Type=tty\nClass=user\nState=active\n", "5": "Type=x11\nClass=greeter\nState=active\n"})
run()
t.eq(len(acts()), 2, "a text console session or a greeter does not count as a session in use", calls())

# 5. no session id: cannot tell this session from others
env = dict(BASE)
env.pop("XDG_SESSION_ID")
setup(["portal", "gtk"])
r, _ = run(env)
t.eq((r.returncode, acts()), (0, []), "no XDG_SESSION_ID: nothing touched", calls())

# 6. a stop that hangs does not hold the sign-in up
setup(["portal"])
r, dt = run(dict(BASE, FAKE_STOP_HANG="1"))
t.ok(r.returncode == 0 and dt < 8, "a hanging stop is cut off by the time limit (2 s here), exit 0", "%.1f s" % dt)

# 7. --dry-run, and a Claude session without the stand-in variables: the plan only
setup(["portal", "gtk"])
r, _ = run(args=["--dry-run"])
t.ok(r.returncode == 0 and acts() == [] and "would stop: xdg-desktop-portal.service xdg-desktop-portal-gtk.service" in r.stdout
     and not logged(), "--dry-run prints the plan, changes and logs nothing", (r.stdout, calls()))
env = {k: v for k, v in BASE.items() if k not in ("NFUA_FILEDIALOG_SYSTEMCTL", "NFUA_FILEDIALOG_LOGINCTL")}
for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    setup(["portal", "gtk"])
    r, _ = run(dict(env, **{marker: "1"}))
    t.ok(r.returncode == 0 and acts() == [] and "would stop:" in r.stdout,
         "an agent session (%s, no stand-in named) never stops anything: plan only" % marker, (r.stdout, calls()))

# fail-closed fallback: missing fdwire / automation guard without NFUA_FILEDIALOG_SYSTEMCTL forces DRY=1
import shutil                                         # noqa: E402
SOLO_SH = os.path.join(W, "solo", "signin.sh")
os.makedirs(os.path.dirname(SOLO_SH), exist_ok=True)
shutil.copy2(SCRIPT, SOLO_SH)
setup(["portal", "gtk"])
r_fc = subprocess.run(["/bin/sh", SOLO_SH], env=env, capture_output=True, text=True, timeout=60)
t.ok(r_fc.returncode == 0 and acts() == [] and "would stop:" in r_fc.stdout,
     "fail-closed: missing fdwire/guard helper forces dry-run and stops nothing", (r_fc.stdout, calls()))

# 8. the log stays small
setup(["ours_off"])
open(os.path.join(W, "signin.log"), "w").write("x" * 70000)
run()
t.ok(os.path.getsize(os.path.join(W, "signin.log")) < 1000 and os.path.exists(os.path.join(W, "signin.log.old")),
     "a log over 64 KB is moved to .old")

sys.exit(t.finish())
