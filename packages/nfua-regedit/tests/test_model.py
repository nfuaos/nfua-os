"""The registry without a window, inside nfua_hidden on the stand-in machine (private xfconfd
with channel copies, private dconf-service, stand-in app CLIs). Never a real setting."""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0") or "/run/user/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", "/run/user/"):
    sys.exit("FAIL not inside nfua_hidden (DISPLAY=%r)" % d)

from nfua_common.testing.check import Checks   # noqa: E402

import guards   # noqa: E402
import registry as R   # noqa: E402
import stores   # noqa: E402
import values as V   # noqa: E402
from values import Val   # noqa: E402
from gi.repository import GLib   # noqa: E402

t = Checks("model")
os.environ["NFUA_REGEDIT_JOURNAL"] = os.path.join(os.environ["W"], "model-journal.jsonl")
reg = R.Registry()
XF = (R.HKCU, "Software", "Xfce")
TT = XF + ("regedit-test", "types")
APPS = (R.HKCU, "Software", "NFUA")
DC = (R.HKCU, "Software", "dconf")
t.ok(reg.readonly is None, "not read-only in the sandbox", reg.readonly)

# ---------------------------------------------------------------- layout
t.ok(reg.keys(()) == [R.HKCU, R.HKLM], "two hives", reg.keys(()))
t.ok(reg.keys((R.HKCU, "Software")) == ["dconf", "NFUA", "Xfce"], "HKCU\\Software", reg.keys((R.HKCU, "Software")))
chans = reg.keys(XF)
t.ok("regedit-test" in chans and "xfwm4" in chans and len(chans) >= 5, "xfconf channels from the private xfconfd", chans)
t.ok(reg.keys(XF + ("regedit-test",)) == ["nested", "scratch", "types"], "test channel keys", reg.keys(XF + ("regedit-test",)))
t.ok(reg.keys(XF + ("regedit-test", "nested")) == ["deeper"], "a property with a value and children is a key")
t.ok("nested" in reg.values(XF + ("regedit-test",)), "... and a value of its parent key")
t.ok(R.parse_path("Computer\\HKCU/software\\Xfce") == (R.HKCU, "software", "Xfce"), "parse_path abbreviations, / and \\")
t.ok(reg.find_path(R.parse_path("hkcu\\software\\xfce\\REGEDIT-TEST\\types"))[0] == TT, "find_path ignores case")
t.ok(reg.find_path(R.parse_path("HKCU\\Software\\Xfce\\nosuch\\x")) == (XF, "nosuch"), "find_path: missing part")

# ---------------------------------------------------------------- types
v = reg.values(TT)
exp = {"a_string": ("REG_SZ", "hello world"), "an_int": ("REG_DWORD", "0xfffffffb (-5)"),
       "a_uint": ("REG_DWORD", "0xee6b2800 (4000000000)"), "a_bool": ("REG_DWORD", "0x00000001 (1)"),
       "a_double": ("REG_SZ (double)", "1.25"), "an_int64": ("REG_QWORD", "0xfffffffde78ee600 (-9000000000)"),
       "a_uint64": ("REG_QWORD", "0xf9ccd8a1c5080000 (18000000000000000000)"),
       "strings": ("REG_MULTI_SZ", "one two words"), "ints": ("REG_MULTI_SZ", "1 2"),
       "mixed": ("REG_MULTI_SZ", "x 3"), "empty_string": ("REG_SZ", "")}
for name, (typ, data) in exp.items():
    got = (v[name].reg_type(), v[name].data_text()) if name in v else None
    t.ok(got == (typ, data), "type and data of %s" % name, got)
t.ok(v["a_uint"].sig == "u" and v["an_int64"].sig == "x" and v["a_uint64"].sig == "t", "GVariant types kept")
t.ok(not v["mixed"].editable() and v["strings"].editable() and v["ints"].editable(), "mixed arrays read-only")
t.ok("boolean" in v["a_bool"].tooltip(), "bool tooltip says boolean")
t.ok(v["mixed"].dialog() == "multi" and v["a_bool"].dialog() == "bool" and v["a_uint64"].dialog() == "qword", "dialog kinds")

# text form round trip of every type
for name, val in v.items():
    back = Val.from_text(val.to_text())
    t.ok(back == val, "text round trip %s (%s)" % (name, val.to_text()))
for js in (True, 3, 2**40, 1.5, "x", ["a"], {"k": [1, "x"]}, [1, "a"]):
    val = Val.of_json(js)
    t.ok(Val.from_text(val.to_text()) == val and val.json_value() == js, "JSON value round trip %r" % (js,))
