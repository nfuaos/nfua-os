"""The REAL LightDM daemon in --test-mode, inside a nfua_hidden session only.

What keeps it away from the real system (each one checked, see tests/README in all.sh):
- config: only `--config $S/lightdm.conf` + XDG_DATA_DIRS / XDG_CONFIG_DIRS in the sandbox
  (lightdm then reads no /etc/lightdm or /usr/share/lightdm file);
- display: seat type xremote on the hidden Xvfb, or xlocal whose X command is our Xvfb wrapper
  (refuses :0, display numbers from 200 up); DISPLAY is removed from lightdm's environment;
- buses: lightdm's session AND system bus = the hidden session's private bus, where
  standins.py serves AccountsService + logind; the greeter's Exec line pins the same bus;
- PAM: pam_wrapper with test services (pam_matrix, test password only);
- users and homes: test mode takes homes from the password database and runs the greeter under
  the caller's own name, so the fakehome.so shim (LD_PRELOAD) adds one fake user "nfuatest" (same
  uid, home $S/home) and gives the caller's entry that home too. Tests log in as nfuatest only:
  ~/.dmrc and ~/.xsession-errors of a test session land in $S/home, never in the real home (a
  first spike without the shim rewrote the real ~/.dmrc on 2026-11-16; restored the same day);
- dm-tool only with --session-bus on the private bus.
Processes: lightdm in its own process group; stop() TERMs it by pid, then KILLs that group.
"""
import json
import os
import pwd
import shlex
import signal
import subprocess
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
MATRIX = "/usr/lib/x86_64-linux-gnu/pam_wrapper/pam_matrix.so"
PERMIT = "/usr/lib/x86_64-linux-gnu/security/pam_permit.so"
SUCCEED_IF = "/usr/lib/x86_64-linux-gnu/security/pam_succeed_if.so"   # asks "login:" when no user is given
FAILLOCK = "/usr/lib/x86_64-linux-gnu/security/pam_faillock.so"        # lockout messages (tally in the sandbox)
PAMWRAP = "/usr/lib/x86_64-linux-gnu/libpam_wrapper.so"
TEST_PASSWORD = "Greet-Test-4711"
USER = "nfuatest"                 # the shim's fake user (same uid, sandbox home): tests log in as this one
REAL_USER = pwd.getpwuid(os.getuid()).pw_name
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir


def guard():
    d = os.environ.get("DISPLAY", "")
    if d.split(".")[0] in (":0", "") or "1" not in (os.environ.get("NFUA_COMMON_HIDDEN"), os.environ.get("WIN10COMMON_HIDDEN")) or not os.environ.get("W"):
        raise SystemExit("ldmtest: only inside nfua_hidden")
    bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    if not bus or "/run/user/" in bus or "/run/dbus" in bus:
        raise SystemExit("ldmtest: needs the private bus")
    if os.environ.get("HOME", "").rstrip("/") == REAL_HOME:
        raise SystemExit("ldmtest: the real HOME")


def fakehome_lib():
    """Builds tests/fakehome.c into the sandbox once per session."""
    out = os.path.join(os.environ["W"], "fakehome.so")
    if not os.path.exists(out):
        subprocess.run(["gcc", "-shared", "-fPIC", "-O2", "-Wall", "-o", out, os.path.join(HERE, "fakehome.c"), "-ldl"],
                       check=True)
    return out


