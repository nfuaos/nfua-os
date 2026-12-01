#!/usr/bin/env python3
"""Rebrand phase 4, wave 1 (2026-11-20), sandbox HOME only: the old live state of the win10settings names (made with
the library's installer, as the earlier install.py did) -> Settings' start copies the old config / data folders once
(old kept) -> install.py over it (new names; the old command a link; the old launchers hidden; the old Win+P sign-in
entry off; the old folders renamed <old>.migrated-<date>) -> a second install changes nothing -> --undo puts the live
state back exactly (old command, old entries, old folders). Wave 2c: no old name is ever created; old files still there
are left alone, a moved-out one shows as "moved" in --status. The old sockets are asked for one restart."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

W = os.environ.get("W", "")
HOME = os.environ["HOME"]
assert W and HOME.startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(k)
import wire  # noqa: E402
import store  # noqa: E402
from nfua_common.installer import Installer  # noqa: E402

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


CFG, DATA = os.path.join(HOME, ".config"), os.path.join(HOME, ".local", "share")
OLD_CFG, OLD_DATA = os.path.join(CFG, "win10settings"), os.path.join(DATA, "win10settings")
NEW_CFG, NEW_DATA = os.path.join(CFG, "nfua", "settings"), os.path.join(DATA, "nfua", "settings")
BIN = os.path.join(HOME, ".local", "bin")
APPS = os.path.join(DATA, "applications")
AUTO = os.path.join(CFG, "autostart")
check("the sandbox's own folders", store.own_config() == NEW_CFG and store.own_data() == NEW_DATA, store.own_config())

# ---------------------------------------------------------------- the live state before wave 1 (old names)
old = Installer("win10settings", here=ROOT, quiet=True, state_file=os.path.join(OLD_CFG, "install-state.json"))
old.launcher("win10settings", ["/usr/bin/python3", os.path.join(ROOT, "run.py")])
for name, arg in (("win10settings", " %u"), ("win10settings-system", " --system"), ("win10settings-mouse", " --mouse"),
                  ("win10settings-control", " --control")):
    old.desktop_entry(name, Name="Old " + name, Exec=old.bin("win10settings") + arg, Icon=name, StartupWMClass=name)
old.finish()
w(os.path.join(AUTO, "win10settings-project.desktop"),
  "[Desktop Entry]\nType=Application\nName=Display switcher (Win+P)\nExec=win10settings --project --resident\n")
w(os.path.join(OLD_CFG, "config.json"), json.dumps({"icon_style": "sharp", "show_details": True}))
w(os.path.join(OLD_CFG, "hotkeys.json"), json.dumps({"<Super>p": "win10settings --project"}))
w(os.path.join(OLD_DATA, "changes.log"), "2026-11-19 old line\n")
w(os.path.join(OLD_DATA, "backup", "keyboard.previous.json"), "{}\n")
live_before = {p: read(p) for p in [os.path.join(BIN, "win10settings"), os.path.join(AUTO, "win10settings-project.desktop")]
               + [os.path.join(APPS, n + ".desktop") for n in ("win10settings", "win10settings-system",
                                                               "win10settings-mouse", "win10settings-control")]}
check("the old live state is there", all(v for v in live_before.values()), str([k for k, v in live_before.items() if not v]))

# ---------------------------------------------------------------- the copy at Settings' start
env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--get", "icon_style"], capture_output=True, text=True,
                   timeout=60, env=env)
check("a start copies the old folders: config", read(os.path.join(NEW_CFG, "config.json")) ==
      read(os.path.join(OLD_CFG, "config.json")) and os.path.isfile(os.path.join(NEW_CFG, ".migrated-from")),
      r.stderr[-300:])
check("... and data (backups, the change log)", read(os.path.join(NEW_DATA, "changes.log")) == "2026-11-19 old line\n"
      and os.path.isfile(os.path.join(NEW_DATA, "backup", "keyboard.previous.json")))
check("... the old folders stay", os.path.isfile(os.path.join(OLD_CFG, "config.json"))
      and os.path.isfile(os.path.join(OLD_DATA, "changes.log")))
check("Settings reads its own key from the new folder", r.stdout.strip().strip('"') == "sharp", r.stdout + r.stderr[-300:])
check("Settings writes its change log in the new folder", store.LOG_FILE() == os.path.join(NEW_DATA, "changes.log")
      and store.OWN_CONFIG() == os.path.join(NEW_CFG, "config.json"))
again = store.migrate()
check("a second start copies nothing", all(isinstance(v, dict) and v["why"] == "new exists" for v in again.values()), str(again))
r = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--get", "icon_style"], capture_output=True, text=True,
                   timeout=60, env=dict(env, CLAUDECODE="1"))
check("a Claude session never copies (read-only)", r.returncode == 0)


# ---------------------------------------------------------------- install.py over the live state
def install(*args):
    p = subprocess.run([sys.executable, os.path.join(ROOT, "install.py")] + list(args), capture_output=True, text=True,
                       timeout=120, env=env)
    return p.returncode, p.stdout + p.stderr


rc, out = install()
today = time.strftime("%Y%m%d")
check("install over the old names runs", rc == 0, out[-600:])
check("the new command", "run.py" in (read(os.path.join(BIN, "nfua-settings")) or ""))
check("an old command that is still there is left alone (wave 2c: never created, never removed here)",
      read(os.path.join(BIN, "win10settings")) == live_before[os.path.join(BIN, "win10settings")]
      and not os.path.islink(os.path.join(BIN, "win10settings")))
for n, wm in (("nfua-settings", "nfua-settings"), ("nfua-settings-system", "nfua-settings-system"),
              ("nfua-settings-mouse", "nfua-settings-mouse"), ("nfua-settings-control", "nfua-settings-control")):
    t = read(os.path.join(APPS, n + ".desktop")) or ""
    check("launcher %s with its window class" % n, "StartupWMClass=%s\n" % wm in t and "NoDisplay" not in t, t[:200])
check("old launchers that are still there are left as they were",
      all(read(os.path.join(APPS, n + ".desktop")) == live_before[os.path.join(APPS, n + ".desktop")]
          for n in ("win10settings", "win10settings-system", "win10settings-mouse", "win10settings-control")))
check("the Display switcher's sign-in entry under the new name",
      "nfua-settings --project --resident" in (read(os.path.join(AUTO, "nfua-settings-project.desktop")) or ""))
check("the old sign-in entry is left as it was (not rewritten)",
      read(os.path.join(AUTO, "win10settings-project.desktop")) == live_before[os.path.join(AUTO, "win10settings-project.desktop")])
check("the old folders are renamed, not deleted", not os.path.exists(OLD_CFG) and not os.path.exists(OLD_DATA)
      and os.path.isfile(os.path.join(CFG, "win10settings.migrated-" + today, "config.json"))
      and os.path.isfile(os.path.join(DATA, "win10settings.migrated-" + today, "changes.log")), str(os.listdir(CFG)))
check("the old install record is set aside (this install records the live state)",
      os.path.isfile(os.path.join(NEW_CFG, "install-state.win10settings.json")) and
      os.path.join(BIN, "nfua-settings") in json.load(open(os.path.join(NEW_CFG, "install-state.json")))["files"])
rc, out = install("--status")
check("--status lists the new names", rc == 0 and "nfua-settings.desktop" in out, out[-400:])
rc, out = install()
check("a second install changes nothing and does not fail", rc == 0 and "renamed" not in out and
      "win10settings" not in out, out[-400:])
check("... the config is still the copied one", json.load(open(os.path.join(NEW_CFG, "config.json")))["icon_style"] == "sharp")

# ---------------------------------------------------------------- --undo: the live state as it was
rc, out = install("--undo")
check("--undo runs", rc == 0, out[-600:])
after = {p: read(p) for p in live_before}
check("--undo: the old command and launchers and sign-in entry exactly as before",
      after == live_before and not os.path.islink(os.path.join(BIN, "win10settings")),
      str([p for p in live_before if after[p] != live_before[p]]))
check("--undo: the new files are gone", not os.path.exists(os.path.join(BIN, "nfua-settings"))
      and not os.path.exists(os.path.join(APPS, "nfua-settings.desktop"))
      and not os.path.exists(os.path.join(AUTO, "nfua-settings-project.desktop")))
check("--undo: the old folders are back", os.path.isfile(os.path.join(OLD_CFG, "config.json"))
      and os.path.isfile(os.path.join(OLD_DATA, "changes.log")) and not os.path.exists(os.path.join(CFG, "win10settings.migrated-" + today)))
check("--undo: the new folders set aside (never deleted), so a later install copies afresh",
      not os.path.exists(NEW_CFG) and os.path.isdir(NEW_CFG + ".undone-" + today), str(os.listdir(os.path.join(CFG, "nfua"))))
rc, out = install()
check("install again after --undo: copied afresh", rc == 0 and os.path.isfile(os.path.join(NEW_CFG, "config.json"))
      and os.path.isdir(os.path.join(CFG, "win10settings.migrated-" + today)), out[-400:])
install("--undo")

# ---------------------------------------------------------------- a fresh account: no old name is created
for p in list(live_before):
    if os.path.lexists(p):
        os.unlink(p)
rc, out = install()
made = [p for p in live_before if os.path.lexists(p)] + [n for n in os.listdir(BIN) if n.startswith("win10")]
check("a fresh install creates no old name at all", rc == 0 and not made, str(made) + out[-300:])
rc, out = install("--status")
check("--status: nothing missing", rc == 0 and "missing" not in out, out[-400:])
st_file = os.path.join(NEW_CFG, "install-state.json")
st = json.load(open(st_file))
st["files"][os.path.join(BIN, "win10settings")] = {"before": {"kind": "none"}, "ours": "link:nfua-settings"}
json.dump(st, open(st_file, "w"))
rc, out = install("--status")
check("--status: an old link an earlier install made, since moved out, is 'moved', not missing",
      rc == 0 and "moved     " + os.path.join(BIN, "win10settings") in out and "missing" not in out, out[-400:])
install("--undo")

# ---------------------------------------------------------------- the old sockets, for one restart
for k in [k for k in os.environ if k.startswith(("NFUA_SETTINGS_", "WIN10SETTINGS_")) and k.endswith("_SERVER")]:
    os.environ.pop(k)
from nfua_common import instance  # noqa: E402
new_sock = instance.socket_path(wire.APP)
check("the socket's new name", os.path.basename(new_sock).startswith("nfua-settings-"), new_sock)
check("the old socket of each window", wire.old_socket(new_sock) == instance.socket_path("win10settings") and
      wire.old_socket(instance.socket_path(wire.MOUSE_APP)) == instance.socket_path("win10settings-mouse") and
      wire.old_socket(instance.socket_path(wire.PROJECT_APP)) == instance.socket_path("win10settings-project"))
old_path = instance.socket_path("win10settings")
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
if os.path.exists(old_path):
    os.unlink(old_path)
srv.bind(old_path)
srv.listen(2)
got = []


def serve():
    c, _ = srv.accept()
    got.append(c.recv(1000).decode())
    c.sendall(b"OLD-OK\n")
    c.close()


threading.Thread(target=serve, daemon=True).start()
check("a window of the old code still answers (asked on its old socket)", wire.ask(new_sock, "PING", timeout=2) == "OLD-OK"
      and got == ["PING\n"], str(got))
srv.close()
os.unlink(old_path)
check("nobody on either socket: None", wire.ask(new_sock, "PING", timeout=1) is None)
os.environ["NFUA_SETTINGS_SERVER"] = W + "/run/own.sock"
check("a test's own socket ($NFUA_SETTINGS_SERVER): no old socket asked",
      wire.old_socket(instance.socket_path(wire.APP)) is None)

print("phase4: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
