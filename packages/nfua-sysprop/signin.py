#!/usr/bin/python3 -I
"""nfua-sysprop-signin: the user's environment variables into the desktop session.

systemd reads ~/.config/environment.d only for user services. ~/.xsessionrc runs this at sign-in:

    [ -x "$HOME/.local/bin/nfua-sysprop-signin" ] && eval "$("$HOME/.local/bin/nfua-sysprop-signin" --sh 2>/dev/null)" || true

    --sh       print `export NAME='value'` lines for the session (nothing on any error; exit 0)
    --check    what --sh would do, names only (and the PATH folders), as JSON; exit 1 on an error
    --help

What it exports: every variable whose last setter, in systemd's order over all environment.d
folders, is one of the user's files: all of ~/.config/environment.d/*.conf, or only
99-nfua-sysprop.conf when the setting import_all is false (~/.config/nfua/sysprop/settings.json).
Never the session's own names (DISPLAY, XAUTHORITY, DBUS_*, XDG_*, HOME, USER, SHELL, LOGNAME, PWD,
SESSION_MANAGER) or the ones Display > Scale owns (QT_SCREEN_SCALE_FACTORS, QT_QPA_PLATFORMTHEME,
XCURSOR_THEME, XCURSOR_SIZE): those are skipped and named in the log. PATH is never replaced: the
current $PATH stays, the user's folders go before or after it as their file puts them (before or
after ${PATH}; a file that sets PATH outright adds its folders after), without duplicates.

After a computer rename (System Properties writes /var/lib/nfua-sysprop/hostname.json), the first
sign-in after the restart removes a browser profile's Singleton* links that still name the OLD
computer name (browsers built on the common open-source engine and apps built on it, under ~/.config or
~/.local/share): they are left over from before the restart, and the browser would otherwise say the
profile is in use on another computer.

Log: ~/.local/state/nfua/sysprop/signin.log (names only, never values; last 300 lines kept).
Standard library only; it does not load Qt or nfua_common."""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import envd                                   # noqa: E402

SESSION_NAMES = ("DISPLAY", "XAUTHORITY", "HOME", "USER", "LOGNAME", "SHELL", "PWD", "SESSION_MANAGER")
SESSION_PREFIXES = ("DBUS_", "XDG_")
SCALE_NAMES = ("QT_SCREEN_SCALE_FACTORS", "QT_QPA_PLATFORMTHEME", "XCURSOR_THEME", "XCURSOR_SIZE")
FILES = "sysprop"                    # ~/.config/nfua/sysprop, ~/.local/state/nfua/sysprop
OLD_FOLDERS = envd.legacy_app_names()
STATE_DIRS = ("/var/lib/nfua-sysprop",) + tuple("/var/lib/" + n for n in OLD_FOLDERS)
SENTINEL = "\x01nfua-sysprop-current-path\x01"
BROWSER_PROCS = ("chrome", "chromium", "electron", "ungoogled")


def root(p):
    """Tests: $NFUA_SYSPROP_ROOT in front of the system paths the importer reads."""
    r = os.environ.get("NFUA_SYSPROP_ROOT", "")
    return os.path.join(r, p.lstrip("/")) if r else p


def skip_reason(name):
    if name in SESSION_NAMES or name.startswith(SESSION_PREFIXES):
        return "session"
    if name in SCALE_NAMES:
        return "scale"
    return None


def settings():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(envd.home(), ".config")
    try:
        p = os.path.join(base, "nfua", FILES, "settings.json")
        if not os.path.exists(p):                   # before the app's first start under its new name
            p = next((q for q in (os.path.join(base, o, "settings.json") for o in OLD_FOLDERS)
                      if os.path.exists(q)), p)
        with open(p) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def in_scope(path, scope, import_all):
    if scope != "user":
        return False
    return import_all or envd.is_own(path)


def path_parts(file_list, import_all):
    """(before, after, files): the folders the user's files put before / after the current PATH."""
    cur = SENTINEL
    seen = False
    for _n, path, scope in file_list:
        if not in_scope(path, scope, import_all):
            continue
        for a in envd.parse(envd.read(path)):
            if a["key"] != "PATH" or a["value"] is None:
                continue
            seen = True
            v = envd.expand(a["value"], {"PATH": cur}, os.environ)
            if SENTINEL not in v:
                v = cur + ":" + v                 # never replaced: its folders go after
            cur = v
    if not seen:
        return [], [], False
    before, _, after = cur.partition(SENTINEL)
    split = lambda s: [p for p in s.split(":") if p]          # noqa: E731
    return split(before), split(after), True


