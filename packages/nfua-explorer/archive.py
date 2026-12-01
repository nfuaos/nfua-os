"""Native archive support (2026-11-15).  No Qt, no external program.

ZIP is created and read with Python's zipfile.  Everything that writes files runs inside a
file job (core.FileJob calls create_zip / extract_zip from its worker thread) and talks to
it through four things only: job._check() (pause / cancel), job._tick(name), job._ask(src,
dst) -> "replace" | "skip" | "keep", and job.done / job.items_done / job.errors.

Safety rules kept here (see tests/archive_test.py):
- nothing is ever written outside the destination folder: absolute names, drive letters and
  ".." are refused, and the real path of every parent folder is checked before each write
  (so links already lying in the destination, or made by the archive, cannot lead out);
- links inside an archive are only made when they are relative and stay inside; device
  files, fifos and sockets are never made; no set-uid / set-gid bits;
- links are never followed when adding: a link is stored as a link;
- every file is written under a temporary name next to its place and renamed when complete,
  an existing file is only replaced after the conflict question;
- inspect() reports a suspicious expansion (zip bomb) so the UI can ask before anything is
  written; zipfile itself never hands out more bytes than an entry declares.
"""

import os
import re
import shutil
import stat
import struct
import subprocess
import tarfile
import time
import zipfile
import zlib

CHUNK = 1024 * 1024
PART = ".nfx-part"          # ".<name><PART>": the temporary name of a file being written
# already compressed: stored as they are (much faster, nothing to gain)
PACKED_EXT = {"zip", "7z", "rar", "gz", "bz2", "xz", "zst", "tgz", "jpg", "jpeg", "png", "gif", "webp", "heic",
              "avif", "mp3", "aac", "m4a", "ogg", "opus", "flac", "mp4", "m4v", "mkv", "mov", "avi", "webm",
              "wmv", "ts", "docx", "xlsx", "pptx", "odt", "ods", "apk", "jar", "epub", "cab", "deb", "rpm"}
BOMB_RATIO = 200             # warn/guard when the contents are this many times the archive ...
BOMB_BYTES = 256 * 1024 * 1024   # ... and at least this big
MAX_ENTRIES = 100_000        # hard cap on entries per archive
MAX_DEPTH = 64               # hard cap on path nesting components inside an archive
MAX_TOTAL_BYTES = 16 * 1024 * 1024 * 1024  # 16 GiB hard cap on total decompressed bytes


class ArchiveError(Exception):
    pass


class _BombAbort(ArchiveError):
    pass


class NeedsPassword(ArchiveError):
    """The archive hides even its file names (7z with encrypted headers): PASSWORDS[path] must
    hold the right password before it can be listed."""


PASSWORDS = {}    # archive path -> password that opened it; kept in memory only, never written


ZIP_EXT = (".zip",)
TAR_EXT = (".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tar.zst", ".tzst")
TOOL_EXT = (".7z", ".rar")        # only through an installed 7-Zip; nothing is installed for them
SEVENZIP = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za")


def kind(name):
    """"zip" / "tar": read here with Python alone; "tool": listed and extracted by the
    installed 7-Zip; None: not an archive the Explorer opens itself."""
    low = name.lower()
    if low.endswith(ZIP_EXT):
        return "zip"
    if low.endswith(TAR_EXT):
        return "tar"
    if low.endswith(TOOL_EXT) and SEVENZIP:
        return "tool"
    return None


def is_native(name):
    """True for every archive type the Explorer opens, browses and extracts itself."""
    return kind(name) is not None


def stem(name):
    """Archive file name without its ending: the name of the folder it extracts to."""
    low = name.lower()
    for x in sorted(ZIP_EXT + TAR_EXT + TOOL_EXT, key=len, reverse=True):
        if low.endswith(x) and len(name) > len(x):
            return name[:-len(x)]
    return os.path.splitext(name)[0] or name


# ---------------------------------------------------------------------- names

_CYR = set("абвгдежзийклмнопрстуфхцчшщъыьэюяАБВГДЕЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯёЁіІїЇєЄґҐўЎ")
_VOWELS = set("аеиоуяіАЕИОУЯІ")


