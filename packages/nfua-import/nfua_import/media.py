"""What a file is (photo, video, sidecar), when it was taken, and which files belong together.

Dates: the photo's own EXIF date (JPEG, HEIC, RAW: the TIFF block near the start), a video's
`mvhd` date (local files), a date in the file name (IMG_20261119_101500, PXL_..., Screenshot_...),
else the file's modification time.

Bundles: files with the same name stem in the same folder travel together: a HEIC or JPEG with
its Live Photo MOV, a RAW with its JPEG, a photo with its .AAE / .XMP edit file, a video with
its .THM picture. A bundle is imported, skipped or deleted as one.
"""
import calendar
import datetime
import os
import re
import struct
import time

PHOTO = {"jpg", "jpeg", "jpe", "heic", "heif", "hif", "avif", "png", "gif", "webp", "bmp", "tif", "tiff",
         "dng", "cr2", "cr3", "crw", "nef", "nrw", "arw", "srf", "sr2", "orf", "rw2", "raf", "srw", "pef", "x3f",
         "3fr", "erf", "kdc", "mrw", "rwl", "iiq", "jxl"}
VIDEO = {"mp4", "m4v", "mov", "qt", "3gp", "3g2", "avi", "mkv", "webm", "mts", "m2ts", "mpg", "mpeg", "wmv",
         "insv", "lrv"}
SIDECAR = {"aae", "xmp", "thm"}
RAW = {"dng", "cr2", "cr3", "crw", "nef", "nrw", "arw", "srf", "sr2", "orf", "rw2", "raf", "srw", "pef", "x3f",
       "3fr", "erf", "kdc", "mrw", "rwl", "iiq"}
MAIN_ORDER = ("heic", "heif", "hif", "jpg", "jpeg", "jpe", "avif", "jxl", "png", "webp", "tif", "tiff", "gif", "bmp")
# Folders that never hold the user's photos (and can be very large on a phone)
SKIP_DIRS = {"android", ".thumbnails", ".trash", ".trashes", ".spotlight-v100", ".fseventsd", "lost.dir",
             "$recycle.bin", "system volume information", ".cache", "cache", "thumbnails", "misc",
             "photodata", "itunes_control", ".mobilebackups"}
NAME_DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])"
                       r"(?:[-_ T.]?([01]\d|2[0-3])[-_.:]?([0-5]\d)[-_.:]?([0-5]\d)(?:\d{1,3})?)?(?!\d)")