def txt(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def wait(cond, seconds=10.0, step=0.05):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            v = cond()
        except Exception:  # noqa: BLE001
            v = None
        if v:
            return v
        time.sleep(step)
    return None


class LDM:
    """lightdm --test-mode with one greeter. `greeter_exec` is the Exec line's command (without
    the test env, which is put in front here). Use as a context manager."""

    n = 0

    def __init__(self, greeter_exec, seat="xremote", seat_conf=None, users=None, can=None, fail=None,
                 password=TEST_PASSWORD, greeter_env=None, greeter_name="nfua-greeter", session_seconds=600,
                 data_dirs=None, faillock=False):
        guard()
        LDM.n += 1
        W = os.environ["W"]
        self.S = S = os.path.join(W, "ldm%d" % LDM.n)
        for d in ("greeters", "sessions", "run", "cache", "log", "pam/services", "data", "cfg", "home",
                  "greeter-home/.cache", "greeter-home/.config", "greeter-run"):
            os.makedirs(os.path.join(S, d), exist_ok=True)
        os.chmod(os.path.join(S, "greeter-run"), 0o700)
        self.bus = os.environ["DBUS_SESSION_BUS_ADDRESS"]
        self.password = password
        self.greeter_name = greeter_name
        self.standin_log = os.path.join(S, "standins.log")
        self.calls = os.path.join(S, "session-calls")
        self.ui_state = os.path.join(S, "greeter-run", "ui-state.json")
        passdb = os.path.join(S, "pam/passdb")
        names = [u["name"] for u in (users or [])] or [USER]
        with open(passdb, "w") as f:
            for name in names:
                f.write("%s:%s:lightdm\n" % (name, password))
        for svc in ("lightdm", "lightdm-greeter", "lightdm-autologin"):
            with open(os.path.join(S, "pam/services", svc), "w") as f:
                if svc == "lightdm" and faillock:   # + the real pam_faillock with its tally in the sandbox:
                    tally = os.path.join(S, "faillock")       # one wrong password locks the account (deny=1)
                    os.makedirs(tally, exist_ok=True)
                    opts = "deny=1 unlock_time=600 dir=%s" % tally
                    f.write("auth requisite %s user != root quiet\n"
                            "auth required %s preauth %s\n"
                            "auth [success=1 default=bad] %s passdb=%s\n"
                            "auth [default=die] %s authfail %s\n"
                            "auth sufficient %s authsucc %s\n" % (SUCCEED_IF, FAILLOCK, opts, MATRIX, passdb,
                                                                  FAILLOCK, opts, FAILLOCK, opts))
                elif svc == "lightdm":       # like pam_unix: ask the user name when none was given, then the password
                    f.write("auth requisite %s user != root quiet\nauth required %s passdb=%s\n" % (SUCCEED_IF, MATRIX, passdb))
                else:
                    f.write("auth required %s\n" % PERMIT)
                for k in ("account", "password", "session"):
                    f.write("%s required %s\n" % (k, PERMIT))
        fakex = os.path.join(S, "fake-X")
        with open(fakex, "w") as f:      # xlocal: Xvfb on lightdm's display number; never :0..:199
            f.write('#!/bin/sh\n# lightdm passes ":N -seat .. -auth F -nolisten tcp vtN -novtswitch"\n'
                    'd=; auth=\nwhile [ $# -gt 0 ]; do case "$1" in :*) d=$1;; -auth) shift; auth=$1;; esac; shift; done\n'
                    'n=${d#:}\ncase "$n" in ""|*[!0-9]*) echo "fake-X: bad display $d" >&2; exit 1;; esac\n'
                    '[ "$n" -ge 200 ] || { echo "fake-X: refusing $d" >&2; exit 1; }\n'
                    'exec Xvfb "$d" ${auth:+-auth "$auth"} -screen 0 3840x2160x24 -nolisten tcp -dpi 96\n')
        os.chmod(fakex, 0o755)
        sess = os.path.join(S, "session.sh")
        with open(sess, "w") as f:       # the "user session": records itself, then waits
            f.write('#!/bin/sh\necho "start $$ $USER $HOME $DISPLAY $XDG_SESSION_DESKTOP $*" >> %s\n'
                    'trap \'echo "end $$" >> %s; exit 0\' TERM\nsleep %d & wait\n' % (self.calls, self.calls, session_seconds))
        os.chmod(sess, 0o755)
        wrap = os.path.join(S, "session-wrapper")
        with open(wrap, "w") as f:       # instead of /usr/sbin/lightdm-session: no system Xsession scripts
            f.write('#!/bin/sh\n# lightdm passes the session Exec as ONE word, as to lightdm-session\nexec $@\n')
        os.chmod(wrap, 0o755)
        for key, name in (("xfce", "Xfce Session"), ("test", "Test")):
            with open(os.path.join(S, "sessions", key + ".desktop"), "w") as f:
                f.write("[Desktop Entry]\nName=%s\nExec=%s %s\nType=Application\n" % (name, sess, key))
        genv = {"HOME": os.path.join(S, "greeter-home"), "XDG_CACHE_HOME": os.path.join(S, "greeter-home/.cache"),
                "XDG_CONFIG_HOME": os.path.join(S, "greeter-home/.config"),
                "XDG_RUNTIME_DIR": os.path.join(S, "greeter-run"), "DBUS_SYSTEM_BUS_ADDRESS": self.bus,
                "NFUA_HARNESS": os.environ.get("NFUA_HARNESS", "hidden"),
                "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""),
                "NFUA_GREETER_TEST": "1", "NFUA_GREETER_UI_STATE": self.ui_state, "NFUA_COMMON_HIDDEN": "1",
                "QT_NO_XDG_DESKTOP_PORTAL": "1", "NO_AT_BRIDGE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        genv.update(greeter_env or {})
        self.greeter_env = genv
        self.write_greeter(greeter_name, greeter_exec)
        conf = {"LightDM": {"run-directory": S + "/run", "cache-directory": S + "/cache",
                            "log-directory": S + "/log", "greeters-directory": S + "/greeters",
                            "sessions-directory": S + "/sessions", "remote-sessions-directory": S + "/sessions",
                            "minimum-display-number": "200", "logind-check-graphical": "false",
                            "start-default-seat": "true"},
                "Seat:*": {"type": seat, "xserver-command": fakex, "greeter-session": greeter_name,
                           "user-session": "xfce", "greeter-hide-users": "false", "session-wrapper": wrap}}
        if seat == "xremote":
            conf["Seat:*"].update({"xserver-hostname": "",
                                   "xserver-display-number": os.environ["DISPLAY"][1:].split(".")[0]})
        for sec, kv in (seat_conf or {}).items():
            conf.setdefault(sec, {}).update(kv)
        self.conf = os.path.join(S, "lightdm.conf")
        self.write_conf(conf)
        self.users = users if users is not None else [
            {"name": USER, "real_name": "Test User", "uid": os.getuid(), "icon": "", "session": "xfce"}]
        for u in self.users:             # no home given: the sandbox home the shim gives nfuatest
            u.setdefault("home", os.path.join(S, "home"))
        self.can = can or {}
        self.fail = fail or []
        self.p = self.standins = None
        self.data_dirs = data_dirs or [os.path.join(S, "data")]
        if data_dirs:                    # lightdm's own default search (greeters-directory unset)
            conf["LightDM"].pop("greeters-directory")
            self.write_conf(conf)
        self.conf_dict = conf

    def write_greeter(self, name, command):
        env = " ".join("%s=%s" % (k, shlex.quote(v)) for k, v in sorted(self.greeter_env.items()))
        with open(os.path.join(self.S, "greeters", name + ".desktop"), "w") as f:
            f.write("[Desktop Entry]\nName=%s\nExec=env %s %s\nType=Application\n" % (name, env, command))

    def write_conf(self, conf):
        with open(self.conf, "w") as f:
            for sec, kv in conf.items():
                f.write("[%s]\n" % sec)
                for k, v in kv.items():
                    f.write("%s=%s\n" % (k, v))

    def env(self):
        e = dict(os.environ)
        e.pop("DISPLAY", None)
        e.update(DBUS_SYSTEM_BUS_ADDRESS=self.bus, XDG_DATA_DIRS=":".join(self.data_dirs),
                 XDG_CONFIG_DIRS=os.path.join(self.S, "cfg"), LD_PRELOAD=fakehome_lib() + " " + PAMWRAP,
                 FAKEHOME_DIR=os.path.join(self.S, "home"), FAKEHOME_USER=USER, PAM_WRAPPER="1",
                 PAM_WRAPPER_SERVICE_DIR=os.path.join(self.S, "pam/services"))
        return e

    def start(self):
        e = dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=self.bus, STANDIN_LOG=self.standin_log,
                 STANDIN_USERS=json.dumps(self.users), STANDIN_CAN=json.dumps(self.can),
                 STANDIN_FAIL=json.dumps(self.fail))
        self.standins = subprocess.Popen(["python3", os.path.join(HERE, "standins.py")], env=e,
                                         stdout=subprocess.DEVNULL, stderr=open(self.standin_log + ".err", "w"))
        if not wait(lambda: "ready" in txt(self.standin_log), 10):
            raise RuntimeError("standins did not start: " + txt(self.standin_log + ".err"))
        self.out = os.path.join(self.S, "lightdm.out")
        self.p = subprocess.Popen(["/usr/sbin/lightdm", "--test-mode", "-d", "--config", self.conf],
                                  env=self.env(), stdout=open(self.out, "w"), stderr=subprocess.STDOUT,
                                  start_new_session=True)
        return self

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    def alive(self):
        return self.p is not None and self.p.poll() is None

    def log(self):
        return txt(self.out)

    def greeter_log(self):
        out = ""
        for f in sorted(os.listdir(os.path.join(self.S, "log"))):
            if "greeter" in f:
                out += txt(os.path.join(self.S, "log", f))
        return out

    def sessions(self):
        return [l.split() for l in txt(self.calls).splitlines()]

    def standin_calls(self):
        return txt(self.standin_log).splitlines()

    def ui(self):
        try:
            return json.loads(txt(self.ui_state) or "{}")
        except ValueError:
            return {}

    def dm_tool(self, *args):
        guard()
        return subprocess.run(["dm-tool", "--session-bus"] + list(args), capture_output=True, text=True, timeout=10,
                              env=dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=self.bus,
                                       XDG_SEAT_PATH="/org/freedesktop/DisplayManager/Seat0"))

    def stop(self):
        if self.p is not None and self.p.poll() is None:
            os.kill(self.p.pid, signal.SIGTERM)
            try:
                self.p.wait(8)
            except subprocess.TimeoutExpired:
                pass
        if self.p is not None:
            try:
                os.killpg(self.p.pid, signal.SIGKILL)     # its own group: leftovers of this lightdm only
            except (ProcessLookupError, PermissionError):
                pass
        if self.standins is not None and self.standins.poll() is None:
            self.standins.terminate()
            try:
                self.standins.wait(3)
            except subprocess.TimeoutExpired:
                self.standins.kill()
