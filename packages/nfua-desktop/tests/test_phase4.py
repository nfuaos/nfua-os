"""Rebrand phase 4, wave 1 (2026-11-20): the desktop's own folders and runtime names, no screen.
- config: the old ~/.config/win10desktop (config.json, positions.json with every icon place,
  layouts/, corners.json ...) is copied once, whole and byte for byte, to ~/.config/nfua/desktop
  (nfua_common paths.migrate, .migrated-from mark); the old folder is left as it was; a later
  change of the old one is not copied again;
- install.py --retire-old renames the old folder to win10desktop.migrated-<date> (never deletes
  it), and --undo's step puts it back;
- socket / lock: nfua-desktop:<display> only (the old win10desktop:<display> is neither served nor
  tried since audit H-29);
  NFUA_DESKTOP_* with WIN10DESKTOP_* as fallback;
- This PC launchers of the Explorer under its new and old folder name are recognised.
Throwaway HOME only.
        python3 tests/test_phase4.py"""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
from nfua_common import apps  # noqa: E402
SB = tempfile.mkdtemp(prefix="nfd-phase4-test-", dir=os.path.join(REAL_HOME, ".cache"))
H = SB + "/home"
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:500]), flush=True)
    if not cond:
        fails.append(name)


env = {k: v for k, v in os.environ.items() if not k.startswith(("WIN10DESKTOP_", "NFUA_DESKTOP_", "XDG_"))}
env.update(HOME=H, XDG_CONFIG_HOME=H + "/.config", XDG_DATA_HOME=H + "/.local/share", XDG_CACHE_HOME=H + "/.cache",
           XDG_RUNTIME_DIR=SB + "/run", DISPLAY=":7")
os.makedirs(SB + "/run")


def py(code, extra=None):
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\n" % ROOT + code],
                       env=dict(env, **(extra or {})), capture_output=True, text=True, timeout=60, cwd=ROOT)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def rd(p, mode="r"):
    try:
        with open(p, mode) as f:
            return f.read()
    except OSError:
        return None


# ---------------------------------------------------------------- the old folder, as on the PC
OLD_APP = wire.OLD_APP
NEW = H + "/.config/nfua/desktop"
if OLD_APP:
    OLD = H + "/.config/" + OLD_APP
    os.makedirs(OLD + "/layouts")
    pos = {"version": 1, "last": "25x10@152x202",
           "layouts": {"25x10@152x202": {"cols": 25, "rows": 10,
                                         "pos": {"a.txt": [7.0, 5.0], "::pc": [0.0, 0.0], "::trash": [23.0, 9.0],
                                                 "Folder": [3.0, 2.0], "b c.png": [12.5, 4.0]}}}}
    json.dump(pos, open(OLD + "/positions.json", "w"), indent=1)
    json.dump({"icon_size": 64, "wallpaper": {"image": H + "/pic.png", "style": "fill"}}, open(OLD + "/config.json", "w"))
    json.dump({"version": 1, "time": 1790000000, "screen": "25x10@152x202", "cols": 25, "rows": 10, "count": 1,
               "pos": {"a.txt": [7, 5]}, "reason": "Saved", "name": "Mine"}, open(OLD + "/layouts/20261120-120000-000-named.json", "w"))
    json.dump({"radius": 8}, open(OLD + "/corners.json", "w"))
    before = {f: rd(os.path.join(dp, f), "rb") for dp, _d, fs in os.walk(OLD) for f in fs}

    rc, out, err = py("import config as C; print(C.CONFIG_DIR); print(C.LOG)")
    lines = out.splitlines()
    check("first start: the settings folder is ~/.config/nfua/desktop, the log ~/.cache/nfua/desktop/desktop.log",
          rc == 0 and lines[:1] == [NEW] and lines[1:2] == [H + "/.cache/nfua/desktop/desktop.log"], (rc, out, err))
    after = {f: rd(os.path.join(dp, f), "rb") for dp, _d, fs in os.walk(NEW) for f in fs if f != ".migrated-from"}
    check("... the whole old folder copied byte for byte (every icon place in positions.json, layouts, corners)",
          after == before and json.loads(rd(NEW + "/positions.json")) == pos, sorted(after))
    check("... with its .migrated-from mark naming the old folder", OLD in (rd(NEW + "/.migrated-from") or ""))
    check("... the old folder left as it was", {f: rd(os.path.join(dp, f), "rb") for dp, _d, fs in os.walk(OLD) for f in fs} == before)
    rc, out, err = py("import config as C, snapshots as S; print(len(S.all_snapshots(C.CONFIG_DIR)))")
    check("the saved icon layouts are there under the new folder", rc == 0 and out == "1", (out, err))
    json.dump({"version": 1, "layouts": {}}, open(OLD + "/positions.json", "w"))
    rc, out, err = py("import config as C; print(C.CONFIG_DIR)")
    check("a later change of the old folder is not copied again", rc == 0 and json.loads(rd(NEW + "/positions.json")) == pos, (out, err))
    old_var = OLD_APP.upper() + "_CONFIG_DIR"
    rc, out, err = py("import config as C; print(C.CONFIG_DIR)", {old_var: SB + "/oldvar"})
    check("the old variable %s still works (tests of other apps)" % old_var, out == SB + "/oldvar", (out, err))
    rc, out, err = py("import config as C; print(C.CONFIG_DIR)", {old_var: SB + "/oldvar", "NFUA_DESKTOP_CONFIG_DIR": SB + "/newvar"})
    check("... the new one wins", out == SB + "/newvar", (out, err))

    # ---------------------------------------------------------------- install.py --retire-old / --undo's step
    rc, out, err = py("import install; sys.exit(install.retire_old())")
    moved = [n for n in os.listdir(H + "/.config") if n.startswith(OLD_APP + ".migrated-")]
    check("--retire-old: the old folder renamed to %s.migrated-<date>, nothing deleted" % OLD_APP,
          rc == 0 and not os.path.exists(OLD) and len(moved) == 1 and os.path.isfile(H + "/.config/" + moved[0] + "/corners.json"),
          (rc, out, err, moved))
    check("... the settings in use are untouched", json.loads(rd(NEW + "/positions.json")) == pos)
    rc, out, err = py("import install; install.unretire_old()")
    check("--undo puts the old folder back under its own name", rc == 0 and os.path.isdir(OLD)
          and not [n for n in os.listdir(H + "/.config") if n.startswith(OLD_APP + ".migrated-")], (out, err))
    rc, out, err = py("import install; sys.exit(install.retire_old())", {"NFUA_DESKTOP_CONFIG_DIR": OLD})
    check("--retire-old refuses while the old folder is still the one in use", rc == 1 and os.path.isdir(OLD), (rc, out, err))
