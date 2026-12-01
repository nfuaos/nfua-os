#!/usr/bin/env python3
"""The Explorer's launcher ids to their current names (rebrand phase 2b, 2026-11-20), and back.

    migrate.py install     (run by install.sh after it wrote the new launchers)
    migrate.py undo        (run by install.sh --undo)

install, every step safe to repeat and safe over a half-done earlier run:
  - legacy launchers: no longer written (phase 4 wave 2c, 2026-11-21); any still there are left alone.
  - mimeapps.list (~/.config and the old ~/.local/share/applications place): only the values equal
    to an old id become the new id, in place (order kept, a value already there not added twice);
    every other line stays byte for byte.  A copy is kept in install-backup first.
  - xfce4 helpers.rc FileManager=<legacy> -> nfua-explorer; helper nfua-explorer.desktop
    written, the old helper file moved into the backup.
  - autostart: legacy fmproxy entry removed (install.sh wrote nfua-explorer-fmproxy);
    legacy background entry (Fast start on) becomes nfua-explorer-background.desktop.
undo puts the old ids back the same way (mimeapps.list: the backup only when the file is still
exactly what install left, else the new ids are rewritten back in place, so later changes stay).

Paths come from XDG_CONFIG_HOME / XDG_DATA_HOME (tests point them at a throwaway home).
"""
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
APP_DIR = os.path.dirname(HERE)
HOME = os.path.expanduser("~")
CONFIG = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
DATA = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
APPS = os.path.join(DATA, "applications")
AUTOSTART = os.path.join(CONFIG, "autostart")
HELPERS = os.path.join(DATA, "xfce4", "helpers")
HELPERS_RC = os.path.join(CONFIG, "xfce4", "helpers.rc")
BACKUP = os.path.join(DATA, "nfua", "explorer", "install-backup")
STATE = os.path.join(BACKUP, "rename-2b.json")
MIMEAPPS = (os.path.join(CONFIG, "mimeapps.list"), os.path.join(APPS, "mimeapps.list"))
STAMP = time.strftime("%Y%m%d-%H%M%S")

# old launcher id -> new: the `launcher` rows of nfua_common (0.2.25, apps.table()), the Explorer's own
OWN = ("nfua-explorer", "nfua-explorer-this-pc")
HELPER_NEW = "nfua-explorer"


def _library_dirs():
    """Where nfua_common is looked for: $NFUA_COMMON, else the sibling nfua-common folder."""
    cand = os.path.join(os.path.dirname(APP_DIR), "nfua-common")
    for d in (os.environ.get("NFUA_COMMON"), cand):
        if d and os.path.isdir(os.path.join(d, "nfua_common")):
            yield d


def _load_apps():
    for d in _library_dirs():
        if d not in sys.path:
            sys.path.insert(0, d)
        try:
            from nfua_common import apps            # noqa: E402
            return apps
        except Exception:
            continue
    try:
        from nfua_common import apps                # noqa: E402
        return apps
    except Exception:
        return None


def _old_app():
    apps = _load_apps()
    if apps is None:
        return None
    olds = [n for n in apps.names(HELPER_NEW, kind="folder")[1:] if n != HELPER_NEW]
    return olds[0] if olds else None


HELPER_OLD = _old_app()
OLD_DATA = os.path.join(DATA, HELPER_OLD) if HELPER_OLD else None
OLD_CONFIG = os.path.join(CONFIG, HELPER_OLD) if HELPER_OLD else None
AUTOSTARTS = ({HELPER_OLD + "-fmproxy.desktop": "nfua-explorer-fmproxy.desktop",
               HELPER_OLD + "-background.desktop": "nfua-explorer-background.desktop"}
              if HELPER_OLD else {})


def pairs():
    """{old id: new id} without .desktop, from the library's `launcher` rows."""
    apps = _load_apps()
    if apps is None:
        raise SystemExit("migrate.py: the shared library (nfua_common) was not found; nothing changed")
    rows = apps.table()["launcher"]
    return {old: new for new in OWN for old in rows.get(new, [])}


def use_backup_dir():
    """Any legacy data folder is copied once to ~/.local/share/nfua/explorer (nfua_common
    paths.migrate); BACKUP / STATE follow the folder that exists (the old one while the copy
    could not be made)."""
    global BACKUP, STATE
    if OLD_DATA:
        try:
            _load_apps()                      # puts the library on sys.path
            from nfua_common import paths
            paths.migrate("explorer", OLD_DATA, kind="data")
        except BaseException:
            pass
        if not os.path.isdir(os.path.dirname(BACKUP)) and os.path.isdir(OLD_DATA):
            BACKUP = os.path.join(OLD_DATA, "install-backup")
    STATE = os.path.join(BACKUP, "rename-2b.json")


