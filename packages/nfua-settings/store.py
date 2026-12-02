"""No UI: reading and writing other apps' settings.

Rules kept here:
  * every path hangs off HOME / XDG_* so a sandbox HOME redirects everything (tests);
  * before the FIRST write to any file one backup copy goes to
    ~/.local/share/nfua/settings/backup/ (never overwritten later);
  * writes are atomic (temp file in the same folder + rename), read-modify-write happens
    right before the write so a concurrent writer loses as little as possible;
  * commands run without a shell, with a timeout, and never raise.
"""

import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import time


def home(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def config_home(*parts):
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or home(".config"), *parts)


def data_home(*parts):
    return os.path.join(os.environ.get("XDG_DATA_HOME") or home(".local", "share"), *parts)


HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-settings"


def old_app():
    """Previous app folder name from the legacy name table, if present."""
    olds = [n for n in names(APP) if n != APP]
    return olds[0] if olds else None


def own_config(*parts):
    """Settings' own config folder ~/.config/nfua/settings."""
    return config_home("nfua", "settings", *parts)


def own_data(*parts):
    """Settings' own data folder ~/.local/share/nfua/settings (backups, changes.log)."""
    return data_home("nfua", "settings", *parts)


def migrate():
    """Once, at the start: copy any legacy config and data folders to the new ones (nfua_common.paths.migrate:
    copies, never moves; the new folder gets .migrated-from). Never raises: a failed copy is tried again
    at the next start. Returns {kind: result or error text}."""
    out = {}
    try:
        import wire  # noqa: F401  (finds the library)
        from nfua_common import paths
    except Exception as e:                     # noqa: BLE001
        return {"error": str(e)}
    old_name = old_app()
    if not old_name:
        return out
    for kind, old in (("config", config_home(old_name)), ("data", data_home(old_name))):
        try:
            out[kind] = paths.migrate("settings", old, kind=kind)
        except Exception as e:                 # noqa: BLE001  (RealHome inside a test, a full disk ...)
            out[kind] = "not copied: %s" % e
    return out


_NAMES = {}


def harness():
    """True inside a test harness (NFUA_HARNESS or a legacy alias)."""
    try:
        import wire  # noqa: F401
        from nfua_common import legacy
        return bool(legacy.getenv("NFUA_HARNESS"))
    except Exception:                          # noqa: BLE001
        return bool(os.environ.get("NFUA_HARNESS"))


def names(name):
    """[new name, old names...] of a shell app or command (nfua_common.apps; a name without a row: itself)."""
    try:
        import wire  # noqa: F401
        from nfua_common import apps
        if name not in _NAMES:
            tb = apps.table()
            new = apps.new_name(name, _table=tb)
            olds = tb["command"].get(new) or tb["folder"].get(new) or []
            _NAMES[name] = [new] + [o for o in olds if o != new]
        return list(_NAMES[name])
    except Exception:                          # noqa: BLE001
        return [name]


def app_config(app, *parts):
    """Another shell app's config file: ~/.config/nfua/<short> once that app moved there, else its old
    ~/.config/<old name> while it is still there (the app's own wave decides)."""
    ns = names(app)
    short = ns[0][5:] if ns[0].startswith("nfua-") else ns[0]
    new = config_home("nfua", short)
    if os.path.isdir(new):
        return os.path.join(new, *parts)
    for old in ns[1:]:
        if os.path.isdir(config_home(old)):
            return config_home(old, *parts)
    return os.path.join(new, *parts)


def launcher_file(name):
    """<name>.desktop in ~/.local/share/applications, /usr/local/share/applications, or /usr/share/applications
    (the new id first, then an old one that exists)."""
    ns = names(name)
    root = os.environ.get("NFUA_SETTINGS_ROOT", "")
    dirs = (data_home("applications"), root + "/usr/local/share/applications", root + "/usr/share/applications")
    for n in ns:
        for d in dirs:
            p = os.path.join(d, n + ".desktop")
            if os.path.isfile(p):
                return p
    return data_home("applications", ns[0] + ".desktop")


