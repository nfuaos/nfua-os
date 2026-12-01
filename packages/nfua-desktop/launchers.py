"""Launcher files (.desktop) on the desktop: name, icon, what they do, and when to hide them.
No Qt in here."""
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import wire  # noqa: E402
wire.setup()
from nfua_common import apps  # noqa: E402

_cache = {}        # path -> (mtime_ns, size, info)


def parse(path):
    """The [Desktop Entry] keys of a launcher file as a dict, or None when it is not one.
    Cached until the file changes."""
    try:
        st = os.stat(path)
    except OSError:
        _cache.pop(path, None)
        return None
    hit = _cache.get(path)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    info = None
    if st.st_size <= 256 * 1024:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                info = _read(f.read())
        except OSError:
            info = None
    if len(_cache) > 2000:
        _cache.clear()
    _cache[path] = (st.st_mtime_ns, st.st_size, info)
    return info


def _read(text):
    info, inside = {}, False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("["):
            if inside:
                break
            inside = s == "[Desktop Entry]"
            continue
        if inside and "=" in s and not s.startswith("#"):
            k, v = s.split("=", 1)
            info.setdefault(k.strip(), v.strip())
    return info if info.get("Type") in ("Application", "Link", "Directory") or "Exec" in info else None


def _locales():
    lang = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "")
    lang = lang.split(".")[0].split("@")[0]
    out = [lang] if lang else []
    if "_" in lang:
        out.append(lang.split("_")[0])
    return out


def name_key(info):
    """The key that holds the name shown (Name[uk] under a Ukrainian locale if the file has it)."""
    for loc in _locales():
        if info.get("Name[%s]" % loc):
            return "Name[%s]" % loc
    return "Name"


def display_name(info, fallback):
    return info.get(name_key(info)) or info.get("Name") or fallback


def comment(info):
    for loc in _locales():
        if info.get("Comment[%s]" % loc):
            return info["Comment[%s]" % loc]
    return info.get("Comment", "")


def hidden(info, current_desktop=None):
    """Hidden=true, or meant for another desktop (OnlyShowIn / NotShowIn)."""
    if info.get("Hidden", "").lower() == "true":
        return True
    cur = current_desktop if current_desktop is not None else os.environ.get("XDG_CURRENT_DESKTOP", "")
    cur = {c for c in cur.split(":") if c}
    only = {c for c in info.get("OnlyShowIn", "").split(";") if c}
    if only and not (only & cur):
        return True
    notin = {c for c in info.get("NotShowIn", "").split(";") if c}
    return bool(notin & cur)


_EX_NAMES = "|".join(re.escape(n) for n in apps.names("nfua-explorer", "folder"))
_EX_CMDS = "|".join(re.escape(n) for n in apps.names("nfua-explorer", "command"))
_THIS_PC = re.compile(r"(?:%s)(?:-dev)?/(run|explorer)\.py(\s+(\"this pc\"|'this pc'|this\\ pc|pc))?\s*$" % _EX_NAMES, re.I)
# the packaged This PC launcher (NFUA OS M3): Exec=nfua-explorer "This PC" (the wrapper in /usr/bin)
_THIS_PC_CMD = re.compile(r"^(?:/usr/bin/)?(?:%s)(\s+(\"this pc\"|'this pc'|this\\ pc|pc))?\s*$" % _EX_CMDS, re.I)


def builtin_twin(info):
    """Which built-in icon this launcher duplicates: "::pc", "::trash", "::home" or None."""
    if info.get("Type") == "Link":
        url = info.get("URL", "")
        if url.rstrip("/") in ("trash:", "trash://"):
            return "::trash"
        home = os.path.expanduser("~")
        if url.rstrip("/") in (home, "file://" + home):
            return "::home"
        return None
    ex = info.get("Exec", "").strip()
    if _THIS_PC.search(ex) or _THIS_PC_CMD.match(ex):
        return "::pc"
    return None


