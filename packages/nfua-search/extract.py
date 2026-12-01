"""What kind of thing a file is, whether its text may be read, and how to read it.

Reading is strictly read-only: files are opened O_RDONLY | O_NOATIME (the access time is not even
touched where the kernel allows it) and the helper programs (pdftotext, catdoc) get the bytes on
their standard input, so they never open anything in the user's folders themselves.

Secrets: a file whose NAME looks like keys or passwords is listed by name only, its content is
never read.  A file whose CONTENT is a key (private key block, a file of tokens) is dropped whole.
Inside ordinary documents, things that look like credentials (URL passwords, API tokens,
"password = ..." values) are cut out before the text reaches the index.
"""
import html
import os
import re
import shutil
import stat
import subprocess
import zipfile

from textutil import split_words

import db

# ------------------------------------------------------------------------------ kinds

PICTURE_EXT = {"png", "jpg", "jpeg", "gif", "bmp", "webp", "tif", "tiff", "ico", "svg", "heic", "heif", "avif",
               "jfif", "jxl", "psd", "raw", "cr2", "cr3", "nef", "arw", "dng", "orf", "rw2", "xcf", "tga", "exr",
               "qoi", "jp2", "apng"}
VIDEO_EXT = {"mp4", "mkv", "avi", "mov", "webm", "wmv", "flv", "m4v", "mpg", "mpeg", "ts", "m2ts", "mts", "3gp",
             "vob", "ogv", "divx", "rm", "rmvb", "asf", "f4v"}
MUSIC_EXT = {"mp3", "flac", "wav", "ogg", "m4a", "aac", "wma", "opus", "aiff", "aif", "mid", "midi", "ape", "wv",
             "mka", "ac3", "dts", "amr"}
ARCHIVE_EXT = {"zip", "7z", "rar", "tar", "gz", "bz2", "xz", "zst", "tgz", "tbz2", "txz", "iso", "img", "cab",
               "lz", "lzma", "lz4", "deb", "rpm", "apk", "jar", "war", "dmg", "vhd", "vhdx", "vdi", "vmdk", "qcow2"}
DOC_EXT = {"pdf", "doc", "docx", "docm", "dot", "dotx", "odt", "ott", "rtf", "txt", "md", "markdown", "rst", "tex",
           "xls", "xlsx", "xlsm", "xlsb", "ods", "csv", "tsv", "ppt", "pptx", "pps", "ppsx", "odp", "epub", "fb2",
           "djvu", "djv", "mobi", "azw", "azw3", "xps", "oxps", "chm", "one", "pages", "numbers",
           "org", "adoc", "odg", "vsd", "vsdx", "pub", "msg", "eml", "html", "htm", "mht", "mhtml"}
PROGRAM_EXT = {"exe", "msi", "appimage", "run", "com", "scr", "desktop", "lnk"}
CODE_EXT = {"py", "pyw", "js", "mjs", "cjs", "ts_", "tsx", "jsx", "c", "h", "cc", "cpp", "cxx", "hpp", "hh", "cs",
            "java", "kt", "go", "rs", "rb", "php", "pl", "pm", "lua", "bash", "zsh", "fish", "vbs", "sql", "r",
            "swift", "dart", "scala", "hs", "ml", "clj", "ex", "exs", "erl", "asm", "ino", "glsl", "hlsl", "css",
            "scss", "less", "vue", "svelte", "qml", "cmake", "mk", "gradle", "tf", "nix", "el", "vim", "gd", "qss",
            "ipynb", "patch", "diff", "ahk", "au3", "nsi", "iss", "sh", "ps1", "bat", "cmd",
            # configuration and data text: found in All, not listed under Documents
            "json", "jsonl", "xml", "yml", "yaml", "ini", "cfg", "conf", "toml", "srt", "log", "nfo", "reg",
            "service", "timer", "rules", "m3u", "m3u8", "cue"}