def desktop_exec(name):
    """The command of an installed launcher (.desktop in user or system applications), or shutil.which()."""
    import shlex
    path = launcher_file(name)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except OSError:
            return None
        in_main = True
        for line in lines:
            s = line.strip()
            if s.startswith("["):
                in_main = s == "[Desktop Entry]"
            elif in_main and line.startswith("Exec="):
                try:
                    cmd = [w for w in shlex.split(line[5:]) if not w.startswith("%")]
                except ValueError:
                    return None
                if cmd:
                    exe = which(cmd[0]) or (tool(cmd[0]) if os.sep not in cmd[0] else None)
                    if exe and all(os.path.exists(w) for w in cmd[1:] if w.startswith("/")):
                        return cmd if os.path.isabs(cmd[0]) else [exe] + cmd[1:]
                return None
        return None
    for n in names(name):
        exe = shutil.which(n)
        if exe:
            return [exe]
    return None


def apps_dir():
    """Folder holding the shell's apps side by side (Settings' own parent folder).
    NFUA_SETTINGS_APPS overrides it; inside a test harness (NFUA_HARNESS) it is the sandbox
    HOME's `apps` folder, so a test never reaches the real sister apps."""
    if os.environ.get("NFUA_SETTINGS_APPS"):
        return os.environ["NFUA_SETTINGS_APPS"]
    if harness():
        return home("apps")
    return os.path.dirname(HERE)


def project(name, *parts):
    """Folder of a sister project (<apps>/<name>, next to Settings' own folder): its new folder name first,
    then an old one that exists (nfua_common.apps rows)."""
    base = apps_dir()
    ns = names(name)
    for n in ns:
        if os.path.isdir(os.path.join(base, n)):
            return os.path.join(base, n, *parts)
    return os.path.join(base, ns[0], *parts)


def tilde(path):
    """Path as shown to the user (~/…)."""
    h = os.path.expanduser("~")
    return "~" + path[len(h):] if path == h or path.startswith(h + "/") else path


OWN_CONFIG = lambda: own_config("config.json")
BACKUP_DIR = lambda: own_data("backup")
LOG_FILE = lambda: own_data("changes.log")


# ---------------------------------------------------------------- backup + atomic write

def backup_once(path):
    """Keep the pre-Settings copy of `path` (only the first time). Returns the backup path."""
    if not os.path.isfile(path):
        return None
    os.makedirs(BACKUP_DIR(), exist_ok=True)
    name = os.path.abspath(path).strip("/").replace("/", "__")
    dest = os.path.join(BACKUP_DIR(), name)
    if not os.path.exists(dest):
        shutil.copy2(path, dest)
    return dest


def atomic_write(path, text):
    """Backup once, then replace `path` atomically. Keeps the file mode; follows symlinks."""
    path = os.path.realpath(path)
    backup_once(path)
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    mode = None
    try:
        mode = os.stat(path).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".nfua-settings-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _real_user_file(path):
    """True when PATH is under the real account's home while a test harness runs (a test must never write there)."""
    if not (harness() or os.environ.get("NFUA_SETTINGS_CALLS")):
        return False
    import pwd
    real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    return os.path.realpath(path).startswith(real + os.sep) and not os.path.realpath(path).startswith(
        os.path.realpath(os.environ.get("W", "/nonexistent")) + os.sep)


