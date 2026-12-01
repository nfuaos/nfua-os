#!/usr/bin/env python3
"""Install the OSD's command.

    install.py               ~/.local/bin/nfua-osd (a wrapper around run.py); the settings
                             folder moves to ~/.config/nfua/osd (copied once, the old folder is
                             renamed to <old>.migrated-<date>); Xfce volume keys that still run the
                             old command are pointed at nfua-osd. An autostart entry installed
                             before stays installed (under the new name). No old-name command
                             is created (an old link left by an earlier install is not touched).
    install.py --autostart   also ~/.config/autostart/nfua-osd.desktop (`nfua-osd --daemon`),
                             so the first key of a session shows the panel at once instead of
                             after the ~0.4 s cold start
    install.py --nightlight  also ~/.config/autostart/nfua-nightlight.desktop
                             (`nfua-osd nightlight --daemon`: follows the schedule from login)
    install.py --keys        bind the volume keys (XF86AudioRaiseVolume / LowerVolume / Mute) to
                             nfua-osd whatever they run now (undo puts the old commands back);
                             and, ONLY WHERE THE KEY IS FREE (no Xfce command or window manager
                             shortcut on it: an existing binding is never overwritten, it is
                             reported as taken) and the hardware is there:
                               XF86AudioPrev / Play / Next / Stop / Pause -> media prev|play|...
                               XF86RFKill -> airplane key                  (radios present)
                               XF86TouchpadToggle / On / Off -> touchpad toggle|on|off
                                                                           (a touchpad present)
                               XF86MonBrightnessUp / Down -> brightness up|down
                                                                           (a laptop panel present)
    install.py --keys --dry-run
                             the key plan only (bind / taken / ours / no hardware), nothing is
                             written (read-only: allowed anywhere)
    install.py --undo        removes exactly what was installed (a file changed since is kept
                             and reported), puts the key commands and the old settings folder back
    install.py --status      what is installed (kept_old_names: old names still written; none)
    install.py --system --destdir DIR
                             the package layout for the distro (nfua_common Stage, contract K1): the
                             code in DIR/usr/lib/nfua/nfua-osd, the command DIR/usr/bin/nfua-osd and
                             the NFUA session's login entry DIR/etc/xdg/xdg-nfua/autostart/nfua-osd.desktop
                             (`nfua-osd --daemon`, OnlyShowIn=XFCE;). Nothing else: the volume, media
                             and laptop keys are [[hotkey]] rows of packaging/package.toml (the NFUA
                             session's shortcut table), no xfconf, no home folder, nothing started.
                             The night light keeps starting on demand (`nightlight on`, no login entry).
"""

import glob
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                 # noqa: E402  (puts the library on sys.path)
from nfua_common import installer, paths    # noqa: E402

APP = wire.APP
OLD = wire.OLD_APP
# Old names this install still writes (none since phase 4 wave 2c: the old command link is
# neither created nor removed here; an old link an earlier install made is left to the coordinator).
KEPT = {}
VOLUME_KEYS = (("XF86AudioRaiseVolume", "up"), ("XF86AudioLowerVolume", "down"), ("XF86AudioMute", "mute"))
# Bound by --keys only where free; the third field names the hardware the key needs (None: any PC).
FREE_KEYS = (("XF86AudioPrev", "media prev", None), ("XF86AudioPlay", "media play", None),
             ("XF86AudioNext", "media next", None), ("XF86AudioStop", "media stop", None),
             ("XF86AudioPause", "media pause", None),
             ("XF86RFKill", "airplane key", "radios"),
             ("XF86TouchpadToggle", "touchpad toggle", "touchpad"),
             ("XF86TouchpadOn", "touchpad on", "touchpad"), ("XF86TouchpadOff", "touchpad off", "touchpad"),
             ("XF86MonBrightnessUp", "brightness up", "panel"),
             ("XF86MonBrightnessDown", "brightness down", "panel"))
HARDWARE = {"radios": "no radios (rfkill)", "touchpad": "no touchpad", "panel": "no laptop panel"}


def has_hardware(what):
    """Is the hardware a laptop-only key needs here? Read only (sysfs, udev's database)."""
    if what is None:
        return True
    try:
        if what == "radios":
            import radios
            return bool(radios.radios())
        if what == "touchpad":
            import touchpad
            return touchpad.present()
        if what == "panel":
            import backlight
            return bool(backlight.panels())
    except Exception:
        return False
    return False