t.ok(Val.of_json({"a": 1}).reg_type() == "REG_SZ (JSON)" and not Val.of_json({"a": 1}).editable(), "JSON objects read-only")

# parsing what is typed
t.ok(V.parse_int("ffffffff", "i", 16) == -1, "hex of a negative DWORD")
t.ok(V.parse_int("4294967295", "u", 10) == 4294967295, "uint max")
for bad, sig, base in (("4294967296", "u", 10), ("zz", "i", 16), ("-1", "u", 10), ("", "i", 10)):
    try:
        V.parse_int(bad, sig, base)
        t.ok(False, "refuses %r as %s" % (bad, sig))
    except V.Bad:
        t.ok(True, "refuses %r as %s" % (bad, sig))
t.ok(V.multi_from_lines(["1", "", "5"], v["ints"]).to_text() == "av:[<1>, <5>]", "multi lines -> av of ints, empty dropped")
try:
    V.multi_from_lines(["1", "x"], v["ints"])
    t.ok(False, "multi refuses a bad int line")
except V.Bad:
    t.ok(True, "multi refuses a bad int line")

# ---------------------------------------------------------------- changes through the private xfconfd
reg.set_value(TT, "an_int", Val.new("i", 42))
t.ok(reg.xfconf.read_one(("regedit-test", "types"), "an_int") == Val.new("i", 42), "set reaches xfconfd")
reg.set_value(TT, "a_uint", Val.new("u", 7))
t.ok(reg.xfconf.read_one(("regedit-test", "types"), "a_uint").sig == "u", "uint stays uint")
reg.set_value(TT, "strings", V.multi_from_lines(["x", "y z"], v["strings"]))
t.ok(reg.get(TT, "strings").data_text() == "x y z", "multi-string set", reg.get(TT, "strings"))
name = reg.new_value(TT, "New Value", V.default_for("s"))
t.ok(name == "New_Value_1" and reg.get(TT, name) == Val.new("s", ""), "New_Value_1 (xfconf names have no spaces)", name)
reg.rename_value(TT, name, "renamed")
t.ok(reg.get(TT, "renamed") is not None and reg.get(TT, name) is None, "rename value")
try:
    reg.rename_value(TT, "renamed", "has space")
    t.ok(False, "xfconf name with a space refused")
except R.Refused as e:
    t.ok("no spaces" in str(e), "xfconf name with a space refused")
try:
    reg.rename_value(TT, "renamed", "a_string")
    t.ok(False, "rename onto an existing name refused")
except R.Refused as e:
    t.ok("already exists" in str(e), "rename onto an existing name refused")
nm = reg.new_value(TT, "New Value", V.default_for("as"))
t.ok(reg.xfconf.read_one(("regedit-test", "types"), nm).sig == "av", "a new Multi-String is stored as av in xfconf")
reg.delete_value(TT, nm)
t.ok(reg.get(TT, nm) is None, "delete value")
# delete with a system default: xfconf goes back to it
reg.delete_value(TT, "a_string")
t.ok(reg.get(TT, "a_string") == Val.new("s", "the system default"), "reset goes back to the HKLM default",
        reg.get(TT, "a_string"))
# keys
k = reg.new_key(XF + ("regedit-test",))
t.ok(k == XF + ("regedit-test", "New_Key_1") and "New_Key_1" in reg.keys(XF + ("regedit-test",)), "New_Key_1 (pending)")
reg.rename_key(k, "made")
t.ok("made" in reg.keys(XF + ("regedit-test",)) and "New_Key_1" not in reg.keys(XF + ("regedit-test",)), "rename a pending key")
reg.set_value(k[:-1] + ("made",), "v", Val.new("i", 1), "New value")
t.ok(reg.xfconf.read_one(("regedit-test", "made"), "v") is not None and not reg.pending, "a value makes the key real")
reg.rename_key(XF + ("regedit-test", "nested"), "moved")
t.ok(reg.get(XF + ("regedit-test", "moved", "deeper"), "leaf") == Val.new("s", "needle in a haystack")
        and not reg.exists(XF + ("regedit-test", "nested", "deeper")), "rename key moves the subtree")
t.ok(reg.get(XF + ("regedit-test",), "nested") is not None, "... the parent's value of the same name stays")
reg.delete_key(XF + ("regedit-test", "scratch"))
t.ok(not reg.exists(XF + ("regedit-test", "scratch")), "delete key")

