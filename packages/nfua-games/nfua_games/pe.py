"""Facts from a program or setup file without running it (standard library only, read only).

PE files (.exe): 32- / 64-bit, the version info strings (product, company, version, description),
the icons (group icon -> one .ico, or the PNG stored inside it) and what kind of setup it is:
Inno Setup (GOG's setups are Inno with GOG's version info), Nullsoft (NSIS), InstallShield,
WiX bundles, self-extracting archives, or a plain program. MSI packages (.msi): the product name
and maker from their summary information (a small reader of the compound file format).

Only the header, the resource section and the first part of the data appended after the last
section are read: setup files can be gigabytes.
"""
import os
import re
import struct

I386, AMD64, ARM64 = 0x14C, 0x8664, 0xAA64
RT_ICON, RT_GROUP_ICON, RT_VERSION, RT_RCDATA = 3, 14, 16, 10
HEAD_SCAN = 4 * 1024 * 1024          # bytes of the file searched for setup marks
TAIL_SCAN = 256 * 1024               # bytes of the appended data searched
MAX_RES = 16 * 1024 * 1024           # one resource larger than this is not read
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

KINDS = {
    "inno": "Inno Setup",
    "gog": "GOG setup (Inno Setup)",
    "nsis": "Nullsoft setup",
    "installshield": "InstallShield setup",
    "wix": "WiX setup bundle",
    "msi": "MSI package",
    "sfx": "self-extracting archive",
    "setup": "setup (unknown kind)",
    "program": "program",
}

INNO_MARKS = (b"Inno Setup Setup Data (", b"InnoSetupLdrWindow", b"Inno Setup Messages (", b"rDlPtS")
NSIS_MARKS = (b"\xef\xbe\xad\xdeNullsoftInst", b"NullsoftInst", b"Nullsoft Install System")
ISHIELD_MARKS = (b"InstallShield", b"ISSetupStream", b"_ISDEL")
WIX_MARKS = (b".wixburn", b"WixBundle", b"WixStdBA")
SFX_MARKS = (b"7z\xbc\xaf\x27\x1c", b"7-Zip SFX", b"WinRAR SFX", b"Rar!\x1a\x07", b"PK\x03\x04")
SETUP_NAME = re.compile(r"(^|[\W_])(setup|install(er)?|unpack)([\W_]|$)", re.I)


class NotPE(ValueError):
    pass


