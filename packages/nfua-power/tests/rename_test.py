"""The move from the old names (rename 2026-11-20), all in the sandbox with stand-ins:

1. A handler started from the old code (a stand-in: old lock, old socket, logind inhibitor under
   the old name, settings in the old folder) keeps working with the new code around it: --status
   finds it, the guard counts it as ours, install.py leaves the folders alone. A new handler start
   holds the keys first, then asks it to quit, takes no lock of the old name and removes the stale
   old lock file (audit H-29), and copies the old settings and cache folders once (old ones kept).
2. install.py --files over an install made under the old names: new launcher / menu entry / login
   entry, the old login entry removed, the old command and a hidden old launcher kept for outside
   callers, the old folders copied and renamed to <old>.migrated-<date>; the undo's folder step
   puts them back.
3. Other apps' commands by their new name, the old command found while the transition table has it."""
import json
import os
import subprocess
import sys
import time

import common as c
from common import cli, wait

import power
import run
from nfua_common import apps, instance

t = c.Checks("rename")
HOME = os.environ["HOME"]

FAKE_OLD = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
import power
from nfua_common import instance
from nfua_common.instance import SelectLineServer as LineServer
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib
lock = instance.lock(power.OLD)
if lock is None:
    sys.exit("old lock taken")
bus = power.safe_system_bus()
r, fds = bus.call_with_unix_fd_list_sync(
    "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "Inhibit",
    GLib.Variant("(ssss)", (power.KEYS_WHAT, power.OLD, "old handler stand-in", "block")), GLib.VariantType("(h)"),
    Gio.DBusCallFlags.NONE, 5000, None, None)
fd = fds.get(r.unpack()[0])
done = []
def handler(line, pid):
    if line == "QUIT":
        done.append(1)
        return "OK"
    if line == "STATUS":
        return json.dumps({"running": True, "pid": os.getpid(), "settings": {}, "old": True})
    return "ERR"
srv = LineServer(power.OLD_SOCK, handler)
srv.listen()
srv.start_thread()
print("ready", flush=True)
while not done:
    time.sleep(0.05)