# ---------------------------------------------------------------- journal and undo
ents = R.journal_read()
t.ok(len(ents) >= 9 and all(e["done"] for e in ents), "every change journalled and marked done", len(ents))
last = R.journal_last_undoable()
t.ok(last["what"] == "Delete key" and len(last["rows"]) == 2, "last entry = Delete key with 2 values", last["what"])
reg.undo()
t.ok(reg.get(XF + ("regedit-test", "scratch"), "one") == Val.new("i", 1), "undo brings the key back")
reg.undo()   # rename key
t.ok(reg.exists(XF + ("regedit-test", "nested", "deeper")) and not reg.exists(XF + ("regedit-test", "moved")),
        "undo the key rename")
e, ops, changed = reg.undo_plan()
t.ok(e["what"] == "New value" and not changed, "next undo = New value, unchanged since")
before = reg.get(TT, "an_int")
journal_lines = open(R.journal_path()).read().count("\n")
reg.xfconf.set(("regedit-test", "types"), "an_int", Val.new("i", 99))      # changed outside the editor
first = next(x for x in R.journal_read() if x["what"] == "Modify")
_e, _o, changed = reg.undo_plan(first)
t.ok(len(changed) == 1, "undo notices a value changed since", changed)
t.ok(open(R.journal_path()).read().count("\n") == journal_lines, "a store write outside apply() is not journalled")

# ---------------------------------------------------------------- guards (red warning, no hard locks)
for path, name in ((XF + ("xfwm4", "general"), "use_compositing"), (XF + ("displays", "Default", "HDMI-0"), "Active"),
                   (XF + ("xsettings", "Gdk"), "WindowScalingFactor"), (XF + ("xsettings", "Xft"), "DPI"),
                   (XF + ("xfce4-session", "sessions", "Failsafe"), "Count")):
    r = reg.guard_value(path, name)
    t.ok(r is not None and r.level == guards.CRITICAL, "critical (typed): %s\\%s" % (R.path_text(path[3:]), name), r)
    try:
        reg.set_value(path, name, Val.new("b", True))
        t.ok(False, "... set needs the red confirmation")
    except R.NeedsConfirm as e:
        t.ok(e.rule is r and r.tool, "... set needs the red confirmation, with a pointer")
t.ok(reg.xfconf.read_one(("xfwm4", "general"), "use_compositing") == Val.new("b", False), "compositor key untouched")
GEN = XF + ("xfwm4", "general")
e = reg.set_value(GEN, "use_compositing", Val.new("b", True), force_red=True)
t.ok(reg.xfconf.read_one(("xfwm4", "general"), "use_compositing") == Val.new("b", True),
     "confirmed: the user may change the compositor key (sandbox copy)")
t.ok(e["rows"][0]["old"] == "b:false" and e["done"] is not False, "... old value journalled first", e["rows"])
try:
    reg.undo()
    t.ok(False, "undo of a protected change needs the confirmation too")
except R.NeedsConfirm:
    t.ok(True, "undo of a protected change needs the confirmation too")
reg.undo(force_red=True)
t.ok(reg.xfconf.read_one(("xfwm4", "general"), "use_compositing") == Val.new("b", False), "... undo puts it back")
for path, name in ((XF + ("xfwm4", "general"), "vblank_mode"),
                   (XF + ("xfce4-power-manager", "xfce4-power-manager"), "power-button-action"),
                   (XF + ("xfce4-power-manager", "xfce4-power-manager"), "dpms-enabled"),
                   (XF + ("keyboard-layout", "Default", "XkbOptions"), "Group"),
                   (XF + ("xfce4-keyboard-shortcuts", "commands", "custom"), "<Super>r")):
    r = reg.guard_value(path, name)
    t.ok(r is not None and r.level == guards.DANGER, "danger (red, Yes / No): %s\\%s" % (R.path_text(path[3:]), name), r)
r = reg.guard_value(XF + ("xfce4-keyboard-shortcuts", "commands", "custom"), "<Super>r")
t.ok("nfua-keybinder" in r.reason, "shortcuts: the reason names the keyboard shortcut tool")
# Wave B2 X2: no text of one PC in the warnings (refresh rate, cable, scale, its scripts / hotkeys / layouts)
import re as _re
_pc = _re.compile(r"160 Hz|HDMI|200 %|xsessionrc|apply-hotkeys|ctrl-shift-layout|mouse-flat|display-fix|"
                  r"nvidia|Ukrainian|Ctrl\+Alt\+Home|F12|coordinator|Autoruns|Ari" r"al|notes/", _re.I)