else:
    rc, out, err = py("import config as C; print(C.CONFIG_DIR); print(C.LOG)")
    lines = out.splitlines()
    check("no legacy table: the settings folder is ~/.config/nfua/desktop, the log ~/.cache/nfua/desktop/desktop.log",
          rc == 0 and lines[:1] == [NEW] and lines[1:2] == [H + "/.cache/nfua/desktop/desktop.log"], (rc, out, err))
    rc, out, err = py("import config as C; print(C.CONFIG_DIR)", {"NFUA_DESKTOP_CONFIG_DIR": SB + "/newvar"})
    check("NFUA_DESKTOP_CONFIG_DIR overrides", out == SB + "/newvar", (out, err))

# ---------------------------------------------------------------- socket and lock names
rc, out, err = py("import wire; print(wire.server_path()); print(wire.lock_file()); print(wire.paths()); print(wire.live_path())\n"
                  "print(hasattr(wire, 'old_server_path'), hasattr(wire, 'old_lock_file'))")
run = SB + "/run"
check("socket / lock nfua-desktop:7; legacy socket is neither served nor tried (audit H-29)",
      out.splitlines() == [run + "/nfua-desktop:7.sock", run + "/nfua-desktop:7.lock", repr([run + "/nfua-desktop:7.sock"]),
                           run + "/nfua-desktop:7.sock", "False False"], (out, err))
if OLD_APP:
    rc, out, err = py("import wire; print(wire.paths())", {OLD_APP.upper() + "_SERVER": SB + "/x.sock"})
    check("a test's own socket (old variable): only that one", out == repr([SB + "/x.sock"]), (out, err))
rc, out, err = py("import wire; print(wire.paths())", {"NFUA_DESKTOP_SERVER": SB + "/new.sock"})
check("a test's own socket (NFUA_DESKTOP_SERVER): only that one", out == repr([SB + "/new.sock"]), (out, err))

# ---------------------------------------------------------------- This PC launchers
ex_olds = [n for n in apps.names("nfua-explorer", "folder")[1:] if n != "nfua-explorer"]
ex_cases = [("nfua-explorer", "::pc")] + [(o, "::pc") for o in ex_olds] + [("nfua-explorer-dev", "::pc"), ("other", "None")]
rc, out, err = py("import launchers as L\n"
                  "for p in %r:\n"
                  "    print(L.builtin_twin({'Type': 'Application', 'Exec': '/usr/bin/python3 /home/x/Claude/%%s/run.py \"This PC\"' %% p}))"
                  % ([p for p, _ in ex_cases],))
check("This PC launchers of the Explorer are the built-in This PC",
      out.splitlines() == [w for _, w in ex_cases], (out, err))

shutil.rmtree(SB, ignore_errors=True)
print("%d checks, %s" % (count[0], "ALL OK" if not fails else "%d FAILED" % len(fails)), flush=True)
sys.exit(1 if fails else 0)
