"""The font model of the Fonts folder: what is installed, where it comes from, and the four
things the folder changes (install, delete, hide, show). Standard library only (no Qt): the
command line, the window and the tests share it.

Where things live (all inside the user's own folders; nothing here writes outside them):
  user fonts     $XDG_DATA_HOME/fonts (= ~/.local/share/fonts), one folder per family;
                 ~/.fonts is read as a user folder too (older place), never written
  hidden fonts   $XDG_CONFIG_HOME/fontconfig/conf.d/60-nfua-fontmgr-hidden.conf: one
                 <rejectfont><glob>FILE</glob></rejectfont> per hidden file. fontconfig reads
                 that folder through /etc/fonts/conf.d/50-user.conf, so ~/.config/fontconfig/
                 fonts.conf is never touched (also not by an include line).
  trash          $XDG_DATA_HOME/Trash (the freedesktop.org home trash = the Recycle Bin of the
                 Explorer): deleted user fonts go there with a .trashinfo, restorable.
  cache          `fc-cache <the user font folder>` after an install or delete: only ever the
                 user's own folder, never `fc-cache -f` and never a system folder.

System fonts (every file outside the user folders) are read-only: `owners()` names the package
each came from (dpkg -S); uninstalling is Installed Programs' job.

Test switches: NFUA_FONTMGR_DPKG (a stand-in for dpkg), NFUA_FONTMGR_TEST=1 (refuse every write
when the user font folder or the trash is inside the REAL home from the password database).
"""

import datetime
import json
import os
import pwd
import re
import shutil
import struct
import subprocess
import tempfile
import urllib.parse
import zlib
from xml.sax.saxutils import escape

FONT_EXTS = (".ttf", ".otf", ".ttc", ".otc", ".woff2", ".woff")
HIDDEN_NAME = "60-nfua-fontmgr-hidden.conf"
SEP = "\x1f"
FIELDS = ("family[0]", "style[0]", "file", "index", "fontformat", "foundry", "decorative",
          "fontversion", "weight", "slant", "width", "spacing", "fullname[0]", "variable",
          "familylang", "family")
FC_FORMAT = SEP.join("%%{%s}" % f for f in FIELDS) + "\\n"


class Refused(Exception):
    """An operation that must not happen (a system file, a write into the real home in a test)."""


# ------------------------------------------------------------------------------ places
def data_home():
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")


def user_font_dir():
    return os.path.join(data_home(), "fonts")


def user_dirs():
    return [user_font_dir(), os.path.join(os.path.expanduser("~"), ".fonts")]


def hidden_file():
    return os.path.join(config_home(), "fontconfig", "conf.d", HIDDEN_NAME)


def old_hidden_files():
    """The include files the app wrote under its old names (60-<old name>-hidden.conf) that are
    still there. Their fonts count as hidden; the next Hide / Show writes the new file with all of
    them and removes these (two rule files would keep a shown font hidden)."""
    try:
        from nfua_common import apps
        olds = apps.names("nfua-fontmgr", "folder")[1:]
    except Exception:
        return []
    d = os.path.dirname(hidden_file())
    return [p for p in (os.path.join(d, "60-%s-hidden.conf" % o) for o in olds) if os.path.isfile(p)]


def trash_dir():
    return os.path.join(data_home(), "Trash")


def _real_home():
    return pwd.getpwuid(os.getuid()).pw_dir


