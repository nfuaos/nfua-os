#!/usr/bin/python3
"""Run a command on a private hidden X screen + private D-Bus + throwaway HOME. Never :0.

Command line (what tests/*.sh call, directly or through hidden.sh):

    python3 hidden.py [options] -- command [args...]
      --app NAME        names the work folder: ~/.cache/NAME-test/run-<pid>   (default "nfua")
      --work DIR        use this work folder (must be under ~/.cache or /tmp)
      --screen WxH      screen size, default 3840x2160      --dpi N   Xvfb -dpi, default 96
      --scale N         QT_SCREEN_SCALE_FACTORS and GDK_SCALE (+ GDK_DPI_SCALE = N / whole N at a
                        fractional N, 0.2.37), default 2; 0 = leave unset
      --no-wm           no xfconfd + xfwm4 (default: both run, compositor off)
      --compositor      xfwm4 WITH its compositor (use_compositing=true in the sandbox's xfwm4
                        settings and --compositor=on; `x11.compositor_running()` is then true).
                        Sandbox only: never with --real-home (the real setting must stay off)
      --xfsettingsd     also run xfsettingsd (GTK apps that need XSETTINGS)
      --no-bus          no private D-Bus (pure X tests)
      --real-home       keep the real HOME (only XDG_RUNTIME_DIR is private): read-only tests
      --look LIST       which parts of the real look the sandbox can READ: fonts,icons,themes
                        (default all three; "--look fonts" = fonts only). They are NOT inside the
                        sandbox HOME: $W/look/<part> points at the real folder and is on
                        XDG_DATA_DIRS (fonts: named in the sandbox's fontconfig), so the
                        sandbox's own ~/.local/share/icons|themes|fonts are empty folders and
                        whatever a test installs there stays in the sandbox (before 0.1.11 they
                        were links INTO the real folders: an installer wrote real icon files)
      --env K=V         extra variable (repeatable)   --pass NAME   copy NAME from the caller
      --pass-prefix P   copy every variable of the caller whose name starts with P (the app's own
                        test switches: --pass-prefix NFUA_DESKTOP_ --pass-prefix NFUA_EXPLORER_)
      --home DIR        the throwaway HOME at this path instead of $W/home (under ~/.cache or
                        /tmp; may already hold files the suite prepared; not removed with $W
                        when it lies outside it)
      --wm-key K=ACTION give xfwm4 one of its own shortcuts in the sandbox (repeatable), e.g.
                        --wm-key '<Primary><Alt>d=show_desktop_key' --wm-key '<Alt>F4=close_window_key'
                        (xfwm4's action names, as in xfce4-keyboard-shortcuts.xml; command
                        shortcuts stay off: they would start real launchers)
      --path DIR        extra PATH entry in front (repeatable)
      --real-bin        put the real ~/.local/bin at the END of PATH, so a test can start the
                        other shell apps by name (`paint`, `notepad`); they run inside the
                        sandbox (its HOME, its screen). Without it they are not found, on purpose.
      --allow NAME      let the private bus activate this blocked service (portal, keyring)
      --timeout S       kill everything after S seconds (exit 124)
      --keep            keep the work folder (default: removed when the command exits 0)
    Exit code = the command's.

Inside the command: HOME, XDG_CONFIG_HOME, XDG_CACHE_HOME, XDG_DATA_HOME, XDG_STATE_HOME, XDG_BIN_HOME, XDG_RUNTIME_DIR point
into the work folder ($W); DISPLAY is the private screen; PATH starts with $W/guard (`pkill`
and `killall` that only signal THIS session's processes: testing/sessionkill.py), then $W/bin, which holds
stand-ins for every power command (they only append a line to $W/power-calls); REAL_HOME is the
real home; PYTHONPATH and NFUA_COMMON point at this library.

Python use:   with hidden.Session(app="nfua-calc") as s:  s.run(["python3", "tests/gui.py"])

What it guarantees (the house rule, and the leak found 2026-11-14):
  * The screen is :100 or above (never :0-:99: LightDM's greeters and the automation browser's :99);
    the first free number, the next one on a lost race; -displayfd reports readiness.
  * RLIMIT_CORE is 1 byte for everything in the session (0.1.29): a crash never reaches
    systemd-coredump / the journal; it still shows as the exit status.
  * The environment is built from nothing (no agent-session markers, SESSION_MANAGER, DESKTOP_STARTUP_ID,
    DBUS_SESSION_BUS_ADDRESS, QT_* of the calling shell).
  * XDG_RUNTIME_DIR is private IN THE ENVIRONMENT OF dbus-run-session ITSELF, so services the
    private bus activates never see /run/user/<uid>; QT_NO_XDG_DESKTOP_PORTAL=1, GTK_USE_PORTAL=0;
    the desktop portal and the keyring cannot be activated on the private bus at all, and the
    session FAILS (exit 97, "hidden: FAIL") when one of them ran all the same (a suite that
    replaced XDG_DATA_DIRS drops the blockers; add to the variable instead).
  * Afterwards every process that still has the private HOME, runtime folder or screen is
    ended (TERM, then KILL), then the screen; also on Ctrl+C, SIGTERM and a timeout.

Model: nfua-shell/tests/shell.sh (clean environment, sandbox HOME, stand-ins, sweep, guarded
removal), nfua-calc/tests/hidden.sh (portal switches), nfua-desktop/tests/hidden.sh (xfconf
seed), nfua-taskmgr/tests/harness.py (displayfd in Python, window-manager readiness poll),
autorunstuner/tests/test_gui.py (time limit with killpg).
"""

import argparse
import os
import re
import pwd
import shutil
import signal
import subprocess
import sys
import time

NO_BUS = "unix:path=/nonexistent/nfua-common-no-bus"     # = offscreen.NO_BUS (this file runs as a script)


def real_bus(address):
    return bool(address) and address != NO_BUS


LIB_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
if LIB_ROOT not in sys.path:                              # this file also runs as a script
    sys.path.insert(0, LIB_ROOT)
