#!/usr/bin/python3
"""Model + readers on stand-in files (noscreen)."""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import fixture_env  # noqa: E402

from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

from nfua_keybinder import catalog, cli, combo, gate, keyboard, readers, xkb  # noqa: E402

t = Checks("model")
BASE = fixture_env.make()


def by_combo(r, text, state="active"):
    return [b for b in r.bindings if b.combo == text and (state is None or b.state == state)]


def test_combo():
    t.eq(combo.parse_accel("<Primary><Alt>Delete"), (frozenset({"ctrl", "alt"}), "Delete"), "accel parse")
    t.eq(combo.parse_accel("<Control><Mod4>x"), (frozenset({"ctrl", "super"}), "x"), "accel aliases")
    t.eq(combo.parse_accel("<Weird>x"), None, "unknown modifier -> None")
    t.eq(combo.parse_accel("<Alt>"), None, "no key -> None")
    t.eq(combo.text({"alt", "ctrl"}, "Delete"), "Ctrl+Alt+Delete", "text order")
    t.eq(combo.text({"super"}, "comma"), "Super+,", "punctuation names")
    t.eq(combo.text(set(), "XF86AudioMute"), "Mute", "media name")
    t.eq(combo.text({"ctrl", "shift"}, None, "release"), "Ctrl+Shift (on release)", "chord text")
    t.eq(combo.to_accel({"super", "shift"}, "s"), "<Shift><Super>s", "to accel")
    t.eq(combo.layer_from_text("Ctrl+alt"), frozenset({"ctrl", "alt"}), "layer from text")
    t.raises(ValueError, lambda: combo.layer_from_text("hyperduper"), "bad layer refused")
    t.eq(len(combo.all_layers()), 16, "16 layers")


def test_xkb():
    t.ok(xkb.available(), "libxkbcommon loads")
    s = xkb.parse_env(fixture_env.XKB)
    km = xkb.keymap(s)
    t.eq(km.layout_names[:2], ["English (US)", "Ukrainian"], "two layouts")
    t.eq(km.find("Menu"), ["CAPS"], "caps:menu: Menu sits on Caps Lock")
    t.eq(km.find("Multi_key"), ["COMP"], "compose:menu: Compose on the Menu key")
    t.eq(km.find("s"), ["AC02"], "letter s")
    t.eq(km.find("S"), ["AC02"], "capital S")
    t.eq(km.find("Page_Up"), ["PGUP"], "alias Page_Up = Prior")
    t.eq(km.find("KP_Page_Up"), ["KP9"], "alias KP_Page_Up")
    t.eq(km.char("AC02", 1, 0), "і", "Ukrainian label of S key")
    ch = xkb.option_changes(s)
    t.ok(("caps:menu", "CAPS", 0, 0, "Caps_Lock", "Menu") in ch, "option diff: caps:menu", ch)
    t.ok(any(c[0] == "compose:menu" and c[1] == "COMP" and c[5] == "Multi_key" for c in ch), "option diff: compose:menu")
    plain = xkb.parse_env("layout=us")
    t.eq(xkb.keymap(plain).find("Menu"), ["COMP"], "without options Menu is the Menu key")
    t.eq(xkb.parse_query("rules:      evdev\nmodel:      pc105\nlayout:     us,ua\noptions:    caps:menu\n").option_list,
         ["caps:menu"], "parse setxkbmap -query")
    d = xkb.option_descriptions()
    t.ok("Caps Lock" in d.get("caps:menu", ""), "option text from the rules list", d.get("caps:menu"))
    old = os.environ.pop("NFUA_KEYBINDER_XKB")
    try:
        t.eq(xkb.query_names(display="").origin, "default", "no display, no stand-in -> default")
    finally:
        os.environ["NFUA_KEYBINDER_XKB"] = old


def test_catalog():
    t.eq(catalog.program_and_args("env DISPLAY=:0.0 /usr/bin/python3 /x/nfua-explorer/run.py"), ("nfua-explorer", []),
         "run.py named by folder through wrappers")
    t.eq(catalog.program_and_args("/usr/bin/python3 -I /x/tool.py --a"), ("tool", ["--a"]), "python flags skipped")
    t.eq(catalog.shell_action("/x/nfua-osd volume mute")["id"], "volume-mute", "shell action with args")
    t.eq(catalog.shell_action("/x/nfua-osd volume"), None, "partial args do not match")
    t.eq(catalog.program_label("/usr/games/gamelauncher")[0], "Game Launcher", "desktop name by Exec")
    t.eq(catalog.program_label("notes-app --quick")[0], "Quick Notes --quick", "desktop name + args")
    t.eq(catalog.program_label("xdg-open https://example.org/a%20b")[0], "Open https://example.org/a b", "open URL label")
    t.eq(catalog.program_label("/opt/x/unknown-tool -v")[0], "unknown-tool -v", "unknown program")
    t.eq(catalog.wm_label("workspace_7_key"), "Go to desktop 7", "wm pattern")
    t.eq(catalog.wm_label("tile_left_key"), "Snap left", "wm table")
    # old names come from the library's table only
    old = __import__("nfua_common.legacy", fromlist=["x"]).old("name", "nfua-keys")
    if old:
        t.eq(catalog.program_and_args("/x/%s --status" % old[0])[0], "nfua-keys", "old program name -> NFUA name")


