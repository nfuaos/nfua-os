"""Install helpers: launcher, .desktop entry, autostart entry, icons, with an exact `--undo`
(standard library only).

    from nfua_common.installer import Installer
    ins = Installer("nfua-calc", here=HERE)               # state: <config>/nfua-calc/install-state.json
    ins.launcher("nfua-calc", ["/usr/bin/python3", HERE + "/run.py"])
    ins.desktop_entry("nfua-calc", Name="Calculator", Exec=ins.bin("nfua-calc"), Icon="nfua-calc",
                      Categories="Utility;Calculator;")
    ins.autostart("nfua-calc", Name="Calculator", Exec="/usr/bin/python3 %s/run.py --daemon" % HERE)
    ins.icon_file("nfua-calc", 48, "/path/to/48.png")     # or ins.icon_bytes(name, size, data)
    ins.xfce_hotkey("<Super>r", ins.bin("nfua-run"))      # live at once; undo puts the old one back
    ins.finish()                                          # saves the state, refreshes the caches
    ...
    ins.undo()                                            # puts back / removes exactly what it did

Rules built in:
  * 0.2.31: an automation session never changes the real home: every change (write, link, hotkey,
    undo) and every main_flags action but --status refuses (exit 3) when THIS process has a marker
    variable (`nfua_common.automation`) and HOME is the user's real home (`automation.session_problem`,
    `automation.refuse` for an install.py that does not use Installer). A test HOME, or a deploy
    started with `env -i`, passes. 0.2.32: as root (sudo) it also walks the parent processes up to
    pid 1 and refuses when any of them has a marker variable, failing closed on unreadable /proc entries.
  * Every path comes from XDG_CONFIG_HOME / XDG_DATA_HOME / HOME, so an installer runs unchanged
    inside a test sandbox; `fence=DIR` refuses to write anywhere outside DIR (tests).
  * Before a file is written, what was there is remembered in the state file (its text, or
    "absent", or the link target). `undo()` restores that, and only when the file is still the
    one this installer wrote (a file the user changed since is left alone and reported).
  * A second install does not overwrite the remembered original.
  * Writes are atomic; /usr/bin/python3 is named in full (autostart has no PATH promise).

Staged system install for packaging (0.2.15; the ISO's /usr layout, nfua-iso README 4.3 with the
M3 corrections, contract K1 of 0.2.42):

    def system(st):                                   # st = Stage("nfua-calc", destdir, here=HERE)
        st.code(extra_skip=("shots", "./install.py")) # HERE -> DIR/usr/lib/nfua/nfua-calc/ (no tests, *.md,
                                                      # .git folder or file, top-level packaging/; "./x" = top file)
        st.link("/usr/share/icons/x/cursors/hand", "pointer")   # 0.2.43: a relative link inside DIR
        st.launcher("nfua-calc")                      # DIR/usr/bin/nfua-calc: exec python3 .../run.py
        st.desktop_entry("nfua-calc", Name="Calculator", Exec="nfua-calc", Icon="nfua-calc")
        st.autostart("nfua-calc-daemon", Name="...", Exec="nfua-calc --daemon")
                                                      # /etc/xdg/xdg-nfua/autostart, OnlyShowIn=XFCE;
        st.icon_file("nfua-calc", 48, HERE + "/icons/app/calc_48.png")
        st.user_unit("nfua-calc.service", text)       # /usr/lib/systemd/user (not enabled)
        st.helper("nfua-calc-helper", source=HERE + "/service/helper.py")      # /usr/libexec/nfua/
        st.dbus_system_service("io.github.nfuaos.Calc1", st.helper_path("nfua-calc-helper"))
        st.dbus_policy("io.github.nfuaos.Calc1")      # /usr/share/dbus-1/system.d (default policy)
        st.dbus_session_service("io.github.nfuaos.CalcPortal", "/usr/bin/nfua-calc --serve",
                                systemd_service="nfua-calc.service")   # /usr/share/dbus-1/services
        st.polkit("io.github.nfuaos.calc", source=HERE + "/polkit/calc.policy")
        st.system_unit("nfua-calc-x.service", text)   # /usr/lib/systemd/system (not enabled)
        st.system_defaults("settings.json", text)     # /etc/xdg/nfua/calc/settings.json (a conffile)
        st.cc("/usr/lib/nfua/nfua-calc/client", ["client.c"], defines={"RUN_PY": st.app_dir() + "/run.py"})
        st.build(["make", "-C", "native", "DESTDIR=" + st.destdir]); st.add_built("/usr/lib/nfua/nfua-calc/x")
    sys.exit(main_flags(sys.argv[1:], install, undo, status, system=system))
    # install.py --system --destdir DIR

A Stage writes ONLY under DIR, only into /usr and /etc paths (never /usr/local), never into a home
folder and never into the real root (DIR "/" is refused); nothing is remembered for undo (the
package manager owns the files). Build steps run with a clean environment (PATH and
SOURCE_DATE_EPOCH kept, HOME / TMPDIR = DIR/.nfua-build, removed when system(st) returns).
`st.conffiles()` lists the staged /etc files. State folders (/var/lib/nfua-<app>) are made by the
helper at run time, never staged. Test helper for an app's own suite: `nfua_common.testing.stage`;
the layout lint: `nfua_common.packaging.stage_problems(DIR)`. Per-user first-run setup belongs in the app's first start or Welcome.

Model: nfua-search/install.py (state file, atomic writes, restore-only-if-still-ours),
nfua-alttab/install.py (fence, strict undo with a result), nfua-calc/install.py (launcher
wrapper, hicolor sizes, both cache refreshes), nfua-run/install.py (Xfce hotkey with its
startup-notify flag, put back only while it is still ours). Session client lists and mimeapps
are NOT covered: they stay in the apps' installers.
"""