_hits = [(g.pattern, m.group(0)) for g in guards.RULES for m in [_pc.search(g.reason + " " + (g.tool or ""))] if m]
t.ok(not _hits, "guard texts name no PC-specific setting, script, hotkey or font", _hits)
r = reg.guard_value(GEN, "theme")
t.ok(r is not None and r.level == guards.WARN, "xfwm4 theme: warn (yellow)")
try:
    reg.set_value(GEN, "theme", Val.new("s", "x"), force_warn=False)
    t.ok(False, "warn rule stops a change without confirmation")
except R.Refused as e:
    t.ok(e.rule.level == guards.WARN and not isinstance(e, R.NeedsConfirm), "warn rule stops a change without confirmation")
for key in (XF + ("displays",), XF + ("xfce4-session",), XF + ("xsettings",)):
    r = reg.guard_key(key)
    t.ok(r is not None and r.level == guards.CRITICAL, "whole key critical: %s" % key[-1], r)
    try:
        reg.delete_key(key)
        t.ok(False, "... delete needs the red confirmation")
    except R.NeedsConfirm:
        t.ok(reg.exists(key), "... delete needs the red confirmation, nothing deleted")
r = reg.guard_value(DC + ("org", "gnome", "desktop", "interface"), "scaling-factor")
t.ok(r is not None and r.level == guards.CRITICAL, "dconf scaling-factor critical")
t.ok(len(guards.RULES) >= 30 and all(r.reason and r.level in (guards.CRITICAL, guards.DANGER, guards.WARN)
                                     for r in guards.RULES), "guard list complete, no hard locks", len(guards.RULES))
t.ok(guards.worst([None, guards.RULES[-1], guards.RULES[0]]) is guards.RULES[0], "worst() picks the most severe")

# ---------------------------------------------------------------- read-only places
for path in ((R.HKLM, "SOFTWARE", "Xfce", "xsettings", "Net"), (R.HKLM, "SOFTWARE"), (R.HKCU, "Software"), ()):
    t.ok(reg.readonly_reason(path) is not None, "read-only: %s" % (R.path_text(path) or "Computer"))
t.ok(reg.get((R.HKLM, "SOFTWARE", "Xfce", "regedit-test", "types"), "a_string") == Val.new("s", "the system default"),
        "HKLM shows the private XDG_CONFIG_DIRS defaults")
t.ok("xsettings" in reg.keys((R.HKLM, "SOFTWARE", "Xfce")), "HKLM has the package defaults")
try:
    reg.set_value((R.HKLM, "SOFTWARE", "Xfce", "xsettings", "Net"), "ThemeName", Val.new("s", "x"))
    t.ok(False, "HKLM write refused")
except R.Refused:
    t.ok(True, "HKLM write refused")

# ---------------------------------------------------------------- dconf (private dconf-service)
dk = reg.keys(DC + ("org",))
t.ok("gnome" in dk and "test" in dk, "dconf tree from the private database", dk)
dv = reg.values(DC + ("org", "test", "regedit"))
t.ok(dv.get("size") is not None and dv["size"].reg_type() == "REG_SZ (GVariant (ii))", "dconf tuple shown as GVariant",
        dv.get("size"))
reg.set_value(DC + ("org", "test", "regedit"), "size", V.gvariant_from_text("(1, 2)", "(ii)"))
t.ok(reg.get(DC + ("org", "test", "regedit"), "size").data_text() == "(1, 2)", "dconf write through dconf-service")
reg.rename_value(DC + ("org", "test", "regedit"), "flag", "flag2")
t.ok(reg.get(DC + ("org", "test", "regedit"), "flag2") == Val.new("b", True), "dconf rename (one Change call)")
reg.delete_key(DC + ("org", "test"))
t.ok(not reg.exists(DC + ("org", "test")), "dconf delete key")
reg.undo()
t.ok(reg.get(DC + ("org", "test", "regedit"), "list") == Val.new("as", ["a", "b"]), "dconf undo")
t.ok(reg.dconf_sys.keys(()) == [], "no system dconf databases in the sandbox")

# ---------------------------------------------------------------- shell apps (stand-in CLIs)
names = reg.keys(APPS)
t.ok(names == ["Test Photo Viewer", "Test Task Manager", "Test Taskbar"], "apps from the private apps.toml", names)
t.ok("Test Broken" in reg.apps.problems, "a failing --status is reported, not shown", reg.apps.problems)
tb = reg.values(APPS + ("Test Taskbar",))
t.ok(tb["height"].reg_type() == "REG_DWORD" and tb["pinned"].reg_type() == "REG_MULTI_SZ"
        and tb["layout"].reg_type() == "REG_SZ (JSON)" and tb["ratio"].reg_type() == "REG_SZ (double)", "app value types")
