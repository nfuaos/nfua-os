"""What a line typed into Run means, and what would run for it (standard library only).

    from resolver import Context, resolve
    r = resolve("notepad ~/todo.txt")     # -> dict, runs nothing
    r["ok"]       True / False
    r["kind"]     folder file program alias settings url launcher command shell power
                  | notfound unavailable empty
    r["argv"]     the command line that would run (terminal already wrapped around it)
    r["cwd"]      working folder (home)
    r["terminal"] True when a terminal window was put around a console program
    r["message"]  for ok=False: the text of the error box; r["title"] its title

Order (the brief): 1 paths, 2 familiar names (names.toml: cmd, regedit, *.msc, *.cpl ...),
3 URLs, 4 launchers (.desktop ids and Name=), then commands on PATH; a bare name of a file or
folder in the home folder last. Nothing found -> "'xyz' was not found. ...".

Power words (shutdown, poweroff, reboot, systemctl poweroff, loginctl terminate-*, ...) never
run as typed: they open the Shut Down box; `shutdown /s` is the Alt+Pause shutdown with its
5 s notice and Cancel.

Other apps of the shell are named in names.toml by their NEW names only and found through
nfua_common.apps (the new command / folder if it exists, else the former one):
"@cmd:nfua-notepad" = that app's command, "@dir:nfua-explorer/run.py" = a file in its folder.
"""

import mimetypes
import os
import pwd
import re
import shlex
import shutil
import threading
import tomllib

import wire
from nfua_common import apps as shell_apps
from nfua_common import paths

HERE = wire.HERE
NOT_FOUND = "'%s' was not found. Check the spelling of the name and try again."

POWER_WORDS = {"shutdown", "poweroff", "reboot", "halt", "xfce4-session-logout", "pm-suspend",
               "pm-hibernate", "pm-suspend-hybrid", "telinit", "logoff"}
POWER_VERBS = {"poweroff", "reboot", "halt", "suspend", "hibernate", "hybrid-sleep", "kexec",
               "soft-reboot", "suspend-then-hibernate", "terminate-user", "terminate-session",
               "kill-user", "kill-session", "isolate", "rescue", "emergency", "default", "exit"}
POWER_CTL = {"systemctl", "loginctl"}
WRAPPERS = {"sudo", "doas", "env", "nohup", "exec", "setsid", "nice", "ionice", "time", "command",
            "builtin", "timeout", "systemd-run", "pkexec", "stdbuf", "chrt", "taskset", "xargs",
            "watch", "flatpak-spawn", "run0"}
SHELLS = {"sh", "bash", "dash", "zsh", "fish", "ksh"}
SHELL_WORDS = {"cd", "export", "for", "if", "while", "until", "case", "source", ".", "eval",
               "set", "unset", "read", "echo", "printf", "test", "[", "{", "(", "!", "true",
               "false", "sleep", "alias", "type", "ulimit", "umask", "wait", "trap", "let",
               "declare", "local"}
OPERATORS = {"|", "||", "&&", ";", "&", ";;", "(", ")", "<", ">", ">>", "<<", "<&", ">&", "|&",
             "&>", "&>>", "<<<", ">|"}
GUI_LIBS = (b"libX11.so", b"libxcb.so", b"libgtk-", b"libgdk-", b"libQt5", b"libQt6", b"libQt4",
            b"libwayland-client", b"libSDL2", b"libSDL3", b"libSDL-", b"libglfw", b"libgdk_pixbuf",
            b"libelectron", b"libwx_")
GUI_MARKS = (b"PyQt5", b"PyQt6", b"PySide", b"gi.require_version", b"from gi.repository",
             b"import tkinter", b"from tkinter", b"QApplication", b"Gtk.", b"import wx",
             b"zenity", b"yad ", b"notify-send", b"xdotool", b"electron", b"QGuiApplication",
             b"java -jar", b"wine ")


def real_home():
    return pwd.getpwuid(os.getuid()).pw_dir


def merge_tables(base, over):
    """Lay the user's names table over the shipped one: tables merge key by key, any other
    value replaces."""
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge_tables(base[k], v)
        else:
            base[k] = v
    return base