def ext_of(name):
    i = name.rfind(".")
    return name[i + 1:].lower() if i > 0 else ""


def kind_of(name, is_dir):
    if is_dir:
        return db.K_FOLDER
    e = ext_of(name)
    if not e:
        return db.K_OTHER
    if e in PICTURE_EXT:
        return db.K_PICTURE
    if e in VIDEO_EXT:
        return db.K_VIDEO
    if e in MUSIC_EXT:
        return db.K_MUSIC
    if e in DOC_EXT:
        return db.K_DOC
    if e in CODE_EXT:
        return db.K_CODE
    if e in PROGRAM_EXT:
        return db.K_PROGRAM
    if e in ARCHIVE_EXT:
        return db.K_ARCHIVE
    return db.K_OTHER


# ------------------------------------------------------------------------------ secrets by name

_SECRET_WORDS = {
    "password", "passwords", "passwd", "passwort", "pwd", "pwds", "secret", "secrets", "credential", "credentials",
    "creds", "token", "tokens", "apikey", "apikeys", "key", "keys", "keyfile", "privatekey", "privkey",
    "serials", "wallet", "wallets", "mnemonic", "2fa", "otp", "totp", "htpasswd", "netrc", "pgpass", "keystore",
    "keyring", "keyrings", "autounlock",
    "пароль", "паролі", "пароли", "ключ", "ключі", "ключи", "секрет", "токен", "гаманець", "кошелек",
}
_SECRET_PAIRS = [({"recovery", "backup", "rescue", "restore"}, {"code", "codes", "key", "keys", "phrase", "words"}),
                 ({"api", "access", "auth", "private", "license", "licence", "product", "activation", "ssh", "gpg",
                   "pgp", "encryption", "signing", "master"}, {"key", "keys", "token", "tokens", "secret"}),
                 ({"client", "service"}, {"secret", "account"}),
                 ({"seed", "seeds"}, {"phrase", "words", "backup"}),
                 ({"login", "logins"}, {"data", "info", "details"})]
_SECRET_EXT = {"pem", "key", "p12", "pfx", "p8", "jks", "keystore", "kdbx", "kdb", "gpg", "pgp", "asc", "ovpn", "ppk",
               "wallet", "keyring", "agekey", "age", "token", "secret", "secrets", "crt_", "der", "p7b", "pk8", "jwk",
               "jwks", "rdp", "kwallet", "psafe3", "1pif", "opvault", "enc", "vault", "htpasswd", "pkcs12", "cer_"}
_SECRET_NAMES = re.compile(
    r"^(id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|authorized_keys|known_hosts|wallet\.dat|\.env(\..*)?|\.netrc|\.pgpass|"
    r"\.git-credentials|\.npmrc|\.pypirc|\.htpasswd|\.my\.cnf|credentials(\.json|\.ya?ml|\.xml|\.txt)?|"
    r"secrets?\.(json|ya?ml|toml|txt|env)|client_secret.*\.json|service[-_]?account.*\.json|logins\.json|"
    r"key[34]\.db|cert9\.db|login data|cookies(\.sqlite|\.txt)?|web data|rclone\.conf|\.s3cfg|\.boto|"
    r"hosts\.ya?ml|wg\d*\.conf|.*\.kdbx?|.*_(rsa|dsa|ecdsa|ed25519)|master\.passwd|token|seed\.txt|"
    r"g?shadow-?)$", re.I)


def secret_name(name):
    """True when the file name suggests keys / passwords: its content must never be read."""
    if _SECRET_NAMES.match(name):
        return True
    e = ext_of(name)
    if e in _SECRET_EXT:
        return True
    words = set(split_words(name))
    if words & _SECRET_WORDS:
        return True
    for a, b in _SECRET_PAIRS:
        if words & a and words & b:
            return True
    return False


# ------------------------------------------------------------------------------ secrets in text