import hashlib
import json
import os
import shlex
import subprocess
import sys
from nfua_common import automation as _automation
from nfua_common import legacy

AUTOSTART_KEYS = {"NoDisplay": "true", "StartupNotify": "false", "OnlyShowIn": "XFCE;"}
# 0.2.40: the on / off lines of an autostart entry are the USER's choice (NFUA Startup turns an entry
# off with Hidden=true, other tools with X-GNOME-Autostart-enabled=false, Xfce marks its own override):
# a reinstall keeps them as the replaced file has them (off stays off, on stays on).
AUTOSTART_USER_KEYS = ("Hidden", "X-GNOME-Autostart-enabled", "X-XFCE-Autostart-Override")


def desktop_keys(path, wanted, section="Desktop Entry"):
    """{key: value} of the WANTED keys in SECTION of an existing .desktop file ({} when it cannot
    be read). The last line of a key wins, as in GLib's key files."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read(1 << 20)
    except OSError:
        return out
    inside = False
    for line in text.splitlines():
        ln = line.strip()
        if ln.startswith("[") and ln.endswith("]"):
            inside = ln[1:-1] == section
            continue
        if inside and "=" in ln and not ln.startswith("#"):
            k, _sep, v = ln.partition("=")
            if k.strip() in wanted:
                out[k.strip()] = v.strip()
    return out


# 0.2.42 (plan Q7, contract K5): the agent-session guard lives in nfua_common.automation (neutral
# name, the marker variables named only in data/automation.txt).
is_agent_env_key = _automation.is_agent_env_key
agent_env_vars = _automation.agent_env_vars
agent_in_tree = _automation.agent_in_tree


def __getattr__(name):
    if name == "AGENT_ENV_PREFIXES":
        return _automation.prefixes()
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
_real_home = _automation._real_home
_homes_of = _automation._homes_of
_test_home = _automation._test_home
_ancestor_problem = _automation.ancestor_problem


def _home():
    return os.path.expanduser("~")


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(_home(), ".config")


def data_home():
    return os.environ.get("XDG_DATA_HOME") or os.path.join(_home(), ".local", "share")


def bin_dir():
    return os.path.join(_home(), ".local", "bin")


def desktop_text(section="Desktop Entry", actions=None, **keys):
    """A .desktop file's text. Keys in the order given; `actions` = {id: {Name:..., Exec:...}}."""
    keys = dict({"Type": "Application"}, **keys)
    if actions:
        keys["Actions"] = "".join(a + ";" for a in actions)
    lines = ["[%s]" % section] + ["%s=%s" % (k, _value(v)) for k, v in keys.items()]
    for a, sub in (actions or {}).items():
        lines += ["", "[Desktop Action %s]" % a] + ["%s=%s" % (k, _value(v)) for k, v in sub.items()]
    return "\n".join(lines) + "\n"


def _value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return "".join(str(x) + ";" for x in v)
    return str(v)