from nfua_common import automation, legacy  # noqa: E402
XFCONFD = "/usr/lib/x86_64-linux-gnu/xfce4/xfconf/xfconfd"
REAL_DISPLAYS = (":0", ":0.0", ":", "")
# 0.1.22.1: test screens never take :0-:99. LightDM's greeters for Switch user / Other user use the lowest
# free numbers (:1, :2 ...; a test Xvfb on :1 killed the greeter's X server 2026-11-16 13:02) and :99 is
# the automation browser. Xvfb 21.1 does NOT search upwards from a number given with -displayfd (a
# taken one is fatal), so the harness picks the number: the first one from FIRST_DISPLAY without a lock
# file or socket, the next on a lost race. NFUA_HIDDEN_FIRST_DISPLAY (>= 100) moves the start (tests).
FIRST_DISPLAY, LAST_DISPLAY = 100, 999
X_TRIES = 40
POWER_COMMANDS = ("xfce4-session-logout", "shutdown", "poweroff", "reboot", "halt", "pm-suspend",
                  "pm-hibernate")
# The user's own power helpers (a restart-to-other-OS command, a shutdown countdown ...) are found,
# not named: every command on the real PATH or in ~/.local/bin whose name starts with one of these
# gets a stand-in too (power_commands()).
POWER_PREFIXES = ("reboot-", "shutdown-", "poweroff-", "halt-", "suspend-", "hibernate-")
POWER_VERBS = ("poweroff", "reboot", "halt", "suspend", "hibernate", "hybrid-sleep", "kexec",
               "soft-reboot", "suspend-then-hibernate", "terminate-user", "terminate-session",
               "kill-user", "kill-session")
# Never activated on the private bus: the desktop portal (it mounts a FUSE folder in the runtime
# folder and asks for the keyring) and the keyring. QT_NO_XDG_DESKTOP_PORTAL alone does not keep
# Qt 6 from asking for the portal (seen 2026-11-14), so their activation files are shadowed.
BLOCKED_SERVICES = ("org.freedesktop.portal.Desktop", "org.freedesktop.portal.Documents",
                    "org.freedesktop.impl.portal.PermissionStore", "org.freedesktop.impl.portal.desktop.gtk",
                    "org.freedesktop.impl.portal.Secret", "org.freedesktop.secrets", "org.gnome.keyring")
BLOCKED_EXIT = 97                                   # a blocked service ran in the session
BLOCKED_TRACES = {"doc": "org.freedesktop.portal.Documents", "keyring": "org.gnome.keyring"}   # in the runtime folder
LOOK_CONF = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<!-- written by nfua_common.testing.hidden: the real user fonts, read from outside the sandbox HOME -->
<fontconfig><dir>%s</dir></fontconfig>
"""
NOISE = (b"dbus-daemon[", b"dbus-daemon:")          # activation messages of the private bus
SHORTCUTS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfce4-keyboard-shortcuts" version="1.0">
  <property name="commands" type="empty"><property name="custom" type="empty">
    <property name="override" type="bool" value="true"/></property></property>
  <property name="xfwm4" type="empty"><property name="custom" type="empty">
    <property name="override" type="bool" value="true"/>%s</property></property>
</channel>
"""
NO_SHORTCUTS_XML = SHORTCUTS_XML % ""


def _set_compositing(path, on):
    """use_compositing in the SANDBOX's xfwm4.xml (the copied real file says false, and xfwm4
    obeys the setting, not its --compositor argument alone)."""
    import xml.etree.ElementTree as ET
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except (OSError, ET.ParseError):
        root = ET.Element("channel", {"name": "xfwm4", "version": "1.0"})
        tree = ET.ElementTree(root)
    general = next((p for p in root.findall("property") if p.get("name") == "general"), None)
    if general is None:
        general = ET.SubElement(root, "property", {"name": "general", "type": "empty"})
    prop = next((p for p in general.findall("property") if p.get("name") == "use_compositing"), None)
    if prop is None:
        prop = ET.SubElement(general, "property", {"name": "use_compositing"})
    prop.set("type", "bool")
    prop.set("value", "true" if on else "false")
    tree.write(path, encoding="UTF-8", xml_declaration=True)


def shortcuts_xml(wm_keys=()):
    """The sandbox's xfce4-keyboard-shortcuts.xml: no command shortcuts at all, and only the
    xfwm4 shortcuts in `wm_keys` ((keys, action) pairs, e.g. ("<Alt>F4", "close_window_key"))."""
    from xml.sax.saxutils import quoteattr
    rows = "".join("\n    <property name=%s type=\"string\" value=%s/>" % (quoteattr(k), quoteattr(a)) for k, a in wm_keys)
    return SHORTCUTS_XML % rows


def real_home():
    return pwd.getpwuid(os.getuid()).pw_dir   # home-scan: ok (the harness's sandbox base and guards)


def fence(work, home=None):
    """The work folder must be a fresh place under ~/.cache or /tmp: never the home folder, the
    desktop, a config folder or a project."""
    home = home or real_home()
    w = os.path.realpath(work)
    ok = [os.path.join(home, ".cache") + os.sep, "/tmp" + os.sep]
    if not any(w.startswith(p) and len(w) > len(p) for p in ok):
        raise SystemExit("hidden: refusing work folder %s (must be under ~/.cache or /tmp)" % w)
    if len(w) > 70:
        raise SystemExit("hidden: work folder path too long for socket files: %s" % w)
    return w


def remove_work(work, home=None):
    """Delete a work folder made by this module; links inside are removed, never followed."""
    w = fence(work, home)
    if os.path.islink(work) or not os.path.exists(os.path.join(w, ".nfua-common-work")):
        return False
    shutil.rmtree(w, ignore_errors=True)
    return True


def _proc_env(pid):
    try:
        with open("/proc/%s/environ" % pid, "rb") as f:
            return f.read().split(b"\0")
    except OSError:
        return None


VFS_NAMES = ("wsdd", "gvfsd", "gvfs-")              # comm prefixes of the GIO / gvfs helpers


