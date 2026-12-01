"""Pointer themes the user adds (Mouse Properties > Pointers: "Add from file…", "Remove"; brief
notes/briefs/settings-pointer-themes-add.md). No Qt.

    read(path)                 -> Found: the themes in an archive (.tar.gz / .tgz / .tar.xz / .tar.bz2 / .tar /
                                  .zip) or a folder, unpacked into a private temp folder and checked; raises Refused
    install(theme, name=None, replace=False) -> the installed name (~/.local/share/icons/<name>, ~/.icons link)
    removable(name), remove(name)               only themes added here (they carry MARKER), never NFUA-Cursors*
                                                 or a system theme, never the one in use
    gate()                     None, or why this process may not install / remove (an automation session only reads)

A theme is accepted only when: every entry is a plain file, a folder or a link that stays inside the theme; no
path leaves the archive (absolute, ".."); at most MAX_FILES entries and MAX_BYTES unpacked (MAX_FILE each);
cursors/ holds only Xcursor files (magic "Xcur") or links to them, with the arrow among them; no file keeps an
exec bit. index.theme is written when the archive has none.
"""
import configparser
import os
import re
import shutil
import stat
import tarfile
import tempfile
import zipfile

import store
import xcursor

MARKER = ".nfua-user-added"           # in a theme folder: the user added it here (Remove allowed)
MAX_FILES = 5000
MAX_BYTES = 50 * 1024 * 1024
MAX_FILE = 10 * 1024 * 1024
PROTECTED = re.compile(r"^NFUA-Cursors", re.I)
ARCHIVES = (".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tar", ".zip")


class Refused(Exception):
    """Why a file, folder or theme is not taken (one plain sentence)."""


class Theme:
    def __init__(self, folder, name, shown, count):
        self.folder, self.name, self.shown, self.count = folder, name, shown, count

    def __repr__(self):
        return "Theme(%r, %d cursors)" % (self.name, self.count)


class Found:
    """The themes read from one archive or folder; cleanup() removes the temp folder."""

    def __init__(self, themes, tmp):
        self.themes, self.tmp = themes, tmp

    def cleanup(self):
        if self.tmp and os.path.isdir(self.tmp) and os.path.basename(self.tmp).startswith("nfua-pointers-"):
            shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp = None


# ------------------------------------------------------------------ the folders

def user_icons():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or store.home(".local", "share"), "icons")


def home_icons():
    return store.home(".icons")


def gate():
    """None, or why this process may not add or remove pointer themes (full-control rule: an automation session only
    reads). A test may write into its own sandbox HOME when its process carries no automation marker."""
    why = "started from an automation session: pointer themes are added only from Settings opened on the desktop"
    import wire  # noqa: F401
    from nfua_common import automation
    if automation.in_environ():
        return why
    w = os.environ.get("W", "")
    if w and os.environ.get("NFUA_SETTINGS_CALLS") and os.path.realpath(user_icons()).startswith(os.path.realpath(w) + os.sep):
        return None
    try:
        import netedit
        if netedit._ancestors_env_automation():
            return why
    except Exception:
        pass
    return None


# ------------------------------------------------------------------ reading an archive or a folder

def _inside(base, path):
    base = os.path.realpath(base)
    p = os.path.realpath(path)
    return p == base or p.startswith(base + os.sep)


def _check_name(n):
    if not n or n.startswith("/") or "\\" in n or any(part == ".." for part in n.split("/")) or "\x00" in n:
        raise Refused("the archive has a path that leaves its folder (%s)" % n[:80])


