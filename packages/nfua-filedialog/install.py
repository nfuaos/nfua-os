#!/usr/bin/env python3
"""Install the file dialog as this desktop's file chooser (user space only).

    install.py            writes (every file remembered for an exact undo):
                            ~/.local/bin/nfua-filedialog
                            ~/.local/bin/nfua-filedialog-signin       (runs signin.sh)
                            ~/.local/share/applications/nfua-filedialog.desktop     (hidden; taskbar icon)
                            ~/.local/share/xdg-desktop-portal/portals/nfua.portal
                            ~/.local/share/dbus-1/services/org.freedesktop.impl.portal.desktop.nfua.service
                            ~/.config/systemd/user/nfua-filedialog.service
                            ~/.config/xdg-desktop-portal/<desktop>-portals.conf
                              = the system file's lines (or the user's own file, kept) with
                                org.freedesktop.impl.portal.FileChooser=nfua;gtk;
                          adds one marked block to ~/.xsessionrc that runs nfua-filedialog-signin at
                          every sign-in (a fresh desktop portal; the file is backed up before the
                          first change, the rest of it is never touched),
                          then `systemctl --user daemon-reload` (not in a test sandbox).
    install.py --undo     removes exactly those files / puts back what was there, takes the block
                          out of ~/.xsessionrc again, daemon-reload.
    install.py --status   JSON: files, whether systemd knows the unit, the sign-in block, the old
                          names moved away / left.
    install.py --system --destdir DIR   packaging only (NFUA OS M3): the package's /usr layout under DIR
                          (README "Package layout"); writes nothing else

Legacy names (audit H-29, 2026-11-26): nothing is written under the names before the rename any
more. When a transition table (`legacy-names.txt`) names an earlier install's files (its `.portal`
file, its D-Bus activation file, the legacy unit alias, the legacy command), they are MOVED to
~/.local/state/nfua/filedialog/retired-old-names/<date-time>/ (path below HOME kept) when they are
still exactly as that install wrote them, and their records dropped; one the user changed, or one
no install of ours wrote, is left alone and listed by --status. --undo does not bring them back
(before the first install they were not there). Any legacy settings folder is still copied once to
~/.config/nfua/filedialog (nfua_common.paths.migrate, also the install records) and renamed to
<legacy-folder>.migrated-<date> (never deleted; --undo renames it back).

Not done here (the coordinator's step after checking): `systemctl --user restart
xdg-desktop-portal.service` while no portal dialog is open, so the frontend reads the new
preference. Nothing is written outside the user's home; no root part. Qt apps additionally need
the package qt6-xdgdesktopportal-platformtheme (root, the user's choice); GTK3 apps need
GTK_USE_PORTAL=1 in the session (README "Which apps").
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import fdwire                                 # noqa: E402
fdwire.setup()
from fdwire import APP, BUS_NAME, OLD_APP, OLD_BUS_NAME, OLD_PORTAL_ID, PORTAL_ID   # noqa: E402
from nfua_common import automation, installer, legacy, paths   # noqa: E402

SYSTEM_PORTALS = os.environ.get("NFUA_FILEDIALOG_SYSTEM_PORTALS") or "/usr/share/xdg-desktop-portal"
LINE_KEY = "org.freedesktop.impl.portal.FileChooser"
LINE = LINE_KEY + "=%s;gtk;" % PORTAL_ID                  # ours first, GTK's chooser as the fallback
MARK = "# %s install.py: the system preferences plus the FileChooser line (install.py --undo puts back what was here)" % APP
MARKS = tuple("# %s install.py:" % a for a in (APP, OLD_APP) if a)
RENAMED = "renamed_config"                    # install-state key: {"from": old folder, "to": .migrated-<date>}
RETIRED = "retired_old_names"                 # install-state key: {old path: where it was moved}
SIGNIN = APP + "-signin"                      # ~/.local/bin/nfua-filedialog-signin
XRC = "xsessionrc"                            # install-state key: {"path", "backup", "created"}
XRC_BEGIN = "# >>> %s: a fresh desktop portal at every sign-in (install.py --undo removes this block)" % APP
XRC_END = "# <<< %s" % APP
XRC_LINE = '[ -x "$HOME/.local/bin/%s" ] && "$HOME/.local/bin/%s" >/dev/null 2>&1 || true' % (SIGNIN, SIGNIN)
# the portal back end's files (the user install and the package write the same text)
PORTAL_TEXT = "[portal]\nDBusName=%s\nInterfaces=org.freedesktop.impl.portal.FileChooser;\n"
ACTIVATION_TEXT = "[D-BUS Service]\nName=%s\nExec=%s\nSystemdService=%s.service\n"
UNIT_TEXT = ("[Unit]\nDescription=File dialog (xdg-desktop-portal FileChooser backend)\n"
             "PartOf=graphical-session.target\n\n"
             "[Service]\nType=dbus\nBusName=%s\nExecStart=%s\n")


def desktop_name():
    """The portal frontend reads <first word of XDG_CURRENT_DESKTOP, lower case>-portals.conf."""
    d = (os.environ.get("XDG_CURRENT_DESKTOP") or "XFCE").split(":")[0].strip().lower()
    return d or "xfce"


def conf_path():
    return os.path.join(installer.config_home(), "xdg-desktop-portal", "%s-portals.conf" % desktop_name())


def merged_conf(existing, system):
    """The text of the user's portals.conf: start from the user's own file when there is one
    (its other lines kept), else from the system file (a user file REPLACES the system one,
    the frontend does not merge them); the FileChooser line set to ours first, gtk as the
    fallback (the old id is no longer listed: H-29)."""
    base = existing if existing is not None else (system or "[preferred]\ndefault=gtk;\n")
    lines = [l for l in base.splitlines() if not l.strip().startswith(MARKS)]
    out, in_pref, placed = [], False, False
    for l in lines:
        s = l.strip()
        if s.startswith("[") and s.endswith("]"):
            if in_pref and not placed:
                out.append(LINE)
                placed = True
            in_pref = s == "[preferred]"
            out.append(l)
            continue
        if in_pref and s.split("=", 1)[0].strip() == LINE_KEY:
            if not placed:
                out.append(LINE)
                placed = True
            continue
        out.append(l)
    if not placed:
        if not any(l.strip() == "[preferred]" for l in out):
            out.append("[preferred]")
        out.append(LINE)
    return MARK + "\n" + "\n".join(out).rstrip("\n") + "\n"


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def in_test():
    return legacy.hasenv("NFUA_HARNESS") or legacy.hasenv("NFUA_COMMON_INSTALL_FENCE")


def daemon_reload():
    if in_test():
        return "skipped (test)"
    try:
        r = subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, text=True, timeout=30)
        return "ok" if r.returncode == 0 else "failed: " + r.stderr.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return "failed: %s" % e


# ------------------------------------------------------------------ names and records
def state_file():
    return paths.config_dir(fdwire.CONFIG_APP, "install-state.json")


def old_state_file():
    old = fdwire.old_config_dir()
    return os.path.join(old, "install-state.json") if old else None


def portal_file(pid):
    return os.path.join(installer.data_home(), "xdg-desktop-portal", "portals", pid + ".portal")


def activation_file(bus_name):
    return os.path.join(installer.data_home(), "dbus-1", "services", bus_name + ".service")


def unit_file(app):
    return os.path.join(installer.config_home(), "systemd", "user", app + ".service")


def old_files():
    """Files earlier installs wrote under legacy names; none is written any more (H-29):
    retire_old moves them away."""
    out = []
    if OLD_PORTAL_ID:
        out.append(portal_file(OLD_PORTAL_ID))
    if OLD_BUS_NAME:
        out.append(activation_file(OLD_BUS_NAME))
    if OLD_APP:
        out.append(unit_file(OLD_APP))
        out.append(os.path.join(installer.bin_dir(), OLD_APP))
    return out


def retired_folder(stamp=None):
    """~/.local/state/nfua/filedialog/retired-old-names/<date-time>"""
    return paths.state_dir(fdwire.CONFIG_APP, "retired-old-names", stamp or time.strftime("%Y%m%d-%H%M%S"))


def _below_home(path):
    home = os.path.expanduser("~")
    rel = os.path.relpath(path, home)
    return rel if not rel.startswith("..") else path.lstrip(os.sep)


def retire_old(ins, stamp=None):
    """Move the old-name files an earlier install wrote, still exactly as written, to the backup
    folder (never deleted), then put back what was there before that install (nothing on a normal
    install) and drop their records. A recorded old file that is gone is forgotten. One the user
    changed, or one no install of ours wrote, is left alone. Returns ({moved: to}, {left: why})."""
    moved, left = {}, {}
    folder = None
    for path in old_files():
        rec = ins.state["files"].get(path)
        if not os.path.lexists(path):
            if rec is not None and (rec.get("before") or {}).get("kind") == "absent":
                del ins.state["files"][path]
            continue
        if rec is None:
            left[path] = "not written by this installer: left alone"
            continue
        if not ins._is_ours(path, rec):
            left[path] = "changed since the install: left alone"
            continue
        folder = folder or retired_folder(stamp)
        dest = os.path.join(folder, _below_home(path))
        ins._guard(dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.move(path, dest)                   # a link stays a link
        moved[path] = dest
        print("old name moved away: %s -> %s" % (path, dest))
        if (rec.get("before") or {}).get("kind") not in (None, "absent"):
            put_back(ins, path, rec)              # something was there before that install
        ins.state["files"].pop(path, None)
    if moved:
        ins.state.setdefault(RETIRED, {}).update(moved)
        ins._save()
    for path, why in left.items():
        print("old name %s: %s" % (path, why))
    return moved, left


def put_back(ins, path, rec):
    """What was at PATH before the first install, put back through a one-file Installer undo."""
    one = installer.Installer(APP, state_file=os.path.join(os.path.dirname(state_file()), ".drop-%d.json" % os.getpid()),
                              quiet=ins.quiet)
    one.state = {"files": {path: rec}}
    if not one.undo():
        ins.problems.extend(one.problems)


def old_left():
    """{old path still there: why} (for --status): what retire_old would leave or still move."""
    ins = installer.Installer(APP, here=HERE, state_file=state_file())
    out = {}
    for path in old_files():
        if os.path.lexists(path):
            rec = ins.state["files"].get(path)
            out[path] = ("not written by this installer" if rec is None else
                         "ours: moved away at the next install" if ins._is_ours(path, rec) else "changed since the install")
    return out


def old_dropped():
    """Legacy files an earlier install wrote that nobody needs any more: put back to what was there."""
    if not OLD_APP:
        return []
    return [os.path.join(installer.data_home(), "applications", OLD_APP + ".desktop")]


# ------------------------------------------------------------------ the sign-in step (~/.xsessionrc)
def xsessionrc_path():
    return os.path.join(os.path.expanduser("~"), ".xsessionrc")


def _strip_block(text):
    """TEXT without our marked block (begin line to end line, both included)."""
    out, inside = [], False
    for line in text.splitlines(True):
        if line.rstrip("\n") == XRC_BEGIN:
            inside = True
            continue
        if inside:
            if line.rstrip("\n") == XRC_END:
                inside = False
            continue
        out.append(line)
    return "".join(out)


def xsessionrc_has_block(text=None):
    text = _read(xsessionrc_path()) if text is None else text
    return bool(text) and XRC_BEGIN in text.splitlines() and XRC_END in text.splitlines()


def add_signin(ins, stamp=None):
    """Our block at the end of ~/.xsessionrc (made when missing). The file is backed up once before
    our first change; every other line stays as it is. Idempotent."""
    path = xsessionrc_path()
    ins._guard(path)
    text = _read(path)
    block = "%s\n%s\n%s\n" % (XRC_BEGIN, XRC_LINE, XRC_END)
    base = _strip_block(text or "")
    if base and not base.endswith("\n"):
        base += "\n"
    if text == base + block:
        return "already there"
    rec = ins.state.get(XRC)
    if rec is None:
        rec = {"path": path, "created": text is None, "backup": None}
        if text is not None:
            backup = os.path.join(paths.state_dir(fdwire.CONFIG_APP), "xsessionrc.before-" + (stamp or time.strftime("%Y%m%d-%H%M%S")))
            ins._guard(backup)
            os.makedirs(os.path.dirname(backup), exist_ok=True)
            shutil.copy2(path, backup)
            rec["backup"] = backup
        ins.state[XRC] = rec
    tmp = "%s.tmp%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(base + block)
    if text is not None:
        shutil.copymode(path, tmp)
    os.replace(tmp, path)
    ins._save()
    print("installed", path, "(sign-in block)")
    return "added"


def remove_signin(ins):
    """Take our block out of ~/.xsessionrc again (the rest untouched); a file we made that holds
    nothing else is removed. Returns a short text."""
    rec = ins.state.pop(XRC, None)
    path = xsessionrc_path()
    text = _read(path)
    if text is None or not xsessionrc_has_block(text):
        return "no block"
    ins._guard(path)
    rest = _strip_block(text)
    if not rest.strip() and rec and rec.get("created"):
        os.unlink(path)
        return "removed the file (it held only our block)"
    tmp = "%s.tmp%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(rest)
    shutil.copymode(path, tmp)
    os.replace(tmp, path)
    return "block removed"


def migrate_settings():
    """The legacy settings folder copied to the new one (paths.migrate, once; the install records
    come with it). Before the Installer reads its records."""
    old = fdwire.old_config_dir()
    if not old:
        return {"done": False, "why": "no legacy name"}
    res = fdwire.migrate_config()
    print("settings: %s (%s -> %s)" % (res.get("why"), old, paths.config_dir(fdwire.CONFIG_APP)))
    return res


def adopt_old(ins):
    """The legacy install records the copy did not bring (the new folder was there already) taken
    over, then the old folder renamed to <old>.migrated-<date> (remembered for undo)."""
    old = fdwire.old_config_dir()
    state = old_state_file()
    if not old or not state:
        return
    try:
        with open(state, encoding="utf-8") as f:
            old_files = (json.load(f) or {}).get("files") or {}
    except (OSError, ValueError, AttributeError):
        old_files = {}
    for path, rec in old_files.items():            # records the copy did not bring (new folder was there)
        if path not in ins.state["files"] and isinstance(rec, dict) and "before" in rec:
            ins.state["files"][path] = rec
    if os.path.isdir(old) and not os.path.islink(old):
        to = "%s.migrated-%s" % (old, time.strftime("%Y%m%d"))
        n = 1
        while os.path.lexists(to):
            n += 1
            to = "%s.migrated-%s-%d" % (old, time.strftime("%Y%m%d"), n)
        ins._guard(to)
        os.rename(old, to)
        ins.state[RENAMED] = {"from": old, "to": to}
        print("settings: old folder renamed to", to)


def drop_old(ins):
    """Put the dropped old files back to what was there before the first install (removed when
    they were not there); one the user changed since is left alone and reported."""
    for path in old_dropped():
        rec = ins.state["files"].get(path)
        if rec is None:
            continue
        one = installer.Installer(APP, state_file=os.path.join(os.path.dirname(state_file()), ".drop-%d.json" % os.getpid()),
                                  quiet=ins.quiet)
        one.state = {"files": {path: rec}}
        if one.undo():
            del ins.state["files"][path]
        else:
            ins.problems.extend(one.problems)


# ------------------------------------------------------------------ actions
def install():
    automation.refuse(APP)                     # before the settings copy / folder rename too
    migrate_settings()
    ins = installer.Installer(APP, here=HERE, state_file=state_file())
    adopt_old(ins)
    run = os.path.join(HERE, "run.py")
    serve = "/usr/bin/python3 %s --serve" % run
    ins.launcher(APP, ["/usr/bin/python3", run])
    ins.desktop_entry(APP, Name="File dialog", Comment="Open / Save As / Select Folder dialog",
                      Exec=serve, Icon="nfua-explorer", NoDisplay="true", Terminal=False,
                      StartupNotify=False, StartupWMClass=APP)
    ins.write(portal_file(PORTAL_ID), PORTAL_TEXT % BUS_NAME)
    ins.write(activation_file(BUS_NAME), ACTIVATION_TEXT % (BUS_NAME, serve, APP))
    ins.write(unit_file(APP), UNIT_TEXT % (BUS_NAME, serve))
    ins.launcher(SIGNIN, ["/bin/sh", os.path.join(HERE, "signin.sh")])
    retire_old(ins)                            # H-29: the old names' files moved away, none written
    drop_old(ins)
    path = conf_path()
    existing = _read(path)                 # our own file from an earlier install merges the same way
    system = _read(os.path.join(SYSTEM_PORTALS, "%s-portals.conf" % desktop_name())) or \
        _read(os.path.join(SYSTEM_PORTALS, "portals.conf"))
    ins.write(path, merged_conf(existing, system))
    add_signin(ins)
    ins.finish()
    for p in ins.problems:
        print("%s install: %s" % (APP, p), file=sys.stderr)
    print("systemd daemon-reload: %s" % daemon_reload())
    print("next (coordinator): systemctl --user restart xdg-desktop-portal.service  (no portal dialog open)")
    return not ins.problems


def undo():
    ins = installer.Installer(APP, here=HERE, state_file=state_file())
    automation.refuse(APP)
    ren = ins.state.pop(RENAMED, None)
    retired = ins.state.pop(RETIRED, None)
    print("~/.xsessionrc: %s" % remove_signin(ins))
    ok = ins.undo()
    for old, to in sorted((retired or {}).items()):
        print("old name moved away earlier, kept in the backup folder: %s (was %s)" % (to, old))
    if isinstance(ren, dict) and ren.get("from") and ren.get("to"):
        src, dst = ren["to"], ren["from"]
        if os.path.isdir(src) and not os.path.lexists(dst):
            ins._guard(dst)
            os.rename(src, dst)
            print("settings: old folder put back:", dst)
        else:
            print("settings: old folder NOT put back (%s missing or %s exists)" % (src, dst), file=sys.stderr)
            ok = False
    print("systemd daemon-reload: %s" % daemon_reload())
    print("next (coordinator): systemctl --user restart xdg-desktop-portal.service  (gtk serves file dialogs again)")
    return ok


def status():
    ins = installer.Installer(APP, here=HERE, state_file=state_file())
    unit = None
    if not in_test():
        try:
            unit = subprocess.run(["systemctl", "--user", "show", "-p", "LoadState", "--value", APP + ".service"],
                                  capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            unit = None
    conf = _read(conf_path()) or ""
    olds = old_files()
    files = {p: v for p, v in ins.status() if p not in olds}
    print(json.dumps({"files": files, "portals_conf": conf_path(),
                      "filechooser_line": next((l for l in conf.splitlines() if l.startswith(LINE_KEY)), None),
                      "unit_load_state": unit,
                      "signin_block": xsessionrc_has_block(),
                      "xsessionrc": ins.state.get(XRC),
                      "old_names_moved": ins.state.get(RETIRED) or {},
                      "old_names_left": old_left(),
                      "settings_renamed": ins.state.get(RENAMED)}, indent=1))
    return True


# ------------------------------------------------------------------ packaging (NFUA OS M3, contract K1)
SYS_APP_DIR = installer.SYSTEM_APPS + "/" + APP
SYS_SERVE = "/usr/bin/python3 %s/run.py --serve" % SYS_APP_DIR
SYS_ENTRY_EXEC = APP + " --serve"               # the menu entry runs the /usr/bin wrapper (lintian: no python3 path)
# repo parts that are not the program: the design spike, the package description, this file, the
# licence (the pipeline writes /usr/share/doc/<pkg>/copyright), a worktree's .git file
SYS_CODE_SKIP = ("spike", "packaging", "./install.py", "./LICENSE", "./.git")


def system(st):
    """`install.py --system --destdir DIR`: the package's layout under DIR (README "Package layout").
    The portal back end is found by xdg-desktop-portal through /usr/share/xdg-desktop-portal/portals
    (UseIn=NFUA: only the NFUA session, whose nfua-portals.conf of nfua-session prefers it for
    FileChooser) and started by D-Bus activation as the user unit; nothing in a home folder, no
    portals.conf (nfua-session owns it), no ~/.xsessionrc block (the sign-in step ships as the
    command nfua-filedialog-signin for the session to call)."""
    st.code(extra_skip=SYS_CODE_SKIP)
    st.launcher(APP, script="run.py")
    st.launcher(SIGNIN, argv=["/bin/sh", SYS_APP_DIR + "/signin.sh"])
    st.desktop_entry(APP, Name="File dialog", Comment="Open / Save As / Select Folder dialog",
                     Exec=SYS_ENTRY_EXEC, Icon="nfua-explorer", NoDisplay="true", Terminal=False,
                     StartupNotify=False, StartupWMClass=APP)
    st.write("/usr/share/xdg-desktop-portal/portals/%s.portal" % PORTAL_ID, PORTAL_TEXT % BUS_NAME + "UseIn=NFUA\n")
    st.write("/usr/share/dbus-1/services/%s.service" % BUS_NAME, ACTIVATION_TEXT % (BUS_NAME, SYS_SERVE, APP))
    st.user_unit(APP + ".service", text=UNIT_TEXT % (BUS_NAME, SYS_SERVE))
    return 0


if __name__ == "__main__":
    sys.exit(installer.main_flags(sys.argv[1:], install, undo, status, system=system, app=APP))