def log(msg):
    print(msg, flush=True)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def keep(path, label=None):
    """A copy of PATH into the backup folder (name.before-STAMP); returns the copy's path."""
    text = read(path)
    if text is None:
        return None
    dst = os.path.join(BACKUP, "%s.before-%s" % (label or os.path.basename(path), STAMP))
    write(dst, text)
    return dst


def sha(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(st):
    write(STATE, json.dumps(st, indent=1) + "\n")


# ---------------------------------------------------------------- mimeapps.list
_ROW = re.compile(r"^(\s*[^#\[=\s][^=]*=)(.*?)(\s*)$")


def rewrite_mimeapps(text, mapping):
    """Only values equal to a key of MAPPING (ids WITH .desktop) change; order kept, no doubles."""
    out = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        nl = line[len(body):]
        m = _ROW.match(body)
        if m:
            vals = m.group(2).split(";")
            if any(v.strip() in mapping for v in vals):
                seen, new = set(), []
                for v in vals:
                    w = mapping.get(v.strip(), v.strip())
                    if w and w in seen:
                        continue
                    seen.add(w)
                    new.append(w)
                body = m.group(1) + ";".join(new) + m.group(3)
        out.append(body + nl)
    return "".join(out)


def ids(d):
    return {k + ".desktop": v + ".desktop" for k, v in d.items()}


# ---------------------------------------------------------------- the launchers
def entry_lines(text):
    return text.splitlines()


def old_full_text(new_text, old_id, new_id):
    """undo: the old launcher as it was (the new one under its old icon name)."""
    return "\n".join(l.replace("Icon=" + new_id, "Icon=" + old_id) if l.startswith("Icon=") else l
                     for l in entry_lines(new_text)) + "\n"


HELPER = """[Desktop Entry]
Version=1.0
Icon=%(icon)s
Type=X-XFCE-Helper
Name=File Explorer
StartupNotify=false
X-XFCE-Binaries=python3;
X-XFCE-Category=FileManager
X-XFCE-Commands=/usr/bin/python3 %(app)s/run.py
X-XFCE-CommandsWithParameter=/usr/bin/python3 %(app)s/run.py "%%s"
"""


def set_helpers_rc(name):
    text = read(HELPERS_RC)
    if text is None:
        return False
    new = re.sub(r"(?m)^FileManager=.*$", "FileManager=" + name, text) if re.search(r"(?m)^FileManager=", text) \
        else text + ("" if text.endswith("\n") or not text else "\n") + "FileManager=%s\n" % name
    if new != text:
        keep(HELPERS_RC, "helpers.rc")
        write(HELPERS_RC, new)
        return True
    return False


# ---------------------------------------------------------------- commands
def install():
    pr = pairs()
    st = load_state()
    st.setdefault("installed", STAMP)
    # 1) the new launchers must be there (install.sh writes them first).  No hidden alias under an old
    #    id is written any more (phase 4 wave 2c); an old file still there is left alone.
    for old, new in pr.items():
        if read(os.path.join(APPS, new + ".desktop")) is None:
            log("missing   %s (install.sh writes it first); stopped" % (new + ".desktop"))
            return 1
    # 2) mimeapps.list
    m = ids(pr)
    for path in MIMEAPPS:
        text = read(path)
        if text is None:
            continue
        new = rewrite_mimeapps(text, m)
        if new != text:
            st.setdefault("mimeapps", {})[path] = {"backup": keep(path, os.path.basename(os.path.dirname(path)) + "-mimeapps.list")}
            write(path, new)
            st["mimeapps"][path]["after"] = sha(new)       # undo puts the backup back only while it is this
            log("mimeapps  %s: %d value(s) to the new ids" % (path, sum(text.count(o) for o in m)))
    # 3) the Xfce file manager helper
    hp_new = os.path.join(HELPERS, HELPER_NEW + ".desktop")
    want = HELPER % {"icon": HELPER_NEW, "app": APP_DIR}
    if read(hp_new) != want:
        write(hp_new, want)
        log("helper    %s" % hp_new)
    if HELPER_OLD:
        hp_old = os.path.join(HELPERS, HELPER_OLD + ".desktop")
        if os.path.exists(hp_old):
            keep(hp_old, "xfce4-helper-" + os.path.basename(hp_old))
            os.remove(hp_old)
            log("helper    old %s kept in the backup" % hp_old)
    if set_helpers_rc(HELPER_NEW):
        log("helpers   FileManager=%s" % HELPER_NEW)
    # 4) autostart: the new names only
    for old, new in AUTOSTARTS.items():
        op, np_ = os.path.join(AUTOSTART, old), os.path.join(AUTOSTART, new)
        if os.path.exists(op):
            if not os.path.exists(np_) and old.endswith("background.desktop"):
                write(np_, read(op) or "")
                log("autostart %s (Fast start was on)" % np_)
            keep(op, "autostart-" + old)
            os.remove(op)
            log("autostart old %s removed (kept in the backup)" % op)
    save_state(st)
    log("rename    done (state %s)" % STATE)
    return 0


def undo():
    pr = pairs()
    st = load_state()
    # 1) the old launchers back in full, the new ones out
    for old, new in pr.items():
        np_ = os.path.join(APPS, new + ".desktop")
        nt = read(np_)
        op = os.path.join(APPS, old + ".desktop")
        if nt is not None:
            write(op, old_full_text(nt, old, new))
            os.remove(np_)
            log("launcher  %s back, %s removed" % (old + ".desktop", new + ".desktop"))
    # 2) mimeapps.list
    back = {v: k for k, v in ids(pr).items()}
    for path in MIMEAPPS:
        text = read(path)
        if text is None:
            continue
        rec = st.get("mimeapps", {}).get(path, {})
        bk = rec.get("backup")
        if bk and rec.get("after") == sha(text) and read(bk) is not None:
            write(path, read(bk))
            log("mimeapps  %s: the copy from before the rename put back" % path)
        else:
            new = rewrite_mimeapps(text, back)
            if new != text:
                write(path, new)
                log("mimeapps  %s: the new ids written back as the old ones" % path)
    # 3) helper
    hp_new = os.path.join(HELPERS, HELPER_NEW + ".desktop")
    if HELPER_OLD:
        hp_old = os.path.join(HELPERS, HELPER_OLD + ".desktop")
        write(hp_old, HELPER % {"icon": "system-file-manager", "app": APP_DIR})
        if set_helpers_rc(HELPER_OLD):
            log("helpers   FileManager=%s" % HELPER_OLD)
    if os.path.exists(hp_new):
        os.remove(hp_new)
    # 4) autostart: the old names
    for old, new in AUTOSTARTS.items():
        op, np_ = os.path.join(AUTOSTART, old), os.path.join(AUTOSTART, new)
        if os.path.exists(np_):
            write(op, read(np_) or "")
            os.remove(np_)
            log("autostart %s back" % op)
    if os.path.exists(STATE):
        os.replace(STATE, STATE + ".undone-" + STAMP)
    return 0


def _retire(old, new_dir):
    """OLD renamed to <old>.migrated-<date> once NEW_DIR holds the copy (never deleted)."""
    if not os.path.isdir(old) or os.path.islink(old):
        log("old       %s: not there" % old)
        return 0
    if not os.path.isdir(new_dir) or os.path.realpath(new_dir) == os.path.realpath(old):
        log("old       %s is still the folder in use (not copied yet: start the Explorer once); kept" % old)
        return 1
    dst, n = old + ".migrated-" + time.strftime("%Y%m%d"), 1
    while os.path.exists(dst):
        dst = old + ".migrated-%s-%d" % (time.strftime("%Y%m%d"), n)
        n += 1
    os.rename(old, dst)
    log("old       %s -> %s" % (old, dst))
    return 0


def _unretire(old):
    if os.path.exists(old):
        return
    base, name = os.path.dirname(old), os.path.basename(old) + ".migrated-"
    try:
        found = sorted((n for n in os.listdir(base) if n.startswith(name)),
                       key=lambda n: os.path.getmtime(os.path.join(base, n)))
    except OSError:
        return
    if found:
        os.rename(os.path.join(base, found[-1]), old)
        log("old       %s back" % old)


def retire_old():
    """install.sh --retire-old: any legacy config and data folders (copied to nfua/explorer at the
    first start / install) renamed to <old>.migrated-<date>.  Safe since 2026-11-21: every other
    program that reads the Explorer's settings takes ~/.config/nfua/explorer first."""
    if not OLD_CONFIG or not OLD_DATA:
        return 0
    rc = _retire(OLD_CONFIG, os.path.join(CONFIG, "nfua", "explorer"))
    return max(rc, _retire(OLD_DATA, os.path.join(DATA, "nfua", "explorer")))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    use_backup_dir()
    if cmd == "backup-dir":                   # install.sh: the folder for its own copies
        print(BACKUP)
        sys.exit(0)
    if cmd == "install":
        sys.exit(install())
    if cmd == "undo":
        if OLD_CONFIG:
            _unretire(OLD_CONFIG)
        if OLD_DATA:
            _unretire(OLD_DATA)
        sys.exit(undo())
    if cmd == "retire-old":
        sys.exit(retire_old())
    print(__doc__)
    sys.exit(2)
