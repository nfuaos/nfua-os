#!/usr/bin/env python3
"""Install the Ctrl+Alt+Del screen (user space only; nothing needs root).

    install.py               builds build/libnfuacadx.so, writes ~/.local/bin/nfua-cad (a wrapper
                             around run.py), ~/.config/autostart/nfua-cad.desktop (`nfua-cad
                             --daemon` at login) and the icon in each hicolor size (the user's set
                             picture, icons/app); binds the Xfce shortcut <Primary><Alt>Delete to
                             `nfua-cad --show` (only when it ran this screen or nothing); then
                             starts the resident as the user unit nfua-cad (`nfua-cad --restart`)
    install.py --no-start    the files only
    install.py --undo        stops the resident, puts back exactly what was there (a file changed
                             since is kept and reported)
    install.py --status      what is installed, and whether the resident runs
    install.py --system --destdir DIR
                             the package layout for the distro (nfua_common Stage, contract K1): the
                             code in DIR/usr/lib/nfua/nfua-cad with build/libnfuacadx.so compiled
                             there (no src/: the packaged copy never rebuilds it), the command
                             DIR/usr/bin/nfua-cad, the icon in each hicolor size and the NFUA
                             session's login entry DIR/etc/xdg/xdg-nfua/autostart/nfua-cad.desktop
                             (`nfua-cad --daemon`, OnlyShowIn=XFCE;). Nothing else: Ctrl+Alt+Del is a
                             [[hotkey]] row of packaging/package.toml, no xfconf, no home folder,
                             nothing started.

Move from the former name (rename phase 4, wave 1): any legacy settings folder is
copied to ~/.config/nfua/cad (by the resident's start, and here) and then renamed to
`<legacy>.migrated-<date>`; the old autostart entry and the old icon files are removed. No old name
is created any more (wave 2c): the former command is neither made nor removed
here (the coordinator owns its removal; an install from before 2c recorded it, so its `--undo`
may put the pre-rename wrapper back). `--undo` puts the pre-rename state back.
"""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_cad import wire                    # noqa: E402  (library path first)
from nfua_common import installer            # noqa: E402

APP = wire.APP                               # nfua-cad
OLD = wire.OLD                               # former name from the transition table, if present
SIZES = (16, 22, 24, 32, 48, 64, 96, 128, 256)     # hicolor sizes of the app icon
HOTKEY = "<Primary><Alt>Delete"


def build():
    r = subprocess.run([os.path.join(HERE, "build.sh")], capture_output=True, text=True)
    if r.returncode != 0:
        print("nfua-cad install: build failed:\n" + r.stdout + r.stderr, file=sys.stderr)
        return False
    return True


def run_cli(*args):
    return subprocess.run([sys.executable, os.path.join(HERE, "run.py"), *args], capture_output=True, text=True,
                          timeout=40)


def old_state_file():
    if not OLD:
        return ""
    return os.path.join(installer.config_home(), OLD, "install-state.json")


def old_files(ins):
    """The old install's own files to remove (autostart entry, icons): from its state file, else the
    names it always used. The old command is not in here (it becomes a link)."""
    if not OLD:
        return []
    paths = []
    try:
        with open(old_state_file(), encoding="utf-8") as f:
            paths = list((json.load(f) or {}).get("files", {}))
    except (OSError, ValueError, AttributeError):
        pass
    paths += [ins.autostart_path(OLD)] + [ins.icon_path(OLD, z) for z in SIZES]
    out = []
    for p in paths:
        if p != ins.bin(OLD) and p not in out:
            out.append(p)
    return out


def retire_old(ins):
    """Remove the old autostart entry and icons, remembering them for --undo."""
    retired = ins.state.setdefault("retired", {})
    for p in old_files(ins):
        if os.path.lexists(p) and p not in retired:
            ins._guard(p)
            retired[p] = ins._snapshot(p)
            os.unlink(p)
            ins.touched_icons |= os.sep + "icons" + os.sep in p
            ins.say("removed (old name)", p)
    ins._save()


def rename_old_config(ins):
    """After the copy, the old settings folder gets the `.migrated-<date>` name (never deleted)."""
    old = wire.old_config_dir()
    if not old:
        return
    new = os.path.dirname(wire.config_file())
    if not os.path.isdir(old) or os.path.islink(old) or not os.path.isdir(new) or ins.state.get("renamed"):
        return
    target = "%s.migrated-%s" % (old, time.strftime("%Y%m%d"))
    ins._guard(target)
    os.rename(old, target)
    ins.state["renamed"] = {"from": old, "to": target}
    ins._save()
    ins.say("renamed", old, "->", target)