tm = reg.values(APPS + ("Test Task Manager",))
t.ok(sorted(tm) == ["alwaysOnTop", "textSize"], "top-level settings keys only (no pid / rssKb)", sorted(tm))
reg.set_value(APPS + ("Test Taskbar",), "height", Val.new("i", 50))
calls = open(os.path.join(os.environ["NFUA_REGEDIT_APPS_DIR"], "calls.log")).read()
t.ok('"--set", "height", "50"' in calls, "set goes through the app's --set KEY VALUE")
t.ok(reg.get(APPS + ("Test Taskbar",), "height") == Val.of_json(50), "... and reads back")
reg.set_value(APPS + ("Test Taskbar",), "pinned", V.multi_from_lines(["x", "y"], tb["pinned"]))
t.ok(json.load(open(os.path.join(os.environ["NFUA_REGEDIT_APPS_DIR"], "taskbar.json")))["settings"]["pinned"] == ["x", "y"],
     "a list is sent as JSON and stored by the app")
reg.set_value(APPS + ("Test Photo Viewer",), "loop", Val.new("b", False))
t.ok('"--set", "loop=false"' in open(os.path.join(os.environ["NFUA_REGEDIT_APPS_DIR"], "calls.log")).read(),
        "Photo Viewer gets KEY=VALUE")
try:
    reg.set_value(APPS + ("Test Taskbar",), "height", Val.new("i", 500))
    t.ok(False, "the app's own check refuses 500")
except stores.StoreError as e:
    t.ok("30 to 80" in str(e), "the app's own check refuses 500 (its message shown)", str(e))
t.ok(R.journal_read()[-1]["done"] is False, "a refused set is journalled as failed")
for fn, args in ((reg.delete_value, (APPS + ("Test Taskbar",), "height")),
                 (reg.rename_value, (APPS + ("Test Taskbar",), "height", "h")),
                 (reg.new_value, (APPS + ("Test Taskbar",), "New Value", V.default_for("s"))),
                 (reg.delete_key, (APPS + ("Test Taskbar",),)), (reg.new_key, (APPS + ("Test Taskbar",),))):
    try:
        fn(*args)
        t.ok(False, "apps: %s refused" % fn.__name__)
    except (R.Refused, stores.StoreError):
        t.ok(True, "apps: %s refused" % fn.__name__)
reg.undo()     # the Photo Viewer change
t.ok(reg.get(APPS + ("Test Photo Viewer",), "loop") == Val.of_json(True), "undo of an app change through --set")

# ---------------------------------------------------------------- export / import (exact round trip)
key = XF + ("regedit-test",)
text = reg.export_text(key)
t.ok(text.startswith(R.HEADER) and "[HKEY_CURRENT_USER\\Software\\Xfce\\regedit-test\\types]" in text, "export text")
t.ok('"a_uint64"=t:18000000000000000000' in text and '"mixed"=av:[<\'x\'>, <3>]' in text, "export keeps exact types")
ops, probs = reg.import_plan(text)
t.ok(ops == [] and probs == [], "re-import of an unchanged export = nothing to do", (ops[:2], probs))
reg.delete_key(key + ("types",))
reg.delete_value(key, "nested")
ops, probs = reg.import_plan(text)
t.ok(len(ops) >= 10 and not probs, "after deleting: the import puts values back", len(ops))
reg.import_text(text)
t.ok(reg.import_plan(text) == ([], []), "import restores exactly")
t.ok(reg.export_text(key).split("\n", 2)[2] == text.split("\n", 2)[2], "export after import is identical")
bad = R.HEADER + "\n[HKEY_CURRENT_USER\\Software\\Xfce\\regedit-test\\types]\n\"x\"=q:99999999\nnot a line\n"
_o, probs = reg.import_plan(bad)
t.ok(len(probs) == 2, "import names bad lines", probs)
try:
    reg.import_plan("REGEDIT4\n")
    t.ok(False, "import needs the header")
except V.Bad:
    t.ok(True, "import needs the header")
