#!/usr/bin/python3
"""Screenless checks: the node table, command-line words, app states (stand-in folders), the
hook probe, Local Users and Groups from a fixture, the library's embed.parse, the new / old names
(wire), and run.py's read-only commands and exit codes. Run by tests/all.sh."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.environ["NFUA_COMMON"])
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

# a sandbox HOME: nfua_noscreen keeps the account's own, and run.py --set / the migration write
SANDBOX = tempfile.mkdtemp(prefix="compmgmt-units-home-")
os.environ["HOME"] = SANDBOX
for _k in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
    os.environ.pop(_k, None)
os.environ["XDG_RUNTIME_DIR"] = os.path.join(SANDBOX, "run")
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
sys.path.insert(0, ROOT)
t = Checks("nfua-compmgmt units")
work = tempfile.mkdtemp(prefix="compmgmt-units-")
fake = os.path.join(work, "fake")
subprocess.run([sys.executable, os.path.join(HERE, "make_apps.py"), fake, "--no-hook", "devmgmt", "--tree", "taskschd"],
               check=True)
os.environ.update(NFUA_COMPMGMT_APPS=os.path.join(fake, "apps"), NFUA_COMPMGMT_BIN=os.path.join(fake, "bin"),
                  NFUA_COMPMGMT_USERS_FIXTURE=os.path.join(HERE, "fixtures", "users.json"))
import snapins  # noqa: E402
import snapin  # noqa: E402
import users  # noqa: E402

# ------------------------------------------------------------------ the tree
ids = [n[0] for n in snapins.NODES]
t.eq(ids[:3], ["compmgmt", "systemtools", "taskschd"], "tree starts like Windows' compmgmt")
t.eq([n["name"] for n in snapins.children("systemtools")],
     ["Task Scheduler", "Event Viewer", "Shared Folders", "Local Users and Groups", "Performance", "Device Manager"],
     "System Tools has Windows' six items in Windows' order")
t.eq([n["name"] for n in snapins.children("storage")], ["Disk Management"], "Storage > Disk Management")
t.eq([n["name"] for n in snapins.children("servicesapps")], ["Services", "WMI Control"], "Services and Applications")
for word, want in (("devmgmt", "devmgmt"), ("devmgmt.msc", "devmgmt"), ("DISKMGMT.MSC", "diskmgmt"),
                   ("services.msc", "services"), ("eventvwr", "eventvwr"), ("taskschd.msc", "taskschd"),
                   ("fsmgmt", "fsmgmt"), ("lusrmgr.msc", "lusrmgr"), ("users", "lusrmgr/users"),
                   ("perfmon", "perfmon"), ("Device Manager", "devmgmt"), ("compmgmt.msc", "compmgmt"),
                   ("wmimgmt.msc", "wmimgmt"), ("nonsense", None), ("", None)):
    t.eq(snapins.resolve(word), want, "word %r -> %r" % (word, want))

# ------------------------------------------------------------------ app states
st = {r["id"]: r["state"] for r in snapins.listing()}
t.eq(st["services"], "embed", "an app with the hook is shown inside")
t.eq(st["devmgmt"], "window", "an app without the hook opens its own window")
t.eq(st["fsmgmt"], "not_installed", "Shared Folders greyed until nfua-sharing's launcher exists")
t.eq(st["wmimgmt"], "absent", "WMI Control greyed")
t.eq(st["lusrmgr/users"], "builtin", "Users built in")
os.environ["NFUA_COMPMGMT_BIN"] = os.path.join(work, "bin2")
os.makedirs(os.environ["NFUA_COMPMGMT_BIN"])
open(os.path.join(os.environ["NFUA_COMPMGMT_BIN"], "nfua-sharing"), "w").close()
os.chmod(os.path.join(os.environ["NFUA_COMPMGMT_BIN"], "nfua-sharing"), 0o755)
t.eq(snapins.node_state("fsmgmt"), "builtin", "installed sharing -> Shared Folders lists (built in)")
t.eq(snapins.node_state("fsmgmt/sessions"), "builtin", "... Sessions too")
os.environ["NFUA_COMPMGMT_BIN"] = os.path.join(fake, "bin")
t.eq(snapins.node_state("lusrmgr"), "builtin", "no nfua-accounts: our read-only list")
acc = os.path.join(fake, "apps", "nfua-accounts")
os.makedirs(acc)
with open(os.path.join(acc, "run.py"), "w") as f:
    f.write("spec = embed.parse(sys.argv)\nembed.attach(win, spec)\n")
t.eq(snapins.node_state("lusrmgr"), "embed", "nfua-accounts with the hook: it shows Local Users and Groups")
t.eq(snapins.app_info("lusrmgr")["command"][-1], "--lusrmgr", "... as nfua-accounts --lusrmgr")
import shutil  # noqa: E402
shutil.rmtree(acc)
os.environ["NFUA_COMPMGMT_APPS"] = os.path.join(work, "nothing")
t.eq(snapins.app_info("services")["state"], "missing", "an app folder that is gone -> missing (greyed)")
os.environ["NFUA_COMPMGMT_APPS"] = os.path.join(fake, "apps")

# ------------------------------------------------------------------ hook probe on the LIVE apps (read only)
d = tempfile.mkdtemp(dir=work)
with open(os.path.join(d, "run.py"), "w") as f:
    f.write("spec = embed.parse(sys.argv)\n")
t.ok(not snapin.has_hook(d), "probe: parse alone is not a hook")
with open(os.path.join(d, "app.py"), "w") as f:
    f.write("qembed.attach(win, spec)\n")
t.ok(snapin.has_hook(d), "probe: parse in run.py + attach in app.py is a hook")
t.ok(not snapin.has_hook(os.path.join(work, "nope")), "probe: a missing folder has no hook")

# ------------------------------------------------------------------ Local Users and Groups (fixture)
s = users.Snapshot()
names = [a.name for a in s.accounts]
t.eq(names[:3], ["alice", "bob", "kiosk"], "people (UID_MIN..UID_MAX) first, by name")
a = s.account("alice")
t.ok(a.admin and a.description == "Administrator", "member of sudo = Administrator")
t.eq(a.full, "Alice Example", "full name from GECOS")
t.eq(a.groups, ["adm", "alice", "lpadmin", "plugdev", "sambashare", "sudo"], "alice member of (incl. primary)")
t.ok(not s.account("kiosk").can_sign_in, "nologin shell = can't sign in")
t.eq(s.account("bob").description, "Standard user", "bob standard user")
t.ok(s.account("root").admin and "superuser" in s.account("root").description, "root = superuser")
t.eq(s.account("daemon").description, "System account for daemon", "system account text")
g = s.group("sambashare")
t.eq(g.all_members(), ["alice", "bob"], "group members")
t.eq(g.description, "Members can share folders on the network", "group description")
t.eq(s.group("alice").all_members(), ["alice"], "primary group members")
t.eq(s.counts(), {"users": 3, "accounts": 7, "groups": 12}, "counts")
t.ok(json.dumps([x.as_json() for x in s.accounts]) and True, "as_json works")

# ------------------------------------------------------------------ Shared Folders (stand-in samba, fixture)
import shares  # noqa: E402
subprocess.run([sys.executable, os.path.join(HERE, "make_apps.py"), fake, "--no-hook", "devmgmt", "--tree", "taskschd",
                "--installed", "fsmgmt", "--samba"], check=True)
os.environ.update(NFUA_COMPMGMT_SAMBA_BIN=os.path.join(fake, "samba"), NFUA_COMPMGMT_SMBD_RUNNING="0")
sh = shares.Snapshot()
t.eq([x.name for x in sh.shares], ["Documents", "print$", "printers"], "shares: smb.conf + users' shares, by name")
t.ok(sh.share("Documents").user_share and not sh.share("printers").user_share, "a user's share has Properties")
t.eq(sh.share("printers").kind, "printer", "printer share")
t.eq(sh.why, "The Server service (smbd) isn't running.", "smbd off: sessions say why")
t.eq(sh.share("Documents").connections, None, "no session data: connections blank")
os.environ.update(NFUA_COMPMGMT_SMBD_RUNNING="1", NFUA_COMPMGMT_SESSIONS_FIXTURE="none")
t.ok("Only an administrator" in shares.Snapshot().why, "smbd on, no service method: says smbstatus needs root")
os.environ["NFUA_COMPMGMT_SESSIONS_FIXTURE"] = os.path.join(HERE, "fixtures", "smbstatus.json")
sh = shares.Snapshot()
t.eq(sh.why, "", "sessions from the service (fixture)")
t.eq([(s_["user"], s_["computer"], s_["guest"], s_["open_files"]) for s_ in sh.sessions],
     [("alice", "203.0.113.5", "No", 1)], "session row")
t.eq(sh.share("Documents").connections, 2, "# client connections from tcons")
t.eq([(f["path"], f["by"], f["mode"]) for f in sh.open_files],
     [("/home/alice/Documents/report.odt", "alice", "Write + Read")], "open file row")
os.environ["NFUA_COMPMGMT_SAMBA_BIN"] = os.path.join(work, "nosamba")
t.ok(not shares.Snapshot().installed and shares.Snapshot().shares == [], "no samba: no shares, says so")
for k in ("NFUA_COMPMGMT_SAMBA_BIN", "NFUA_COMPMGMT_SMBD_RUNNING", "NFUA_COMPMGMT_SESSIONS_FIXTURE"):
    os.environ.pop(k)

# ------------------------------------------------------------------ the library's embed.parse (0.1.26)
from nfua_common import embed as pe  # noqa: E402
argv = ["run.py", "--select", "x", "--embed-into", "0x400010", "--embed-top=4194311"]
sp = pe.parse(argv)
t.ok(sp is not None and sp.slot == 0x400010 and sp.top == 4194311, "parse: both options, hex and =form")
t.eq(argv, ["run.py", "--select", "x"], "parse removes the options, keeps the rest")
t.eq(pe.parse(["run.py", "--select", "x"]), None, "parse: not embedded -> None")
for bad in (["--embed-into"], ["--embed-into", "abc"], ["--embed-into", "0"], ["--embed-into=-5"]):
    try:
        pe.parse(list(bad))
        t.ok(False, "parse refuses %r" % bad)
    except ValueError:
        t.ok(True, "parse refuses %r" % bad)
sp = pe.parse(["--embed-into", "77"])
t.eq((sp.slot, sp.top), (77, 0), "parse: top optional")
argv = ["run.py", "--", "--embed-into", "5"]
t.eq((pe.parse(argv), argv), (None, ["run.py", "--", "--embed-into", "5"]), "parse stops at a lone --")
import importlib.util  # noqa: E402
qtsrc = open(importlib.util.find_spec("nfua_common.qt.embed").origin).read()
t.ok("quit_loop" in qtsrc and "def attach(" in qtsrc and "def is_embedded(" in qtsrc, "library qt.embed: attach / is_embedded / quit_loop")
t.ok("PyQt6" not in open(importlib.util.find_spec("nfua_common.embed").origin).read(), "library embed (run.py half) has no Qt")

# ------------------------------------------------------------------ names (wire): new first, old as a fallback
import wire  # noqa: E402
t.eq(wire.APP, "nfua-compmgmt", "the app's name is the new one")
t.ok("win10compmgmt" in wire.old_names(), "the old name comes from the shell's table", detail=wire.old_names())
os.environ["WIN10COMPMGMT_ONLYOLD"] = "old"
os.environ["NFUA_COMPMGMT_BOTH"] = "new"
os.environ["WIN10COMPMGMT_BOTH"] = "old"
t.eq((wire.env("ONLYOLD"), wire.env("BOTH"), wire.env("NONE", "d")), ("old", "new", "d"),
     "env: NFUA_COMPMGMT_* first, WIN10COMPMGMT_* read as a fallback")
for _k in ("WIN10COMPMGMT_ONLYOLD", "NFUA_COMPMGMT_BOTH", "WIN10COMPMGMT_BOTH"):
    os.environ.pop(_k)
cb = os.path.join(work, "cmdbin")
os.makedirs(cb)
saved_bin = os.environ["NFUA_COMPMGMT_BIN"]
os.environ["NFUA_COMPMGMT_BIN"] = cb
t.eq(wire.command("nfua-taskmgr"), None, "command: not installed -> None")
from nfua_common import legacy  # noqa: E402
os.environ["NFUA_COMPMGMT_APPS"] = legacy.apps_dir()                # the shell's table lives there
open(os.path.join(cb, "win10taskmgr"), "w").close()
os.chmod(os.path.join(cb, "win10taskmgr"), 0o755)
t.eq(wire.command("nfua-taskmgr"), os.path.join(cb, "win10taskmgr"), "command: only the old command -> the old one")
open(os.path.join(cb, "nfua-taskmgr"), "w").close()
os.chmod(os.path.join(cb, "nfua-taskmgr"), 0o755)
t.eq(wire.command("nfua-taskmgr"), os.path.join(cb, "nfua-taskmgr"), "command: the new one first")
os.environ["NFUA_COMPMGMT_BIN"] = saved_bin
os.environ["NFUA_COMPMGMT_APPS"] = os.path.join(fake, "apps")
t.eq(os.path.basename(snapins.app_info("devmgmt")["folder"]), "nfua-devmgr", "hosted app folders by their new names")

# the one-time settings copy (sandbox HOME)
from nfua_common import paths  # noqa: E402
oldcfg = os.path.join(SANDBOX, ".config", "win10compmgmt")
os.makedirs(oldcfg)
with open(os.path.join(oldcfg, "settings.json"), "w") as f:
    json.dump({"theme": "light", "toolbar": False}, f)
m = wire.migrate()
t.eq((m.get("done"), m.get("why")), (True, "copied"), "migrate: the old settings folder is copied", detail=m)
newcfg = paths.config_dir(wire.FILES)
t.eq(newcfg, os.path.join(SANDBOX, ".config", "nfua", "compmgmt"), "settings live in ~/.config/nfua/compmgmt")
t.ok(os.path.isfile(os.path.join(newcfg, "settings.json")) and os.path.isdir(oldcfg), "... a copy: the old one stays")
t.eq(wire.migrate().get("why"), "new exists", "migrate runs once")

# ------------------------------------------------------------------ run.py, read-only commands
def run(*args, env=None):
    return subprocess.run([sys.executable, os.path.join(ROOT, "run.py")] + list(args), capture_output=True,
                          text=True, env=dict(os.environ, **(env or {})), timeout=60)


r = run("--help")
t.ok(r.returncode == 0 and "compmgmt" in r.stdout and "--status" in r.stdout, "--help")
r = run("--list")
t.ok(r.returncode == 0 and "Device Manager" in r.stdout and "opens its own window" in r.stdout
     and "WMI Control" in r.stdout, "--list (text)", detail=r.stdout[-400:])
r = run("--list", "--json")
nodes = json.loads(r.stdout)["nodes"]
t.eq(len(nodes), 18, "--list --json has 18 nodes")
t.eq({n["id"]: n["state"] for n in nodes}["services"], "embed", "--list --json state")
t.eq(run("--list", "--bad").returncode, 2, "--list bad option -> 2")
t.eq(run("--frobnicate").returncode, 2, "unknown option -> 2")
t.eq(run("nosuchsnapin").returncode, 2, "unknown snap-in -> 2")
t.eq(run("a", "b").returncode, 2, "two words -> 2")
r = run("--status")
st = json.loads(r.stdout)
t.ok(r.returncode == 0 and st["running"] is False and st["settings"]["actions_pane"] is True, "--status while not running")
r = run("--get", "theme")
t.ok(r.returncode == 0 and r.stdout.strip() == '"light"', "--get theme reads the migrated settings", detail=r.stdout)
t.eq(run("--get", "nokey").returncode, 1, "--get unknown key -> 1")
r = run("--set", "actions_pane=false")
t.eq(r.returncode, 0, "--set while not running writes the settings file", detail=r.stderr)
t.ok(json.loads(run("--status").stdout)["settings"]["actions_pane"] is False, "... and --status shows it")
run("--set", "actions_pane=true")
t.eq(run("--set", "theme=purple").returncode, 1, "--set bad value -> 1")
t.eq(run("--quit").returncode, 0, "--quit with nothing running -> 0")
sys.exit(t.finish())
