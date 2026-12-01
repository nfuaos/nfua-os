"""Changing single keys in other programs' small settings files, leaving every other line alone.

Two forms:
  * "env"  KEY=VALUE lines, '#' comments (systemd environment.d files, MangoHud.conf)
  * "py"   the entries of the `user_settings = { "KEY": "VALUE", ... }` dict of a Proton
           user_settings.py

read(path, form) -> {key: value}; update(path, form, {key: value | None}) changes / adds / removes
keys (None = remove). A missing file is created ("env" form only) with HEADER as its first line.
Every write is atomic (temporary file + rename, the old mode kept) and passes the test fence.
"""
import os
import re

from nfua_presets import fence

HEADER = "# lines marked by Performance Presets (nfua-presets) are changed by its presets"

_ENV = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_.]*)\s*=\s*(.*?)\s*$")
_PY_OPEN = re.compile(r"^\s*user_settings\s*=\s*\{")
_PY_ITEM = re.compile(r"""^(\s*)(["'])([^"']+)\2\s*:\s*(["'])(.*?)\4\s*,?\s*(#.*)?$""")


def _text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _unquote(v):
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def read(path, form="env"):
    t = _text(path)
    out = {}
    if t is None:
        return out
    if form == "env":
        for line in t.splitlines():
            if line.lstrip().startswith("#"):
                continue
            m = _ENV.match(line)
            if m:
                out[m.group(1)] = _unquote(m.group(2))
        return out
    inside = False
    for line in t.splitlines():
        if not inside:
            inside = bool(_PY_OPEN.match(line))
            continue
        if line.strip().startswith("}"):
            break
        m = _PY_ITEM.match(line)
        if m:
            out[m.group(3)] = m.group(5)
    return out


def exists(path):
    return os.path.isfile(path)


def _write(path, text):
    fence.check_path(path)
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    mode = None
    try:
        mode = os.stat(path).st_mode & 0o7777
    except FileNotFoundError:
        pass
    tmp = os.path.join(d, ".%s.nfua-presets-%d" % (os.path.basename(path), os.getpid()))
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def _env_value(v):
    return '"%s"' % v if (" " in v or ";" in v) else v


def update(path, form, changes):
    """Apply CHANGES {key: value or None}; returns True when the file changed."""
    if not changes:
        return False
    t = _text(path)
    if t is None:
        if form != "env":
            raise FileNotFoundError(path)
        if all(v is None for v in changes.values()):
            return False
        t = HEADER + "\n"
    lines = t.split("\n")
    trailing = lines and lines[-1] == ""
    if trailing:
        lines = lines[:-1]
    todo = dict(changes)
    out = []
    if form == "env":
        for line in lines:
            m = None if line.lstrip().startswith("#") else _ENV.match(line)
            if m and m.group(1) in changes:
                k = m.group(1)
                if k in todo and todo[k] is not None:
                    out.append("%s=%s" % (k, _env_value(str(todo.pop(k)))))
                else:
                    todo.pop(k, None)          # removed (or a duplicate line of a key set above)
                continue
            out.append(line)
        for k, v in todo.items():
            if v is not None:
                out.append("%s=%s" % (k, _env_value(str(v))))
    else:
        inside = done = False
        indent = "    "
        for line in lines:
            if done:
                out.append(line)
                continue
            if not inside:
                inside = bool(_PY_OPEN.match(line))
                out.append(line)
                continue
            if line.strip().startswith("}"):
                for k, v in todo.items():
                    if v is not None:
                        out.append('%s"%s": "%s",' % (indent, k, str(v).replace('"', "")))
                todo = {}
                done = True
                out.append(line)
                continue
            m = _PY_ITEM.match(line)
            if m and m.group(3) in changes:
                indent = m.group(1) or indent
                k = m.group(3)
                if k in todo and todo[k] is not None:
                    tail = ("  " + m.group(6)) if m.group(6) else ""
                    out.append('%s"%s": "%s",%s' % (m.group(1), k, str(todo.pop(k)).replace('"', ""), tail))
                else:
                    todo.pop(k, None)
                continue
            if m:
                indent = m.group(1) or indent
            out.append(line)
        if not done:
            raise ValueError("%s: no user_settings = { ... } block" % path)
    new = "\n".join(out) + ("\n" if trailing or form == "env" else "")
    if new == t:
        return False
    _write(path, new)
    return True


def only_header_left(path):
    """True when an env file holds nothing but our header, comments and blank lines."""
    t = _text(path)
    if t is None:
        return False
    return all(not l.strip() or l.lstrip().startswith("#") for l in t.splitlines()) and HEADER in t


def remove(path):
    fence.check_path(path)
    os.remove(path)


def merge_dxvk(value, ours):
    """DXVK_CONFIG text 'a=b;c=d' with OURS {option: value} set, other options kept in order."""
    items = []
    seen = set()
    for part in (value or "").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = (s.strip() for s in part.split("=", 1))
        if k in ours:
            v = ours[k]
            seen.add(k)
        items.append((k, v))
    items += [(k, v) for k, v in ours.items() if k not in seen]
    return ";".join("%s=%s" % kv for kv in items)