def _inside(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def is_user_file(path):
    return any(_inside(path, d) for d in user_dirs())


def guard(*paths):
    """Tests run with NFUA_FONTMGR_TEST=1 (and a throwaway HOME, which may itself lie under the
    real ~/.cache): no write may land in the REAL font folders, fontconfig folder or trash."""
    if os.environ.get("NFUA_FONTMGR_TEST") != "1":
        return
    real = _real_home()
    if os.path.realpath(os.path.expanduser("~")) == os.path.realpath(real):
        raise Refused("test run with the real HOME: refusing every write")
    fenced = [os.path.join(real, x) for x in (".local/share/fonts", ".fonts", ".config/fontconfig",
                                              ".local/share/Trash", ".config/nfua/fontmgr")]
    for p in paths:
        if any(_inside(p, f) for f in fenced) or not _inside(p, os.path.expanduser("~")):
            raise Refused("test run: refusing to write %s (outside the throwaway HOME)" % p)


# ------------------------------------------------------------------------------ faces
class Face:
    """One face (style) of a font: one file, or one index of a collection file."""
    __slots__ = ("family", "style", "file", "index", "format", "foundry", "decorative", "version",
                 "weight", "slant", "width", "spacing", "fullname", "families", "hidden", "user")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def key(self):
        return (self.file, self.index)

    @property
    def name(self):
        """"Liberation Sans Bold Italic" (the face name the folder shows): family + style, "Regular" left out."""
        if not self.style or self.style.lower() in ("regular", "normal", "book", "roman"):
            return self.family
        return "%s %s" % (self.family, self.style)

    def version_text(self):
        if not self.version:
            return ""
        v = self.version / 65536.0
        return "Version %.2f" % v

    def sort_key(self):
        return (self.weight or 80, self.slant or 0, -(self.width or 100), self.style or "")

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}


def _num(v, default=None):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _parse_fc(text, hidden=False):
    faces = []
    for line in text.splitlines():
        p = line.split(SEP)
        if len(p) < len(FIELDS) or not p[0] or not p[2]:
            continue
        if p[13].strip().lower() == "true":          # the variable base face: its named
            continue                                 # instances are listed one by one
        fams = [x for x in p[15].split(",") if x]
        langs = p[14].split(",")
        family = p[0]
        if "en" in langs and len(langs) == len(fams):  # the English name when there is one
            family = fams[langs.index("en")]
        faces.append(Face(family=family, style=p[1] or "Regular", file=p[2], index=_num(p[3], 0),
                          format=p[4], foundry=p[5].strip(), decorative=p[6].lower() == "true",
                          version=_num(p[7], 0), weight=_num(p[8], 80), slant=_num(p[9], 0),
                          width=_num(p[10], 100), spacing=_num(p[11], 0), fullname=p[12],
                          families=fams, hidden=hidden, user=is_user_file(p[2])))
    return faces


def _run(argv, timeout=60, **kw):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, **kw)