def _score(text):
    """How much like Cyrillic text the non-ASCII part reads: 0..1, plus a little for vowels
    (cp1251 lower-case text read as cp866 is all letters too, but has none of а е и о)."""
    hi = [c for c in text if ord(c) > 127]
    if not hi:
        return 0.0
    letters = sum(c in _CYR for c in hi) / len(hi)
    # western accents read as a Cyrillic page give words of mixed script ("rВsumВ"): real
    # Cyrillic names keep their letters together
    cyr = mixed = 0
    for i, c in enumerate(text):
        if c in _CYR:
            cyr += 1
            near = text[max(i - 1, 0):i] + text[i + 1:i + 2]
            mixed += any(n.isascii() and n.isalpha() for n in near)
    if cyr and mixed / cyr > 0.4:
        return 0.0
    return letters + (0.2 if any(c in _VOWELS for c in hi) else 0.0)


def guess_encoding(raws):
    """The encoding of legacy (not flagged UTF-8) names of one archive.  Legacy tools wrote
    them in the DOS code page (cp866 on Ukrainian / Russian systems, cp437 on western ones),
    some in the ANSI Cyrillic page (cp1251); Linux and macOS tools wrote UTF-8 without the flag."""
    blob = b"\n".join(raws)
    if all(b < 128 for b in blob):
        return "ascii"
    try:
        blob.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    best, best_score = "cp437", 0.9          # below this: not Cyrillic, keep the zip standard
    for enc in ("cp866", "cp1251"):
        try:
            s = _score(blob.decode(enc))
        except UnicodeDecodeError:
            continue
        if s > best_score:
            best, best_score = enc, s
    # the Ukrainian DOS page: as cp866 but with І і Ї ї where cp866 has Ў ў ° ∙
    if best == "cp866" and any(b in blob for b in b"\xf6\xf7\xf8\xf9"):
        best = "cp1125"
    return best


def _unicode_path(info):
    """Info-ZIP Unicode Path extra field (0x7075): the UTF-8 name, when it matches the entry."""
    extra, i = info.extra or b"", 0
    while i + 4 <= len(extra):
        tag, size = struct.unpack_from("<HH", extra, i)
        body = extra[i + 4:i + 4 + size]
        i += 4 + size
        if tag == 0x7075 and len(body) > 5 and body[0] == 1:
            try:
                raw = info.orig_filename.encode("cp437")
                if struct.unpack_from("<I", body, 1)[0] == zlib.crc32(raw) & 0xFFFFFFFF:
                    return body[5:].decode("utf-8")
            except (UnicodeError, struct.error):
                pass
    return None


def _unix_mtime(info):
    """Modification time of a zip entry: the UTC time of the 0x5455 field, else the DOS time."""
    extra, i = info.extra or b"", 0
    while i + 4 <= len(extra):
        tag, size = struct.unpack_from("<HH", extra, i)
        if tag == 0x5455 and size >= 5 and extra[i + 4] & 1:
            return float(struct.unpack_from("<i", extra, i + 5)[0])
        i += 4 + size
    try:
        return time.mktime(tuple(info.date_time) + (0, 0, -1))
    except (OverflowError, ValueError):
        return None


def zip_names(infos):
    """The real names of the entries, in order."""
    legacy = []
    for info in infos:
        if not info.flag_bits & 0x800:
            try:
                legacy.append(info.orig_filename.encode("cp437"))
            except UnicodeEncodeError:
                pass
    enc = guess_encoding(legacy) if legacy else "ascii"
    out = []
    for info in infos:
        name = info.orig_filename
        if not info.flag_bits & 0x800:
            better = _unicode_path(info)
            if better is not None:
                name = better
            elif enc not in ("ascii", "cp437"):
                try:
                    name = name.encode("cp437").decode(enc)
                except UnicodeError:
                    pass
        out.append(name)
    return out


def safe_name(name):
    """(relative path with "/" | None, reason).  None = this entry must not be extracted."""
    name = name.replace("\\", "/")
    if "\x00" in name:
        return None, "bad name"
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None, "absolute path"
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if ".." in parts:
        return None, "path leaves the folder (..)"
    if not parts:
        return None, ""
    if any(len(p.encode("utf-8", "surrogatepass")) > 255 for p in parts):
        return None, "name too long"
    if len(parts) > MAX_DEPTH:
        return None, "path too deep"
    return "/".join(parts), ""


# ---------------------------------------------------------------------- reading

class Entry:
    __slots__ = ("raw", "name", "reason", "is_dir", "is_link", "special", "size", "packed", "mtime",
                 "mode", "encrypted", "info", "link")

    def __repr__(self):
        return "<Entry %r>" % (self.name or self.raw,)


