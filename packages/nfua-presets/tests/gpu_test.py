"""Graphics cards other than NVIDIA's: card detection on stand-in sysfs / proc trees
($NFUA_GPU_ROOT, the shared layout), the OpenGL V-Sync variable per driver, the power limit only
with NVIDIA's driver ("not on this GPU" elsewhere), the card that renders a game on hybrid PCs,
every built-in preset applied and put back on each tree, and the NVIDIA case byte-identical to the
version before this change (run through nfua_noscreen; every write in a fake home)."""
import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_presets import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
import gpu_trees  # noqa: E402
import standins  # noqa: E402
from nfua_presets import gpu, kvfile, levers  # noqa: E402

BASELINE = "8571072"        # the last commit before per-card levers: NVIDIA must behave exactly like it
t = Checks("gpu")
BASE = tempfile.mkdtemp(prefix="nfua-presets-gpu-")
RUN = os.path.join(HERE, "run.py")
ENVD = ".config/environment.d/proton-fps-limit.conf"
US = ".steam/debian-installation/compatibilitytools.d/GE-Proton-test/user_settings.py"
MH = ".config/MangoHud/MangoHud.conf"
REAL_ENVD = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config/environment.d")


def real_envd():
    out = {}
    for d, _s, fs in os.walk(REAL_ENVD):
        for f in fs:
            p = os.path.join(d, f)
            try:
                out[p] = hashlib.sha256(open(p, "rb").read()).hexdigest()
            except OSError as e:
                out[p] = e.__class__.__name__
    return out


REAL_BEFORE = real_envd()


def fresh(name, gpu_name, presets=None):
    top = os.path.join(BASE, name)
    os.makedirs(top)
    env = standins.make(top, gpu=gpu_name)
    if presets is not None:
        os.makedirs(os.path.join(top, "home/.config/nfua/presets"))
        json.dump({"presets": presets}, open(os.path.join(top, "home/.config/nfua/presets/settings.json"), "w"))
    return top, env


def run_json(env, *args, run=RUN):
    p = subprocess.run([sys.executable, run, *args], env=env, capture_output=True, text=True, timeout=60)
    try:
        return p.returncode, json.loads(p.stdout), p.stderr
    except ValueError:
        return p.returncode, None, p.stdout + p.stderr


def envd(top):
    return kvfile.read(os.path.join(top, "home", ENVD))


# ---- detection ------------------------------------------------------------------------------
print("--", "detection")
trees = os.path.join(BASE, "trees")
os.makedirs(trees)
roots = {n: gpu_trees.make(trees, n) for n in gpu_trees.NAMES}
want = {"nvidia": ("nvidia", [("nvidia", "nvidia", True)]),
        "amd": ("mesa", [("amd", "amdgpu", True)]),
        "intel-i915": ("mesa", [("intel", "i915", True)]),
        "intel-xe": ("mesa", [("intel", "xe", True)]),
        "hybrid-intel-nvidia": ("hybrid", [("intel", "i915", True), ("nvidia", "nvidia", False)]),
        "hybrid-amd-nvidia": ("hybrid", [("amd", "amdgpu", True), ("nvidia", "nvidia", False)]),
        "hybrid-amd-amd": ("mesa", [("amd", "amdgpu", True), ("amd", "amdgpu", False)]),
        "none": ("none", []),
        "virtio": ("none", [("other", "virtio_gpu", True)]),
        "partial": ("mesa", [("amd", "amdgpu", False)])}
for n, (k, cs) in want.items():
    env = {"NFUA_GPU_ROOT": roots[n]}
    got = gpu.cards(env)
    t.eq([(c["vendor"], c["driver"], c["boot_vga"]) for c in got], cs, "%s: cards (connectors, renderD skipped)" % n)
    t.eq(gpu.kind(got), k, "%s: kind %s" % (n, k))