def test_readers():
    r = readers.collect()
    t.eq(r.spec.origin, "environment", "xkb names from the stand-in")
    srcs = {s["id"]: s for s in r.sources}
    t.eq(srcs["xfconf-commands"]["how"], "files", "xfconf read from files")
    t.eq(len(srcs["xfconf-commands"]["files"]), 2, "system + user file")
    b = by_combo(r, "Alt+F2")
    t.eq(len(b), 1, "Alt+F2 once")
    if b:
        b = b[0]
        t.eq((b.kind, b.label, b.keys), ("shell", "Run box", ["FK02"]), "Alt+F2 = Run box on F2")
        t.ok(b.changed and b.default and b.default["label"] == "Application finder", "Alt+F2 changed from default", b.default)
        t.eq(b.action.get("startup_notify"), False, "startup-notify read")
        t.eq(b.expected_by, ["run"], "expected by the run app")
    g = by_combo(r, "Alt+G")[0]
    t.eq((g.kind, g.label, g.keys, g.action.get("desktop")), ("program", "Game Launcher", ["AC05"], "gamelauncher.desktop"), "program binding")
    e = by_combo(r, "Super+E")[0]
    t.eq((e.kind, e.label), ("shell", "File Explorer"), "wrapped command recognised")
    sp = by_combo(r, "Super+Space")[0]
    t.eq((sp.kind, sp.keys), ("disabled", ["SPCE"]), "empty command = disabled")
    m = by_combo(r, "Menu")[0]
    t.eq(m.keys, ["CAPS"], "Menu keysym placed on Caps Lock (caps:menu)")
    mute = by_combo(r, "Mute")[0]
    t.eq((mute.label, mute.keys, mute.expected_by), ("Mute", ["MUTE"], ["osd"]), "media key")
    pu = by_combo(r, "Alt+Page Up")[0]
    t.eq(pu.keys, ["PGUP"], "Page_Up alias placed")
    weird = [b for b in r.bindings if b.accel == "<Weird>x"]
    t.ok(weird and "not understood" in weird[0].note, "unknown accel kept with a note")
    # defaults not in the own list are inactive
    pr = by_combo(r, "Print Screen", state=None)
    t.ok(any(b.state == "inactive" and b.source["id"] == "xfconf-commands" for b in pr), "Print default inactive")
    sr = by_combo(r, "Super+R", state=None)
    t.ok(sr and all(b.state == "inactive" for b in sr), "Super+R default inactive (own list replaces)")
    # window manager
    f10 = by_combo(r, "Alt+F10")[0]
    t.eq((f10.kind, f10.label, f10.changed), ("window", "Full screen", True), "wm changed binding")
    t.eq(f10.default["label"], "Maximize window", "wm default label")
    esc = by_combo(r, "Esc")[0]
    t.ok("while moving" in esc.note, "modal wm key noted")
    kp = by_combo(r, "Super+Num Page Up")[0]
    t.eq(kp.keys, ["KP9"], "keypad alias placed")
    # xkb remaps
    rm = [b for b in r.bindings if b.source["id"] == "xkb"]
    t.eq(sorted(b.keys[0] for b in rm), ["CAPS", "COMP"], "two remaps")
    caps = [b for b in rm if b.keys == ["CAPS"]][0]
    t.eq((caps.kind, caps.combo, caps.label), ("remap", "Caps Lock", "Caps Lock gives Menu"), "caps remap text")
    # watchers
    tap = by_combo(r, "Super (tap)")
    t.ok(tap and tap[0].keys == ["LWIN", "RWIN"] and tap[0].label == "Start menu", "lone Super tap (old file name)", tap)
    ch = [b for b in r.bindings if b.source["id"] == "watcher:layout-switch"]
    t.eq(sorted(k for b in ch for k in b.keys), ["LCTL", "LFSH", "RCTL", "RTSH"], "layout chord on both modifiers")
    t.eq({b.combo for b in ch}, {"Ctrl+Shift (on release)"}, "chord text")
    at = [b for b in r.bindings if b.source["id"] == "watcher:task-switcher"]
    t.ok(at and all(b.state == "inactive" for b in at), "hidden autostart -> inactive watcher")
    t.ok(not [b for b in r.bindings if b.source["id"] == "watcher:print-watch"], "no autostart -> not listed")
    # Ctrl+Alt+Delete from xfconf and the raw watcher: same action, no conflict
    cad = by_combo(r, "Ctrl+Alt+Delete")
    t.eq(len(cad), 2, "Ctrl+Alt+Delete from two sources")
    t.ok(not any(c["key"] == "DELE" for c in r.conflicts), "same action twice is no conflict")
    # missing expected key
    miss = [b for b in r.bindings if b.state == "missing"]
    t.eq([(b.combo, b.expected_by) for b in miss], [("Volume Up", ["osd"])], "missing expected key")
    # place: every active binding has a key
    t.ok(all(b.keys for b in r.bindings), "every binding placed")
    off = [b for b in r.active() if b.keys[0].startswith("sym:") and "not understood" not in b.note]
    t.eq(off, [], "no active binding off the keymap (apart from text not understood)")


