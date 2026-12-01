#!/usr/bin/env python3
"""Hardening batch 3 (audit 2026-11-25), no screen, stand-ins only (run by tests/all.sh):

  H-34  display: metamode display names of every form (HDMI-A-1, DP-1-1, DP-0.1), the read-back check of a mode
        change looks only at the changed display's entry (two monitors), the readout of an Intel / AMD computer
        (the xrandr path) starts no nvidia-settings past the one backend probe and names the card by its own
        name, no vendor prefix in the driver line (the GPU helper's card choice is in tests/gpu_test.py)
  H-37  battery: a controller that makes its numbers up (cycle_count 0 and full == design, energy or charge
        pair): no time to full, "Health: Unknown"; the same rule as the taskbar's battery part
  H-39  fonts by role: no font family written in Settings' code, every window's style sheet takes the families
        of nfua_common.fonts; the left-out Control Panel items carry no banned word

Never the real tools, screen, driver, batteries or font files: every tool is a stand-in in this test's own folder,
$NFUA_SETTINGS_CALLS makes Settings refuse anything outside it, HOME / XDG folders are the test's own.
"""
import ast
import glob
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
assert os.environ.get("NFUA_HARNESS"), "run through tests/all.sh"
T = tempfile.mkdtemp(prefix="nfua-settings-hardening3-")
W = os.path.join(T, "w")
os.makedirs(os.path.join(W, "bin"))
CALLS = os.path.join(W, "calls.log")
os.environ.update(W=W, NFUA_SETTINGS_CALLS=CALLS, HOME=os.path.join(W, "home"),
                  XDG_CONFIG_HOME=os.path.join(W, "home", ".config"), XDG_DATA_HOME=os.path.join(W, "home", ".local", "share"),
                  XDG_RUNTIME_DIR=os.path.join(T, "run"),
                  PATH=os.path.join(W, "bin") + ":" + os.environ.get("PATH", ""))
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
for k in ("DISPLAY", "WAYLAND_DISPLAY", "NFUA_SHELL_FONT_ROLES_FILE"):
    os.environ.pop(k, None)
os.makedirs(os.environ["XDG_CONFIG_HOME"])
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (the library on sys.path)
from nfua_common import brand  # noqa: E402
from nfua_common.testing import gpu as fakegpu  # noqa: E402
import fixtures  # noqa: E402
import battery  # noqa: E402
if not hasattr(battery, "health"):                     # (a run without the fix fails, not crashes)
    battery.health = lambda: "no health line"
import display  # noqa: E402
import displaypage  # noqa: E402  (Qt classes are only defined, no window)
from model import SetError  # noqa: E402

fails = checks = 0
TOK = display.TOKEN


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


def calls():
    try:
        with open(CALLS) as f:
            return f.read().splitlines()
    except OSError:
        return []


def reset_calls():
    open(CALLS, "w").close()


def state():
    with open(W + "/display.json") as f:
        return json.load(f)


def save(st):
    with open(W + "/display.json", "w") as f:
        json.dump(st, f)


def meta_now():
    return state()["nv"]["CurrentMetaMode"].split("::", 1)[1].strip()


def entry(dpy, w, h, r, x, y):
    return "%s: %dx%d_%d @%dx%d +%d+%d {ViewPortIn=%dx%d, ViewPortOut=%dx%d+0+0, %s}" % (dpy, w, h, r, w, h, x, y, w, h,
                                                                                          w, h, TOK)


def screens(outs, meta, **more):
    """The stand-in driver with several screens (tests/fakedisplay.py): outs = [(name, modes, mode, (x, y))]."""
    st = json.loads(json.dumps(fixtures.DISPLAY))
    st["outputs"] = [{"output": n, "name": "MON %d" % i, "range": [48, 144], "modes": m, "mode": cur, "pos": list(pos)}
                     for i, (n, m, cur, pos) in enumerate(outs)]
    st["primary"] = outs[0][0]
    st["nv"]["CurrentMetaMode"] = "id=70, switchable=yes, source=xconfig :: " + meta
    st.update(more)
    save(st)


