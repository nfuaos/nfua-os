"""Picture metadata without Qt: EXIF / TIFF tags, orientation, and lossless rotation.

Rotating a JPEG or TIFF only rewrites its Orientation tag (the pixels stay untouched),
the way the classic picture viewers rotate without losing quality.  When the tag is missing
it is added by writing a new first IFD that refers to the same values as the old one,
so no offset inside the file moves (maker notes stay valid).
"""

import mmap
import os
import re
import shutil
import struct

ORIENT = 0x0112

# EXIF orientation -> 2x2 matrix taking stored (x, y) to displayed (x, y), y pointing down
_MATS = {1: (1, 0, 0, 1), 2: (-1, 0, 0, 1), 3: (-1, 0, 0, -1), 4: (1, 0, 0, -1),
         5: (0, 1, 1, 0), 6: (0, -1, 1, 0), 7: (0, -1, -1, 0), 8: (0, 1, -1, 0)}
_FROM_MAT = {v: k for k, v in _MATS.items()}
TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}


def turned(orientation, quarter_turns):
    """Orientation after turning the displayed picture clockwise `quarter_turns` times."""
    m = _MATS.get(orientation, _MATS[1])
    for _ in range(quarter_turns % 4):
        a, b, c, d = m
        m = (-c, -d, a, b)                  # R(90 cw) @ m, R = (0,-1,1,0)
    return _FROM_MAT[m]


def swaps_axes(orientation):
    return orientation in (5, 6, 7, 8)


