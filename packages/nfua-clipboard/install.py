#!/usr/bin/env python3
"""Install the clipboard history's launcher, menu entry, autostart and icon.

    install.py            ~/.local/bin/nfua-clipboard (the C client of client.c, built here with this
                          folder's run.py baked in), nfua-clipboard.desktop, the autostart entry
                          (run.py --daemon) and the app icon in each hicolor size.
                          The former command is no longer created (an old link
                          still there is left alone); any former hand-made menu entry and the
                          former autostart entry go (undo puts them back); the former settings
                          file and history folder are copied once at the daemon's first start.
    install.py --undo     puts back exactly what was there before the first install.
    install.py --status   what is installed
    install.py --system --destdir DIR
                          the package layout for the distro (nfua_common Stage, contract K1): the code
                          in DIR/usr/lib/nfua/nfua-clipboard, the C client DIR/usr/bin/nfua-clipboard
                          (client.c built with the installed run.py baked in), the menu entry, the
                          icon in each hicolor size and the NFUA session's login entry
                          DIR/etc/xdg/xdg-nfua/autostart/nfua-clipboard.desktop (OnlyShowIn=XFCE;).
                          Nothing else: Win+V and the emoji keys are [[hotkey]] rows of
                          packaging/package.toml, no xfconf, no home folder, nothing started.

The Xfce shortcuts Insert and <Super>v (and the emoji keys when bound) call nfua-clipboard; undo puts
the earlier commands back. No running daemon is touched (restart it with `run.py --restart`).
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                         # noqa: E402  (finds the library first)
from nfua_common import installer                   # noqa: E402

APP = wire.APP
SPECS = [f"{s}{k}" for s in (16, 22, 24, 32, 48, 64, 128, 256) for k in ("", "@2")]


def new_installer():
    return installer.Installer(APP, here=HERE, state_file=wire.config_dir("install-state.json"))


def build_client():
    """The compiled launcher as bytes (client.c with this folder's run.py baked in)."""
    out = os.path.join(tempfile.mkdtemp(prefix="nfua-clipboard-build-"), APP)
    subprocess.run(["cc", "-O2", "-o", out, os.path.join(HERE, "client.c"),
                    '-DRUN_PY="%s"' % os.path.join(HERE, "run.py")], check=True)
    with open(out, "rb") as f:
        data = f.read()
    os.unlink(out)
    os.rmdir(os.path.dirname(out))
    return data


def retire_untracked(ins, path):
    """Take away a hand-made file of the former name, remembering it so that undo puts it back."""
    if not os.path.lexists(path) or path in ins.state["files"]:
        return False
    ins.state["files"][path] = {"before": ins._snapshot(path), "ours": "retired"}
    os.unlink(path)
    ins.say("removed", path, "(former name)")
    return True


HOTKEYS = ("Insert", "<Super>v")                 # always bound to the history
EMOJI_KEYS = ("<Super>period", "<Super>semicolon")   # only when already bound (tools/apply-emoji-hotkey.sh)


def hotkeys(ins):
    """The Xfce shortcuts that called the former command now call nfua-clipboard (undo puts back)."""
    if os.environ.get("NFUA_CLIPBOARD_NO_HOTKEYS") == "1":
        return
    exe = ins.bin(APP)
    for k in HOTKEYS:
        ins.xfce_hotkey(k, exe)
    for k in EMOJI_KEYS:
        if ins._xget(ins.hotkey_prop(k)) is not None:
            ins.xfce_hotkey(k, exe + " --emoji")


def install():
    import appicon
    ins = new_installer()
    ins.write(ins.bin(APP), build_client(), 0o755)
    ins.desktop_entry(APP, Name="Clipboard History", Comment="Clipboard history", Exec=ins.bin(APP),
                      Icon=APP, Terminal=False, NoDisplay="true", StartupNotify=False, StartupWMClass=APP)
    ins.autostart(APP, Name="Clipboard history", Comment="Keeps clipboard history ready for Win+V",
                  Exec="python3 %s --daemon" % os.path.join(HERE, "run.py"), Icon=APP)
    have = appicon.files()
    hicolor = os.path.join(installer.data_home(), "icons", "hicolor")
    for spec in SPECS:
        folder, px = appicon._spec(spec)
        with open(have[px], "rb") as f:
            ins.write(os.path.join(hicolor, folder, "apps", APP + ".png"), f.read())
    ins.touched_icons = True
    for o in wire.old_names():
        retire_untracked(ins, ins.applications("net.local." + o))
        retire_untracked(ins, ins.autostart_path(o))
    ins.touched_desktop = True
    hotkeys(ins)
    ins.finish()
    return True


def undo():
    return new_installer().undo()


def status():
    ins = new_installer()
    print(json.dumps({"files": dict(ins.status()), "hotkeys": ins.hotkey_status()}, indent=1))
    return True


def system(st):
    """install.py --system --destdir DIR (nfua_common.installer.Stage): the files of the package
    nfua-clipboard. Not shipped: tools/ (the emoji table builder, the deploy-time key script), the
    client's source and build script, packaging/."""
    import appicon
    st.code(extra_skip=("tools", "packaging"),
            skip_globs=installer.CODE_SKIP_GLOBS + (".git", "client.c", "build-client.sh"))
    run_py = os.path.join(st.app_dir(), "run.py")
    st.cc("/usr/bin/" + APP, ["client.c"], defines={"RUN_PY": run_py})
    st.desktop_entry(APP, Name="Clipboard History", Comment="Clipboard history", Exec=APP,
                     Icon=APP, Terminal=False, NoDisplay="true", StartupNotify=False, StartupWMClass=APP)
    st.autostart(APP, Name="Clipboard history", Comment="Keeps clipboard history ready for Win+V",
                 Exec="/usr/bin/python3 %s --daemon" % run_py, Icon=APP)
    have = appicon.files()
    for spec in SPECS:
        folder, px = appicon._spec(spec)
        st.file("/usr/share/icons/hicolor/%s/apps/%s.png" % (folder, APP), have[px])
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
