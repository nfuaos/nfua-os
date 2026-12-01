"""Files, plans, applying, Normal's snapshot, the Claude gate and the test fence; every change in
a fake home with stand-in commands (run through nfua_noscreen)."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_presets import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
import standins  # noqa: E402

t = Checks("engine")
BASE = tempfile.mkdtemp(prefix="nfua-presets-engine-")
RUN = os.path.join(HERE, "run.py")


def fresh(name, **kw):
    top = os.path.join(BASE, name)
    os.makedirs(top)
    return top, standins.make(top, **kw)


def run(env, *args):
    p = subprocess.run([sys.executable, RUN, *args], env=env, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout, p.stderr


def run_json(env, *args):
    rc, out, err = run(env, *args)
    try:
        return rc, json.loads(out), err
    except ValueError:
        return rc, None, out + err


def read(top, rel):
    p = os.path.join(top, "home", rel)
    try:
        return open(p).read()
    except OSError:
        return None


ENVD = ".config/environment.d/proton-fps-limit.conf"
US = ".steam/debian-installation/compatibilitytools.d/GE-Proton-test/user_settings.py"
MH = ".config/MangoHud/MangoHud.conf"

# ---- kvfile ---------------------------------------------------------------------------------
print("--", "kvfile")
top, env = fresh("kv")
os.environ.update(NFUA_PRESETS_FENCE=top, NFUA_HARNESS="test")
from nfua_presets import kvfile  # noqa: E402
p = os.path.join(top, "home", ENVD)
t.eq(kvfile.read(p), {"DXVK_FRAME_RATE": "141", "VKD3D_FRAME_RATE": "141"}, "env file read")
kvfile.update(p, "env", {"DXVK_FRAME_RATE": "90", "NEW_ONE": "a b", "VKD3D_FRAME_RATE": None})
txt = open(p).read()
t.ok(txt.startswith("# frame cap for Proton"), "comment line kept")
t.ok("DXVK_FRAME_RATE=90\n" in txt and "VKD3D_FRAME_RATE" not in txt and 'NEW_ONE="a b"' in txt, "set, removed, added (quoted)")
t.eq(kvfile.read(p)["NEW_ONE"], "a b", "quoted value read back")
up = os.path.join(top, "home", US)
t.eq(kvfile.read(up, "py"), {"PROTON_LOG": "0", "DXVK_FRAME_RATE": "141", "VKD3D_FRAME_RATE": "141"}, "user_settings read")
kvfile.update(up, "py", {"DXVK_FRAME_RATE": "0", "DXVK_CONFIG": "dxgi.syncInterval=0"})
txt = open(up).read()
t.ok("#Logs are saved" in txt and '"PROTON_LOG": "0",' in txt, "user_settings: comments and other entries kept")
t.eq(kvfile.read(up, "py")["DXVK_CONFIG"], "dxgi.syncInterval=0", "user_settings: new entry inside the dict")
ns = {}
exec(compile(txt, up, "exec"), ns)
t.eq(ns["user_settings"]["DXVK_FRAME_RATE"], "0", "user_settings.py is still valid Python")
t.eq(kvfile.merge_dxvk("a=1;dxgi.syncInterval=1", {"dxgi.syncInterval": "0", "d3d9.presentInterval": "0"}),
     "a=1;dxgi.syncInterval=0;d3d9.presentInterval=0", "DXVK_CONFIG merge keeps other options")
mh = os.path.join(top, "home", MH)
kvfile.update(mh, "env", {"fps_limit": "60"})
t.ok(open(mh).read().startswith(kvfile.HEADER), "a missing env file is created with the header")
kvfile.update(mh, "env", {"fps_limit": None})
t.ok(kvfile.only_header_left(mh), "only the header left after removing our key")
from nfua_presets import fence  # noqa: E402
t.raises(fence.Refused, lambda: kvfile.update("/tmp/nfua-presets-outside.conf", "env", {"A": "1"}),
         "a write outside the fence is refused")
t.ok(not os.path.exists("/tmp/nfua-presets-outside.conf"), "nothing written outside the fence")
del os.environ["NFUA_PRESETS_FENCE"]

# ---- listing and plans ----------------------------------------------------------------------
print("--", "list")
top, env = fresh("list")
rc, out, err = run_json(env, "--list", "--json")
t.eq(rc, 0, "--list --json exit 0")
t.eq([p["name"] for p in out["presets"]], ["Max FPS", "Max smoothness", "Normal"], "default Beta 1 presets (no Max beauty)")
mf = {s["setting"]: s for s in out["presets"][0]["plan"]}
t.eq(mf["power_plan"]["value"], "performance", "M-201: Max FPS sets power_plan=performance")
t.ok("gamemode" not in mf, "Max FPS: Game Mode decoupled (left as is)")
t.ok(any("Proton" in w for w in mf["fps_cap"]["when"]) and any("MangoHud" in w for w in mf["fps_cap"]["when"]),
     "frame cap: Proton (next start) and MangoHud (live) said")
sm = {s["setting"]: s for s in out["presets"][1]["plan"]}
t.eq(sm["fps_cap"]["text"], "refresh rate - 3 (157)", "auto cap at 160 Hz = 157")
t.eq(out["now"], {"gamemode": False, "power_plan": "balanced", "gpu_watts": None, "compositor": False},
     "current values from the stand-ins")
t.ok(out["presets"][2]["plan"][0]["title"] == "Nothing to put back", "Normal with no snapshot: nothing to put back")
rc, txt, err = run(env, "--list")
t.ok(rc == 0 and "Max smoothness" in txt, "--list as text")
t.eq(standins.calls(top) and [c for c in standins.calls(top) if c[1:] not in (["--status"], ["--plan"])
                                and not (c[0] == "xfconf-query" and len(c) == 5)], [],
     "listing only read the stand-ins")

# ---- the Claude gate ------------------------------------------------------------------------
print("--", "gate")
before = standins.tree(top)
genv = dict(env, CLAUDECODE="1")
rc, out, err = run(genv, "--apply", "max-fps")
t.eq(rc, 1, "--apply from an automation session: exit 1")
t.ok("automation session" in err, "the refusal says why")
rc, out, err = run_json(genv, "--apply", "max-fps", "--plan")
t.ok(rc == 0 and out["gate"] and len(out["steps"]) >= 3, "--plan works in a Claude session and names the gate")
t.eq(standins.tree(top), before, "nothing changed by the refused apply")
t.ok(not any(c[1:] in (["--on"], ["--off"]) for c in standins.calls(top)), "no Game Mode switch from a Claude session")

# ---- no fence in a harness ------------------------------------------------------------------
print("--", "fence")
nenv = dict(env)
del nenv["NFUA_PRESETS_FENCE"]
rc, out, err = run_json(nenv, "--apply", "max-fps", "--quiet")
t.eq(rc, 1, "harness without a fence: exit 1")
t.ok(out and "fence" in (out.get("refused") or "").lower(), "refused because of the missing fence")
t.eq(standins.tree(top), before, "nothing written without a fence")
t.ok(not any(c[1:] in (["--on"], ["--off"]) for c in standins.calls(top)), "no command run without a fence")

# ---- apply, switch, restore -----------------------------------------------------------------
print("--", "apply")
top, env = fresh("apply")
orig = standins.tree(top)
rc, out, err = run_json(env, "--apply", "Max FPS")
t.eq(rc, 0, "Max FPS applied (exit 0): " + err[-200:])
t.eq(standins.state(top, "nfua-gamemode")["on"], False, "Max FPS leaves Game Mode untouched")
e = kvfile.read(os.path.join(top, "home", ENVD))
t.eq((e.get("DXVK_FRAME_RATE"), e.get("VKD3D_FRAME_RATE"), e.get("__GL_SYNC_TO_VBLANK")), (None, None, None),
     "P1-28 environment.d: the old cap and OpenGL sync keys are removed, never written session-wide")
t.eq(e.get("DXVK_CONFIG"), None, "environment.d: no DXVK_CONFIG")
rc_ge, ge, _ = run_json(env, "--game-env", "--json")
t.eq((rc_ge, ge), (0, {"__GL_SYNC_TO_VBLANK": "0"}), "P1-28: --game-env supplies per-game OpenGL V-Sync off")
t.ok(out["steps"] and not any(s.get("warning") for s in out["steps"]), "no inherited cap: no warning")
u = kvfile.read(os.path.join(top, "home", US), "py")
t.eq((u["DXVK_FRAME_RATE"], u["PROTON_LOG"], u["DXVK_CONFIG"]), ("0", "0", "dxgi.syncInterval=0;d3d9.presentInterval=0"),
     "user_settings.py: no cap, V-Sync off, other entries kept")
m = kvfile.read(os.path.join(top, "home", MH))
t.eq((m.get("fps_limit"), m.get("vsync"), m.get("gl_vsync")), ("0", "1", "0"), "MangoHud.conf: no limit, vsync off")
t.eq(read(top, ".steam/debian-installation/compatibilitytools.d/dxvk.conf"), "dxvk.frameRate = 141\n",
     "the unused dxvk.conf is left alone")
t.eq(out.get("shown"), "osd", "confirmation through the OSD's text panel")
osd = [c for c in standins.calls(top) if c[0] == "nfua-osd" and c[1:2] == ["text"] and "--help" not in c]
t.ok(osd and osd[-1][2] == "Max FPS" and "--sub" in osd[-1], "OSD text: the preset's name and a line")
t.eq(standins.state(top, "nfua-power")["active"], "performance", "M-201: Max FPS switches nfua-power to performance")

rc, out, err = run_json(env, "--apply", "2")
t.eq(rc, 0, "Max smoothness applied by number")
e = kvfile.read(os.path.join(top, "home", ENVD))
t.eq((e.get("DXVK_FRAME_RATE"), e.get("VKD3D_FRAME_RATE"), e.get("__GL_SYNC_TO_VBLANK"), e.get("DXVK_CONFIG")),
     (None, None, None, None), "P1-28 environment.d: still no cap / DXVK_CONFIG / OpenGL key")
rc_ge, ge, _ = run_json(env, "--game-env", "--json")
t.eq((rc_ge, ge), (0, {"__GL_SYNC_TO_VBLANK": "1"}), "P1-28: --game-env supplies per-game OpenGL V-Sync on")
u = kvfile.read(os.path.join(top, "home", US), "py")
t.eq((u["DXVK_FRAME_RATE"], u["VKD3D_FRAME_RATE"], u["DXVK_CONFIG"]),
     ("157", "157", "dxgi.syncInterval=1;d3d9.presentInterval=1"), "user_settings.py: cap 157, sync on")
m = kvfile.read(os.path.join(top, "home", MH))
t.eq((m["fps_limit"], m["vsync"], m["gl_vsync"]), ("157", "3", "1"), "MangoHud: 157, vsync on")
st = json.load(open(os.path.join(top, "home", ".local/state/nfua/presets/state.json")))
snapkeys = st["snapshot"]["files"][os.path.join(top, "home", ENVD)]["keys"]
t.eq(snapkeys.get("DXVK_FRAME_RATE"), "141", "the snapshot keeps the value from before the FIRST preset")
t.eq(st["active"], "smooth", "state: Max smoothness in force")

# the user edits an unrelated key meanwhile: it must survive Normal
with open(os.path.join(top, "home", ENVD), "a") as f:
    f.write("MY_OWN=1\n")
rc, out, err = run_json(env, "--restore")
t.eq(rc, 0, "Normal (--restore) exit 0")
t.eq(standins.state(top, "nfua-gamemode")["on"], False, "Game Mode remains untouched")
t.eq(standins.state(top, "nfua-power")["active"], "balanced", "M-201: Normal restores nfua-power back to balanced")
now = standins.tree(top)
t.eq(kvfile.read(os.path.join(top, "home", ENVD)), {"MY_OWN": "1"},
     "environment.d: the OpenGL key gone again, the user's own line kept, the old cap NOT put back")
t.ok(b"DXVK_FRAME_RATE" not in now.get(ENVD) and now.get(ENVD).startswith(orig[ENVD].split(b"\n")[0]),
     "environment.d: comment kept, no frame cap line")
t.eq(now.get(US), orig[US], "user_settings.py byte-identical to before")
t.ok(MH not in now, "MangoHud.conf (made by a preset) removed again")
st = json.load(open(os.path.join(top, "home", ".local/state/nfua/presets/state.json")))
t.eq((st["active"], st["snapshot"]), ("normal", None), "state: Normal, snapshot forgotten")
rc, out, err = run_json(env, "--apply", "normal")
t.ok(rc == 0 and out["steps"][0]["title"] == "Nothing to put back", "Normal twice: nothing to put back")

# ---- power plan, GPU, osd off, notification fallback ----------------------------------------
print("--", "commands")
top, env = fresh("cmds", osd=False)
items = [{"name": "Plan", "settings": {"power_plan": "performance", "gpu_watts": 200}},
         {"name": "Back", "restore": True},
         {"name": "Bad plan", "settings": {"power_plan": "turbo"}}]
os.makedirs(os.path.join(top, "home/.config/nfua/presets"))
json.dump({"presets": items}, open(os.path.join(top, "home/.config/nfua/presets/settings.json"), "w"))
rc, out, err = run_json(env, "--apply", "plan")
steps = {s["setting"]: s for s in out["steps"]}
t.eq(standins.state(top, "nfua-power")["active"], "performance", "power plan set through Power Options")
t.ok(steps["gpu_watts"]["ok"] is None and "not available yet" in steps["gpu_watts"]["detail"],
     "GPU power limit: not available yet (no helper), not a failure")
t.eq(rc, 0, "a step that is not available does not fail the preset")
t.eq(out.get("shown"), "notification", "no OSD text panel: a notification instead")
rc, out, err = run_json(env, "--apply", "bad plan")
t.ok(out["steps"][0]["ok"] is None and "not offered" in out["steps"][0]["detail"], "a plan not offered: skipped")
rc, out, err = run_json(env, "--apply", "back")
t.eq(standins.state(top, "nfua-power")["active"], "balanced", "Normal puts the power plan back")
rc, out, err = run(env, "--set", "osd=false")
t.eq(rc, 0, "--set osd=false")
n = len(standins.calls(top))
rc, out, err = run_json(env, "--apply", "plan")
t.ok(not any(c[0] in ("nfua-osd", "notify-send") for c in standins.calls(top)[n:]), "osd=false: no confirmation")

# ---- v2: compositor, Max beauty, exact Normal, Start logo -----------------------------------
print("--", "v2")
from nfua_presets import levers  # noqa: E402


def xf(top):
    return standins.state(top, "xfconf-query")["xfwm4"]


def set_xf(top, **kw):
    st = standins.state(top, "xfconf-query")
    for k, v in kw.items():
        if v is None:
            st["xfwm4"].pop("/general/" + k, None)
        else:
            st["xfwm4"]["/general/" + k] = v
    json.dump(st, open(os.path.join(top, "xfconf-query.json"), "w"))


def set_gm(top, on, game=False):
    """Game Mode as the user / a game sets it (Win+G: a new "since"), not through a preset."""
    import time as _t
    st = standins.state(top, "nfua-gamemode")
    if on and not st.get("on"):
        st["since"] = _t.time() + 0.5
    st["on"] = on
    st["game_running"] = game
    json.dump(st, open(os.path.join(top, "nfua-gamemode.json"), "w"))


def logo(top):
    return [c[1:] for c in standins.calls(top) if c[0] == "nfua-taskbar"]


def statefile(top):
    return json.load(open(os.path.join(top, "home", ".local/state/nfua/presets/state.json")))


# Max FPS turns a running compositor off; Normal turns it on again (exact snapshot)
top, env = fresh("v2-fps")
set_xf(top, use_compositing=True)
orig_xf, orig_files = xf(top), standins.tree(top)
rc, out, err = run_json(env, "--apply", "max-fps", "--quiet")
t.eq(rc, 0, "Max FPS applied: " + err[-200:])
t.eq(xf(top)["/general/use_compositing"], False, "Max FPS: compositor off")
t.eq(logo(top), [["--logo-state", "preset-max-fps", "on"]], "Start logo: preset-max-fps on")
t.eq(out["logo"][0]["ok"], True, "the logo answer is kept in the result")
snap = statefile(top)["snapshot"]
t.ok({"compositor", "power_plan"} <= set(snap["commands"]) and "gamemode" not in snap["commands"],
     "first snapshot holds compositor and power_plan without gamemode", str(sorted(snap["commands"])))
rc, out, err = run_json(env, "--apply", "smooth", "--quiet")
t.eq(logo(top)[-2:], [["--logo-state", "preset-max-fps", "off"], ["--logo-state", "preset-smooth", "on"]],
     "switching: the old preset's state off, the new one on")
rc, out, err = run_json(env, "--restore", "--quiet")
t.eq(rc, 0, "Normal exit 0")
t.eq(xf(top), orig_xf, "Normal: every xfwm4 key exactly as before (compositor on again)")
_now = standins.tree(top)
t.eq({k: v for k, v in _now.items() if k != ENVD}, {k: v for k, v in orig_files.items() if k != ENVD},
     "Normal: every file exactly as before (environment.d apart)")
t.eq(kvfile.read(os.path.join(top, "home", ENVD)), {}, "Normal: environment.d without the old cap lines (never put back)")
t.eq(standins.state(top, "nfua-gamemode")["on"], False, "Normal: Game Mode off as before")
t.eq(logo(top)[-1], ["--logo-state", "preset-smooth", "off"], "Normal: the logo glow off, none on")
t.eq(standins.state(top, "nfua-taskbar")["on"], [], "no preset state left on the taskbar")

# active_colour: the Start logo glow colour (contract with the taskbar: active + active_colour)
print("--", "active_colour")
from nfua_presets import store as _st  # noqa: E402
GLOW = {"max-fps": "#ff6978", "smooth": "#be80f9"}
top, env = fresh("v2-glow")
sf = os.path.join(top, "home", ".local/state/nfua/presets/state.json")
for pid in ["max-fps", "smooth", "normal"]:
    rc, out, err = run_json(env, "--restore" if pid == "normal" else "--apply", *([] if pid == "normal" else [pid]),
                            "--quiet")
    st = statefile(top)
    t.eq((rc, st.get("active")), (0, pid), "%s applied and active" % pid)
    t.ok("active_colour" in st, "%s: active_colour always present" % pid)
    t.eq(st.get("active_colour"), GLOW.get(pid), "%s: active_colour = %s" % (pid, GLOW.get(pid)))
for pid, c in GLOW.items():
    base = next((p["colour"] for p in _st.DEFAULTS if p["id"] == pid), None)
    if base:
        h0 = __import__("colorsys").rgb_to_hls(*(int(base[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        h1 = __import__("colorsys").rgb_to_hls(*(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)))
        t.ok(abs(h0[0] - h1[0]) < 0.01 and h1[1] > h0[1] and h1[1] >= _st.GLOW_MIN_L,
             "%s glow: same hue as the wheel colour %s, brighter" % (pid, base), str((h0, h1)))
t.eq([f for f in os.listdir(os.path.dirname(sf)) if ".tmp" in f], [], "no temp file left next to the state file")
t.eq(_st.glow_colour({"restore": True, "colour": "#ff0000"}), None, "a restore preset never glows")
t.eq(_st.glow_colour({"restore": False, "colour": "bad"}), None, "no valid colour: null")
# an atomic write never leaves a half file: a failing write keeps the old file whole
old_text = open(sf).read()
from nfua_common import config as _cfg  # noqa: E402
_real_replace = os.replace
os.environ["NFUA_PRESETS_FENCE"] = top
_home = os.environ.get("HOME")
os.environ["HOME"] = os.path.join(top, "home")
os.environ["XDG_STATE_HOME"] = os.path.join(top, "home", ".local/state")
try:
    renames = []
    os.replace = lambda a, b: (renames.append((a, b)), _real_replace(a, b))[1]
    _st.write_state(statefile(top))
    t.ok(len(renames) == 1 and renames[0][1] == sf and renames[0][0] != sf and not os.path.exists(renames[0][0]),
         "write_state replaces the state file through a temp file + rename", str(renames))
    old_text = open(sf).read()

    def _boom(a, b):
        raise OSError("disk full (test)")
    os.replace = _boom
    try:
        _st.write_state(dict(statefile(top), active="max-fps", active_colour="#ff6978"))
        t.ok(False, "the failing write raised")
    except OSError:
        t.ok(True, "the failing write raised")
finally:
    os.replace = _real_replace
    if _home is not None:
        os.environ["HOME"] = _home
    os.environ.pop("XDG_STATE_HOME", None)
t.eq(open(sf).read(), old_text, "a failed write leaves the old state file whole")
t.eq([f for f in os.listdir(os.path.dirname(sf)) if ".tmp" in f], [], "the failed write's temp file is removed")

# M-196: legacy settings.json with Max beauty loads cleanly without crashing and hides beauty in Beta 1
if levers.beauty:
    top, env = fresh("v2-beauty-legacy")
    os.makedirs(os.path.join(top, "home/.config/nfua/presets"), exist_ok=True)
    json.dump({"presets": _st.DEFAULTS + [levers.beauty.PRESET]},
              open(os.path.join(top, "home/.config/nfua/presets/settings.json"), "w"))
    rc, out, err = run_json(env, "--list", "--json")
    t.eq((rc, out.get("error"), [p["id"] for p in out["presets"]]),
         (0, None, ["max-fps", "smooth", "normal"]),
         "M-196: legacy settings.json with beauty loads cleanly and hides Max beauty from Beta 1 wheel")
    # M-176: compositor plan note no longer mentions stale F12 shortcut
    cplan = levers.plan("compositor", True, levers.Ctx(env))
    t.ok(all("F12" not in n for n in cplan["notes"]), "M-176: no stale F12 text in compositor notes", cplan["notes"])

    # Direct internal compatibility with beauty.py (when explicitly invoked via engine)
    top, env = fresh("v2-beauty")
    set_xf(top, use_compositing=False, frame_opacity=None)
    orig_xf, orig_files = xf(top), standins.tree(top)
    os.environ["NFUA_PRESETS_FENCE"] = top
    _home = os.environ.get("HOME")
    os.environ.update(HOME=os.path.join(top, "home"), XDG_CONFIG_HOME=os.path.join(top, "home", ".config"),
                      XDG_STATE_HOME=os.path.join(top, "home", ".local/state"))
    try:
        from nfua_presets import engine as _eng  # noqa: E402
        bctx = levers.Ctx(env)
        set_gm(top, True)
        bplan = _eng.plan(levers.beauty.PRESET, bctx)
        t.ok("Game Mode is on" in (bplan.get("refused") or ""), "beauty internal compat: plan names Game Mode refusal")
        bres = _eng.apply(levers.beauty.PRESET, bctx)
        t.ok(bres["ok"] is False and "Game Mode is on" in (bres.get("refused") or "") and xf(top) == orig_xf,
             "beauty internal compat: refused under Game Mode")
        set_gm(top, False)
        bctx.forget()
        bres = _eng.apply(levers.beauty.PRESET, bctx)
        x = xf(top)
        t.eq((bres["ok"], x["/general/use_compositing"], x["/general/move_opacity"], x["/general/box_move"]),
             (True, True, 80, False), "beauty internal compat: applies cleanly when invoked directly")
        nres = _eng.apply(_st.DEFAULTS[2], bctx)
        t.eq((nres["ok"], xf(top)), (True, orig_xf), "beauty internal compat: Normal restores exact xfwm4 keys")
    finally:
        if _home is not None:
            os.environ["HOME"] = _home
        os.environ.pop("XDG_CONFIG_HOME", None)
        os.environ.pop("XDG_STATE_HOME", None)
        os.environ.pop("NFUA_PRESETS_FENCE", None)

# colours are keys; the three fixed places
top, env = fresh("v2-colours")
rc, out, err = run(env, "--set", "colour_max_fps=#112233")
t.eq(rc, 0, "--set colour_max_fps")
rc, out, err = run(env, "--set", "colour_max_fps=red")
t.ok(rc != 0, "a colour that is not #rrggbb refused")
rc, out, err = run_json(env, "--list", "--json")
cols = {p["id"]: p["colour"] for p in out["presets"]}
t.eq(cols, {"max-fps": "#112233", "smooth": "#a855f7", "normal": "#ffffff"},
     "colour key in force, the others from the Beta 1 defaults")
rc, out, err = run_json(env, "--apply", "max-fps", "--quiet")
t.eq(statefile(top).get("active_colour"), _st.glow_colour({"colour": "#112233"}),
     "a changed wheel colour: the glow follows it (%s)" % _st.glow_colour({"colour": "#112233"}))
shuffled = [p for p in _st.check_presets(_st.DEFAULTS)][::-1]
t.eq([p["id"] for p in _st.wheel_order(shuffled)], ["max-fps", "smooth", "normal"],
     "the three fixed presets keep top / bottom-right / bottom-left whatever the list order")

# Max beauty's default: see-through only while a window is dragged (user, 2026-11-20)
bt = levers.beauty
t.eq(bt.target(True), {"/general/move_opacity": 80, "/general/resize_opacity": 100, "/general/inactive_opacity": 100,
                       "/general/frame_opacity": 100, "/general/box_move": False, "/general/box_resize": False},
     "Max beauty default target: move 80, resize / inactive / frame 100, contents while dragging")
t.eq(bt.describe(True), "see-through while dragging · window contents while dragging", "describe: the default, plainly")
t.ok("inactive" not in bt.describe(True), "describe: no inactive part at 100")
t.eq(bt.describe({"move": 70, "inactive": 90, "frame": 85}),
     "see-through while dragging (70 %) · inactive windows 90 % · frames 85 % · window contents while dragging",
     "describe: an explicit dict names its own numbers")
t.eq(bt.target({"inactive": 90})["/general/inactive_opacity"], 90, "a stored dict keeps its own numbers")
t.eq(bt.describe({"move": 100}), "window contents while dragging", "describe: nothing see-through")

# Max beauty is a removable part: without beauty.py the rest works, saved presets still load
top, env = fresh("v2-drop")
copy_dir = os.path.join(top, "app")
shutil.copytree(HERE, copy_dir, ignore=shutil.ignore_patterns("__pycache__", "shots", ".git"))
os.remove(os.path.join(copy_dir, "nfua_presets", "beauty.py"))
os.makedirs(os.path.join(top, "home/.config/nfua/presets"))
json.dump({"presets": _st.check_presets(_st.DEFAULTS)}, open(os.path.join(top, "home/.config/nfua/presets/settings.json"), "w"))
def list_copy(e):
    p = subprocess.run([sys.executable, os.path.join(copy_dir, "run.py"), "--list", "--json"], env=e,
                       capture_output=True, text=True, timeout=60)
    try:
        return p.returncode, json.loads(p.stdout), p.stderr
    except ValueError:
        return p.returncode, None, p.stdout + p.stderr


rc, lst, err = list_copy(env)
t.ok(rc == 0 and lst and not lst["error"] and len(lst["presets"]) == 3
     and not any("window_effects" in x["settings"] for x in lst["presets"]),
     "without beauty.py: a saved list still loads (the setting dropped)", err[-300:])
os.remove(os.path.join(top, "home/.config/nfua/presets/settings.json"))
rc, lst, err = list_copy(env)
t.ok(rc == 0 and lst and [x["id"] for x in lst["presets"]] == ["max-fps", "smooth", "normal"],
     "without beauty.py: the defaults are the three other presets", err[-300:])

# ---- settings checks ------------------------------------------------------------------------
print("--", "settings")
from nfua_presets import store  # noqa: E402
t.raises(ValueError, lambda: store.check_presets([{"name": "One"}]), "1 preset refused")
t.raises(ValueError, lambda: store.check_presets([{"name": "P%d" % i} for i in range(7)]), "7 presets refused")
t.ok(len(store.check_presets([{"name": "P%d" % i} for i in range(6)])) == 6, "6 presets allowed")
t.raises(ValueError, lambda: store.check_presets([{"name": "A"}, {"name": "a"}]), "two presets of one name refused")
t.raises(ValueError, lambda: store.check_presets([{"name": "A", "settings": {"fps_cap": -1}}, {"name": "B"}]),
         "a negative cap refused")
t.raises(ValueError, lambda: store.check_presets([{"name": "A", "settings": {"gsync": True}}, {"name": "B"}]),
         "an unknown setting (gsync) refused")
t.raises(ValueError, lambda: store.check_presets([{"name": "A", "settings": {"compositor": "yes"}}, {"name": "B"}]),
         "compositor: true / false / null only")
top, env = fresh("broken")
os.makedirs(os.path.join(top, "home/.config/nfua/presets"))
open(os.path.join(top, "home/.config/nfua/presets/settings.json"), "w").write('{"presets": [{"name": "x"}]}')
rc, out, err = run_json(env, "--list", "--json")
t.ok(rc == 0 and out["error"] and len(out["presets"]) == 3, "a bad presets list: the defaults are used and the reason shown")

def engine_summary(res):
    from nfua_presets import engine
    return engine.summary(res)


# ---- Steam's own environment ----------------------------------------------------------------
print("--", "steam env")
top, env = fresh("steam")
proc = os.path.join(top, "proc", "4242")
os.makedirs(proc)
open(os.path.join(proc, "comm"), "w").write("steam\n")
open(os.path.join(proc, "environ"), "wb").write(b"HOME=/home/jdoe\0DXVK_FRAME_RATE=156\0")
penv = dict(env, NFUA_PRESETS_PROC=os.path.join(top, "proc"))
rc, out, err = run_json(penv, "--apply", "1", "--plan")
cap = [s for s in out["steps"] if s["setting"] == "fps_cap"][0]
t.ok(any(n.startswith("Steam still carries an old frame cap of 156 (DXVK_FRAME_RATE) from the last sign-in: restart Steam")
         for n in cap["notes"]), "only Steam carries 156: the plan says restart Steam", str(cap["notes"]))
# the desktop session carries it too (the 2026-11-20 bug: env from the sign-in on 11-19)
sess = os.path.join(top, "proc", "1620")
os.makedirs(sess)
open(os.path.join(sess, "comm"), "w").write("xfce4-session\n")
open(os.path.join(sess, "environ"), "wb").write(
    b"HOME=/home/jdoe\0DXVK_FRAME_RATE=156\0VKD3D_FRAME_RATE=156\0DXVK_CONFIG=dxgi.syncInterval=1;"
    b"d3d9.presentInterval=0;dxgi.maxFrameRate=156;d3d9.maxFrameRate=156\0")
other = os.path.join(top, "proc", "777")
os.makedirs(other)
open(os.path.join(other, "comm"), "w").write("bash\n")
open(os.path.join(other, "environ"), "wb").write(b"DXVK_FRAME_RATE=30\0")
WANT = ("Steam and the desktop still carry an old frame cap of 156 (DXVK_FRAME_RATE, VKD3D_FRAME_RATE, "
        "DXVK_CONFIG dxgi.maxFrameRate, DXVK_CONFIG d3d9.maxFrameRate) from the last sign-in: sign out and in once")
rc, out, err = run_json(penv, "--apply", "max-fps", "--plan")
cap = [s for s in out["steps"] if s["setting"] == "fps_cap"][0]
vs = [s for s in out["steps"] if s["setting"] == "vsync"][0]
t.ok(any(n.startswith(WANT) and n.endswith("for the preset's cap to apply") for n in cap["notes"]),
     "Steam + desktop carry 156: the plan says sign out and in", str(cap["notes"]))
t.ok(any("DXVK_CONFIG (V-Sync)" in n and n.startswith("The desktop still carries") for n in vs["notes"]),
     "the desktop's old DXVK_CONFIG: named for V-Sync", str(vs["notes"]))
t.ok(not any("30" in n for n in cap["notes"]), "other programs' environments are not read")
rc, out, err = run_json(penv, "--apply", "max-fps", "--quiet")
t.eq(rc, 0, "Max FPS applied with the inherited cap")
fs = [s for s in out["steps"] if s["setting"] == "fps_cap"][0]
t.ok((fs.get("warning") or "").startswith(WANT) and fs["detail"].startswith(WANT),
     "the result step says it plainly (warning + detail), not only 'N file(s) changed'", fs.get("detail", ""))
t.ok(WANT in engine_summary(out)[1], "the on-screen line says it too")
t.ok(not any(k in kvfile.read(os.path.join(top, "home", ENVD)) for k in ("DXVK_FRAME_RATE", "VKD3D_FRAME_RATE",
                                                                        "DXVK_CONFIG")),
     "environment.d gets no frame cap / DXVK_CONFIG")
# the inherited value equals the preset's: nothing to say
open(os.path.join(proc, "environ"), "wb").write(b"DXVK_FRAME_RATE=157\0")
open(os.path.join(sess, "environ"), "wb").write(b"DXVK_FRAME_RATE=157\0VKD3D_FRAME_RATE=157\0")
rc, out, err = run_json(penv, "--apply", "smooth", "--plan")
cap = [s for s in out["steps"] if s["setting"] == "fps_cap"][0]
t.ok(not any("sign-in" in n for n in cap["notes"]), "inherited 157 = Max smoothness' 157: no warning", str(cap["notes"]))
rc, out, err = run_json(penv, "--apply", "max-fps", "--plan")
cap = [s for s in out["steps"] if s["setting"] == "fps_cap"][0]
t.ok(any(n.startswith("Steam and the desktop still carry an old frame cap of 157 (DXVK_FRAME_RATE, VKD3D_FRAME_RATE)")
         for n in cap["notes"]), "inherited 157 vs Max FPS' no cap: warned", str(cap["notes"]))
# only DXVK_CONFIG's maxFrameRate carries the cap (the GTA IV environment of 2026-11-20)
open(os.path.join(proc, "environ"), "wb").write(b"HOME=/home/jdoe\0")
open(os.path.join(sess, "environ"), "wb").write(
    b"DXVK_CONFIG=dxgi.syncInterval=0;d3d9.presentInterval=0;dxgi.maxFrameRate=157;d3d9.maxFrameRate=157\0")
rc, out, err = run_json(penv, "--apply", "max-fps", "--plan")
cap = [s for s in out["steps"] if s["setting"] == "fps_cap"][0]
vs = [s for s in out["steps"] if s["setting"] == "vsync"][0]
t.ok(any(n.startswith("The desktop still carries an old frame cap of 157 (DXVK_CONFIG dxgi.maxFrameRate, "
                      "DXVK_CONFIG d3d9.maxFrameRate) from the last sign-in: sign out and in once") for n in cap["notes"]),
     "DXVK_CONFIG maxFrameRate alone: warned and named", str(cap["notes"]))
t.ok(not vs["notes"] or not any("sign-in" in n for n in vs["notes"]),
     "its sync options already match Max FPS (off): no V-Sync warning", str(vs["notes"]))
rc, out, err = run_json(penv, "--apply", "smooth", "--plan")
cap = [s for s in out["steps"] if s["setting"] == "fps_cap"][0]
t.ok(not any("sign-in" in n for n in cap["notes"]), "maxFrameRate 157 = Max smoothness' 157: no cap warning")
from nfua_presets import levers as _lv  # noqa: E402
t.eq(_lv.cap_vars({"DXVK_CONFIG": " dxgi.maxFrameRate = 60 ;foo=1;d3d9.maxFrameRate=0"}),
     [("DXVK_CONFIG dxgi.maxFrameRate", "60"), ("DXVK_CONFIG d3d9.maxFrameRate", "0")], "cap_vars parses DXVK_CONFIG")

# ---- never G-SYNC; the compositor only through xfwm.py -------------------------------------
print("--", "never")
src, comp = "", []
for d, _dirs, files in os.walk(os.path.join(HERE, "nfua_presets")):
    for f in files:
        if f.endswith(".py"):
            text = open(os.path.join(d, f)).read()
            src += text
            if re.search(r"use_compositing", text):
                comp.append(f)
t.ok(not re.search(r"gsync\s+(on|off)|--set.*vrr|__GL_GSYNC|VRR_ENABLED|AllowGSYNC|AllowVRR", src, re.I),
     "no code changes or enables G-SYNC or VRR (read-only VRR detection only)")
t.eq(comp, ["xfwm.py"], "the compositor key is written only by xfwm.py")


# ---- Game Mode CPU choice ---------------------------------------------------------------------
print("--", "gamemode cpu")
top, env = fresh("gmcpu")
os.makedirs(os.path.join(top, "home/.config/nfua/presets"))
json.dump({"presets": [{"name": "Split off", "settings": {"gamemode_cpu": "off", "gamemode": True}},
                       {"name": "Back", "restore": True}]},
          open(os.path.join(top, "home/.config/nfua/presets/settings.json"), "w"))
rc, out, err = run_json(env, "--apply", "split off", "--plan")
st0 = {s["setting"]: s for s in out["steps"]}
t.ok(st0["gamemode_cpu"]["available"] and "Game Mode turns on" in st0["gamemode_cpu"]["when"][0], "plan: CPU choice, when Game Mode turns on")
t.eq([s["setting"] for s in out["steps"]], ["gamemode_cpu", "gamemode"], "the CPU choice comes before Game Mode on")
rc, out, err = run_json(env, "--apply", "split off")
gm = standins.state(top, "nfua-gamemode")
t.eq((rc, gm.get("cpu_mode"), gm["on"]), (0, "off", True), "Game Mode CPUs set through --set cpu_mode, then on")
seq = [c[1:] for c in standins.calls(top) if c[0] == "nfua-gamemode" and c[1] in ("--set", "--on")]
t.eq(seq, [["--set", "cpu_mode=off"], ["--on"]], "order of the calls")
rc, out, err = run_json(env, "--apply", "back")
gm = standins.state(top, "nfua-gamemode")
t.eq((gm.get("cpu_mode"), gm["on"]), ("auto", False), "Normal: CPU choice and Game Mode back")
top, env = fresh("gmcpu-old")
standins.standin(top, os.path.join(top, "home"), "nfua-gamemode", {"on": False, "has_set": False})
rc, out, err = run_json(env, "--apply", "1", "--plan")
rc, out, err = run_json(env, "--list", "--json")
from nfua_presets import levers as _lv  # noqa: E402
p = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); from nfua_presets import wire, levers; "
                    "print(levers.plan('gamemode_cpu', 'off', levers.Ctx())['notes'])" % HERE],
                   env=env, capture_output=True, text=True, timeout=30)
t.ok("no --set cpu_mode" in p.stdout, "an older Game Mode without --set: not available, said why", p.stdout + p.stderr)

# ---- GPU power limit through a stand-in helper on a private bus -------------------------------
print("--", "gpu")
import time  # noqa: E402
top, env = fresh("gpu")
conf = os.path.join(top, "bus.conf")
open(conf, "w").write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
                      '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd"><busconfig><type>session</type>'
                      '<listen>unix:path=%s</listen><auth>EXTERNAL</auth><policy context="default">'
                      '<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/>'
                      '</policy></busconfig>' % os.path.join(top, "bus"))
bus = subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
addr = "unix:path=" + os.path.join(top, "bus")
procs = [bus]
try:
    for _ in range(100):
        if os.path.exists(os.path.join(top, "bus")):
            break
        time.sleep(0.05)
    svc = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "gpu_standin.py"), addr, top])
    procs.append(svc)
    for _ in range(100):
        if os.path.exists(os.path.join(top, "gpu-ready")):
            break
        time.sleep(0.05)
    genv = dict(env, NFUA_PRESETS_GPU_BUS=addr)
    os.makedirs(os.path.join(top, "home/.config/nfua/presets"))
    json.dump({"presets": [{"name": "Cap GPU", "settings": {"gpu_watts": 200}},
                           {"name": "Too much", "settings": {"gpu_watts": 400}},
                           {"name": "Back", "restore": True}]},
              open(os.path.join(top, "home/.config/nfua/presets/settings.json"), "w"))
    rc, out, err = run_json(genv, "--list", "--json")
    t.eq(out["now"]["gpu_watts"], 240, "GPU limit now, from the helper's GetInfo")
    rc, out, err = run_json(genv, "--apply", "too much")
    t.ok(out["steps"][0]["ok"] is None and "outside the card's range" in out["steps"][0]["detail"],
         "400 W outside the card's range: not sent")
    rc, out, err = run_json(genv, "--apply", "cap gpu")
    t.eq((rc, out["steps"][0]["ok"]), (0, True), "200 W applied through the helper")
    calls = [json.loads(l) for l in open(os.path.join(top, "gpu-calls.log"))]
    t.eq(calls, [["SetPowerLimit", 200]], "exactly one SetPowerLimit(200)")
    rc, out, err = run_json(genv, "--restore")
    calls = [json.loads(l) for l in open(os.path.join(top, "gpu-calls.log"))]
    t.eq(calls[-1], ["SetPowerLimit", 240], "Normal puts the old 240 W back")
    svc.terminate(); svc.wait(5)
    procs.remove(svc)
    svc = subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "gpu_standin.py"), addr, top, "refuse"])
    procs.append(svc)
    for _ in range(100):
        rc, out, err = run_json(genv, "--list", "--json")
        if out and out["now"]["gpu_watts"] == 240:
            break
        time.sleep(0.05)
    rc, out, err = run_json(genv, "--apply", "cap gpu")
    t.ok(rc == 1 and out["steps"][0]["ok"] is False and "password prompt was closed" in out["steps"][0]["detail"],
         "password prompt closed: the step fails and says so", str(out and out["steps"]))
finally:
    for p in procs:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()

# ---- AUD-16: partial _restore() keeps only failed entries in snapshot for retry --------------
print("--", "partial restore")
top, env = fresh("aud16")
os.makedirs(os.path.join(top, "home/.config/nfua/presets"), exist_ok=True)
json.dump({"presets": [{"name": "Both", "settings": {"fps_cap": 60, "gamemode": True, "power_plan": "performance"}},
                       {"name": "Back", "restore": True}]},
          open(os.path.join(top, "home/.config/nfua/presets/settings.json"), "w"))
rc, out, err = run_json(env, "--apply", "both", "--quiet")
t.eq(rc, 0, "AUD-16 setup: applied Both", err[-200:])
# Make MangoHud dir read-only (file restore fails for MangoHud.conf, succeeds for user_settings.py)
# and make nfua-power refuse restoring "balanced" while nfua-gamemode succeeds.
mh_dir = os.path.join(top, "home", ".config", "MangoHud")
mh_path = os.path.join(mh_dir, "MangoHud.conf")
us_path = os.path.join(top, "home", US)
os.chmod(mh_dir, 0o555)
os.chmod(mh_path, 0o444)
pw_st = standins.state(top, "nfua-power")
pw_st["offered"] = ["performance"]
json.dump(pw_st, open(os.path.join(top, "nfua-power.json"), "w"))
try:
    rc, out, err = run_json(env, "--restore", "--quiet")
    st_part = statefile(top)
    snap_part = st_part.get("snapshot") or {}
    t.eq(rc, 1, "AUD-16: partial restore fails (exit 1)")
    t.eq(standins.state(top, "nfua-gamemode")["on"], False, "AUD-16: succeeded command (gamemode) restored")
    t.eq(kvfile.read(us_path, "py").get("DXVK_FRAME_RATE"), "141", "AUD-16: succeeded file (user_settings.py) restored")
    t.ok(st_part.get("snapshot") is not None, "AUD-16: snapshot kept when any entry failed")
    t.eq(list((snap_part.get("files") or {}).keys()), [mh_path],
         "AUD-16: only failed file kept in snapshot.files", snap_part.get("files"))
    t.eq(list((snap_part.get("commands") or {}).keys()), ["power_plan"],
         "AUD-16: only failed command kept in snapshot.commands", snap_part.get("commands"))
finally:
    os.chmod(mh_dir, 0o755)
    if os.path.exists(mh_path):
        os.chmod(mh_path, 0o644)
pw_st["offered"] = ["balanced", "power-saver", "performance"]
json.dump(pw_st, open(os.path.join(top, "nfua-power.json"), "w"))
rc, out, err = run_json(env, "--restore", "--quiet")
t.eq((rc, statefile(top).get("snapshot"), standins.state(top, "nfua-power")["active"], os.path.exists(mh_path)),
     (0, None, "balanced", False), "AUD-16: retry --restore finishes remaining items and clears snapshot")

# ---- M-58 auto_fps_sync & sync_fps_to_hz, plus M-110 ANTIGRAVITY_/AGY_ gates ----------------
print("--", "m58-m110")
top, env = fresh("m58")
rc, keys_j, err = run_json(env, "--keys", "--json")
t.ok(rc == 0 and "auto_fps_sync" in keys_j and keys_j["auto_fps_sync"]["default"] is False,
     "M-58: auto_fps_sync exposed in --keys --json with default False", err)
rc, out, err = run_json(env, "--sync-fps", "144")
t.ok(rc == 0 and out.get("skipped") is True and out.get("synced") is False,
     "M-58: --sync-fps skips cleanly when auto_fps_sync is off and no auto preset is active", out)
rc, out, err = run(env, "--set", "auto_fps_sync=true")
t.eq(rc, 0, "M-58: --set auto_fps_sync=true exits 0", err)
rc, out, err = run_json(env, "--sync-fps", "144", "--plan")
t.ok(rc == 0 and out.get("plan") is True and out.get("fps_cap") == 141 and out.get("hz") == 144,
     "M-58: --sync-fps 144 --plan computes cap 141", out)
rc, out, err = run_json(env, "--sync-fps", "144")
t.ok(rc == 0 and out.get("synced") is True and out.get("fps_cap") == 141,
     "M-58: --sync-fps 144 applies cap 141", out)
u = kvfile.read(os.path.join(top, "home", US), "py")
m = kvfile.read(os.path.join(top, "home", MH))
e = kvfile.read(os.path.join(top, "home", ENVD))
t.eq((u.get("DXVK_FRAME_RATE"), u.get("VKD3D_FRAME_RATE"), m.get("fps_limit"), e.get("DXVK_FRAME_RATE")),
     ("141", "141", "141", None),
     "M-58: Proton user_settings.py, MangoHud.conf updated to 141 and environment.d cap cleared")
t.eq((levers.auto_cap_for_hz(144, vrr=True), levers.auto_cap_for_hz(160, vrr=True),
      levers.auto_cap_for_hz(120, vrr=True), levers.auto_cap_for_hz(60, vrr=True)),
     (141, 157, 117, 57), "auto_cap_for_hz (VRR on): Hz - 3 (144->141, 160->157, 120->117, 60->57)")
t.eq((levers.auto_cap_for_hz(144, vrr=False), levers.auto_cap_for_hz(160, vrr=False)),
     (0, 0), "P1-28 auto_cap_for_hz (VRR off): returns 0 (no cap on fixed-refresh monitor)")
t.eq(levers.auto_cap_for_hz(3, vrr=True), 1, "M-58: low Hz clamped safely to >=1")

# ---- P0-7 & P1-28: VRR-off cap, restore guard while game running, ref-counted sessions -------
print("--", "p0-7 & p1-28")
nv_env = dict(env, NFUA_PRESETS_VRR="0")
rc, out, err = run_json(nv_env, "--apply", "smooth", "--plan")
sm_nv = {s["setting"]: s for s in out["steps"]}
t.eq((rc, sm_nv["fps_cap"]["value"], sm_nv["fps_cap"]["text"], levers.cap_value("auto", levers.Ctx(nv_env))),
     (0, "auto", "no cap (VRR off)", 0), "P1-28: fixed-refresh (VRR off) resolves auto fps_cap to no cap")

ptop, penv = fresh("p07")
set_xf(ptop, use_compositing=True)
rc, _, err = run_json(penv, "--apply", "max-fps", "--quiet")
t.eq(rc, 0, "P0-7: Max FPS applied", err)
gm_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"])
try:
    rc, acq, err = run_json(penv, "--acquire-session", "game-1", str(gm_proc.pid), "max-fps")
    t.eq((rc, list(acq["active_sessions"].keys())), (0, ["game-1"]), "P0-7: session acquired")
    rc, out, err = run_json(penv, "--restore", "--quiet")
    t.ok(rc == 1 and "still running" in (out.get("refused") or ""),
         "P0-7: --restore refused while tracked game PID is still alive", (rc, out))
    t.eq(xf(ptop)["/general/use_compositing"], False, "P0-7: compositor stays off while game runs")
    rc, _, _ = run_json(penv, "--apply", "normal", "--force", "--quiet")
    t.eq(rc, 0, "P0-7: --force allows explicit restore even during active session")
finally:
    gm_proc.terminate()
    gm_proc.wait(timeout=5)
run_json(penv, "--apply", "max-fps", "--quiet")
crashed = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"])
rc, acq2, _ = run_json(penv, "--acquire-session", "game-2", str(crashed.pid), "max-fps")
t.eq((rc, list(acq2["active_sessions"].keys())), (0, ["game-2"]), "P0-7: second session acquired cleanly")
crashed.terminate()
crashed.wait(timeout=5)
rc, acq3, _ = run_json(penv, "--acquire-session", "game-dead", "99999999", "max-fps")
t.eq(acq3["active_sessions"], {}, "P0-7: dead PIDs (crashed and nonexistent) are pruned cleanly on acquire")
crashed2 = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"])
run_json(penv, "--acquire-session", "game-3", str(crashed2.pid), "max-fps")
crashed2.terminate()
crashed2.wait(timeout=5)
rc, rec, err = run_json(penv, "--recover")
t.eq((rc, rec.get("ok"), rec.get("recovered")), (0, True, True),
     "P0-7: --recover prunes dead game session and restores levers once no game processes remain", (rc, rec))
t.eq(xf(ptop)["/general/use_compositing"], True, "P0-7: --recover restored compositor")

# ---- Game Mode legacy migration ------------------------------------------------------------
print("--", "gamemode migration")
mtop, menv = fresh("gm-migrate")
cfg_dir = os.path.join(mtop, "home/.config/nfua/presets")
os.makedirs(cfg_dir, exist_ok=True)
legacy_presets = [
    {"id": "max-fps", "name": "Max FPS", "colour": "#ff374b", "icon": "presets.maxfps", "restore": False,
     "settings": {"compositor": False, "gamemode": True, "fps_cap": 0, "vsync": False, "gpu_watts": None,
                  "power_plan": "performance"}},
    {"id": "smooth", "name": "Max smoothness", "colour": "#a855f7", "icon": "presets.smooth", "restore": False,
     "settings": {"compositor": False, "gamemode": True, "fps_cap": "auto", "vsync": True, "gpu_watts": None,
                  "power_plan": None}},
    {"id": "normal", "name": "Normal", "colour": "#ffffff", "icon": "presets.normal", "restore": True,
     "settings": {}},
]
json.dump({"presets": legacy_presets}, open(os.path.join(cfg_dir, "settings.json"), "w"))
rc, out, err = run_json(menv, "--list", "--json")
t.eq((rc, out["presets"][0]["settings"]["gamemode"], out["presets"][1]["settings"]["gamemode"]),
     (0, None, None), "unmodified legacy max-fps & smooth migrate gamemode=True -> None on load")
custom_presets = json.loads(json.dumps(legacy_presets))
custom_presets[0]["settings"]["fps_cap"] = 144
json.dump({"presets": custom_presets}, open(os.path.join(cfg_dir, "settings.json"), "w"))
rc, out, err = run_json(menv, "--list", "--json")
t.eq((rc, out["presets"][0]["settings"]["gamemode"], out["presets"][1]["settings"]["gamemode"]),
     (0, True, None), "customized legacy max-fps preserves gamemode=True while unmodified smooth migrates")
# Explicitly saving gamemode=True after decoupling preserves it via gamemode_decoupled marker
json.dump({"presets": legacy_presets, "gamemode_decoupled": True}, open(os.path.join(cfg_dir, "settings.json"), "w"))
rc, out, err = run_json(menv, "--list", "--json")
t.eq((rc, out["presets"][0]["settings"]["gamemode"], out["presets"][1]["settings"]["gamemode"]),
     (0, True, True), "saved post-migration gamemode=True is preserved")
for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_TEST"):
    genv = dict(env)
    genv[marker] = "1"
    rc_a, _, err_a = run(genv, "--apply", "max-fps")
    rc_s, _, err_s = run(genv, "--set", "auto_fps_sync=false")
    rc_f, out_f, _ = run_json(genv, "--sync-fps", "60")
    t.ok(rc_a == 1 and rc_s == 1 and rc_f == 1 and out_f and out_f.get("refused"),
         f"M-110: {marker} refused across --apply, --set, and --sync-fps", (rc_a, rc_s, rc_f, out_f))

shutil.rmtree(BASE, ignore_errors=True)
sys.exit(t.finish())
