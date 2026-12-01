"""What a file is and how to run it quietly: the game's name, the publisher shown in the "are you
sure" window, where the file came from (downloads / torrent → the sandbox box is ticked) and the
quiet-mode arguments of each setup kind. Read only."""
import configparser
import os
import re

from .. import pe

# quiet-mode arguments per setup kind ("{dir}" / "{log}" = paths as the program sees them)
QUIET = {
    "inno": ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/NOICONS", "/DIR={dir}", "/LOG={log}"],
    "gog": ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/NOICONS", "/DIR={dir}", "/LOG={log}"],
    "nsis": ["/S", "/D={dir}"],                       # /D must be last and unquoted
    "msi": ["/qb", "TARGETDIR={dir}", "INSTALLDIR={dir}", "/L*v", "{log}"],
}
QUIET_KINDS = tuple(QUIET)
SETUP_KINDS = ("inno", "gog", "nsis", "msi", "installshield", "wix", "sfx", "setup")

GENERIC_NAMES = re.compile(r"^(setup|install(er|ation)?|self[- ]?extract\w*|7-?zip|winrar|unknown|app(lication)?|"
                           r"game|launcher|bootstrapper|program)$", re.I)
NAME_JUNK = re.compile(r"\b(setup|install(er)?|x64|x86|amd64|win(32|64)|64[- ]?bit|32[- ]?bit|portable|"
                       r"multi\d*|repack|gog|full|final|v?\d+(\.\d+)+[a-z]?|build\s*\d+|lt\d+)\b", re.I)
UNTRUSTED_MARKS = re.compile(r"(^|[\W_])(crack(ed|fix)?|codex|skidrow|fitgirl|dodi|elamigos|reloaded|plaza|rune|"
                             r"tenoke|empress|razor1911|online-?fix)([\W_]|$)|steam_emu\.ini|steam_api\.ini|cpy\.ini",
                             re.I)
BAD_CHARS = re.compile(r'[/\\:*?"<>|\x00-\x1f]')


def win_path(posix):
    """The path a program in the compatibility layer sees for a file here (drive Z: = /)."""
    return "Z:" + os.path.abspath(posix).replace("/", "\\")


def quiet_args(kind, target, log):
    """(args, quiet) for a setup kind: quiet args filled in with the target folder and the log
    file, or ([], False) when the kind has no quiet mode (its own window opens)."""
    if kind not in QUIET:
        return [], False
    return [a.format(dir=win_path(target), log=win_path(log)) for a in QUIET[kind]], True


def _tidy(text):
    text = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", " ", text)           # (64-bit), [12345], (1)
    text = re.sub(r"[™®©]", "", text)
    return re.sub(r"\s+", " ", text).strip(" -_.,:")


def name_from_file(file_name):
    base = os.path.splitext(os.path.basename(file_name))[0]
    base = re.sub(r"^(setup|install)[_\- ]+", "", base, flags=re.I)
    base = _tidy(base)
    base = re.sub(r"[_]+", " ", base)
    base = re.sub(r"(?<=[a-z])\.(?=[a-z])", " ", base, flags=re.I)
    base = NAME_JUNK.sub(" ", base)
    base = re.sub(r"\s+", " ", base).strip(" -_.")
    if base and base == base.lower():
        base = " ".join(w[:1].upper() + w[1:] for w in base.split(" "))
    return base or "New game"


def game_name(facts):
    """The shown name: the product name from the version info (or the MSI's), tidied, unless it is
    a generic word; else built from the file name."""
    info = facts.get("info") or {}
    for key in ("ProductName", "FileDescription"):
        v = _tidy(info.get(key) or "")
        v = re.sub(r"\s+(v(er(sion)?)?\.?\s*)?\d+(\.\d+)+\S*$", "", v, flags=re.I).strip()
        v = re.sub(r"\s+(setup|installer|install)$", "", v, flags=re.I).strip()
        if v and not GENERIC_NAMES.match(v) and len(v) <= 80:
            return v
    return name_from_file(facts.get("file") or "")


def publisher(facts):
    """The maker named inside the file (not verified: anyone can write it), or None."""
    v = _tidy((facts.get("info") or {}).get("CompanyName") or "")
    return v or None


def version(facts):
    info = facts.get("info") or {}
    for k in ("ProductVersion", "FileVersion", "fixed"):
        v = (info.get(k) or "").strip()
        if v and v not in ("0.0.0.0",):
            return v.replace(", ", ".")
    return None


def folder_name(name):
    n = BAD_CHARS.sub(" ", name)
    n = re.sub(r"\s+", " ", n).strip(" .")
    return n[:80] or "New game"


def unique_folder(root, name):
    """root/<name>, or root/<name> (2), (3), ... when taken."""
    base = os.path.join(root, folder_name(name))
    if not os.path.exists(base):
        return base
    for i in range(2, 1000):
        cand = "%s (%d)" % (base, i)
        if not os.path.exists(cand):
            return cand
    return base + " (new)"


# ------------------------------------------------------------------------------------- origin
def _user_dir(key, default, environ):
    home = os.path.expanduser("~")
    f = os.path.join(environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "user-dirs.dirs")
    try:
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r'\s*%s="([^"]*)"' % key, line)
                if m:
                    return m.group(1).replace("$HOME", home)
    except OSError:
        pass
    return os.path.join(home, default)


def torrent_dirs(environ=None):
    """The folders qBittorrent saves into (its settings, read only)."""
    env = os.environ if environ is None else environ
    home = os.path.expanduser("~")
    conf = os.path.join(env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "qBittorrent",
                        "qBittorrent.conf")
    out = []
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(conf, encoding="utf-8")
    except (configparser.Error, OSError, UnicodeDecodeError):
        return out
    for sec in cp.sections():
        for k, v in cp[sec].items():
            if re.search(r"(defaultsavepath|\\savepath|temppath)$", k, re.I) and v.strip():
                p = os.path.expanduser(v.strip())
                if os.path.isabs(p) and p not in out:
                    out.append(os.path.realpath(p))
    return out


def _under(path, folder):
    f = os.path.realpath(folder)
    return (os.path.realpath(path) + os.sep).startswith(f.rstrip(os.sep) + os.sep)


def origin(path, environ=None):
    """("torrent" | "downloads" | "local", why): where the file came from, as far as can be told."""
    env = os.environ if environ is None else environ
    p = os.path.realpath(path)
    for d in torrent_dirs(env):
        if _under(p, d):
            return "torrent", "in qBittorrent's save folder"
    if any(re.search(r"torrent", part, re.I) for part in p.split(os.sep)[:-1]):
        return "torrent", "in a torrent folder"
    folder = os.path.dirname(p)
    try:
        near = os.listdir(folder)[:500]
    except OSError:
        near = []
    hit = next((n for n in near + [os.path.basename(folder)] if UNTRUSTED_MARKS.search(n)), None)
    if hit:
        return "torrent", "next to %s" % hit
    if _under(p, _user_dir("XDG_DOWNLOAD_DIR", "Downloads", env)):
        return "downloads", "in the Downloads folder"
    return "local", ""


def inspect(path):
    """pe.inspect() plus the shown name, publisher, version and quiet mode."""
    facts = pe.inspect(path)
    facts["name"] = game_name(facts)
    facts["publisher"] = publisher(facts)
    facts["version"] = version(facts)
    facts["quiet"] = facts.get("kind") in QUIET_KINDS
    facts["is_setup"] = facts.get("kind") in SETUP_KINDS
    return facts