def exec_argv(info, files=()):
    """Exec= as an argument list with the field codes filled in (used to start a launcher with
    dropped files when `gio launch` is not around)."""
    try:
        parts = shlex.split(info.get("Exec", ""))
    except ValueError:
        return []
    out, used = [], False
    for a in parts:
        if a in ("%f", "%u"):
            if files:
                out.append(files[0])
            used = True
        elif a in ("%F", "%U"):
            out.extend(files)
            used = True
        elif a in ("%i", "%c", "%k"):
            continue
        else:
            out.append(a.replace("%%", "%"))
    if files and not used:
        out.extend(files)
    return out


def rename(path, new_name):
    """Change the name a launcher shows (its Name= line; the file keeps its file name, as Thunar
    does).  Returns True when written."""
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        lines = f.read().split("\n")
    out, inside, done = [], False, False
    for line in lines:
        s = line.strip()
        if s.startswith("["):
            if inside and not done:
                out.append("Name=" + new_name)
                done = True
            inside = s == "[Desktop Entry]"
        elif inside and re.match(r"Name(\[[^\]]*\])?\s*=", s):
            if not done:
                out.append("Name=" + new_name)
                done = True
            continue                      # translated names would win over the new one: dropped
        out.append(line)
    if not done:
        return False
    st = os.stat(path)
    tmp = os.path.join(os.path.dirname(path), ".%s.%d.nfuatmp" % (os.path.basename(path)[:200], os.getpid()))
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write("\n".join(out))
    os.chmod(tmp, st.st_mode & 0o7777)
    os.replace(tmp, path)
    _cache.pop(path, None)
    return True


def safe_file_name(title, limit=120):
    """A file name made from free text (a web page's title)."""
    name = re.sub(r"[\x00-\x1f/\\]+", " ", title).strip().strip(".")
    name = re.sub(r"\s+", " ", name)
    return name[:limit].rstrip() or "Link"


def write_link(path, name, url, icon="text-html"):
    """An internet shortcut: Type=Link launcher that opens url."""
    name = name.replace("\n", " ")
    text = "[Desktop Entry]\nVersion=1.0\nType=Link\nName=%s\nURL=%s\nIcon=%s\n" % (name, url, icon)
    with open(path, "x", encoding="utf-8") as f:
        f.write(text)


def menu_entry(entry_id, env=None):
    """The menu folder copy of a launcher id (nfua-install.desktop): $XDG_DATA_HOME/applications
    first, then each of $XDG_DATA_DIRS (default /usr/local/share:/usr/share); None when none has it."""
    env = os.environ if env is None else env
    home = env.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    dirs = [home] + [d for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    for d in dirs:
        p = os.path.join(d, "applications", entry_id)
        if os.path.isfile(p) and parse(p) is not None:
            return p
    return None


def first_start_shortcuts(desk_dir, ids, state_path, env=None):
    """The first start of a fresh account: copy each launcher id's menu entry onto the Desktop (an
    executable copy, as Xfce's "Add to desktop" makes), keeping a file that is there already.  Done
    once: `state_path` records it (also when nothing was found), so a shortcut the user deletes stays
    deleted.  -> the names copied."""
    import json
    if os.path.exists(state_path):
        return []
    done = []
    for entry_id in ids:
        src = menu_entry(entry_id, env)
        dst = os.path.join(desk_dir, entry_id)
        if src is None or os.path.lexists(dst):
            continue
        try:
            with open(src, "rb") as f:
                data = f.read()
            tmp = os.path.join(desk_dir, ".%s.%d.nfuatmp" % (entry_id, os.getpid()))
            with open(tmp, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o755)
            os.replace(tmp, dst)
            done.append(entry_id)
        except OSError:
            continue
    try:
        os.makedirs(os.path.dirname(state_path), exist_ok=True)
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump({"shortcuts": done, "looked_for": list(ids)}, f)
            f.write("\n")
    except OSError:
        pass
    return done
