"""Steam's KeyValues files, read only: the text form (libraryfolders.vdf, appmanifest_*.acf,
localconfig.vdf, config.vdf, loginusers.vdf, compatibilitytool.vdf) and the binary form of
shortcuts.vdf (the user's non-Steam games). Nothing here writes a file.

Keys keep their case; Steam itself is not consistent ("apps" / "Apps", "LaunchOptions" /
"launchoptions"), so readers look keys up with `get()`, which ignores case.
"""
import re
import struct

MAX_BYTES = 64 * 1024 * 1024          # a KeyValues file larger than this is not read

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*|\[[^\]\n]*\]|([^\s"{}\[\]]+)')
_ESC = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def _unescape(s):
    if "\\" not in s:
        return s
    return re.sub(r"\\(.)", lambda m: _ESC.get(m.group(1), m.group(1)), s)


def loads(text):
    """Parse the text form into nested dicts. Broken files give what could be read (an unclosed
    block is closed at the end); a later duplicate key wins, as in Steam."""
    root = {}
    stack = [root]
    key = None
    for m in _TOKEN.finditer(text):
        quoted, brace, bare = m.group(1), m.group(2), m.group(3)
        if brace == "{":
            d = {}
            if key is not None:
                stack[-1][key] = d
            stack.append(d)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        elif quoted is not None or bare is not None:
            s = _unescape(quoted) if quoted is not None else bare
            if key is None:
                key = s
            else:
                stack[-1][key] = s
                key = None
    return root


def load(path):
    """The parsed file, or {} when it is missing, unreadable or too big."""
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except OSError:
        return {}
    if len(data) > MAX_BYTES:
        return {}
    return loads(data.decode("utf-8", "replace"))


def get(d, *path, default=None):
    """d[path[0]][path[1]]... with keys compared without case; default when a step is missing."""
    cur = d
    for key in path:
        if not isinstance(cur, dict):
            return default
        if key in cur:
            cur = cur[key]
            continue
        low = str(key).lower()
        for k, v in cur.items():
            if k.lower() == low:
                cur = v
                break
        else:
            return default
    return cur


# ---- binary form (shortcuts.vdf) -------------------------------------------------------------

_MAP, _STR, _INT, _FLOAT, _PTR, _WSTR, _COLOR, _U64, _END, _END2 = 0, 1, 2, 3, 4, 5, 6, 7, 8, 11


def loads_binary(data):
    """Parse the binary form into nested dicts ({} for anything that is not one)."""
    pos = [0]
    n = len(data)

    def cstr():
        end = data.find(b"\0", pos[0])
        if end < 0:
            raise ValueError("unterminated string")
        s = data[pos[0]:end].decode("utf-8", "replace")
        pos[0] = end + 1
        return s

    def block(depth):
        if depth > 32:
            raise ValueError("too deep")
        out = {}
        while pos[0] < n:
            t = data[pos[0]]
            pos[0] += 1
            if t in (_END, _END2):
                return out
            key = cstr()
            if t == _MAP:
                out[key] = block(depth + 1)
            elif t == _STR:
                out[key] = cstr()
            elif t in (_INT, _PTR, _COLOR):
                out[key] = struct.unpack_from("<i" if t == _INT else "<I", data, pos[0])[0]
                pos[0] += 4
            elif t == _FLOAT:
                out[key] = struct.unpack_from("<f", data, pos[0])[0]
                pos[0] += 4
            elif t == _U64:
                out[key] = struct.unpack_from("<Q", data, pos[0])[0]
                pos[0] += 8
            else:
                raise ValueError("unknown type %d" % t)
        return out

    try:
        return block(0)
    except (ValueError, struct.error, IndexError):
        return {}


def load_binary(path):
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except OSError:
        return {}
    if len(data) > MAX_BYTES:
        return {}
    return loads_binary(data)


def dumps_binary(d):
    """The binary form of nested dicts (strings and ints only). Used by the tests to build
    stand-in shortcuts.vdf files; the program itself never writes Steam's files."""
    out = bytearray()
    for k, v in d.items():
        kb = str(k).encode("utf-8") + b"\0"
        if isinstance(v, dict):
            out += bytes([_MAP]) + kb + dumps_binary(v)
        elif isinstance(v, int):
            out += bytes([_INT]) + kb + struct.pack("<I", v & 0xFFFFFFFF)
        else:
            out += bytes([_STR]) + kb + str(v).encode("utf-8") + b"\0"
    out += bytes([_END])
    return bytes(out)