def log_change(what, old, new, where):
    """One line per change made through Settings (own data, for undo by hand). Inside a test harness never the
    real account's log (a test without a sandbox HOME writes nothing)."""
    if _real_user_file(LOG_FILE()):
        return
    try:
        os.makedirs(os.path.dirname(LOG_FILE()), exist_ok=True)
        with open(LOG_FILE(), "a", encoding="utf-8") as f:
            f.write("%s\t%s\t%r -> %r\t%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), what, old, new, where))
    except OSError:
        pass


# ---------------------------------------------------------------- JSON files

class Missing(Exception):
    """The file / key / tool is not there: the page shows the item read-only."""


class NoScreen(Missing):
    """A value that lives with the graphical session (the X display's driver, xfconf on the session's
    D-Bus) and is not reachable here: a read-only test pass without a screen gets this, and it is the
    right answer there."""


NO_BUS = "not available without a screen (xfconf lives on the session's D-Bus)"


def xfconf_unreachable(err):
    """Does xfconf-query's error text say that it found no session bus?"""
    return "Failed to init libxfconf" in (err or "") or "Cannot autolaunch D-Bus" in (err or "")


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise Missing("%s does not exist" % tilde(path))
    except (OSError, ValueError) as e:
        raise Missing("%s cannot be read (%s)" % (tilde(path), e))


def json_get(path, keys, default=None):
    """keys: a key or a list of nested keys. Missing file raises Missing; missing key -> default."""
    d = read_json(path)
    for k in ([keys] if isinstance(keys, str) else keys):
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def json_set(path, keys, value, create=False, indent=2):
    """Read-modify-write of one key under an advisory <realpath>.lock. Other keys and their order stay as they are."""
    real = os.path.realpath(path)
    if not create and not os.path.exists(real):
        read_json(path)
    parent = os.path.dirname(real)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(real + ".lock", "a+", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            try:
                d = read_json(real)
            except Missing:
                if not create or os.path.exists(real):
                    raise
                d = {}
            if d is None:                                  # a file holding just null: as if it were empty
                d = {}
            if not isinstance(d, dict):
                raise Missing("%s is not a JSON object" % tilde(path))
            keys = [keys] if isinstance(keys, str) else list(keys)
            node = d
            for k in keys[:-1]:
                if not isinstance(node.get(k), dict):
                    node[k] = {}
                node = node[k]
            old = node.get(keys[-1])
            node[keys[-1]] = value
            atomic_write(real, json.dumps(d, indent=indent, ensure_ascii=False) + "\n")
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
    log_change(".".join(keys), old, value, tilde(path))


# ---------------------------------------------------------------- ini files (kept line by line)

def _ini_lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().split("\n")
    except FileNotFoundError:
        raise Missing("%s does not exist" % tilde(path))
    except OSError as e:
        raise Missing("%s cannot be read (%s)" % (tilde(path), e))


def ini_sections(path):
    """{section: {key: value}} in file order; keys keep their case."""
    out, cur = {}, None
    for line in _ini_lines(path):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = out.setdefault(s[1:-1], {})
        elif cur is not None and "=" in s and not s.startswith(("#", ";")):
            k, v = s.split("=", 1)
            cur[k.strip()] = v.strip()
    return out


def ini_get(path, section, key, default=None):
    return ini_sections(path).get(section, {}).get(key, default)


def ini_set(path, section, key, value, create=False):
    """Change / add one key; every other line stays byte for byte."""
    try:
        lines = _ini_lines(path)
    except Missing:
        if not create or os.path.exists(path):
            raise
        lines = [""]
    old, sec_start, sec_end, done = None, None, None, False
    cur = None
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if cur == section and sec_end is None:
                sec_end = i
            cur = s[1:-1]
            if cur == section and sec_start is None:
                sec_start = i
        elif cur == section and sec_end is None and "=" in s and not s.startswith(("#", ";")):
            k, v = s.split("=", 1)
            if k.strip() == key:
                old = v.strip()
                lines[i] = "%s=%s" % (key, value)
                done = True
                break
    if not done:
        if sec_start is None:
            while lines and lines[-1] == "":
                lines.pop()
            if lines:
                lines.append("")
            lines += ["[%s]" % section, "%s=%s" % (key, value), ""]
        else:
            at = sec_end if sec_end is not None else len(lines)
            while at > sec_start + 1 and lines[at - 1].strip() == "":
                at -= 1
            lines.insert(at, "%s=%s" % (key, value))
    atomic_write(path, "\n".join(lines))
    log_change("[%s] %s" % (section, key), old, value, tilde(path))


def ini_remove(path, section, key):
    """Drop one key line (the app's "absent = default" state). True when a line was removed."""
    lines = _ini_lines(path)
    cur, out, old = None, [], None
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1]
        elif cur == section and "=" in s and s.split("=", 1)[0].strip() == key:
            old = s.split("=", 1)[1].strip()
            continue
        out.append(line)
    if old is None:
        return False
    atomic_write(path, "\n".join(out))
    log_change("[%s] %s" % (section, key), old, None, tilde(path))
    return True


def _ast_partial(node):
    """Like ast.literal_eval, but on a dict or list keeps literal entries and drops dynamic items (e.g. *fn())."""
    import ast
    try:
        return ast.literal_eval(node)
    except ValueError:
        if isinstance(node, ast.Dict):
            out = {}
            for k, v in zip(node.keys, node.values):
                if k is None:
                    continue
                try:
                    kv = ast.literal_eval(k)
                    out[kv] = _ast_partial(v)
                except ValueError:
                    continue
            if out:
                return out
        elif isinstance(node, ast.List):
            out = []
            for elt in node.elts:
                if isinstance(elt, ast.Starred):
                    continue
                try:
                    out.append(_ast_partial(elt))
                except ValueError:
                    continue
            return out
        raise


def py_defaults(pyfile, name="DEFAULTS"):
    """A literal table (`DEFAULTS = {...}`) out of another project's source, WITHOUT running it."""
    import ast
    try:
        with open(pyfile, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError) as e:
        raise Missing("%s cannot be read (%s)" % (tilde(pyfile), e))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name:
            try:
                return _ast_partial(node.value)
            except ValueError as e:
                raise Missing("%s in %s is not a plain table (%s)" % (name, tilde(pyfile), e))
    raise Missing("no %s in %s" % (name, tilde(pyfile)))


def py_constant(pyfile, name):
    """One literal module constant (NAME = 'x') out of another project's source."""
    return py_defaults(pyfile, name)


# ---------------------------------------------------------------- commands

def tool(name):
    """Full path of a command: PATH first, then ~/.local/bin (where the shell apps install). A shell app's
    new command first, then its old ones (nfua_common.apps rows), so a renamed app is found either way."""
    if os.sep not in name and len(names(name)) > 1:      # a shell app: the library's own lookup, new name first
        try:
            import wire  # noqa: F401
            from nfua_common import apps
            return apps.command(name)
        except Exception:                      # noqa: BLE001  (no library: the same search below)
            pass
    for n in ([name] if os.sep in name else names(name)):
        p = which(n)
        if p:
            return p
        p = home(".local", "bin", n)
        if os.access(p, os.X_OK):
            return p
    return None


_sudo_used = [0]


def sudo_for(what):
    """(path of sudo, None) or (None, why not) for one read-only `sudo -n` call (smartctl, dmidecode).
    A test run ($NFUA_SETTINGS_CALLS) never uses the real sudo: only a stand-in inside its sandbox. The live
    read-only pass ($NFUA_SETTINGS_LIVE_SUDO=1) may make ONE real call per process, no more."""
    p = which("sudo")
    if not p:
        return None, "no sudo"
    w = os.environ.get("W", "")
    if os.environ.get("NFUA_SETTINGS_CALLS"):
        if w and os.path.realpath(p).startswith(os.path.realpath(w) + os.sep):
            return p, None
        return None, "test run: no real sudo"
    if os.environ.get("NFUA_SETTINGS_LIVE_SUDO"):
        if _sudo_used[0] >= 1:
            return None, "live pass: one real sudo call only"
        _sudo_used[0] += 1
    return p, None


def which(name):
    if os.path.isabs(name):
        return name if os.access(name, os.X_OK) else None
    return shutil.which(name)


def run(cmd, timeout=10, env=None):
    """(return code, stdout+stderr text). rc -1 = could not run / timed out."""
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
                           stdin=subprocess.DEVNULL, env=env)
        return r.returncode, r.stdout.decode("utf-8", "replace").strip()
    except subprocess.TimeoutExpired:
        return -1, "timed out after %s s: %s" % (timeout, " ".join(cmd))
    except OSError as e:
        return -1, str(e)


