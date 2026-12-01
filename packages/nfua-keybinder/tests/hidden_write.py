#!/usr/bin/python3
"""The writers, inside nfua_hidden only: the private xfconfd on the private bus and the hidden X
server are the only things written. Covers xfconf writes, the journal, undo, the automatic
backup, shell commands under older names, Restore default / Restore all, key -> key remaps
(xkbcomp on the hidden screen, options kept), the sign-in step, --reset-remaps, profiles, the
window's confirm / keep-or-revert flow and the gate."""
import json
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, REPO)
from nfua_keybinder import lib  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("write")
DISPLAY = os.environ.get("DISPLAY", "")
num = DISPLAY.split(":")[-1].split(".")[0]
if not num.isdigit() or int(num) < 100:
    print("FAIL not on a hidden screen (%r): nothing done" % DISPLAY)
    sys.exit(t.finish() or 1)
os.environ.pop("NFUA_KEYBINDER_XKB", None)
os.environ["NFUA_KEYBINDER_XFCONF"] = "query"

from nfua_keybinder import apply, gate, journal, names, plan, readers, store, xkbapply  # noqa: E402


def xq(*a):
    return subprocess.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", *a], capture_output=True, text=True)


def setup():
    xq("-p", "/commands/custom/override", "-n", "-t", "bool", "-s", "true")
    xq("-p", "/xfwm4/custom/override", "-n", "-t", "bool", "-s", "true")
    xq("-p", "/commands/default/<Alt>F2", "-n", "-t", "string", "-s", "default-finder")
    xq("-p", "/commands/default/<Super>r", "-n", "-t", "string", "-s", "default-runner")
    xq("-p", "/commands/custom/<Alt>F2", "-n", "-t", "string", "-s", "own-runner")
    xq("-p", "/commands/custom/<Alt>g", "-n", "-t", "string", "-s", "gamelauncher")
    subprocess.run(["setxkbmap", "-display", DISPLAY, "-layout", "us,ua", "-option", "", "-option", "caps:menu"], check=True)


def plan_apply(spec, red_ok=True):
    r = readers.collect()
    p = plan.make(spec, r)
    return p, apply.run(apply.ops_for_plan(p, r), spec, safety=p["safety"]["level"])