t.eq([c["card"] for c in gpu.cards({"NFUA_GPU_ROOT": roots["nvidia"]})], ["card1"], "nvidia stand-in: card1, no card0 assumed")
t.eq(gpu.cards({"NFUA_GPU_ROOT": roots["hybrid-amd-amd"]})[1]["name"], "Radeon dGPU", "product_name used as the name")
t.eq(gpu.cards({"NFUA_GPU_ROOT": roots["intel-i915"]})[0]["slot"], "0000:00:02.0", "PCI slot from uevent")
t.eq(gpu.cards({"NFUA_GPU_ROOT": os.path.join(BASE, "missing")}), [], "a missing root: no cards, no error")
real = gpu.cards({})
t.ok(isinstance(real, list) and gpu.kind(real) in ("nvidia", "mesa", "hybrid", "none"),
     "the real /sys reads without errors (this PC: %s)" % gpu.kind(real))

# ---- a sleeping card is never woken (audit H-09) ----------------------------------------------
OPENED = []                                   # paths opened / listed while recording


def _audit(event, args):
    if OPENED and OPENED[0] is True and event in ("open", "os.listdir", "os.scandir") and args and isinstance(args[0], str):
        OPENED.append(args[0])


sys.addaudithook(_audit)


def touched(fn):
    OPENED[:] = [True]
    try:
        return fn(), [os.path.realpath(p) for p in OPENED[1:]]
    finally:
        OPENED[:] = []


def woken(paths, dev):
    """Opened paths under the card's folder other than the wake-free ones."""
    dev = os.path.realpath(dev)
    card = os.path.dirname(dev)
    # wake-free: the PCI ids (vendor / device) and boot_vga are kept by the kernel, the drm folder is a
    # sysfs listing (the library looks for the render node there); none of them touches the card
    free = ("vendor", "device", "uevent", "boot_vga", "power/runtime_status", "drm")
    return [p for p in paths if p.startswith(card + os.sep) and p != dev
            and not (p.startswith(dev + os.sep) and os.path.relpath(p, dev) in free)]


def no_power(cs):
    """Card dicts without the library's raw runtime status ("power": None without the file)."""
    return [{k: v for k, v in c.items() if k != "power"} for c in cs]


def rstatus(r, n, value):
    with open(os.path.join(r, "sys/class/drm/card%d/device/power/runtime_status" % n), "w") as f:
        f.write(value + "\n")


r = gpu_trees.make(os.path.join(BASE, "asleep"), "hybrid-amd-amd")
dev1 = os.path.join(r, "sys/class/drm/card1/device")
os.makedirs(os.path.join(dev1, "power"))
rstatus(r, 1, "active")
cs, paths = touched(lambda: gpu.cards({"NFUA_GPU_ROOT": r}))
t.eq((cs[1]["name"], cs[1]["state"]), ("Radeon dGPU", ""), "awake dGPU (active): product_name read as before")
t.ok(os.path.join(os.path.realpath(dev1), "product_name") in paths, "awake: the recorder sees product_name opened")
for value, want in (("suspended", "powered down"), ("suspending", "powered down"), ("error", "unavailable")):
    rstatus(r, 1, value)
    cs, paths = touched(lambda: gpu.cards({"NFUA_GPU_ROOT": r}))
    t.eq((cs[1]["name"], cs[1]["state"], cs[1]["usable"], cs[0]["state"]), ("Radeon dGPU", want, True, ""),
         "dGPU %s: last known name, state %s, still a card the presets know" % (value, want))
    t.eq(woken(paths, dev1), [], "dGPU %s: product_name not opened (only wake-free files)" % value)
    ctx = levers.Ctx({"NFUA_GPU_ROOT": r, "HOME": BASE})
    (keys, (card, _why)), paths = touched(lambda: (ctx.gl_sync_keys(), gpu.render_card(ctx.gpu_cards(), [], ctx.env)))
    t.eq((keys, card["slot"]), (["vblank_mode"], "0000:03:00.0"), "dGPU %s: levers and the game card as before" % value)
    t.eq(woken(paths, dev1), [], "dGPU %s: the levers wake nothing" % value)