def key_plan(ins):
    """[(key, command words, verdict, detail)] for FREE_KEYS: verdict bind | ours | taken |
    absent. `ours` = bound by an earlier --keys (in the install record), kept up to date;
    `taken` = something else runs on that key (left alone)."""
    out = []
    for key, words, hw in FREE_KEYS:
        prop = ins.hotkey_prop(key)
        now = ins._xget(prop)
        wm = ins._xget("/xfwm4/custom/" + key)
        rec = ins.state.get("hotkeys", {}).get(prop)
        if rec is not None and now == rec.get("ours"):
            out.append((key, words, "ours", now))
        elif now or wm:
            out.append((key, words, "taken", now or "window manager: %s" % wm))
        elif not has_hardware(hw):
            out.append((key, words, "absent", HARDWARE[hw]))
        else:
            out.append((key, words, "bind", ""))
    return out


def _new_installer():
    return installer.Installer(APP, here=HERE, state_file=paths.config_dir(wire.CONFIG_APP, "install-state.json"))


def _drop(ins, path):
    """Take back one file an earlier install wrote (an old-name autostart entry): only when it
    is still ours; what was there before it comes back. True when it was ours."""
    rec = ins.state["files"].get(path)
    if rec is None:
        return False
    if os.path.lexists(path) and not ins._is_ours(path, rec):
        ins.problems.append("%s was changed since the install: left as it is" % path)
        return False
    before = rec["before"]
    if os.path.lexists(path):
        os.unlink(path)
    if before["kind"] == "link":
        os.symlink(before["target"], path)
    elif before["kind"] in ("text", "binary"):
        data = before["text"].encode("utf-8") if before["kind"] == "text" else bytes.fromhex(before["hex"])
        with open(path, "wb") as f:
            f.write(data)
        os.chmod(path, before.get("mode", 0o644))
    del ins.state["files"][path]
    ins.say("removed", path, "(old name)")
    return True


def _forget_gone(ins, path):
    """An old-name file an earlier install made that is gone now (moved out by the coordinator):
    drop it from the record, so --status does not list it as missing. What was there before the
    first install was nothing (the record says so), so --undo ends in the same state. A file
    that is still there is left alone and stays in the record (--undo takes it back)."""
    rec = ins.state["files"].get(path)
    if rec is not None and not os.path.lexists(path) and rec.get("before", {}).get("kind") == "absent":
        del ins.state["files"][path]
        ins.say("forgot", path, "(old name, gone)")


def _old_config():
    return wire.old_config()


def _retire_old_config(ins):
    """After the copy: rename the old settings folder to <old>.migrated-<date> (never deleted)."""
    old = _old_config()
    if not old or not os.path.isdir(old) or os.path.islink(old) or paths.migrated_from(wire.CONFIG_APP) != old:
        return
    dest = "%s.migrated-%s" % (old, time.strftime("%Y-%m-%d"))
    n = 1
    while os.path.lexists(dest):
        n += 1
        dest = "%s.migrated-%s.%d" % (old, time.strftime("%Y-%m-%d"), n)
    os.rename(old, dest)
    ins.state["old_config"] = {"from": old, "to": dest}
    ins.say("renamed", old, "->", dest)


