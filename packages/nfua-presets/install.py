#!/usr/bin/env python3
"""Install Performance Presets for this user (no root part):

  * the launcher ~/.local/bin/nfua-presets
  * the menu entry nfua-presets.desktop (the editor; action "Show the wheel") and its icon
    (slot presets.app, drawn now)
  * the resident wheel at sign-in: ~/.config/autostart/nfua-presets.desktop (`--daemon`), so the
    wheel opens in a few milliseconds
  * the desktop's middle click on the empty desktop -> `nfua-presets --wheel`, through the
    Desktop's own `--get / --set middle_click` (the old value is kept and put back by --undo;
    a Desktop without --set is left alone and named in the output)

`install.py --status`, `install.py --undo` (exact: what was there before comes back).
`install.py --no-desktop-hook` installs without touching the desktop's middle click.
"""
import json
import os
import subprocess
import sys

GIVEN_LIB = os.environ.get("NFUA_COMMON")          # before wire sets it for this process
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_presets import wire  # noqa: E402,F401
from nfua_presets import APP, DISPLAY_NAME, ID, fence  # noqa: E402
from nfua_common import apps, automation, config, installer, paths  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)
KEY = "middle_click"


def ins():
    return installer.Installer(APP, here=HERE, state_file=os.path.join(paths.config_dir(ID), "install-state.json"))


def hook_file():
    return os.path.join(paths.config_dir(ID), "install-desktop.json")


def argv():
    head = ["env", "NFUA_COMMON=" + GIVEN_LIB] if GIVEN_LIB else []
    return head + ["/usr/bin/python3", os.path.join(HERE, "run.py")]


def _desktop():
    cmd = apps.command("nfua-desktop")
    if cmd and fence.in_harness():
        try:
            fence.check_command(cmd)
        except fence.Refused:
            return None
    return cmd


def _run(args):
    env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=15, env=env, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def _get(cmd):
    rc, out, _err = _run([cmd, "--get", KEY])
    if rc != 0:
        return None
    try:
        v = json.loads(out)
        return v if isinstance(v, str) else (json.dumps(v) if v is not None else "")
    except ValueError:
        return out


def hook_desktop(wheel_cmd):
    """(done, words)."""
    cmd = _desktop()
    if not cmd:
        return False, "the Desktop is not installed: middle click not hooked"
    old = _get(cmd)
    if old is None:
        return False, "the Desktop has no --get / --set %s yet: middle click not hooked" % KEY
    if old == wheel_cmd:
        return True, "the desktop's middle click already shows the wheel"
    rc, out, err = _run([cmd, "--set", "%s=%s" % (KEY, wheel_cmd)])
    if rc != 0:
        return False, "the Desktop refused --set %s (%s)" % (KEY, (err or out)[-200:])
    p = hook_file()
    fence.check_path(p)
    if not os.path.exists(p):                      # the value from before the FIRST install
        config.atomic_write(p, {"command": cmd, "old": old, "ours": wheel_cmd})
    return True, "the desktop's middle click shows the wheel (was %r)" % old


def unhook_desktop():
    p = hook_file()
    rec = config.read(p)
    if not rec:
        return True, None
    cmd = _desktop()
    if not cmd and rec.get("command"):
        cmd = rec.get("command")
        if fence.in_harness():
            try:
                fence.check_command(cmd)
            except fence.Refused:
                cmd = None
    now = _get(cmd) if cmd else None
    if now is None:
        return False, "the Desktop cannot be asked: middle click left as it is (%s)" % p
    if now != rec.get("ours"):
        words = "the desktop's middle click was changed since (%r): left alone" % now
    else:
        old = rec.get("old")
        if old is None:
            old = ""
        rc, out, err = _run([cmd, "--set", "%s=%s" % (KEY, old)])
        if rc != 0:
            return False, "the Desktop refused to take back its old middle click: %s" % (err or out)[-200:]
        words = "the desktop's middle click is back to %r" % old
    fence.check_path(p)
    os.remove(p)
    return True, words