def ext(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def stem(name):
    return name.rsplit(".", 1)[0].lower() if "." in name else name.lower()


def kind(name):
    e = ext(name)
    if e in PHOTO:
        return "photo"
    if e in VIDEO:
        return "video"
    if e in SIDECAR:
        return "sidecar"
    return None


def skip_dir(name):
    n = name.lower()
    return n in SKIP_DIRS or n.startswith(".trash")


# ---- dates ------------------------------------------------------------------------------------

def name_time(name):
    """A local time stamp from a date in the file name, or None."""
    m = NAME_DATE.search(name)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hh, mm, ss = (int(m.group(i)) if m.group(i) else 12 if i == 4 else 0 for i in (4, 5, 6))
    try:
        dt = datetime.datetime(y, mo, d, hh, mm, ss)
    except ValueError:
        return None
    if not (1990 <= y <= datetime.date.today().year + 1):
        return None
    return time.mktime(dt.timetuple())


def _tiff_at(data):
    for sig in (b"II*\x00", b"MM\x00*"):
        i = data.find(sig)
        while i != -1:
            yield i
            i = data.find(sig, i + 1)


def _ifd(data, base, off, le):
    """{tag: (type, count, value_or_offset_bytes)} of one IFD, and the next IFD's offset."""
    e = "<" if le else ">"
    p = base + off
    if p + 2 > len(data):
        return {}, 0
    n = struct.unpack_from(e + "H", data, p)[0]
    if n > 512:
        return {}, 0
    tags = {}
    for k in range(n):
        q = p + 2 + 12 * k
        if q + 12 > len(data):
            break
        tag, typ, cnt = struct.unpack_from(e + "HHI", data, q)
        tags[tag] = (typ, cnt, data[q + 8:q + 12])
    q = p + 2 + 12 * n
    nxt = struct.unpack_from(e + "I", data, q)[0] if q + 4 <= len(data) else 0
    return tags, nxt


def _ascii(data, base, ent, le):
    typ, cnt, raw = ent
    if typ != 2:
        return None
    if cnt <= 4:
        s = raw[:cnt]
    else:
        off = struct.unpack("<I" if le else ">I", raw)[0]
        s = data[base + off: base + off + cnt]
    return s.split(b"\x00", 1)[0].decode("ascii", "replace").strip()


def _long(ent, le):
    typ, _cnt, raw = ent
    if typ == 3:
        return struct.unpack("<H" if le else ">H", raw[:2])[0]
    return struct.unpack("<I" if le else ">I", raw)[0]


def exif(data):
    """{'time': local stamp or None, 'thumb': (start, length) or None} from the first TIFF
    block with an EXIF date in `data` (the start of a JPEG / HEIC / RAW file)."""
    for base in _tiff_at(data[:4 << 20]):
        le = data[base:base + 2] == b"II"
        try:
            off = struct.unpack_from("<I" if le else ">I", data, base + 4)[0]
            ifd0, nxt = _ifd(data, base, off, le)
            if not ifd0:
                continue
            when = None
            if 0x8769 in ifd0:
                sub, _ = _ifd(data, base, _long(ifd0[0x8769], le), le)
                for tag in (0x9003, 0x9004):
                    if tag in sub:
                        when = _ascii(data, base, sub[tag], le)
                        if when:
                            break
            if not when and 0x0132 in ifd0:
                when = _ascii(data, base, ifd0[0x0132], le)
            thumb = None
            if nxt:
                ifd1, _ = _ifd(data, base, nxt, le)
                if 0x0201 in ifd1 and 0x0202 in ifd1:
                    s, n = _long(ifd1[0x0201], le), _long(ifd1[0x0202], le)
                    if n and base + s + n <= len(data):
                        thumb = (base + s, n)
            t = None
            if when:
                try:
                    t = time.mktime(datetime.datetime.strptime(when[:19], "%Y:%m:%d %H:%M:%S").timetuple())
                except ValueError:
                    t = None
            if t or thumb:
                return {"time": t, "thumb": thumb}
        except (struct.error, IndexError):
            continue
    return {"time": None, "thumb": None}


def exif_thumb(data):
    r = exif(data)
    if r["thumb"]:
        s, n = r["thumb"]
        b = data[s:s + n]
        if b[:2] == b"\xff\xd8":
            return b
    return None


def _open_nofollow(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def mp4_time(path):
    """The creation time in a local MP4 / MOV (`moov/mvhd`, seconds since 1904, UTC)."""
    try:
        with _open_nofollow(path) as f:
            size = os.fstat(f.fileno()).st_size
            pos = 0
            while pos + 8 <= size:
                f.seek(pos)
                hdr = f.read(16)
                n, typ = struct.unpack(">I4s", hdr[:8])
                head = 8
                if n == 1:
                    n, head = struct.unpack(">Q", hdr[8:16])[0], 16
                elif n == 0:
                    n = size - pos
                if n < head:
                    return None
                if typ == b"moov":
                    f.seek(pos + head)
                    body = f.read(min(n - head, 1 << 20))
                    i = body.find(b"mvhd")
                    if i < 4:
                        return None
                    v = body[i + 4]
                    secs = struct.unpack(">Q", body[i + 8:i + 16])[0] if v == 1 else \
                        struct.unpack(">I", body[i + 8:i + 12])[0]
                    if secs < 86400 * 365 * 70:          # 0 or garbage: no date
                        return None
                    return float(secs - 2082844800)
                pos += n
    except (OSError, struct.error, IndexError):
        return None
    return None


def local_time(path, name):
    """(stamp, source) for a local file."""
    k = kind(name)
    if k == "photo":
        try:
            with _open_nofollow(path) as f:
                t = exif(f.read(512 * 1024))["time"]
            if t:
                return t, "exif"
        except OSError:
            pass
    elif k == "video":
        t = mp4_time(path)
        if t:
            return t, "video"
    return None, None


# ---- bundles ----------------------------------------------------------------------------------

def bundles(items):
    """items: [{rel, name, size, mtime, uri?, path?, time?, time_src?}] (files of one device)
    -> [bundle] where bundle = {key, kind photo|video, main, files, size, time, live, raw_pair}."""
    by = {}
    for it in items:
        k = kind(it["name"])
        if not k:
            continue
        folder = it["rel"].rsplit("/", 1)[0] if "/" in it["rel"] else ""
        by.setdefault((folder, stem(it["name"])), []).append(it)
    out = []
    for (folder, st), files in by.items():
        photos = [f for f in files if kind(f["name"]) == "photo"]
        videos = [f for f in files if kind(f["name"]) == "video"]
        if not photos and not videos:
            continue                           # an edit file without its photo
        if photos:
            main = sorted(photos, key=lambda f: (MAIN_ORDER.index(ext(f["name"])) if ext(f["name"]) in MAIN_ORDER
                                                 else 99, f["name"]))[0]
            bkind = "photo"
        else:
            main = sorted(videos, key=lambda f: f["name"])[0]
            bkind = "video"
        if bkind == "video" and len(videos) > 1:
            # two videos with one stem (clip.MP4 + clip.LRV low-res copy): still one bundle
            pass
        when, src = main.get("time"), main.get("time_src")
        if not when:
            when, src = name_time(main["name"]), "name"
            if not when:
                when, src = main.get("mtime") or 0, "modified"
        files = sorted(files, key=lambda f: (f is not main, f["name"]))
        out.append({"key": (folder + "/" if folder else "") + st, "kind": bkind, "main": main, "files": files,
                    "size": sum(f["size"] for f in files), "time": float(when or 0), "time_src": src,
                    "live": bool(photos and videos), "raw_pair": len(photos) > 1 and any(ext(p["name"]) in RAW
                                                                                         for p in photos)})
    out.sort(key=lambda b: (b["time"], b["key"]), reverse=True)     # newest first
    return out


def utc_day(t):
    return calendar.timegm(time.gmtime(t)[:3] + (0, 0, 0))
