"""What the Environment Variables dialog shows and writes (no Qt).

User variables: every ~/.config/environment.d file (new ones go to 99-nfua-sysprop.conf; a name
that lives in one of the user's own files is changed in that file, backed up first), plus the
names Display > Scale owns in ~/.xsessionrc (greyed). System variables: /etc/environment (through
the root helper), the package files in /etc/environment.d (read-only) and the names the sign-in
sets (greyed). Sources: where each variable of the running session comes from."""

import glob
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "service"))
import envd                                     # noqa: E402
import spservice as sp                          # noqa: E402

KEEP_BACKUPS = 30
ETC_ENVIRONMENT = "/etc/environment"

LOGIN_SOURCES = {
    "DISPLAY": "LightDM, at sign-in", "XAUTHORITY": "LightDM, at sign-in",
    "HOME": "your account (/etc/passwd), at sign-in", "USER": "your account, at sign-in",
    "LOGNAME": "your account, at sign-in", "SHELL": "your account (/etc/passwd), at sign-in",
    "XDG_RUNTIME_DIR": "systemd-logind, at sign-in", "XDG_SESSION_ID": "systemd-logind, at sign-in",
    "XDG_SESSION_TYPE": "systemd-logind, at sign-in", "XDG_SESSION_CLASS": "systemd-logind, at sign-in",
    "XDG_SEAT": "systemd-logind, at sign-in", "XDG_VTNR": "systemd-logind, at sign-in",
    "XDG_SESSION_PATH": "LightDM, at sign-in", "XDG_SEAT_PATH": "LightDM, at sign-in",
    "XDG_GREETER_DATA_DIR": "LightDM, at sign-in", "XDG_SESSION_DESKTOP": "LightDM (the chosen session)",
    "DESKTOP_SESSION": "LightDM (the chosen session)", "GDMSESSION": "LightDM (the chosen session)",
    "DBUS_SESSION_BUS_ADDRESS": "systemd (the user's session bus)", "SESSION_MANAGER": "xfce4-session",
    "XDG_CURRENT_DESKTOP": "startxfce4 / Xsession", "XDG_MENU_PREFIX": "startxfce4",
    "XDG_CONFIG_DIRS": "startxfce4 / Xsession (60x11-common_xdg_path)", "XDG_DATA_DIRS": "startxfce4 / Xsession",
    "PWD": "the shell", "SHLVL": "the shell", "_": "the shell", "OLDPWD": "the shell",
    "LANG": "your language setting (/etc/default/locale, ~/.pam_environment)", "LANGUAGE": "your language setting",
    "SSH_AUTH_SOCK": "the SSH agent (Xsession 90x11-common_ssh-agent / gnome-keyring)",
    "GPG_AGENT_INFO": "the GPG agent",
}
SCALE_OWNER = "Settings > Display > Scale and layout (~/.xsessionrc)"
LOOK_OWNER = "~/.xsessionrc: the Qt look (qt6ct), kept by the coordinator"


def managed_owner(name):
    if name == "QT_QPA_PLATFORMTHEME":
        return LOOK_OWNER
    if name in sp.SCALE_NAMES:
        return SCALE_OWNER
    return None


def home():
    return envd.home()


def backups_dir():
    from nfua_common import paths
    return paths.data_dir("sysprop", "backups")


def is_list(name, value):
    """Open the list editor for Path-like values: here a ':' list of absolute paths."""
    if name in ("PATH", "XDG_DATA_DIRS", "XDG_CONFIG_DIRS", "LD_LIBRARY_PATH", "PYTHONPATH", "MANPATH",
                "INFOPATH", "PKG_CONFIG_PATH", "CLASSPATH", "GSETTINGS_SCHEMA_DIR"):
        return True
    parts = [p for p in (value or "").split(":")]
    return len(parts) > 1 and all(p.startswith(("/", "~", "$", "%")) for p in parts if p)


# --------------------------------------------------------------------------- rows
class Row(dict):
    """name, template (as written), value (as the next sign-in will have it), source, path (file),
    scope ('user' / 'system'), editable, why (greyed reason), shadowed (other files that set it)."""