def compute(env=None, file_list=None, import_all=None):
    """{exports: {name: value}, skipped: {name: reason}, path: {...}}"""
    env = dict(os.environ if env is None else env)
    if import_all is None:
        import_all = settings().get("import_all", True) is not False
    file_list = envd.files() if file_list is None else file_list
    merged, who, _raw = envd.merge(file_list, base={}, fallback=env)
    exports, skipped = {}, {}
    for name, (path, scope) in who.items():
        if not in_scope(path, scope, import_all):
            continue
        why = skip_reason(name)
        if why:
            skipped[name] = why
            continue
        if name == "PATH":
            continue
        if env.get(name) != merged[name]:
            exports[name] = merged[name]
    before, after, any_path = path_parts(file_list, import_all)
    path_info = {"before": [], "after": []}
    if any_path:
        current = [p for p in env.get("PATH", "").split(":") if p]
        have = set(current)
        b = [p for p in dict.fromkeys(before) if p not in have]
        a = [p for p in dict.fromkeys(after) if p not in have and p not in b]
        if b or a:
            exports["PATH"] = ":".join(b + current + a)
        path_info = {"before": b, "after": a}
    return {"exports": exports, "skipped": skipped, "path": path_info, "import_all": import_all}


def sh_quote(v):
    return "'" + v.replace("'", "'\\''") + "'"


# --------------------------------------------------------------------------- stale browser locks
def lock_dirs():
    h = envd.home()
    pats = [os.path.join(h, ".config", "*"), os.path.join(h, ".config", "*", "*"),
            os.path.join(h, ".local", "share", "*", "*")]
    import glob
    out = []
    for p in pats:
        out.extend(os.path.dirname(x) for x in glob.glob(os.path.join(p, "SingletonLock")))
    return sorted(set(out))


def proc_is_browser(pid):
    try:
        with open("/proc/%d/comm" % pid) as f:
            comm = f.read().strip().lower()
    except OSError:
        return False
    return any(b in comm for b in BROWSER_PROCS)


def tidy_locks(dry=False):
    """Singleton* links naming the old computer name, after the restart that applied a rename."""
    try:
        p = next((q for q in (root(d + "/hostname.json") for d in STATE_DIRS) if os.path.exists(q)),
                 root(STATE_DIRS[0] + "/hostname.json"))
        with open(p) as f:
            j = json.load(f)
        with open(root("/proc/sys/kernel/hostname")) as f:
            kernel = f.read().strip()
        with open(root("/proc/sys/kernel/random/boot_id")) as f:
            boot = f.read().strip()
    except (OSError, ValueError):
        return []
    old, new = j.get("old") or "", j.get("new") or ""
    if not old or old == new or kernel != new or boot == j.get("boot_id"):
        return []
    done = []
    for d in lock_dirs():
        lock = os.path.join(d, "SingletonLock")
        try:
            target = os.readlink(lock)
        except OSError:
            continue
        host, _, pid = target.rpartition("-")
        if host != old or not pid.isdigit():
            continue
        if proc_is_browser(int(pid)):
            continue
        if not dry:
            for n in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
                p = os.path.join(d, n)
                if os.path.islink(p):
                    try:
                        os.unlink(p)
                    except OSError:
                        pass
        done.append(d)
    return done


# --------------------------------------------------------------------------- log
def log(result, locks, error=None):
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(envd.home(), ".local", "state")
    d = os.path.join(base, "nfua", FILES)
    p = os.path.join(d, "signin.log")
    parts = ["%s import_all=%s" % (time.strftime("%Y-%m-%dT%H:%M:%S"), result.get("import_all") if result else "?")]
    if result:
        names = sorted(result["exports"])
        parts.append("exported: %s" % (" ".join(names) if names else "-"))
        if result["path"]["before"] or result["path"]["after"]:
            parts.append("PATH +%d before, +%d after" % (len(result["path"]["before"]), len(result["path"]["after"])))
        if result["skipped"]:
            parts.append("skipped: %s" % " ".join("%s(%s)" % kv for kv in sorted(result["skipped"].items())))
    if locks:
        parts.append("stale browser locks removed: %s" % " ".join(locks))
    if error:
        parts.append("error: %s" % error)
    try:
        os.makedirs(d, exist_ok=True)
        try:
            with open(p) as f:
                old = f.read().splitlines()[-299:]
        except OSError:
            old = []
        with open(p + ".tmp", "w") as f:
            f.write("\n".join(old + ["; ".join(parts)]) + "\n")
        os.replace(p + ".tmp", p)
    except OSError:
        pass


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if argv[0] == "--sh":
        try:
            r = compute()
            locks = tidy_locks()
            out = "".join("export %s=%s\n" % (k, sh_quote(v)) for k, v in sorted(r["exports"].items()))
            log(r, locks)
            sys.stdout.write(out)
        except BaseException as e:             # never break the sign-in
            try:
                log(None, [], error=type(e).__name__)
            except BaseException:
                pass
        return 0
    if argv[0] == "--check":
        try:
            r = compute()
            locks = tidy_locks(dry=True)
        except Exception as e:
            print(json.dumps({"error": "%s: %s" % (type(e).__name__, e)}))
            return 1
        print(json.dumps({"import_all": r["import_all"], "export": sorted(r["exports"]), "skipped": r["skipped"],
                          "path_before": r["path"]["before"], "path_after": r["path"]["after"],
                          "stale_browser_locks": locks}, indent=1))
        return 0
    print("nfua-sysprop-signin: unknown option %s (see --help)" % argv[0], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