def test_conflict_and_override():
    r = readers.collect()
    # add a watcher on Super+E -> conflict with the xfconf binding
    from nfua_keybinder.model import Binding
    extra = Binding("x", {"super"}, "e", "program", "Other", {"id": "t", "label": "t"}, "", {"type": "command", "value": "other"})
    bs = readers.place(r.bindings + [extra], r.keymap, keyboard.all_keys())
    c = readers.conflicts(bs)
    t.ok(any(x["key"] == "AD03" and x["layer"] == "Super" for x in c), "conflict found", c)
    vals = readers.file_channel()[0]
    vals["/commands/custom/override"] = "false"
    bs = readers.xfconf_bindings(vals)
    live = [b for b in bs if b.state == "active" and b.source["id"] == "xfconf-commands"]
    t.ok(live and all(":default:" in b.id for b in live), "override false -> defaults live")
    t.ok(any(b.state == "inactive" and ":custom:" in b.id for b in bs), "own list inactive then")


def test_query_parse():
    out = ("/commands/custom/<Alt>s        /usr/games/gamelauncher\n/commands/custom/<Super>space\n"
           "/commands/custom/override      true\n/xfwm4/custom/<Alt>F4          close_window_key\n")
    v = readers.parse_query_output(out)
    t.eq(v["/commands/custom/<Super>space"], "", "empty value line")
    t.eq(v["/commands/custom/<Alt>s"], "/usr/games/gamelauncher", "value")
    bs = readers.xfconf_bindings(v)
    t.eq(sorted(b.combo for b in bs), ["Alt+F4", "Alt+S", "Super+Space"], "bindings from query output")


def test_cli():
    env = dict(os.environ)
    run = os.path.join(fixture_env.REPO, "run.py")
    p = subprocess.run([sys.executable, run, "--list", "--json"], capture_output=True, text=True, env=env, timeout=60)
    t.eq(p.returncode, 0, "--list --json exit 0", p.stderr[-300:])
    d = json.loads(p.stdout)
    t.ok({"app", "version", "xkb", "sources", "counts", "bindings", "conflicts"} <= set(d), "json keys")
    t.ok(all({"combo", "keys", "kind", "label", "source", "where", "state"} <= set(b) for b in d["bindings"]), "binding fields")
    t.eq(d["counts"]["bindings"], len(d["bindings"]), "count matches")
    p = subprocess.run([sys.executable, run, "--list", "--layer", "alt"], capture_output=True, text=True, env=env, timeout=60)
    t.ok(p.returncode == 0 and "Game Launcher" in p.stdout and "Super+" not in p.stdout, "--list --layer alt", p.stdout[-300:])
    p = subprocess.run([sys.executable, run, "--list", "--json", "--key", "CAPS"], capture_output=True, text=True, env=env, timeout=60)
    d = json.loads(p.stdout)
    t.ok(d["bindings"] and all("CAPS" in b["keys"] for b in d["bindings"]), "--key CAPS")
    p = subprocess.run([sys.executable, run, "--list", "--layer", "bogus"], capture_output=True, text=True, env=env, timeout=60)
    t.eq(p.returncode, 2, "bad layer -> exit 2")
    p = subprocess.run([sys.executable, run, "--plan", "Alt+K=program:gamelauncher"], capture_output=True, text=True, env=env, timeout=60)
    t.ok(p.returncode == 0 and "nothing changed" in p.stdout and '"changed": false' in p.stdout, "--plan is a dry run", p.stdout[-200:])
    p = subprocess.run([sys.executable, run, "--plan-restore-all"], capture_output=True, text=True, env=env, timeout=60)
    t.ok(p.returncode == 0 and '"back_to_default"' in p.stdout and "nothing changed" in p.stdout, "--plan-restore-all")
    p = subprocess.run([sys.executable, run, "--plan", "Alt+K=steam"], capture_output=True, text=True, env=env, timeout=60)
    t.eq(p.returncode, 2, "--plan with a bad action -> 2")
    p = subprocess.run([sys.executable, run, "--nope"], capture_output=True, text=True, env=env, timeout=60)
    t.eq(p.returncode, 2, "unknown option -> 2")
    env2 = dict(env, CLAUDECODE="1")
    p = subprocess.run([sys.executable, run, "--status"], capture_output=True, text=True, env=env2, timeout=60)
    t.eq(json.loads(p.stdout)["writes_allowed"], False, "--status: Claude session cannot write")


def test_gate():
    t.eq(gate.writes_allowed({"PATH": "/bin"})[0], True, "no CLAUDE* -> writes allowed")
    t.eq(gate.writes_allowed({"CLAUDECODE": "1"})[0], False, "CLAUDECODE -> refused")
    t.eq(gate.writes_allowed({"CLAUDE_AGENT_X": ""})[0], False, "any CLAUDE* (even empty) -> refused")
    t.eq(gate.writes_allowed({"ANTIGRAVITY_AGENT": "1"})[0], False, "ANTIGRAVITY_AGENT -> refused")
    t.eq(gate.writes_allowed({"AGY_SESSION": "1"})[0], False, "AGY_SESSION -> refused")