def _start_ticks(pid):
    try:
        with open("/proc/%s/stat" % pid) as f:
            return int(f.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def vfs_leftovers(since_ticks, marks=None):
    """gvfs / wsdd processes of this user started at or after `since_ticks` (a /proc start
    time, in clock ticks since boot) and still running: [(pid, comm)]. They are REPORTED, not
    ended (0.1.28): wsdd's AppArmor profile refuses signals from agent processes, so a
    session that made gvfsd start it (network discovery) cannot end it; it is idle and goes at
    log-off, or `kill <pid>` from the user's own terminal. GIO_USE_VFS=local in every harness
    keeps gvfs from being started at all. `marks` ("HOME=/x" ...): a process whose environment
    can be read counts only when it has one of them (not the real session's own gvfs); one whose
    environment cannot be read (wsdd under AppArmor) counts by its start time alone."""
    out, uid = [], os.getuid()
    bmarks = [m.encode() for m in (marks or ())]
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            if os.stat("/proc/" + pid).st_uid != uid:
                continue
            with open("/proc/%s/comm" % pid) as f:
                comm = f.read().strip()
        except OSError:
            continue
        if comm.startswith(VFS_NAMES):
            t = _start_ticks(pid)
            if t is None or t < since_ticks:
                continue
            env = _proc_env(pid) if bmarks else None
            if env and not any(m in env for m in bmarks):
                continue                                  # readable and not ours
            out.append((int(pid), comm))
    return sorted(out)


def sweep(marks, skip=(), rounds=((signal.SIGTERM, 0.7), (signal.SIGKILL, 0.3))):
    """End every process of this user whose environment has one of `marks` (strings like
    "HOME=/x"). Returns how many needed SIGKILL."""
    marks = [m.encode() for m in marks]
    me, uid, forced = os.getpid(), os.getuid(), 0
    for sig, pause in rounds:
        hit = 0
        for pid in os.listdir("/proc"):
            if not pid.isdigit() or int(pid) == me or int(pid) in skip:
                continue
            try:
                if os.stat("/proc/" + pid).st_uid != uid:
                    continue
            except OSError:
                continue
            env = _proc_env(pid)
            if env and any(m in env for m in marks):
                try:
                    os.kill(int(pid), sig)
                    hit += 1
                except OSError:
                    pass
        if not hit:
            break
        if sig == signal.SIGKILL:
            forced += hit
        time.sleep(pause)
    return forced


def power_commands(dirs=None, home=None):
    """POWER_COMMANDS plus every executable named POWER_PREFIXES* in DIRS (default: the real PATH,
    the real ~/.local/bin, /usr/local/bin, /usr/bin, /bin, /usr/sbin, /sbin), sorted."""
    if dirs is None:
        import pwd
        home = home or pwd.getpwuid(os.getuid()).pw_dir   # home-scan: ok (the harness's sandbox base and guards)
        dirs = [d for d in os.environ.get("PATH", "").split(":") if d] + [
            os.path.join(home, ".local", "bin"), "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    found = set(POWER_COMMANDS)
    for d in dirs:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            if n.startswith(POWER_PREFIXES) and os.access(os.path.join(d, n), os.X_OK):
                found.add(n)
    return sorted(found)


DEFAULT_SCREEN = "3840x2160"


def screen_size(screen=None):
    """(\"WxH\", depth) for Xvfb: SCREEN (the caller's --screen), else $NFUA_TEST_SCREEN (the
    shell's --profile small: 1366x768 / 1280x800), else 3840x2160; "WxHxDEPTH" sets the depth
    (default 24). ValueError for anything else."""
    text = (screen or os.environ.get("NFUA_TEST_SCREEN") or DEFAULT_SCREEN).strip().lower()
    m = re.fullmatch(r"(\d{2,5})x(\d{2,5})(?:x(8|15|16|24|30))?", text)
    if not m:
        raise ValueError("hidden: the screen size must be WxH or WxHxDEPTH, not %r" % text)
    return "%sx%s" % (m.group(1), m.group(2)), int(m.group(3) or 24)


def gtk_scale_env(scale):
    """GDK's variables for a test screen at SCALE (text): GDK_SCALE = the whole part, and at a
    fractional scale GDK_DPI_SCALE = SCALE / whole part (0.2.37), so GTK text is drawn at the full
    scale as in a real session at that scale (there the sign-in step writes the rest as /Xft/DPI:
    150 % = factor 1 + 144 dpi). Before 0.2.37 GTK text in a 1.5 test was at 96 dpi (1.0)."""
    try:
        v = float(scale)
    except (TypeError, ValueError):
        return {}
    whole = int(v)
    if v <= 0 or whole < 1:
        return {}
    out = {"GDK_SCALE": str(whole)}
    if v != whole:
        out["GDK_DPI_SCALE"] = "%g" % (v / whole)
    return out


class Session:
    def __init__(self, app="nfua", work=None, screen=None, dpi=96, scale=None, wm=True,
                 xfsettingsd=False, bus=True, real_home_kept=False, env=None, pass_vars=(),
                 path=(), keep=False, quiet=False, allow_services=(), look=("fonts", "icons", "themes"),
                 home=None, pass_prefixes=(), wm_keys=(), real_bin=False, compositor=False):
        """See the module text. quiet=True: no 'work folder kept' line.
        home: the sandbox HOME at this path (default <work>/home); pass_prefixes: copy the
        caller's variables with these name prefixes; wm_keys: (keys, action) pairs or a dict of
        xfwm4 shortcuts for the sandbox."""
        self.real_home = real_home()
        self.app = app
        self.work = fence(work or os.path.join(self.real_home, ".cache", app + "-test",
                                               "run-%d" % os.getpid()), self.real_home)
        self.screen, self.depth = screen_size(screen)
        if scale is None:                                 # the shell's --profile (NFUA_TEST_SCALE), else 2
            scale = os.environ.get("NFUA_TEST_SCALE") or "2"
        self.dpi, self.scale = dpi, str(scale or "")
        self.wm, self.xfsettingsd, self.bus = wm, xfsettingsd, bus
        self.real_home_kept = real_home_kept
        self.extra_env, self.pass_vars, self.extra_path = dict(env or {}), tuple(pass_vars), tuple(path)
        self.keep, self.quiet = keep, quiet
        self.allow_services = tuple(allow_services)
        self.look = tuple(look)
        self.pass_prefixes = tuple(pass_prefixes)
        self.real_bin = bool(real_bin)
        self.compositor = bool(compositor)
        if self.compositor and (real_home_kept or not wm):
            raise SystemExit("hidden: --compositor needs the sandbox HOME and the window manager "
                             "(the real xfwm4 setting is never touched)")
        for name in self.pass_vars:
            if automation.is_marker(name):
                raise SystemExit("hidden: --pass %r is refused (agent-session marker variable)" % name)
        for pre in self.pass_prefixes:
            up = pre.upper()
            bad_agent = any(up.startswith(p) or p.startswith(up) for p in automation.prefixes())
            if len(pre) < 4 or bad_agent or up.startswith(("DBUS", "XDG_", "DISP", "XAUTH", "SESSION")):
                raise SystemExit("hidden: --pass-prefix %r is too wide: name the app's own prefix (NFUA_X_)" % pre)
        self.wm_keys = tuple(wm_keys.items() if isinstance(wm_keys, dict) else wm_keys)
        for k, a in self.wm_keys:
            if not k or not a or not a.endswith("_key") or " " in a or "/" in a:
                raise SystemExit("hidden: --wm-key needs KEYS=ACTION with one of xfwm4's actions (close_window_key...): %r=%r" % (k, a))
        self.chosen_home = None
        if home:
            if real_home_kept:
                raise SystemExit("hidden: --home and --real-home exclude each other")
            self.chosen_home = fence(home, self.real_home)
        if self.wm_keys and (real_home_kept or not wm):
            raise SystemExit("hidden: --wm-key needs the sandbox HOME and the window manager")
        if self.extra_env.get("DISPLAY") in REAL_DISPLAYS and "DISPLAY" in self.extra_env:
            raise SystemExit("hidden: DISPLAY must stay the private screen")
        self.xvfb = None
        self.display = None
        self.env = None
        self.forced = 0
        self._children = []

    # ------------------------------------------------------------------ set-up
    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop(ok=exc[0] is None)

    def start(self):
        w, rh = self.work, self.real_home
        self.home = rh if self.real_home_kept else (self.chosen_home or os.path.join(w, "home"))
        for d in ("run", "bin", "guard", "logs"):
            os.makedirs(os.path.join(w, d), exist_ok=True)
        os.chmod(os.path.join(w, "run"), 0o700)
        open(os.path.join(w, ".nfua-common-work"), "w").close()
        if not self.real_home_kept:
            self._sandbox_home()
        self._stand_ins()
        self._block_services()
        if LIB_ROOT not in sys.path:
            sys.path.insert(0, LIB_ROOT)
        from nfua_common.testing import no_core_dumps      # 0.1.29: test crashes stay out of the journal
        no_core_dumps()
        self._start_xvfb()
        self.env = self._environment()
        return self

    def _sandbox_home(self):
        h, rh = self.home, self.real_home
        for d in (".config", ".cache", ".local/share/applications", ".local/bin", "Desktop"):
            os.makedirs(os.path.join(h, d), exist_ok=True)
        src, fc = os.path.join(rh, ".config/fontconfig"), os.path.join(h, ".config/fontconfig")
        if os.path.isdir(src) and not os.path.exists(fc):
            shutil.copytree(src, fc)
        # The real look is readable but never inside the sandbox HOME: $W/look/<part> -> the real
        # folder, found through XDG_DATA_DIRS (icons, themes) and fontconfig (fonts). A link in
        # HOME let an installer under test write REAL icon files (Search, 2026-11-15).
        look = os.path.join(self.work, "look")
        os.makedirs(look, exist_ok=True)
        for d in self.look:
            src, dst = os.path.join(rh, ".local/share", d), os.path.join(look, d)
            if os.path.isdir(src) and not os.path.lexists(dst):
                os.symlink(src, dst)
            mine = os.path.join(h, ".local/share", d)
            if os.path.islink(mine) and os.path.realpath(mine) == os.path.realpath(src):
                os.unlink(mine)                          # a kept HOME from before 0.1.11
            if not os.path.lexists(mine):
                os.makedirs(mine)
        if "fonts" in self.look and os.path.isdir(os.path.join(rh, ".local/share/fonts")):
            os.makedirs(os.path.join(fc, "conf.d"), exist_ok=True)
            with open(os.path.join(fc, "conf.d", "00-nfua-look.conf"), "w") as f:
                from xml.sax.saxutils import escape
                f.write(LOOK_CONF % escape(os.path.join(look, "fonts")))
        if self.wm or self.xfsettingsd:
            x = os.path.join(h, ".config/xfce4/xfconf/xfce-perchannel-xml")
            if not os.path.isdir(x):
                os.makedirs(x)
                for f in ("xsettings.xml", "xfwm4.xml"):
                    try:
                        shutil.copy(os.path.join(rh, ".config/xfce4/xfconf/xfce-perchannel-xml", f), x)
                    except OSError:
                        pass
                # no Xfce command shortcuts on the hidden screen (they would fire real launchers)
                with open(os.path.join(x, "xfce4-keyboard-shortcuts.xml"), "w") as f:
                    f.write(shortcuts_xml(self.wm_keys))
            elif self.wm_keys:                           # a HOME the suite prepared: only the shortcuts are ours
                with open(os.path.join(x, "xfce4-keyboard-shortcuts.xml"), "w") as f:
                    f.write(shortcuts_xml(self.wm_keys))
            if self.wm and self.compositor:
                _set_compositing(os.path.join(x, "xfwm4.xml"), True)

    def _stand_ins(self):
        """No real power action, ever: these only write down what they were asked. And no
        kill by name that reaches outside the session: `pkill` / `killall` are stand-ins in
        $W/guard, the FIRST folder on PATH (testing/sessionkill.py)."""
        b, calls = os.path.join(self.work, "bin"), os.path.join(self.work, "power-calls")
        tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sessionkill.py")
        for name in ("pkill", "killall"):     # kill-by-name: reviewed, names of the stand-in files, nothing is killed here
            self._script(os.path.join(self.work, "guard", name),
                         '#!/bin/sh\nexec /usr/bin/python3 "%s" %s "$@"\n' % (tool, name))
        for name in power_commands(home=self.real_home):
            self._script(os.path.join(b, name), '#!/bin/sh\necho "%s $*" >> "%s"\nexit 0\n' % (name, calls))
        cases = "|".join('*" %s "*' % v for v in POWER_VERBS)
        for name in ("systemctl", "loginctl"):
            self._script(os.path.join(b, name),
                         '#!/bin/sh\ncase " $* " in\n    %s)\n        echo "%s $*" >> "%s"; exit 0;;\nesac\n'
                         'exec /usr/bin/%s "$@"\n' % (cases, name, calls, name))

    def _block_services(self):
        d = os.path.join(self.work, "share", "dbus-1", "services")
        os.makedirs(d, exist_ok=True)
        for name in BLOCKED_SERVICES:
            if name not in self.allow_services:
                with open(os.path.join(d, name + ".service"), "w") as f:
                    f.write("[D-BUS Service]\nName=%s\nExec=/bin/false\n" % name)

    @staticmethod
    def _script(p, text):
        with open(p, "w") as f:
            f.write(text)
        os.chmod(p, 0o755)

    @staticmethod
    def display_taken(n):
        """A lock file or a socket (path or abstract) says an X server holds or held :n."""
        if os.path.exists("/tmp/.X%d-lock" % n) or os.path.exists("/tmp/.X11-unix/X%d" % n):
            return True
        try:
            with open("/proc/net/unix") as f:
                return any(line.rstrip().endswith("@/tmp/.X11-unix/X%d" % n) for line in f)
        except OSError:
            return False

    @classmethod
    def free_displays(cls):
        """Display numbers worth trying, lowest first: FIRST_DISPLAY (or NFUA_HIDDEN_FIRST_DISPLAY,
        never below it) up to LAST_DISPLAY, the taken ones left out."""
        first = FIRST_DISPLAY
        try:
            first = max(FIRST_DISPLAY, int(legacy.getenv("NFUA_HIDDEN_FIRST_DISPLAY") or FIRST_DISPLAY))
        except ValueError:
            pass
        return (n for n in range(first, LAST_DISPLAY + 1) if not cls.display_taken(n))

    def _start_xvfb(self):
        tried = []
        for n in self.free_displays():
            tried.append(n)
            if self._try_xvfb(n) or len(tried) >= X_TRIES:
                break
        if self.display is None:
            raise SystemExit("hidden: no private display from :%d to :%d (tried %s): nothing run" %
                             (FIRST_DISPLAY, LAST_DISPLAY, ", ".join(":%d" % n for n in tried[:5]) or "none free"))
        with open(os.path.join(self.work, "displaynum"), "w") as f:
            f.write(self.display[1:] + "\n")

    def _try_xvfb(self, n):
        """Start Xvfb on :n; True with self.display set when it reported :n through -displayfd."""
        self.display = None
        r, wfd = os.pipe()
        log = open(os.path.join(self.work, "logs", "xvfb.log"), "ab")
        cmd = ["Xvfb", ":%d" % n, "-displayfd", str(wfd), "-screen", "0", "%sx%d" % (self.screen, self.depth), "-nolisten", "tcp",
               "-noreset"]
        if self.dpi:
            cmd += ["-dpi", str(self.dpi)]
        try:
            self.xvfb = subprocess.Popen(cmd, pass_fds=(wfd,), stdin=subprocess.DEVNULL, stdout=log,
                                         stderr=log, start_new_session=True,
                                         env={"PATH": "/usr/bin:/bin", "HOME": self.work})
        finally:
            os.close(wfd)
            log.close()
        num, end = b"", time.monotonic() + 10
        os.set_blocking(r, False)
        while not num.endswith(b"\n") and time.monotonic() < end:
            try:
                part = os.read(r, 16)
            except BlockingIOError:
                part = None
            if part == b"" or self.xvfb.poll() is not None:
                break
            if part:
                num += part
            else:
                time.sleep(0.02)
        os.close(r)
        got = num.decode(errors="replace").strip()
        if got != str(n) or n < FIRST_DISPLAY:
            self._kill_xvfb()                 # lost a race for :n (or no answer): the next number
            self.xvfb = None
            return False
        self.display = ":%d" % n
        return True

    def _environment(self):
        w, h = self.work, self.home
        user = pwd.getpwuid(os.getuid()).pw_name
        path = [os.path.join(w, "guard")] + list(self.extra_path) + [os.path.join(w, "bin")]
        if not self.real_home_kept:
            path.append(os.path.join(h, ".local/bin"))
        path += ["/usr/local/bin", "/usr/bin", "/bin"]
        if self.real_bin and not self.real_home_kept:
            path.append(os.path.join(self.real_home, ".local/bin"))     # last: only what nothing else has
        env = {
            "PATH": ":".join(path), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "NFUA_SHELL_REGION": "en_US:en_US", "NFUA_LANGUAGE": "en", "NFUA_SHELL_THEME": "dark", "NFUA_SHELL_SCALE_DEFAULT": "2", "NFUA_SHELL_FONT_SMOOTHING": "off", "USER": user, "LOGNAME": user,
            "HOME": h, "XDG_RUNTIME_DIR": os.path.join(w, "run"), "DISPLAY": self.display,
            "XDG_CURRENT_DESKTOP": "XFCE", "GDK_BACKEND": "x11", "NO_AT_BRIDGE": "1",
            "QT_QPA_PLATFORM": "xcb", "QT_NO_XDG_DESKTOP_PORTAL": "1", "GTK_USE_PORTAL": "0",
            "GVFS_DISABLE_FUSE": "1", "GIO_USE_VFS": os.environ.get("GIO_USE_VFS") or "local", "PYTHONFAULTHANDLER": "1", "PYTHONPATH": LIB_ROOT, "NFUA_COMMON": LIB_ROOT,
            "XDG_DATA_DIRS": os.path.join(w, "share") + ":" + os.path.join(w, "look") + ":/usr/local/share:/usr/share",
            "NFUA_LOOK": os.path.join(w, "look"),
            "W": w, "REAL_HOME": self.real_home, "NFUA_COMMON_HIDDEN": "1", "NFUA_HARNESS": "hidden", "NFUA_HIDDEN_DISPLAY": self.display, "NFUA_HIDDEN_PID": str(os.getpid()),
            "NFUA_COMMON_RESTART_TEST": os.path.join(w, "restart-calls"),
            "NFUA_SYSTEM_XFCONF_DIR": "",
            # dry-run switches of the existing power paths (taskbar menu, restart-to-other-OS command, countdown, start menu)
            "NFUA_TASKBAR_POWER_DRYRUN": os.path.join(w, "power-dryrun.log"),
            "REBOOT_TO_DRYRUN": "1", "SHUTDOWN_DRYRUN": "1", "NFUA_STARTMENU_DRYRUN": "1",
        }
        if not self.real_home_kept:
            env.update(XDG_CONFIG_HOME=os.path.join(h, ".config"), XDG_CACHE_HOME=os.path.join(h, ".cache"),
                       XDG_DATA_HOME=os.path.join(h, ".local/share"), XDG_STATE_HOME=os.path.join(h, ".local/state"),
                       XDG_BIN_HOME=os.path.join(h, ".local/bin"))     # 0.2.2: state + bin too (Game Mode wrote a real log)
        else:
            env["NFUA_TEST_REAL_HOME"] = "1"            # --real-home: nfua_common.paths allows reading it
        if self.scale:
            env.update(QT_SCREEN_SCALE_FACTORS=self.scale, GDK_SCALE=self.scale.split(".")[0])
            env.update(gtk_scale_env(self.scale))
        given = set(self.extra_env)
        for name in self.pass_vars:
            if name in os.environ and not automation.is_marker(name):
                env[name] = os.environ[name]
                given.add(name)
        for name, value in os.environ.items():
            if name.startswith(self.pass_prefixes) and self.pass_prefixes and not automation.is_marker(name):
                env[name] = value
                given.add(name)
        if not self.bus:                             # --no-bus: an address that leads nowhere (0.1.21)
            env["DBUS_SESSION_BUS_ADDRESS"] = NO_BUS
        if LIB_ROOT not in sys.path:                          # hidden.py also runs as a script
            sys.path.insert(0, LIB_ROOT)
        from nfua_common.testing import apply_sudo_shim       # 0.1.27: no root for tests (sudo shim first)
        apply_sudo_shim(env, src=os.environ)
        env.update(self.extra_env)
        if legacy.mirroring():                               # 0.2.0: called through the alias's old names
            legacy.mirror_env(env, explicit=given)
        if env.get("DISPLAY") in REAL_DISPLAYS:
            raise SystemExit("hidden: DISPLAY must stay the private screen")
        return env

    # ------------------------------------------------------------------ running
    def command(self, argv):
        """`argv` wrapped so it runs inside the private bus with the window manager up."""
        inner = [sys.executable, os.path.realpath(__file__), "--inner"]
        if self.wm:
            inner.append("--wm")
        if self.compositor:
            inner.append("--compositor")
        if self.xfsettingsd:
            inner.append("--xfsettingsd")
        inner += ["--"] + list(argv)
        return (["dbus-run-session", "--"] if self.bus else []) + inner

    def popen(self, argv, **kw):
        """Start `argv` in the session (own process group); the caller waits for it."""
        kw.setdefault("stdin", subprocess.DEVNULL)
        p = subprocess.Popen(self.command(argv), env=self.env, start_new_session=True, **kw)
        self._children.append(p)
        return p

    def run(self, argv, timeout=None, cwd=None):
        """Run `argv` to its end; returns its exit code (124 after a timeout). Its stderr goes
        to logs/session.log in full and to our stderr without the private bus's own chatter."""
        import threading
        log = open(os.path.join(self.work, "logs", "session.log"), "ab")
        p = self.popen(argv, cwd=cwd, stderr=subprocess.PIPE)

        def pump():
            for line in p.stderr:
                log.write(line)
                if not line.startswith(NOISE):
                    sys.stderr.buffer.write(line)
                    sys.stderr.buffer.flush()

        t = threading.Thread(target=pump, daemon=True)
        t.start()
        try:
            try:
                rc = p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                print("hidden: timeout after %s s: ending the test" % timeout, file=sys.stderr)
                self._killpg(p)
                rc = 124
            t.join(timeout=2)
            return rc
        finally:
            log.close()

    @staticmethod
    def _killpg(p):
        for sig, pause in ((signal.SIGTERM, 1.0), (signal.SIGKILL, 0)):
            try:
                os.killpg(p.pid, sig)
            except OSError:
                return
            try:
                p.wait(timeout=pause or None)
                return
            except subprocess.TimeoutExpired:
                pass

    # ------------------------------------------------------------------ the end
    def _kill_xvfb(self):
        if self.xvfb and self.xvfb.poll() is None:
            self.xvfb.terminate()
            try:
                self.xvfb.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.xvfb.kill()
                self.xvfb.wait()

    def power_calls(self):
        """Lines the power stand-ins and dry-run switches wrote: must be empty unless the test
        asked for a power action on purpose."""
        out = []
        for f in ("power-calls", "power-dryrun.log"):
            try:
                with open(os.path.join(self.work, f)) as fh:
                    out += [l.rstrip("\n") for l in fh if l.strip()]
            except OSError:
                pass
        return out

    def stop(self, ok=True):
        for p in self._children:
            if p.poll() is None:
                self._killpg(p)
        marks = ["XDG_RUNTIME_DIR=" + os.path.join(self.work, "run")]
        if self.display:
            marks += ["DISPLAY=" + self.display, "DISPLAY=" + self.display + ".0"]
        if not self.real_home_kept:
            marks.append("HOME=" + self.home)
        skip = (self.xvfb.pid,) if self.xvfb else ()
        self.forced = sweep(marks, skip=skip)
        self.vfs_left = vfs_leftovers(_start_ticks(os.getpid()) or 0, marks)
        if self.vfs_left:                       # reported, never ended (see vfs_leftovers)
            print("hidden: left running, not ended (gvfs / wsdd; AppArmor may refuse our signals; "
                  "idle, goes at log-off or `kill <pid>` in your own terminal): %s"
                  % ", ".join("%s pid %d" % (c, p) for p, c in self.vfs_left), file=sys.stderr)
        self._kill_xvfb()
        if ok and not self.keep:
            remove_work(self.work, self.real_home)
        elif not self.quiet:
            print("hidden: work folder kept: %s  (logs in %s/logs)" % (self.work, self.work), file=sys.stderr)


# ---------------------------------------------------------------------- inside the bus
_SHOT = """
import sys
from PyQt6.QtGui import QGuiApplication
app = QGuiApplication(["nfua-shot"])
pm = app.primaryScreen().grabWindow(int(sys.argv[2]))
sys.exit(0 if not pm.isNull() and pm.save(sys.argv[1], "PNG") else 1)
"""


def shot(path, window=0, display=None):
    """Save a picture of the hidden screen (or of one window, by its X id) as PNG, in device
    pixels. For use INSIDE a hidden session (bash: `nfua_shot FILE [WINDOW]`); it refuses the
    real screen `:0` and a missing display. Returns True when the file was written."""
    display = display or os.environ.get("DISPLAY", "")
    if not display.startswith(":") or display.split(".")[0] in (":0", ":"):
        raise RuntimeError("shot: refusing display %r (only a private hidden screen)" % display)
    env = {k: v for k, v in os.environ.items()
           if k not in ("QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "QT_AUTO_SCREEN_SCALE_FACTOR",
                        "WINIT_X11_SCALE_FACTOR", "WAYLAND_DISPLAY")}
    env.update(DISPLAY=display, QT_QPA_PLATFORM="xcb", QT_ENABLE_HIGHDPI_SCALING="0", QT_QPA_PLATFORMTHEME="generic",
               QT_NO_XDG_DESKTOP_PORTAL="1")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    try:
        r = subprocess.run([sys.executable, "-c", _SHOT, os.path.abspath(path), str(int(window))], env=env,
                           capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and os.path.isfile(path)


_PAINTED = """
import sys, time
from PyQt6.QtGui import QGuiApplication
app = QGuiApplication(["nfua-painted"])
wid, end = int(sys.argv[1]), time.monotonic() + float(sys.argv[2])
while True:
    img = app.primaryScreen().grabWindow(wid).toImage()
    if not img.isNull() and img.width() > 1:
        first, step = img.pixel(0, 0), max(1, min(img.width(), img.height()) // 64)
        if any(img.pixel(x, y) != first for y in range(0, img.height(), step) for x in range(0, img.width(), step)):
            sys.exit(0)
    if time.monotonic() >= end:
        sys.exit(1)
    time.sleep(0.05)
"""


def wait_painted(window, timeout=5.0, display=None):
    """Wait until the window with this X id shows a picture (more than one colour), as seen
    from OUTSIDE the app: a mapped window is not a painted one, and an app whose socket answers
    at once is asked before its first paint. True when painted within `timeout` seconds. Only
    on a hidden screen (bash: `nfua_wait_painted WINDOW [SECONDS]`). A window that really is one
    flat colour never passes: use the app's own `painted` status then (qt.widgets.PaintWatch)."""
    display = display or os.environ.get("DISPLAY", "")
    if not display.startswith(":") or display.split(".")[0] in (":0", ":"):
        raise RuntimeError("wait_painted: refusing display %r (only a private hidden screen)" % display)
    env = {k: v for k, v in os.environ.items()
           if k not in ("QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "QT_AUTO_SCREEN_SCALE_FACTOR",
                        "WINIT_X11_SCALE_FACTOR", "WAYLAND_DISPLAY")}
    env.update(DISPLAY=display, QT_QPA_PLATFORM="xcb", QT_ENABLE_HIGHDPI_SCALING="0", QT_QPA_PLATFORMTHEME="generic",
               QT_NO_XDG_DESKTOP_PORTAL="1")
    try:
        r = subprocess.run([sys.executable, "-c", _PAINTED, str(int(window)), str(float(timeout))], env=env,
                           capture_output=True, timeout=timeout + 30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def blocked_ran(work, env=None):
    """Names of the blocked services (desktop portal, keyring) that ran in this session all the
    same: they own their name on the private bus now, or left their folder in the private
    runtime folder (`doc` = the document portal's FUSE mount, `keyring`). Services let through
    with --allow are not counted. [] = clean."""
    env = os.environ if env is None else env
    blocked = [n for n in BLOCKED_SERVICES
               if os.path.exists(os.path.join(work, "share", "dbus-1", "services", n + ".service"))]
    ran = []
    if real_bus(env.get("DBUS_SESSION_BUS_ADDRESS")) and blocked:
        try:
            r = subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.DBus",
                                "/org/freedesktop/DBus", "org.freedesktop.DBus.ListNames"],
                               capture_output=True, text=True, timeout=10, env=dict(env))
            owned = set(r.stdout.replace('"', " ").split())
        except (OSError, subprocess.SubprocessError):
            owned = set()
        ran += [n for n in blocked if n in owned]
    for folder, name in BLOCKED_TRACES.items():
        if name in blocked and name not in ran and os.path.lexists(os.path.join(work, "run", folder)):
            ran.append("%s (left %s in the runtime folder)" % (name, folder))
    return ran


def _inner(args):
    """Runs inside dbus-run-session: window manager up, the command, then everything else on
    this bus ended."""
    w = os.environ["W"]
    helpers = []

    def spawn(name, argv):
        try:
            with open(os.path.join(w, "logs", name + ".log"), "ab") as log:
                helpers.append(subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log))
        except OSError as e:
            print("hidden: cannot start %s: %s" % (name, e), file=sys.stderr)

    if (args.wm or args.xfsettingsd) and os.path.exists(XFCONFD) and real_bus(os.environ.get("DBUS_SESSION_BUS_ADDRESS")):
        spawn("xfconfd", [XFCONFD])
        time.sleep(0.3)
    if args.xfsettingsd:
        spawn("xfsettingsd", ["xfsettingsd", "--no-daemon"])
    if args.wm:
        spawn("xfwm4", ["xfwm4", "--compositor=%s" % ("on" if args.compositor else "off"), "--sm-client-disable"])
        end = time.monotonic() + 8
        while time.monotonic() < end:                # ready = the EWMH check window is announced
            r = subprocess.run(["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], capture_output=True, text=True)
            if "window id" in r.stdout:
                break
            time.sleep(0.1)
        else:
            print("hidden: xfwm4 did not come up in 8 s", file=sys.stderr)
    try:
        rc = subprocess.run(args.command).returncode
    except FileNotFoundError:
        print("hidden: command not found: %s" % args.command[0], file=sys.stderr)
        rc = 127
    except KeyboardInterrupt:
        rc = 130
    for p in helpers:
        if p.poll() is None:
            p.terminate()
    ran = blocked_ran(w)
    if ran:
        print("hidden: FAIL: blocked service(s) ran in this session: %s\n"
              "hidden:   the blockers live in $W/share on XDG_DATA_DIRS: a suite that sets XDG_DATA_DIRS must\n"
              "hidden:   ADD to it (XDG_DATA_DIRS=mine:$XDG_DATA_DIRS), or allow the service with --allow NAME"
              % ", ".join(ran), file=sys.stderr)
        try:
            with open(os.path.join(w, "blocked-ran"), "w") as f:
                f.write("\n".join(ran) + "\n")
        except OSError:
            pass
        rc = BLOCKED_EXIT
    bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    if real_bus(bus):                                # everything on this private bus goes with the test (never NO_BUS: shared by every screenless run)
        sweep(["DBUS_SESSION_BUS_ADDRESS=" + bus], skip=(os.getppid(),), rounds=((signal.SIGTERM, 0.3),))
    return rc if rc >= 0 else 128 - rc


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--shot"]:                     # hidden.py --shot FILE [WINDOW]: inside a session
        if len(argv) not in (2, 3):
            print("usage: hidden.py --shot FILE [WINDOW-ID]", file=sys.stderr)
            return 2
        try:
            ok = shot(argv[1], int(argv[2], 0) if len(argv) == 3 else 0)
        except (RuntimeError, ValueError) as e:
            print("hidden: %s" % e, file=sys.stderr)
            return 2
        return 0 if ok else 1
    if argv[:1] == ["--wait-painted"]:             # hidden.py --wait-painted WINDOW [SECONDS]
        try:
            return 0 if wait_painted(int(argv[1], 0), float(argv[2]) if len(argv) > 2 else 5.0) else 1
        except (RuntimeError, ValueError, IndexError) as e:
            print("hidden: --wait-painted WINDOW-ID [SECONDS]: %s" % e, file=sys.stderr)
            return 2
    ap = argparse.ArgumentParser(prog="hidden", description="Run a command on a private hidden screen.",
                                 epilog="See the module text for what is set up.")
    ap.add_argument("--inner", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--app", default="nfua")
    ap.add_argument("--work")
    ap.add_argument("--screen", default=None, help="WxH[xDEPTH]; default $NFUA_TEST_SCREEN, else 3840x2160")
    ap.add_argument("--dpi", type=int, default=96)
    ap.add_argument("--scale", default=None, help="default $NFUA_TEST_SCALE, else 2; 0 = leave unset")
    ap.add_argument("--wm", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--no-wm", action="store_true")
    ap.add_argument("--compositor", action="store_true")
    ap.add_argument("--xfsettingsd", action="store_true")
    ap.add_argument("--no-bus", action="store_true")
    ap.add_argument("--real-home", action="store_true")
    ap.add_argument("--env", action="append", default=[], metavar="K=V")
    ap.add_argument("--pass", dest="pass_vars", action="append", default=[], metavar="NAME")
    ap.add_argument("--pass-prefix", dest="pass_prefixes", action="append", default=[], metavar="PREFIX")
    ap.add_argument("--home")
    ap.add_argument("--real-bin", action="store_true")
    ap.add_argument("--wm-key", dest="wm_keys", action="append", default=[], metavar="KEYS=ACTION")
    ap.add_argument("--path", action="append", default=[], metavar="DIR")
    ap.add_argument("--allow", action="append", default=[], metavar="NAME")
    ap.add_argument("--look", default="fonts,icons,themes")
    ap.add_argument("--timeout", type=float)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("command", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.command[:1] == ["--"]:
        args.command = args.command[1:]
    if not args.command:
        ap.error("no command given")
    if args.inner:
        return _inner(args)
    bad = [e for e in args.env if "=" not in e]
    if bad:
        ap.error("--env needs K=V: %s" % bad[0])
    bad = [e for e in args.wm_keys if "=" not in e]
    if bad:
        ap.error("--wm-key needs KEYS=ACTION: %s" % bad[0])
    s = Session(app=args.app, work=args.work, screen=args.screen, dpi=args.dpi,
                scale="" if args.scale in ("0", "") else args.scale, wm=not args.no_wm,
                xfsettingsd=args.xfsettingsd, bus=not args.no_bus, real_home_kept=args.real_home,
                env=dict(e.split("=", 1) for e in args.env), pass_vars=args.pass_vars, path=args.path,
                keep=args.keep, allow_services=args.allow, home=args.home, pass_prefixes=args.pass_prefixes, real_bin=args.real_bin, compositor=args.compositor,
                wm_keys=[e.rsplit("=", 1) for e in args.wm_keys],
                look=[x for x in args.look.split(",") if x in ("fonts", "icons", "themes")])

    def on_signal(signum, _frame):
        s.stop(ok=False)
        sys.exit(128 + signum)

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGHUP, on_signal)
    rc = 1
    try:
        s.start()
        rc = s.run(args.command, timeout=args.timeout)
    except KeyboardInterrupt:
        rc = 130
    finally:
        s.stop(ok=rc == 0)
    if s.forced:
        print("hidden: %d left-over process(es) had to be killed by force" % s.forced, file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