def user_rows(session_env=None, user=None, system=envd.SYSTEM_DIRS):
    env = dict(os.environ if session_env is None else session_env)
    fl = envd.files(user=user, system=system)
    merged, who, raw = envd.merge(fl, base={}, fallback=env)
    setters = {}
    for _n, path, scope in fl:
        for a in envd.parse(envd.read(path)):
            if a["value"] is not None and envd.name_ok(a["key"]):
                setters.setdefault(a["key"], []).append((path, scope))
    rows = []
    for name, (path, scope) in sorted(who.items()):
        users = [p for p, s in setters[name] if s == "user"]
        if not users:
            continue
        last_user = users[-1]
        later = scope == "system"
        own = envd.is_own(last_user)
        r = Row(name=name, template=_template(last_user, name), value=merged[name], path=last_user, scope="user",
                source=("" if own else os.path.basename(last_user) + " (yours)"),
                editable=True, why="", shadowed=[p for p in users[:-1]])
        if later:
            r["note"] = "%s sets it again after your file, so systemd services get that value" % path
        owner = managed_owner(name)
        if owner:
            r.update(editable=False, why="Managed by " + owner)
        rows.append(r)
    have = {r["name"] for r in rows}
    for name in sp.SCALE_NAMES:
        if name not in have and name in env:
            rows.append(Row(name=name, template=env[name], value=env[name], path=os.path.join(home(), ".xsessionrc"),
                            scope="user", source="~/.xsessionrc", editable=False, why="Managed by " + managed_owner(name),
                            shadowed=[]))
    rows.sort(key=lambda r: r["name"].upper())
    return rows


def _template(path, name):
    t = None
    for a in envd.parse(envd.read(path)):
        if a["key"] == name and a["value"] is not None:
            t = a["value"]
    return t or ""


def system_rows(session_env=None, environment=ETC_ENVIRONMENT, system=envd.SYSTEM_DIRS):
    env = dict(os.environ if session_env is None else session_env)
    rows = []
    text = sp.read_text(environment)
    for name, value in sp.environment_values(text).items():
        rows.append(Row(name=name, template=value, value=value, path=environment, scope="system", source="",
                        editable=True, why="", shadowed=[]))
    have = {r["name"] for r in rows}
    for _n, path, scope in envd.files(user="/nonexistent-nfua-sysprop", system=system):
        if os.path.realpath(path) == os.path.realpath(environment):
            continue
        for a in envd.parse(envd.read(path)):
            if a["value"] is None or not envd.name_ok(a["key"]) or a["key"] in have:
                continue
            have.add(a["key"])
            rows.append(Row(name=a["key"], template=a["value"], value=envd.expand(a["value"], {}, env), path=path,
                            scope="system", source=path, editable=False,
                            why="From the package file %s: set a system variable of the same name to override it" % path,
                            shadowed=[]))
    for name, where in LOGIN_SOURCES.items():
        if name in have or name not in env or name in ("PWD", "SHLVL", "_", "OLDPWD"):
            continue
        if not (sp.is_session_name(name) or name in ("DESKTOP_SESSION", "GDMSESSION", "LANG", "LANGUAGE")):
            continue
        rows.append(Row(name=name, template=env[name], value=env[name], path="", scope="session", source=where,
                        editable=False, why="Set by " + where, shadowed=[]))
    rows.sort(key=lambda r: r["name"].upper())
    return rows


# --------------------------------------------------------------------------- sources of the session
SCAN = ("~/.xsessionrc", "~/.profile", "~/.bash_profile", "~/.bashrc", "/etc/profile", "/etc/profile.d/*.sh",
        "/etc/X11/Xsession.d/*", "/etc/environment", "/etc/environment.d/*.conf", "~/.config/environment.d/*.conf",
        "/usr/lib/environment.d/*.conf")


def _mentions(path, names):
    text = sp.read_text(path)
    out = set()
    for name in names:
        if re.search(r"(^|[\s;(])(export\s+([A-Za-z_][A-Za-z0-9_]*\s+)*)?%s=" % re.escape(name), text, re.M) or \
           re.search(r"^\s*export\s+[^\n#]*\b%s\b" % re.escape(name), text, re.M):
            out.add(name)
    return out