# ------------------------------------------------------------------------------------ PE file
class PE:
    """A parsed PE header: machine, sections, resource tree (read lazily from the open file)."""

    def __init__(self, path):
        self.path = path
        self.size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(4096)
            if len(head) < 64 or head[:2] != b"MZ":
                raise NotPE("no MZ header")
            off, = struct.unpack_from("<I", head, 0x3C)
            if off <= 0 or off > min(self.size, 64 * 1024 * 1024) - 24:
                raise NotPE("bad PE offset")
            f.seek(off)
            coff = f.read(24)
            if len(coff) < 24 or coff[:4] != b"PE\0\0":
                raise NotPE("no PE signature")
            self.machine, nsec, _ts, _sym, _nsym, opt_size, self.characteristics = \
                struct.unpack_from("<HHIIIHH", coff, 4)
            opt = f.read(opt_size)
            secs = f.read(40 * min(nsec, 96))
        if len(opt) < 2:
            raise NotPE("no optional header")
        magic, = struct.unpack_from("<H", opt, 0)
        if magic == 0x10B:
            self.bits, dd_off = 32, 96
        elif magic == 0x20B:
            self.bits, dd_off = 64, 112
        else:
            raise NotPE("unknown optional header")
        self.subsystem = struct.unpack_from("<H", opt, 68)[0] if len(opt) >= 70 else 0
        ndd = struct.unpack_from("<I", opt, dd_off - 4)[0] if len(opt) >= dd_off else 0
        self.dirs = []
        for i in range(min(ndd, 16)):
            o = dd_off + 8 * i
            if o + 8 <= len(opt):
                self.dirs.append(struct.unpack_from("<II", opt, o))
        self.sections = []
        for i in range(len(secs) // 40):
            name = secs[i * 40:i * 40 + 8].rstrip(b"\0").decode("latin-1")
            vsize, va, rsize, rptr = struct.unpack_from("<IIII", secs, i * 40 + 8)
            self.sections.append({"name": name, "va": va, "vsize": vsize, "rsize": rsize, "rptr": rptr})
        ends = [s["rptr"] + s["rsize"] for s in self.sections if s["rsize"]]
        self.overlay = min(max(ends), self.size) if ends else self.size
        self._res = None

    @property
    def arch(self):
        return {I386: "32-bit", AMD64: "64-bit", ARM64: "ARM64"}.get(self.machine)

    def offset(self, rva):
        for s in self.sections:
            if s["va"] <= rva < s["va"] + max(s["vsize"], s["rsize"]):
                o = rva - s["va"]
                return s["rptr"] + o if o < s["rsize"] else None
        return None

    def read(self, off, n):
        if off is None or off < 0 or n <= 0 or off >= self.size:
            return b""
        with open(self.path, "rb") as f:
            f.seek(off)
            return f.read(min(n, self.size - off))

    # resources ------------------------------------------------------------------------------
    def resources(self):
        """{type: {name: [(lang, rva, size), ...]}}: type / name are ints or strings."""
        if self._res is not None:
            return self._res
        self._res = {}
        if len(self.dirs) <= 2 or not self.dirs[2][0]:
            return self._res
        rva, size = self.dirs[2]
        base = self.offset(rva)
        if base is None:
            return self._res
        blob = self.read(base, min(size or MAX_RES, MAX_RES))
        if not blob:
            return self._res

        def entries(o):
            if o + 16 > len(blob):
                return []
            n_named, n_id = struct.unpack_from("<HH", blob, o + 12)
            out = []
            for i in range(min(n_named + n_id, 4096)):
                e = o + 16 + 8 * i
                if e + 8 > len(blob):
                    break
                name, data = struct.unpack_from("<II", blob, e)
                if name & 0x80000000:
                    so = name & 0x7FFFFFFF
                    if so + 2 <= len(blob):
                        ln, = struct.unpack_from("<H", blob, so)
                        name = blob[so + 2:so + 2 + 2 * ln].decode("utf-16-le", "replace")
                    else:
                        name = "?"
                out.append((name, data))
            return out

        for tname, tdata in entries(0):
            if not tdata & 0x80000000:
                continue
            per = self._res.setdefault(tname, {})
            for rname, rdata in entries(tdata & 0x7FFFFFFF):
                leaves = []
                langs = entries(rdata & 0x7FFFFFFF) if rdata & 0x80000000 else [(0, rdata)]
                for lang, ldata in langs:
                    lo = ldata & 0x7FFFFFFF
                    if ldata & 0x80000000 or lo + 16 > len(blob):
                        continue
                    drva, dsize = struct.unpack_from("<II", blob, lo)
                    leaves.append((lang, drva, dsize))
                if leaves:
                    per[rname] = leaves
        return self._res

    def resource(self, rtype, name=None):
        """The bytes of one resource (the first language; the first name when name is None)."""
        per = self.resources().get(rtype) or {}
        if name is None:
            if not per:
                return b""
            name = sorted(per, key=lambda k: (isinstance(k, str), k))[0]
        leaves = per.get(name)
        if not leaves:
            return b""
        _lang, rva, size = leaves[0]
        if size > MAX_RES:
            return b""
        return self.read(self.offset(rva), size)


# ------------------------------------------------------------------------------ version info
def _version_tree(blob, o=0, end=None):
    """One VS_VERSIONINFO-style node: (key, value bytes, value type, children); next offset."""
    end = len(blob) if end is None else end
    if o + 6 > end:
        return None, end
    length, vlen, vtype = struct.unpack_from("<HHH", blob, o)
    if length < 6:
        return None, end
    stop = min(o + length, end)
    k = o + 6
    key_end = k
    while key_end + 1 < stop and blob[key_end:key_end + 2] != b"\0\0":
        key_end += 2
    key = blob[k:key_end].decode("utf-16-le", "replace")
    p = (key_end + 2 + 3) & ~3
    vbytes = vlen * 2 if vtype == 1 else vlen
    value = blob[p:min(p + vbytes, stop)]
    c = (p + vbytes + 3) & ~3
    kids = []
    while c < stop:
        node, nxt = _version_tree(blob, c, stop)
        if node is None or nxt <= c:
            break
        kids.append(node)
        c = (nxt + 3) & ~3
    return (key, value, vtype, kids, blob[p:stop]), stop


def version_info(pe):
    """{"ProductName": ..., "CompanyName": ..., ..., "FileVersion": ..., "fixed": "1.2.3.4"} or {}."""
    blob = pe.resource(RT_VERSION)
    if not blob:
        return {}
    root, _ = _version_tree(blob)
    if not root or root[0] != "VS_VERSION_INFO":
        return {}
    out = {}
    fixed = root[1]
    if len(fixed) >= 52 and struct.unpack_from("<I", fixed, 0)[0] == 0xFEEF04BD:
        ms, ls = struct.unpack_from("<II", fixed, 8)
        out["fixed"] = "%d.%d.%d.%d" % (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
    for kid in root[3]:
        if kid[0] != "StringFileInfo":
            continue
        for table in kid[3]:
            for key, value, vtype, _k, rest in table[3]:
                # the length field counts characters or bytes depending on the tool that wrote
                # it (and some write type 0 for text): read the text up to the node's end
                wide = vtype == 1 or (len(rest) >= 2 and rest[1:2] == b"\0")
                text = rest.decode("utf-16-le", "replace") if wide else rest.decode("latin-1")
                text = text.split("\0", 1)[0].strip()
                if text and key not in out:
                    out[key] = text
    return out


# ------------------------------------------------------------------------------------- icons
def icons(pe):
    """[(width, height, bits, bytes)] of the first icon group, biggest first; bytes are either a
    PNG or a DIB (an .ico image without its header): see ico_file()."""
    per = pe.resources().get(RT_GROUP_ICON) or {}
    if not per:
        return []
    group = pe.resource(RT_GROUP_ICON)
    if len(group) < 6:
        return []
    _res, typ, count = struct.unpack_from("<HHH", group, 0)
    if typ != 1:
        return []
    out = []
    for i in range(min(count, 64)):
        o = 6 + 14 * i
        if o + 14 > len(group):
            break
        w, h, _colors, _r, _planes, bits, _size, nid = struct.unpack_from("<BBBBHHIH", group, o)
        data = pe.resource(RT_ICON, nid)
        if data:
            out.append((w or 256, h or 256, bits, data))
    out.sort(key=lambda x: (x[0] * x[1], x[2]), reverse=True)
    return out


def ico_file(images):
    """An .ico file from icons()' list (what an image reader opens)."""
    n = len(images)
    head = struct.pack("<HHH", 0, 1, n)
    entries, data, off = b"", b"", 6 + 16 * n
    for w, h, bits, blob in images:
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, bits, len(blob), off + len(data))
        data += blob
    return head + entries + data


def best_icon(pe):
    """("png", bytes) when the biggest image is a stored PNG, else ("ico", .ico bytes), or (None, b"")."""
    imgs = icons(pe)
    if not imgs:
        return None, b""
    if imgs[0][3][:8] == b"\x89PNG\r\n\x1a\n":
        return "png", imgs[0][3]
    return "ico", ico_file(imgs)


# ------------------------------------------------------------------------------- setup kind
def _scan(pe):
    head = pe.read(0, HEAD_SCAN)
    tail = pe.read(pe.overlay, TAIL_SCAN) if pe.overlay < pe.size else b""
    return head, tail


def setup_kind(pe, info=None, file_name=""):
    """One of KINDS for a PE file."""
    info = version_info(pe) if info is None else info
    head, tail = _scan(pe)
    text = " ".join(info.get(k, "") for k in ("Comments", "FileDescription", "ProductName", "CompanyName",
                                               "OriginalFilename", "InternalName"))
    inno = any(m in head or m in tail for m in INNO_MARKS) or "inno setup" in text.lower() or \
        any(r for r in (pe.resources().get(RT_RCDATA) or {}) if r == 11111)
    if inno:
        gog = "gog" in (info.get("CompanyName", "") + " " + info.get("LegalCopyright", "")).lower() \
            or re.match(r"setup_.*\(\d+\)", file_name or "", re.I) is not None
        return "gog" if gog else "inno"
    if any(m in tail or m in head for m in NSIS_MARKS) or "nullsoft" in text.lower():
        return "nsis"
    if any(s["name"] == ".wixburn" for s in pe.sections) or any(m in head for m in WIX_MARKS):
        return "wix"
    if any(m in head or m in tail for m in ISHIELD_MARKS) or "installshield" in text.lower():
        return "installshield"
    if tail and any(tail.startswith(m) or m in tail[:4096] for m in SFX_MARKS):
        return "sfx"
    words = " ".join((file_name, info.get("FileDescription", ""), info.get("InternalName", ""),
                      info.get("OriginalFilename", "")))
    if SETUP_NAME.search(words):
        return "setup"
    return "program"


# --------------------------------------------------------------------------------- MSI files
def _cfb_streams(path, wanted, limit=1024 * 1024):
    """{name: bytes} of the named streams of a compound file (the format of .msi), read only."""
    with open(path, "rb") as f:
        hdr = f.read(512)
        if hdr[:8] != OLE_MAGIC:
            raise NotPE("not a compound file")
        ssz = 1 << struct.unpack_from("<H", hdr, 0x1E)[0]
        mssz = 1 << struct.unpack_from("<H", hdr, 0x20)[0]
        if ssz not in (512, 4096) or mssz > ssz:
            raise NotPE("bad sector size")
        nfat, dir_start = struct.unpack_from("<II", hdr, 0x2C)
        cutoff, minifat_start, nminifat, difat_start, ndifat = struct.unpack_from("<IIIII", hdr, 0x38)
        size = os.path.getsize(path)

        def sector(n):
            if n >= 0xFFFFFFFA or (n + 1) * ssz + ssz > size + ssz:
                return b""
            f.seek((n + 1) * ssz)
            return f.read(ssz)

        fat_secs = list(struct.unpack_from("<109I", hdr, 0x4C))[:min(nfat, 109)]
        d = difat_start
        for _ in range(min(ndifat, 4096)):
            if d >= 0xFFFFFFFA:
                break
            s = sector(d)
            vals = struct.unpack_from("<%dI" % (ssz // 4), s) if len(s) == ssz else ()
            fat_secs += [v for v in vals[:-1] if v < 0xFFFFFFFA][:max(0, nfat - len(fat_secs))]
            d = vals[-1] if vals else 0xFFFFFFFE
        fat = []
        for s in fat_secs[:4096]:
            blob = sector(s)
            fat += struct.unpack_from("<%dI" % (len(blob) // 4), blob)

        def chain(start, cap):
            out, n, seen = [], start, set()
            while n < 0xFFFFFFFA and n < len(fat) and n not in seen and len(out) * ssz < cap:
                seen.add(n)
                out.append(n)
                n = fat[n]
            return out

        dirs = b"".join(sector(n) for n in chain(dir_start, 4 * 1024 * 1024))
        entries = []
        for i in range(len(dirs) // 128):
            e = dirs[i * 128:(i + 1) * 128]
            nl, = struct.unpack_from("<H", e, 0x40)
            name = e[:max(0, min(nl, 64) - 2)].decode("utf-16-le", "replace")
            start, ssize = struct.unpack_from("<IQ", e, 0x74)
            entries.append((name, e[0x42], start, ssize))
        if not entries:
            return {}
        root = entries[0]
        mini = b""
        minifat = []
        if any(name in wanted and t == 2 and sz < cutoff for name, t, _s, sz in entries):
            mini = b"".join(sector(n) for n in chain(root[2], min(root[3], 64 * 1024 * 1024)))
            mf = b"".join(sector(n) for n in chain(minifat_start, 4 * 1024 * 1024))
            minifat = list(struct.unpack_from("<%dI" % (len(mf) // 4), mf))
        out = {}
        for name, typ, start, ssize in entries[1:]:
            if typ != 2 or name not in wanted or ssize > limit:
                continue
            if ssize < cutoff:
                parts, n, seen = [], start, set()
                while n < 0xFFFFFFFA and n < len(minifat) and n not in seen and len(parts) * mssz < ssize:
                    seen.add(n)
                    parts.append(mini[n * mssz:(n + 1) * mssz])
                    n = minifat[n]
                out[name] = b"".join(parts)[:ssize]
            else:
                out[name] = b"".join(sector(n) for n in chain(start, ssize))[:ssize]
        return out


SUMMARY = "\x05SummaryInformation"


def _property_set(blob):
    """{property id: value} of an OLE property set stream (strings and integers only)."""
    if len(blob) < 48:
        return {}
    nsets, = struct.unpack_from("<I", blob, 24)
    if nsets < 1:
        return {}
    off, = struct.unpack_from("<I", blob, 44)
    if off + 8 > len(blob):
        return {}
    _size, count = struct.unpack_from("<II", blob, off)
    props, codepage = {}, 1252
    pairs = []
    for i in range(min(count, 256)):
        p = off + 8 + 8 * i
        if p + 8 > len(blob):
            break
        pairs.append(struct.unpack_from("<II", blob, p))
    for pid, poff in pairs:
        o = off + poff
        if o + 4 > len(blob):
            continue
        vt, = struct.unpack_from("<H", blob, o)
        if vt == 2 and o + 6 <= len(blob):
            props[pid] = struct.unpack_from("<h", blob, o + 4)[0]
        elif vt == 3 and o + 8 <= len(blob):
            props[pid] = struct.unpack_from("<i", blob, o + 4)[0]
        elif vt == 30 and o + 8 <= len(blob):
            n, = struct.unpack_from("<I", blob, o + 4)
            props[pid] = blob[o + 8:o + 8 + n]
    if isinstance(props.get(1), int):
        codepage = props[1] & 0xFFFF
    enc = {65001: "utf-8", 1200: "utf-16-le"}.get(codepage, "cp%d" % codepage)
    for k, v in list(props.items()):
        if isinstance(v, bytes):
            try:
                props[k] = v.decode(enc, "replace").split("\0", 1)[0].strip()
            except LookupError:
                props[k] = v.decode("latin-1").split("\0", 1)[0].strip()
    return props


def msi_info(path):
    """{"ProductName", "CompanyName", "Comments"} from an MSI's summary information ({} if unreadable)."""
    try:
        streams = _cfb_streams(path, {SUMMARY})
    except (OSError, NotPE, struct.error):
        return {}
    props = _property_set(streams.get(SUMMARY, b""))
    out = {}
    for pid, key in ((3, "ProductName"), (4, "CompanyName"), (6, "Comments"), (2, "Title")):
        v = props.get(pid)
        if isinstance(v, str) and v:
            out[key] = v
    if "ProductName" not in out and out.get("Title"):
        out["ProductName"] = out["Title"]
    return out


# ------------------------------------------------------------------------------ one call
def inspect(path):
    """Everything the setup steps need from one file, as plain data (read only):
    {path, file, size, type: "pe" | "msi" | None, kind, kind_label, arch, info, icon: (format, size) }"""
    out = {"path": os.path.abspath(path), "file": os.path.basename(path), "size": 0, "type": None,
           "kind": None, "kind_label": "", "arch": None, "gui": None, "info": {}, "icon": None, "error": ""}
    try:
        out["size"] = os.path.getsize(path)
        with open(path, "rb") as f:
            magic = f.read(8)
    except OSError as e:
        out["error"] = e.strerror or str(e)
        return out
    if magic == OLE_MAGIC:
        out.update(type="msi", kind="msi", info=msi_info(path))
    elif magic[:2] == b"MZ":
        try:
            pe = PE(path)
        except (NotPE, OSError, struct.error) as e:
            out["error"] = "not a program file (%s)" % e
            return out
        info = version_info(pe)
        fmt, data = best_icon(pe)
        kind = setup_kind(pe, info, os.path.basename(path))
        if kind == "sfx" and re.search(r"7-zip|winrar|igor pavlov|win\.rar", " ".join(info.values()), re.I):
            info = {}                        # the archiver's own stub, not the packed program's facts
        out.update(type="pe", arch=pe.arch, info=info, gui=pe.subsystem == 2, kind=kind,
                   icon=(fmt, len(data)) if fmt else None)
    else:
        out["error"] = "not a program or setup file"
        return out
    out["kind_label"] = KINDS.get(out["kind"], "")
    return out


def icon_bytes(path):
    """(format, bytes) of a program's biggest icon, or (None, b"")."""
    try:
        return best_icon(PE(path))
    except (NotPE, OSError, struct.error):
        return None, b""
