"""Steam Shader Pre-Caching helper (M-199, no Qt):

Reads and updates Steam's `config/config.vdf` (`InstallConfigStore` -> `Software` -> `Valve` ->
`Steam` -> `ShaderCacheManager` -> `DisableShaderCache` / `EnableShaderBackgroundProcessing`)
cleanly when Steam is closed, keeping every other byte untouched. Integrates with `nfua-games`
when it exposes a shader pre-caching key via `--keys --json`.
"""
import json
import os
import re
import tempfile
import time

import netedit
import store
from model import SetError

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*|\[[^\]\n]*\]|([^\s"{}\[\]]+)')
_ESC = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}

_GAMES_SHADER_KEYS = ("steam_shader_precaching", "steam_shader_precache", "shader_precache", "shader_precaching")
STAMP_NAME = "steam-shader-default-applied"


def _unescape(s):
    if "\\" not in s:
        return s
    return re.sub(r"\\(.)", lambda m: _ESC.get(m.group(1), m.group(1)), s)


def _escape(s):
    return str(s).replace("\\", "\\\\").replace('"', '\\"')


class _Block:
    __slots__ = ("key", "key_start", "open", "close", "items", "new", "parent")

    def __init__(self, key, key_start, open_pos, parent=None):
        self.key, self.key_start, self.open, self.close = key, key_start, open_pos, None
        self.items = []
        self.new = None
        self.parent = parent

    def child(self, key, kind=None):
        low = key.lower()
        found = None
        for k, knd, payload, _ks in self.items:
            if k.lower() == low and (kind is None or knd == kind):
                found = (knd, payload)
        return found

    def block(self, key):
        c = self.child(key, "block")
        return c[1] if c else None

    def value(self, key):
        c = self.child(key, "value")
        return c[1][0] if c else None


class _Doc:
    """Byte-preserving Steam KeyValues editor."""

    def __init__(self, raw):
        self.raw = raw
        self.text = raw.decode("utf-8", "surrogateescape")
        self.edits = []
        self.root = self._parse()

    def _parse(self):
        t = self.text
        root = _Block("", -1, -1)
        root.close = len(t)
        stack = [root]
        key = None
        for m in _TOKEN.finditer(t):
            q, b, bare = m.group(1), m.group(2), m.group(3)
            if b == "{":
                blk = _Block(key[0] if key else "", key[1] if key else m.start(), m.start(), stack[-1])
                if key is not None:
                    stack[-1].items.append((key[0], "block", blk, key[1]))
                stack.append(blk)
                key = None
            elif b == "}":
                if len(stack) > 1:
                    stack[-1].close = m.start()
                    stack.pop()
                key = None
            elif q is not None or bare is not None:
                if key is None:
                    key = (_unescape(q) if q is not None else bare, m.start())
                else:
                    span = (m.start(1), m.end(1)) if q is not None else (m.start(), m.end())
                    val = _unescape(q) if q is not None else bare
                    stack[-1].items.append((key[0], "value", (val, span[0], span[1], q is not None), key[1]))
                    key = None
        for blk in stack[1:]:
            blk.close = len(t)
        return root

    def find(self, *path):
        cur = self.root
        for k in path:
            cur = cur.block(k) if cur is not None else None
        return cur

    def _line_start(self, pos):
        return self.text.rfind("\n", 0, pos) + 1

    def _indent_at(self, pos):
        ls = self._line_start(pos)
        m = re.match(r"[ \t]*", self.text[ls:pos])
        return m.group(0) if m and ls + len(m.group(0)) == pos else ""

    def _child_indent(self, blk):
        for _k, _kind, _p, ks in blk.items:
            ind = self._indent_at(ks)
            if ind or self._line_start(ks) == ks:
                return ind
        return (self._indent_at(blk.key_start) if blk.key_start >= 0 else "") + "\t"

    def _sep(self, blk):
        for _k, kind, _p, ks in blk.items:
            if kind == "value":
                m = re.match(r'"(?:[^"\\]|\\.)*"([ \t]+)', self.text[ks:])
                if m:
                    return m.group(1)
        return "\t\t"

    def _insert_pos(self, blk):
        if blk.close is None or blk.close >= len(self.text):
            return len(self.text)
        ls = self._line_start(blk.close)
        if self.text[ls:blk.close].strip():
            return blk.close
        return ls

    def set_value(self, blk, key, text):
        if blk.new is not None:
            for i, (k, _v) in enumerate(blk.new):
                if k.lower() == key.lower():
                    blk.new[i] = (k, text)
                    return "set"
            blk.new.append((key, text))
            return "added"
        c = blk.child(key, "value")
        if c:
            _v, s, e, quoted = c[1]
            self.edits.append((s, e, _escape(text) if quoted else '"%s"' % _escape(text)))
            return "set"
        ind = self._child_indent(blk)
        line = '%s"%s"%s"%s"\n' % (ind, _escape(key), self._sep(blk), _escape(text))
        pos = self._insert_pos(blk)
        if pos == blk.close:
            line = "\n" + line + (self._indent_at(blk.key_start) if blk.key_start >= 0 else "")
        self.edits.append((pos, pos, line))
        return "added"

    def add_block(self, parent, key):
        blk = _Block(key, -1, -1, parent)
        blk.new = []
        self.edits.append((self._insert_pos(parent), None, blk))
        blk.key_start = parent
        return blk

    def result(self):
        if not self.edits:
            return self.raw
        out = self.text
        for start, end, rep in sorted(self.edits, key=lambda e: e[0], reverse=True):
            if isinstance(rep, _Block):
                parent = rep.key_start
                ind = self._child_indent(parent)
                sep = self._sep(parent) if any(kind == "value" for _k, kind, _p, _s in parent.items) else "\t\t"
                body = "".join('%s\t"%s"%s"%s"\n' % (ind, _escape(k), sep, _escape(v)) for k, v in rep.new)
                rep = '%s"%s"\n%s{\n%s%s}\n' % (ind, _escape(rep.key), ind, body, ind)
                end = start
            out = out[:start] + rep + out[end:]
        return out.encode("utf-8", "surrogateescape")


def steam_roots(environ=None):
    """Candidate Steam installation roots in priority order (aligned with `nfua_games.steam.roots`)."""
    env = os.environ if environ is None else environ
    for var in ("NFUA_SETTINGS_STEAM_ROOT", "NFUA_GAMES_STEAM_ROOT"):
        given = env.get(var)
        if given is not None:
            return [os.path.realpath(p) for p in given.split(os.pathsep) if p and os.path.isdir(p)]
    home = env.get("HOME") or os.path.expanduser("~")
    out = []
    for rel in (".steam/steam", ".steam/root", ".local/share/Steam",
                ".var/app/com.valvesoftware.Steam/.local/share/Steam"):
        d = os.path.join(home, rel)
        if os.path.isfile(os.path.join(d, "steamapps", "libraryfolders.vdf")) or \
                os.path.isdir(os.path.join(d, "steamapps")):
            r = os.path.realpath(d)
            if r not in out:
                out.append(r)
    return out


def stamp_path(environ=None):
    """Path to `nfua-games`'s one-time opt-out stamp (`$XDG_STATE_HOME/nfua/games/steam-shader-default-applied`)."""
    import wire  # noqa: F401
    from nfua_common import paths
    return paths.app_dir("state", "games", STAMP_NAME, environ=environ)


def _ensure_stamp(environ=None):
    stamp = stamp_path(environ)
    if not os.path.isfile(stamp):
        payload = json.dumps({"format": 1, "applied_at": int(time.time()), "source": "user"}, indent=2) + "\n"
        store.atomic_write(stamp, payload)
    return stamp


def config_path(environ=None):
    """Path to Steam's `config/config.vdf`, or None when Steam is not installed."""
    for r in steam_roots(environ):
        p = os.path.join(r, "config", "config.vdf")
        if os.path.isfile(p):
            return p
    return None


def steam_running(proc=None, environ=None):
    """True when a non-zombie Steam client process owned by this user is running."""
    env = os.environ if environ is None else environ
    proc = proc or env.get("NFUA_SETTINGS_PROC") or "/proc"
    want = env.get("NFUA_SETTINGS_STEAM_COMM") or env.get("NFUA_GAMES_STEAM_COMM") or "steam"
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return False
    uid = os.getuid()
    for p in pids:
        try:
            if os.stat(os.path.join(proc, p)).st_uid != uid:
                continue
            with open(os.path.join(proc, p, "comm"), encoding="utf-8", errors="replace") as f:
                if f.read().strip() != want:
                    continue
            with open(os.path.join(proc, p, "stat"), encoding="utf-8", errors="replace") as f:
                if f.read().rsplit(")", 1)[-1].split()[0] in ("Z", "X"):
                    continue
            return True
        except (OSError, IndexError):
            continue
    return False


def _read_doc(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
        return _Doc(raw), raw
    except OSError as e:
        raise store.Missing("%s cannot be read (%s)" % (store.tilde(path), e.strerror or e))


def _enabled_from_doc(doc):
    scm = doc.find("InstallConfigStore", "Software", "Valve", "Steam", "ShaderCacheManager")
    if scm is None:
        return True
    val = scm.value("DisableShaderCache")
    if val is None:
        return True
    return str(val).strip() != "1"


def _games_tool():
    """Path to `nfua-games`, fenced to the sandbox `$W` during harness runs."""
    exe = store.tool("nfua-games")
    if not exe:
        return None
    w = os.environ.get("W")
    if (store.harness() or os.environ.get("NFUA_SETTINGS_CALLS")) and w:
        real_w = os.path.realpath(w) + os.sep
        if not os.path.realpath(exe).startswith(real_w):
            return None
    return exe


def _games_keys():
    """Return {key: meta} from `nfua-games --keys --json`, or {} when unavailable."""
    exe = _games_tool()
    if not exe:
        return {}
    rc, out, _err = store.run_split([exe, "--keys", "--json"], timeout=3)
    if rc != 0:
        return {}
    try:
        d = json.loads(out)
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _sync_games(on, config_path_str):
    """Keep `nfua-games`'s shader pre-caching setting in sync when supported; raise SetError on failure."""
    exe = _games_tool()
    if not exe:
        return
    keys = _games_keys()
    if not keys:
        return
    for k in _GAMES_SHADER_KEYS:
        if k in keys:
            rc, out, err = store.run_split([exe, "--set", "%s=%s" % (k, "true" if on else "false")], timeout=5)
            if rc != 0:
                lines = (err or out or "").strip().splitlines()
                detail = lines[-1] if lines else "exit code %s" % rc
                raise SetError("Updated %s, but %s --set %s failed: %s" % (
                    store.tilde(config_path_str), os.path.basename(exe), k, detail))
            break


def status(environ=None):
    """Read-only summary: {"installed", "running", "enabled", "path"}."""
    path = config_path(environ)
    running = steam_running(environ=environ)
    if not path:
        return {"installed": False, "running": running, "enabled": None, "path": None}
    try:
        doc, _raw = _read_doc(path)
        enabled = _enabled_from_doc(doc)
    except store.Missing:
        enabled = None
    return {"installed": True, "running": running, "enabled": enabled, "path": path}


def is_enabled(environ=None):
    """Current Steam Shader Pre-Caching state; raises store.Missing when Steam is not installed."""
    path = config_path(environ)
    if not path:
        raise store.Missing("Steam is not installed (no config.vdf found)")
    doc, _raw = _read_doc(path)
    return _enabled_from_doc(doc)


def _atomic_write_bytes(path, raw, before_stat):
    real = os.path.realpath(path)
    st = os.stat(real)
    if (st.st_size, st.st_mtime_ns) != before_stat:
        raise SetError("%s changed while being edited (Steam running?): nothing written" % store.tilde(path))
    store.backup_once(real)
    folder = os.path.dirname(real)
    fd, tmp = tempfile.mkstemp(prefix=".nfua-settings-", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, st.st_mode & 0o7777)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def set_enabled(on, environ=None):
    """Enable or disable Steam Shader Pre-Caching in `config.vdf` when Steam is closed."""
    path = config_path(environ)
    if not path:
        raise SetError("Steam is not installed (no config.vdf found).")
    why = netedit.session_gate("Steam shader pre-caching", sandbox=netedit.sandboxed(path))
    if why:
        raise SetError(why)
    if steam_running(environ=environ):
        raise SetError("Steam is running: close Steam before changing Shader Pre-Caching.")
    real = os.path.realpath(path)
    try:
        st = os.stat(real)
        with open(real, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise SetError("Could not read %s: %s" % (store.tilde(path), e.strerror or e))
    doc = _Doc(raw)
    old = _enabled_from_doc(doc)
    steam_blk = doc.find("InstallConfigStore", "Software", "Valve", "Steam")
    if steam_blk is None:
        raise SetError("Unexpected %s structure (missing InstallConfigStore/Software/Valve/Steam)." % store.tilde(path))
    scm = steam_blk.block("ShaderCacheManager")
    if scm is None:
        scm = doc.add_block(steam_blk, "ShaderCacheManager")
    want = bool(on)
    doc.set_value(scm, "DisableShaderCache", "0" if want else "1")
    doc.set_value(scm, "EnableShaderBackgroundProcessing", "1" if want else "0")
    new_raw = doc.result()
    if steam_running(environ=environ):
        raise SetError("Steam started while editing: close Steam before changing Shader Pre-Caching.")
    if new_raw != raw:
        _atomic_write_bytes(real, new_raw, (st.st_size, st.st_mtime_ns))
        store.log_change("Steam Shader Pre-Caching", "on" if old else "off", "on" if want else "off",
                         store.tilde(path))
    _ensure_stamp(environ)
    _sync_games(want, path)