def test_plan():
    from nfua_keybinder import plan
    r = readers.collect()
    t.eq(plan.parse_combo("Ctrl+Alt+Delete"), (frozenset({"ctrl", "alt"}), "Delete"), "plan combo")
    t.eq(plan.parse_combo("Ctrl++"), (frozenset({"ctrl"}), "plus"), "plus key")
    t.eq(plan.parse_combo("alt+,"), (frozenset({"alt"}), "comma"), "comma key")
    t.eq(plan.parse_combo("<Super>F4"), (frozenset({"super"}), "F4"), "accel form")
    t.eq(plan.parse_combo("super+f4"), (frozenset({"super"}), "F4"), "f4 -> F4")
    d = plan.make("Alt+G=shell:search", r)
    t.eq([x["label"] for x in d["replaces"]], ["Game Launcher"], "plan: what it replaces")
    t.eq(d["writes"][0]["where"], "xfce4-keyboard-shortcuts /commands/custom/<Alt>g", "plan: where it writes")
    t.eq((d["safety"]["level"], d["changed"]), ("normal", False), "plan: normal, nothing changed")
    d = plan.make("Ctrl+Alt+Delete=none", r)
    t.eq(d["safety"]["level"], "red", "plan: Ctrl+Alt+Delete is red")
    t.ok(any("Key watcher" in n for n in d["notes"]), "plan: the raw watcher noted", d["notes"])
    d = plan.make("Scroll Lock=key:Delete", r)
    t.eq((d["action"]["type"], d["safety"]["keep_or_revert_s"]), ("remap", 15), "plan: remap = keep-or-revert")
    t.ok("caps:menu" in d["writes"][0]["where"], "plan: remap keeps the XKB options")
    d = plan.make("Super+Left=wm:tile_right_key", r)
    t.eq(d["writes"][0]["value"], "tile_right_key", "plan: wm action")
    t.raises(ValueError, lambda: plan.make("Alt+G", r), "plan without =")
    t.raises(ValueError, lambda: plan.make("Alt+G=shell:nope", r), "unknown shell action")
    t.raises(ValueError, lambda: plan.make("Alt+G=key:Delete", r), "remap with modifiers refused")
    t.raises(ValueError, lambda: plan.make("Hyper2+G=none", r), "bad modifier")
    d = plan.make("Alt+G=program:/usr/games/gamelauncher", r)
    t.eq(d["conflict"], [], "plan: the same action is no conflict")
    t.eq(plan.make("Alt+G=none", r)["conflict"][0]["label"], "Game Launcher", "plan: conflict names what is there")
    t.ok(plan.make("q=none", r)["game_warning"], "plan: plain letter -> game warning")
    t.eq(plan.make("Alt+q=none", r)["game_warning"], None, "plan: with a modifier no game warning")
    ra = plan.restore_all(r)
    back = {x["combo"]: x["default"] for x in ra["back_to_default"]}
    t.eq(back.get("Alt+F2"), "Application finder", "restore all: Alt+F2 back to default")
    t.eq(back.get("Alt+F10"), "Maximize window", "restore all: wm key back to default")
    t.ok(any(x["combo"] == "Alt+G" for x in ra["removed"]), "restore all: own addition removed")
    t.ok(any(x["combo"] == "Super+R" for x in ra["defaults_back"]), "restore all: hidden default comes back")
    t.ok(not any("watcher" in x["where"] or "XKB" in x["where"] for k in ("back_to_default", "removed", "defaults_back") for x in ra[k]),
         "restore all: watchers and remaps not touched")
    t.eq((ra["safety"]["level"], ra["changed"]), ("red", False), "restore all: red, dry run")
    os.environ["CLAUDECODE"] = "1"
    try:
        t.eq(plan.make("Alt+G=none", r)["would_write_here"], False, "plan: gate says no in a Claude session")
    finally:
        del os.environ["CLAUDECODE"]