r2 = gpu_trees.make(os.path.join(BASE, "asleep-boot"), "hybrid-amd-amd")
os.makedirs(os.path.join(r2, "sys/class/drm/card1/device/power"))
rstatus(r2, 1, "suspended")
cs, paths = touched(lambda: gpu.cards({"NFUA_GPU_ROOT": r2}))
t.eq((cs[1]["name"], cs[1].get("state")), ("AMD Radeon graphics", "powered down"), "asleep since boot: the maker's name")
t.eq(woken(paths, os.path.join(r2, "sys/class/drm/card1/device")), [], "asleep since boot: nothing woken")
rstatus(r2, 1, "active")
t.eq(gpu.cards({"NFUA_GPU_ROOT": r2})[1]["name"], "Radeon dGPU", "awake again: product_name is read")
r3 = gpu_trees.make(os.path.join(BASE, "active-nvidia"), "nvidia")
before = no_power(gpu.cards({"NFUA_GPU_ROOT": r3}))
os.makedirs(os.path.join(r3, "sys/class/drm/card1/device/power"))
rstatus(r3, 1, "active")
t.eq(no_power(gpu.cards({"NFUA_GPU_ROOT": r3})), before, "NVIDIA card with runtime_status active: identical card list")
t.eq([c["power"] for c in gpu.cards({"NFUA_GPU_ROOT": r3})], ["active"], "the library's card dict carries the raw runtime status")

for n, keys in (("nvidia", ["__GL_SYNC_TO_VBLANK"]), ("amd", ["vblank_mode"]), ("intel-i915", ["vblank_mode"]),
                ("intel-xe", ["vblank_mode"]), ("hybrid-intel-nvidia", ["__GL_SYNC_TO_VBLANK", "vblank_mode"]),
                ("hybrid-amd-nvidia", ["__GL_SYNC_TO_VBLANK", "vblank_mode"]), ("hybrid-amd-amd", ["vblank_mode"]),
                ("none", ["vblank_mode"]), ("virtio", ["vblank_mode"]), ("partial", ["vblank_mode"])):
    t.eq(levers.Ctx({"NFUA_GPU_ROOT": roots[n], "HOME": BASE}).gl_sync_keys(), keys, "%s: OpenGL V-Sync keys" % n)

# the card that renders a game (hybrid laptops: iGPU drives the desktop, the dGPU renders via PRIME)
for n, ig in (("hybrid-intel-nvidia", "0000:00:02.0"), ("hybrid-amd-nvidia", "0000:05:00.0")):
    r = roots[n]
    cs = gpu.cards({"NFUA_GPU_ROOT": r})
    c, why = gpu.render_card(cs, [], {"NFUA_GPU_ROOT": r})
    t.eq((c["driver"], c["boot_vga"]), ("nvidia", False), "%s: no game running: games go to the NVIDIA dGPU" % n)
    gpu_trees.game(r, 4101, slot=ig)
    c, why = gpu.render_card(cs, [4101], {"NFUA_GPU_ROOT": r})
    t.eq((c["slot"], why), (ig, "the running game uses it"), "%s: a game on the iGPU (fdinfo)" % n)
    gpu_trees.game(r, 4102, slot="0000:01:00.0")
    t.eq(gpu.render_card(cs, [4102], {"NFUA_GPU_ROOT": r})[0]["driver"], "nvidia", "%s: a game on the dGPU (fdinfo)" % n)
    gpu_trees.game(r, 4103, env={"__NV_PRIME_RENDER_OFFLOAD": "1", "__GLX_VENDOR_LIBRARY_NAME": "nvidia"})
    t.eq(gpu.render_card(cs, [4103], {"NFUA_GPU_ROOT": r})[0]["driver"], "nvidia",
         "%s: __NV_PRIME_RENDER_OFFLOAD=1 in the game's environment" % n)
    gpu_trees.game(r, 4104, env={"HOME": "/home/jdoe"})
    t.eq(gpu.render_card(cs, [4104], {"NFUA_GPU_ROOT": r})[0]["slot"], ig,
         "%s: a game with no offload: the desktop's card" % n)