time.sleep(0.2)
srv.stop()
os.unlink(power.OLD_SOCK)
'''


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def fake_old():
    p = subprocess.Popen([sys.executable, "-c", FAKE_OLD, c.ROOT], stdout=subprocess.PIPE, text=True,
                         stderr=open(os.path.join(c.W, "fake-old.log"), "a"))
    c.procs.append(p)
    t.eq(p.stdout.readline().strip(), "ready", "old handler stand-in started")
    return p


try:
    c.logind()
    cfg_new, cfg_old = power.paths.config_dir(power.ID), power.old_dir("config")
    cache_new, cache_old = power.paths.cache_dir(power.ID), power.old_dir("cache")
    t.ok(cfg_new.startswith(HOME) and cfg_new.endswith("/nfua/power"), "new settings folder ~/.config/nfua/power", cfg_new)
    write(os.path.join(cfg_old, "config.json"), json.dumps({"display_off": 7, "button": "ask"}))
    write(os.path.join(cache_old, "guard.log"), "2026-11-19 04:33:00 old line\n")

    # ---- 1. the old handler still runs
    old = fake_old()
    t.ok(power.keys_holder(power.inhibitors(), power.WHO_NAMES) == old.pid, "old-name inhibitor counts as ours")
    t.eq(power.old_handler(), old.pid, "old handler found by its old lock")
    t.eq(power.sock(), power.OLD_SOCK, "the old socket is used while no new one exists")
    t.eq(power.folder("config"), cfg_old, "settings folder in use: the old one (the old handler runs on it)")
    st = json.loads(cli("--status")[1])
    t.ok(st.get("old") and st["inhibitor_held"] and st["power_key_handled_by"] == "nfua-power",
         "--status reaches the old handler", st)
    rc, out, err = cli("--guard-check")
    t.ok(rc == 0 and not power.xfpm_pids(), "guard: the old handler holds the key, nothing started", err)
    import install
    moved = install.move_folders()
    t.ok(moved["config"].startswith("kept") and not os.path.exists(cfg_new) and os.path.isdir(cfg_old),
         "install.py leaves the folders while the old handler runs", moved)

    d = c.daemon()                              # the new handler: keys first, then the old one quits
    t.ok(wait(lambda: old.poll() is not None, 6), "the old handler was asked to quit")
    t.eq(power.keys_holder(power.inhibitors(), power.WHO_NAMES), d.pid, "the new handler holds the keys")
    t.ok(wait(lambda: "folders:" in c.read(os.path.join(c.W, "daemon.log")), 5), "the handler got past the old one")
    t.eq(instance.lock_pid(power.OLD), None, "H-29: the new handler takes no lock under the old name")
    t.ok(not os.path.lexists(instance.lock_path(power.OLD)) and not os.path.lexists(power.OLD_SOCK),
         "H-29: the old handler's lock and socket files are gone (stale ones removed, none created)",
         [p for p in (instance.lock_path(power.OLD), power.OLD_SOCK) if os.path.lexists(p)])
    t.ok(wait(lambda: "folders:" in c.read(os.path.join(c.W, "daemon.log")), 5), "the handler copied the folders",
         c.read(os.path.join(c.W, "daemon.log"))[-400:])
    t.ok(json.load(open(os.path.join(cfg_new, "config.json"))).get("display_off") == 7, "settings copied to the new folder")
    t.ok(os.path.exists(os.path.join(cfg_new, ".migrated-from")), "the copy says where it came from")
    t.ok("old line" in c.read(os.path.join(cache_new, "guard.log")), "cache copied to ~/.cache/nfua/power")
    t.ok(os.path.isfile(os.path.join(cfg_old, "config.json")), "old settings folder kept (copy, never move)")
    st = c.status()
    t.eq((st["settings"]["display_off"], st.get("old")), (7, None), "--status: the new handler with the copied settings")
    t.eq(power.sock(), power.SOCK, "the new socket")
    rc, out, err = cli("--set", "display_off=9")
    t.ok(rc == 0 and json.load(open(os.path.join(cfg_new, "config.json"))).get("display_off") == 9
         and json.load(open(os.path.join(cfg_old, "config.json"))).get("display_off") == 7,
         "--set writes the new folder only", out + err)
    t.eq(power.old_handler(), None, "no old handler while the new one runs")
    moved = install.move_folders()
    t.ok("renamed" in moved["config"] and not os.path.exists(cfg_old) and os.path.isdir(cfg_new),
         "with the new handler running, install.py renames the old folders", moved)
    c.stop(d)

    # ---- 2. install.py --files over an install made under the old names (own HOME)
    home2 = os.path.join(c.W, "home2")
    env2 = {"HOME": home2, "XDG_CONFIG_HOME": os.path.join(home2, ".config"),
            "XDG_CACHE_HOME": os.path.join(home2, ".cache"), "XDG_DATA_HOME": os.path.join(home2, ".local", "share"),
            "XDG_STATE_HOME": os.path.join(home2, ".local", "state"), "NFUA_COMMON_INSTALL_FENCE": home2}
    old_cfg2 = os.path.join(home2, ".config", power.OLD)
    write(os.path.join(old_cfg2, "config.json"), json.dumps({"display_off": 3}))
    write(os.path.join(home2, ".cache", power.OLD, "saver.json"), "{}")
    made = subprocess.run([sys.executable, "-c", r'''