dele = R.HEADER + "\n[-HKEY_CURRENT_USER\\Software\\Xfce\\regedit-test\\scratch]\n[HKEY_CURRENT_USER\\Software\\Xfce\\regedit-test]\n\"nested\"=-\n"
ops, _p = reg.import_plan(dele)
t.ok(len(ops) == 3 and all(o[2] is None for o in ops), "import [-key] and \"name\"=- delete", ops)
guarded = R.HEADER + "\n[HKEY_CURRENT_USER\\Software\\Xfce\\xfwm4\\general]\n\"use_compositing\"=b:true\n"
try:
    reg.import_text(guarded)
    t.ok(False, "import of a protected key needs the red confirmation")
except R.NeedsConfirm:
    t.ok(reg.xfconf.read_one(("xfwm4", "general"), "use_compositing") == Val.new("b", False),
            "import of a protected key needs the red confirmation, nothing written")
reg.import_text(guarded, force_red=True)
t.ok(reg.xfconf.read_one(("xfwm4", "general"), "use_compositing") == Val.new("b", True), "... confirmed: imported")
reg.undo(force_red=True)
t.ok(reg.xfconf.read_one(("xfwm4", "general"), "use_compositing") == Val.new("b", False), "... and undone")

# ---------------------------------------------------------------- AUD-45 batch rollback & journal integrity
# Establish a known complete undoable entry right before the failure tests
reg.set_value(TT, "a_string", Val.new("s", "before-batch"), "Before batch")
prev_undoable = R.journal_last_undoable()
t.ok(prev_undoable is not None and prev_undoable["what"] == "Before batch", "AUD-45: baseline complete entry exists")

# 1. Mid-batch StoreError rolls back earlier ops in reverse order and marks rolled_back
orig_set_many = reg.xfconf.set_many
call_log = []
def fail_on_third(ops):
    for sub, name, val in ops:
        call_log.append(("apply", name, val.to_text() if val else None))
        if name == "an_int":
            raise stores.StoreError("injected third-op failure")
        orig_set_many([(sub, name, val)])

reg.xfconf.set_many = fail_on_third
try:
    reg.apply([(TT, "a_string", Val.new("s", "step1")),
               (TT, "a_uint", Val.new("u", 123)),
               (TT, "an_int", Val.new("i", 777))], "Batch rollback StoreError")
    t.ok(False, "AUD-45: StoreError on op 3 should propagate")
except stores.StoreError as e:
    t.ok("injected third-op failure" in str(e), "AUD-45: StoreError propagated")
finally:
    reg.xfconf.set_many = orig_set_many

t.ok(reg.xfconf.read_one(("regedit-test", "types"), "a_string") == Val.new("s", "before-batch"),
     "AUD-45: op 1 rolled back after op 3 StoreError")
t.ok(reg.xfconf.read_one(("regedit-test", "types"), "a_uint") == Val.new("u", 7),
     "AUD-45: op 2 rolled back after op 3 StoreError")
rb_orders = [c[1] for c in call_log[3:]]
t.ok(rb_orders == ["a_uint", "a_string"], "AUD-45: rollback executed in reverse order (k-1..1)", rb_orders)
last_e = R.journal_read()[-1]
t.ok(last_e["done"] is False and last_e.get("state") == "rolled_back" and last_e.get("applied") == [],
     "AUD-45: rolled-back batch marked done=False, state='rolled_back', applied=[]", last_e)
t.ok(R.journal_last_undoable()["id"] == prev_undoable["id"],
     "AUD-45: cleanly rolled-back batch does not block undoing prior complete entry")

# 2. Mid-batch unexpected error also triggers reverse rollback
def fail_runtime(ops):
    for sub, name, val in ops:
        if name == "a_uint":
            raise RuntimeError("unexpected boom")
        orig_set_many([(sub, name, val)])

reg.xfconf.set_many = fail_runtime
try:
    reg.apply([(TT, "a_string", Val.new("s", "step1-rt")),
               (TT, "a_uint", Val.new("u", 456))], "Batch rollback RuntimeError")
    t.ok(False, "AUD-45: unexpected error should propagate")
except RuntimeError:
    t.ok(True, "AUD-45: unexpected error propagated")
finally:
    reg.xfconf.set_many = orig_set_many
t.ok(reg.xfconf.read_one(("regedit-test", "types"), "a_string") == Val.new("s", "before-batch"),
     "AUD-45: op 1 rolled back after unexpected RuntimeError")
last_e = R.journal_read()[-1]
t.ok(last_e["done"] is False and last_e.get("state") == "rolled_back" and last_e.get("applied") == [],
     "AUD-45: unexpected-error rollback marked cleanly", last_e)