def test_journal_profiles():
    import json as _j
    from nfua_keybinder import apply, journal, store
    t.ok(journal.path().startswith(BASE), "journal lives in the stand-in config folder", journal.path())
    t.eq(journal.entries(), [], "empty journal")
    e1 = journal.add({"what": "a", "ops": [{"kind": "xfconf", "path": "/commands/custom/<Alt>k", "before": None, "after": "x"}]})
    e2 = journal.add({"what": "b", "ops": [{"kind": "xfconf", "path": "/commands/custom/<Alt>k", "before": "x", "after": "y"},
                                            {"kind": "xfconf", "path": "/commands/custom/override", "before": "false", "after": "true"}]})
    t.eq((e1["id"], e2["id"]), (1, 2), "journal ids")
    t.eq(journal.changed_keys(), ["/commands/custom/<Alt>k"], "changed keys: net, switches left out")
    journal.add({"what": "undo: b", "ops": [], "undo_of": 2})
    t.eq(journal.last_undoable()["id"], 1, "undone entry skipped")
    journal.add({"what": "undo: a", "ops": [], "undo_of": 1})
    t.eq(journal.changed_keys(), [], "all undone -> nothing changed")
    with open(journal.path(), "a") as f:
        f.write("not json\n")
    t.eq(len(journal.entries()), 4, "a broken line is skipped")
    good = os.path.join(BASE, "p.json")
    _j.dump({"format": 1, "xfconf": {"/commands/custom/<Alt>k": {"type": "string", "value": "x"}}}, open(good, "w"))
    t.ok(apply.read_profile(good), "profile read")
    for bad, why in (({"format": 2, "xfconf": {}}, "format"), ({"format": 1, "xfconf": {"/xsettings/a": {"value": "1"}}}, "outside"),
                     ({"format": 1, "xfconf": {"/commands/custom/<Alt>k": {"value": 3}}}, "value type")):
        f = os.path.join(BASE, "bad.json")
        _j.dump(bad, open(f, "w"))
        t.raises(ValueError, lambda: apply.read_profile(f), "bad profile refused: " + why)
    txt = store.symbols_text({"SCLK": "Delete", "CAPS": "Control_L"})
    t.ok('key <SCLK> { type= "ONE_LEVEL", symbols[Group1]= [ Delete ] };' in txt and "modifier_map Control { <CAPS> };" in txt,
         "symbols file text")
    from nfua_keybinder import xkbapply
    d = 'xkb_keymap {\n\txkb_symbols   { include "pc+us+ua:2+inet(evdev)"\t};\n};'
    t.ok('include "pc+us+ua:2+inet(evdev)+nfua-keybinder(remaps):1+nfua-keybinder(remaps):2"' in xkbapply.with_remaps(d, 2),
         "remaps added on top of every group")
    t.raises(store.WriteError, lambda: xkbapply.with_remaps("nothing", 1), "odd description refused")
    from nfua_keybinder import names
    os.makedirs(os.path.join(BASE, "bin"), exist_ok=True)
    old = names.aliases("nfua-search")
    exe = os.path.join(BASE, "bin", old[-1])
    open(exe, "w").write("#!/bin/sh\n")
    os.chmod(exe, 0o755)
    # The lookup searches PATH and ~/.local/bin, new name first. Look only in the stand-in bin (and a
    # stand-in HOME without .local/bin): on a machine where the program already has its NFUA name
    # (~/.local/bin/nfua-search since the rename) that name rightly wins over the stand-in's old one.
    saved = {k: os.environ.get(k) for k in ("PATH", "HOME")}
    os.environ["PATH"] = os.path.join(BASE, "bin")
    os.environ["HOME"] = BASE
    try:
        path, how = names.command("nfua-search")
        t.eq(path, exe, "shell command found under the name it has now", how)
        new = os.path.join(BASE, "bin", "nfua-search")
        open(new, "w").write("#!/bin/sh\n")
        os.chmod(new, 0o755)
        path, how = names.command("nfua-search")
        t.eq(path, new, "the NFUA name wins once it exists", how)
        os.remove(new)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    os.environ["PATH"] = os.path.join(BASE, "bin") + os.pathsep + os.environ["PATH"]
    cmd, how = apply.shell_command("volume-up")
    t.ok(cmd is None or cmd.endswith("volume up"), "shell command with its arguments", cmd)
    # Game Mode: the Win+G key toggles it; the bare command opens its window (a separate action)
    gm_old = names.aliases("nfua-gamemode")[-1]
    t.eq(catalog.shell_action("/home/jdoe/.local/bin/%s --toggle" % gm_old)["id"], "game-mode",
         "Game Mode toggle recognised under its older name")
    t.eq(catalog.shell_action("/x/nfua-gamemode --toggle")["id"], "game-mode", "Game Mode toggle under its NFUA name")
    t.eq(catalog.shell_action("/x/nfua-gamemode")["id"], "game-mode-window", "bare Game Mode command = its window")
    gexe = os.path.join(BASE, "bin", gm_old)
    open(gexe, "w").write("#!/bin/sh\n")
    os.chmod(gexe, 0o755)
    cmd, how = apply.shell_command("game-mode")
    t.ok(cmd is not None and cmd.endswith(" --toggle"), "game-mode writes the toggle", (cmd, how))
    cmd, how = apply.shell_command("game-mode-window")
    t.ok(cmd is not None and "--toggle" not in cmd, "game-mode-window writes no arguments", (cmd, how))



def _overlay_command(found):
    """names.command answers for nfua-overlay as if it were (not) installed; the real system never decides."""
    from nfua_keybinder import names
    real = names.command
    names.command = lambda new: (("/x/nfua-overlay", "stand-in") if found else (None, "not installed")) \
        if new == "nfua-overlay" else real(new)
    return real