import os, sys
sys.path.insert(0, sys.argv[1])
import power
from nfua_common import installer
i = installer.Installer(power.APP, state_file=os.path.join(power.old_dir("config"), "install-state.json"))
i.launcher(power.OLD, [sys.executable, os.path.join(sys.argv[1], "run.py")])
i.desktop_entry(power.OLD, Name="Power Options", Exec=power.OLD, Icon=power.OLD)
i.autostart(power.OLD, Name="Power Options (power button handler)", Exec=power.OLD + " --start", Icon=power.OLD)
i.state["switched"] = {"time": "2026-11-16 09:49:47", "xfpm_stopped": [1]}
i.finish()
''', c.ROOT], capture_output=True, text=True, env=dict(os.environ, **env2))
    t.eq(made.returncode, 0, "an install under the old names (stand-in of the live state)", made.stderr)
    old_cmd_text = c.read(os.path.join(home2, ".local", "bin", power.OLD))
    old_desk_text = c.read(os.path.join(home2, ".local", "share", "applications", power.OLD + ".desktop"))
    auto2 = os.path.join(home2, ".config", "autostart")
    t.ok(os.path.exists(os.path.join(auto2, power.OLD + ".desktop")), "old login entry there before")

    def files2():
        r = subprocess.run([sys.executable, os.path.join(c.ROOT, "install.py"), "--files"], capture_output=True,
                           text=True, timeout=60, env=dict(os.environ, **env2))
        with open(os.path.join(c.W, "install-out.txt"), "a") as f:
            f.write("=== rename --files -> %d\n%s%s" % (r.returncode, r.stdout, r.stderr))
        return r.returncode, r.stdout + r.stderr

    # while an old handler runs (its lock is held): files yes, folders no
    holder = subprocess.Popen([sys.executable, "-c", "import sys, time; sys.path.insert(0, sys.argv[1]); import power; "
                               "from nfua_common import instance; l = instance.lock(power.OLD); print('ok', flush=True); "
                               "time.sleep(60)", c.ROOT], stdout=subprocess.PIPE, text=True)
    c.procs.append(holder)
    holder.stdout.readline()
    rc, out = files2()
    t.ok(rc == 0 and "kept: the handler started from the old code" in out, "--files with an old handler: folders kept", out)
    t.ok(os.path.isdir(old_cfg2) and not os.path.exists(os.path.join(home2, ".config", "nfua", "power")),
         "no copy made while the old handler runs")
    t.ok("Exec=nfua-power --start" in c.read(os.path.join(auto2, "nfua-power.desktop")), "new login entry")
    t.ok("no longer ours, left as it is" in out, "--files says the old-name files are not ours any more", out)
    t.ok(not os.path.exists(os.path.join(auto2, power.OLD + ".desktop")), "old login entry removed")
    c.stop(holder)

    rc, out = files2()
    t.eq(rc, 0, "--files again (no old handler)", out)
    new_cfg2 = os.path.join(home2, ".config", "nfua", "power")
    t.ok(json.load(open(os.path.join(new_cfg2, "config.json"))) == {"display_off": 3}, "settings copied")
    t.ok(os.path.exists(os.path.join(new_cfg2, "install-state.json")), "install record now in the new folder")
    renamed = [n for n in os.listdir(os.path.join(home2, ".config")) if n.startswith(power.OLD + ".migrated-")]
    t.ok(not os.path.exists(old_cfg2) and len(renamed) == 1, "old settings folder renamed, not deleted", renamed)
    t.ok(os.path.exists(os.path.join(home2, ".cache", "nfua", "power", "saver.json"))
         and not os.path.exists(os.path.join(home2, ".cache", power.OLD)), "cache copied, old one renamed")
    bin2 = os.path.join(home2, ".local", "bin")
    apps2 = os.path.join(home2, ".local", "share", "applications")
    t.ok(os.access(os.path.join(bin2, "nfua-power"), os.X_OK), "new command")
    t.ok(c.read(os.path.join(bin2, power.OLD)) == old_cmd_text and c.read(os.path.join(apps2, power.OLD + ".desktop")) == old_desk_text,
         "old command and old launcher an earlier install wrote: left exactly as they were (not rewritten, not removed)")
    state2 = json.load(open(os.path.join(new_cfg2, "install-state.json")))["files"]
    t.ok(not [p for p in state2 if os.path.basename(p).startswith(power.OLD)], "no old-name file left in the install record", list(state2))
    # the coordinator moves the old ones out (wave 2b): --status and --files stay clean
    os.rename(os.path.join(bin2, power.OLD), os.path.join(home2, "moved-old-cmd"))
    os.rename(os.path.join(apps2, power.OLD + ".desktop"), os.path.join(home2, "moved-old-desktop"))
    st2 = subprocess.run([sys.executable, os.path.join(c.ROOT, "install.py"), "--status"], capture_output=True, text=True,
                         env=dict(os.environ, **env2))
    files_st = json.loads(st2.stdout)["files"]
    t.ok(st2.returncode == 0 and "missing" not in files_st.values() and "changed" not in files_st.values(),
         "--status: an old link gone is no problem", st2.stdout[-500:] + st2.stderr)
    t.ok(not os.path.lexists(os.path.join(bin2, power.OLD)), "--status brought nothing back")
    rc, out = files2()
    t.ok(not os.path.lexists(os.path.join(bin2, power.OLD)) and not os.path.exists(os.path.join(apps2, power.OLD + ".desktop")),
         "--files after the old ones were moved out: they do not come back")
    t.ok(rc == 0 and "migrated" not in out.split("folders:")[1].split("\n")[0], "--files a third time: nothing moved again", out)

    undo = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import install; "
                           "install.put_folders_back()", c.ROOT], capture_output=True, text=True,
                          env=dict(os.environ, **env2))
    t.ok(undo.returncode == 0 and os.path.isdir(old_cfg2) and os.path.isdir(os.path.join(home2, ".cache", power.OLD)),
         "undo's folder step: the old folders back under their names", undo.stdout + undo.stderr)

    # ---- 3. other apps by their new command name
    calls_dir = os.path.join(c.W, "oldbin")
    os.makedirs(calls_dir, exist_ok=True)
    t.ok(power.program("nfua-taskbar").endswith("/tests/bin/nfua-taskbar"), "nfua-taskbar found by its new name")
    olds = apps.names("nfua-osd", "command")[1:]
    if olds:
        stand = os.path.join(calls_dir, olds[0])
        write(stand, "#!/bin/sh\nexit 0\n")
        os.chmod(stand, 0o755)
        saved = os.environ["PATH"]
        os.environ["PATH"] = calls_dir + ":/usr/bin:/bin"
        try:
            t.eq(power.program("nfua-osd"), stand, "only the old command installed: it is used")
        finally:
            os.environ["PATH"] = saved
    else:
        print("note: no transition table any more; old-command fallback not checked")

    # ---- 4. empty legacy table (no legacy-names.txt): power, install, run, ui all work with OLD == ""
    home3 = os.path.join(c.W, "home3")
    env3 = dict(os.environ, HOME=home3,
                XDG_CONFIG_HOME=os.path.join(home3, ".config"),
                XDG_CACHE_HOME=os.path.join(home3, ".cache"),
                XDG_DATA_HOME=os.path.join(home3, ".local", "share"),
                XDG_STATE_HOME=os.path.join(home3, ".local", "state"),
                XDG_RUNTIME_DIR=os.path.join(home3, "runtime"),
                NFUA_COMMON_INSTALL_FENCE=home3,
                NFUA_LEGACY_NAMES="")
    os.makedirs(env3["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)
    empty_leg = subprocess.run([sys.executable, "-c", r'''