def run_change(new, output):
    """guarded_set_mode, then "kept" for the helper; (error text or None, the helper's result)."""
    try:
        f = display.guarded_set_mode(new, seconds=8, output=output)
    except SetError as e:
        return str(e), None
    display.guard_answer(f, "kept")
    return None, display.guard_result(f, 20)


try:
    fixtures.seed_display(W)
    roots = os.path.join(T, "gpu")
    _built = {}

    def gpu_root(profile):
        if profile not in _built:
            _built[profile] = fakegpu.build(roots, profile)
        return _built[profile]
    os.environ["NFUA_GPU_ROOT"] = gpu_root("nvidia")

    # ================================================================ H-34: display names of every form
    for text, want in (("HDMI-A-1: 1920x1080_60 @1920x1080 +0+0 {%s}" % TOK, "HDMI-A-1"),
                       ("DP-1-1: 2560x1440_144 @2560x1440 +0+0 {%s}" % TOK, "DP-1-1"),
                       ("DP-0.1: 3840x2160_60 @3840x2160 +0+0 {%s}" % TOK, "DP-0.1"),
                       ("  DPY-0 : 3840x2160_160 @3840x2160 +0+0 {%s}" % TOK, "DPY-0"),
                       ("HDMI-0: nvidia-auto-select +0+0", "HDMI-0"),
                       ("nvidia-auto-select +0+0 {%s}" % TOK, None),
                       ("3840x2160_60 @3840x2160 +0+0", None)):
        got = display.metamode_dpy(text)
        check("metamode display name of %r" % text[:24], got == want, str(got))

    # ---- two monitors (DPY names): the driver leaves the changed display's entry as it was
    MODES_A = [[3840, 2160, 144.0], [3840, 2160, 60.0], [1920, 1080, 60.0]]
    MODES_B = [[3840, 2160, 60.0], [1920, 1080, 60.0]]
    META2 = entry("DPY-0", 3840, 2160, 144, 0, 0) + ", " + entry("DPY-1", 3840, 2160, 60, 3840, 0)
    screens([("HDMI-0", MODES_A, [3840, 2160, 144.0], (0, 0)), ("DP-0", MODES_B, [3840, 2160, 60.0], (3840, 0))], META2,
            meta_keep="DPY-0")
    err, res = run_change((3840, 2160, 60), "HDMI-0")
    check("two monitors: the main one did not take 60 Hz while the second runs 60 Hz: the check sees it (only the "
          "changed display's entry counts)", err is not None and "did not take 3840x2160_60" in err, str(err))
    check("... and the metamode before is in force again, both entries", meta_now() == META2, meta_now())
    st = state()
    st.pop("meta_keep")
    save(st)
    err, res = run_change((3840, 2160, 60), "HDMI-0")
    now = display.meta_entries(meta_now())
    check("two monitors, the driver takes it: only the main display's entry changed, the second verbatim",
          err is None and res == "kept" and now[0].startswith("DPY-0: 3840x2160_60 @3840x2160 +0+0")
          and now[1] == entry("DPY-1", 3840, 2160, 60, 3840, 0), "%s | %s" % (err, now))
    meta = meta_now()
    try:
        ok = display.check_metamode("3840x2160_60", {"DPY-1", "DP-0"}) == meta
    except (TypeError, SetError) as e:                 # (a run without the fix fails, not crashes)
        ok = repr(e)
    check("check_metamode with the second display's names: its own entry is checked", ok is True, str(ok))
    try:
        display.check_metamode("3840x2160_144", {"DPY-1", "DP-0"})
        check("check_metamode: a mode another display does not run is refused", False)
    except (SetError, TypeError) as e:
        check("check_metamode: a mode the named display does not run is refused", "did not take" in str(e), str(e))

    # ---- connector names with letters and sub-numbers (HDMI-A-1, DP-1-1) and an MST name (DP-0.1)
    MODES_C = [[2560, 1440, 144.0], [1920, 1080, 60.0]]
    META3 = entry("DP-1-1", 2560, 1440, 144, 0, 0) + ", " + entry("HDMI-A-1", 3840, 2160, 60, 2560, 0)
    screens([("DP-1-1", MODES_C, [2560, 1440, 144.0], (0, 0)), ("HDMI-A-1", MODES_B, [3840, 2160, 60.0], (2560, 0))], META3)
    check("the readout parses HDMI-A-1 and DP-1-1", [o["output"] for o in display.outputs()] == ["DP-1-1", "HDMI-A-1"]
          and [o["connection"] for o in display.outputs()] == ["DP", "HDMI-A"], str([(o["output"], o["connection"])
                                                                                    for o in display.outputs()]))
    err, res = run_change((1920, 1080, 60), "HDMI-A-1")
    now = display.meta_entries(meta_now())
    check("HDMI-A-1 to 1920x1080: its entry replaced at its own place, DP-1-1 verbatim", err is None and res == "kept"
          and now == [entry("DP-1-1", 2560, 1440, 144, 0, 0), entry("HDMI-A-1", 1920, 1080, 60, 2560, 0)],
          "%s | %s" % (err, now))
    err, res = run_change((1920, 1080, 60), "DP-1-1")
    now = display.meta_entries(meta_now())
    check("DP-1-1 to 1920x1080: the other display kept", err is None and now[0] == entry("DP-1-1", 1920, 1080, 60, 0, 0)
          and now[1] == entry("HDMI-A-1", 1920, 1080, 60, 2560, 0), "%s | %s" % (err, now))
    screens([("DP-0.1", MODES_A, [3840, 2160, 60.0], (0, 0))], entry("DP-0.1", 3840, 2160, 60, 0, 0))
    err, res = run_change((3840, 2160, 144), "DP-0.1")
    check("one display behind a hub (DP-0.1): the mode is set", err is None and res == "kept"
          and meta_now() == entry("DP-0.1", 3840, 2160, 144, 0, 0), "%s | %s" % (err, meta_now()))

    # ================================================================ H-34: Intel / AMD (the xrandr path) and a hybrid laptop
    def nv_settings_calls():
        return [c for c in calls() if c.startswith("nvidia-settings")]

    single = json.loads(json.dumps(fixtures.DISPLAY))
    single["output"] = "eDP-1"
    save(single)
    for profile, name, drv in (("intel-i915", "Intel graphics", "i915"), ("amd", "AMD Radeon graphics", "amdgpu")):
        os.environ["NFUA_GPU_ROOT"] = gpu_root(profile)
        reset_calls()
        d = display.read()
        lines = displaypage.lines(d)
        check("%s: the xrandr path, and not one nvidia-settings or nvidia-smi call" % profile, d["backend"] == "xrandr"
              and not [c for c in calls() if c.startswith(("nvidia-settings", "nvidia-smi"))], str(calls()))
        check("%s: the card by its own name, its own driver, no other vendor's prefix" % profile,
              lines.get("gpu") == name and lines.get("driver") == drv and lines.get("power") == displaypage.NA, str(lines))
    os.environ["NFUA_GPU_ROOT"] = gpu_root("hybrid-intel-nvidia")
    st = json.loads(json.dumps(fixtures.DISPLAY))
    st["output"] = "eDP-1"
    del st["nv"]["CurrentMetaMode"]                   # the NVIDIA card drives no X screen (render offload)
    save(st)
    reset_calls()
    d = display.read()
    lines = displaypage.lines(d)
    check("hybrid laptop, NVIDIA's driver loaded but no NVIDIA screen: the xrandr path, ONE nvidia-settings call (the "
          "probe), none of the 11 attribute reads", d["backend"] == "xrandr" and len(nv_settings_calls()) == 1,
          str(nv_settings_calls()))
    check("hybrid laptop: the desktop's card first, the other card named, the power cap with its card",
          lines.get("gpu") == "Intel graphics   ·   also: NVIDIA GeForce Test GPU" and lines.get("driver") == "i915"
          and lines.get("power", "").startswith("240 W   ·   NVIDIA GeForce Test GPU"), str(lines))
    os.environ["NFUA_GPU_ROOT"] = gpu_root("nvidia")
    save(fixtures.DISPLAY)
    reset_calls()
    lines = displaypage.lines(display.read())
    check("NVIDIA desktop: its own name, the driver as the system names it (no added prefix), the cap",
          lines.get("gpu") == "NVIDIA GeForce Test GPU" and lines.get("driver") == "nvidia 595.99.02"
          and lines.get("power", "").startswith("240 W"), str(lines))
    check("NVIDIA desktop: nvidia-smi asked once for every card (bus id first), never -i 0",
          [c for c in calls() if c.startswith("nvidia-smi")] and all(" -i 0" not in c and "pci.bus_id" in c
                                                                      for c in calls() if c.startswith("nvidia-smi")),
          str([c for c in calls() if c.startswith("nvidia-smi")]))

    # ================================================================ H-37: a battery controller that makes its numbers up
    BR = os.path.join(T, "battery")
    os.environ["NFUA_SETTINGS_ROOT"] = BR
    PS = BR + battery.PS

    def bat(name, **files):
        d = os.path.join(PS, name)
        if os.path.isdir(d):
            shutil.rmtree(d)
        for k, v in dict({"type": "Battery", "present": "1", "technology": "Li-ion", "manufacturer": "Stand-in maker",
                          "model_name": "Stand-in pack", "capacity_level": "Normal"}, **files).items():
            if v is not None:
                fixtures.w(os.path.join(d, k), "%s\n" % v)

    fixtures.w(PS + "/AC/type", "Mains\n")
    fixtures.w(PS + "/AC/online", "1\n")
    # shaped like the audit's laptop BAT0 (made up from its description): cycle_count 0, full == design, the charging
    # current low and jumpy; the old reader showed "9 h 6 min to full" here
    LYING = {"status": "Charging", "capacity": "52", "cycle_count": "0", "voltage_min_design": "11550000",
             "voltage_now": "12480000", "energy_full_design": "41040000", "energy_full": "41040000",
             "energy_now": "21530000", "power_now": "2144000"}
    bat("BAT0", **LYING)
    s = battery.state()
    check("lying controller: no time to full, health unknown, the level still shown", s["minutes"] is None
          and s.get("reliable") is False and s.get("health", 0) is None and s["level"] == 52, str(s))
    check("... the Charge line has no made-up time", battery.summary() == "52 %   charging", battery.summary())
    check("... Health: Unknown", battery.health() == "Health: Unknown", battery.health())
    bat("BAT0", **dict(LYING, status="Discharging", power_now="10760000"))
    s = battery.state()
    check("lying controller on battery: the time left is still shown (it does not use the made-up full capacity)",
          s["minutes"] == 120 and "2 h 0 min left" in battery.summary() and battery.health() == "Health: Unknown",
          "%s %s" % (s, battery.summary()))
    bat("BAT0", status="Charging", capacity="52", cycle_count="0", voltage_now="12480000", charge_full_design="3290000",
        charge_full="3290000", charge_now="1725000", current_now="172000")
    check("the charge_* pair: the same rule", battery.state()["minutes"] is None and battery.health() == "Health: Unknown",
          str(battery.state()))
    bat("BAT0", **dict(LYING, cycle_count="312", energy_full="36115200"))
    s = battery.state()
    check("an honest worn battery: time to full and its health", s.get("reliable") and s["minutes"] == 408
          and battery.health() == "Health: 88 %" and "6 h 48 min to full" in battery.summary(), "%s %s" % (s, battery.summary()))
    bat("BAT0", **dict(LYING, cycle_count=None))
    check("no cycle_count file: not taken as 0 (a new battery may really be at its design capacity)",
          battery.state().get("reliable") and battery.state()["minutes"] is not None and battery.health() == "Health: 100 %")
    bat("BAT0", **dict(LYING, energy_full="40200000"))
    check("cycle_count 0 with a full capacity below the design: believed", battery.state().get("reliable")
          and battery.health() == "Health: 98 %", battery.health())
    bat("BAT0", **dict(LYING, cycle_count="312", energy_full="36115200"))
    bat("BAT1", **LYING)
    s = battery.state()
    check("two batteries, one lying: no time to full and health unknown for the pair", s["minutes"] is None
          and battery.health() == "Health: Unknown", str(s))
    shutil.rmtree(os.path.join(PS, "BAT1"))
    bat("BAT0", **dict(LYING, energy_full_design=None))
    check("no design capacity: health unknown, the time to full kept (the rule needs both numbers)",
          battery.health() == "Health: Unknown" and battery.state()["minutes"] is not None)
    import pages.laptop as laptop  # noqa: E402
    items = [i for i in laptop.battery_page() if getattr(i, "key", None) == "battery.health"]
    check("the Battery page has the health line", len(items) == 1 and items[0].label == "Battery health",
          str([getattr(i, "key", None) for i in laptop.battery_page()]))
    os.environ.pop("NFUA_SETTINGS_ROOT")

    # ================================================================ H-39: fonts by role, plain words
    code = sorted(glob.glob(os.path.join(ROOT, "*.py")) + glob.glob(os.path.join(ROOT, "pages", "*.py"))
                  + glob.glob(os.path.join(ROOT, "service", "*.py")))
    literal = re.compile(r"""font-family:\s*['"](?!%\(font_|%s['"])|QFont\(\s*['"]|setFamily\(\s*['"]""")
    found = []
    for p in code:
        for n, line in enumerate(open(p, encoding="utf-8"), 1):
            if literal.search(line):
                found.append("%s:%d" % (os.path.relpath(p, ROOT), n))
    check("no font family name written in Settings' code (style sheets take %(font_ui)s / %(font_mono)s)", not found,
          str(found))
    import look  # noqa: E402
    from nfua_common import fonts  # noqa: E402
    getattr(look, "_FONTS", {}).clear()
    look.use("dark")
    check("the interface family is the library's ui role", look.K.get("font_ui") == (fonts.family("ui") or "sans-serif")
          and look.K.get("font_mono") == (fonts.family("mono") or "monospace"), "%s / %s" % (look.K.get("font_ui"),
                                                                                           look.K.get("font_mono")))
    roles = os.path.join(W, "font-roles.json")
    pick = next((f for f in ("DejaVu Sans", "Liberation Sans", "Noto Sans") if fonts.installed(f)), None)
    if pick and hasattr(look, "font"):
        with open(roles, "w") as f:
            json.dump({"ui": pick}, f)
        os.environ["NFUA_SHELL_FONT_ROLES_FILE"] = roles
        fonts.refresh()
        look._FONTS.clear()
        look.use("light")
        check("a family chosen for the ui role reaches every sheet (main, System, Control Panel, Mouse Properties, menus)",
              all(("font-family:'%s'" % pick) in sheet for sheet in (
                  __import__("app").SHEET % look.K, __import__("classic").STYLE % look.K,
                  __import__("controlpanel").STYLE % look.K, __import__("mouseprops").STYLE % look.K, look.menus())),
              pick)
        os.environ.pop("NFUA_SHELL_FONT_ROLES_FILE")
        look._FONTS.clear()
        look.use("dark")
    rules = brand.load(machine=False, local=False)
    import cpitems  # noqa: E402
    bad = [(n, r) for n, r in cpitems.LEFT_OUT if list(brand.terms_in(n + " " + r, rules))]
    check("left-out Control Panel items: plain words, no banned brand word", not bad, str(bad))
    docs = set()
    hits = []
    for p in code:
        tree = ast.parse(open(p, encoding="utf-8").read())
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body \
                    and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
                docs.add(id(n.body[0].value))
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and " " in n.value.strip():
                if any(not re.fullmatch(r"w(in)?(\d+|xp)", t) and (t != "windows" or part[:1].isupper())
                       for t, part in brand.terms_in(n.value, rules)):    # old command names are rebrand phase 4
                    hits.append("%s:%d %r" % (os.path.relpath(p, ROOT), n.lineno, n.value[:60]))
    allowed = [h for h in hits if os.path.basename(h.split(":")[0]) == "taskbarspec.py"]   # its filter of the taskbar's words
    check("no text in the code (a phrase, not an identifier) names another vendor's product", hits == allowed, str(hits))
finally:
    shutil.rmtree(T, ignore_errors=True)

print("hardening3: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.exit(1 if fails else 0)