def test_planned_watcher():
    from nfua_keybinder import names, plan
    real = _overlay_command(False)
    try:
        r = readers.collect()
        ov = [b for b in r.bindings if b.source["id"] == "watcher:overlay"]
        want = {"Shift+Alt+Z": ["AB01"], "Alt+F10": ["FK10"], "Shift+Alt+F10": ["FK10"], "Alt+F9": ["FK09"],
                "Alt+F8": ["FK08"], "Alt+F12": ["FK12"], "Alt+F11": ["FK11"]}
        t.eq({b.combo: b.keys for b in ov}, want, "overlay: 7 keys placed")
        t.ok(ov and all(b.state == "planned" for b in ov), "not installed -> planned", [b.state for b in ov])
        t.ok(all("not installed yet" in b.where and "planned" in b.note for b in ov), "planned where + note")
        t.eq(r.as_dict()["counts"]["by_state"].get("planned"), 7, "planned counted in the JSON")
        t.ok(not any(b.state == "planned" for b in r.active()), "planned is not active")
        # the fixture's Alt+F10 (window: Full screen) clashes with the planned save-replay key
        c = [x for x in r.conflicts if x["key"] == "FK10" and x["layer"] == "Alt"]
        t.ok(c and c[0]["planned"], "clash with a planned key listed, marked planned", r.conflicts)
        t.ok(all(not x["planned"] for x in r.conflicts if x is not (c[0] if c else None)), "other conflicts not planned")
        d = plan.make("Alt+F8=shell:presets-wheel", r)
        t.ok(any("reserved by NFUA Overlay" in n for n in d["notes"]), "plan: the planned key noted", d["notes"])
        t.ok(d["conflict"] and d["conflict"][0]["planned"], "plan conflict marked planned", d["conflict"])
        import io
        buf = io.StringIO()
        cli.list_text(r, ov, buf)
        t.ok(buf.getvalue().count("\n~ ") == 7 and "(planned)" in buf.getvalue(), "list text: ~ flag + planned conflict",
             buf.getvalue()[-400:])
        # installed but not started at sign-in: not listed (like every watcher without autostart)
        _overlay_command(True)
        r = readers.collect()
        t.eq([b for b in r.bindings if b.source["id"] == "watcher:overlay"], [], "installed, no autostart -> not listed")
        # with its autostart entry: active, the clash becomes a real conflict
        fixture_env.autostart(os.path.join(BASE, "config", "autostart"), "nfua-overlay")
        r = readers.collect()
        ov = [b for b in r.bindings if b.source["id"] == "watcher:overlay"]
        t.ok(len(ov) == 7 and all(b.state == "active" for b in ov), "autostart -> active", [b.state for b in ov])
        c = [x for x in r.conflicts if x["key"] == "FK10" and x["layer"] == "Alt"]
        t.ok(c and not c[0]["planned"], "installed: a normal conflict")
    finally:
        names.command = real
        try:
            os.remove(os.path.join(BASE, "config", "autostart", "nfua-overlay.desktop"))
        except OSError:
            pass


def test_presets_wheel():
    from nfua_keybinder import apply
    a = catalog.action_by_id("presets-wheel")
    t.eq((a["program"], a["args"], a["label"]), ("nfua-presets", ["--wheel"], "Performance presets wheel"), "catalog entry")
    t.eq(catalog.shell_action("/home/jdoe/.local/bin/nfua-presets --wheel")["id"], "presets-wheel", "command recognised")
    t.eq(catalog.shell_action("/x/nfua-presets"), None, "bare nfua-presets is not the wheel")
    ids = [x["id"] for x in catalog.data("actions.json")["actions"]]
    t.eq(ids.index("presets-wheel"), ids.index("game-mode-window") + 1, "listed with the gaming actions")
    os.makedirs(os.path.join(BASE, "bin"), exist_ok=True)
    exe = os.path.join(BASE, "bin", "nfua-presets")
    open(exe, "w").write("#!/bin/sh\n")
    os.chmod(exe, 0o755)
    os.environ["PATH"] = os.path.join(BASE, "bin") + os.pathsep + os.environ["PATH"]
    cmd, how = apply.shell_command("presets-wheel")
    t.eq(cmd, exe + " --wheel", "writes the found command + --wheel", how)
    from nfua_common import apps
    if hasattr(apps, "run_args"):
        import shlex
        t.eq(cmd, shlex.join(apps.run_args("nfua-presets", "--wheel")), "same command as the library's run_args")
    from nfua_keybinder import plan
    d = plan.make("Super+F9=shell:presets-wheel", readers.collect())
    t.eq(d["writes"][0]["value"], exe + " --wheel", "plan writes the wheel command")



def test_project_switcher():
    from nfua_keybinder import apply, names
    a = catalog.action_by_id("project-switcher")
    t.eq((a["program"], a["args"], a["label"]), ("nfua-settings", ["--project"], "Project / display switcher"), "catalog entry")
    old = names.aliases("nfua-settings")[-1]
    t.eq(catalog.shell_action("/home/jdoe/.local/bin/%s --project" % old)["id"], "project-switcher",
         "Win+P command under the older name = project switcher")
    t.eq(catalog.shell_action("/x/nfua-settings --project")["id"], "project-switcher", "under its NFUA name")
    t.eq(catalog.shell_action("/x/nfua-settings")["id"], "settings", "bare command stays Settings")
    # the live binding as the coordinator set it: <Super>p -> ~/.local/bin/<older name> --project
    vals = readers.file_channel()[0]
    vals["/commands/custom/<Super>p"] = "/home/jdoe/.local/bin/%s --project" % old
    sp = [b for b in readers.xfconf_bindings(vals) if b.state == "active" and b.combo == "Super+P"]
    t.ok(len(sp) == 1 and (sp[0].kind, sp[0].label, sp[0].action.get("shell")) ==
         ("shell", "Project / display switcher", "project-switcher"), "Super+P shown as the action",
         [(b.kind, b.label, b.action) for b in sp])
    os.makedirs(os.path.join(BASE, "bin"), exist_ok=True)
    exe = os.path.join(BASE, "bin", old)
    open(exe, "w").write("#!/bin/sh\n")
    os.chmod(exe, 0o755)
    os.environ["PATH"] = os.path.join(BASE, "bin") + os.pathsep + os.environ["PATH"]
    cmd, how = apply.shell_command("project-switcher")
    t.ok(cmd is not None and cmd.endswith(" --project"), "writes the found command + --project", (cmd, how))
    from nfua_common import apps
    if hasattr(apps, "run_args"):
        import shlex
        t.eq(cmd, shlex.join(apps.run_args("nfua-settings", "--project")), "same command as the library's run_args")