# 3. Partial failure (rollback also fails) -> marked partial, NEVER silently skipped by Undo
def fail_and_bad_rollback(ops):
    for sub, name, val in ops:
        if name == "an_int":
            raise stores.StoreError("op 3 failed")
        if name == "a_string" and val == Val.new("s", "before-batch"):
            raise stores.StoreError("rollback op 1 failed")
        orig_set_many([(sub, name, val)])

reg.xfconf.set_many = fail_and_bad_rollback
try:
    reg.apply([(TT, "a_string", Val.new("s", "stuck-partial")),
               (TT, "a_uint", Val.new("u", 888)),
               (TT, "an_int", Val.new("i", 999))], "Batch partial failure")
    t.ok(False, "AUD-45: partial failure should propagate")
except stores.StoreError:
    t.ok(True, "AUD-45: partial failure propagated")
finally:
    reg.xfconf.set_many = orig_set_many

t.ok(reg.xfconf.read_one(("regedit-test", "types"), "a_string") == Val.new("s", "stuck-partial"),
     "AUD-45: un-rolled-back op 1 remains")
t.ok(reg.xfconf.read_one(("regedit-test", "types"), "a_uint") == Val.new("u", 7),
     "AUD-45: op 2 still rolled back cleanly even when op 1 rollback failed")
part_e = R.journal_read()[-1]
t.ok(part_e["done"] is False and part_e.get("state") == "partial" and part_e.get("applied") == [0],
     "AUD-45: partial failure marked done=False, state='partial', applied=[0]", part_e)
t.ok(R.journal_last_undoable() is None,
     "AUD-45: journal_last_undoable() stops at partial entry instead of silently skipping to older entry")
try:
    reg.undo()
    t.ok(False, "AUD-45: undo() must refuse rather than silently skipping partial entry")
except R.Refused as e:
    t.ok("#%d" % part_e["id"] in str(e), "AUD-45: undo() reports blocking partial entry", str(e))

# Explicit row-by-row undo of the partial entry only reverts applied row 0, then unblocks prior entry
reg.undo(part_e)
t.ok(reg.xfconf.read_one(("regedit-test", "types"), "a_string") == Val.new("s", "before-batch"),
     "AUD-45: explicit undo of partial entry restores un-rolled-back row")
t.ok(R.journal_last_undoable()["id"] == prev_undoable["id"],
     "AUD-45: after resolving partial entry, prior complete entry is undoable again")

# 4. Unfinished (done=None) entry also blocks journal_last_undoable()
crashed = R.journal_add("Simulated crash", [{"path": R.path_text(TT), "name": "a_string",
                                             "store": reg.canonical(TT, "a_string"),
                                             "old": "s:'x'", "new": "s:'y'"}])
t.ok(R.journal_last_undoable() is None, "AUD-45: unfinished (done=None) entry blocks Undo")
try:
    reg.undo()
    t.ok(False, "AUD-45: undo() refuses when unfinished entry is at tail")
except R.Refused as e:
    t.ok("#%d" % crashed["id"] in str(e), "AUD-45: undo() reports blocking unfinished entry", str(e))
R.journal_mark(crashed["id"], False, "cleaned up", state="rolled_back", applied=[])
reg.undo()  # undo prev_undoable ("Before batch") to keep state clean

# ---------------------------------------------------------------- find
h = reg.find("needle", ())
t.ok(h == ("value", XF + ("regedit-test", "nested", "deeper"), "leaf"), "find data", h)
h2 = reg.find("needle", (), after=(h[1], h[2]))
t.ok(h2 is None or h2[1][:3] != XF or "needle" in reg.get(h2[1], h2[2]).data_text(), "find next goes on", h2)
h = reg.find("deeper", (), look_values=False, look_data=False)
t.ok(h == ("key", XF + ("regedit-test", "nested", "deeper"), None), "find a key name", h)
h = reg.find("a_bool", (), look_keys=False, look_data=False, whole=True)
t.ok(h is not None and h[2] == "a_bool", "find whole value name", h)
t.ok(reg.find("zzzz-not-there", ()) is None, "find nothing -> None")
t.ok(reg.find("needle", (), after=((), None)) is not None, "find from Computer selected starts at the top")