def scan_file(path):
    """The faces in one font file (fc-scan), [] when it is not a font fontconfig can read."""
    try:
        r = _run(["fc-scan", "--format", FC_FORMAT, path], timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return _parse_fc(r.stdout) if r.returncode == 0 else []


def installed_faces():
    """Every face fontconfig offers now (the hidden ones are not among them)."""
    r = _run(["fc-list", "--format", FC_FORMAT])
    return _parse_fc(r.stdout)


def all_faces():
    """Installed faces plus the hidden ones (scanned from their files, marked hidden)."""
    faces = installed_faces()
    seen = {f.key for f in faces}
    for path in hidden_files():
        if os.path.exists(path):
            for f in scan_file(path):
                if f.key not in seen:
                    f.hidden = True
                    faces.append(f)
                    seen.add(f.key)
    return faces


class Family:
    def __init__(self, name):
        self.name = name
        self.faces = []

    @property
    def hidden(self):
        return bool(self.faces) and all(f.hidden for f in self.faces)

    @property
    def partly_hidden(self):
        return any(f.hidden for f in self.faces) and not self.hidden

    @property
    def user(self):
        return any(f.user for f in self.faces)

    @property
    def system(self):
        return any(not f.user for f in self.faces)

    @property
    def files(self):
        out = []
        for f in self.faces:
            if f.file not in out:
                out.append(f.file)
        return out

    def regular(self):
        """The face a tile shows: Regular when there is one, else the lightest upright."""
        for f in self.faces:
            if (f.style or "").lower() in ("regular", "normal", "book", "roman"):
                return f
        ups = [f for f in self.faces if not f.slant]
        return min(ups or self.faces, key=lambda f: abs((f.weight or 80) - 80))

    def styles(self):
        return [f.style for f in self.faces]


def families(faces=None):
    """{name: Family}, faces sorted Regular, Italic, Bold, ... in the order the folder lists them."""
    out = {}
    for f in faces if faces is not None else all_faces():
        out.setdefault(f.family, Family(f.family)).faces.append(f)
    for fam in out.values():
        fam.faces.sort(key=Face.sort_key)
        # the same file twice (a link such as a font package's sansi.ttf -> Sans_Italic.ttf):
        # shown once, under the real file's name; two real copies stay two faces
        best = {}
        for f in fam.faces:
            k = (os.path.realpath(f.file), f.index)
            if k not in best or (os.path.islink(best[k].file) and not os.path.islink(f.file)):
                best[k] = f
        keep = set(id(f) for f in best.values())
        fam.faces = [f for f in fam.faces if id(f) in keep]
    return out


def sorted_families(fams):
    return sorted(fams.values(), key=lambda f: f.name.casefold())


# ------------------------------------------------------------------------------ name table
NAME_IDS = {0: "copyright", 1: "family", 2: "subfamily", 3: "unique", 4: "full", 5: "version",
            6: "postscript", 7: "trademark", 8: "manufacturer", 9: "designer", 10: "description",
            11: "vendor_url", 12: "designer_url", 13: "license", 16: "typo_family",
            17: "typo_subfamily"}


def _sfnt_tables(read, offset):
    n = struct.unpack(">H", read(offset + 4, 2))[0]
    tables = {}
    blob = read(offset + 12, 16 * n)
    for i in range(n):
        t, _chk, off, length = struct.unpack(">4sIII", blob[16 * i:16 * i + 16])
        tables[t.decode("latin-1")] = (off, length)
    return tables


def _woff_tables(read):
    n = struct.unpack(">H", read(12, 2))[0]
    tables = {}
    blob = read(44, 20 * n)
    for i in range(n):
        t, off, comp, orig, _chk = struct.unpack(">4sIIII", blob[20 * i:20 * i + 20])
        tables[t.decode("latin-1")] = (off, comp, orig)
    return tables


def _decode_name(platform, encoding, raw):
    if platform in (0, 3):
        return raw.decode("utf-16-be", "replace")
    if platform == 1 and encoding == 0:
        return raw.decode("mac_roman", "replace")
    return raw.decode("latin-1", "replace")


def _parse_name(blob):
    _fmt, count, strings = struct.unpack(">HHH", blob[:6])
    best = {}
    for i in range(count):
        rec = 6 + 12 * i
        plat, enc, lang, nid, length, off = struct.unpack(">HHHHHH", blob[rec:rec + 12])
        if nid not in NAME_IDS:
            continue
        # preference: platform 3 US English, platform 3 any English, platform 1 English, anything
        rank = 0 if (plat == 3 and lang == 0x409) else 1 if (plat == 3 and lang & 0xff == 9) \
            else 2 if (plat == 1 and lang == 0) else 3 if plat == 0 else 4
        raw = blob[strings + off:strings + off + length]
        if nid not in best or rank < best[nid][0]:
            best[nid] = (rank, _decode_name(plat, enc, raw).strip("\x00 "))
    return {NAME_IDS[k]: v for k, (r, v) in best.items() if v}


def _fstype_text(v):
    if v is None:
        return ""
    if v & 0x0002:
        return "Restricted"
    if v & 0x0004:
        return "Preview/Print"
    if v & 0x0008:
        return "Editable"
    return "Installable"


_INFO = {}


def font_info(path, index=0):
    """Name-table texts (copyright, version, designer, manufacturer, ...) and the OS/2
    embedding rights of one face. TrueType / OpenType / collections / WOFF; WOFF2 is brotli
    and gives {} here (the window then shows what fontconfig knows). Reads only the tables it
    needs (a CJK collection is 20 MB); cached by file signature."""
    try:
        st = os.stat(path)
    except OSError:
        return {}
    ck = (path, index, st.st_mtime_ns, st.st_size)
    if ck in _INFO:
        return _INFO[ck]
    try:
        fh = open(path, "rb")
    except OSError:
        return {}
    try:
        def read(off, n):
            fh.seek(off)
            b = fh.read(n)
            if len(b) < n:
                raise ValueError("short read")
            return b
        head = read(0, 4)
        if head == b"wOFF":
            t = _woff_tables(read)

            def table(tag):
                if tag not in t:
                    return None
                off, comp, orig = t[tag]
                if comp > (16 << 20) or orig > (16 << 20):
                    raise ValueError("table too large")
                raw = read(off, comp)
                if comp != orig:
                    dc = zlib.decompressobj()
                    data = dc.decompress(raw, orig + 1)
                    if len(data) != orig or not dc.eof or dc.unconsumed_tail:
                        raise ValueError("bad woff zlib length")
                    return data
                return raw
        else:
            base = 0
            if head == b"ttcf":
                n = struct.unpack(">I", read(8, 4))[0]
                i = (index or 0) & 0xffff
                i = i if i < n else 0
                base = struct.unpack(">I", read(12 + 4 * i, 4))[0]
            elif head not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"):
                _INFO[ck] = {}
                return {}
            t = _sfnt_tables(read, base)

            def table(tag):
                if tag not in t:
                    return None
                off, length = t[tag]
                return read(off, min(length, 4 << 20))
        info = {}
        blob = table("name")
        if blob:
            info.update(_parse_name(blob))
        if "OS/2" in t:
            os2 = table("OS/2")
            if os2 and len(os2) >= 10:
                info["fstype"] = struct.unpack(">H", os2[8:10])[0]
                info["embedding"] = _fstype_text(info["fstype"])
        info["outlines"] = "CFF" if ("CFF " in t or "CFF2" in t) else "TrueType" if "glyf" in t else ""
        info["signed"] = "DSIG" in t
        info["layout"] = "GSUB" in t or "GPOS" in t
    except (struct.error, zlib.error, IndexError, ValueError, OSError):
        info = {}
    finally:
        fh.close()
    _INFO[ck] = info
    return info


def designer(face, info=None):
    info = info if info is not None else font_info(face.file, face.index)
    return info.get("designer") or info.get("manufacturer") or (face.foundry if face.foundry not in ("", "unknown", "UKWN") else "")


def kind_text(info, path):
    """The viewer's kind line: "OpenType Layout, Digitally Signed, TrueType Outlines"."""
    bits = []
    if info.get("layout"):
        bits.append("OpenType Layout")
    if info.get("signed"):
        bits.append("Digitally Signed")
    if info.get("outlines") == "TrueType":
        bits.append("TrueType Outlines")
    elif info.get("outlines") == "CFF":
        bits.append("PostScript Outlines")
    if not bits:
        bits.append({".woff2": "WOFF2 web font", ".woff": "WOFF web font"}.get(
            os.path.splitext(path)[1].lower(), "Font file"))
    return ", ".join(bits)


def category(face):
    """The Category column: Text, Display or Symbol."""
    langs_text = (face.family or "").lower()
    if any(w in langs_text for w in ("symbol", "dingbat", "emoji", "webdings", "wingdings", "icons", "assets")):
        return "Symbol"
    if face.decorative:
        return "Display"
    return "Text"


# ------------------------------------------------------------------------------ packages
def owners(paths):
    """{path: package or None} for system font files, read-only (`dpkg -S`; one call)."""
    paths = [p for p in dict.fromkeys(paths) if p]
    out = {p: None for p in paths}
    if not paths:
        return out
    cmd = os.environ.get("NFUA_FONTMGR_DPKG") or "dpkg"
    look = {}
    for p in paths:
        look[p] = p
        rp = os.path.realpath(p)
        if rp != p:
            look[rp] = p
    try:
        r = _run([cmd, "-S"] + list(look), timeout=30, env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired):
        return out
    for line in r.stdout.splitlines():
        if line.startswith("diversion ") or ": " not in line:
            continue
        pkgs, path = line.split(": ", 1)
        if path in look and out.get(look[path]) is None:
            out[look[path]] = pkgs.split(",")[0].strip().split(":")[0]
    missing = [p for p in paths if out[p] is None]
    if missing:                               # fonts a package's setup script put there
        scripts = script_owners()             # (a package whose setup script downloads its fonts)
        for p in missing:
            d = os.path.dirname(os.path.realpath(p))
            out[p] = scripts.get(d)
    return out


_SCRIPT_OWNERS = {}


def script_owners():
    """{font folder: package} for folders named in a package's postinst (read-only, cached)."""
    if "map" in _SCRIPT_OWNERS:
        return _SCRIPT_OWNERS["map"]
    found = {}
    info = os.environ.get("NFUA_FONTMGR_DPKG_INFO") or "/var/lib/dpkg/info"
    try:
        names = sorted(os.listdir(info))
    except OSError:
        names = []
    for n in names:
        if not n.endswith(".postinst"):
            continue
        try:
            with open(os.path.join(info, n), encoding="utf-8", errors="replace") as f:
                text = f.read(200000)
        except OSError:
            continue
        for m in re.findall(r"(/usr/(?:local/)?share/fonts/[A-Za-z0-9_./+-]+)", text):
            m = m.rstrip("/.")
            if m.count("/") >= 5 and m not in found:   # a folder of its own, not truetype/ itself
                found[m] = n[:-len(".postinst")].split(":")[0]
    _SCRIPT_OWNERS["map"] = found
    return found


def package_by_script(path, package):
    return script_owners().get(os.path.dirname(os.path.realpath(path))) == package


def delete_reason(face_or_path, package=None):
    """Why a system font cannot be deleted here, in plain words."""
    path = face_or_path.file if isinstance(face_or_path, Face) else face_or_path
    if package and package_by_script(path, package):
        return ("It is a system font installed by the package \u201c%s\u201d. System fonts are "
                "read-only here; to remove it, uninstall that package in Installed Programs." % package)
    if package:
        return ("It is a system font from the package “%s”. System fonts are read-only "
                "here; to remove it, uninstall that package in Installed Programs." % package)
    return ("It is a system font (%s), outside your own font folder. System fonts are read-only "
            "here." % os.path.dirname(path))


# ------------------------------------------------------------------------------ hide / show
def hidden_files(path=None):
    if path is None:
        out = []
        for p in [hidden_file()] + old_hidden_files():
            out.extend(x for x in hidden_files(p) if x not in out)
        return out
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        from xml.sax.saxutils import unescape
        return [unescape(m) for m in re.findall(r"<glob>(.*?)</glob>", text)]
    out = []
    for g in root.findall(".//rejectfont/glob"):
        if g.text:
            out.append(g.text)
    for s in root.findall(".//rejectfont/pattern/patelt[@name='file']/string"):
        if s.text:
            out.append(s.text)
    return out


HIDDEN_HEAD = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<!-- Written by nfua-fontmgr (Fonts folder: Hide / Show). Each entry is one hidden font
     file: programs started after the change do not see it. Remove this file (or use
     Font settings > Restore default font settings) to show every font again. -->
<fontconfig>
"""


def write_hidden(paths):
    """Write the include file with exactly these hidden files (atomic); removes it when empty."""
    path = hidden_file()
    olds = old_hidden_files()
    guard(path, *olds)
    for old in olds:
        os.unlink(old)
    paths = sorted(dict.fromkeys(paths))
    if not paths:
        if os.path.exists(path):
            os.unlink(path)
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    body = HIDDEN_HEAD + " <selectfont>\n  <rejectfont>\n"
    for p in paths:
        if any(c in p for c in "*?[]"):
            body += '   <pattern><patelt name="file"><string>%s</string></patelt></pattern>\n' % escape(p)
        else:
            body += "   <glob>%s</glob>\n" % escape(p)
    body += "  </rejectfont>\n </selectfont>\n</fontconfig>\n"
    fd, tmp = tempfile.mkstemp(prefix=".nfua-fontmgr-", dir=os.path.dirname(path))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path


def aliases(paths):
    """These files plus every other name fontconfig lists for the same file (links such as
    sansi.ttf -> Sans_Italic.ttf): a rejected file must not come back under another name."""
    want = {os.path.realpath(p) for p in paths}
    out = list(paths)
    for f in installed_faces():
        if os.path.realpath(f.file) in want and f.file not in out:
            out.append(f.file)
    return out


def hide(paths):
    now = hidden_files()
    write_hidden(now + [p for p in aliases(paths) if p not in now])


def show(paths):
    real = {os.path.realpath(p) for p in paths}
    drop = set(paths) | {p for p in hidden_files() if os.path.realpath(p) in real}
    write_hidden([p for p in hidden_files() if p not in drop])


def show_all():
    write_hidden([])


# ------------------------------------------------------------------------------ install
def font_files(paths):
    """The font files among these paths (folders are walked), in a stable order."""
    out = []
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs.sort()
                for n in sorted(files):
                    if n.lower().endswith(FONT_EXTS):
                        out.append(os.path.join(root, n))
        elif os.path.isfile(p):
            out.append(p)
    return list(dict.fromkeys(out))


def safe_folder_name(name):
    name = re.sub(r"[/\x00]", "_", name).strip(" .") or "Font"
    return name[:120]


class Plan:
    """What installing one file means: where it goes and what it would replace."""

    def __init__(self, src):
        self.src = src
        self.faces = scan_file(src)
        self.family = self.faces[0].family if self.faces else None
        self.name = ("%s (%s)" % (self.faces[0].name, kind_name(src))) if self.faces else os.path.basename(src)
        self.dest = os.path.join(user_font_dir(), safe_folder_name(self.family or "Font"),
                                 os.path.basename(src)) if self.faces else None
        self.conflict = None          # None / "user" (same face or file in the user folder) / "system"
        self.existing = []            # the faces it would duplicate
        self.decision = None          # "install" / "replace" / "skip"
        self.result = None
        self.error = None

    @property
    def valid(self):
        return bool(self.faces)


def kind_name(path):
    ext = os.path.splitext(path)[1].lower()
    return {".otf": "OpenType", ".ttc": "TrueType", ".otc": "OpenType", ".woff2": "WOFF2",
            ".woff": "WOFF"}.get(ext, "TrueType")


def _norm(path):
    return os.path.normpath(os.path.abspath(path))


def _unique_dest(pl, claimed, user_dup_paths):
    """Disambiguate pl.dest when another style/font already claims or occupies that filename."""
    cand = pl.dest
    c_norm = _norm(cand)
    if c_norm not in claimed and (not os.path.lexists(cand) or c_norm in user_dup_paths):
        return cand
    folder = os.path.dirname(cand)
    stem, ext = os.path.splitext(os.path.basename(cand))
    style = re.sub(r"[/\x00\\]", "_", (pl.faces[0].style or "Style")).strip(" .") or "Style"
    style_tag = re.sub(r"\s+", "-", style)[:40]
    for suffix in [style_tag] + ["%s-%d" % (style_tag, n) for n in range(2, 1000)]:
        alt = os.path.join(folder, "%s-%s%s" % (stem, suffix, ext))
        a_norm = _norm(alt)
        if a_norm not in claimed and (not os.path.lexists(alt) or a_norm in user_dup_paths):
            return alt
    return cand


def plan_install(paths, faces=None):
    """One Plan per font file, with its duplicates found (same family + style, or a file of
    the same name already in the destination)."""
    faces = faces if faces is not None else all_faces()
    by_name = {}
    for f in faces:
        by_name.setdefault((f.family.casefold(), (f.style or "").casefold()), []).append(f)
    plans = []
    claimed = set()
    for src in font_files(paths):
        pl = Plan(src)
        if pl.valid:
            if os.path.realpath(src) in (os.path.realpath(f.file) for f in faces) or \
                    _inside(src, user_font_dir()):
                pl.conflict, pl.existing = "self", [f for f in faces if os.path.realpath(f.file) == os.path.realpath(src)]
            else:
                dup = []
                for nf in pl.faces:
                    dup += by_name.get((nf.family.casefold(), (nf.style or "").casefold()), [])
                user_dup_paths = {_norm(f.file) for f in dup if f.user} | {os.path.realpath(f.file) for f in dup if f.user}
                pl.dest = _unique_dest(pl, claimed, user_dup_paths)
                claimed.add(_norm(pl.dest))
                if os.path.exists(pl.dest) and _norm(pl.dest) not in user_dup_paths:
                    dup += [f for f in faces if os.path.realpath(f.file) == os.path.realpath(pl.dest)] or \
                        [Face(family=pl.family, style="", file=pl.dest, index=0, user=True)]
                if dup:
                    pl.existing = list({id(f): f for f in dup}.values())
                    pl.conflict = "user" if any(f.user for f in pl.existing) else "system"
        plans.append(pl)
    return plans


def install(plans, cache=True):
    """Carry out the plans (each needs .decision: install / replace / skip). Copies into the
    user font folder, then one `fc-cache` of that folder. Returns the plans with .result
    ("installed", "replaced", "skipped", "invalid", "error")."""
    root = user_font_dir()
    guard(root)
    changed = False
    for pl in plans:
        if not pl.valid:
            pl.result, pl.error = "invalid", "The file “%s” does not appear to be a valid font." % os.path.basename(pl.src)
            continue
        if pl.conflict == "self":
            pl.result = "skipped"
            continue
        d = pl.decision or ("install" if not pl.conflict else "skip")
        if d == "skip":
            pl.result = "skipped"
            continue
        try:
            dest = pl.dest
            if d == "replace":                    # replace the user copies of these faces
                for f in pl.existing:            # the old copy goes to the Recycle Bin first
                    if f.user and os.path.exists(f.file) and not os.path.islink(f.file):
                        guard(f.file)
                        _trash(f.file)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".install-", dir=os.path.dirname(dest))
            os.close(fd)
            shutil.copyfile(pl.src, tmp)
            os.chmod(tmp, 0o644)
            os.replace(tmp, dest)
            pl.result = "replaced" if d == "replace" else "installed"
            changed = True
        except (OSError, Refused) as e:
            pl.result, pl.error = "error", str(e)
    if changed and cache:
        rebuild_cache()
    return plans


def rebuild_cache():
    """`fc-cache` of the user font folder only."""
    root = user_font_dir()
    guard(root)
    if not os.path.isdir(root):
        return 0
    try:
        return _run(["fc-cache", root], timeout=120).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 1


# ------------------------------------------------------------------------------ delete
def _trash(path):
    """Move one file into the home trash (freedesktop.org spec) and return its new path."""
    guard(path)
    tdir = trash_dir()
    guard(tdir)
    files, info = os.path.join(tdir, "files"), os.path.join(tdir, "info")
    os.makedirs(files, exist_ok=True)
    os.makedirs(info, exist_ok=True)
    base = os.path.basename(path)
    stem, ext = os.path.splitext(base)
    n = 1
    name = base
    while True:
        try:
            fd = os.open(os.path.join(info, name + ".trashinfo"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            n += 1
            name = "%s.%d%s" % (stem, n, ext)
    with os.fdopen(fd, "w") as f:
        f.write("[Trash Info]\nPath=%s\nDeletionDate=%s\n" % (
            urllib.parse.quote_from_bytes(os.fsencode(os.path.abspath(path)), safe=b"/"),
            datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")))
    dest = os.path.join(files, name)
    try:
        os.rename(path, dest)
    except OSError:
        shutil.move(path, dest)
    return dest


def delete(files):
    """Move user font files to the trash; system files raise Refused (nothing is moved).
    Empty family folders are removed, the hidden list forgets them, one fc-cache."""
    files = list(dict.fromkeys(files))
    sys_files = [p for p in files if not is_user_file(p)]
    if sys_files:
        raise Refused("system font files are read-only: %s" % ", ".join(sys_files))
    root = user_font_dir()
    guard(root)
    moved = []
    for p in files:
        if os.path.exists(p):
            moved.append((p, _trash(p)))
            d = os.path.dirname(p)
            while _inside(d, root) and os.path.realpath(d) != os.path.realpath(root):
                try:
                    os.rmdir(d)                      # only when empty
                except OSError:
                    break
                d = os.path.dirname(d)
    hid = hidden_files()
    if any(p in hid for p in files):
        write_hidden([p for p in hid if p not in files])
    if moved:
        rebuild_cache()
    return moved


# ------------------------------------------------------------------------------ status
def summary():
    fams = families()
    faces = [f for fam in fams.values() for f in fam.faces]
    return {"families": len(fams), "faces": len(faces),
            "user_files": len({f.file for f in faces if f.user}),
            "system_files": len({f.file for f in faces if not f.user}),
            "hidden_files": len(hidden_files()), "hidden_file": hidden_file(),
            "user_font_dir": user_font_dir()}


if __name__ == "__main__":
    print(json.dumps(summary(), indent=1))