def test_gate():
    ok, why = gate.writes_allowed()
    t.ok(ok, "gate: stand-ins only -> writes allowed here", why)
    env = dict(os.environ, CLAUDECODE="1", DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/%d/bus" % os.getuid())
    t.eq(gate.writes_allowed(env)[0], False, "gate: Claude session + real bus -> refused")
    env = dict(os.environ, CLAUDECODE="1", DISPLAY=":0")
    t.eq(gate.writes_allowed(env, needs_display=True)[0], False, "gate: Claude session + :0 -> refused for the keymap")
    env = dict(os.environ, CLAUDECODE="1", XDG_CONFIG_HOME=os.path.join(os.environ["REAL_HOME"], ".config"))
    t.eq(gate.writes_allowed(env)[0], False, "gate: Claude session + real config -> refused")
    for marker in ("ANTIGRAVITY_AGENT", "AGY_SESSION"):
        t.eq(gate.writes_allowed(dict(os.environ, **{marker: "1"},
                                      XDG_CONFIG_HOME=os.path.join(os.environ["REAL_HOME"], ".config")))[0],
             False, "gate: agent session (%s) + real config -> refused" % marker)
    # the refusal of run() itself: the bus stays the PRIVATE one (so even a gate bug could only
    # reach stand-ins); the real config path alone must make it refuse
    before = xq("-p", "/commands/custom/<Alt>g").stdout
    saved = dict(os.environ)
    try:
        os.environ.update(CLAUDECODE="1", XDG_CONFIG_HOME=os.path.join(os.environ["REAL_HOME"], ".config"))
        try:
            apply.run([{"kind": "xfconf", "path": "/commands/custom/<Alt>g", "type": "string", "after": "x"}], "t")
            t.ok(False, "gate: run refused")
        except PermissionError:
            t.ok(True, "gate: run refused")
    finally:
        os.environ.clear()
        os.environ.update(saved)
    t.eq(xq("-p", "/commands/custom/<Alt>g").stdout, before, "gate: nothing written")


def test_write_undo():
    p, e = plan_apply("Alt+K=program:/usr/bin/true")
    t.eq(store.xf_get("/commands/custom/<Alt>k"), "/usr/bin/true", "program bound through xfconf")
    t.eq(len(journal.entries()), 1, "one journal entry")
    t.ok(e["backup"] and os.path.isfile(e["backup"]), "backup made before the first write", e.get("backup"))
    b = json.load(open(e["backup"]))
    t.ok(b["xfconf"].get("/commands/custom/<Alt>g", {}).get("value") == "gamelauncher" and "/commands/custom/<Alt>k" not in b["xfconf"],
         "backup holds the state BEFORE the write")
    t.eq(b["xkb"]["query"]["options"], ["caps:menu"], "backup holds the keyboard map names")
    t.eq(journal.changed_keys(), ["/commands/custom/<Alt>k"], "changed keys")
    _, e2 = plan_apply("Alt+N=none")
    t.eq(e2["backup"], e["backup"], "one backup per run of the program")
    apply.undo()
    t.eq(store.xf_get("/commands/custom/<Alt>n"), None, "undo removes the new entry")
    apply.undo()
    t.eq(store.xf_get("/commands/custom/<Alt>k"), None, "second undo removes Alt+K")
    t.eq(journal.changed_keys(), [], "nothing changed any more")
    t.eq(journal.last_undoable(), None, "nothing left to undo")


def test_shell_old_name():
    new = "nfua-search"
    al = names.aliases(new)
    name = al[1] if len(al) > 1 else new
    binp = os.path.join(os.environ["HOME"], ".local", "bin")
    os.makedirs(binp, exist_ok=True)
    fake = os.path.join(binp, name)
    with open(fake, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(fake, 0o755)
    p, _ = plan_apply("Super+S=shell:search")
    t.eq(store.xf_get("/commands/custom/<Super>s"), fake, "shell action written with the command that exists now")
    if name != new:
        t.ok(any("older name" in n for n in p["notes"]), "plan says it is the older name", p["notes"])
    try:
        plan_apply("Super+J=shell:voice")
        t.ok(False, "a shell action that is not installed is refused")
    except ValueError:
        t.ok(True, "a shell action that is not installed is refused")


def test_replace_and_default():
    plan_apply("Alt+K=program:/usr/bin/true")
    plan_apply("Alt+K=wm:close_window_key")
    t.eq((store.xf_get("/commands/custom/<Alt>k"), store.xf_get("/xfwm4/custom/<Alt>k")), (None, "close_window_key"),
         "a window action replaces the command on the same keys")
    p, _ = plan_apply("Alt+F2=default")
    t.eq(store.xf_get("/commands/custom/<Alt>F2"), "default-finder", "Restore default puts the default value in")
    plan_apply("Alt+G=default")
    t.eq(store.xf_get("/commands/custom/<Alt>g"), None, "Restore default of an own addition removes it")


def test_restore_all():
    r = readers.collect()
    before = {p: v for p, v in store.xf_all().items() if p.startswith("/commands/custom") or p.startswith("/xfwm4/custom")}
    e = apply.run(apply.ops_restore_all(r), "restore all", safety="red")
    now = store.xf_all()
    t.eq(now.get("/commands/custom/<Super>r"), "default-runner", "Restore all: hidden default back")
    t.eq(now.get("/commands/custom/<Alt>F2"), "default-finder", "Restore all: default value")
    t.eq(now.get("/xfwm4/custom/<Alt>k"), None, "Restore all: own wm entry gone")
    apply.undo(e["id"])
    after = {p: v for p, v in store.xf_all().items() if p.startswith("/commands/custom") or p.startswith("/xfwm4/custom")}
    t.eq(after, before, "one undo brings everything back")


def test_remaps():
    q0 = subprocess.run(["setxkbmap", "-display", DISPLAY, "-query"], capture_output=True, text=True).stdout
    p, e = plan_apply("Scroll Lock=key:Delete")
    t.eq(p["safety"]["level"], "red", "remap plan is red")
    t.eq(store.read_remaps(), {"SCLK": "Delete"}, "remap table written")
    t.eq(xkbapply.remaps_live(DISPLAY), [], "remap in effect on the hidden screen")
    live = xkbapply.live_symbols(DISPLAY)
    t.eq(live.get("CAPS", [None])[0], "Menu", "caps:menu kept on top of the remap")
    q1 = subprocess.run(["setxkbmap", "-display", DISPLAY, "-query"], capture_output=True, text=True).stdout
    t.eq(q1, q0, "the keyboard map names (layouts, options) unchanged")
    t.ok(os.path.isfile(store.autostart_path()) and "--apply-remaps --after-login" in open(store.autostart_path()).read(),
         "sign-in step written")
    r = readers.collect()
    own = [b for b in r.bindings if b.source["id"] == "remaps"]
    t.ok(own and own[0].label == "Scroll Lock gives Delete", "readers show the own remap", [b.label for b in own])
    # lost by a later setxkbmap (a keyboard setup), put back by the sign-in step
    subprocess.run(["setxkbmap", "-display", DISPLAY, "-layout", "us,ua", "-option", "", "-option", "caps:menu"], check=True)
    t.ok(xkbapply.remaps_live(DISPLAY), "a keyboard setup drops the remap")
    rc = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--apply-remaps"], capture_output=True, text=True)
    t.eq(rc.returncode, 0, "--apply-remaps", rc.stderr)
    t.eq(xkbapply.remaps_live(DISPLAY), [], "remap back after --apply-remaps")
    rc = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--reset-remaps"], capture_output=True, text=True)
    t.eq(rc.returncode, 0, "--reset-remaps", rc.stderr)
    t.eq(store.read_remaps(), {}, "reset: table empty")
    t.eq(xkbapply.live_symbols(DISPLAY).get("SCLK", [None])[0], "Scroll_Lock", "reset: Scroll Lock is itself again")
    t.ok(not os.path.exists(store.autostart_path()), "reset: sign-in step removed")
    t.eq(xkbapply.live_symbols(DISPLAY).get("CAPS", [None])[0], "Menu", "reset: options still kept")
    rc = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--undo"], capture_output=True, text=True)
    t.eq((rc.returncode, store.read_remaps()), (0, {"SCLK": "Delete"}), "--undo brings the remap back")
    t.eq(xkbapply.remaps_live(DISPLAY), [], "and loads it")
    p, _ = plan_apply("Scroll Lock=default")
    t.ok(p["own_remap"] and store.read_remaps() == {}, "Restore default of an own remap removes it")


def test_profiles():
    f = os.path.join(os.environ["W"], "profile.json")
    run = [sys.executable, os.path.join(REPO, "run.py")]
    t.eq(subprocess.run(run + ["--export", f], capture_output=True).returncode, 0, "--export")
    before = {p: v for p, v in store.xf_all().items() if p.startswith("/commands/custom") or p.startswith("/xfwm4/custom")}
    plan_apply("Alt+K=program:/usr/bin/false")
    plan_apply("Alt+F2=none")
    rc = subprocess.run(run + ["--import", f], capture_output=True, text=True)
    t.eq(rc.returncode, 0, "--import", rc.stderr)
    after = {p: v for p, v in store.xf_all().items() if p.startswith("/commands/custom") or p.startswith("/xfwm4/custom")}
    t.eq(after, before, "import makes the lists equal to the profile")
    bad = os.path.join(os.environ["W"], "bad.json")
    json.dump({"format": 1, "xfconf": {"/xsettings/x": {"value": "1"}}}, open(bad, "w"))
    rc = subprocess.run(run + ["--import", bad], capture_output=True, text=True)
    t.eq(rc.returncode, 1, "a profile outside the shortcut lists is refused")
    backups = subprocess.run(run + ["--backups"], capture_output=True, text=True).stdout.split()
    t.ok(backups, "--backups lists the backups")
    first = json.load(open(backups[0]))
    rc = subprocess.run(run + ["--restore-backup", backups[0]], capture_output=True, text=True)
    t.eq(rc.returncode, 0, "--restore-backup", rc.stderr)
    now = {p: v for p, v in store.xf_all().items() if p.startswith("/commands/custom") or p.startswith("/xfwm4/custom")}
    t.eq(now, {p: v["value"] for p, v in first["xfconf"].items()}, "restore-backup: lists equal to the first backup")
    out = subprocess.run(run + ["--changes"], capture_output=True, text=True).stdout
    t.ok("restore backup" in out and "undone" in out, "--changes lists the journal")


def test_window():
    from PyQt6.QtWidgets import QApplication
    from nfua_common.qt import widgets
    with widgets.plain_platform_theme():
        app = QApplication.instance() or QApplication([])
    from nfua_keybinder.app import Window
    w = Window(readers.collect())
    w.no_modal = True
    asked, kept = [], []
    w.ask_confirm = lambda title, h: asked.append(h) or answer["confirm"]
    w.ask_keep = lambda s, what: kept.append(s) or answer["keep"]
    w.notify = lambda title, text: asked.append(text)
    answer = {"confirm": True, "keep": True}
    w.show()
    app.processEvents()
    r = w.result
    ok = w.apply_plan(plan.make("Alt+L=program:/usr/bin/true", r))
    t.ok(ok and not asked, "normal change: applied without a question")
    t.eq(store.xf_get("/commands/custom/<Alt>l"), "/usr/bin/true", "window wrote Alt+L")
    t.ok(w.undo_b.isEnabled(), "Undo on after a change")
    answer["keep"] = False
    ok = w.apply_plan(plan.make("Ctrl+Alt+Delete=none", w.result))
    t.ok(not ok and asked and kept == [15], "red change: confirmed, then 15 s keep-or-revert", (asked[-1:], kept))
    t.eq(store.xf_get("/commands/custom/<Primary><Alt>Delete"), None, "not kept -> undone by itself")
    answer["confirm"] = False
    n = len(journal.entries())
    ok = w.apply_restore_all(plan.restore_all(w.result))
    t.ok(not ok and len(journal.entries()) == n, "Restore all: No -> nothing written")
    t.ok("of your own bindings removed" in asked[-1] and "backups" in asked[-1], "Restore all warning: counts + backup name")
    answer.update(confirm=True, keep=True)
    t.ok(w.apply_restore_all(plan.restore_all(w.result)), "Restore all applied when confirmed and kept")
    t.ok(w.on_undo(), "Undo button undoes Restore all")
    t.eq(store.xf_get("/commands/custom/<Alt>l"), "/usr/bin/true", "own binding back after the undo")
    os.environ["NFUA_KEYBINDER_KEEP_S"] = "1"
    t0 = time.monotonic()
    t.eq(w._ask_keep(1, "test"), False, "keep-or-revert: no answer -> revert")
    t.ok(time.monotonic() - t0 < 5, "countdown ends by itself")
    w.hide()


for fn in (test_gate, test_write_undo, test_shell_old_name, test_replace_and_default, test_restore_all,
           test_remaps, test_profiles, test_window):
    setup() if fn is test_gate else None
    t.section(fn)
testing.qt_exit(t)