def test_game_library():
    from nfua_keybinder import apply
    a = catalog.action_by_id("game-library")
    t.eq((a["program"], a.get("args", []), a["label"]), ("nfua-games", [], "Open Game Library"), "catalog entry")
    ids = [x["id"] for x in catalog.data("actions.json")["actions"]]
    t.eq(ids.index("game-library"), ids.index("presets-wheel") + 1, "listed with the gaming actions")
    t.eq(catalog.shell_action("/home/jdoe/.local/bin/nfua-games")["id"], "game-library", "command recognised")
    # no default key: no stand-in or shipped default binds it
    r = readers.collect()
    t.eq([b.combo for b in r.bindings if b.action.get("shell") == "game-library"], [], "no key bound by default")
    os.makedirs(os.path.join(BASE, "bin"), exist_ok=True)
    exe = os.path.join(BASE, "bin", "nfua-games")
    open(exe, "w").write("#!/bin/sh\n")
    os.chmod(exe, 0o755)
    os.environ["PATH"] = os.path.join(BASE, "bin") + os.pathsep + os.environ["PATH"]
    cmd, how = apply.shell_command("game-library")
    t.eq(cmd, exe, "writes the found command, no arguments", how)
    from nfua_common import apps
    if hasattr(apps, "run_args"):
        import shlex
        t.eq(cmd, shlex.join(apps.run_args("nfua-games")), "same command as the library's run_args")


