"""Small but valid setup files and programs for the tests (never a real setup): PE32 / PE32+
files with a resource section (version info, an icon group with a PNG and a 16x16 bitmap image),
setup marks in the appended data, and MSI packages (compound files with summary information).

The appended data can carry a test payload (`PAYLOAD_MARK` + JSON) that the stand-in compatibility
tool acts out (which files the "setup" creates)."""
import json
import struct
import zlib

PAYLOAD_MARK = b"NFUA-TEST-PAYLOAD:"


def _pad4(b):
    return b + b"\0" * (-len(b) % 4)


def _align(n, a):
    return (n + a - 1) // a * a


# ----------------------------------------------------------------------------- version info
def _node(key, value=b"", vtype=1, kids=(), vlen=None):
    k = key.encode("utf-16-le") + b"\0\0"
    head_len = 6 + len(k)
    body = _pad4(b"\0" * 6 + k)[6:]                 # key + pad (offset counted from node start)
    v = _pad4(value) if kids else value
    kid_bytes = b"".join(_pad4(c) for c in kids)
    total = 6 + len(body) + len(v) + kid_bytes.__len__()
    if vlen is None:
        vlen = len(value) // 2 if vtype == 1 else len(value)
    _ = head_len
    return struct.pack("<HHH", total, vlen, vtype) + body + v + kid_bytes


def version_resource(strings, fixed=(1, 2, 3, 4), type0=False):
    """VS_VERSIONINFO with the given strings; type0 = written like some setup tools (type 0 and
    the length in bytes)."""
    ms = (fixed[0] << 16) | fixed[1]
    ls = (fixed[2] << 16) | fixed[3]
    ffi = struct.pack("<13I", 0xFEEF04BD, 0x10000, ms, ls, ms, ls, 0x3F, 0, 4, 1, 0, 0, 0)
    strs = []
    for k, v in strings.items():
        val = v.encode("utf-16-le") + b"\0\0"
        strs.append(_node(k, val, 0 if type0 else 1, vlen=len(val) if type0 else None))
    table = _node("040904b0", b"", 1, strs)
    sfi = _node("StringFileInfo", b"", 1, [table])
    var = _node("VarFileInfo", b"", 1, [_node("Translation", struct.pack("<HH", 0x409, 0x4B0), 0)])
    return _node("VS_VERSION_INFO", ffi, 0, [sfi, var], vlen=len(ffi))