def install(opts=frozenset()):
    i = ins()
    i.launcher(APP, argv())
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_presets.ui import app as appmod
    for z in SIZES:
        pm = appmod.slot_pixmap("presets.app", z, "#0078d7")
        if pm is not None and not pm.isNull():
            i.icon_bytes(APP, z, widgets.png_bytes(pm, z))
    del qa
    exe = i.bin(APP)
    i.desktop_entry(APP, actions={"wheel": {"Name": "Show the wheel", "Exec": exe + " --wheel"},
                                  "start": {"Name": "Start button & wheel", "Exec": exe + " --configure start"}},
                    Name=DISPLAY_NAME, GenericName="Start button & wheel",
                    Comment="Customise the presets wheel and the Start button's patterns",
                    Exec=exe, Icon=APP, Terminal=False, StartupWMClass=APP, Categories=["Settings", "Game", "Qt"],
                    Keywords=["fps", "frame", "cap", "vsync", "game", "preset", "smooth", "performance", "wheel", "start",
                              "button", "logo", "pattern", "glow"])
    i.autostart(APP, Name=DISPLAY_NAME + " wheel", Exec=exe + " --daemon", Icon=APP)
    i.finish()
    print("installed: launcher, menu entry, icon, the wheel at sign-in")
    if "--no-desktop-hook" not in opts:
        ok, words = hook_desktop(exe + " --wheel")
        print(("" if ok else "NOTE: ") + words)
    return True


def undo(opts=frozenset()):
    ok, words = unhook_desktop()
    if words:
        print(("" if ok else "NOTE: ") + words)
    return ins().undo() and ok


def status(opts=frozenset()):
    rows = ins().status()
    for path, st in rows:
        print("%-10s %s" % (st, path))
    rec = config.read(hook_file())
    print("desktop middle click: %s" % ("hooked (old value %r)" % rec.get("old") if rec else "not hooked"))
    if not rows:
        print("not installed")
    return 0 if rows and all(st == "installed" for _p, st in rows) else 1


ENTRY = dict(Name=DISPLAY_NAME, GenericName="Start button & wheel",
             Comment="Customise the presets wheel and the Start button's patterns",
             Terminal=False, StartupWMClass=APP, Categories=["Settings", "Game", "Qt"],
             Keywords=["fps", "frame", "cap", "vsync", "game", "preset", "smooth", "performance", "wheel", "start",
                       "button", "logo", "pattern", "glow"])


def icons():
    """{size: PNG bytes} of the app icon, drawn from its slot (presets.app) as the user install does."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from nfua_common.qt import widgets
    qa = widgets.offscreen_gui_app()
    from nfua_presets.ui import app as appmod
    out = {}
    for z in SIZES:
        pm = appmod.slot_pixmap("presets.app", z, "#0078d7")
        if pm is not None and not pm.isNull():
            out[z] = widgets.png_bytes(pm, z)
    del qa
    return out


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage, contract K1): the files of the
    package nfua-presets under DIR only. Code -> /usr/lib/nfua/nfua-presets, the command
    /usr/bin/nfua-presets, the menu entry, the icon (drawn from its slot here, with Qt's caches in
    the stage's scratch folder, never in a home folder) and the NFUA session's sign-in entry of the
    resident wheel (`--daemon`: it only keeps the wheel ready; nothing is applied until the user
    picks a preset). Not here: the desktop's middle click (a per-user setting of the Desktop: its
    own default), anything in a home folder. Not shipped: tests, shots, packaging, install.py."""
    scratch = st.scratch("home")
    os.environ.update(HOME=scratch, XDG_CACHE_HOME=os.path.join(scratch, ".cache"),
                      XDG_CONFIG_HOME=os.path.join(scratch, ".config"),
                      XDG_DATA_HOME=os.path.join(scratch, ".local", "share"),
                      XDG_STATE_HOME=os.path.join(scratch, ".local", "state"),
                      XDG_RUNTIME_DIR=st.scratch("runtime"))
    os.chmod(os.environ["XDG_RUNTIME_DIR"], 0o700)
    st.code(extra_skip=("shots", "packaging"), skip_globs=installer.CODE_SKIP_GLOBS + ("install.py", ".git"))
    st.launcher(APP)
    st.desktop_entry(APP, actions={"wheel": {"Name": "Show the wheel", "Exec": APP + " --wheel"},
                                   "start": {"Name": "Start button & wheel", "Exec": APP + " --configure start"}},
                     Exec=APP, Icon=APP, **ENTRY)
    drawn = icons()
    if sorted(drawn) != sorted(SIZES):
        raise SystemExit("%s install --system: the icon could not be drawn at %s" % (APP, sorted(set(SIZES) - set(drawn))))
    for z in SIZES:
        st.icon_bytes(APP, z, drawn[z])
    st.autostart(APP, Name=DISPLAY_NAME + " wheel", Exec=APP + " --daemon", Icon=APP)
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, options=("--no-desktop-hook",),
                                  system=system, app=APP))