# ------------------------------------------------------------------ context
class Context:
    """Everything a resolution reads: the environment (HOME, PATH, XDG folders), the names
    table, fstab, the .desktop entries. Tests pass their own; nothing here is cached across
    Contexts.

    env:   the environment programs get (default: ours)
    names: path of the names table (default: $NFUA_RUN_NAMES, else names.toml next to this file);
           ~/.config/nfua/run/names.toml, when present, is laid over it (the user's own
           entries, e.g. [smb] aliases of their file server; never tracked)
    fstab: path of the mount table (default: $NFUA_RUN_FSTAB, else /etc/fstab)"""

    def __init__(self, env=None, names=None, fstab=None, ssh_config=None, timeout=3.0):
        self.env = dict(os.environ if env is None else env)
        self.home = self.env.get("HOME") or real_home()
        self.app_home = real_home()
        path = names or wire.env("NAMES", environ=self.env) or os.path.join(HERE, "names.toml")
        with open(path, "rb") as f:
            self.table = tomllib.load(f)
        self.user_names = paths.config_dir(wire.ID, "names.toml", environ=self.env)
        try:
            with open(self.user_names, "rb") as f:
                merge_tables(self.table, tomllib.load(f))
        except (OSError, tomllib.TOMLDecodeError):
            pass
        self.fstab = fstab or wire.env("FSTAB", environ=self.env) or "/etc/fstab"
        self.ssh_config = ssh_config or os.path.join(self.home, ".ssh", "config")
        self.timeout = timeout
        self._desktop = None
        self._apps = {}

    def section(self, name):
        v = self.table.get(name)
        return v if isinstance(v, dict) else {}

    def word(self, a):
        """One word of an [apps] candidate: "~/x" = in the real home; "@cmd:NAME" = the command
        of shell app NAME, "@dir:NAME/file" = a file in its folder (nfua_common.apps: the new
        name if it exists, else the former one); None when that app is not there."""
        if a.startswith("~/"):
            return self.app_home + a[1:]
        if a.startswith("@cmd:"):
            return shell_apps.command(a[5:], environ=self.env)
        if a.startswith("@dir:"):
            name, _, rest = a[5:].partition("/")
            d = shell_apps.folder(name)
            return os.path.join(d, rest) if d else None
        return a

    # ---------------------------------------------------------------- environment
    def xdg_config(self):
        return self.env.get("XDG_CONFIG_HOME") or os.path.join(self.home, ".config")

    def xdg_data(self):
        return self.env.get("XDG_DATA_HOME") or os.path.join(self.home, ".local", "share")

    def data_dirs(self):
        dirs = [self.xdg_data()] + [d for d in (self.env.get("XDG_DATA_DIRS") or
                                                 "/usr/local/share:/usr/share").split(":") if d]
        out = []
        for d in dirs:
            d = os.path.normpath(d)
            if d not in out:
                out.append(d)
        return out

    def which(self, name):
        if "/" in name:
            return name if is_exe(name) else None
        return shutil.which(name, path=self.env.get("PATH") or os.defpath)

    def user_dir(self, name):
        """A folder of user-dirs.dirs (DESKTOP, DOWNLOAD, ...)."""
        try:
            with open(os.path.join(self.xdg_config(), "user-dirs.dirs"), encoding="utf-8") as f:
                for line in f:
                    k, _, v = line.strip().partition("=")
                    if k == "XDG_%s_DIR" % name:
                        v = v.strip().strip('"').replace("$HOME", self.home)
                        return v
        except OSError:
            pass
        default = {"DESKTOP": "Desktop", "DOWNLOAD": "Downloads", "DOCUMENTS": "Documents",
                   "MUSIC": "Music", "PICTURES": "Pictures", "VIDEOS": "Videos",
                   "TEMPLATES": "Templates", "PUBLICSHARE": "Public"}.get(name)
        return os.path.join(self.home, default) if default else None

    # ---------------------------------------------------------------- apps
    def app(self, key):
        """The command line of an [apps] entry whose program exists, or None."""
        if key in self._apps:
            return self._apps[key]
        found = None
        for cand in self.section("apps").get(key) or []:
            argv = [self.word(a) for a in cand]
            if not argv or None in argv:
                continue
            prog = argv[0]
            if "/" in prog:
                ok = is_exe(prog)
            else:
                full = self.which(prog)
                ok = bool(full)
            if ok and os.path.basename(prog).startswith("python") and len(argv) > 1 \
                    and argv[1].endswith(".py"):
                ok = os.path.isfile(argv[1])
            if ok:
                found = argv
                break
        self._apps[key] = found
        return found

    # ---------------------------------------------------------------- .desktop entries
    def desktop_entries(self):
        """[entry dict] of every visible .desktop file (first one of an id wins)."""
        if self._desktop is not None:
            return self._desktop
        seen, out = set(), []
        for d in self.data_dirs():
            base = os.path.join(d, "applications")
            for root, _dirs, files in os.walk(base):
                for fn in sorted(files):
                    if not fn.endswith(".desktop"):
                        continue
                    rel = os.path.relpath(os.path.join(root, fn), base)
                    did = rel[:-8].replace(os.sep, "-")
                    if did in seen:
                        continue
                    seen.add(did)
                    e = read_desktop(os.path.join(root, fn))
                    if e is None:
                        continue
                    e["id"] = did
                    e["path"] = os.path.join(root, fn)
                    if usable_entry(e, self):
                        out.append(e)
        self._desktop = out
        return out

    def entry_for_command(self, name):
        """The .desktop entry whose Exec runs `name` (basename), if any."""
        name = os.path.basename(name)
        for e in self.desktop_entries():
            argv = exec_argv(e.get("Exec", ""), [])
            if argv and os.path.basename(argv[0]) == name:
                return e
            if argv and len(argv) > 1 and os.path.basename(argv[0]).startswith("python") \
                    and os.path.basename(argv[1]) == name:
                return e
        return None


def is_exe(p):
    return os.path.isfile(p) and os.access(p, os.X_OK)


