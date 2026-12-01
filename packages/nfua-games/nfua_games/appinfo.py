"""Steam's app cache `appcache/appinfo.vdf`, read only: name, type, operating systems and picture
paths of the apps Steam knows on this PC (owned games among them). Formats 27, 28 and 29 (29 keeps
the key names in a string table at the end of the file).

    apps = appinfo.load(path)          # {appid: {"name", "type", "oslist", "assets": {...}}}

Only those few fields are kept; the parse is cached per file (size, mtime).
"""
import os
import struct

MAGIC = {0x07564427: 27, 0x07564428: 28, 0x07564429: 29}
MAX_BYTES = 256 * 1024 * 1024
_cache = {}


def _kv(data, pos, strings, depth=0):
    """Binary KeyValues at POS -> (dict, end). Keys by index into STRINGS (v29) or inline."""
    if depth > 40:
        raise ValueError("too deep")
    out = {}
    n = len(data)
    while pos < n:
        t = data[pos]
        pos += 1
        if t in (8, 11):
            return out, pos
        if strings is not None:
            k, = struct.unpack_from("<I", data, pos)
            pos += 4
            key = strings[k] if k < len(strings) else str(k)
        else:
            e = data.index(b"\0", pos)
            key = data[pos:e].decode("utf-8", "replace")
            pos = e + 1
        if t == 0:
            out[key], pos = _kv(data, pos, strings, depth + 1)
        elif t == 1:
            e = data.index(b"\0", pos)
            out[key] = data[pos:e].decode("utf-8", "replace")
            pos = e + 1
        elif t in (2, 4, 6):
            out[key], = struct.unpack_from("<i", data, pos)
            pos += 4
        elif t == 3:
            out[key], = struct.unpack_from("<f", data, pos)
            pos += 4
        elif t == 7:
            out[key], = struct.unpack_from("<Q", data, pos)
            pos += 8
        else:
            raise ValueError("type %d" % t)
    return out, pos


def _small(app):
    """The fields the Game Library uses."""
    common = ((app.get("appinfo") or {}).get("common") or {}) if isinstance(app, dict) else {}
    full = common.get("library_assets_full") or {}
    assets = {}
    for kind, name in (("portrait", "library_capsule"), ("hero", "library_hero"), ("header", "library_header"),
                       ("logo", "library_logo")):
        ent = full.get(name) or {}
        img = (ent.get("image2x") or {}).get("english") or (ent.get("image") or {}).get("english")
        if img:
            assets[kind] = img
    exes = []
    launches = (((app.get("appinfo") or {}).get("config") or {}).get("launch") or {}) if isinstance(app, dict) else {}
    for _k, ent in sorted(launches.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 99):
        if not isinstance(ent, dict) or not ent.get("executable"):
            continue
        osl = str(((ent.get("config") or {}).get("oslist")) or "")
        if osl and "windows" not in osl:
            continue
        exe = str(ent["executable"])
        if exe.lower().endswith(".exe") and exe not in exes:
            exes.append(exe)
    return {"name": str(common.get("name") or ""), "type": str(common.get("type") or "").lower(),
            "oslist": str(common.get("oslist") or ""), "assets": assets, "exes": exes}


def parse(data):
    if len(data) < 8:
        return {}
    magic, _universe = struct.unpack_from("<II", data, 0)
    ver = MAGIC.get(magic)
    if ver is None:
        return {}
    strings = None
    pos = 8
    end = len(data)
    if ver >= 29:
        off, = struct.unpack_from("<q", data, 8)
        pos = 16
        if not (16 <= off < len(data)):
            return {}
        count, = struct.unpack_from("<I", data, off)
        strings = []
        p = off + 4
        for _ in range(count):
            e = data.index(b"\0", p)
            strings.append(data[p:e].decode("utf-8", "replace"))
            p = e + 1
        end = off
    head = 4 + 4 + 8 + 20 + 4 + (20 if ver >= 28 else 0)       # after appid + size
    out = {}
    while pos + 8 <= end:
        appid, size = struct.unpack_from("<II", data, pos)
        if appid == 0:
            break
        body = pos + 8
        try:
            app, _p = _kv(data, body + head, strings)
            out[str(appid)] = _small(app)
        except (ValueError, struct.error, IndexError):
            pass                                  # one broken entry never hides the others
        pos = body + size
    return out


def load(path):
    """{appid: {...}} of the file, {} when it is missing or not one."""
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_size, st.st_mtime_ns)
    if _cache.get("key") == key:
        return _cache["apps"]
    if st.st_size > MAX_BYTES:
        return {}
    try:
        with open(path, "rb") as f:
            apps = parse(f.read())
    except (OSError, ValueError, struct.error, IndexError):
        apps = {}
    _cache.update(key=key, apps=apps)
    return apps


# ---- writing (tests only: stand-in caches) -----------------------------------------------------
def _dump_kv(d, strings, index, v29):
    out = bytearray()
    for k, v in d.items():
        if v29:
            if k not in index:
                index[k] = len(strings)
                strings.append(k)
            kb = struct.pack("<I", index[k])
        else:
            kb = str(k).encode() + b"\0"
        if isinstance(v, dict):
            out += bytes([0]) + kb + _dump_kv(v, strings, index, v29)
        elif isinstance(v, int):
            out += bytes([2]) + kb + struct.pack("<i", v)
        else:
            out += bytes([1]) + kb + str(v).encode() + b"\0"
    out += bytes([8])
    return bytes(out)


def dumps(apps, version=29):
    """A stand-in appinfo.vdf for {appid: appinfo dict} (tests)."""
    v29 = version >= 29
    strings, index = [], {}
    body = bytearray()
    for appid, info in apps.items():
        kv = _dump_kv({"appinfo": info}, strings, index, v29)
        rest = struct.pack("<IIQ", 2, 1700000000, 0) + b"\0" * 20 + struct.pack("<I", 1) + \
            (b"\0" * 20 if version >= 28 else b"") + kv
        body += struct.pack("<II", int(appid), len(rest)) + rest
    body += struct.pack("<I", 0)
    magic = {27: 0x07564427, 28: 0x07564428, 29: 0x07564429}[version]
    if v29:
        off = 16 + len(body)
        table = struct.pack("<I", len(strings)) + b"".join(s.encode() + b"\0" for s in strings)
        return struct.pack("<IIq", magic, 1, off) + bytes(body) + table
    return struct.pack("<II", magic, 1) + bytes(body)