def _untar(path, dest):
    try:
        tf = tarfile.open(path)
    except (tarfile.TarError, OSError) as e:
        raise Refused("not a readable archive (%s)" % e)
    with tf:
        members = tf.getmembers()
        if len(members) > MAX_FILES:
            raise Refused("the archive has too many files (%d, at most %d)" % (len(members), MAX_FILES))
        total = 0
        for m in members:
            _check_name(m.name)
            if not (m.isfile() or m.isdir() or m.issym()):
                raise Refused("the archive has an entry that is not a file, folder or link (%s)" % m.name[:80])
            if m.issym():                                  # theme aliases: a link must stay inside the archive
                target = os.path.normpath(os.path.join(os.path.dirname(m.name), m.linkname))
                if m.linkname.startswith("/") or target == ".." or target.startswith("../"):
                    raise Refused("the archive has a link that points out of it (%s)" % m.name[:80])
            if m.isfile():
                if m.size > MAX_FILE:
                    raise Refused("a file in the archive is too big (%s, %d MB)" % (m.name[:60], m.size // 1048576))
                total += m.size
        if total > MAX_BYTES:
            raise Refused("the archive unpacks to more than %d MB" % (MAX_BYTES // 1048576))
        try:
            tf.extractall(dest, filter="data")
        except (tarfile.TarError, OSError) as e:
            raise Refused("the archive could not be unpacked safely (%s)" % e)


def _unzip(path, dest):
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise Refused("not a readable archive (%s)" % e)
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_FILES:
            raise Refused("the archive has too many files (%d, at most %d)" % (len(infos), MAX_FILES))
        if sum(i.file_size for i in infos) > MAX_BYTES:
            raise Refused("the archive unpacks to more than %d MB" % (MAX_BYTES // 1048576))
        for i in infos:
            _check_name(i.filename)
            mode = (i.external_attr >> 16) & 0o170000
            if i.file_size > MAX_FILE:
                raise Refused("a file in the archive is too big (%s, %d MB)" % (i.filename[:60], i.file_size // 1048576))
            target = os.path.join(dest, i.filename)
            if not _inside(dest, os.path.dirname(target) if not i.is_dir() else target):
                raise Refused("the archive has a path that leaves its folder (%s)" % i.filename[:80])
            if i.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            data = zf.read(i)
            if mode == stat.S_IFLNK:
                link = data.decode("utf-8", "replace")
                if link.startswith("/") or not _inside(dest, os.path.join(os.path.dirname(target), link)):
                    raise Refused("the archive has a link that points out of it (%s)" % i.filename[:80])
                os.symlink(link, target)
            elif mode in (0, stat.S_IFREG):
                with open(target, "wb") as f:
                    f.write(data)
            else:
                raise Refused("the archive has an entry that is not a file, folder or link (%s)" % i.filename[:80])


def _copy_folder(src, dest):
    count, total = 0, 0
    for root_, dirs, files in os.walk(src):
        for n in dirs + files:
            count += 1
            p = os.path.join(root_, n)
            if os.path.isfile(p) and not os.path.islink(p):
                total += os.path.getsize(p)
    if count > MAX_FILES:
        raise Refused("the folder has too many files (%d, at most %d)" % (count, MAX_FILES))
    if total > MAX_BYTES:
        raise Refused("the folder holds more than %d MB" % (MAX_BYTES // 1048576))
    shutil.copytree(src, os.path.join(dest, os.path.basename(os.path.normpath(src))), symlinks=True)


def _is_xcursor(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"Xcur"
    except OSError:
        return False


def _validate(folder):
    """Check one unpacked theme folder (raise Refused); returns the number of cursors. Clears exec bits."""
    cursors = os.path.join(folder, "cursors")
    if not os.path.isdir(cursors) or os.path.islink(cursors):
        raise Refused("%s has no cursors folder" % os.path.basename(folder))
    n = 0
    for root_, dirs, files in os.walk(folder):
        for d in dirs:
            if os.path.islink(os.path.join(root_, d)):
                raise Refused("%s has a linked folder (%s)" % (os.path.basename(folder), d))
        for fn in files:
            p = os.path.join(root_, fn)
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                if not _inside(folder, p) or not os.path.exists(p):
                    raise Refused("%s has a link that points out of the theme (%s)" % (os.path.basename(folder), fn))
                real = os.path.realpath(p)
                if os.path.dirname(os.path.abspath(p)) == os.path.abspath(cursors) and not _is_xcursor(real):
                    raise Refused("%s/cursors/%s is not a cursor file" % (os.path.basename(folder), fn))
            elif stat.S_ISREG(st.st_mode):
                if st.st_size > MAX_FILE:
                    raise Refused("%s is too big" % fn)
                os.chmod(p, 0o644)                            # no exec bit survives
                if os.path.abspath(root_) == os.path.abspath(cursors):
                    if not _is_xcursor(p):
                        raise Refused("%s/cursors/%s is not a cursor file" % (os.path.basename(folder), fn))
                    n += 1
            else:
                raise Refused("%s has an entry that is not a file (%s)" % (os.path.basename(folder), fn))
        for d in dirs:
            os.chmod(os.path.join(root_, d), 0o755)
    if not any(os.path.isfile(os.path.join(cursors, a)) for a in xcursor.ARROW):
        raise Refused("%s has no arrow pointer (left_ptr / default)" % os.path.basename(folder))
    return n


def clean_name(name):
    n = re.sub(r"[^A-Za-z0-9._+ -]", "-", (name or "").strip()).strip(" .-")
    return n[:64] or "Pointers"


def _shown(folder):
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    try:
        cp.read(os.path.join(folder, "index.theme"), encoding="utf-8")
        return cp.get("Icon Theme", "Name", fallback="").strip()
    except (configparser.Error, OSError, UnicodeDecodeError):
        return ""


def read(path):
    """The themes in an archive or a folder (each checked). Raises Refused when there is none / one is unsafe."""
    tmp = tempfile.mkdtemp(prefix="nfua-pointers-")
    found = Found([], tmp)
    try:
        dest = os.path.join(tmp, "x")
        os.makedirs(dest)
        low = path.lower()
        if os.path.isdir(path):
            _copy_folder(path, dest)
        elif low.endswith(".zip"):
            _unzip(path, dest)
        elif low.endswith(ARCHIVES):
            _untar(path, dest)
        else:
            raise Refused("choose a pointer theme archive (.tar.gz, .tar.xz, .zip) or a theme folder")
        for root_, dirs, _files in os.walk(dest):
            if "cursors" in dirs and os.path.isdir(os.path.join(root_, "cursors")):
                count = _validate(root_)
                name = clean_name(os.path.basename(root_) if root_ != dest else os.path.basename(path).split(".")[0])
                found.themes.append(Theme(root_, name, _shown(root_) or name, count))
                dirs[:] = []                                   # a theme's own subfolders are part of it
        if not found.themes:
            raise Refused("no pointer theme found (a theme has a cursors folder with the arrow in it)")
        return found
    except Refused:
        found.cleanup()
        raise
    except (OSError, ValueError) as e:
        found.cleanup()
        raise Refused("could not be read (%s)" % e)


# ------------------------------------------------------------------ install / remove

def taken(name):
    """Where a theme of this name already is: "user" (added here), "own" (the user's but not added here, e.g.
    NFUA-Cursors), "system", or None."""
    if PROTECTED.match(name):
        return "own"
    if os.path.isdir(os.path.join(user_icons(), name)):
        return "user" if os.path.exists(os.path.join(user_icons(), name, MARKER)) else "own"
    if os.path.lexists(os.path.join(home_icons(), name)):
        return "own"
    for d in xcursor.dirs()[2:]:
        if os.path.isdir(os.path.join(d, name)):
            return "system"
    return None


def free_name(name):
    """A name nothing uses; never one of the shell's own NFUA-Cursors family."""
    if PROTECTED.match(name):
        name = "User-" + name
    n, i = name, 2
    while taken(n):
        if i > 999:
            raise OSError("no free name for %s" % name)
        n, i = "%s-%d" % (name, i), i + 1
    return n


def install(theme, name=None, replace=False):
    """Copy a checked Theme into ~/.local/share/icons/<name> (+ the ~/.icons link). A name that is taken: with
    replace=True only a theme added here is replaced; otherwise a free name is used. Returns the name."""
    why = gate()
    if why:
        from model import SetError
        raise SetError(why)
    name = clean_name(name or theme.name)
    kind = taken(name)
    if kind and not (replace and kind == "user"):
        name = free_name(name)
    dest = os.path.join(user_icons(), name)
    os.makedirs(user_icons(), exist_ok=True)
    tmp = dest + ".new-%d" % os.getpid()
    shutil.copytree(theme.folder, tmp, symlinks=True)
    if not os.path.isfile(os.path.join(tmp, "index.theme")):
        with open(os.path.join(tmp, "index.theme"), "w", encoding="utf-8") as f:
            f.write("[Icon Theme]\nName=%s\nComment=Pointer theme\n" % theme.shown)
    with open(os.path.join(tmp, MARKER), "w") as f:
        f.write("added in Settings > Mouse Properties > Pointers\n")
    if os.path.isdir(dest):
        old = dest + ".old-%d" % os.getpid()
        os.rename(dest, old)
        os.rename(tmp, dest)
        shutil.rmtree(old, ignore_errors=True)
    else:
        os.rename(tmp, dest)
    link = os.path.join(home_icons(), name)
    if not os.path.lexists(link):
        os.makedirs(home_icons(), exist_ok=True)
        os.symlink(os.path.relpath(dest, home_icons()), link)
    store.log_change("pointer theme added", None, name, store.tilde(dest))
    return name


def removable(name, in_use=None):
    """None, or why this theme cannot be removed here."""
    if PROTECTED.match(name or ""):
        return "%s is the shell's own pointer theme" % name
    if taken(name) != "user":
        return "only themes added here can be removed"
    if in_use and in_use == name:
        return "it is the scheme in use: choose another scheme first"
    return None


def remove(name, in_use=None):
    why = gate() or removable(name, in_use)
    if why:
        from model import SetError
        raise SetError(why)
    dest = os.path.join(user_icons(), name)
    if not _inside(user_icons(), dest) or os.path.realpath(dest) == os.path.realpath(user_icons()):
        from model import SetError
        raise SetError("not a theme folder")
    link = os.path.join(home_icons(), name)
    if os.path.islink(link) and os.path.realpath(link) == os.path.realpath(dest):
        os.unlink(link)
    shutil.rmtree(dest)
    store.log_change("pointer theme removed", name, None, store.tilde(dest))