def bind_hotkey(ins):
    """<Primary><Alt>Delete -> nfua-cad --show, only when it ran this screen (old or new name) or
    nothing; the previous command is remembered for --undo."""
    prop = ins.hotkey_prop(HOTKEY)
    now = ins._xget(prop)
    if now is not None and (not OLD or OLD not in now) and APP not in now:
        ins.say("hotkey %s runs %r: left as it is" % (HOTKEY, now))
        return
    ins.xfce_hotkey(HOTKEY, "%s --show" % ins.bin(APP))


def install(opts):
    if not build():
        return 1
    ins = installer.Installer(APP, here=HERE)
    ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])
    import appicon                       # the user's set picture (slot cad.app), byte for byte
    appicon.install(ins, APP, SIZES)
    ins.autostart(APP, Name="Ctrl+Alt+Del screen",
                  Comment="Ctrl+Alt+Del screen (resident, idle while hidden)",
                  Exec="%s --daemon" % ins.bin(APP), Icon=APP)
    retire_old(ins)
    bind_hotkey(ins)
    res = wire.migrate()
    ins.say("settings: %s (%s)" % (res.get("new"), res.get("why")))
    rename_old_config(ins)
    ins.finish()
    if "--no-start" not in opts:
        r = run_cli("--restart")
        print((r.stdout + r.stderr).strip())
        if r.returncode != 0:
            return 1
    return True


def undo(opts):
    r = run_cli("--quit")
    print((r.stdout + r.stderr).strip())
    ins = installer.Installer(APP, here=HERE)
    ren = ins.state.pop("renamed", None)
    if ren and os.path.isdir(ren["to"]) and not os.path.lexists(ren["from"]):
        ins._guard(ren["from"])
        os.rename(ren["to"], ren["from"])
        ins.say("renamed back", ren["to"], "->", ren["from"])
    for p, snap in list(ins.state.pop("retired", {}).items()):
        if os.path.lexists(p):
            ins.say("%s exists again: left as it is" % p)
            continue
        ins._guard(p)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if snap["kind"] == "link":
            os.symlink(snap["target"], p)
        elif snap["kind"] in ("text", "binary"):
            data = snap["text"].encode("utf-8") if snap["kind"] == "text" else bytes.fromhex(snap["hex"])
            with open(p, "wb") as f:
                f.write(data)
            os.chmod(p, snap.get("mode", 0o644))
        ins.touched_icons |= os.sep + "icons" + os.sep in p
        ins.say("restored (old name)", p)
    ins._save()
    return ins.undo()


def status(opts):
    ins = installer.Installer(APP, here=HERE)
    r = run_cli("--status")
    try:
        running = json.loads(r.stdout).get("running", False)
    except ValueError:
        running = False
    files = dict(ins.status())
    old = {p: files.pop(p) for p in list(files) if OLD and os.path.basename(p) == OLD}   # an install before 2c recorded it
    print(json.dumps({"files": files, "hotkeys": ins.hotkey_status(), "running": running,
                      "old_names_created": [],
                      "old_command_recorded_by_an_earlier_install": {p: ("present" if os.path.lexists(p) else "removed")
                                                                     for p in old},
                      "old_files_removed": sorted(ins.state.get("retired", {})),
                      "old_config_renamed": ins.state.get("renamed"),
                      "library_built": os.path.exists(os.path.join(HERE, "build", "libnfuacadx.so"))}, indent=1))
    return True


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the files of the package
    nfua-cad. Not shipped: the C source and build script (the library is built here), the repo's
    pictures, design notes, spike and build/ folder, packaging/."""
    import appicon
    from nfua_cad import build as cadbuild
    st.code(extra_skip=("build", "docs", "shots", "spike", "src", "packaging"),
            skip_globs=installer.CODE_SKIP_GLOBS + (".git", "build.sh"))
    st.cc(os.path.join(st.app_dir(), "build", "libnfuacadx.so"), ["src/cadx.c"],
          cflags=tuple(cadbuild.CMD[1:]), libs=tuple(cadbuild.LIBS), mode=0o644)
    st.launcher(APP, script="run.py")
    appicon.install(st, APP, SIZES)
    st.autostart(APP, Name="Ctrl+Alt+Del screen",
                 Comment="Ctrl+Alt+Del screen (resident, idle while hidden)",
                 Exec="%s --daemon" % APP, Icon=APP)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, options=("--no-start",),
                                  system=system, app=APP))
