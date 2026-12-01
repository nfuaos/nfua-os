"""Writing an added game: `launch.sh` (the chosen compatibility tool, the prefix, the program; the
sandbox when chosen), `icon.png` from the program's own icon, shortcuts on the desktop and in the
menu (they start the game through the Game Library, so its per-game choices apply) and the
record `.nfua-install.json` that the library, uninstall and a cancelled setup read.

The library finds the game as a folder of ~/Games (launch.sh + prefix/) as soon as the record
says "done"; nothing else is registered."""
import json
import os
import re
import shlex
import time

from nfua_common import config

from .. import APP, local, pe
from . import sandbox

RECORD = local.INSTALL_RECORD
DLL_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
NO_BWRAP = "the sandbox needs bwrap, which is not installed: launch.sh was not written (the game never starts unsandboxed)"


class Failed(Exception):
    """A launcher that cannot be written safely (setup.job.Failed is this class)."""


# ---------------------------------------------------------------------------------- record
def record_path(folder):
    return os.path.join(folder, RECORD)


def read_record(folder):
    try:
        with open(record_path(folder), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def write_record(folder, rec):
    rec = dict(rec, format=1, updated=int(time.time()))
    config.atomic_write(record_path(folder), json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
    return rec


def unfinished(folder):
    """True while a setup is still running there (or it stopped half way)."""
    rec = read_record(folder)
    return bool(rec) and rec.get("state") != "done"


# -------------------------------------------------------------------------------- launcher
def own_command():
    from nfua_common import paths
    b = os.path.join(os.path.expanduser("~"), ".local", "bin", APP)
    if os.path.isfile(b) and not paths.in_test():
        return b
    return APP


def launcher_text(name, exe, folder, tool_path, steam_root, sbox=None, dlls=()):
    """launch.sh for one game. exe inside the folder is written relative to it ("$DIR"/...).

    Every name from the game's files (the program's path, Steam's folder) is quoted for the shell
    so nothing in a file name runs before the sandbox starts; DLL names that are not plain words
    and a sandbox without bwrap raise Failed (never an unsandboxed launcher)."""
    q = shlex.quote
    rel = os.path.relpath(exe, folder) if (exe + os.sep).startswith(folder.rstrip(os.sep) + os.sep) else None
    exe_line = 'GAME_EXE="$DIR"/%s' % q(rel) if rel else "GAME_EXE=%s" % q(exe)
    bad = [d for d in dlls if not isinstance(d, str) or not DLL_NAME.match(d)]
    if bad:
        raise Failed("unsafe DLL name in the record: %r (launch.sh was not written)" % bad[0])
    words = None
    if sbox and sbox.get("on"):
        words = sandbox.base(sbox.get("writable") or [], sbox.get("network"), tool_path, steam_root)
        if not words:
            raise Failed(NO_BWRAP)
    proton = os.path.join(tool_path, "proton") if tool_path else ""
    lines = [
        "#!/usr/bin/env bash",
        "# %s: written by the Game Library (NFUA OS) on %s." % (" ".join(name.splitlines()), time.strftime("%Y-%m-%d")),
        "# The Game Library starts it with the game's own choices (Game Mode, overlay, frame cap);",
        "# variables set before it win. Change the compatibility tool on the next line (PROTON=).",
        'DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"',
        "PROTON=%s" % q(proton),
        exe_line,
        'export STEAM_COMPAT_DATA_PATH="$DIR/prefix"',
    ]
    if steam_root:
        lines += ['[ -n "${STEAM_COMPAT_CLIENT_INSTALL_PATH:-}" ] || STEAM_COMPAT_CLIENT_INSTALL_PATH=%s' % q(steam_root),
                  "export STEAM_COMPAT_CLIENT_INSTALL_PATH"]
    else:
        lines.append('export STEAM_COMPAT_CLIENT_INSTALL_PATH="${STEAM_COMPAT_CLIENT_INSTALL_PATH:-$HOME/.steam/steam}"')
    lines += [
        "# Performance overlay: loaded hidden, Alt+R shows / hides it; MANGOHUD=0 turns it off.",
        'export MANGOHUD="${MANGOHUD:-1}"',
        'export DXVK_HUD="${DXVK_HUD:-}"',
    ]
    if dlls:
        lines += ["# Widescreen fix added by the Game Library: its loader DLL comes first (native, then built-in).",
                  'export WINEDLLOVERRIDES="${WINEDLLOVERRIDES:-%s}"' % ";".join("%s=n,b" % d for d in dlls)]
    lines += [
        'if [ ! -x "$PROTON" ]; then     # the chosen build was removed: the newest GE-Proton, else Steam\'s Proton',
        '    PROTON=$(ls -d "$HOME"/.steam/root/compatibilitytools.d/GE-Proton[0-9]*/proton '
        '"$HOME"/.steam/steam/compatibilitytools.d/GE-Proton[0-9]*/proton 2>/dev/null | sort -V | tail -n 1)',
        '    [ -x "$PROTON" ] || PROTON=$(ls -d "$HOME"/.steam/steam/steamapps/common/Proton\\ [0-9]*/proton '
        '2>/dev/null | sort -V | tail -n 1)',
        "fi",
        'cd "$(dirname "$GAME_EXE")" || exit 1',
    ]
    if words:
        lines += sandbox.shell_lines(bool(sbox.get("network")))
        lines.append("# Sandbox (untrusted source): only prefix/ and the game's files are writable%s;"
                     % ("" if sbox.get("network") else ", no network"))
        lines.append("# no session bus, keyring, shell app sockets, host shared memory or other processes.")
        lines.append("exec %s \"${%s[@]}\" -- \"$PROTON\" run \"$GAME_EXE\" \"$@\""
                     % (" ".join(q(w) for w in words), sandbox.ARRAY))
    else:
        lines.append('exec "$PROTON" run "$GAME_EXE" "$@"')
    return "\n".join(lines) + "\n"


def check_launcher(rec):
    """Raise Failed when launch.sh could not be written for this record (before changing anything)."""
    launcher_text(rec.get("name") or "", rec.get("exe") or "", rec.get("folder") or "",
                  (rec.get("tool") or {}).get("path"), rec.get("steam_root"), rec.get("sandbox"), fix_dlls(rec))


def fix_dlls(rec):
    return sorted({d for fx in rec.get("fixes") or [] for d in fx.get("dlls") or []})


def _write_launcher(rec, exe):
    folder = rec["folder"]
    text = launcher_text(rec["name"], exe, folder, (rec.get("tool") or {}).get("path"),
                         rec.get("steam_root"), rec.get("sandbox"), fix_dlls(rec))
    launch = os.path.join(folder, "launch.sh")
    config.atomic_write(launch, text)
    os.chmod(launch, 0o755)
    return launch


def rewrite_launcher(rec):
    """launch.sh again from the record (after a fix was added or removed)."""
    return _write_launcher(rec, rec["exe"])


def icon_png(exe):
    """PNG bytes of a program's biggest icon (b"" when it has none)."""
    fmt, data = pe.icon_bytes(exe)
    if fmt == "png" or not data:
        return data
    try:
        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
        from PyQt6.QtGui import QImage
    except ImportError:
        return b""
    img = QImage()
    if not img.loadFromData(data, "ICO") or img.isNull():
        return b""
    buf = QByteArray()
    dev = QBuffer(buf)
    dev.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(dev, "PNG")
    dev.close()
    return bytes(buf)


# -------------------------------------------------------------------------------- shortcuts
def shortcut_paths(name, environ=None):
    env = os.environ if environ is None else environ
    home = os.path.expanduser("~")
    fname = "nfua-game-%s.desktop" % local.slug(name)
    menu = os.path.join(env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"), "applications", fname)
    desk = os.path.join(local._xdg_desktop(home, env), fname)
    return {"desktop": desk, "menu": menu}


def shortcut_text(name, game_id, icon, folder):
    return "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=%s" % name.replace("\n", " "),
        "Comment=Start %s through the Game Library" % name.replace("\n", " "),
        "Exec=%s --play %s" % (own_command(), shlex.quote(game_id)),
        "Icon=%s" % (icon or "nfua-games"), "Path=%s" % folder, "Terminal=false",
        "Categories=Game;", "X-NFUA-Games-Folder=%s" % folder, ""])


def game_id(folder):
    return "local:" + local.slug(os.path.basename(folder.rstrip(os.sep)))


# ------------------------------------------------------------------------------------ write
def write_game(rec, exe, desktop=True, menu=True, environ=None):
    """Write launch.sh, icon.png, shortcuts; mark the record done. Returns the record."""
    folder = rec["folder"]
    launch = _write_launcher(rec, exe)
    created = list(rec.get("created") or [])
    icon = ""
    png = icon_png(exe)
    if png:
        icon = os.path.join(folder, "icon.png")
        with open(icon, "wb") as f:
            f.write(png)
    shortcuts = []
    sp = shortcut_paths(rec["name"], environ)
    for where, want in (("desktop", desktop), ("menu", menu)):
        if not want:
            continue
        path = sp[where]
        if os.path.exists(path):
            r = read_record_shortcut(path)
            if r != folder:
                continue                      # someone else's file of that name: left alone
        os.makedirs(os.path.dirname(path), exist_ok=True)
        config.atomic_write(path, shortcut_text(rec["name"], game_id(folder), icon, folder))
        os.chmod(path, 0o755)
        shortcuts.append(path)
    rec = dict(rec, exe=exe, launcher=launch, icon=icon, shortcuts=shortcuts, created=created,
               game_id=game_id(folder), state="done")
    return write_record(folder, rec)


def read_record_shortcut(path):
    """The game folder a shortcut written here belongs to ("" when it is not one of ours)."""
    e = local.parse_desktop(path) or {}
    return e.get("X-NFUA-Games-Folder", "")