def zip_entries(z):
    infos = z.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ArchiveError("archive has too many entries (%d > %d)" % (len(infos), MAX_ENTRIES))
    out = []
    for info, name in zip(infos, zip_names(infos)):
        e = Entry()
        e.raw, e.info = name, info
        e.name, e.reason = safe_name(name)
        mode = (info.external_attr >> 16) if info.create_system == 3 else 0
        kind = stat.S_IFMT(mode)
        e.is_dir = name.replace("\\", "/").endswith("/") or kind == stat.S_IFDIR
        e.is_link = kind == stat.S_IFLNK
        e.special = kind not in (0, stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK)
        e.size = 0 if e.is_dir else info.file_size
        e.packed = info.compress_size
        e.mtime = _unix_mtime(info)
        e.mode = stat.S_IMODE(mode) & 0o777
        e.encrypted = bool(info.flag_bits & 1)
        e.link = None                     # read from the entry's data when needed
        out.append(e)
    return out


class _Zip:
    """What extract() and inspect() need from an archive; _Tar offers the same."""

    def __init__(self, path):
        self.z = zipfile.ZipFile(path)

    def entries(self):
        return zip_entries(self.z)

    def open(self, e, pwd=None):
        return self.z.open(e.info, pwd=pwd)

    def link_target(self, e, pwd=None):
        if e.size > 4096:
            raise ArchiveError("bad link, skipped")
        with self.z.open(e.info, pwd=pwd) as f:
            return f.read(4097).decode("utf-8", "surrogateescape")

    def close(self):
        self.z.close()


def _tar_name(name):
    """tar names are bytes: UTF-8 normally; old ones from legacy tools in a Cyrillic page."""
    try:
        raw = name.encode("utf-8", "surrogateescape")
        raw.decode("utf-8")
        return name
    except UnicodeError:
        pass
    enc = guess_encoding([raw])
    try:
        return raw.decode(enc if enc not in ("ascii", "utf-8") else "cp437")
    except UnicodeError:
        return name