def _xfce_running():
    import subprocess
    try:
        return subprocess.run(["xfconf-query", "-c", installer.Installer.XFCE_KEYS, "-l"],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def dry_run(opts):
    """--dry-run: what --keys would do with the keys, nothing written."""
    ins = _new_installer()
    if not _xfce_running():
        print("%s: xfconf does not answer (no Xfce session bus): nothing to plan" % APP, file=sys.stderr)
        return False
    for key, what in VOLUME_KEYS:
        now = ins._xget(ins.hotkey_prop(key))
        cmd = "%s volume %s" % (ins.bin(APP), what)
        print("%-22s %-6s %s%s" % (key, "ours" if now == cmd else "bind", cmd,
                                   "" if now == cmd else "   (now: %s)" % now))
    for key, words, verdict, detail in key_plan(ins):
        print("%-22s %-6s %s %s%s" % (key, verdict, ins.bin(APP), words,
                                      "   (%s)" % detail if detail else ""))
    return True


def _compile_cli_binary():
    cc = shutil.which("gcc") or shutil.which("cc")
    src = os.path.join(HERE, "native", "osd_cli.c")
    if not cc or not os.path.isfile(src):
        return None
    out_dir = os.path.join(HERE, "build")
    os.makedirs(out_dir, exist_ok=True)
    out_bin = os.path.join(out_dir, APP)
    defines = ['-DRUN_PY="%s"' % os.path.join(HERE, "run.py").replace("\\", "\\\\").replace('"', '\\"')]
    if wire.LIBRARY:
        defines.append('-DNFUA_COMMON_DIR="%s"' % wire.LIBRARY.replace("\\", "\\\\").replace('"', '\\"'))
    subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror", "-s"] + defines + [src, "-o", out_bin], check=True)
    with open(out_bin, "rb") as f:
        return f.read()


def _install_launcher(ins):
    data = _compile_cli_binary()
    if data is not None:
        ins.write(ins.bin(APP), data, mode=0o755)
    else:
        ins.launcher(APP, ["/usr/bin/python3", os.path.join(HERE, "run.py")])


def install(opts):
    if "--dry-run" in opts:
        return dry_run(opts)
    res = wire.migrate()                     # settings (and the old install record) to ~/.config/nfua/osd
    if res and res.get("done"):
        print("settings copied", res["old"], "->", res["new"])
    ins = _new_installer()
    old_bin = ins.bin(OLD) if OLD else None
    autostart = "--autostart" in opts or (bool(OLD) and ins.autostart_path(OLD) in ins.state["files"]) \
        or ins.autostart_path(APP) in ins.state["files"]
    nightlight = "--nightlight" in opts or ins.autostart_path("nfua-nightlight") in ins.state["files"]
    _install_launcher(ins)
    if OLD:
        _forget_gone(ins, old_bin)               # the old command link: never made again
        _drop(ins, ins.autostart_path(OLD))
    if autostart:
        ins.autostart(APP, Name="Volume and brightness indicator",
                      Comment="Volume / brightness indicator on screen (resident, idle while hidden)",
                      Exec="%s --daemon" % ins.bin(APP))
    if nightlight:
        ins.autostart("nfua-nightlight", Name="Night light",
                      Comment="Warmer screen colour by schedule (restores the colour on exit)",
                      Exec="%s nightlight --daemon" % ins.bin(APP))
    if "--keys" in opts or _xfce_running():
        for key, what in VOLUME_KEYS:
            prop = ins.hotkey_prop(key)
            now = ins._xget(prop) or ""
            words = now.split()
            runs_old = bool(OLD) and bool(words) and os.path.basename(words[0]) == OLD
            if "--keys" in opts or runs_old or prop in ins.state.get("hotkeys", {}):
                ins.xfce_hotkey(key, "%s volume %s" % (ins.bin(APP), what))
        for key, words, verdict, detail in key_plan(ins):
            if verdict == "bind" and "--keys" in opts:
                ins.xfce_hotkey(key, "%s %s" % (ins.bin(APP), words))
            elif verdict == "ours":           # bound before: the command path kept current
                ins.xfce_hotkey(key, "%s %s" % (ins.bin(APP), words))
            elif verdict == "taken" and "--keys" in opts:
                print("%s install: %s is taken (%s): left as it is" % (APP, key, detail))
            elif verdict == "absent" and "--keys" in opts:
                print("%s install: %s not bound: %s here" % (APP, key, detail))
    _retire_old_config(ins)
    ins.finish()
    for p in ins.problems:
        print("%s install: %s" % (APP, p), file=sys.stderr)
    return True


def undo(opts):
    ins = _new_installer()
    moved = ins.state.get("old_config")
    ok = ins.undo()
    if moved and os.path.isdir(moved["to"]) and not os.path.lexists(moved["from"]):
        os.rename(moved["to"], moved["from"])
        print("restored", moved["from"])
    elif not moved:
        old = _old_config()
        if old:
            found = sorted(glob.glob(glob.escape(old) + ".migrated-*"))
            if found and not os.path.lexists(old):
                os.rename(found[-1], old)
                print("restored", old)
    return ok


def status(opts):
    ins = _new_installer()
    print(json.dumps({"files": dict(ins.status()), "hotkeys": ins.hotkey_status() if ins.state.get("hotkeys") else [],
                      "settings": paths.config_dir(wire.CONFIG_APP), "old_settings": ins.state.get("old_config"),
                      "kept_old_names": KEPT}, indent=1))
    return True


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the files of the package nfua-osd."""
    st.code(extra_skip=("packaging", "native", "build"), skip_globs=installer.CODE_SKIP_GLOBS + (".git",))
    st.cc("/usr/bin/" + APP, [os.path.join("native", "osd_cli.c")],
          defines={"RUN_PY": st.app_dir() + "/run.py"},
          cflags=("-O2", "-Wall", "-Wextra", "-Werror", "-s"))
    st.autostart(APP, Name="Volume and brightness indicator",
                 Comment="Volume / brightness indicator on screen (resident, idle while hidden)",
                 Exec="%s --daemon" % APP)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status,
                                  options=("--autostart", "--nightlight", "--keys", "--dry-run"),
                                  system=system, app=APP))