# ---------------------------------------------------------------- TIFF structures
class Tiff:
    """A TIFF header + IFDs inside a byte buffer (a whole TIFF file or an EXIF block)."""

    def __init__(self, buf, base=0):
        self.buf, self.base = buf, base
        bo = bytes(buf[base:base + 2])
        if bo == b"II":
            self.e = "<"
        elif bo == b"MM":
            self.e = ">"
        else:
            raise ValueError("not a TIFF header")
        self.magic = self.u16(base + 2)
        self.ifd0_at = base + 4                       # where the IFD0 offset is stored
        self.ifd0 = self.u32(base + 4)

    def u16(self, pos):
        return struct.unpack_from(self.e + "H", self.buf, pos)[0]

    def u32(self, pos):
        return struct.unpack_from(self.e + "I", self.buf, pos)[0]

    def entries(self, off):
        """[(tag, type, count, entry_pos)] of the IFD at relative offset `off`, and the next offset."""
        pos = self.base + off
        if off <= 0 or pos + 2 > len(self.buf):
            return [], 0
        n = self.u16(pos)
        if n > 2000 or pos + 2 + n * 12 + 4 > len(self.buf):
            return [], 0
        out = []
        for i in range(n):
            p = pos + 2 + i * 12
            tag, typ, count = struct.unpack_from(self.e + "HHI", self.buf, p)
            out.append((tag, typ, count, p))
        return out, self.u32(pos + 2 + n * 12)

    def value_pos(self, typ, count, entry_pos):
        size = TYPE_SIZE.get(typ, 1) * count
        return (entry_pos + 8) if size <= 4 else self.base + self.u32(entry_pos + 8)

    def values(self, typ, count, entry_pos, limit=64):
        if typ not in TYPE_SIZE:
            return None
        pos = self.value_pos(typ, count, entry_pos)
        count = min(count, 4096 if typ in (1, 2, 7) else limit)
        if pos < 0 or pos + TYPE_SIZE[typ] * count > len(self.buf):
            return None
        if typ == 2:
            return bytes(self.buf[pos:pos + count]).split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        if typ in (1, 7):
            return bytes(self.buf[pos:pos + count])
        if typ in (5, 10):
            f = self.e + ("I" if typ == 5 else "i") * (2 * count)
            v = struct.unpack_from(f, self.buf, pos)
            return [(v[i], v[i + 1]) for i in range(0, len(v), 2)]
        f = {3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I"}[typ]
        return list(struct.unpack_from(self.e + f * count, self.buf, pos))

    def tags(self, off):
        """{tag: values} of one IFD."""
        out = {}
        ents, _ = self.entries(off)
        for tag, typ, count, p in ents:
            try:
                out[tag] = self.values(typ, count, p)
            except struct.error:
                pass
        return out


def _first(v, default=None):
    if isinstance(v, list) and v:
        return v[0]
    return default if v is None else v


# ---------------------------------------------------------------- JPEG segments
def jpeg_segments(data):
    """[(marker, start, length_incl_marker)] of the segments before the image data."""
    if data[:2] != b"\xff\xd8":
        return []
    out, pos = [], 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            break
        marker = data[pos + 1]
        if marker == 0xFF:                      # fill byte
            pos += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = struct.unpack_from(">H", data, pos + 2)[0]
        out.append((marker, pos, length + 2))
        if marker == 0xDA:                      # start of scan: image data follows
            break
        pos += length + 2
    return out


def jpeg_exif(data):
    """(segment_start, segment_length, Tiff) of the EXIF block, or None."""
    for marker, start, length in jpeg_segments(data):
        if marker == 0xE1 and data[start + 4:start + 10] == b"Exif\0\0":
            try:
                return start, length, Tiff(data, start + 10)
            except (ValueError, struct.error):
                return None
    return None


def read_head(path, size=262144):
    with open(path, "rb") as f:
        return f.read(size)


class _Mapped:
    """The whole file as a read-only buffer (pages are read only when touched)."""

    def __init__(self, path):
        self.f = open(path, "rb")
        try:
            self.mm = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
        except (ValueError, OSError):
            self.f.close()
            raise

    def __enter__(self):
        return self.mm

    def __exit__(self, *a):
        self.mm.close()
        self.f.close()


def exif_orientation(path):
    """EXIF orientation of a JPEG or TIFF file (1 when none)."""
    try:
        data = read_head(path)
        if data[:2] == b"\xff\xd8":
            hit = jpeg_exif(data)
            if not hit:
                return 1
            t = hit[2]
            return int(_first(t.tags(t.ifd0).get(ORIENT), 1) or 1)
        if data[:4] in (b"II*\0", b"MM\0*"):
            with _Mapped(path) as mm:
                t = Tiff(mm)
                return int(_first(t.tags(t.ifd0).get(ORIENT), 1) or 1)
    except (OSError, ValueError, struct.error):
        pass
    return 1


# ---------------------------------------------------------------- camera RAW containers
def _container_tiff(data):
    """The TIFF block holding a camera file's main tags (RAW containers, TIFF, CR3, RAF)."""
    if data[:4] in (b"II*\0", b"MM\0*", b"IIRO", b"IIRS", b"IIU\0", b"MMOR"):
        return Tiff(data)
    i = data.find(b"CMT1", 0, 1 << 20)               # Canon CR3: TIFF block in a box
    if i > 0:
        return Tiff(data, i + 4)
    i = data.find(b"Exif\0\0", 0, 1 << 20)           # RAF preview, HEIC / AVIF / WebP EXIF items
    if i > 0:
        return Tiff(data, i + 6)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        i = data.find(b"eXIf", 0, 1 << 20)            # PNG: the chunk holds a bare TIFF block
        if i > 0:
            return Tiff(data, i + 4)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        i = data.find(b"EXIF", 12, 1 << 20)
        if i > 0:
            return Tiff(data, i + 8)
    return None


def raw_orientation(path):
    """Orientation stored by the camera in a RAW file's container (1 when unknown)."""
    try:
        with _Mapped(path) as data:
            t = _container_tiff(data)
            if t is not None:
                o = _first(t.tags(t.ifd0).get(ORIENT))
                if o in _MATS:
                    return o
    except (OSError, ValueError, struct.error):
        pass
    return 1


# ---------------------------------------------------------------- properties
_EXIF_NAMES = {0x010F: "make", 0x0110: "model", 0x0131: "software", 0x0132: "datetime",
               0x013B: "artist", 0x8298: "copyright", 0x9003: "taken", 0x829A: "exposure",
               0x829D: "fnumber", 0x8827: "iso", 0x920A: "focal", 0xA405: "focal35",
               0x9209: "flash", 0xA434: "lens", 0x9204: "bias", 0xA002: "pxw", 0xA003: "pxh"}


def camera_info(path):
    """Camera details from EXIF / TIFF tags (JPEG, TIFF and TIFF-based RAW files)."""
    try:
        with _Mapped(path) as data:
            if data[:2] == b"\xff\xd8":
                hit = jpeg_exif(data[:1 << 17])
                if not hit:
                    return {}
                t = hit[2]
            else:
                t = _container_tiff(data)
                if t is None:
                    return {}
            tags = t.tags(t.ifd0)
            ex = _first(tags.get(0x8769))
            if ex:
                tags.update({k: v for k, v in t.tags(ex).items() if k not in tags or k in (0x829A, 0x829D)})
            gps = _first(tags.get(0x8825))
            gps_tags = t.tags(gps) if gps else {}
            i = data.find(b"CMT2", 0, 1 << 20)            # CR3: the EXIF block
            if i > 0 and data[:2] != b"\xff\xd8":
                t2 = Tiff(data, i + 4)
                tags.update(t2.tags(t2.ifd0))
    except (OSError, ValueError, struct.error):
        return {}
    out = {}
    for tag, name in _EXIF_NAMES.items():
        v = tags.get(tag)
        if v is None or v == "" or v == []:
            continue
        out[name] = _first(v) if isinstance(v, list) and len(v) == 1 else v
    pos = _gps(gps_tags)
    if pos:
        out["gps"] = pos
    return out


def _gps(g):
    """(latitude, longitude, altitude or None) in degrees / metres from a GPS IFD."""
    def deg(v):
        if not isinstance(v, list) or len(v) < 3 or any(not isinstance(x, tuple) or not x[1] for x in v[:3]):
            return None
        return v[0][0] / v[0][1] + v[1][0] / v[1][1] / 60 + v[2][0] / v[2][1] / 3600
    lat, lon = deg(g.get(2)), deg(g.get(4))
    if lat is None or lon is None or (lat == 0 and lon == 0):
        return None
    if str(g.get(1, "N")).upper().startswith("S"):
        lat = -lat
    if str(g.get(3, "E")).upper().startswith("W"):
        lon = -lon
    alt = None
    a = g.get(6)
    if isinstance(a, list) and a and isinstance(a[0], tuple) and a[0][1]:
        alt = a[0][0] / a[0][1]
        ref = g.get(5)
        if isinstance(ref, (bytes, bytearray)) and ref[:1] == b"\x01":
            alt = -alt
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon, alt


def describe_camera(info):
    """[(label, text)] lines for the Properties dialog."""
    rows = []

    def rat(v):
        if isinstance(v, tuple) and v[1]:
            return v[0] / v[1]
        return v if isinstance(v, (int, float)) else None
    mk, md = info.get("make", ""), info.get("model", "")
    if md:
        rows.append(("Camera", md if mk and md.lower().startswith(mk.lower().split()[0]) else f"{mk} {md}".strip()))
    if info.get("lens"):
        rows.append(("Lens", str(info["lens"])))
    if info.get("taken") or info.get("datetime"):
        d = str(info.get("taken") or info.get("datetime"))
        m = re.match(r"(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d)", d)
        rows.append(("Date taken", f"{m[3]}.{m[2]}.{m[1]} {m[4]}:{m[5]}" if m else d))
    e = rat(info.get("exposure"))
    if e:
        rows.append(("Exposure time", f"1/{round(1 / e)} sec." if e < 0.5 else f"{e:g} sec."))
    f = rat(info.get("fnumber"))
    if f:
        rows.append(("F-stop", f"f/{f:.1f}".replace(".0", "")))
    if info.get("iso"):
        rows.append(("ISO speed", f"ISO-{info['iso']}"))
    fl = rat(info.get("focal"))
    if fl:
        txt = f"{fl:g} mm"
        if info.get("focal35"):
            txt += f" (35 mm: {info['focal35']} mm)"
        rows.append(("Focal length", txt))
    b = rat(info.get("bias"))
    if b:
        rows.append(("Exposure bias", f"{b:+.1f} step"))
    if info.get("flash") is not None:
        rows.append(("Flash", "Flash fired" if int(info["flash"]) & 1 else "No flash"))
    if info.get("software"):
        rows.append(("Program name", str(info["software"])))
    if info.get("artist"):
        rows.append(("Authors", str(info["artist"])))
    if info.get("copyright"):
        rows.append(("Copyright", str(info["copyright"])))
    return rows


# ---------------------------------------------------------------- writing orientation
class RotateError(Exception):
    pass


def _ifd_with_orientation(t, entries, next_off, orientation, start_rel):
    """A copy of an IFD (same values, same offsets) that also holds Orientation."""
    e = t.e
    rows = [bytes(t.buf[p:p + 12]) for tag, typ, count, p in entries if tag != ORIENT]
    rows.append(struct.pack(e + "HHI", ORIENT, 3, 1) + struct.pack(e + "H", orientation) + b"\0\0")
    rows.sort(key=lambda r: struct.unpack_from(e + "H", r)[0])
    return struct.pack(e + "H", len(rows)) + b"".join(rows) + struct.pack(e + "I", next_off)


def _xmp_patch(seg, orientation):
    """Same-length change of tiff:Orientation inside an XMP packet (bytes)."""
    seg = re.sub(rb'(tiff:Orientation=")\d(")', lambda m: m[1] + str(orientation).encode() + m[2], seg)
    return re.sub(rb"(<tiff:Orientation>)\d(</tiff:Orientation>)",
                  lambda m: m[1] + str(orientation).encode() + m[2], seg)


def copy_xattrs(src, dst):
    try:
        for name in os.listxattr(src):
            try:
                os.setxattr(dst, name, os.getxattr(src, name))
            except OSError:
                pass
    except OSError:
        pass


def replace_file(path, data):
    """Write `data` over `path` atomically, keeping mode, extended attributes (tags), and symlinks."""
    target = os.path.realpath(path)
    d, name = os.path.split(target)
    tmp = os.path.join(d, f".{name}.{os.getpid()}.pvtmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            shutil.copymode(target, tmp)
        except OSError:
            pass
        copy_xattrs(target, tmp)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _patch_in_place(path, pos, data):
    with open(path, "r+b") as f:
        f.seek(pos)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def rotate_jpeg(path, quarter_turns):
    """Turn a JPEG clockwise by changing its EXIF orientation.  Returns the new orientation."""
    target = os.path.realpath(path)
    with open(target, "rb") as f:
        data = f.read()
    segs = jpeg_segments(data)
    if not segs:
        raise RotateError("not a JPEG file")
    hit = jpeg_exif(data)
    if hit:
        start, length, t = hit
        ents, nxt = t.entries(t.ifd0)
        cur = 1
        for tag, typ, count, p in ents:
            if tag == ORIENT and typ == 3 and count == 1:
                cur = t.u16(p + 8)
                new = turned(cur if cur in _MATS else 1, quarter_turns)
                _patch_in_place(target, p + 8, struct.pack(t.e + "H", new))
                _patch_xmp_file(target, data, segs, new)
                return new
        new = turned(1, quarter_turns)
        # no tag: a new IFD0 at the end of the EXIF block (old entries copied as they are)
        body = bytearray(data[start:start + length])
        tiff_len = len(body) - 10
        if tiff_len % 2:
            body += b"\0"
            tiff_len += 1
        new_rel = tiff_len
        body += _ifd_with_orientation(t, ents, nxt, new, new_rel)
        body[14:18] = struct.pack(t.e + "I", new_rel)       # TIFF header IFD0 offset
        if len(body) - 2 > 0xFFFF:
            raise RotateError("EXIF block is full")
        body[2:4] = struct.pack(">H", len(body) - 2)
        out = data[:start] + bytes(body) + data[start + length:]
    else:
        new = turned(1, quarter_turns)
        tiff = b"MM\0*" + struct.pack(">I", 8) + struct.pack(">H", 1) + \
            struct.pack(">HHIH", ORIENT, 3, 1, new) + b"\0\0" + struct.pack(">I", 0)
        app1 = b"\xff\xe1" + struct.pack(">H", 2 + 6 + len(tiff)) + b"Exif\0\0" + tiff
        at = 2
        if segs and segs[0][0] == 0xE0:              # keep JFIF first
            at = segs[0][1] + segs[0][2]
        out = data[:at] + app1 + data[at:]
    out = _xmp_fix(out, new)
    replace_file(target, out)
    return new


def _xmp_fix(data, orientation):
    for marker, start, length in jpeg_segments(data):
        if marker == 0xE1 and data[start + 4:start + 33] == b"http://ns.adobe.com/xap/1.0/\0":
            seg = data[start:start + length]
            new = _xmp_patch(seg, orientation)
            if new != seg and len(new) == len(seg):
                data = data[:start] + new + data[start + length:]
    return data


def _patch_xmp_file(path, data, segs, orientation):
    for marker, start, length in segs:
        if marker == 0xE1 and data[start + 4:start + 33] == b"http://ns.adobe.com/xap/1.0/\0":
            seg = data[start:start + length]
            new = _xmp_patch(seg, orientation)
            if new != seg and len(new) == len(seg):
                _patch_in_place(path, start, new)


def tiff_pages(data):
    try:
        t = Tiff(data)
    except (ValueError, struct.error):
        return 0
    n, off, seen = 0, t.ifd0, set()
    while off and off not in seen and n < 10000:
        seen.add(off)
        ents, off = t.entries(off)
        if not ents:
            break
        n += 1
    return n


def rotate_tiff(path, quarter_turns):
    """Turn a single-page TIFF clockwise through its Orientation tag."""
    target = os.path.realpath(path)
    try:
        size = os.path.getsize(target)
    except OSError as e:
        raise RotateError(e.strerror or str(e))
    if size < 8:
        raise RotateError("not a TIFF file")
    if size >= 0x100000000:
        raise RotateError("TIFF exceeds 4 GiB limit")
    orient_patch = None
    append_ifd = None
    with _Mapped(target) as data:
        try:
            t = Tiff(data)
        except (ValueError, struct.error):
            raise RotateError("not a TIFF file")
        if t.magic != 42:
            raise RotateError("unsupported TIFF variant")
        if tiff_pages(data) != 1:
            raise RotateError("multi-page TIFF")
        ents, nxt = t.entries(t.ifd0)
        if not ents:
            raise RotateError("damaged TIFF file")
        for tag, typ, count, p in ents:
            if tag == ORIENT and typ == 3 and count == 1:
                new = turned(t.u16(p + 8) if t.u16(p + 8) in _MATS else 1, quarter_turns)
                orient_patch = (p + 8, struct.pack(t.e + "H", new))
                break
        if orient_patch is None:
            new = turned(1, quarter_turns)
            end = size + (size % 2)
            ifd = _ifd_with_orientation(t, ents, nxt, new, end)
            if end + len(ifd) > 0xFFFFFFFF:
                raise RotateError("TIFF exceeds 4 GiB limit")
            append_ifd = (b"\0" * (end - size) + ifd, struct.pack(t.e + "I", end))
    if orient_patch is not None:
        _patch_in_place(target, orient_patch[0], orient_patch[1])
        return new
    payload, hdr_off = append_ifd
    with open(target, "r+b") as f:                     # append the new IFD, then point the header at it
        f.seek(size)
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
        f.seek(4)
        f.write(hdr_off)
        f.flush()
        os.fsync(f.fileno())
    return new
