#!/usr/bin/env python3
"""Install Photo Viewer for this user: launcher, menu entry, icon, background start at login, and
default viewer for picture types.

    install.py            install / update
    install.py --undo     remove what the install wrote (the launcher, menu entry, icon and autostart are put
                          back as they were, the old-name files that were retired come back) and give the picture
                          types back (mimeapps.list restored from the recorded entries)
    install.py --status   list what is installed
    install.py --dry-run  show what would change (with install or --undo)
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing else
                          (code in /usr/lib/nfua/nfua-photoviewer, /usr/bin/nfua-photoviewer, the menu entry with
                          the picture types, the icons byte for byte, the background start in the NFUA session's
                          autostart folder); no home folder, no mimeapps.list (nfua-session's
                          nfua-mimeapps.list makes it the picture default), no old-name retiring

Names: command `nfua-photoviewer`; no command of the old name is created any more, and the menu entry / autostart of the old name are retired (moved aside, `--undo` brings
them back) so no second entry shows. A picture type is taken unless the user picked another default for it in
~/.config/mimeapps.list (system fallbacks such as Gwenview or KolourPaint are replaced); a type that named the
old menu entry is moved to the new one.

Runtime files live in the app's state folder (`~/.local/state/nfua/photoviewer`): the mimeapps.list backup and
the list of taken types (copied there once from the repo's backup/ folder where older installs kept them).
Everything resolves from HOME / XDG_*, so the installer runs unchanged inside a test sandbox."""

import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds nfua_common)
import folder  # noqa: E402
from nfua_common import installer, paths  # noqa: E402

APP = "nfua-photoviewer"
ICON_SIZES = (16, 24, 32, 48, 64, 96, 128, 192, 256)   # hicolor PNGs of the app icon (+ scalable SVG)
NAME = "Photo Viewer"
OLD_APP = wire.OLD_APP
APP_ID = APP + ".desktop"
OLD_APP_ID = (OLD_APP + ".desktop") if OLD_APP else None
PY = "/usr/bin/python3"
AUTOSTART_NAME = APP + "-background"
OLD_AUTOSTART_NAME = (OLD_APP + "-background") if OLD_APP else None
OLD_BACKUP_DIR = os.environ.get("NFUA_PHOTOVIEWER_OLD_BACKUP") or os.path.join(HERE, "backup")
# ^ where installs before the rename kept their runtime files (a copy made before the repo folder lost them)
DRY = False


def home():
    return os.path.expanduser("~")


def mimeapps_path():
    return os.path.join(installer.config_home(), "mimeapps.list")


def state_dir():
    """The app's state folder; the files older installs kept in the repo's backup/ folder are copied there once."""
    paths.migrate("photoviewer", OLD_BACKUP_DIR, kind="state")
    return paths.state_dir("photoviewer", create=True)


def _ins():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir("photoviewer", "install-state.json"))


def picture_mimes():
    """MIME types of every file kind the viewer reads (from the shared MIME database)."""
    from PyQt6.QtCore import QMimeDatabase
    db = QMimeDatabase()
    out = set()
    for ext in sorted(folder.ALL_EXT):
        for m in db.mimeTypesForFileName(f"x.{ext}"):
            n = m.name()
            if n.startswith("image/") or n in ("application/x-krita", "application/x-navi-animation"):
                out.add(n)
    for n in ("image/jpeg", "image/png", "image/gif", "image/webp", "image/avif", "image/heif", "image/heic",
              "image/jxl", "image/tiff", "image/bmp", "image/svg+xml", "image/apng", "image/x-adobe-dng"):
        out.add(n)
    return sorted(out)


def read_mimeapps():
    try:
        with open(mimeapps_path(), encoding="utf-8") as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []


def set_section(lines, section, updates, remove=()):
    """Set keys in an ini section, keeping every other line as it is."""
    out, i, found = [], 0, False
    head = f"[{section}]"
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        if line.strip() != head:
            continue
        found = True
        body = []
        while i < len(lines) and not lines[i].startswith("["):
            body.append(lines[i])
            i += 1
        seen = set()
        new_body = []
        for b in body:
            k = b.split("=", 1)[0].strip() if "=" in b else None
            if k in remove:
                continue
            if k in updates:
                new_body.append(f"{k}={updates[k]}")
                seen.add(k)
            else:
                new_body.append(b)
        while new_body and not new_body[-1].strip():
            new_body.pop()
        for k, v in updates.items():
            if k not in seen:
                new_body.append(f"{k}={v}")
        out.extend(new_body)
        out.append("")
    if not found and updates:
        if out and out[-1].strip():
            out.append("")
        out.append(head)
        out.extend(f"{k}={v}" for k, v in updates.items())
        out.append("")
    return out


def section_values(lines, section):
    vals, cur = {}, None
    for line in lines:
        s = line.strip()
        if s.startswith("["):
            cur = s[1:-1]
            continue
        if cur == section and "=" in s:
            k, v = s.split("=", 1)
            vals[k.strip()] = v.strip()
    return vals


def retire(ins, path):
    """Take an old-name file out of the way; the installer's undo puts it back."""
    if not os.path.lexists(path):
        return
    if path not in ins.state["files"]:
        ins.state["files"][path] = {"before": ins._snapshot(path), "ours": ""}
    os.unlink(path)
    ins.say("retired", path)


def menu_keys(command, mimes, tryexec=None):
    """The menu entry's keys: COMMAND opens a picture (the user's `python3 <repo>/run.py`, the package's
    wrapper); TRYEXEC only in the user install (the package's Exec is the wrapper itself)."""
    keys = dict(Name=NAME, GenericName="Picture Viewer", Comment="View pictures", Exec="%s %%f" % command)
    if tryexec:
        keys["TryExec"] = tryexec
    keys.update(Icon=APP, Terminal=False, Categories="Graphics;Viewer;Photography;",
                Keywords="photo;picture;image;viewer;slideshow;", MimeType=";".join(mimes) + ";",
                StartupNotify=False, StartupWMClass=APP)
    return keys


def background_keys(command):
    """The background start at sign-in (keeps the viewer loaded so pictures open at once)."""
    return dict(Name="Photo Viewer (background)", Comment="Keeps Photo Viewer loaded so pictures open at once",
                Exec="%s --background" % command, Icon=APP, Terminal=False)


def install(opts=()):
    global DRY
    DRY = "--dry-run" in opts
    mimes = picture_mimes()
    if DRY:
        print("would install %s, its menu entry, icon and autostart; take picture types for it"
              % ins_bin())
        return True
    ins = _ins()
    sdir = state_dir()
    backup = os.path.join(sdir, "mimeapps.list.before-photoviewer")
    taken_file = os.path.join(sdir, "taken-types.txt")
    run_cmd = "%s %s" % (PY, os.path.join(HERE, "run.py"))
    ins.launcher(APP, [PY, os.path.join(HERE, "run.py")])
    ins.desktop_entry(APP, **menu_keys(run_cmd, mimes, tryexec=PY))
    import appicon                                            # the user's set picture, byte for byte
    appicon.install(ins, APP, ICON_SIZES, scalable=True)
    ins.autostart(AUTOSTART_NAME, **background_keys(run_cmd))
    if OLD_APP:
        retire(ins, ins.applications(OLD_APP))
        retire(ins, ins.autostart_path(OLD_AUTOSTART_NAME))
        retire(ins, ins.icon_path(OLD_APP, "scalable", "svg"))
    ours = tuple(x for x in (APP_ID, OLD_APP_ID) if x)
    take = []
    lines = read_mimeapps()
    chosen = section_values(lines, "Default Applications")
    for m in mimes:
        mine = [a for a in chosen.get(m, "").split(";") if a]
        if mine and mine[0] not in ours:
            print(f"  left alone: {m} (you chose {mine[0]})")
        else:
            take.append(m)
    if not os.path.exists(backup):
        if os.path.exists(mimeapps_path()):
            shutil.copy2(mimeapps_path(), backup)
        else:
            open(backup, "w").close()
    added = section_values(lines, "Added Associations")
    defaults = {m: APP_ID + ";" for m in take}
    adds = {}
    for m in take:
        old = [a for a in added.get(m, "").split(";") if a and a not in ours]
        adds[m] = ";".join([APP_ID] + old) + ";"
    lines = set_section(lines, "Default Applications", defaults)
    lines = set_section(lines, "Added Associations", adds)
    ins.write(mimeapps_path(), "\n".join(lines).rstrip("\n") + "\n")
    with open(taken_file, "w") as f:
        f.write(time.strftime("# %Y-%m-%d %H:%M\n") + "\n".join(take) + "\n")
    ins.finish()
    print(f"installed: {ins.applications(APP)}\n  default viewer for {len(take)} picture types; backup {backup}")
    return True