r = roots["hybrid-amd-amd"]
cs = gpu.cards({"NFUA_GPU_ROOT": r})
gpu_trees.game(r, 4201, env={"DRI_PRIME": "pci-0000_03_00_0"})
t.eq(gpu.render_card(cs, [4201], {"NFUA_GPU_ROOT": r})[0]["name"], "Radeon dGPU", "DRI_PRIME=pci-... picks that slot")
gpu_trees.game(r, 4202, env={"DRI_PRIME": "1"})
t.eq(gpu.render_card(cs, [4202], {"NFUA_GPU_ROOT": r})[0]["name"], "Radeon dGPU", "DRI_PRIME=1: the non-desktop card")
t.eq(gpu.render_card([], [], {})[0], None, "no card: none, no error")

# ---- one reader: nfua_common.gpu (audit H-41) -----------------------------------------------------
from nfua_common import gpu as libgpu  # noqa: E402
t.ok(gpu.cards is libgpu.cards and gpu.usable is libgpu.real_gpus and gpu.nvidia is libgpu.nvidia_cards
     and gpu.mesa is libgpu.mesa_cards and gpu.kind is libgpu.driver_family,
     "cards / usable (= real_gpus) / nvidia / mesa / kind (= driver_family): nfua_common.gpu's own functions (0.2.36)")
from nfua_presets import wire  # noqa: E402
t.eq((wire.LIBRARY, libgpu.__name__), ("0.2.36", "nfua_common.gpu"), "the presets need nfua_common 0.2.36")
# a plain display chip (a server's management chip, a USB dock) next to one real GPU: not a second card
for n, k, keys, only in (("bmc-nvidia", "nvidia", ["__GL_SYNC_TO_VBLANK"], "nvidia"), ("dock-amd", "mesa", ["vblank_mode"], "amdgpu")):
    rx = gpu_trees.make(os.path.join(BASE, "h41x"), n)
    ex = {"NFUA_GPU_ROOT": rx, "HOME": BASE}
    cs = gpu.cards(ex)
    ctx = levers.Ctx(ex)
    t.eq((len(libgpu.usable(cs)), [c["driver"] for c in gpu.usable(cs)], gpu.kind(cs), ctx.gl_sync_keys()), (2, [only], k, keys),
         "%s: the chip is no graphics processor: kind %s, OpenGL keys %s" % (n, k, keys))
    gpu_trees.game(rx, 4401)
    t.eq(gpu.render_card(cs, [4401], ex), (gpu.usable(cs)[0], "the only graphics card"), "%s: games render on the one real GPU" % n)
src = open(gpu.__file__).read()
t.eq([w for w in ("sys/class/drm", "product_name", "\"proc\"", "runtime_status", "os.listdir", "open(") if w in src], [],
     "nfua_presets/gpu.py reads no card file of its own (no vendored copy)")
t.eq(gpu.kind(libgpu.cards({"NFUA_GPU_ROOT": roots["hybrid-amd-amd"]})), "mesa",
     "APU + Radeon card: the presets' kind stays mesa (the library's maker kind would say hybrid)")
t.eq([c["driver"] for c in gpu.cards({"NFUA_SYSROOT": roots["amd"]})], ["amdgpu"],
     "without $NFUA_GPU_ROOT: the profile's $NFUA_SYSROOT tree (the library's second root variable)")
t.eq(libgpu.root({"NFUA_GPU_ROOT": roots["amd"], "NFUA_SYSROOT": "/nonexistent"}), roots["amd"], "$NFUA_GPU_ROOT wins")
r = gpu_trees.make(os.path.join(BASE, "h41"), "hybrid-amd-amd")
for n, dev_id in ((0, "0x1638"), (1, "0x73bf")):
    with open(os.path.join(r, "sys/class/drm/card%d/device/device" % n), "w") as f:
        f.write(dev_id + "\n")
cs = gpu.cards({"NFUA_GPU_ROOT": r})
gpu_trees.game(r, 4301, env={"DRI_PRIME": "1002:1638"})
t.eq(gpu.render_card(cs, [4301], {"NFUA_GPU_ROOT": r}), (cs[0], "the running game is offloaded to it"),
     "DRI_PRIME=vendor:device picks the card with that id (the old copy took any non-desktop card)")
