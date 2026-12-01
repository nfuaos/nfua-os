"""Tiny line-preserving editor for INI-style files (desktop entries and the like).
Only the one key that is changed is touched; every other byte stays as it was.

Group paths are tuples: ("Desktop Entry",) or ("Containments", "2", "Applets", "7", "General")
which is written as [Containments][2][Applets][7][General]."""


def header(path):
    return "[" + "][".join(path) + "]"


def _split_header(line):
    s = line.strip()
    if not (s.startswith("[") and s.endswith("]")):
        return None
    return tuple(s[1:-1].split("]["))


def groups(text):
    """{group path: {key: value}} (first value wins, like KConfig reads the last one; we keep last)."""
    out = {}
    cur = None
    for line in text.splitlines():
        h = _split_header(line)
        if h is not None:
            cur = out.setdefault(h, {})
            continue
        if cur is None or not line.strip() or line.lstrip().startswith("#"):
            continue
        k, sep, v = line.partition("=")
        if sep:
            cur[k.strip()] = v
    return out


def get(text, path, key, default=None):
    return groups(text).get(tuple(path), {}).get(key, default)


def set_key(text, path, key, value):
    """Return text with ``key`` in group ``path`` set to ``value`` (None = remove the key).
    Adds the group at the end when missing.  Keeps the file's other lines byte for byte."""
    path = tuple(path)
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    start = end = None
    for i, line in enumerate(lines):
        h = _split_header(line)
        if h is None:
            continue
        if start is not None and end is None:
            end = i
        if h == path and start is None:
            start = i
    if start is None:
        if value is None:
            return "".join(lines)
        if lines and lines[-1].strip():
            lines.append("\n")
        lines.append(header(path) + "\n")
        lines.append(f"{key}={value}\n")
        return "".join(lines)
    if end is None:
        end = len(lines)
    found = None
    for i in range(start + 1, end):
        k, sep, _ = lines[i].partition("=")
        if sep and k.strip() == key:
            found = i                       # last one wins, like KConfig
    if found is not None:
        if value is None:
            del lines[found]
        else:
            lines[found] = f"{key}={value}\n"
        return "".join(lines)
    if value is None:
        return "".join(lines)
    # insert after the group's last non-blank line
    ins = end
    while ins - 1 > start and not lines[ins - 1].strip():
        ins -= 1
    lines.insert(ins, f"{key}={value}\n")
    return "".join(lines)


def find_group_with(text, key, value):
    """Group paths whose ``key`` equals ``value`` (e.g. Type=Application)."""
    return [g for g, kv in groups(text).items() if kv.get(key) == value]