# ------------------------------------------------------------------ .desktop files
def read_desktop(path):
    """The [Desktop Entry] keys of a .desktop file (plain keys only, no locales)."""
    keys, inside = {}, False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    if inside:
                        break
                    inside = line == "[Desktop Entry]"
                    continue
                if inside and "=" in line and not line.startswith("#"):
                    k, _, v = line.partition("=")
                    k = k.strip()
                    if "[" not in k:
                        keys.setdefault(k, v.strip())
    except OSError:
        return None
    return keys if keys else None


def usable_entry(e, ctx):
    if e.get("Type", "Application") != "Application" or e.get("Hidden", "").lower() == "true":
        return False
    if not e.get("Exec"):
        return False
    only = [x for x in e.get("OnlyShowIn", "").split(";") if x]
    if only and "XFCE" not in only:
        return False
    if "XFCE" in e.get("NotShowIn", "").split(";"):
        return False
    tryexec = e.get("TryExec")
    if tryexec and not ctx.which(tryexec):
        return False
    return True


def exec_argv(exec_line, args):
    """Exec= -> argv with the field codes filled in by `args` (files / URLs)."""
    try:
        parts = shlex.split(exec_line.replace("%%", "\x00"))
    except ValueError:
        return []
    out, used = [], False
    for p in parts:
        if p in ("%f", "%u"):
            if args:
                out.append(args[0])
            used = True
            continue
        if p in ("%F", "%U"):
            out.extend(args)
            used = True
            continue
        if re.fullmatch(r"%[icdDnNvmk]", p):
            continue
        p = re.sub(r"%[fFuUicdDnNvmk]", "", p).replace("\x00", "%")
        if p:
            out.append(p)
    if args and not used:
        out.extend(args)
    return out


# ------------------------------------------------------------------ results
def ok(kind, argv, ctx, text, terminal=False, **extra):
    r = {"ok": True, "kind": kind, "text": text, "argv": list(argv), "cwd": ctx.home,
         "terminal": bool(terminal)}
    r.update(extra)
    return r


def fail(kind, text, message, title=None, **extra):
    r = {"ok": False, "kind": kind, "text": text, "title": title or text, "message": message}
    r.update(extra)
    return r


def not_found(text, name=None):
    return fail("notfound", text, NOT_FOUND % (name or text), title=name or text)


# ------------------------------------------------------------------ expansion
def expand_percent(line, ctx):
    """%NAME% variables; [variables] first, then the environment (any case)."""
    table = ctx.section("variables")
    lower_env = {k.lower(): v for k, v in ctx.env.items()}

    def one(m):
        name = m.group(1)
        spec = table.get(name.lower())
        if spec is not None:
            v = value_spec(spec, ctx)
            if v is not None:
                return v
        if name in ctx.env:
            return ctx.env[name]
        if name.lower() in lower_env:
            return lower_env[name.lower()]
        return m.group(0)
    return re.sub(r"%([A-Za-z_][A-Za-z0-9_()]*)%", one, line)


def value_spec(spec, ctx):
    """'~' -> home, 'xdg:NAME', '$VAR|fallback|...', plain text."""
    for alt in str(spec).split("|"):
        if alt == "":
            return ""
        if alt == "~" or alt.startswith("~/"):
            return ctx.home + alt[1:]
        if alt.startswith("xdg:"):
            v = ctx.user_dir(alt[4:])
            if v:
                return v
            continue
        if alt.startswith("$"):
            v = ctx.env.get(alt[1:])
            if v:
                return v
            continue
        return alt
    return None


def expand_path(word, ctx):
    """~, $VAR / ${VAR}, relative to home; '\\' -> '/' when that is what exists."""
    w = word
    if w == "~" or w.startswith("~/"):
        w = ctx.home + w[1:]
    elif w.startswith("~"):
        user = w[1:].split("/", 1)[0]
        try:
            w = pwd.getpwnam(user).pw_dir + w[1 + len(user):]
        except KeyError:
            pass
    w = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)",
               lambda m: ctx.env.get(m.group(1) or m.group(2), m.group(0)), w)
    if not w.startswith("/"):
        w = os.path.join(ctx.home, w)
    return os.path.normpath(w) if w != "/" else w


def looks_like_path(word):
    return word.startswith(("/", "~", "./", "../", "$")) or word in (".", "..") or "/" in word