class _Tar:
    def __init__(self, path):
        self.t = tarfile.open(path, "r:*", errors="surrogateescape")

    def entries(self):
        out = []
        members = []
        total = 0
        while True:
            m = self.t.next()
            if m is None:
                break
            if len(members) >= MAX_ENTRIES:
                raise ArchiveError("archive has too many entries (more than %d)" % MAX_ENTRIES)
            if m.isreg():
                total += max(m.size, 0)
                if total > MAX_TOTAL_BYTES:
                    raise ArchiveError("archive exceeds the maximum archive size (%d GB)" % (
                        MAX_TOTAL_BYTES // (1024 * 1024 * 1024)))
            members.append(m)
        by_name = {m.name: m for m in members}
        for m in members:
            e = Entry()
            e.raw, e.info = _tar_name(m.name), m
            e.name, e.reason = safe_name(e.raw)
            e.is_dir = m.isdir()
            e.is_link = m.issym()
            e.special = not (m.isreg() or m.isdir() or m.issym() or m.islnk())
            e.size = m.size if m.isreg() else 0
            if m.islnk():                     # a hard link: written as a copy of the file it names
                e.size = getattr(by_name.get(m.linkname), "size", 0)
            e.packed = 0
            e.mtime = float(m.mtime) if m.mtime else None
            e.mode = m.mode & 0o777
            e.encrypted = False
            e.link = m.linkname if m.issym() else None
            out.append(e)
        return out

    def open(self, e, pwd=None):
        try:
            f = self.t.extractfile(e.info)
        except KeyError:                      # a hard link naming a file that is not in the archive
            raise ArchiveError("hard link to a file outside the archive, skipped")
        if f is None:
            raise ArchiveError("no data in the archive for it")
        return f

    def link_target(self, e, pwd=None):
        return e.link or ""

    def close(self):
        self.t.close()


def _tool_list(path, pwd=None):
    """Entries of a 7z / rar archive as the installed 7-Zip lists them."""
    # no -p switch: 7-Zip then reads the password from standard input, so it never shows in
    # the process list (checked with 7-Zip 26.00)
    secret = (pwd if pwd is not None else PASSWORDS.get(path) or "") + "\n"
    r = subprocess.run([SEVENZIP, "l", "-slt", "-ba", "-sccUTF-8", "--", path],
                       input=secret.encode("utf-8"), capture_output=True, timeout=300)
    text = r.stdout.decode("utf-8", "replace")
    if r.returncode != 0 and "Path = " not in text:
        err = (r.stderr.decode("utf-8", "replace") + text).strip().splitlines()
        if any("encrypted archive" in x or "Wrong password" in x for x in err):
            raise NeedsPassword("%s is protected with a password." % os.path.basename(path))
        why = next((x for x in err if "ERROR" in x or "rror" in x or "assword" in x), err[-1] if err else "")
        raise ArchiveError("%s cannot be opened: %s" % (os.path.basename(path), why.strip()[:200] or "7-Zip failed"))
    out = []
    for block in re.split(r"\r?\n\r?\n", text):
        f = dict(line.split(" = ", 1) for line in block.splitlines() if " = " in line)
        if "Path" not in f:
            continue
        if len(out) >= MAX_ENTRIES:
            raise ArchiveError("%s has too many entries (more than %d)" % (os.path.basename(path), MAX_ENTRIES))
        e = Entry()
        e.raw, e.info = f["Path"], None
        e.name, e.reason = safe_name(e.raw)
        attrs = f.get("Attributes", "")
        e.is_dir = f.get("Folder") == "+" or attrs.startswith("D")
        e.is_link = False
        e.special = False
        e.size = 0 if e.is_dir else int(f.get("Size") or 0)
        e.packed = 0 if e.is_dir else int(f.get("Packed Size") or 0)
        try:
            e.mtime = time.mktime(time.strptime(f.get("Modified", "")[:19], "%Y-%m-%d %H:%M:%S"))
        except (ValueError, OverflowError):
            e.mtime = None
        e.mode, e.link = 0, None
        e.encrypted = f.get("Encrypted") == "+"
        out.append(e)
    return out


def _open(path):
    k = kind(path)
    if k == "tar":
        return _Tar(path)
    if k == "zip":
        return _Zip(path)
    raise ArchiveError("%s is not an archive that can be read here" % os.path.basename(path))


def _packed_size(path, entries):
    try:
        return os.path.getsize(path)
    except OSError:
        return sum(max(e.packed, 0) for e in entries)


def _is_bomb(total, packed):
    return total >= BOMB_BYTES and total > max(packed, 1) * BOMB_RATIO


def _open_error(path, ex):
    return ArchiveError("%s cannot be opened: %s" % (os.path.basename(path), ex))


def _check_stream_exc(path, ex):
    if isinstance(ex, (zipfile.BadZipFile, tarfile.TarError, OSError, EOFError, ValueError,
                       NotImplementedError, zlib.error, subprocess.SubprocessError)):
        return _open_error(path, ex)
    if type(ex).__name__ in ("LZMAError", "ZstdError"):
        return _open_error(path, ex)
    return None


def inspect(path, pwd=None):
    """What the UI needs before extracting, without writing anything:
    {kind, entries, files, total, packed, top, encrypted, unsupported, bomb, rejected}."""
    k = kind(path)
    try:
        if k == "tool":
            entries = _tool_list(path, pwd)
        else:
            arc = _open(path)
            try:
                entries = arc.entries()
            finally:
                arc.close()
    except Exception as ex:
        err = _check_stream_exc(path, ex)
        if err is not None:
            raise err from ex
        raise
    total = sum(max(e.size, 0) for e in entries)
    if total > MAX_TOTAL_BYTES:
        raise ArchiveError("%s exceeds the maximum archive size (%d GB)" % (
            os.path.basename(path), MAX_TOTAL_BYTES // (1024 * 1024 * 1024)))
    packed = _packed_size(path, entries)
    unsupported = ""
    if k == "zip":
        if any(e.info.compress_type == 99 for e in entries):
            unsupported = "it is encrypted with AES, which cannot be read here"
        elif any(e.info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2,
                                              zipfile.ZIP_LZMA, getattr(zipfile, "ZIP_ZSTANDARD", 93))
                 for e in entries if not e.is_dir):
            unsupported = "it uses a compression method that cannot be read here"
    return {"kind": k, "entries": entries, "files": sum(not e.is_dir for e in entries), "total": total,
            "packed": packed, "top": sorted({e.name.split("/")[0] for e in entries if e.name}),
            "encrypted": any(e.encrypted for e in entries), "unsupported": unsupported,
            "bomb": _is_bomb(total, packed),
            "rejected": [e.raw for e in entries if e.name is None and e.reason]}


def password_ok(path, pwd):
    """True when `pwd` opens the first encrypted entry of the zip.  (7z / rar: not checked
    here, 7-Zip says so when it extracts.)"""
    if kind(path) != "zip":
        return True
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.flag_bits & 1 and not info.is_dir():
                    with z.open(info, pwd=pwd.encode("utf-8")) as f:
                        f.read(1)
                    return True
    except (RuntimeError, zipfile.BadZipFile, OSError, NotImplementedError, zlib.error):
        return False
    return True


# ---------------------------------------------------------------------- extracting

VIRTUAL = {}      # "<archive>/<entry>" -> (size, mtime): what the Replace question shows as source


def _inside(root, path):
    rp = os.path.realpath(path)
    return rp == root or rp.startswith(root.rstrip(os.sep) + os.sep)


def _part_name(dst):
    """Hidden temp name next to dst, truncated by UTF-8 bytes so long Cyrillic/multibyte names
    stay well within the 255-byte filesystem limit."""
    folder, base = os.path.split(dst)
    raw = os.fsencode(base)
    if len(raw) > 200:
        cut = raw[:200]
        while cut and (cut[-1] & 0xC0) == 0x80:
            cut = cut[:-1]
        if cut and (cut[-1] & 0xC0) == 0xC0:
            cut = cut[:-1]
        base = os.fsdecode(cut or raw[:200])
    return os.path.join(folder, "." + base + PART)


def _unique(folder, name):
    cand = os.path.join(folder, name)
    if not os.path.lexists(cand):
        return cand
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    i = 2
    while True:
        cand = os.path.join(folder, "%s (%d)%s" % (stem, i, ("." + ext) if ext else ""))
        if not os.path.lexists(cand):
            return cand
        i += 1


def here_target(entries, dest, arc_name, unique):
    """Where "Extract here" puts an archive: (folder to make, folder prefix to leave off).
    An archive whose whole content is ONE top-level folder lands as that folder; anything else
    (several items, or loose files, even a single one) goes into a new folder named after the
    archive, so nothing is ever spilled into `dest` itself.  A name that is taken gets the
    " (2)" form of copies (`unique(folder, name)` = core.unique_path): never merged into an
    existing folder, so Undo takes away exactly what was extracted."""
    names = [e.name for e in entries if e.name]
    tops = {n.split("/")[0] for n in names}
    if len(tops) == 1:
        top = next(iter(tops))
        if any(n.startswith(top + "/") for n in names) or any(e.is_dir for e in entries if e.name == top):
            return unique(dest, top), top
    return unique(dest, stem(arc_name)), ""


def extract(job, src, target, members=None, pwd=None, strip="", allow_bomb=False, created_out=None):
    """Extract the zip or tar archive `src` into the folder `target` (made if missing).
    members: None = everything, else entry names (files, or folders with all below them);
    strip: a folder prefix inside the archive that is left off the written paths."""
    pwd_b = pwd.encode("utf-8") if pwd else None
    label = os.path.basename(src)
    try:
        z = _open(src)
    except Exception as ex:
        err = _check_stream_exc(src, ex)
        if err is not None:
            raise err from ex
        raise
    try:
        try:
            entries = z.entries()
        except Exception as ex:
            err = _check_stream_exc(src, ex)
            if err is not None:
                raise err from ex
            raise
        all_total = sum(max(e.size, 0) for e in entries)
        if all_total > MAX_TOTAL_BYTES:
            raise ArchiveError("%s exceeds the maximum archive size (%d GB)" % (
                label, MAX_TOTAL_BYTES // (1024 * 1024 * 1024)))
        if members is not None:
            want = [m.strip("/") for m in members]
            entries = [e for e in entries
                       if e.name is not None and any(e.name == m or e.name.startswith(m + "/") for m in want)]
        sel_total = sum(max(e.size, 0) for e in entries)
        packed = _packed_size(src, entries)
        if sel_total > MAX_TOTAL_BYTES:
            raise ArchiveError("%s exceeds the maximum archive size (%d GB)" % (
                label, MAX_TOTAL_BYTES // (1024 * 1024 * 1024)))
        if not allow_bomb and _is_bomb(sel_total, packed):
            raise ArchiveError("%s looks like a decompression bomb; extraction refused" % label)
        strip = strip.strip("/")
        job.total += sel_total
        job.items_total += sum(not e.is_dir for e in entries)
        job.measured = True
        if os.path.islink(target):
            raise ArchiveError("leads outside the destination, skipped")
        os.makedirs(target, exist_ok=True)
        root = os.path.realpath(target)
        dir_times = []
        created_links = []
        own_links = set()
        new_dirs = []
        stream_written = 0

        def _under_new_dir(path):
            return any(path == d or path.startswith(d + os.sep) for d in new_dirs)

        def _first_missing_component(parent_path):
            rel_p = os.path.relpath(parent_path, root)
            if rel_p in (".", "") or rel_p.startswith(".."):
                return None
            cur = root
            for seg in rel_p.split(os.sep):
                cur = os.path.join(cur, seg)
                if os.path.islink(cur):
                    if cur not in own_links:
                        raise ArchiveError("leads outside the destination, skipped")
                    cur = os.path.realpath(cur)
                    if not _inside(root, cur):
                        raise ArchiveError("leads outside the destination, skipped")
                if not os.path.lexists(cur):
                    return cur
            return None

        for e in entries:
            job._check()
            job.done = expect = max(job.done, 0)
            expect += e.size                   # where the byte counter stands after this entry,
            if e.name is None:                 # whatever happens to it
                if e.reason:
                    job.errors.append("%s: not extracted, %s" % (e.raw[:120], e.reason))
                job.done = expect
                continue
            rel = e.name
            if strip:
                if rel == strip:
                    continue
                if rel.startswith(strip + "/"):
                    rel = rel[len(strip) + 1:]
            dst = os.path.join(root, rel)
            base = os.path.basename(dst)
            try:
                if e.special:
                    raise ArchiveError("not a file or folder, skipped")
                if getattr(e.info, "islnk", lambda: False)():
                    ln = e.info.linkname
                    safe_ln, _why = safe_name(ln)
                    if not ln or "\x00" in ln or not safe_ln or not _inside(root, os.path.join(root, safe_ln)):
                        raise ArchiveError("hard link to a file outside the archive, skipped")
                parent = dst if e.is_dir else os.path.dirname(dst)
                made = parent
                while not os.path.lexists(made):
                    made = os.path.dirname(made)
                if not _inside(root, made):
                    raise ArchiveError("leads outside the destination, skipped")
                first_missing = _first_missing_component(parent)
                os.makedirs(parent, exist_ok=True)
                if not _inside(root, parent) or (os.path.islink(parent) and parent not in own_links) or not os.path.isdir(parent):
                    raise ArchiveError("leads outside the destination, skipped")
                if first_missing and os.path.lexists(first_missing) and not _under_new_dir(first_missing):
                    new_dirs.append(first_missing)
                    if created_out is not None:
                        created_out.append(first_missing)
                if e.is_dir:
                    if e.mtime:
                        dir_times.append((dst, e.mtime))
                    continue
                existed = os.path.lexists(dst)
                if existed:
                    if os.path.isdir(dst) and not os.path.islink(dst):
                        raise ArchiveError("a folder with this name is in the way")
                    virt = src + "/" + e.name
                    VIRTUAL[virt] = (e.size, e.mtime)
                    try:
                        choice = job._ask(virt, dst)
                    finally:
                        VIRTUAL.pop(virt, None)
                    if choice == "skip":
                        job.items_done += 1
                        continue
                    if choice == "keep":
                        dst = _unique(os.path.dirname(dst), base)
                        existed = False
                if e.is_link:
                    to = z.link_target(e, pwd_b)
                    if not to or "\x00" in to or os.path.isabs(to) or re.match(r"^[A-Za-z]:", to):
                        raise ArchiveError("link pointing outside the archive, skipped")
                    real_parent = os.path.realpath(parent)
                    if not _inside(root, real_parent):
                        raise ArchiveError("leads outside the destination, skipped")
                    rel_parent = os.path.relpath(real_parent, root)
                    cur_parts = [] if rel_parent == "." else rel_parent.split(os.sep)
                    for seg in to.replace("\\", "/").split("/"):
                        if seg in ("", "."):
                            continue
                        if seg == "..":
                            if not cur_parts:
                                raise ArchiveError("link pointing outside the archive, skipped")
                            cur_parts.pop()
                        else:
                            cur_parts.append(seg)
                    real_target = os.path.realpath(os.path.join(real_parent, to))
                    if not _inside(root, real_target):
                        raise ArchiveError("link pointing outside the archive, skipped")
                    part = _part_name(dst)
                    if os.path.lexists(part):
                        os.unlink(part)
                    os.symlink(to, part)
                    os.replace(part, dst)
                    created_links.append((dst, e.name))
                    own_links.add(dst)
                    if created_out is not None and not existed and not _under_new_dir(dst):
                        created_out.append(dst)
                    job.items_done += 1
                    continue
                part = _part_name(dst)
                try:
                    if os.path.lexists(part):
                        os.unlink(part)
                    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
                    entry_written = 0
                    flushed_at = 0
                    with z.open(e, pwd_b) as f, os.fdopen(fd, "wb") as out:
                        out_fd = out.fileno()
                        while True:
                            job._check()
                            block = f.read(CHUNK)
                            if not block:
                                break
                            entry_written += len(block)
                            stream_written += len(block)
                            if e.size >= 0 and entry_written > e.size:
                                raise ArchiveError("entry grew beyond its declared size")
                            if stream_written > MAX_TOTAL_BYTES or (not allow_bomb and _is_bomb(stream_written, packed)):
                                raise _BombAbort("%s exceeded the decompression limit; extraction aborted" % label)
                            out.write(block)
                            if entry_written - flushed_at >= (32 << 20):
                                out.flush()
                                try:
                                    os.posix_fadvise(out_fd, flushed_at, entry_written - flushed_at,
                                                     os.POSIX_FADV_DONTNEED)
                                except OSError:
                                    pass
                                flushed_at = entry_written
                            job.done += len(block)
                            job._tick(base)
                        if entry_written >= (32 << 20):
                            out.flush()
                            try:
                                os.posix_fadvise(out_fd, 0, 0, os.POSIX_FADV_DONTNEED)
                            except OSError:
                                pass
                    if e.mtime:
                        os.utime(part, (e.mtime, e.mtime))
                    if e.mode:
                        os.chmod(part, (e.mode | 0o600) & 0o777)
                    os.replace(part, dst)
                    if created_out is not None and not existed and not _under_new_dir(dst):
                        created_out.append(dst)
                except BaseException:
                    try:
                        os.unlink(part)
                    except OSError:
                        pass
                    raise
                job.items_done += 1
                job._tick(base, True)
            except _BombAbort:
                raise
            except (ArchiveError, OSError, zipfile.BadZipFile, tarfile.TarError, zlib.error, EOFError,
                    ValueError, NotImplementedError) as ex:
                job.errors.append("%s: %s" % (e.name, ex))
            except RuntimeError as ex:          # zipfile: wrong or missing password
                job.errors.append("%s: %s" % (e.name, "wrong or missing password" if "assword" in str(ex) else ex))
            except Exception as ex:
                if type(ex).__name__ in ("LZMAError", "ZstdError"):
                    job.errors.append("%s: %s" % (e.name, ex))
                else:
                    raise
            finally:
                if not job.cancelled:
                    job.done = expect
        for lnk, ename in created_links:
            if os.path.islink(lnk) and not _inside(root, os.path.realpath(lnk)):
                try:
                    os.unlink(lnk)
                except OSError:
                    pass
                job.errors.append("%s: link pointing outside the archive, skipped" % ename)
        for path, mtime in reversed(dir_times):
            try:
                if os.path.isdir(path) and not os.path.islink(path) and _inside(root, path):
                    os.utime(path, (mtime, mtime))
            except OSError:
                pass
    finally:
        z.close()
    return label


extract_zip = extract


# ---------------------------------------------------------------------- creating

def _add_file(job, z, path, arc, st):
    zi = zipfile.ZipInfo.from_file(path, arc, strict_timestamps=False)
    ext = arc.rpartition(".")[2].lower()
    zi.compress_type = zipfile.ZIP_STORED if ext in PACKED_EXT or st.st_size < 64 else zipfile.ZIP_DEFLATED
    base = os.path.basename(arc)
    before = job.done
    try:
        with open(path, "rb") as f, z.open(zi, "w", force_zip64=st.st_size >= 0xFFFF0000) as out:
            while True:
                job._check()
                block = f.read(CHUNK)
                if not block:
                    break
                out.write(block)
                job.done += len(block)
                job._tick(base)
    except OSError:
        job.done = before + st.st_size
        raise
    job.items_done += 1


def create_zip(job, sources, dest):
    """Write `sources` (files and folders, named relative to their own parent folder) into the
    zip file `dest`.  The archive grows under a temporary name and gets its name at the end;
    a cancelled or failed job leaves nothing.  Returns dest."""
    folder = os.path.dirname(dest)
    part = _part_name(dest)
    own = {os.path.realpath(dest), os.path.realpath(part)}
    seen = set()

    def add(z, path, arc, depth=1):
        job._check()
        if depth > MAX_DEPTH:
            job.errors.append("%s: path too deep" % arc)
            return
        if os.path.realpath(path) in own and not os.path.islink(path):
            return
        if arc in seen:                       # two sources with the same name
            job.errors.append("%s: a second item with this name was left out" % arc)
            return
        seen.add(arc)
        try:
            st = os.lstat(path)
            if stat.S_ISLNK(st.st_mode):      # never followed: stored as the link it is
                zi = zipfile.ZipInfo(arc, time.localtime(max(st.st_mtime, 315532800))[:6])
                zi.create_system = 3
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                z.writestr(zi, os.readlink(path).encode("utf-8", "surrogateescape"))
                job.items_done += 1
            elif stat.S_ISDIR(st.st_mode):
                zi = zipfile.ZipInfo.from_file(path, arc, strict_timestamps=False)
                z.writestr(zi, b"")
                with os.scandir(path) as it:
                    names = sorted(x.name for x in it)
                for n in names:
                    add(z, os.path.join(path, n), arc + "/" + n, depth + 1)
            elif stat.S_ISREG(st.st_mode):
                _add_file(job, z, path, arc, st)
            else:
                raise OSError("not a regular file, left out")
        except OSError as ex:
            job.errors.append("%s: %s" % (arc, ex.strerror or ex))

    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, allowZip64=True, compresslevel=6) as z:
            for src in sources:
                src = src.rstrip("/") or "/"
                add(z, src, os.path.basename(src) or "root")
        if os.path.lexists(dest):
            dest = _unique(folder, os.path.basename(dest))
        os.replace(part, dest)
    except BaseException:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise
    return dest


def zip_name_for(paths, clicked=None):
    """Standard name for a new compressed folder: the name of the item that was right-clicked
    (a file loses its extension), with " (2)" ... when taken."""
    lead = clicked if clicked in paths else paths[0]
    stem = os.path.basename(lead.rstrip("/"))
    if not os.path.isdir(lead) or os.path.islink(lead):
        stem = os.path.splitext(stem)[0] or stem
    return _unique(os.path.dirname(lead.rstrip("/")), stem + ".zip")


# ---------------------------------------------------------------------- browsing

_LISTS = {}       # archive path -> ((mtime_ns, size), {folder inside: [(name, is_dir, size, packed, mtime)]})


def split_virtual(path):
    """("<archive>", "<path inside>") when `path` names something inside a zip file (the form
    the Explorer uses for entries of an open archive: "<archive>/<path inside>"), else None."""
    if not path or os.path.lexists(path):
        return None
    cur = path
    while True:
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent
        if is_native(cur) and os.path.isfile(cur):
            return cur, path[len(cur) + 1:].strip("/")
        if os.path.lexists(cur):
            return None


def folders_of(path):
    """{folder inside the archive ("" = top): its direct children}, read once per change of
    the file.  Folders that only exist as part of a file's path are listed too.
    Raises ArchiveError."""
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError as ex:
        raise ArchiveError("%s cannot be opened: %s" % (os.path.basename(path), ex.strerror or ex))
    hit = _LISTS.get(path)
    if hit and hit[0] == key:
        return hit[1]
    info = inspect(path)
    tree, seen = {"": []}, {}
    for e in info["entries"]:
        if e.name is None:
            continue
        parts = e.name.split("/")
        for depth in range(1, len(parts) + 1):
            sub = "/".join(parts[:depth])
            last = depth == len(parts)
            is_dir = e.is_dir or not last
            if sub in seen:
                if last and is_dir and e.mtime:          # the folder's own entry came later
                    seen[sub][4] = e.mtime
                continue
            row = [parts[depth - 1], is_dir, 0 if is_dir else e.size, 0 if is_dir else e.packed,
                   e.mtime if last else None, e.encrypted and last]
            seen[sub] = row
            tree.setdefault("/".join(parts[:depth - 1]), []).append(row)
            if is_dir:
                tree.setdefault(sub, [])
    if len(_LISTS) > 8:
        _LISTS.clear()
    _LISTS[path] = (key, tree)
    return tree


def trim_list_cache():
    """Drop cached archive directory listings when memory is trimmed."""
    _LISTS.clear()