def ins_bin():
    return os.path.join(installer.bin_dir(), APP)


def undo(opts=()):
    global DRY
    DRY = "--dry-run" in opts
    sdir = paths.state_dir("photoviewer")
    taken = []
    try:
        taken = [l.strip() for l in open(os.path.join(sdir, "taken-types.txt")) if l.strip() and not l.startswith("#")]
    except OSError:
        pass
    lines = read_mimeapps()
    ours = tuple(x for x in (APP_ID, OLD_APP_ID) if x)
    defaults = section_values(lines, "Default Applications")
    added = section_values(lines, "Added Associations")
    remove_d = {m for m, v in defaults.items() if v.strip(";") in ours}
    upd_a, remove_a = {}, set()
    for m, v in added.items():
        apps = [a for a in v.split(";") if a]
        if any(a in ours for a in apps):
            rest = [a for a in apps if a not in ours]
            if rest:
                upd_a[m] = ";".join(rest) + ";"
            else:
                remove_a.add(m)
    lines = set_section(lines, "Default Applications", {}, remove=remove_d)
    lines = set_section(lines, "Added Associations", upd_a, remove=remove_a)
    if DRY:
        print(f"would remove {len(remove_d)} defaults ({len(taken)} recorded) and what the install wrote")
        return True
    ins = _ins()
    # the mimeapps.list text is changed here (not restored whole: the user may have changed other lines since)
    ins.state["files"].pop(mimeapps_path(), None)
    tmp = mimeapps_path() + ".tmp%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).rstrip("\n") + "\n")
    os.replace(tmp, mimeapps_path())
    ok = ins.undo()
    print("removed; picture types go back to their previous defaults")
    return ok


def status(opts=()):
    for path, st in _ins().status():
        print("%-9s %s" % (st, path))
    return True


# ---- the package (NFUA OS M3; contract K1) -------------------------------------------------------
# repo-only folders: tests, screenshots, docs pictures, packaging, and backup/ (where installs before the
# rename kept this PC's mimeapps backup: personal runtime files, never shipped)
SYSTEM_SKIP = ("shots", "tests", "packaging", "backup", "docs")
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def normalise_modes(st):
    """Executable exactly when the file starts with #! (lintian: no exec bit without one, none missing)."""
    for a in st.files:
        p = st.path(a)
        if a.startswith(st.app_dir() + "/") and os.path.isfile(p) and not os.path.islink(p):
            with open(p, "rb") as f:
                script = f.read(2) == b"#!"
            os.chmod(p, 0o755 if script else 0o644)


def system(st):
    """`install.py --system --destdir DIR`: the package's layout under DIR. Nothing in a home folder: no
    mimeapps.list (the defaults are nfua-session's nfua-mimeapps.list), no state folder, no old-name files
    to retire. The background start goes to the NFUA session's autostart folder (/etc/xdg/xdg-nfua/autostart,
    the same file name nfua-startup's Low-RAM profile switches)."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    normalise_modes(st)
    st.launcher(APP, script="run.py")
    st.desktop_entry(APP, **menu_keys(APP, picture_mimes()))
    import appicon
    have = appicon.files()
    for z in ICON_SIZES:
        st.icon_file(APP, z, have[z])
    st.icon_file(APP, "scalable", appicon.svg())
    st.autostart(AUTOSTART_NAME, **background_keys(APP))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, options=("--dry-run",), system=system,
                                  app=APP))