def test_apply_rollback():
    from nfua_keybinder import apply, gate, journal, store, xkbapply
    fake_xf = {"/commands/custom/<Alt>a": "old-a", "/commands/custom/<Alt>b": "old-b"}
    saved_env = (
        gate.writes_allowed, store.xf_get, store.xf_set, store.xf_remove, store.xf_all,
        store.write_remaps, xkbapply.apply, apply._backup_made,
    )
    gate.writes_allowed = lambda *a, **k: (True, "")
    store.xf_all = lambda: dict(fake_xf)
    store.xf_get = lambda p: fake_xf.get(p)
    fail_on_set = set()

    def fake_set(p, v, typ=None):
        if (p, v) in fail_on_set:
            raise store.WriteError("injected set failure on %s=%s" % (p, v))
        fake_xf[p] = v

    def fake_remove(p):
        if (p, None) in fail_on_set:
            raise store.WriteError("injected remove failure on %s" % p)
        fake_xf.pop(p, None)

    store.xf_set = fake_set
    store.xf_remove = fake_remove
    orig_write_remaps = store.write_remaps

    try:
        # 1. _do(remaps): if xkbapply.apply() fails after write_remaps(after), before is restored immediately
        store.write_remaps({"CAPS": "Escape"})
        t.eq(store.read_remaps(), {"CAPS": "Escape"}, "AUD-46: initial remaps seeded")
        xkbapply.apply = lambda **k: (_ for _ in ()).throw(store.WriteError("xkbcomp failed"))
        try:
            apply.run([{"kind": "remaps", "after": {"SCLK": "Delete"}}], "bad remap", backup=False)
            t.ok(False, "AUD-46: xkbapply failure should raise")
        except store.WriteError as e:
            t.ok("xkbcomp failed" in str(e), "AUD-46: xkbapply failure raised", str(e))
        t.eq(store.read_remaps(), {"CAPS": "Escape"},
             "AUD-46: remaps restored to 'before' immediately after xkbapply failure")

        # 1b. If restoring remaps ALSO fails, combined error names remaps (never swallowed)
        def bad_write_remaps(rem):
            if rem == {"CAPS": "Escape"}:
                raise OSError("disk read-only")
            return orig_write_remaps(rem)
        store.write_remaps = bad_write_remaps
        try:
            apply._do({"kind": "remaps", "after": {"SCLK": "Delete"}})
            t.ok(False, "AUD-46: combined restore error should raise")
        except store.WriteError as e:
            msg = str(e)
            t.ok("xkbcomp failed" in msg and "remaps" in msg and "disk read-only" in msg,
                 "AUD-46: remap restore failure raises combined error naming remaps", msg)
        finally:
            store.write_remaps = orig_write_remaps
            orig_write_remaps({})

        # 2. run(): never swallow rollback errors; raise combined error naming what remained changed
        fail_on_set.clear()
        fail_on_set.add(("/commands/custom/<Alt>b", "new-b"))   # op 2 fails
        fail_on_set.add(("/commands/custom/<Alt>a", "old-a"))   # rollback of op 1 fails!
        try:
            apply.run([
                {"kind": "xfconf", "path": "/commands/custom/<Alt>a", "type": "string", "after": "new-a"},
                {"kind": "xfconf", "path": "/commands/custom/<Alt>b", "type": "string", "after": "new-b"},
            ], "rollback failure test", backup=False)
            t.ok(False, "AUD-46: rollback failure in run() should raise")
        except store.WriteError as e:
            msg = str(e)
            t.ok("injected set failure" in msg and "/commands/custom/<Alt>a" in msg and "rollback failed" in msg,
                 "AUD-46: run() raises combined error naming what remained changed", msg)
        t.eq(fake_xf["/commands/custom/<Alt>a"], "new-a", "AUD-46: un-rolled-back op stayed changed")

        # 3. undo(): partial failure journals partial undo cleanly without marking original undone
        fail_on_set.clear()
        fake_xf["/commands/custom/<Alt>a"] = "old-a"
        fake_xf["/commands/custom/<Alt>b"] = "old-b"
        e_good = apply.run([
            {"kind": "xfconf", "path": "/commands/custom/<Alt>a", "type": "string", "after": "v1"},
            {"kind": "xfconf", "path": "/commands/custom/<Alt>b", "type": "string", "after": "v2"},
        ], "two xfconf edits", backup=False)
        # During undo(e_good["id"]), ops run in reverse: <Alt>b -> old-b (succeeds), then <Alt>a -> old-a (fails)
        fail_on_set.add(("/commands/custom/<Alt>a", "old-a"))
        try:
            apply.undo(e_good["id"])
            t.ok(False, "AUD-46: partial undo failure should raise")
        except store.WriteError as e:
            t.ok("injected set failure" in str(e), "AUD-46: partial undo raised error")
        es = journal.entries()
        last = es[-1]
        t.ok(last.get("partial_undo_of") == e_good["id"] and not last.get("undo_of"),
             "AUD-46: partial undo journalled with partial_undo_of (not undo_of)", last)
        t.eq([op["path"] for op in last["ops"]], ["/commands/custom/<Alt>b"],
             "AUD-46: partial undo journal records only the op that actually ran")
        t.ok(e_good["id"] not in journal.undone_ids(es),
             "AUD-46: original entry is NOT marked completely undone after partial undo")
        t.eq(journal.changed_keys(), ["/commands/custom/<Alt>a"],
             "AUD-46: changed_keys() accurately keeps only the un-undone key")
        t.eq(journal.last_undoable()["id"], e_good["id"],
             "AUD-46: last_undoable() still points to original entry, not the partial undo")

        # 3b. Completing undo after a partial_undo_of must filter out the partial_undo_of too
        fail_on_set.clear()
        apply.undo(e_good["id"])
        es2 = journal.entries()
        t.ok(e_good["id"] in journal.undone_ids(es2), "AUD-46: completed undo marks original entry undone")
        t.ok(not any(x.get("partial_undo_of") == e_good["id"] for x in journal.effective(es2)),
             "AUD-46: effective() excludes partial_undo_of once target entry is undone")
        t.eq(journal.changed_keys(), [],
             "AUD-46: changed_keys() has no stale keys after partial_undo_of + undo_of")
    finally:
        fail_on_set.clear()
        (gate.writes_allowed, store.xf_get, store.xf_set, store.xf_remove, store.xf_all,
         store.write_remaps, xkbapply.apply, apply._backup_made) = saved_env


def test_geometry():
    keys = keyboard.board()
    names = [k.name for k in keys]
    t.eq(len(names), len(set(names)), "no key twice")
    t.eq(len(keys), 104, "104 keys (full ANSI)")
    over = []
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            if a.x < b.x + b.w - 1e-6 and b.x < a.x + a.w - 1e-6 and a.y < b.y + b.h - 1e-6 and b.y < a.y + a.h - 1e-6:
                over.append((a.name, b.name))
    t.eq(over, [], "no keys overlap")
    t.ok(all(k.x + k.w <= keyboard.WIDTH + 1e-6 and k.y + k.h <= keyboard.HEIGHT + 1e-6 for k in keys), "inside the board")
    km = xkb.keymap(xkb.parse_env(fixture_env.XKB))
    t.ok(all(n in km.keys for n in names), "every board key is in the keymap", [n for n in names if n not in km.keys])
    strip = keyboard.extra_strip(km, {"I180", "sym:XF86Foo"})
    sn = [k.name for k in strip]
    t.ok(sn[:3] == ["MUTE", "VOL-", "VOL+"] and "I180" in sn and "sym:XF86Foo" in sn, "extra strip", sn)
    strip_mail = keyboard.extra_strip(km, {"I163", "I223"})
    mail_keys = [k for k in strip_mail if km.sym(k.name, 0, 0) == "XF86Mail"]
    t.eq(len(mail_keys), 1, "duplicate XF86Mail media keycaps deduplicated", [k.name for k in strip_mail])


for fn in (test_combo, test_xkb, test_catalog, test_readers, test_conflict_and_override, test_query_parse,
           test_cli, test_gate, test_plan, test_journal_profiles, test_apply_rollback, test_planned_watcher,
           test_presets_wheel, test_project_switcher, test_game_library, test_geometry):
    t.section(fn)
sys.exit(t.finish())