_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z0-9 ]*(PRIVATE KEY|PGP MESSAGE|PGP PRIVATE KEY BLOCK|CERTIFICATE REQUEST|"
                        r"ENCRYPTED)[A-Z0-9 ]*-----|PuTTY-User-Key-File-\d|^\$ANSIBLE_VAULT;|^age-encryption\.org/",
                        re.M)
_REDACT = [
    # scheme://user:password@host  ->  keep scheme and host
    (re.compile(r"\b([a-z][a-z0-9+.\-]{1,15}://)[^\s/:@'\"<>]{1,64}:[^\s/@'\"<>]{1,128}@", re.I), r"\1"),
    # well known token shapes
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{24,}|"
                r"xox[abposr]-[A-Za-z0-9\-]{10,}|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{35}|"
                r"ya29\.[0-9A-Za-z_\-]{20,}|glpat-[0-9A-Za-z_\-]{20,}|hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{36}|"
                r"pypi-[A-Za-z0-9_\-]{40,}|dop_v1_[a-f0-9]{64}|SG\.[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}|"
                r"\d{8,10}:AA[A-Za-z0-9_\-]{33}|"                                   # Telegram bot token
                r"eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,})"), " "),   # JWT
    # password = value / "api_key": "value" / token: value  (the value goes, the label stays)
    (re.compile(r"(?i)\b((?:pass(?:word|wd|phrase)?|pwd|secret|token|api[-_ ]?key|apikey|access[-_ ]?key|auth(?:orization)?|"
                r"bearer|private[-_ ]?key|client[-_ ]?secret|пароль|ключ|токен)[\w \-]{0,24}[\"']?\s*[:=]\s*)"
                r"(\"[^\"\n]{1,200}\"|'[^'\n]{1,200}'|\S{1,200})"), r"\1"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9+/_\-=.]{16,}"), r"\1"),
    # long random-looking strings (hex ≥ 32, base64-ish ≥ 40 with mixed classes)
    (re.compile(r"\b[a-fA-F0-9]{32,}\b"), " "),
    (re.compile(r"(?<![A-Za-z0-9+_\-])(?=[A-Za-z0-9+_\-]*[0-9])(?=[A-Za-z0-9+_\-]*[a-z])(?=[A-Za-z0-9+_\-]*[A-Z])"
                r"[A-Za-z0-9+_\-]{40,}={0,2}"), " "),
]


def scrub(text):
    """(clean text, number of cut-outs), or (None, 0) when the whole file is a key / secret store."""
    if _KEY_BLOCK.search(text[:20000]) or _KEY_BLOCK.search(text[-4000:]):
        return None, 0
    n = 0
    for rx, rep in _REDACT:
        text, k = rx.subn(rep, text)
        n += k
    return text, n


# ------------------------------------------------------------------------------ reading files

O_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
O_NOATIME = getattr(os, "O_NOATIME", 0)


def open_ro(path):
    """Read-only fd of a regular file; never follows a link, never blocks on a pipe, leaves atime alone."""
    try:
        fd = os.open(path, O_FLAGS | O_NOATIME)
    except PermissionError:
        fd = os.open(path, O_FLAGS)          # O_NOATIME needs ownership
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a regular file")
        return fd, st
    except BaseException:
        os.close(fd)
        raise


def read_head(fd, limit):
    chunks, got = [], 0
    while got < limit:
        b = os.read(fd, min(1 << 20, limit - got))
        if not b:
            break
        chunks.append(b)
        got += len(b)
    return b"".join(chunks)


def decode_text(data):
    """bytes -> str, or None when it is not text."""
    if not data:
        return ""
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:].decode("utf-8", "replace")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    head = data[:8192]
    if b"\x00" in head:
        if head.count(b"\x00") > len(head) // 4 and len(head) > 8:      # UTF-16 without a mark
            try:
                return data.decode("utf-16-le" if head[1:2] == b"\x00" else "utf-16-be")
            except UnicodeDecodeError:
                return None
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.start > len(data) - 4:                    # cut in the middle of a character
            return data[:e.start].decode("utf-8", "replace")
    ctrl = sum(1 for b in head if b < 9 or 13 < b < 32)
    if ctrl > len(head) // 50:
        return None
    try:
        return data.decode("cp1251")                   # old Ukrainian / Russian text files
    except UnicodeDecodeError:
        return data.decode("latin-1")