def run_split(cmd, timeout=10, env=None):
    """(return code, stdout text, stderr text). rc -1 = could not run / timed out."""
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                           stdin=subprocess.DEVNULL, env=env)
        return (r.returncode, r.stdout.decode("utf-8", "replace").strip(),
                r.stderr.decode("utf-8", "replace").strip())
    except subprocess.TimeoutExpired:
        return -1, "", "timed out after %s s" % timeout
    except OSError as e:
        return -1, "", str(e)


def spawn(cmd):
    """Start a program on its own (survives this window). True when it started."""
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def xfconf_get(channel, prop, default=None):
    if not which("xfconf-query"):
        raise Missing("xfconf-query is not installed")
    rc, out, err = run_split(["xfconf-query", "-c", channel, "-p", prop], timeout=5)
    if rc != 0:
        if xfconf_unreachable(err):
            raise NoScreen(NO_BUS)
        return default
    return out


def running(pattern):
    """True when a process whose command line matches the regex is running (not us)."""
    me = os.getpid()
    rx = re.compile(pattern)
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return False
    for p in pids:
        if int(p) == me:
            continue
        try:
            if os.stat("/proc/" + p).st_uid != os.getuid():
                continue
            with open("/proc/%s/cmdline" % p, "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except OSError:
            continue
        if cmd and rx.search(cmd):
            return True
    return False


# ---------------------------------------------------------------- own settings

def own_get(key, default=None):
    try:
        return json_get(OWN_CONFIG(), key, default)
    except Missing:
        return default


def own_set(key, value):
    path = OWN_CONFIG()
    try:
        d = read_json(path)
    except Missing:
        d = {}
    d[key] = value
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, path)