import os, sys
sys.path.insert(0, sys.argv[1])
import power
from nfua_common import instance, legacy
legacy.table_files = lambda: []
legacy.table(reload=True)
# re-import power, install, run, ui with empty legacy table
for mod in ("power", "install", "run", "ui"):
    sys.modules.pop(mod, None)
import power, install, run, ui
assert power.OLD == "", repr(power.OLD)
assert power.OLD_SOCK == "", repr(power.OLD_SOCK)
assert power.WHO_NAMES == (power.APP,), repr(power.WHO_NAMES)
assert power.old_dir("config") is None
assert power.old_handler() is None
assert power.retire_old_runtime() == []
assert power.migrate() == {}
assert power.sock() == power.SOCK

assert install.OLD == ""
inst = install.make_installer()
assert install.old_paths(inst) == []
assert install.forget_old(inst) == []
assert install.move_folders() == {}
assert install.put_folders_back() is None
install.files(inst)
install.login_entries(inst)
inst.finish()
assert install.status() == 0
assert os.path.isfile(os.path.join(os.environ["XDG_CONFIG_HOME"], "autostart", power.APP + ".desktop"))

assert run.OLD_UNITS == (), repr(run.OLD_UNITS)

assert ui.OLD_UI_SOCK == "", repr(ui.OLD_UI_SOCK)
asked = []
orig_exists = os.path.exists
os.path.exists = lambda p: (asked.append(p) or orig_exists(p))
orig_lock = instance.lock
orig_hand = instance.hand_over
instance.lock = lambda *_a, **_kw: None
instance.hand_over = lambda *_a, **_kw: "OK"
try:
    assert ui.main("plans") == 0
finally:
    os.path.exists = orig_exists
    instance.lock = orig_lock
    instance.hand_over = orig_hand
assert "" not in asked, repr(asked)
assert ui.UI_SOCK in asked, repr(asked)

stopped_units = []
orig_stop = install.restart.stop_unit
install.restart.stop_unit = lambda u, *_a, **_kw: stopped_units.append(u)
try:
    install.stop_handler()
finally:
    install.restart.stop_unit = orig_stop
assert stopped_units == [run.UNIT], repr(stopped_units)
''', c.ROOT], capture_output=True, text=True, timeout=60, env=env3)
    t.eq(empty_leg.returncode, 0, "empty legacy table: power/install/run/ui work with OLD == ''",
         empty_leg.stdout + empty_leg.stderr)
finally:
    c.stop_all()
t.finish()