_TAG = re.compile(r"<[^>]{0,2000}>")
_SCRIPT = re.compile(r"(?is)<(script|style)\b.*?</\1\s*>")
_BREAK = re.compile(r"(?i)</(p|div|tr|li|h\d|w:p|text:p|a:p|row|si|table:table-row)>|<(br|w:br|text:line-break|w:tab|text:tab)\b[^>]*>")
_SPACES = re.compile(r"[ \t\r\f\v]+")


def strip_markup(s):
    s = _SCRIPT.sub(" ", s)
    s = _BREAK.sub("\n", s)
    s = _TAG.sub(" ", s)
    return html.unescape(s)


def _zip_members(fd, wanted, limit):
    """Text of the members of a zip (docx, xlsx, odt, epub...) chosen by `wanted(name)`."""
    out, got = [], 0
    with os.fdopen(os.dup(fd), "rb") as f, zipfile.ZipFile(f) as z:
        infos = [i for i in z.infolist() if wanted(i.filename)]
        infos.sort(key=lambda i: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", i.filename)])
        for info in infos:
            if got >= limit:
                break
            if info.file_size > 256 * 1024 * 1024 or info.flag_bits & 1:      # absurd or encrypted
                continue
            with z.open(info) as m:
                data = m.read(min(info.file_size, limit * 6 - got))
            text = strip_markup(data.decode("utf-8", "replace"))
            out.append(text)
            got += len(text)
    return "\n".join(out)


_RTF_UNI = re.compile(r"\\u(-?\d+)\??")
_RTF_HEX = re.compile(r"\\'([0-9a-fA-F]{2})")
_RTF_CTRL = re.compile(r"\\[a-zA-Z]+-?\d* ?|\\[^a-zA-Z]|[{}]")
_RTF_SKIP = re.compile(r"\{\\(?:fonttbl|colortbl|stylesheet|info|pict|\*)[^{}]*(?:\{[^{}]*\}[^{}]*)*\}")


def _rtf(data):
    s = data.decode("latin-1")
    for _ in range(4):
        s = _RTF_SKIP.sub(" ", s)
    s = s.replace("\\par", "\n").replace("\\line", "\n").replace("\\tab", " ")
    s = _RTF_UNI.sub(lambda m: chr(int(m.group(1)) % 65536), s)
    s = _RTF_HEX.sub(lambda m: bytes([int(m.group(1), 16)]).decode("cp1251", "replace"), s)
    return _RTF_CTRL.sub("", s)


_PRLIMIT = shutil.which("prlimit")
TOOL_AS = 2 << 30                       # address space of an extractor (config.LIMITS tool_as_mb; configure)


def configure(limits):
    """Use LIMITS (config.Config().limits) for the extractors started from now on."""
    global TOOL_AS
    TOOL_AS = int(limits["tool_as_mb"]) << 20

TOOLS = {n: shutil.which(n) for n in ("pdftotext", "catdoc", "xls2csv", "catppt")}


def _tool(argv, fd, timeout, limit, by_path=False):
    """Run a text extractor with the file on stdin; bounded time, memory and output.

    by_path: catdoc's xls2csv and catppt (0.95) segfault when they read stdin (a NULL call, one core
    dump per file), so they get the open file as /dev/fd/N instead (a new description, offset 0)."""
    if by_path:
        argv = argv + ["/dev/fd/%d" % fd]
    if _PRLIMIT:
        argv = [_PRLIMIT, "--as=%d" % TOOL_AS, "--cpu=%d" % (timeout + 5), "--"] + argv
    os.lseek(fd, 0, os.SEEK_SET)
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL if by_path else fd, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, cwd="/", pass_fds=(fd,) if by_path else (),
                         env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise
    return out[:limit * 4].decode("utf-8", "replace")


TEXTLIKE = ("text", "html", "sniff")


def content_type(name, cfg_content, size):
    """How this file's text would be read: 'text', 'html', 'pdf', 'ooxml', 'odf', 'epub', 'fb2', 'doc',
    'xls', 'ppt', 'rtf', 'sniff' (unknown type, small enough to look at) or None (not read)."""
    e = ext_of(name)
    text_max = cfg_content["max_text_kb"] * 1024
    doc_max = cfg_content["max_doc_mb"] * 1024 * 1024
    if e in ("html", "htm", "xhtml", "mht", "mhtml"):
        return "html" if size <= text_max else None
    if e in _TEXT_EXT(cfg_content):
        return "text" if size <= text_max else None
    kind = _DOC_TYPES.get(e)
    if kind:
        if kind in ("pdf",) and not TOOLS["pdftotext"]:
            return None
        if kind == "doc" and not TOOLS["catdoc"]:
            return None
        if kind == "xls" and not TOOLS["xls2csv"]:
            return None
        if kind == "ppt" and not TOOLS["catppt"]:
            return None
        return kind if size <= doc_max else None
    if kind_of(name, False) in (db.K_PICTURE, db.K_VIDEO, db.K_MUSIC, db.K_ARCHIVE) or e in _BINARY_EXT:
        return None
    if 0 < size <= cfg_content["sniff_unknown_kb"] * 1024:
        return "sniff"
    return None


_DOC_TYPES = {"pdf": "pdf", "docx": "ooxml", "docm": "ooxml", "dotx": "ooxml", "xlsx": "ooxml", "xlsm": "ooxml",
              "pptx": "ooxml", "ppsx": "ooxml", "odt": "odf", "ott": "odf", "ods": "odf", "odp": "odf", "odg": "odf",
              "epub": "epub", "fb2": "fb2", "doc": "doc", "dot": "doc", "xls": "xls", "ppt": "ppt", "pps": "ppt",
              "rtf": "rtf"}
_BINARY_EXT = {"exe", "dll", "so", "sys", "bin", "dat", "db", "sqlite", "sqlite3", "pak", "vpk", "wad", "ttf", "otf",
               "woff", "woff2", "pyc", "class", "o", "a", "lib", "msi", "appimage", "torrent", "blend", "fbx", "obj_",
               "unity3d", "assets", "bundle", "idx", "pack", "mo", "gmo", "nib", "icns", "cur", "ani", "pdb", "ilk",
               "dmp", "vdf_", "sav", "rom", "nes", "gba", "ldb", "sst", "wal", "shm", "journal", "lnk", "xbel"}
_text_ext_cache = {}


def _TEXT_EXT(cfg_content):
    key = id(cfg_content["text_ext"])
    s = _text_ext_cache.get(key)
    if s is None:
        _text_ext_cache.clear()
        s = _text_ext_cache[key] = frozenset(x.lower() for x in cfg_content["text_ext"])
    return s


class Skip(Exception):
    """This file's content is not indexed; .state says why (db.C_*)."""

    def __init__(self, state, why=""):
        super().__init__(why)
        self.state = state


def extract(path, name, cfg_content):
    """Clean, scrubbed text of a file for the index.  Raises Skip (secret / too big / not text / failed)."""
    if secret_name(name):
        raise Skip(db.C_SECRET, "name")
    try:
        fd, st = open_ro(path)
    except OSError as e:
        raise Skip(db.C_FAILED, str(e))
    try:
        ctype = content_type(name, cfg_content, st.st_size)
        if ctype is None:
            raise Skip(db.C_TOOBIG if st.st_size else db.C_EMPTY)
        limit = cfg_content["max_words_kb"] * 1024
        timeout = cfg_content["timeout_s"]
        try:
            if ctype in TEXTLIKE:
                data = read_head(fd, cfg_content["max_text_kb"] * 1024)
                text = decode_text(data)
                if text is None:
                    raise Skip(db.C_NONE, "binary")
                if ctype == "html" or (ctype == "sniff" and text.lstrip()[:1] == "<" and "</" in text):
                    text = strip_markup(text)
            elif ctype == "pdf":
                text = _tool([TOOLS["pdftotext"], "-q", "-l", str(cfg_content["pdf_pages"]), "-enc", "UTF-8",
                              "-nopgbrk", "-", "-"], fd, timeout, limit)
            elif ctype == "ooxml":
                e = ext_of(name)
                if e in ("docx", "docm", "dotx"):
                    want = lambda n: n == "word/document.xml" or n.startswith(("word/footnotes", "word/endnotes",
                                                                                 "word/header", "word/footer"))
                elif e in ("xlsx", "xlsm"):
                    want = lambda n: n == "xl/sharedStrings.xml"
                else:
                    want = lambda n: n.startswith(("ppt/slides/slide", "ppt/notesSlides/"))
                text = _zip_members(fd, want, limit)
            elif ctype == "odf":
                text = _zip_members(fd, lambda n: n == "content.xml", limit)
            elif ctype == "epub":
                text = _zip_members(fd, lambda n: n.lower().endswith((".xhtml", ".html", ".htm")), limit)
            elif ctype == "fb2":
                data = read_head(fd, cfg_content["max_doc_mb"] * 1024 * 1024)
                text = strip_markup(decode_text(data) or "")
            elif ctype == "doc":
                text = _tool([TOOLS["catdoc"], "-d", "utf-8", "-w"], fd, timeout, limit)
            elif ctype == "xls":
                text = _tool([TOOLS["xls2csv"], "-d", "utf-8", "-q", "0"], fd, timeout, limit, by_path=True)
            elif ctype == "ppt":
                text = _tool([TOOLS["catppt"], "-d", "utf-8"], fd, timeout, limit, by_path=True)
            elif ctype == "rtf":
                text = _rtf(read_head(fd, cfg_content["max_doc_mb"] * 1024 * 1024))
            else:
                raise Skip(db.C_NONE)
        except Skip:
            raise
        except subprocess.TimeoutExpired:
            raise Skip(db.C_FAILED, "timeout")
        except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, KeyError, EOFError, MemoryError) as e:
            raise Skip(db.C_FAILED, "%s: %s" % (type(e).__name__, e))
    finally:
        os.close(fd)
    text = text[:limit]
    clean, _cuts = scrub(text)
    if clean is None:
        raise Skip(db.C_SECRET, "content")
    clean = _SPACES.sub(" ", clean).strip()
    if not clean:
        raise Skip(db.C_EMPTY)
    return clean


def snippet(path, name, cfg_content, words, width=220, lines=3):
    """Up to `lines` short excerpts of the file around the query words (for the preview pane).
    Goes through the same scrubbing as the index.  [] when nothing can be shown."""
    try:
        text = extract(path, name, cfg_content)
    except Skip:
        return []
    low = text.lower()
    out, used = [], []
    for w in words:
        start = 0
        while len(out) < lines:
            i = low.find(w, start)
            if i < 0:
                break
            start = i + len(w)
            if any(a <= i < b for a, b in used):
                continue
            a = max(0, i - width // 3)
            b = min(len(text), a + width)
            if a > 0:
                sp = text.find(" ", a, i)
                a = sp + 1 if sp >= 0 else a
            used.append((a, b))
            piece = text[a:b].replace("\n", " ").strip()
            out.append(("…" if a > 0 else "") + piece + ("…" if b < len(text) else ""))
            break
    if not out and text:
        out.append(text[:width].replace("\n", " ").strip() + ("…" if len(text) > width else ""))
    return out