# ---------------------------------------------------------------- the agent session guard
from nfua_common import automation   # noqa: E402
env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
env.update(CLAUDECODE="1", DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/%d/bus" % os.getuid())
code = ("import sys; sys.path.insert(0, %r); import registry as R; print(R.session_guard() or '')" % HERE)
out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout
t.ok(automation.label() in out, "CLAUDECODE + the real bus address = read-only", out)
env["DBUS_SESSION_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]
out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout
t.ok(out.strip() == "", "CLAUDECODE on a private bus = writable (tests)", out)
# any agent marker variable counts, not only CLAUDECODE (audit H-03 / M-110)
env = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
for marker in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    env[marker] = "1"
    env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/%d/bus" % os.getuid()
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout
    t.ok(automation.label() in out, "%s alone + the real bus address = read-only" % marker, out)
    env["DBUS_SESSION_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout
    t.ok(out.strip() == "", "%s on a private bus = writable (tests)" % marker, out)
    env.pop(marker)
env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/%d/bus" % os.getuid()
out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout
t.ok(out.strip() == "", "no agent variable on the real bus = writable (the user's own window; no parent walk)", out)
code_child = ("import os, subprocess, sys; sys.path.insert(0, %r); import wire; "
              "from nfua_common import automation; "
              "e = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}; "
              "sys.stdout.write(subprocess.run([sys.executable, '-c', %r], env=e, capture_output=True, text=True).stdout)" % (HERE, code))
out = subprocess.run([sys.executable, "-c", code_child], env=dict(env, CLAUDE_SESSION="1"), capture_output=True, text=True).stdout
t.ok(out.strip() == "", "a parent with an agent variable does not make the child's own window read-only (own environment only)", out)

# ---------------------------------------------------------------- journal and .reg export permissions (0700 / 0600)
import stat  # noqa: E402
old_journal = os.environ["NFUA_REGEDIT_JOURNAL"]
perm_dir = os.path.join(os.environ["W"], "perm-journal-dir")
os.makedirs(perm_dir, mode=0o755, exist_ok=True)
os.chmod(perm_dir, 0o755)
perm_journal = os.path.join(perm_dir, "changes.jsonl")
os.environ["NFUA_REGEDIT_JOURNAL"] = perm_journal
try:
    R._append({"test": 1}, sync=False)
    t.ok(stat.S_IMODE(os.stat(perm_dir).st_mode) == 0o700, "journal parent dir tightened to 0700",
         oct(stat.S_IMODE(os.stat(perm_dir).st_mode)))
    t.ok(stat.S_IMODE(os.stat(perm_journal).st_mode) == 0o600, "journal file created with 0600",
         oct(stat.S_IMODE(os.stat(perm_journal).st_mode)))
    os.chmod(perm_journal, 0o644)
    R._append({"test": 2}, sync=False)
    t.ok(stat.S_IMODE(os.stat(perm_journal).st_mode) == 0o600, "existing journal file tightened to 0600",
         oct(stat.S_IMODE(os.stat(perm_journal).st_mode)))
    sym_j = os.path.join(perm_dir, "sym-changes.jsonl")
    os.symlink(os.path.join(os.environ["W"], "victim-j"), sym_j)
    os.environ["NFUA_REGEDIT_JOURNAL"] = sym_j
    try:
        R._append({"test": 3}, sync=False)
        t.ok(False, "symlinked journal refused by O_NOFOLLOW")
    except OSError:
        t.ok(True, "symlinked journal refused by O_NOFOLLOW")
finally:
    os.environ["NFUA_REGEDIT_JOURNAL"] = old_journal
perm_reg = os.path.join(os.environ["W"], "perm-export.reg")
R.write_export_file(perm_reg, "NFUA Registry Editor Version 1.0\n")
t.ok(stat.S_IMODE(os.stat(perm_reg).st_mode) == 0o600, ".reg export file created with 0600",
     oct(stat.S_IMODE(os.stat(perm_reg).st_mode)))
os.chmod(perm_reg, 0o644)
R.write_export_file(perm_reg, "NFUA Registry Editor Version 1.0\n")
t.ok(stat.S_IMODE(os.stat(perm_reg).st_mode) == 0o600, "existing .reg export file tightened to 0600",
     oct(stat.S_IMODE(os.stat(perm_reg).st_mode)))
sym_reg = os.path.join(os.environ["W"], "sym-export.reg")
os.symlink(os.path.join(os.environ["W"], "victim-r"), sym_reg)
try:
    R.write_export_file(sym_reg, "NFUA Registry Editor Version 1.0\n")
    t.ok(False, "symlinked .reg export refused by O_NOFOLLOW")
except OSError:
    t.ok(True, "symlinked .reg export refused by O_NOFOLLOW")
sys.exit(t.finish())