def sources(session_env=None):
    """{name: [where, ...]} for every variable of the session."""
    env = dict(os.environ if session_env is None else session_env)
    out = {n: [] for n in env}
    for n, where in LOGIN_SOURCES.items():
        if n in out:
            out[n].append(where)
    for pat in SCAN:
        for p in sorted(glob.glob(os.path.expanduser(pat))):
            if os.path.isdir(p):
                continue
            for n in _mentions(p, list(out)):
                shown = p.replace(home(), "~", 1) if p.startswith(home() + "/") else p
                if shown not in out[n]:
                    out[n].append(shown)
    for n in out:
        if not out[n]:
            out[n].append("a program started before this one (not in any sign-in file)")
    return out


# --------------------------------------------------------------------------- changes
class Plan:
    """Collected edits of one OK: user files (new texts) and system variables (set / remove)."""

    def __init__(self, user=None):
        self.user_dir = user or envd.user_dir()
        self.user_texts = {}             # path -> new text
        self.sys_set = {}
        self.sys_remove = []

    def own_path(self):
        return envd.own_path(self.user_dir)

    def _text(self, path):
        if path in self.user_texts:
            return self.user_texts[path]
        t = envd.read(path)
        if not t and envd.is_own(path):
            t = envd.OWN_HEADER
        return t

    def set_user(self, name, template, path=None):
        path = path or self.own_path()
        self.user_texts[path] = envd.set_in_text(self._text(path), name, template)

    def remove_user(self, name, paths):
        for p in paths:
            self.user_texts[p] = envd.remove_in_text(self._text(p), name)

    def set_system(self, name, value):
        if name in self.sys_remove:
            self.sys_remove.remove(name)
        self.sys_set[name] = value

    def remove_system(self, name):
        self.sys_set.pop(name, None)
        if name not in self.sys_remove:
            self.sys_remove.append(name)

    def user_changes(self):
        return {p: t for p, t in self.user_texts.items() if t != envd.read(p)}

    def empty(self):
        return not self.user_changes() and not self.sys_set and not self.sys_remove


def backup_user_file(path):
    d = backups_dir()
    os.makedirs(d, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H-%M-%S")
    dest = os.path.join(d, "%s.%s" % (os.path.basename(path), stamp))
    n = 1
    while os.path.exists(dest):
        n += 1
        dest = os.path.join(d, "%s.%s-%d" % (os.path.basename(path), stamp, n))
    shutil.copy2(path, dest)
    olds = sorted(glob.glob(os.path.join(d, os.path.basename(path) + ".*")))
    for x in olds[:-KEEP_BACKUPS]:
        try:
            os.unlink(x)
        except OSError:
            pass
    return dest


def write_user(changes):
    """Write the user files (backups first). Returns [(path, backup or None)]."""
    done = []
    for path, text in changes.items():
        bk = backup_user_file(path) if os.path.exists(path) else None
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".nfua-sysprop-tmp"
        if not text.strip():
            if os.path.exists(path) and envd.is_own(path):
                os.unlink(path)
            elif os.path.exists(path):
                with open(tmp, "w") as f:
                    f.write(text)
                os.replace(tmp, path)
            done.append((path, bk))
            continue
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, os.stat(path).st_mode & 0o777)
        except FileNotFoundError:
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
        done.append((path, bk))
    return done


def fence(paths):
    """Tests: never a user file of the real home while a test harness runs."""
    import pwd
    real = pwd.getpwuid(os.getuid()).pw_dir
    if os.environ.get("NFUA_HIDDEN_DISPLAY") or os.environ.get("NFUA_HARNESS") or os.environ.get("NFUA_NO_BUS") or os.environ.get("NFUA_COMMON_RESTART_TEST"):
        r = os.path.realpath(real)
        for p in paths:
            q = os.path.realpath(p)
            if q.startswith(r + "/") and not q.startswith(os.path.join(r, ".cache") + "/"):
                raise PermissionError("test harness: refusing to write %s in the real home" % p)