def unquote(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    return s


WORKERS = []          # the exists() threads still running (app.py hands them to leave.leave)


def workers():
    WORKERS[:] = [t for t in WORKERS if t.is_alive()]
    return list(WORKERS)


def exists(p, timeout):
    """os.path.exists that gives up after `timeout` s (an automounted share of a PC that is
    off). None = no answer in time."""
    res = []
    t = threading.Thread(target=lambda: res.append(os.path.exists(p)), daemon=True)
    t.start()
    WORKERS.append(t)
    t.join(timeout)
    return res[0] if res else None


# ------------------------------------------------------------------ tokens
def split_line(line):
    """(words, operators_seen). Shell operators come out as their own words."""
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        words = list(lex)
    except ValueError:                       # unbalanced quotes
        words = line.split()
    ops = [w for w in words if w and all(c in "();<>|&" for c in w)]
    return words, ops


def needs_shell(line, words, ops):
    """Pipes, &&, ;, redirections, $( ), backquotes, globs, VAR=value in front: a shell's job."""
    if ops or "`" in line or "$(" in line:
        return True
    if words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
        return True
    raw = re.sub(r"'[^']*'|\"[^\"]*\"", "", line)
    return any(c in w for w in raw.split()[1:] for c in "*?")


def command_words(words):
    """The words in command position (after operators and wrappers like sudo / env)."""
    out, expect = [], True
    i = 0
    while i < len(words):
        w = words[i]
        if w in OPERATORS or (w and all(c in "();<>|&" for c in w)):
            expect = True
            i += 1
            continue
        if expect:
            base = os.path.basename(w)
            if re.fullmatch(r"\w+=.*", w) or (w.startswith("-") and out and
                                               os.path.basename(out[-1]) in WRAPPERS):
                i += 1
                continue
            if out and os.path.basename(out[-1]) == "timeout" and re.fullmatch(r"[\d.]+[smhd]?", w):
                i += 1
                continue
            out.append(w)
            if base not in WRAPPERS:
                expect = False
        i += 1
    return out


def power_hit(words, depth=0):
    """True when the words would power off, reboot, suspend or sign out."""
    cmds = command_words(words)
    names = [os.path.basename(w).lower() for w in cmds]
    lowered = [w.lower() for w in words]
    for n in names:
        if n in POWER_WORDS:
            return True
        if n in POWER_CTL and any(v in lowered for v in POWER_VERBS):
            return True
        if n == "init" and any(v in ("0", "6") for v in lowered):
            return True
    if any(os.path.basename(w).lower() in POWER_WORDS for w in words) and \
            any(n in WRAPPERS or n in SHELLS for n in names):
        return True
    if depth < 3:                                    # sh -c "..." / bash -c '...'
        for i, w in enumerate(words[:-1]):
            if os.path.basename(w) in SHELLS and words[i + 1] in ("-c", "-lc", "-ic") and i + 2 < len(words):
                inner, _ = split_line(words[i + 2])
                if power_hit(inner, depth + 1):
                    return True
    return False


def power_target(path):
    """An executable that is a power program under another name (/sbin/reboot -> systemctl)."""
    try:
        real = os.path.basename(os.path.realpath(path)).lower()
    except OSError:
        real = ""
    return os.path.basename(path).lower() in POWER_WORDS or real in POWER_WORDS


# ------------------------------------------------------------------ console or window?
def gui_program(path, ctx, depth=0):
    """True: the program opens windows (no terminal); False: a console program."""
    name = os.path.basename(path)
    if name in ctx.section("gui").get("commands", []):
        return True
    e = ctx.entry_for_command(name)
    if e is not None:
        return e.get("Terminal", "false").lower() != "true"
    try:
        with open(path, "rb") as f:
            head = f.read(4 << 20)
    except OSError:
        return False
    if head.startswith(b"\x7fELF"):
        return any(lib in head for lib in GUI_LIBS)
    if not head.startswith(b"#!"):
        return False
    text = head[:256 << 10]
    if any(m in text for m in GUI_MARKS):
        return True
    if depth < 2:
        for m in re.finditer(rb"(?m)^\s*exec\s+(?:\S+=\S+\s+)*(\S+)(?:\s+(\S+))?", text):
            a = m.group(1).decode("utf-8", "replace").strip("'\"")
            b = (m.group(2) or b"").decode("utf-8", "replace").strip("'\"")
            if os.path.basename(a).startswith("python") and b.endswith(".py") and os.path.isfile(b):
                if gui_program(b, ctx, depth + 1):
                    return True
            elif a.startswith("/") and os.path.isfile(a) and a != path:
                if gui_program(a, ctx, depth + 1):
                    return True
            elif a and "/" not in a and "$" not in a:
                full = ctx.which(a)
                if full and full != path and gui_program(full, ctx, depth + 1):
                    return True
    if text.startswith(b"#!") and b"python" in text.split(b"\n", 1)[0]:
        folder = os.path.dirname(os.path.realpath(path))
        path_dirs = {os.path.realpath(d) for d in (ctx.env.get("PATH") or "").split(":") if d}
        if folder not in path_dirs and folder not in ("/usr/bin", "/bin", "/usr/local/bin"):
            try:
                names = sorted(n for n in os.listdir(folder) if n.endswith(".py"))[:40]
            except OSError:
                names = []
            for n in names:
                try:
                    with open(os.path.join(folder, n), "rb") as f:
                        if any(m in f.read(256 << 10) for m in GUI_MARKS[:6]):
                            return True
                except OSError:
                    pass
    return False


def with_terminal(argv, ctx, key="terminal_run"):
    t = ctx.app(key)
    return (t + list(argv)) if t else list(argv)


def program(kind, full, args, ctx, text, **extra):
    """Run an executable: a terminal around it when it is a console program."""
    argv = [full] + list(args)
    if gui_program(full, ctx):
        return ok(kind, argv, ctx, text, target=full, **extra)
    return ok(kind, with_terminal(argv, ctx), ctx, text, terminal=True, target=full, **extra)


# ------------------------------------------------------------------ steps
def open_path(p, ctx, text, via="path"):
    """A folder -> Explorer, an executable -> runs, any other file -> its default app."""
    if os.path.isdir(p):
        ex = ctx.app("explorer")
        if not ex:
            opener = ctx.app("opener")
            if not opener:
                return fail("notfound", text, "There is no file manager to open '%s'." % p)
            return ok("folder", opener + [p], ctx, text, target=p, via=via, app="xdg-open")
        return ok("folder", ex + [p], ctx, text, target=p, via=via, app="nfua-explorer")
    if executable_file(p):
        if power_target(p):
            return power("box", ctx, text)
        return program("program", p, [], ctx, text, via=via)
    opener = ctx.app("opener")
    if not opener:
        return fail("notfound", text, "There is no program to open '%s'." % p)
    return ok("file", opener + [p], ctx, text, target=p, via=via, app=default_app(p, ctx))


def executable_file(p):
    """Runs as a program: executable AND a real program (ELF or #!). NTFS drives mark every
    file executable, so the bit alone says nothing."""
    if not is_exe(p):
        return False
    try:
        with open(p, "rb") as f:
            head = f.read(4)
    except OSError:
        return False
    return head.startswith(b"\x7fELF") or head.startswith(b"#!")


def default_app(p, ctx):
    """The .desktop id that opens this file (best effort, for --resolve)."""
    mime = mimetypes.guess_type(p)[0]
    if mime is None:
        try:
            with open(p, "rb") as f:
                chunk = f.read(4096)
            mime = "text/plain" if b"\0" not in chunk else "application/octet-stream"
        except OSError:
            return None
    return mime_default(mime, ctx)


def mime_default(mime, ctx):
    lists = [os.path.join(ctx.xdg_config(), "mimeapps.list")]
    lists += [os.path.join(d, "mimeapps.list") for d in
              (ctx.env.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
    for d in ctx.data_dirs():
        lists += [os.path.join(d, "applications", "mimeapps.list"),
                  os.path.join(d, "applications", "defaults.list")]
    for lst in lists:
        try:
            with open(lst, encoding="utf-8", errors="replace") as f:
                section = ""
                for line in f:
                    line = line.strip()
                    if line.startswith("["):
                        section = line
                        continue
                    if section in ("[Default Applications]", "[Added Associations]") and line.startswith(mime + "="):
                        first = line.split("=", 1)[1].split(";")[0].strip()
                        if first:
                            return first
        except OSError:
            continue
    return None


def scheme_handler(scheme, ctx):
    if mime_default("x-scheme-handler/" + scheme, ctx):
        return True
    for e in ctx.desktop_entries():
        if "x-scheme-handler/%s;" % scheme in e.get("MimeType", "") + ";":
            return True
    return False


RESTART_WORDS = {"reboot", "--reboot", "soft-reboot", "kexec", "restart"}
SIGNOUT_WORDS = {"--logout", "logoff", "logout", "terminate-user", "terminate-session",
                 "kill-user", "kill-session", "signout"}


def power_choice(mode, text, args):
    """What the Shut Down box opens with: "restart", "signout" or None (shutdown preselected)."""
    a = [x.lower().lstrip("/-") for x in args]
    if mode in ("restart", "signout"):
        return mode
    if mode == "shutdown":
        if any(x in ("r", "g") for x in a):
            return "restart"
        if "l" in a:
            return "signout"
        return None
    words = {os.path.basename(w).lower() for w in split_line(text)[0]}
    if words & RESTART_WORDS:
        return "restart"
    if words & SIGNOUT_WORDS:
        return "signout"
    return None


def power(mode, ctx, text, args=()):
    """mode "shutdown": the familiar `shutdown` command's switches; "restart" / "signout": those
    choices; "box": any other power word. Everything but `shutdown /s` opens the Shut Down box
    (the taskbar's --shutdown-dialog [restart|signout]), which never runs anything by itself."""
    a = [x.lower().lstrip("/-") for x in args]
    if mode == "shutdown" and a and a[0] in ("a", "abort"):
        return fail("unavailable", text, "Nothing is cancelled from here: click Cancel on the "
                    "shutdown notice, or press Alt+Pause again.", title="shutdown")
    if mode == "shutdown" and "s" in a and not any(x in ("r", "l", "h", "g", "i", "p", "fw") for x in a):
        argv = ctx.app("shutdown_now")
        if argv:
            return ok("power", argv, ctx, text, power="shutdown",
                      note="shuts down after a 5 second notice with Cancel")
    argv = ctx.app("shutdown_box")
    if not argv:
        return fail("unavailable", text, "The Shut Down box is not installed, and power "
                    "commands are never run directly from Run.", title=text.split()[0])
    choice = power_choice(mode, text, args)
    return ok("power", argv + ([choice] if choice else []), ctx, text, power="box", choice=choice,
              note="the Shut Down box: nothing happens until you choose")


def settings(page, ctx, text, note=None):
    argv = ctx.app("settings")
    if not argv:
        return None
    if page:
        if page.startswith("@"):
            other = ctx.app(page[1:])
            if other:
                return ok("program", other, ctx, text, via="alias")
            page = None
        else:
            argv = argv + ["--page", page]
    r = ok("settings", argv, ctx, text, page=page)
    if note:
        r["note"] = note
    return r


def settings_page(name, ctx):
    """A familiar page name (ms-settings:<page>) -> a page of the Settings app (or None)."""
    n = name.strip().lower()
    mapped = ctx.section("ms_settings").get(n)
    if mapped:
        return mapped
    if n in ctx.section("settings").get("pages", []):
        return n
    return None


def known_name(line, words, ctx, text):
    """Step 2: names.toml. Returns a result or None."""
    low = line.strip().lower()
    if low.startswith("ms-settings:"):
        page = low[len("ms-settings:"):].strip()
        if not page:
            return settings(None, ctx, text)
        p = settings_page(page, ctx)
        return settings(p, ctx, text, note=None if p else "no page '%s' here: the Settings home page" % page)
    if low.startswith("shell:"):
        return shell_folder(low[len("shell:"):].strip(), ctx, text)
    if not words:
        return None
    first = words[0].lower()
    table = ctx.section("names")
    spec = table.get(first)
    if spec is None:
        for ext in (".exe", ".msc", ".cpl", ".com", ".bat"):
            if first.endswith(ext) and first[:-len(ext)] in table:
                spec = table[first[:-len(ext)]]
                break
    if spec is None:
        return None
    args = words[1:]
    sub = spec.get("with") or {}
    if args and " ".join(args).lower() in sub:      # perfmon /res -> the Resource Monitor
        spec, args = {"app": sub[" ".join(args).lower()]}, []
    if "unavailable" in spec:
        return fail("unavailable", text, "'%s' is not available here. %s" % (words[0], spec["unavailable"]),
                    title=words[0])
    if "power" in spec:
        return power(spec["power"], ctx, text, args)
    if spec.get("applet"):
        if not args:                                 # control, control.exe: the classic Control Panel
            return settings("@controlpanel", ctx, text)
        applet = " ".join(args).lower()
        page = ctx.section("control").get(applet) or settings_page(applet, ctx)
        if page is None and applet.endswith(".cpl"):
            page = ctx.section("control").get(applet[:-4])
        return settings(page, ctx, text, note=None if page else "no page for '%s' here: the Settings home page" % applet)
    if spec.get("page"):
        return settings(spec["page"], ctx, text)
    argv = ctx.app(spec.get("app", ""))
    if not argv:
        return None                                  # its program is not installed here
    mode = spec.get("args", "none")
    if mode == "files":
        argv = argv + [expand_path(a, ctx) for a in args]
    elif mode == "path" and args:
        joined = " ".join(args)
        lowj = joined.lower()
        if lowj.startswith("shell:"):
            r = shell_folder(lowj[6:], ctx, text)
            return r
        p = smb_path(joined, ctx) if joined.startswith(("\\\\", "//")) else expand_path(unquote(joined), ctx)
        if isinstance(p, dict):
            return p
        argv = argv + [p]
    elif mode == "raw":
        argv = argv + args
    return ok("alias", argv, ctx, text, name=first)


def shell_folder(name, ctx, text):
    spec = ctx.section("shell").get(name)
    if spec is None:
        return not_found(text)
    if spec.startswith("@"):
        argv = ctx.app(spec[1:])
        return ok("alias", argv, ctx, text, name="shell:" + name) if argv else not_found(text)
    ex = ctx.app("explorer")
    if spec == "":
        return ok("folder", ex, ctx, text, target="", app="nfua-explorer") if ex else not_found(text)
    p = value_spec(spec, ctx)
    if not p or not os.path.isdir(p):
        return not_found(text)
    return open_path(p, ctx, text, via="shell")


# ------------------------------------------------------------------ \\server\share
def smb_mounts(ctx):
    """[(host, share, mount point)] from the CIFS / SMB lines of fstab."""
    out = []
    try:
        with open(ctx.fstab, encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3 or line.lstrip().startswith("#"):
                    continue
                if parts[2] not in ("cifs", "smb3", "smbfs"):
                    continue
                src = parts[0].replace("\\040", " ")
                mnt = parts[1].replace("\\040", " ")
                m = re.match(r"//([^/]+)/(.+)$", src)
                if m:
                    out.append((m.group(1).lower(), m.group(2).strip("/"), mnt))
    except OSError:
        pass
    return out


def host_names(ctx):
    """name -> the address fstab uses: [smb] aliases + Host lines of ~/.ssh/config."""
    names = {k.lower(): str(v).lower() for k, v in ctx.section("smb").get("aliases", {}).items()}
    try:
        with open(ctx.ssh_config, encoding="utf-8", errors="replace") as f:
            hosts = []
            for line in f:
                kv = line.strip().split(None, 1)
                if len(kv) != 2:
                    continue
                k, v = kv[0].lower(), kv[1].strip()
                if k == "host":
                    hosts = [h.lower() for h in v.split() if "*" not in h and "?" not in h]
                elif k == "hostname":
                    for h in hosts:
                        names.setdefault(h, v.lower())
    except OSError:
        pass
    return names


def smb_path(text, ctx):
    """\\\\server\\share\\rest -> the local path, or a not-found result."""
    t = unquote(text).replace("\\", "/")
    m = re.match(r"//+([^/]+)(?:/+([^/]+))?(/.*)?$", t)
    if not m:
        return not_found(text)
    host = m.group(1).lower()
    aliases = host_names(ctx)
    address = aliases.get(host, host)
    mounts = [x for x in smb_mounts(ctx) if x[0] in (host, address) or aliases.get(x[0]) == address]
    if not mounts:
        return not_found(text)
    if not m.group(2):
        parents = {os.path.dirname(x[2]) for x in mounts}
        if len(parents) == 1:
            return parents.pop()
        return not_found(text)
    share = m.group(2).lower()
    for _h, s, mnt in mounts:
        if s.lower() == share:
            rest = (m.group(3) or "").strip("/")
            return os.path.join(mnt, rest) if rest else mnt
    return not_found(text)


# ------------------------------------------------------------------ URLs
def url_of(line, ctx):
    """The URL for a line, or None."""
    s = line.strip()
    if " " in s:
        return None
    schemes = ctx.section("url").get("schemes", ["http", "https", "ftp", "mailto"])
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]*):(?!\d)(//)?", s)
    if m:
        sch = m.group(1).lower()
        if len(sch) == 1:                            # C:
            return None
        if sch in schemes:
            return s
        if m.group(2) and scheme_handler(sch, ctx):
            return s
        return None
    if re.match(r"www\.[^\s/]+\.[^\s/]+", s, re.I):
        return "http://" + s
    m = re.match(r"(localhost|\d{1,3}(?:\.\d{1,3}){3}|(?:[A-Za-z0-9-]+\.)+([A-Za-z]{2,24}))(:\d{1,5})?([/?#]\S*)?$", s)
    if not m:
        return None
    host, tld = m.group(1), (m.group(2) or "").lower()
    if host == "localhost" or re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        if host != "localhost" and not all(int(x) < 256 for x in host.split(".")):
            return None
        return "http://" + s
    if tld in ("local", "lan", "internal") or host.lower().endswith(".home.arpa") or \
            tld in ctx.section("url").get("tlds", []):
        return "https://" + s if not m.group(3) else "http://" + s
    return None


# ------------------------------------------------------------------ launchers
def launcher(line, words, ctx, text):
    entries = ctx.desktop_entries()
    low = line.strip().lower()
    first = words[0].lower() if words else ""
    args = [expand_path(a, ctx) if looks_like_path(a) else a for a in words[1:]]

    def match(levels):
        for test in levels:
            hits = [e for e in entries if test(e)]
            vis = [e for e in hits if e.get("NoDisplay", "").lower() != "true"]
            if hits:
                return (vis or hits)[0]
        return None

    e = None
    if " " in low:                                   # "task manager", "google chrome"
        e = match([lambda e: e.get("Name", "").lower() == low])
        if e:
            args = []
    if e is None and first:
        e = match([lambda e: e["id"].lower() == first,
                   lambda e: e.get("Name", "").lower() == first,
                   lambda e: plain_exec(e) == first,
                   lambda e: re.split(r"[-.]", e["id"].lower())[-1] == first])
    if e is None and first and len(words) == 1:
        word_hits = [x for x in entries if x.get("NoDisplay", "").lower() != "true"
                     and first in x.get("Name", "").lower().split()]
        if len(word_hits) == 1:
            e = word_hits[0]
    if e is None:
        return None
    argv = exec_argv(e["Exec"], args)
    if not argv:
        return None
    prog = ctx.which(argv[0])
    if not prog:
        return None
    argv[0] = prog
    if power_hit(argv):
        return power("box", ctx, text)
    term = e.get("Terminal", "").lower() == "true"
    if term:
        argv = with_terminal(argv, ctx, "terminal_app")
    r = ok("launcher", argv, ctx, text, terminal=term, desktop=e["id"], name=e.get("Name", ""))
    if e.get("Path"):
        r["cwd"] = e["Path"]
    return r


def plain_exec(e):
    """The program name of an entry whose Exec has no arguments of its own (only field codes),
    so typing that name means exactly this entry."""
    argv = exec_argv(e.get("Exec", ""), [])
    return os.path.basename(argv[0]).lower() if len(argv) == 1 else None


# ------------------------------------------------------------------ the table for other apps
def table(ctx=None):
    """The names table as other apps (Search) should read it: the shipped file with the user's
    own laid over it, every [apps] entry replaced by the command line that would run now (None
    when its program is not there). `nfua-run --table` prints it as JSON."""
    ctx = ctx or Context()
    out = {k: v for k, v in ctx.table.items() if k != "apps"}
    out["apps"] = {k: ctx.app(k) for k in sorted(ctx.section("apps"))}
    return out


# ------------------------------------------------------------------ the whole thing
def resolve(text, ctx=None):
    ctx = ctx or Context()
    line = (text or "").strip()
    if not line:
        return fail("empty", text or "", "Type the name of a program, folder, document, or Internet resource.")
    line = expand_percent(line, ctx)

    # drive letters: no sensible mapping here
    if re.match(r"[A-Za-z]:([\\/]|$)", line) or re.match(r"\"[A-Za-z]:[\\/]", line):
        return fail("unavailable", text, NOT_FOUND % unquote(line.split(" ", 1)[0] if not line.startswith('"') else line)
                    + "\n\nDrive letters are not used here: type a path such as / or ~/Documents. "
                    "Drives are under /run/media/%s, network shares under //server/<share>."
                    % pwd.getpwuid(os.getuid()).pw_name, title=unquote(line))

    # \\server\share
    if line.startswith(("\\\\", "//")) or line.startswith(("\"\\\\", "\"//")):
        p = smb_path(line, ctx)
        if isinstance(p, dict):
            return p
        e = exists(p, ctx.timeout)
        if e is False:
            return not_found(text)
        r = open_path(p, ctx, text, via="smb") if e else ok("folder", (ctx.app("explorer") or ctx.app("opener") or []) + [p], ctx, text, target=p, via="smb")
        return r

    # file:// URLs are paths
    if line.lower().startswith("file://"):
        from urllib.parse import unquote as url_unquote
        line = url_unquote(line[7:]) or "/"

    # scheme:... (not ms-settings: / shell:, which are familiar names): a URL or nothing
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]+):(?!\d)", line)
    if m and m.group(1).lower() not in ("ms-settings", "shell"):
        u = url_of(line, ctx)
        opener = ctx.app("opener")
        if u and opener:
            return ok("url", opener + [u], ctx, text, target=u)
        return not_found(text, line)

    # 1. paths: the whole line (spaces allowed without quotes, as in the familiar box)
    whole = unquote(line)
    if looks_like_path(whole) or "\\" in whole:
        p = expand_path(whole, ctx)
        if not os.path.lexists(p) and "\\" in whole:
            p2 = expand_path(whole.replace("\\", "/"), ctx)
            if os.path.lexists(p2):
                p = p2
        if os.path.exists(p):
            return open_path(p, ctx, text)

    words, ops = split_line(line)
    if not words:
        return not_found(text)
    shell = needs_shell(line, words, ops)

    # power words never run as typed (also inside sudo / sh -c / a shell line)
    first_low = os.path.basename(words[0]).lower()
    if first_low.rsplit(".", 1)[0] not in ("shutdown", "logoff", "restart") and power_hit(words):
        return power("box", ctx, text)

    # 1b. a path with arguments: an executable gets them
    if not shell and looks_like_path(words[0]):
        p = expand_path(words[0], ctx)
        if len(words) > 1 and os.path.exists(p) and executable_file(p):
            if power_target(p):
                return power("box", ctx, text)
            return program("program", p, [expand_arg(a, ctx) for a in words[1:]], ctx, text, via="path")
        if len(words) == 1 and os.path.exists(p):
            return open_path(p, ctx, text)
        u = url_of(line, ctx)                        # example.com/page
        if u and ctx.app("opener"):
            return ok("url", ctx.app("opener") + [u], ctx, text, target=u)
        return not_found(text, whole if looks_like_path(whole) else words[0])

    # 2. familiar names (names.toml)
    if not shell or line.lower().startswith(("ms-settings:", "shell:")):
        r = known_name(line, words, ctx, text)
        if r is not None:
            return r

    # 3. URLs
    u = url_of(line, ctx)
    if u:
        opener = ctx.app("opener")
        if opener:
            return ok("url", opener + [u], ctx, text, target=u)

    # a shell line: runs through sh -c when its first command exists
    if shell:
        cmds = command_words(words)
        head = cmds[0] if cmds else words[0]
        if head in SHELL_WORDS or head.startswith("(") or re.fullmatch(r"\w+=.*", head):
            return ok("shell", with_terminal(["sh", "-c", line], ctx), ctx, text, terminal=True)
        full = ctx.which(expand_path(head, ctx) if looks_like_path(head) else head)
        if not full:
            return not_found(text, head)
        if gui_program(full, ctx):
            return ok("shell", ["sh", "-c", line], ctx, text)
        return ok("shell", with_terminal(["sh", "-c", line], ctx), ctx, text, terminal=True)

    # 4. launchers (.desktop)
    r = launcher(line, words, ctx, text)
    if r is not None:
        return r

    # 5. commands on PATH
    full = ctx.which(words[0])
    if full:
        if power_target(full):
            return power("box", ctx, text)
        return program("command", full, [expand_arg(a, ctx) for a in words[1:]], ctx, text)

    # 6. a file or folder in the home folder, by its bare name ("Downloads")
    p = os.path.join(ctx.home, whole)
    if os.path.exists(p):
        return open_path(p, ctx, text, via="home")

    return not_found(text, words[0] if len(words) > 1 else whole)


def expand_arg(a, ctx):
    """Arguments: ~ and $VAR expanded (no shell runs to do it)."""
    if a == "~" or a.startswith("~/"):
        return ctx.home + a[1:]
    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)",
                  lambda m: ctx.env.get(m.group(1) or m.group(2), m.group(0)), a)

