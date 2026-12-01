#!/usr/bin/env python3
"""Install the Sound dialog.

    install.py            ~/.local/bin/nfua-sound, nfua-sound.desktop (keywords mmsys.cpl, sound,
                          playback, recording), the icon in each hicolor size. No hotkey, no
                          autostart, not resident.
                          Move to the new names: the old settings folder is copied once to
                          ~/.config/nfua/sound and then renamed to <old>.migrated-<date> (never
                          deleted); icons under the old name from an earlier install are removed.
                          No old-name command or menu entry is created (phase 4 wave 2c); one that
                          is still there is left alone (its removal is the coordinator's).
    install.py --undo     puts back exactly what install.py changed (the old settings folder too)
    install.py --status   what is installed (an old name moved out since is not a problem)
    install.py --system --destdir DIR
                          NFUA OS packaging (contract K1): the package's layout under DIR and nothing
                          else (code in /usr/lib/nfua/nfua-sound, /usr/bin/nfua-sound, the menu
                          entry, the icons drawn off screen); no folder move, no home folder

Callers: `nfua-sound` (Control Panel's Sound, the Settings Sound page's "Sound Control Panel",
the taskbar speaker's "Sounds"), `nfua-sound --tab recording`, `nfua-sound --device NAME`, the
Run box's `mmsys.cpl` (`nfua-sound mmsys.cpl` works too).
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402  (finds the library)
from nfua_common import installer, paths  # noqa: E402

APP = wire.APP
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)
NAME = "Sound"


def ins():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.FILES, "install-state.json"))


def icons():
    """PNG bytes per size, drawn by the app's own code off screen (never on :0)."""
    from nfua_common.qt import widgets
    _qa = widgets.offscreen_gui_app(APP + "-install")
    import icons as ic
    out = {s: widgets.png_bytes(ic.draw("app", s), s) for s in SIZES}
    del _qa
    return out


def set_aside_old_config(i, today=None):
    """After the copy: rename each old settings folder to <old>.migrated-<date> (recorded for
    --undo). Only when the new folder exists, so nothing is ever without a copy."""
    if not os.path.isdir(paths.config_dir(wire.FILES)):
        return
    moved = i.state.setdefault("moved", [])
    for old in wire.old_config_dirs():
        dst = "%s.migrated-%s" % (old, today or time.strftime("%Y%m%d"))
        n = 2
        while os.path.lexists(dst):
            dst = "%s.migrated-%s-%d" % (old, today or time.strftime("%Y%m%d"), n)
            n += 1
        os.rename(old, dst)
        moved.append({"from": old, "to": dst})
        i.say("renamed", old, "->", dst)
    if not moved:
        i.state.pop("moved", None)


def drop_old_icons(i):
    """Icons under an old name that an earlier install of this app created: removed (the hidden
    old menu entry shows the new icon). Anything changed since is left alone."""
    olds = set(wire.old_names())
    for path, rec in list(i.state["files"].items()):
        stem = os.path.splitext(os.path.basename(path))[0]
        if (os.sep + "icons" + os.sep in path and stem in olds and rec["before"]["kind"] == "absent"
                and os.path.lexists(path) and i._is_ours(path, rec)):
            os.unlink(path)
            del i.state["files"][path]
            i.touched_icons = True
            i.say("removed", path)


def menu_keys(command):
    """The menu entry's keys for COMMAND (the user's ~/.local/bin path or the package's command)."""
    return dict(Name=NAME, GenericName=NAME,
                Comment="Change system sound devices: playback, recording, profiles and connectors",
                Exec=command, Icon=APP, Terminal=False, StartupNotify=False,
                Categories="Settings;HardwareSettings;Audio;",
                Keywords="sound;audio;mmsys;mmsys.cpl;playback;recording;speakers;microphone;profile;",
                StartupWMClass=APP)


def install():
    wire.migrate()                       # before the state file makes the new folder
    i = ins()
    set_aside_old_config(i)
    i.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    i.desktop_entry(APP, **menu_keys(i.bin(APP)))
    for s, data in icons().items():
        i.icon_bytes(APP, s, data)
    drop_old_icons(i)                    # no old-name link / hidden entry is made (wave 2c)
    i.finish()
    return True


def undo():
    i = ins()
    for m in reversed(i.state.get("moved", [])):         # the old settings folder back first
        if os.path.isdir(m["to"]) and not os.path.lexists(m["from"]):
            os.rename(m["to"], m["from"])
            i.say("restored", m["from"])
        else:
            i.problems.append("%s: not put back from %s (one of them changed)" % (m["from"], m["to"]))
    i.state.pop("moved", None)
    i._save()
    return i.undo()


def is_old_name(path):
    """A command or menu entry under an old name (recorded by an earlier install)."""
    return os.path.splitext(os.path.basename(path))[0] in set(wire.old_names())


def status():
    i = ins()
    files = {p: ("moved out (old name)" if st == "missing" and is_old_name(p) else st) for p, st in i.status()}
    print(json.dumps({"files": files, "moved": i.state.get("moved", [])}, indent=1))
    return True


SYSTEM_SKIP = ("shots", "tests", "packaging")
SYSTEM_SKIP_FILES = ("install.py", ".git")      # the user installer; a worktree's link file


def system(st):
    """The package's layout under st.destdir: no migration step, nothing in a home folder."""
    st.code(extra_skip=SYSTEM_SKIP, skip_globs=installer.CODE_SKIP_GLOBS + SYSTEM_SKIP_FILES)
    st.launcher(APP, script="run.py")
    keys = menu_keys(APP)
    # desktop-file-validate: "Audio" needs its main category AudioVideo (the user install keeps its line as it is)
    keys["Categories"] = "Settings;HardwareSettings;AudioVideo;Audio;"
    st.desktop_entry(APP, **keys)
    for s, data in sorted(icons().items()):
        st.icon_bytes(APP, s, data)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