def launcher_text(argv):
    return "#!/bin/sh\nexec %s \"$@\"\n" % " ".join(shlex.quote(a) for a in argv)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class Installer:
    def __init__(self, app, here=None, state_file=None, fence=None, quiet=False):
        self.app, self.here, self.quiet = app, here, quiet
        self.fence = os.path.realpath(fence) if fence else legacy.getenv("NFUA_COMMON_INSTALL_FENCE") or None
        self.state_file = state_file or os.path.join(config_home(), app, "install-state.json")
        self.state = self._load()
        self.touched_icons = self.touched_desktop = False
        self.problems = []

    # ------------------------------------------------------------------ paths
    def bin(self, name):
        return os.path.join(bin_dir(), name)

    def applications(self, name):
        return os.path.join(data_home(), "applications", name + ".desktop")

    def autostart_path(self, name):
        return os.path.join(config_home(), "autostart", name + ".desktop")

    def icon_path(self, name, size, ext="png"):
        folder = "scalable" if size in ("scalable", 0) else "%dx%d" % (size, size)
        return os.path.join(data_home(), "icons", "hicolor", folder, "apps", "%s.%s" % (name, ext))

    # ------------------------------------------------------------------ state
    def _load(self):
        try:
            with open(self.state_file, encoding="utf-8") as f:
                st = json.load(f)
            return st if isinstance(st, dict) and isinstance(st.get("files"), dict) else {"files": {}}
        except (OSError, ValueError):
            return {"files": {}}

    def _save(self):
        self._guard(self.state_file)
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        tmp = "%s.tmp%d" % (self.state_file, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.state_file)

    def _guard(self, path):
        if self.fence:
            p = os.path.realpath(os.path.dirname(path))
            if not (p + os.sep).startswith(self.fence + os.sep):
                raise SystemExit("%s install: refusing to write outside %s: %s" % (self.app, self.fence, path))

    def say(self, *a):
        if not self.quiet:
            print(*a)

    @staticmethod
    def _snapshot(path):
        """What is at `path` now, in a form undo can put back."""
        if os.path.islink(path):
            return {"kind": "link", "target": os.readlink(path)}
        if not os.path.exists(path):
            return {"kind": "absent"}
        with open(path, "rb") as f:
            data = f.read()
        try:
            return {"kind": "text", "text": data.decode("utf-8"), "mode": os.stat(path).st_mode & 0o777}
        except UnicodeDecodeError:
            return {"kind": "binary", "hex": data.hex(), "mode": os.stat(path).st_mode & 0o777}

    # ------------------------------------------------------------------ writing
    def write(self, path, data, mode=0o644):
        """Write a file (text or bytes), remembering what was there the first time."""
        _automation.refuse(self.app)
        self._guard(path)
        raw = data.encode("utf-8") if isinstance(data, str) else data
        rec = self.state["files"].get(path)
        if rec is None:
            rec = self.state["files"][path] = {"before": self._snapshot(path)}
        rec["ours"] = _sha(raw)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.islink(path):
            os.unlink(path)
        tmp = "%s.tmp%d" % (path, os.getpid())
        with open(tmp, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
        self._save()
        self.say("installed", path)
        return path

    def link(self, path, target):
        """A symlink (launchers that must resolve to the project file)."""
        _automation.refuse(self.app)
        self._guard(path)
        rec = self.state["files"].get(path)
        if rec is None:
            rec = self.state["files"][path] = {"before": self._snapshot(path)}
        rec["ours"] = "link:" + target
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.tmp%d" % (path, os.getpid())
        os.symlink(target, tmp)
        os.replace(tmp, path)
        self._save()
        self.say("installed", path, "->", target)
        return path

    def launcher(self, name, argv):
        """~/.local/bin/<name>: a /bin/sh wrapper that execs argv + the caller's arguments."""
        return self.write(self.bin(name), launcher_text(argv), 0o755)

    def desktop_entry(self, name, actions=None, **keys):
        self.touched_desktop = True
        return self.write(self.applications(name), desktop_text(actions=actions, **keys))

    def autostart(self, name, **keys):
        """~/.config/autostart/<name>.desktop with the house keys (NoDisplay, no startup
        notification, Xfce only); pass a key to override one. The user's on / off lines of the
        file it replaces (AUTOSTART_USER_KEYS: Hidden, X-GNOME-Autostart-enabled,
        X-XFCE-Autostart-Override) are kept as they are (0.2.40; before, a reinstall turned an
        entry that NFUA Startup had switched off back on until the next sign-in); Exec and every
        other key are the new ones."""
        path = self.autostart_path(name)
        merged = dict(AUTOSTART_KEYS, **keys)
        merged.update(desktop_keys(path, AUTOSTART_USER_KEYS))
        return self.write(path, desktop_text(**merged))

    def icon_bytes(self, name, size, data, ext="png"):
        self.touched_icons = True
        return self.write(self.icon_path(name, size, ext), data)

    def icon_file(self, name, size, source):
        with open(source, "rb") as f:
            return self.icon_bytes(name, size, f.read(), os.path.splitext(source)[1].lstrip(".") or "png")

    # ------------------------------------------------------------------ Xfce hotkey
    XFCE_KEYS = "xfce4-keyboard-shortcuts"

    def _xq(self, *args):
        return subprocess.run(["xfconf-query", "-c", self.XFCE_KEYS, *args], capture_output=True,
                              text=True, timeout=10)

    def _xget(self, prop):
        r = self._xq("-p", prop)
        return r.stdout.rstrip("\n") if r.returncode == 0 else None

    def _xset(self, prop, value, kind):
        if value is None:
            if self._xget(prop) is not None:
                self._xq("-p", prop, "-r")
            return
        r = self._xq("-p", prop, "-n", "-t", kind, "-s", value) if self._xget(prop) is None \
            else self._xq("-p", prop, "-s", value)
        if r.returncode != 0:
            raise SystemExit("%s install: xfconf-query failed for %s: %s" % (self.app, prop, r.stderr.strip()))

    @staticmethod
    def hotkey_prop(keys):
        """"<Super>r" -> "/commands/custom/<Super>r" (an Xfce "custom command" shortcut)."""
        return keys if keys.startswith("/") else "/commands/custom/" + keys

    def xfce_hotkey(self, keys, command, startup_notify=False):
        """Bind an Xfce keyboard shortcut (`keys` as Xfce writes them: "<Super>r",
        "<Primary><Alt>t") to `command`, live at once. What the key ran before (its command and
        its startup-notify flag, or nothing) is remembered in the state file the first time."""
        _automation.refuse(self.app)
        prop = self.hotkey_prop(keys)
        rec = self.state.setdefault("hotkeys", {}).get(prop)
        if rec is None:
            rec = self.state["hotkeys"][prop] = {
                "before": {"command": self._xget(prop), "startup_notify": self._xget(prop + "/startup-notify")}}
        rec["ours"] = command
        self._save()
        self._xset(prop, command, "string")
        self._xset(prop + "/startup-notify", "true" if startup_notify else "false", "bool")
        self.say("hotkey %s -> %s   (was: %s)" % (keys, command, rec["before"]["command"]))
        return prop

    def hotkey_status(self):
        """[(property, "installed" | "changed", command now)] for every hotkey in the state."""
        out = []
        for prop, rec in self.state.get("hotkeys", {}).items():
            now = self._xget(prop)
            out.append((prop, "installed" if now == rec.get("ours") else "changed", now))
        return out

    def _undo_hotkeys(self):
        for prop, rec in list(self.state.get("hotkeys", {}).items()):
            now = self._xget(prop)
            if now != rec.get("ours"):
                self.problems.append("%s now runs %r, not this app: left as it is" % (prop, now))
                continue
            before = rec["before"]
            self._xset(prop, before.get("command"), "string")
            self._xset(prop + "/startup-notify", before.get("startup_notify"), "bool")
            self.say("hotkey %s -> %s (put back)" % (prop, before.get("command")))
            del self.state["hotkeys"][prop]
        if not self.state.get("hotkeys"):
            self.state.pop("hotkeys", None)

    # ------------------------------------------------------------------ caches
    def refresh(self):
        """Both cache refreshes every installer should run (missing tools are skipped)."""
        cmds = []
        if self.touched_icons:
            cmds.append(["gtk-update-icon-cache", "-f", "-t", "-q", os.path.join(data_home(), "icons", "hicolor")])
        if self.touched_desktop:
            cmds.append(["update-desktop-database", "-q", os.path.join(data_home(), "applications")])
        for cmd in cmds:
            try:
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            except (OSError, subprocess.SubprocessError):
                pass

    def finish(self):
        self._save()
        self.refresh()

    # ------------------------------------------------------------------ status / undo
    def _is_ours(self, path, rec):
        ours = rec.get("ours", "")
        if ours.startswith("link:"):
            return os.path.islink(path) and os.readlink(path) == ours[5:]
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        with open(path, "rb") as f:
            return _sha(f.read()) == ours

    def status(self):
        """[(path, "installed" | "missing" | "changed")] for everything in the state file."""
        out = []
        for path, rec in self.state["files"].items():
            if not os.path.lexists(path):
                out.append((path, "missing"))
            else:
                out.append((path, "installed" if self._is_ours(path, rec) else "changed"))
        return out

    def undo(self):
        """Put every file and hotkey back to what it was before the first install. What was
        changed since by someone else is left alone and listed in `problems`. Returns True
        when nothing is left."""
        _automation.refuse(self.app)
        self._undo_hotkeys()
        for path, rec in list(self.state["files"].items()):
            self._guard(path)
            if path.endswith(".desktop") and os.sep + "applications" + os.sep in path:
                self.touched_desktop = True
            if os.sep + "icons" + os.sep in path:
                self.touched_icons = True
            if os.path.lexists(path) and not self._is_ours(path, rec):
                self.problems.append("%s was changed since the install: left as it is" % path)
                continue
            before = rec["before"]
            if os.path.lexists(path):
                os.unlink(path)
            if before["kind"] == "link":
                os.symlink(before["target"], path)
                self.say("restored", path, "->", before["target"])
            elif before["kind"] in ("text", "binary"):
                data = before["text"].encode("utf-8") if before["kind"] == "text" else bytes.fromhex(before["hex"])
                with open(path, "wb") as f:
                    f.write(data)
                os.chmod(path, before.get("mode", 0o644))
                self.say("restored", path)
            else:
                self.say("removed", path)
            del self.state["files"][path]
        self.refresh()
        if self.state["files"] or self.state.get("hotkeys"):
            self._save()
        else:
            try:
                os.unlink(self.state_file)
                os.rmdir(os.path.dirname(self.state_file))       # only when empty
            except OSError:
                pass
        for p in self.problems:
            print("%s install: %s" % (self.app, p), file=sys.stderr)
        return not self.state["files"] and not self.state.get("hotkeys")


# ----------------------------------------------------------------------------- staged system install (0.2.15)
SYSTEM_APPS = "/usr/lib/nfua"
SYSTEM_PREFIXES = ("/usr/", "/etc/")
# Stage.code(): a bare name = a folder of that name at any depth; an entry with a "/" = that one path
# from the app folder's top, a folder or a file ("./packaging", "./install.py", "icons/src").
# 0.2.43: "./packaging" (the package description: the pipeline reads it from the repo, the program never
# does; only the top-level one, so a vendored Python package named "packaging" deeper down is kept).
CODE_SKIP = (".git", "__pycache__", "tests", "scratch", "node_modules", ".pytest_cache", "./packaging",
             "./LICENSE")
# 0.2.42: repo docs and leftovers; 0.2.43: ".git" = a git worktree's (or submodule's) .git FILE
CODE_SKIP_GLOBS = ("*.md", "*.orig", "*.rej", "*~", ".gitignore", ".gitattributes", ".git")
# 0.2.42 (contract K1, plan blocker 1): xfce4-session starts an autostart entry only when its
# OnlyShowIn has XFCE (it compares against a fixed XFCE, not $XDG_CURRENT_DESKTOP); the NFUA
# session's entries live in the session's own config folder /etc/xdg/xdg-nfua (x11-common puts
# /etc/xdg/xdg-$DESKTOP_SESSION first), so the plain Xfce session never sees them.
SYSTEM_AUTOSTART_KEYS = {"NoDisplay": "true", "StartupNotify": "false", "OnlyShowIn": "XFCE;"}
SESSION_CONFIG = "/etc/xdg/xdg-nfua"
SESSION_AUTOSTART = SESSION_CONFIG + "/autostart"
SYSTEM_DEFAULTS = "/etc/xdg/nfua"                       # /etc/xdg/nfua/<app>/: system defaults (conffiles)
HELPER_DIR = "/usr/libexec/nfua"                        # root helpers (paths.HELPER_DIR)
DBUS_SYSTEM_SERVICES = "/usr/share/dbus-1/system-services"
DBUS_SYSTEM_POLICY = "/usr/share/dbus-1/system.d"       # K1 / Q13: bus policy in /usr/share, not /etc
DBUS_SESSION_SERVICES = "/usr/share/dbus-1/services"
POLKIT_ACTIONS = "/usr/share/polkit-1/actions"
SYSTEM_UNITS = "/usr/lib/systemd/system"
USER_UNITS = "/usr/lib/systemd/user"
SCRATCH = ".nfua-build"                                 # DESTDIR/.nfua-build: build scratch, removed at the end
BUILD_ENV_KEEP = ("PATH", "SOURCE_DATE_EPOCH")          # what a build step inherits; the rest is set fresh
DBUS_POLICY_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <policy user="root">
    <allow own="{name}"/>
  </policy>
  <policy context="default">
    <allow send_destination="{name}"/>
  </policy>
</busconfig>
"""


def _bus_name_ok(name):
    import re
    return bool(re.match(r"^[A-Za-z_][A-Za-z0-9_-]*(\.[A-Za-z_][A-Za-z0-9_-]*)+$", name or "")) and len(name) <= 255


def _unit_name_ok(name):
    """A systemd service unit name (0.2.43): letters, digits, ":_.\\-@", ending in .service, no folder."""
    import re
    return isinstance(name, str) and bool(re.match(r"^[A-Za-z0-9:_.\\@-]+\.service$", name)) and len(name) <= 255 \
        and not name.startswith(".")


def _xml_ok(data):
    """None when DATA (bytes) is well-formed XML, else the parser's message."""
    import xml.etree.ElementTree as ET
    try:
        ET.fromstring(data)
        return None
    except ET.ParseError as e:
        return str(e)


class Stage:
    """The /usr layout of one app under DESTDIR (see the module text)."""

    def __init__(self, app, destdir, here=None, quiet=False):
        if not destdir:
            raise SystemExit("%s install --system: --destdir DIR is required" % app)
        d = os.path.realpath(destdir)
        if d == "/":
            raise SystemExit("%s install --system: refusing to stage into the real root /" % app)
        self.app, self.destdir, self.here, self.quiet = app, d, here, quiet
        self.files = []
        self._scratch = None

    @property
    def short(self):
        """The app's short name (nfua-greeter -> greeter): its folder under /etc/xdg/nfua."""
        return self.app[5:] if self.app.startswith("nfua-") else self.app

    def say(self, *a):
        if not self.quiet:
            print(*a)

    def _refuse(self, why):
        raise SystemExit("%s install --system: %s" % (self.app, why))

    def path(self, abs_path):
        """DESTDIR + ABS_PATH, refused unless ABS_PATH is under /usr or /etc and stays in DESTDIR.
        0.2.42: /usr/local is refused too (a package never writes there)."""
        a = os.path.normpath(abs_path)
        if not a.startswith("/") or not (a + "/").startswith(SYSTEM_PREFIXES) or a in ("/usr", "/etc"):
            raise SystemExit("%s install --system: not a /usr or /etc path: %s" % (self.app, abs_path))
        if (a + "/").startswith("/usr/local/"):
            self._refuse("a package never writes under /usr/local: %s" % abs_path)
        out = os.path.normpath(self.destdir + a)
        parent = os.path.realpath(os.path.dirname(out)) if os.path.exists(os.path.dirname(out)) else os.path.dirname(out)
        if not (out + os.sep).startswith(self.destdir + os.sep) or not (parent + os.sep).startswith(self.destdir + os.sep):
            raise SystemExit("%s install --system: refusing to write outside %s: %s" % (self.app, self.destdir, abs_path))
        return out

    def write(self, abs_path, data, mode=0o644):
        out = self.path(abs_path)
        raw = data.encode("utf-8") if isinstance(data, str) else data
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if os.path.islink(out):
            os.unlink(out)
        with open(out, "wb") as f:
            f.write(raw)
        os.chmod(out, mode)
        if abs_path not in self.files:
            self.files.append(abs_path)
        self.say("staged", abs_path)
        return out

    def file(self, abs_path, source, mode=0o644):
        with open(source, "rb") as f:
            return self.write(abs_path, f.read(), mode)

    def app_dir(self, name=None):
        return os.path.join(SYSTEM_APPS, name or self.app)

    def code(self, source=None, name=None, skip=CODE_SKIP, skip_suffix=("-dev",), skip_globs=CODE_SKIP_GLOBS,
             extra_skip=(), dest=None):
        """Copy the app's folder (default `here`) to /usr/lib/nfua/<app>/: every file except what
        SKIP + EXTRA_SKIP name (git, caches, tests, 0.2.43 the top-level packaging/; an app adds e.g.
        ("shots", "design")), the file names matching SKIP_GLOBS (0.2.42: *.md repo docs, patch and
        editor leftovers; 0.2.43: a worktree's .git file) and *.pyc; executable bits are kept, links
        are copied as their content. In SKIP / EXTRA_SKIP a bare name is a FOLDER at any depth; an
        entry with a "/" is one path from the top, a folder or a file: "./install.py" (a top-level
        file), "./packaging" (only the top-level folder), "icons/src" (a sub path). 0.2.43: DEST (an
        absolute /usr path) puts the copy elsewhere than /usr/lib/nfua/<app>, e.g. the library's own
        package folder /usr/lib/python3/dist-packages/nfua_common."""
        import fnmatch
        src = os.path.realpath(source or self.here)
        if dest is not None:
            self.path(dest)                                  # /usr or /etc only, inside DESTDIR
            dest = os.path.normpath(dest)
        else:
            dest = self.app_dir(name)
        both = tuple(skip) + tuple(extra_skip)
        skip_all = tuple(x for x in both if "/" not in x)
        skip_rel = {os.path.normpath(x) for x in both if "/" in x}
        for d, dirs, names in os.walk(src):
            rel_d = os.path.relpath(d, src)
            dirs[:] = sorted(x for x in dirs if x not in skip_all and not x.endswith(skip_suffix)
                             and os.path.normpath(os.path.join(rel_d, x)) not in skip_rel)
            for n in sorted(names):
                if n.endswith((".pyc", ".pyo")) or any(fnmatch.fnmatch(n, g) for g in skip_globs):
                    continue
                p = os.path.join(d, n)
                if not os.path.isfile(p):
                    continue
                rel = os.path.relpath(p, src)
                if os.path.normpath(rel) in skip_rel:
                    continue
                try:
                    with open(p, "rb") as _f:
                        head = _f.read(4)
                    st_mode = os.stat(p).st_mode
                except OSError:
                    head = b""
                    st_mode = 0
                is_elf_bin = head == b"\x7fELF" and bool(st_mode & 0o111) and not n.endswith(".so") and ".so." not in n
                mode = 0o755 if (head.startswith(b"#!") or is_elf_bin) else 0o644
                self.file(os.path.join(dest, rel), p, mode)
        return dest

    def link(self, abs_path, target):
        """0.2.43: a RELATIVE symlink ABS_PATH -> TARGET inside DESTDIR (an alias: a cursor name -> its
        shape's file, /usr/bin/x -> ../lib/nfua/x/x). ABS_PATH goes through `path()` (only /usr or
        /etc, only inside DESTDIR); TARGET must be relative (an absolute one is refused) and must not
        leave DESTDIR: read from ABS_PATH's folder it may not climb above / ("..") nor lead out through
        a link already staged. The target may not exist yet (it can be staged later; the lint flags a
        link still dangling at the end). A file or link at ABS_PATH is replaced, a folder is refused.
        The link is listed in `files` (dpkg ships it as a link)."""
        if not isinstance(target, str) or not target or "\0" in target or "\n" in target:
            self._refuse("link %s: no target %r" % (abs_path, target))
        if os.path.isabs(target):
            self._refuse("link %s -> %s: an absolute target (a package link is relative)" % (abs_path, target))
        out = self.path(abs_path)
        depth = len([c for c in os.path.normpath(abs_path).split("/")[:-1] if c])   # ABS_PATH's folder's depth
        for c in target.split("/"):
            if c in ("", "."):
                continue
            depth += -1 if c == ".." else 1
            if depth < 0:
                self._refuse("link %s -> %s: the target leaves %s" % (abs_path, target, self.destdir))
        real = os.path.realpath(os.path.join(os.path.dirname(out), target))
        if not (real + os.sep).startswith(self.destdir + os.sep):
            self._refuse("link %s -> %s: the target leads out of %s (through a link)" % (abs_path, target, self.destdir))
        if os.path.isdir(out) and not os.path.islink(out):
            self._refuse("link %s: a folder is there" % abs_path)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if os.path.lexists(out):
            os.unlink(out)
        os.symlink(target, out)
        if abs_path not in self.files:
            self.files.append(abs_path)
        self.say("staged", abs_path, "->", target)
        return out

    def launcher(self, name, script="run.py", argv=None):
        """/usr/bin/NAME: `exec /usr/bin/python3 /usr/lib/nfua/<app>/SCRIPT "$@"` (plain python3,
        so sys.path[0] stays the app folder), or `exec ARGV "$@"` for a binary."""
        cmd = argv or ["/usr/bin/python3", os.path.join(self.app_dir(), script)]
        return self.write("/usr/bin/" + name, launcher_text(cmd), 0o755)

    def desktop_entry(self, name, actions=None, **keys):
        return self.write("/usr/share/applications/%s.desktop" % name, desktop_text(actions=actions, **keys))

    def autostart(self, name, **keys):
        """0.2.42: /etc/xdg/xdg-nfua/autostart/NAME.desktop (the NFUA session's own folder) with the
        system keys NoDisplay=true, StartupNotify=false, OnlyShowIn=XFCE; (a key given wins, but an
        OnlyShowIn without XFCE is refused: xfce4-session would never start it). Until 0.2.41:
        /etc/xdg/autostart with OnlyShowIn=NFUA; (never started by xfce4-session 4.20)."""
        merged = dict(SYSTEM_AUTOSTART_KEYS, **keys)
        only = [x.strip() for x in str(merged.get("OnlyShowIn") or "").split(";") if x.strip()]
        if "XFCE" not in only:
            self._refuse("autostart %s: OnlyShowIn must list XFCE (xfce4-session starts nothing else), not %r"
                         % (name, merged.get("OnlyShowIn")))
        if "NotShowIn" in merged and "XFCE" in str(merged["NotShowIn"]).split(";"):
            self._refuse("autostart %s: NotShowIn=XFCE would hide it from the session" % name)
        return self.write("%s/%s.desktop" % (SESSION_AUTOSTART, name), desktop_text(**merged))

    def icon_bytes(self, name, size, data, ext="png"):
        folder = "scalable" if size in ("scalable", 0) else "%dx%d" % (size, size)
        return self.write("/usr/share/icons/hicolor/%s/apps/%s.%s" % (folder, name, ext), data)

    def icon_file(self, name, size, source):
        with open(source, "rb") as f:
            return self.icon_bytes(name, size, f.read(), os.path.splitext(source)[1].lstrip(".") or "png")

    def _text_or_source(self, what, text, source):
        if (text is None) == (source is None):
            self._refuse("%s: give text= or source= (one of them)" % what)
        if source is not None:
            with open(source, "rb") as f:
                return f.read()
        return text.encode("utf-8") if isinstance(text, str) else text

    def user_unit(self, name, text=None, source=None):
        """/usr/lib/systemd/user/NAME (not enabled: nothing is linked into a .wants folder)."""
        return self.write(USER_UNITS + "/" + os.path.basename(name), self._text_or_source("user_unit " + name, text, source))

    def system_unit(self, name, text=None, source=None):
        """0.2.42: /usr/lib/systemd/system/NAME (not enabled)."""
        return self.write(SYSTEM_UNITS + "/" + os.path.basename(name), self._text_or_source("system_unit " + name, text, source))

    # ---- root helpers, D-Bus, polkit (0.2.42, contract K1)
    def helper(self, name, source=None, text=None, mode=0o755):
        """/usr/libexec/nfua/NAME (root helper; one flat folder for every package, so NAME starts
        with "nfua-"; a sub path "nfua-x/part.py" is allowed for a helper made of several files).
        `paths.helper_path(app, NAME)` gives the same path to the client on the distro."""
        n = os.path.normpath(name or "")
        if not n or n.startswith(("/", "..")) or "/../" in "/" + n + "/" or not n.startswith("nfua-"):
            self._refuse("helper name %r: a relative name starting with nfua-" % (name,))
        return self.write(HELPER_DIR + "/" + n, self._text_or_source("helper " + name, text, source), mode)

    def helper_path(self, name):
        """The installed path of helper NAME (/usr/libexec/nfua/NAME), for Exec= lines and baked paths."""
        return HELPER_DIR + "/" + os.path.normpath(name)

    def dbus_system_service(self, bus_name, exec_path, user="root", systemd_service=None):
        """/usr/share/dbus-1/system-services/BUS_NAME.service (bus activation of a root helper)."""
        if not _bus_name_ok(bus_name):
            self._refuse("not a D-Bus name: %r" % (bus_name,))
        lines = ["[D-BUS Service]", "Name=" + bus_name, "Exec=" + exec_path, "User=" + user]
        if systemd_service:
            lines.append("SystemdService=" + systemd_service)
        return self.write("%s/%s.service" % (DBUS_SYSTEM_SERVICES, bus_name), "\n".join(lines) + "\n")

    def dbus_session_service(self, bus_name, exec_path, systemd_service=None):
        """/usr/share/dbus-1/services/BUS_NAME.service (session bus activation, e.g. a portal backend).
        0.2.43: SYSTEMD_SERVICE (a user unit name, "nfua-x.service") adds `SystemdService=`: dbus then
        asks the user's systemd to start that unit (one copy, under the unit's own settings) and runs
        Exec= only where no systemd user manager runs."""
        if not _bus_name_ok(bus_name):
            self._refuse("not a D-Bus name: %r" % (bus_name,))
        lines = ["[D-BUS Service]", "Name=" + bus_name, "Exec=" + exec_path]
        if systemd_service is not None:
            if not _unit_name_ok(systemd_service):
                self._refuse("dbus_session_service %s: not a systemd service name: %r" % (bus_name, systemd_service))
            lines.append("SystemdService=" + systemd_service)
        return self.write("%s/%s.service" % (DBUS_SESSION_SERVICES, bus_name), "\n".join(lines) + "\n")

    def dbus_policy(self, bus_name, text=None, source=None):
        """/usr/share/dbus-1/system.d/BUS_NAME.conf (Q13: the package's place; /etc/dbus-1/system.d
        is the admin's). Default text: root owns the name, everyone may call it (the helper asks
        polkit per call). Given text / source must be well-formed XML and name BUS_NAME."""
        if not _bus_name_ok(bus_name):
            self._refuse("not a D-Bus name: %r" % (bus_name,))
        if text is None and source is None:
            text = DBUS_POLICY_TEMPLATE.format(name=bus_name)
        data = self._text_or_source("dbus_policy " + bus_name, text, source)
        why = _xml_ok(data)
        if why:
            self._refuse("dbus_policy %s: not well-formed XML (%s)" % (bus_name, why))
        if ('"%s"' % bus_name).encode() not in data:
            self._refuse("dbus_policy %s: the policy does not name the bus name" % bus_name)
        return self.write("%s/%s.conf" % (DBUS_SYSTEM_POLICY, bus_name), data)

    def polkit(self, action_id, text=None, source=None):
        """/usr/share/polkit-1/actions/ACTION_ID.policy; must be well-formed XML."""
        if not _bus_name_ok(action_id):
            self._refuse("not a polkit action file id: %r" % (action_id,))
        data = self._text_or_source("polkit " + action_id, text, source)
        why = _xml_ok(data)
        if why:
            self._refuse("polkit %s: not well-formed XML (%s)" % (action_id, why))
        return self.write("%s/%s.policy" % (POLKIT_ACTIONS, action_id), data)

    def system_defaults(self, rel, text=None, source=None, mode=0o644):
        """/etc/xdg/nfua/<short app name>/REL: a system default (a conffile: dpkg keeps the admin's
        edits). The app reads it when the user has no own file."""
        n = os.path.normpath(rel or "")
        if not n or n.startswith(("/", "..")) or "/../" in "/" + n + "/":
            self._refuse("system_defaults: bad relative path %r" % (rel,))
        return self.write("%s/%s/%s" % (SYSTEM_DEFAULTS, self.short, n), self._text_or_source("system_defaults " + rel, text, source), mode)

    def conffiles(self):
        """Every staged file under /etc (the pipeline lists them in DEBIAN/conffiles)."""
        return sorted(p for p in self.files if (os.path.normpath(p) + "/").startswith("/etc/"))

    # ---- compiled parts (0.2.42): built from the source tree with the installed paths baked in
    def scratch(self, sub=None):
        """A build folder for this run: DESTDIR/.nfua-build[/SUB] (inside DESTDIR, so nothing is
        written elsewhere); removed by `finish()` / main_flags after system(st) returns."""
        if self._scratch is None:
            self._scratch = os.path.join(self.destdir, SCRATCH)
        d = os.path.join(self._scratch, sub) if sub else self._scratch
        os.makedirs(d, exist_ok=True)
        return d

    def build_env(self, extra=None):
        """The clean environment of a build step: PATH and SOURCE_DATE_EPOCH kept, LANG / LC_ALL C.UTF-8,
        HOME and TMPDIR = the scratch folder, nothing else; EXTRA added on top."""
        env = {k: os.environ[k] for k in BUILD_ENV_KEEP if os.environ.get(k)}
        env.setdefault("PATH", "/usr/bin:/bin")
        tmp = self.scratch("tmp")
        env.update(LANG="C.UTF-8", LC_ALL="C.UTF-8", HOME=tmp, TMPDIR=tmp)
        env.update(extra or {})
        return env

    def build(self, argv, cwd=None, env=None, timeout=1800):
        """Run one build step (argv list) with `build_env(env)`; cwd default `here`. Its output is
        printed (unless quiet); a failure stops the stage (SystemExit with the exit status)."""
        self.say("build:", " ".join(shlex.quote(a) for a in argv))
        try:
            r = subprocess.run(argv, cwd=cwd or self.here, env=self.build_env(env), stdin=subprocess.DEVNULL,
                               stdout=None if not self.quiet else subprocess.DEVNULL,
                               stderr=None if not self.quiet else subprocess.PIPE, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as e:
            self._refuse("build step %s failed: %s" % (argv[0], e))
        if r.returncode:
            tail = (r.stderr or b"")[-2000:].decode(errors="replace") if self.quiet and r.stderr else ""
            self._refuse("build step %s exited %d%s" % (argv[0], r.returncode, (": " + tail) if tail else ""))
        return r

    def cc(self, out_abs, sources, defines=None, cflags=("-O2",), libs=(), compiler="cc", mode=0o755):
        """Compile C SOURCES (paths relative to `here`) into OUT_ABS inside DESTDIR, with each
        DEFINES {NAME: "value"} passed as a C string (-DNAME="value": the installed paths baked in,
        e.g. {"RUN_PY": st.app_dir() + "/run.py"}). Returns the staged path."""
        out = self.path(out_abs)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        args = [compiler] + list(cflags)
        for k, v in sorted((defines or {}).items()):
            args.append('-D%s="%s"' % (k, str(v).replace("\\", "\\\\").replace('"', '\\"')))
        args += list(sources) + ["-o", out] + list(libs)
        self.build(args)
        if not os.path.isfile(out):
            self._refuse("build step %s made no %s" % (compiler, out_abs))
        os.chmod(out, mode)
        if out_abs not in self.files:
            self.files.append(out_abs)
        self.say("staged", out_abs)
        return out

    def add_built(self, abs_path, mode=None):
        """Record a file a build step wrote straight into DESTDIR (e.g. `make DESTDIR=...`)."""
        out = self.path(abs_path)
        if not os.path.isfile(out):
            self._refuse("add_built: %s was not built" % abs_path)
        if mode is not None:
            os.chmod(out, mode)
        if abs_path not in self.files:
            self.files.append(abs_path)
        return out

    def finish(self):
        """Remove the build scratch folder; the staged files (absolute installed paths)."""
        if self._scratch and os.path.isdir(self._scratch):
            import shutil
            real = os.path.realpath(self._scratch)
            if os.path.dirname(real) == self.destdir and os.path.basename(real) == SCRATCH:
                shutil.rmtree(real, ignore_errors=True)
        self._scratch = None
        return list(self.files)


def _destdir(argv):
    for i, a in enumerate(argv):
        if a == "--destdir" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--destdir="):
            return a.split("=", 1)[1]
    return None


def exit_code(result):
    """What a step returned as an exit code: None and True = 0 (done), False = 1, a number =
    itself. (Before 0.1.3 True meant 1, so `return ins.undo()` failed on success.)"""
    if result is None or result is True:
        return 0
    if result is False:
        return 1
    return int(result)


def main_flags(argv, install, undo, status=None, usage="", extra=None, options=(), system=None, app=None):
    """The common front end: no argument = install, `--undo`, `--status`; anything else is an
    error (exit 2). Each function returns an exit code, or True / None for success and False
    for failure (so `return Installer(...).undo()` works). Returns the exit code.

    An installer with more words (0.1.11):
      extra    {"--purge": purge, "--restart": restart}: further actions, one per run, each a
               function like install / undo.
      options  ("--taskbar-button", "--no-autostart"): switches that go WITH an action
               (`install.py --taskbar-button`, `install.py --undo --taskbar-button`). When
               `options` is given, every action function is called with ONE argument: the
               frozenset of the switches on the command line.
    `usage` defaults to a line built from all of them.

    0.2.15: `system` = a function taking a Stage: `install.py --system --destdir DIR` stages the
    /usr layout under DIR (APP: the package name, default the folder of the calling install.py)."""
    if system is not None and "--system" in argv:
        dest = _destdir(argv)
        rest = [a for a in argv if a not in ("--system", "--destdir", dest) and not a.startswith("--destdir=")]
        if not dest or rest:
            print("usage: install.py --system --destdir DIR", file=sys.stderr)
            return 2
        here = os.path.dirname(os.path.realpath(sys.argv[0])) if sys.argv and sys.argv[0] else os.getcwd()
        st = Stage(app or os.path.basename(here), dest, here=here)
        try:
            return exit_code(system(st))
        finally:
            st.finish()                 # 0.2.42: the build scratch folder never stays in DESTDIR
    extra = dict(extra or {})
    actions = {"--undo": undo}
    if status:
        actions["--status"] = status
    for name, fn in extra.items():
        if not name.startswith("--") or name in actions or name in options:
            raise ValueError("main_flags: bad extra flag %r" % name)
        actions[name] = fn
    flags = [a for a in argv if a.startswith("-")]
    given = [f for f in flags if f in options]
    acts = [f for f in flags if f not in options]
    if len(set(given)) == len(given) and (not acts or (len(acts) == 1 and acts[0] in actions)):
        # 0.2.31: install / undo / extras change things; read-only ones pass: --status, any --…-status
        # extra (e.g. --helper-status) and anything with --dry-run
        read_only = (acts and (acts[0] == "--status" or acts[0].endswith("-status"))) or "--dry-run" in given
        if not read_only:
            _automation.refuse(app or os.path.basename(os.path.dirname(os.path.realpath(sys.argv[0] or "."))))
        fn = actions[acts[0]] if acts else install
        return exit_code(fn(frozenset(given)) if options else fn())
    if not usage:
        usage = "usage: install.py [%s]" % " | ".join(actions)
        if options:
            usage += " " + " ".join("[%s]" % o for o in options)
    print(usage, file=sys.stderr)
    return 2