gpu_trees.game(r, 4302, slot="0000:03:00.0")
fd = os.path.join(r, "proc/4302/fdinfo")
for name in os.listdir(fd):
    txt = open(os.path.join(fd, name)).read().replace("drm-client-id:\t17\n", "")
    open(os.path.join(fd, name), "w").write(txt)
t.eq(gpu.render_card(cs, [4302], {"NFUA_GPU_ROOT": r}),
     (cs[0], "the running game is not offloaded: it uses the desktop's card"),
     "an fdinfo entry without drm-client-id is not a client (the library's rule)")
t.eq(gpu.render_card(cs[1:], [4302], {"NFUA_GPU_ROOT": r}), (cs[1], "the only graphics card"), "one card: the only one")

# ---- NVIDIA: exactly as before (the baseline commit run side by side) -------------------------
print("--", "nvidia unchanged")
old = os.path.join(BASE, "baseline")
os.makedirs(old)
# the harness runs a commit export without .git: read the baseline from the project's repo (read only)
apps = [os.environ.get("NFUA_APPS_DIR")] + [
    os.path.dirname(HERE), os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude")]
repos = [HERE] + [os.path.join(a, n) for a in apps if a for n in ("nfua-presets-dev", "nfua-presets")]
ar = None
for repo in repos:
    if not os.path.exists(os.path.join(repo, ".git")):
        continue
    ar = subprocess.run("git -C '%s' archive %s run.py nfua_presets | tar -x -C '%s'" % (repo, BASELINE, old),
                        shell=True, capture_output=True, text=True, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    if ar.returncode == 0:
        break
t.ok(ar is not None and ar.returncode == 0, "baseline %s exported from git" % BASELINE, ar and ar.stderr)
OLD_RUN = os.path.join(old, "run.py")
GPU_PRESET = {"name": "Smooth 200 W", "settings": {"gamemode": True, "fps_cap": "auto", "vsync": True,
                                                   "gpu_watts": 200, "power_plan": "performance"}}


def norm(obj, top):
    out = obj
    # Intentional deltas from BASELINE (8571072): power_plan, window_effects, decoupled gamemode, and Hz - 3 auto cap
    if isinstance(out, dict) and isinstance(out.get("steps"), list):
        out = dict(out, steps=[st for st in out["steps"]
                               if st.get("setting") not in ("power_plan", "window_effects", "gamemode")])
    s = json.dumps(out, sort_keys=True, default=str).replace(top, "TOP")
    s = re.sub(r'"(at|applied_at|taken_at)": [0-9.]+', r'"\1": 0', s)
    s = s.replace("refresh rate - 4 (156)", "AUTO_CAP_TEXT").replace("refresh rate - 3 (157)", "AUTO_CAP_TEXT")
    s = s.replace('"156"', '"AUTO_CAP"').replace('"157"', '"AUTO_CAP"')
    # Max beauty's own description changed on purpose (see-through only while dragged, 2026-11-20);
    # the NVIDIA levers stay byte-identical
    for text in ("glass 80 % moving \u00b7 90 % inactive \u00b7 contents while dragging",
                 "see-through while dragging \u00b7 window contents while dragging"):
        s = s.replace(json.dumps(text)[1:-1], "MAX-BEAUTY-TEXT")
    # environment.d no longer gets the frame cap / DXVK_CONFIG (2026-11-20) or OpenGL sync keys (2026-12-01, P1-28):
    # the sign-in / launch-wrapper "when", file counts and the environment.d path in "files" are not compared
    s = s.replace(', "programs started after the next sign-in (environment.d)"', "")
    s = s.replace(', "games started from now on (launch wrapper)"', "")
    # the wheel's new per-preset fields (2026-11-20, configurator): not in the baseline
    s = re.sub(r'"icon_file": null, ', "", s)
    s = re.sub(r', "show_text": true', "", s)
    s = re.sub(r'\d+ file\(s\) (changed|put back)', r'N file(s) \1', s)
    s = re.sub(r'"TOP/home/\.config/environment\.d/proton-fps-limit\.conf",? ?', "", s)
    s = s.replace(', ]', ']')
    return s


def norm_tree(tree):
    """The files after a step; environment.d without the lines it no longer gets (and without an
    environment.d left with only its comment), compared apart in the per-card checks."""
    out = dict(tree)
    if ENVD in out:
        out[ENVD] = "\n".join(l for l in out[ENVD].split("\n")
                              if not re.match(r"(%s)=" % "|".join(levers.ENVD_RETIRE), l))
    for k in (US, MH):
        if k in out:
            out[k] = re.sub(r'\b(156|157)\b', 'AUTO_CAP', out[k])
    return out


results = {}
for side, runpy in (("new", RUN), ("old", OLD_RUN)):
    top, env = fresh("nv-" + side, "nvidia")
    env = dict(env)
    seq = []
    for args in (("--apply", "smooth", "--plan"), ("--apply", "smooth", "--quiet")):
        rc, out, err = run_json(env, *args, run=runpy)
        seq.append((rc, norm(out, top)))
        if "--plan" not in args:
            seq.append(("tree", norm_tree({k: v.decode() for k, v in standins.tree(top).items()})))
            if side == "new":
                t.eq(kvfile.read(os.path.join(top, "home", US), "py").get("DXVK_FRAME_RATE"), "157",
                     "nvidia new: smooth writes 157 (160 Hz - 3)")
    rc, out, err = run_json(env, "--restore", "--quiet", run=runpy)
    seq.append((rc, norm(out, top)))
    seq.append(("tree", norm_tree({k: v.decode() for k, v in standins.tree(top).items()})))
    _BEAUTY_PROPS = {"/general/move_opacity", "/general/resize_opacity", "/general/inactive_opacity",
                     "/general/frame_opacity", "/general/box_move", "/general/box_resize"}
    seq.append(("calls", [c for c in standins.calls(top)
                          if c != ["nfua-power", "--plan"] and c[0] != "nfua-gamemode"
                          and not (len(c) >= 5 and c[0] == "xfconf-query" and c[4] in _BEAUTY_PROPS)]))
    if side == "new":
        t.eq([c for c in standins.calls(top) if c[0] == "nfua-gamemode" and c[1:2] != ["--status"]], [],
             "nvidia new: smooth leaves Game Mode untouched (read-only status check allowed)")
    results[side] = seq
names = ["--plan smooth", "apply Max smoothness", "files after Max smoothness",
         "Normal", "files after Normal", "stand-in calls"]
for i, label in enumerate(names):
    t.eq(results["new"][i], results["old"][i], "nvidia: %s identical to %s" % (label, BASELINE))
rc_ge, ge, _ = run_json(env, "--game-env", "--json")
t.eq((rc_ge, ge), (0, {}), "nvidia: Normal restores per-game V-Sync env to empty")

# ---- every other tree: built-in presets apply and are put back ------------------------------
print("--", "per card")
EXPECT = {"amd": {"vblank_mode"}, "intel-i915": {"vblank_mode"}, "intel-xe": {"vblank_mode"},
          "hybrid-intel-nvidia": {"vblank_mode", "__GL_SYNC_TO_VBLANK"},
          "hybrid-amd-nvidia": {"vblank_mode", "__GL_SYNC_TO_VBLANK"},
          "hybrid-amd-amd": {"vblank_mode"}, "none": {"vblank_mode"}, "virtio": {"vblank_mode"},
          "partial": {"vblank_mode"}}
from nfua_presets import store  # noqa: E402
DEFAULT_LIST = [dict(p) for p in store.DEFAULTS] + [GPU_PRESET]
for n, keys in EXPECT.items():
    has_nv = "__GL_SYNC_TO_VBLANK" in keys
    top, env = fresh("c-" + n, n, DEFAULT_LIST)
    orig = standins.tree(top)
    rc, out, err = run_json(env, "--list", "--json")
    t.eq(rc, 0, "%s: --list --json" % n, err[-300:])
    plans = {p["id"]: {s["setting"]: s for s in p["plan"]} for p in out["presets"]}
    gp = plans["smooth-200-w"]["gpu_watts"] if "smooth-200-w" in plans else \
        {s["setting"]: s for s in out["presets"][-1]["plan"]}["gpu_watts"]
    if has_nv:
        t.ok(gp["available"] is False and "not available yet" in " ".join(gp["notes"]),
             "%s: power limit kept for the NVIDIA dGPU (no helper here: not available yet)" % n)
    else:
        t.ok(gp["available"] is False and levers.NOT_GPU in " ".join(gp["notes"]),
             "%s: power limit 'not on this GPU' in the plan" % n, json.dumps(gp))
    vs = plans["smooth"]["vsync"]
    t.ok(vs["available"] and any("vblank_mode" in x for x in vs["notes"]), "%s: V-Sync plan names Mesa's vblank_mode" % n,
         json.dumps(vs["notes"]))
    if n.startswith("hybrid"):
        t.ok(any(x.startswith("games render on ") for x in vs["notes"]), "%s: the plan names the rendering card" % n,
             json.dumps(vs["notes"]))
    t.eq(out["now"]["gpu_watts"], None, "%s: no power limit read" % n)
    for pid, gm in (("max-fps", "0"), ("smooth", "3")):
        rc, res, err = run_json(env, "--apply", pid, "--quiet")
        t.eq((rc, res and res["ok"]), (0, True), "%s: %s applies cleanly" % (n, pid), err[-300:] + json.dumps(res)[-300:])
        e = envd(top)
        t.eq({k for k in ("vblank_mode", "__GL_SYNC_TO_VBLANK") if k in e}, set(),
             "%s: %s: P1-28 no OpenGL keys in environment.d" % (n, pid))
        rc_ge, ge, _ = run_json(env, "--game-env", "--json")
        t.eq((rc_ge, set(ge.keys())), (0, keys), "%s: %s: per-game OpenGL keys via --game-env" % (n, pid))
        t.eq(ge.get("vblank_mode"), gm, "%s: %s: vblank_mode=%s" % (n, pid, gm))
        if has_nv:
            t.eq(ge.get("__GL_SYNC_TO_VBLANK"), "0" if gm == "0" else "1", "%s: %s: __GL_SYNC_TO_VBLANK too" % (n, pid))
        t.eq(e.get("DXVK_CONFIG"), None, "%s: %s: no DXVK_CONFIG in environment.d" % (n, pid))
        u = kvfile.read(os.path.join(top, "home", US), "py")
        t.eq(u.get("DXVK_CONFIG"), "dxgi.syncInterval=%s;d3d9.presentInterval=%s" % ((gm != "0") * 1, (gm != "0") * 1),
             "%s: %s: DXVK / VKD3D sync keys in user_settings.py" % (n, pid))
        m = kvfile.read(os.path.join(top, "home", MH))
        t.eq(m.get("vsync"), "3" if gm == "3" else "1", "%s: %s: MangoHud vsync kept" % (n, pid))
    rc, res, err = run_json(env, "--apply", "smooth 200 w", "--quiet")
    st = {s["setting"]: s for s in res["steps"]}
    t.eq(rc, 0, "%s: a preset with a power limit still applies (exit 0)" % n)
    if not has_nv:
        t.ok(st["gpu_watts"]["ok"] is None and levers.NOT_GPU in st["gpu_watts"]["detail"],
             "%s: power limit skipped: not on this GPU" % n, json.dumps(st["gpu_watts"]))
    t.ok(st["power_plan"]["ok"] and st["vsync"]["ok"] and st["fps_cap"]["ok"], "%s: the rest applied" % n)
    rc, res, err = run_json(env, "--restore", "--quiet")
    now = standins.tree(top)
    t.eq((rc, norm_tree({ENVD: now.get(ENVD, b"").decode()})[ENVD], now.get(US), MH in now),
         (0, norm_tree({ENVD: orig[ENVD].decode()})[ENVD], orig[US], False),
         "%s: Normal removes the keys it wrote (user_settings byte-identical; environment.d minus the old cap)" % n)

# ---- hybrid laptops with the power-limit helper: the NVIDIA card is the target -------------------
print("--", "hybrid helper")
for n in ("hybrid-intel-nvidia", "hybrid-amd-nvidia", "amd"):
    top, env = fresh("h-" + n, n, [{"name": "Cap GPU", "settings": {"gpu_watts": 200}}, {"name": "Back", "restore": True}])
    conf = os.path.join(top, "bus.conf")
    open(conf, "w").write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
                          '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd"><busconfig><type>session</type>'
                          '<listen>unix:path=%s</listen><auth>EXTERNAL</auth><policy context="default">'
                          '<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/>'
                          '</policy></busconfig>' % os.path.join(top, "bus"))
    procs = [subprocess.Popen(["dbus-daemon", "--config-file=" + conf, "--nofork", "--nopidfile"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
    addr = "unix:path=" + os.path.join(top, "bus")
    try:
        for _ in range(100):
            if os.path.exists(os.path.join(top, "bus")):
                break
            time.sleep(0.05)
        procs.append(subprocess.Popen([sys.executable, os.path.join(HERE, "tests", "gpu_standin.py"), addr, top]))
        for _ in range(100):
            if os.path.exists(os.path.join(top, "gpu-ready")):
                break
            time.sleep(0.05)
        genv = dict(env, NFUA_PRESETS_GPU_BUS=addr)
        rc, out, err = run_json(genv, "--apply", "cap gpu", "--plan")
        s = out["steps"][0]
        log = os.path.join(top, "gpu-calls.log")
        if n == "amd":
            t.ok(not s["available"] and levers.NOT_GPU in " ".join(s["notes"]),
                 "amd with a power-limit helper present: still not on this GPU")
            rc, out, err = run_json(genv, "--apply", "cap gpu", "--quiet")
            t.ok(rc == 0 and not os.path.exists(log), "amd: the helper is never called")
            continue
        t.ok(s["available"] and any("NVIDIA graphics, the card that renders games" in x for x in s["notes"]),
             "%s: the power limit targets the NVIDIA dGPU that renders games" % n, json.dumps(s["notes"]))
        # a game running on the iGPU: the plan says the limit does not reach it
        ig = gpu.cards(genv)[0]
        gpu_trees.game(genv["NFUA_GPU_ROOT"], 5101, slot=ig["slot"])
        gm = json.load(open(os.path.join(top, "nfua-gamemode.json"))) if os.path.exists(
            os.path.join(top, "nfua-gamemode.json")) else dict(standins.INITIAL["nfua-gamemode"])
        gm["game_pids"] = [5101]
        json.dump(gm, open(os.path.join(top, "nfua-gamemode.json"), "w"))
        rc, out, err = run_json(genv, "--apply", "cap gpu", "--plan")
        t.ok(any("games render on %s now" % ig["name"] in x for x in out["steps"][0]["notes"]),
             "%s: a game on the iGPU is named in the plan" % n, json.dumps(out["steps"][0]["notes"]))
        gm["game_pids"] = []
        json.dump(gm, open(os.path.join(top, "nfua-gamemode.json"), "w"))
        rc, out, err = run_json(genv, "--apply", "cap gpu", "--quiet")
        calls = [json.loads(l) for l in open(log)] if os.path.exists(log) else []
        t.eq((rc, calls), (0, [["SetPowerLimit", 200]]), "%s: SetPowerLimit(200) through the helper" % n)
        rc, out, err = run_json(genv, "--restore", "--quiet")
        calls = [json.loads(l) for l in open(log)]
        t.eq(calls[-1], ["SetPowerLimit", 240], "%s: Normal puts 240 W back" % n)
    finally:
        for p in procs:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()

t.eq(real_envd(), REAL_BEFORE, "the real ~/.config/environment.d is unchanged")
shutil.rmtree(BASE, ignore_errors=True)
sys.exit(t.finish())
