#!/usr/bin/env python3
"""install.py and the settings migration, in a throwaway HOME (nothing of the real account is touched):

    python3 tests/test_install.py

Checks: install writes the launcher, no old command link, the menu entry, the icon and the autostart entry
under the new names; retires the old-name files and `--undo` brings them back; picture types that named the old
menu entry move to the new one, types the user chose stay; the taken-types list and the mimeapps backup live in
the state folder (copied once from the repo's old backup folder); a second install changes nothing; `--undo` leaves
the user's other mimeapps lines alone; the settings folder of the old name is copied once at the start; and
tests/test_system_stage.py (the package's staged install, the user install unchanged), folded into this count."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
fails, passed = [], [0]


def check(c, m):
    print(("ok   " if c else "FAIL ") + m, flush=True)
    if c:
        passed[0] += 1
    else:
        fails.append(m)


box = tempfile.mkdtemp(prefix="pvinstall-")
home = os.path.join(box, "home")
for d in (".config", ".local/share/applications", ".local/bin", ".config/autostart"):
    os.makedirs(os.path.join(home, d))
env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "XDG_", "NFUA_", "DISPLAY", "DBUS"))}
env.update(HOME=home, QT_QPA_PLATFORM="offscreen", XDG_RUNTIME_DIR=os.path.join(box, "run"),
           NFUA_COMMON_INSTALL_FENCE=box, PATH="/usr/bin:/bin")
os.makedirs(env["XDG_RUNTIME_DIR"], mode=0o700)
old_backup = os.path.join(box, "old-backup")
os.makedirs(old_backup)
open(os.path.join(old_backup, "taken-types.txt"), "w").write("# old\nimage/png\nimage/jpeg\n")
open(os.path.join(old_backup, "mimeapps.list.before-photoviewer"), "w").write("[Default Applications]\nimage/gif=x.desktop\n")
env["NFUA_PHOTOVIEWER_OLD_BACKUP"] = old_backup
_apps_dir = os.path.join(box, "legacy-apps")
os.makedirs(os.path.join(_apps_dir, "nfua-shell"), exist_ok=True)
open(os.path.join(_apps_dir, "nfua-shell", "legacy-names.txt"), "w").write("folder nfua-photoviewer legacyphotoviewer\n")
env["NFUA_APPS_DIR"] = _apps_dir
os.environ["NFUA_APPS_DIR"] = _apps_dir


def sh(*a):
    r = subprocess.run([sys.executable, "-I", os.path.join(REPO, "install.py"), *a], env=env, capture_output=True,
                       text=True, timeout=120, cwd=box)
    return r.returncode, r.stdout + r.stderr


def p(*parts):
    return os.path.join(home, *parts)


sys.path.insert(0, REPO)
import wire  # noqa: E402
OLD = wire.OLD_APP
NEW = wire.APP
try:
    # the user's setup before: the old menu entry and autostart, types pointing at it, one type chosen by the user
    old_entry = "[Desktop Entry]\nName=Photo Viewer\nExec=/x/run.py %f\n"
    open(p(".local/share/applications", OLD + ".desktop"), "w").write(old_entry)
    open(p(".config/autostart", OLD + "-background.desktop"), "w").write("[Desktop Entry]\nName=old\n")
    mime = ("[Default Applications]\nimage/png=%s.desktop;\nimage/jpeg=%s.desktop;\nimage/gif=gimp.desktop;\n"
            "text/plain=editor.desktop;\n\n[Added Associations]\nimage/png=%s.desktop;other.desktop;\n"
            % (OLD, OLD, OLD))
    open(p(".config/mimeapps.list"), "w").write(mime)

    rc, out = sh("--dry-run")
    check(rc == 0 and "would install" in out and not os.path.exists(p(".local/bin", NEW)), "--dry-run changes nothing")
    rc, out = sh()
    check(rc == 0, "install exits 0: " + out[-300:])
    check(os.access(p(".local/bin", NEW), os.X_OK), "the launcher nfua-photoviewer is installed")
    check(not os.path.lexists(p(".local/bin", OLD)), "no old-name command link is created")
    de = open(p(".local/share/applications", NEW + ".desktop")).read()
    check("Icon=%s" % NEW in de and "StartupWMClass=%s" % NEW in de and "Name=Photo Viewer" in de and "MimeType=" in de,
          "menu entry under the new name")
    check(not os.path.exists(p(".local/share/applications", OLD + ".desktop")), "the old menu entry is retired")
    check(not os.path.exists(p(".config/autostart", OLD + "-background.desktop"))
          and os.path.exists(p(".config/autostart", NEW + "-background.desktop")), "autostart moved to the new name")
    check(os.path.exists(p(".local/share/icons/hicolor/scalable/apps", NEW + ".svg")), "icon installed")
    state = p(".local/state/nfua/photoviewer")
    check(os.path.isfile(os.path.join(state, "mimeapps.list.before-photoviewer")), "mimeapps backup in the state folder")
    taken = open(os.path.join(state, "taken-types.txt")).read()
    check("image/png" in taken and "image/gif" not in taken, "taken types in the state folder; the user's own choice left out")
    check(os.path.isfile(os.path.join(state, ".migrated-from")), "the old backup folder was copied once")
    ma = open(p(".config/mimeapps.list")).read()
    check("image/png=%s.desktop;" % NEW in ma and "image/jpeg=%s.desktop;" % NEW in ma and OLD not in ma,
          "types moved from the old entry to the new one")
    check("image/gif=gimp.desktop;" in ma and "text/plain=editor.desktop;" in ma, "other lines stay")
    check("image/png=%s.desktop;other.desktop;" % NEW in ma, "added associations keep the other program")
    before = {n: open(p(n)).read() for n in (".config/mimeapps.list",)}
    rc, out = sh()
    check(rc == 0 and open(p(".config/mimeapps.list")).read() == before[".config/mimeapps.list"],
          "a second install changes nothing in mimeapps.list")
    rc, out = sh("--status")
    check(rc == 0 and "installed" in out and "changed" not in out, "--status lists the files as installed: " + out[-200:])
    # the user changes a line meanwhile; undo must keep it
    with open(p(".config/mimeapps.list"), "a") as f:
        f.write("\n[Added Associations]\nvideo/mp4=player.desktop;\n")
    rc, out = sh("--undo")
    check(rc == 0, "undo exits 0: " + out[-300:])
    ma = open(p(".config/mimeapps.list")).read()
    check(NEW not in ma and "image/gif=gimp.desktop;" in ma and "text/plain=editor.desktop;" in ma
          and "video/mp4=player.desktop;" in ma, "undo gives the picture types back and keeps the user's other lines")
    check(not os.path.lexists(p(".local/bin", NEW)) and not os.path.lexists(p(".local/bin", OLD)), "launcher and link removed")
    check(open(p(".local/share/applications", OLD + ".desktop")).read() == old_entry
          and os.path.exists(p(".config/autostart", OLD + "-background.desktop")), "the retired old-name files are back")
    check(not os.path.exists(p(".local/share/applications", NEW + ".desktop")), "new menu entry removed")

    # settings migration: copied once, old folder stays, second start leaves the new one alone
    probe = ("import sys, json; sys.path.insert(0, %r); import wire; r = wire.migrate(); print(json.dumps([r['done'], r['why']]))"
             % REPO)
    old_cfg = p(".config", OLD)
    os.makedirs(old_cfg)
    json.dump({"filmstrip": True, "targets": ["/tmp"]}, open(os.path.join(old_cfg, "config.json"), "w"))
    r = subprocess.run([sys.executable, "-I", "-c", probe], env=env, capture_output=True, text=True, cwd=box)
    check(json.loads(r.stdout.strip().splitlines()[-1]) == [True, "copied"], "first start copies the old settings: " + r.stdout + r.stderr[-300:])
    new_cfg = p(".config/nfua/photoviewer/config.json")
    check(json.load(open(new_cfg)) == {"filmstrip": True, "targets": ["/tmp"]}, "the settings arrived")
    check(os.path.exists(os.path.join(old_cfg, "config.json")), "the old copy stays")
    json.dump({"filmstrip": False}, open(new_cfg, "w"))
    r = subprocess.run([sys.executable, "-I", "-c", probe], env=env, capture_output=True, text=True, cwd=box)
    check(json.loads(r.stdout.strip().splitlines()[-1]) == [False, "new exists"]
          and json.load(open(new_cfg)) == {"filmstrip": False}, "second start leaves the new settings alone")
finally:
    shutil.rmtree(box, ignore_errors=True)


def package_stage():
    """tests/test_system_stage.py (the package's staged install + this user install unchanged against the base
    commit's record), its PASS / FAIL lines folded into this file's count (test_hooks.py, the hooks suite, runs this file)."""
    senv = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "DISPLAY", "WAYLAND"))}
    senv.update(QT_QPA_PLATFORM="offscreen", QT_NO_XDG_DESKTOP_PORTAL="1")
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, "test_system_stage.py")], env=senv, capture_output=True,
                           text=True, timeout=900, cwd=REPO, stdin=subprocess.DEVNULL)
        out, rc = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        out, rc = "", "timeout"
    seen = 0
    for line in out.splitlines():
        if line.startswith(("PASS ", "FAIL ")):
            seen += 1
            check(line.startswith("PASS "), "stage: " + line[5:])
        elif line.startswith("note:"):
            print("     stage " + line)
    check(rc == 0 and seen > 0, "stage: tests/test_system_stage.py ran and passed (exit %s)" % rc)


package_stage()
print(f"\n{passed[0]} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