# ------------------------------------------------------------------------------------ icons
def png(w, h, rgba=(200, 30, 30, 255)):
    raw = b"".join(b"\0" + bytes(rgba) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def dib(w, h, bgra=(30, 30, 200, 255)):
    hdr = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    mask = b"\0" * (_align(w, 32) // 8 * h)
    return hdr + bytes(bgra) * (w * h) + mask


def icon_group(images):
    """images: [(width, height, bits, data, id)] -> RT_GROUP_ICON bytes."""
    out = struct.pack("<HHH", 0, 1, len(images))
    for w, h, bits, data, rid in images:
        out += struct.pack("<BBBBHHIH", w % 256, h % 256, 0, 0, 1, bits, len(data), rid)
    return out


# -------------------------------------------------------------------------------- resources
def rsrc(tree, base_rva):
    """tree {type: {name: bytes}} (int ids, or str names) -> resource section bytes."""
    types = sorted(tree, key=lambda k: (isinstance(k, int), k if isinstance(k, int) else 0, str(k)))
    off = 16 + 8 * len(types)
    type_dir = {}
    for t in types:
        type_dir[t] = off
        off += 16 + 8 * len(tree[t])
    name_dir = {}
    for t in types:
        for n in tree[t]:
            name_dir[(t, n)] = off
            off += 16 + 8
    entry = {}
    for t in types:
        for n in tree[t]:
            entry[(t, n)] = off
            off += 16
    strings = {}
    for t in types:
        for n in list(tree[t]) + [t]:
            if isinstance(n, str) and n not in strings:
                strings[n] = off
                off += _align(2 + 2 * len(n), 4)
    data_off = {}
    for t in types:
        for n in tree[t]:
            off = _align(off, 8)
            data_off[(t, n)] = off
            off += len(tree[t][n])
    blob = bytearray(off)

    def dir_at(o, items):
        named = [i for i in items if isinstance(i[0], str)]
        ids = [i for i in items if not isinstance(i[0], str)]
        struct.pack_into("<IIHHHH", blob, o, 0, 0, 4, 0, len(named), len(ids))
        for k, (name, target, is_dir) in enumerate(named + ids):
            nv = (0x80000000 | strings[name]) if isinstance(name, str) else name
            struct.pack_into("<II", blob, o + 16 + 8 * k, nv, (0x80000000 | target) if is_dir else target)

    dir_at(0, [(t, type_dir[t], True) for t in types])
    for t in types:
        dir_at(type_dir[t], [(n, name_dir[(t, n)], True) for n in tree[t]])
        for n in tree[t]:
            dir_at(name_dir[(t, n)], [(0x409, entry[(t, n)], False)])
            struct.pack_into("<IIII", blob, entry[(t, n)], base_rva + data_off[(t, n)], len(tree[t][n]), 0, 0)
            blob[data_off[(t, n)]:data_off[(t, n)] + len(tree[t][n])] = tree[t][n]
    for s, o in strings.items():
        struct.pack_into("<H", blob, o, len(s))
        blob[o + 2:o + 2 + 2 * len(s)] = s.encode("utf-16-le")
    return bytes(blob)


# ------------------------------------------------------------------------------------- PE
def pe(bits=32, version=None, icon=True, overlay=b"", sections=(".text",), console=False, type0=False,
       rcdata=None, extra_text=b""):
    """A PE file: bits 32 / 64, version dict (strings) or None, icon True/False, appended data."""
    tree = {}
    if version is not None:
        tree[16] = {1: version_resource(version, type0=type0)}
    if icon:
        p = png(64, 64)
        d = dib(16, 16)
        tree[3] = {1: p, 2: d}
        tree[14] = {"MAINICON": icon_group([(64, 64, 32, p, 1), (16, 16, 32, d, 2)])}
    if rcdata:
        tree[10] = rcdata
    names = list(sections) + [".rsrc"]
    nsec = len(names)
    opt_size = 224 if bits == 32 else 240
    hdr_end = 0x40 + 24 + opt_size + 40 * nsec
    raw = _align(hdr_end, 0x200)
    va = 0x1000
    secs = []
    body = b""
    for n in names[:-1]:
        data = (b"\xc3" + extra_text).ljust(0x200, b"\0")
        secs.append((n, va, len(data), raw + len(body), data))
        body += data
        va += 0x1000
    rs = rsrc(tree, va) if tree else b"\0" * 16
    rs = rs.ljust(_align(len(rs), 0x200), b"\0")
    secs.append((".rsrc", va, len(rs), raw + len(body), rs))
    body += rs
    dos = bytearray(0x40)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)
    coff = b"PE\0\0" + struct.pack("<HHIIIHH", 0x14C if bits == 32 else 0x8664, nsec, 0, 0, 0, opt_size,
                                   0x0102 if bits == 32 else 0x0022)
    opt = bytearray(opt_size)
    struct.pack_into("<H", opt, 0, 0x10B if bits == 32 else 0x20B)
    struct.pack_into("<H", opt, 68, 3 if console else 2)
    dd = 96 if bits == 32 else 112
    struct.pack_into("<I", opt, dd - 4, 16)
    if tree:
        struct.pack_into("<II", opt, dd + 16, secs[-1][1], len(rsrc(tree, secs[-1][1])))
    table = b""
    for n, sva, size, ptr, _d in secs:
        table += n.encode().ljust(8, b"\0")[:8] + struct.pack("<IIIIIIHHI", size, sva, size, ptr, 0, 0, 0, 0,
                                                              0x40000040)
    head = (bytes(dos) + coff + bytes(opt) + table).ljust(raw, b"\0")
    return head + body + overlay


def payload(files):
    """Appended test payload: {relative path: text} the stand-in "setup" writes into its folder."""
    return PAYLOAD_MARK + json.dumps(files).encode() + b"\n"


INNO_OVERLAY = b"Inno Setup Setup Data (6.2.2)\0" + b"\0" * 64
NSIS_OVERLAY = struct.pack("<I", 0) + b"\xef\xbe\xad\xdeNullsoftInst" + b"\0" * 64
SFX7Z_OVERLAY = b"7z\xbc\xaf\x27\x1c" + b"\0" * 64


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return path


# -------------------------------------------------------------------------------------- MSI
def _property_set(props, codepage=65001):
    """{pid: str} -> SummaryInformation stream bytes."""
    items = [(1, struct.pack("<HHH", 2, 0, codepage) + b"\0\0")]
    for pid, text in props.items():
        b = text.encode("utf-8" if codepage == 65001 else "latin-1") + b"\0"
        items.append((pid, _pad4(struct.pack("<HHI", 30, 0, len(b)) + b)))
    count = len(items)
    off = 8 + 8 * count
    pairs, values = b"", b""
    for pid, val in items:
        pairs += struct.pack("<II", pid, off + len(values))
        values += val
    section = struct.pack("<II", 8 + len(pairs) + len(values), count) + pairs + values
    fmtid = bytes.fromhex("e0859ff2f94f6810ab9108002b27b3d9")
    head = struct.pack("<HHI", 0xFFFE, 0, 0x20006) + b"\0" * 16 + struct.pack("<I", 1) + fmtid + struct.pack("<I", 48)
    return head + section


def msi(props, big=False):
    """A compound file holding \\x05SummaryInformation (in the mini stream, or in normal sectors
    when big=True) with the given properties (3 = subject/product, 4 = author/maker)."""
    ssz, mssz = 512, 64
    stream = _property_set(props)
    if big:
        stream = stream.ljust(4096 + 100, b"\0")
    FREE, END, FATSECT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD
    fat = [FATSECT, END]                         # 0 = FAT, 1 = directory
    sectors = [None, None]
    minifat_start, mini_start = END, END
    if not big:
        nmini = _align(len(stream), mssz) // mssz
        minifat = list(range(1, nmini)) + [END]
        minifat_start = len(fat)
        fat.append(END)
        sectors.append(b"".join(struct.pack("<I", x) for x in minifat).ljust(ssz, b"\xff"))
        ministream = stream.ljust(nmini * mssz, b"\0")
        nsec = _align(len(ministream), ssz) // ssz
        mini_start = len(fat)
        for i in range(nsec):
            fat.append(len(fat) + 1 if i < nsec - 1 else END)
            sectors.append(ministream[i * ssz:(i + 1) * ssz].ljust(ssz, b"\0"))
        root_start, root_size, s_start = mini_start, len(ministream), 0
    else:
        nsec = _align(len(stream), ssz) // ssz
        s_start = len(fat)
        for i in range(nsec):
            fat.append(len(fat) + 1 if i < nsec - 1 else END)
            sectors.append(stream[i * ssz:(i + 1) * ssz].ljust(ssz, b"\0"))
        root_start, root_size = END, 0

    def entry(name, typ, start, size, child=FREE):
        n = name.encode("utf-16-le") + b"\0\0"
        e = bytearray(128)
        e[:len(n)] = n
        struct.pack_into("<HBB", e, 0x40, len(n), typ, 1)
        struct.pack_into("<III", e, 0x44, FREE, FREE, child)
        struct.pack_into("<IQ", e, 0x74, start, size)
        return bytes(e)
    dirs = entry("Root Entry", 5, root_start, root_size, child=1) + \
        entry("\x05SummaryInformation", 2, s_start, len(stream)) + b"\0" * 256
    sectors[1] = dirs
    fat += [FREE] * (ssz // 4 - len(fat))
    sectors[0] = b"".join(struct.pack("<I", x) for x in fat[:ssz // 4])
    hdr = bytearray(512)
    hdr[:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHH", hdr, 0x18, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<IIIIIIIII", hdr, 0x2C, 1, 1, 0, 4096, minifat_start, 0 if big else 1, END, 0, 0)
    struct.pack_into("<I", hdr, 0x4C, 0)
    for i in range(1, 109):
        struct.pack_into("<I", hdr, 0x4C + 4 * i, FREE)
    return bytes(hdr) + b"".join(sectors)
