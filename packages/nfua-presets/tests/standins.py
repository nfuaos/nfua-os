"""A fake home for the tests: the files the presets change, and stand-in Game Mode / Power
Options / OSD / Desktop / taskbar / xfconf-query commands that only write into the test's own
folder (the stand-in xfconf-query keeps the xfwm4 keys in TOP/xfconf-query.json).

    env = standins.make(TOP)      # TOP: an empty folder of the test; returns the environment to use
    standins.calls(TOP)           # [argv lists] the stand-ins were called with
"""
import json
import os
import stat
import sys

ENVD = """# frame cap for Proton games (DX9-11: DXVK, DX12: VKD3D)
DXVK_FRAME_RATE=141
VKD3D_FRAME_RATE=141
"""
USER_SETTINGS = """#!/usr/bin/env python3

#Settings here will take effect for all games run in this Proton version.

user_settings = {
    #Logs are saved to $HOME/steam-<STEAM_GAME_ID>.log, overwriting any previous log with that name.
    "PROTON_LOG": "0",

    "DXVK_FRAME_RATE": "141",
    "VKD3D_FRAME_RATE": "141",
}
"""

STANDIN = r'''#!/usr/bin/python3
import json, os, sys
TOP = %(top)r
NAME = %(name)r
args = sys.argv[1:]
with open(os.path.join(TOP, "calls.log"), "a") as f:
    f.write(json.dumps([NAME] + args) + "\n")
state_file = os.path.join(TOP, NAME + ".json")
try:
    st = json.load(open(state_file))
except (OSError, ValueError):
    st = %(initial)s
def save():
    json.dump(st, open(state_file, "w"))
if NAME == "nfua-gamemode":
    if args == ["--status"]:
        print(json.dumps({"on": st["on"], "since": st.get("since") if st["on"] else None, "frozen": 0,
                          "game_running": bool(st.get("game_running") or st.get("game_pids")),
                          "game_pids": st.get("game_pids", [])})); sys.exit(0)
    if args in (["--on"], ["--off"]):
        if args[0] == "--on" and not st["on"]:
            import time; st["since"] = time.time()
        st["on"] = args[0] == "--on"; save(); sys.exit(0)
    if st.get("has_set", True) and args == ["--get", "cpu_mode"]:
        print(json.dumps(st.get("cpu_mode", "auto"))); sys.exit(0)
    if st.get("has_set", True) and len(args) == 2 and args[0] == "--set" and args[1].startswith("cpu_mode="):
        v = args[1].split("=", 1)[1]
        if v not in ("auto", "manual", "off"):
            sys.exit(1)
        st["cpu_mode"] = v; save(); print(json.dumps({"ok": True, "cpu_mode": v, "note": "applies when Game Mode turns on"})); sys.exit(0)
    sys.exit(2)
if NAME == "nfua-power":
    if args == ["--plan"]:
        print(json.dumps({"active": st["active"], "offered": st["offered"]})); sys.exit(0)
    if len(args) == 2 and args[0] == "--plan" and args[1] in st["offered"]:
        st["active"] = args[1]; save(); print(json.dumps({"active": st["active"]})); sys.exit(0)
    sys.exit(1)
if NAME == "nfua-osd":
    if args[:1] == ["text"]:
        sys.exit(0)
if NAME == "nfua-desktop":
    if not st.get("has_set"):
        print("unknown option", file=sys.stderr); sys.exit(2)
    if args[:1] == ["--get"] and len(args) == 2:
        print(json.dumps(st.get(args[1], ""))); sys.exit(0)
    if args[:1] == ["--set"]:
        for a in args[1:]:
            k, _, v = a.partition("=")
            st[k] = v
        save(); print(json.dumps({"ok": True})); sys.exit(0)
if NAME == "notify-send":
    sys.exit(0)
if NAME == "nfua-taskbar":
    if len(args) == 3 and args[0] == "--logo-state" and args[2] in ("on", "off"):
        if st.get("refuse"):
            print("unknown logo state %%r" %% args[1], file=sys.stderr); sys.exit(1)
        on = set(st.get("on", []))
        (on.add if args[2] == "on" else on.discard)(args[1])
        st["on"] = sorted(on); save(); sys.exit(0)
    if args[:1] == ["--logo-render"] and st.get("render"):
        if args[1:] == ["--help"]:
            sys.exit(2)                        # as the real taskbar: no --help for it
        # stand-in renderer: the Start button's box in a marker colour per look (magenta dark, cyan light)
        import struct, zlib
        if "--ignore-effects" in args:
            if st.get("no_ignore"):
                print("unknown option --ignore-effects", file=sys.stderr); sys.exit(2)
            args = [x for x in args if x != "--ignore-effects"]
        o = dict(zip(args[2::2], args[3::2]))
        json.load(open(args[1]))
        sizes = {"classic": {"small": (38, 30), "normal": (50, 40), "large": (60, 48)},
                 "modern": {"small": (28, 30), "normal": (44, 48), "large": (54, 60)}}
        sc = float(o["--scale"])
        if "--button" in args:
            i = args.index("--button")
            o2 = dict(zip(args[i + 1::2], args[i + 2::2]))
            bw, bh = sizes[o2["--style"]][o2["--bar-size"]]
        else:
            bw = bh = int(o["--size"])
        w, h = max(1, int(round(bw * sc))), max(1, int(round(bh * sc)))
        px = b"\xff\x00\xff\xff" if o["--look"] == "dark" else b"\x00\xff\xff\xff"
        raw = b"".join(b"\x00" + px * w for _ in range(h))
        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + \
            chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
        open(o["--out"], "wb").write(png); sys.exit(0)
    if args == ["--logo-patterns", "--json"] and st.get("builtins"):
        print(json.dumps(st["builtins"])); sys.exit(0)
    if args[:1] == ["--logo-check"] and st.get("check"):
        bad = st.get("check_refuses")
        if bad:
            print(bad); sys.exit(1)
        print("ok"); sys.exit(0)
    if args == ["--windows", "--json"] and st.get("windows") is not None:
        print(json.dumps(st["windows"])); sys.exit(0)
    if args[:1] == ["--get"] and len(args) == 2:
        if args[1] in st.get("settings", {}):
            print(json.dumps(st["settings"][args[1]])); sys.exit(0)
        print("unknown key", file=sys.stderr); sys.exit(2)
    if args[:1] == ["--set"] and len(args) == 2 and "=" in args[1]:
        k, _, v = args[1].partition("=")
        if k in st.get("refuse_keys", []):
            print("unknown key %%s" %% k, file=sys.stderr); sys.exit(2)
        st.setdefault("settings", {})[k] = json.loads(v); save(); sys.exit(0)
    sys.exit(2)
if NAME == "xfconf-query":
    # -c CHANNEL -p PROP [-n -t TYPE -s VALUE | -r]
    a = list(args); ch = a[a.index("-c") + 1]; prop = a[a.index("-p") + 1]
    chan = st.setdefault(ch, {})
    if "-r" in a:
        chan.pop(prop, None); save(); sys.exit(0)
    if "-s" in a:
        if prop not in chan and "-n" not in a:
            sys.exit(1)
        v = a[a.index("-s") + 1]; t = a[a.index("-t") + 1] if "-t" in a else "string"
        chan[prop] = (v == "true") if t == "bool" else int(v) if t == "int" else v
        save(); sys.exit(0)
    if prop not in chan:
        print('Property "%%s" does not exist on channel "%%s".' %% (prop, ch), file=sys.stderr); sys.exit(1)
    v = chan[prop]
    print("true" if v is True else "false" if v is False else v); sys.exit(0)
sys.exit(2)
'''

INITIAL = {"nfua-gamemode": {"on": False},
           "nfua-power": {"active": "balanced", "offered": ["balanced", "power-saver", "performance"]},
           "nfua-osd": {}, "notify-send": {}, "nfua-taskbar": {"on": []},
           "xfconf-query": {"xfwm4": {"/general/use_compositing": False, "/general/move_opacity": 100,
                                      "/general/resize_opacity": 100, "/general/inactive_opacity": 100,
                                      "/general/frame_opacity": 100, "/general/box_move": False,
                                      "/general/box_resize": False}},
           "nfua-desktop": {"has_set": True, "middle_click": "old-command --x"}}


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


def standin(top, home, name, initial=None):
    p = os.path.join(home, ".local", "bin", name)
    write(p, STANDIN % {"top": top, "name": name, "initial": repr(initial if initial is not None else INITIAL[name])},
          0o755)
    return p


def make(top, desktop_has_set=True, osd=True, gpu="nvidia"):
    """GPU: a stand-in card tree (gpu_trees.NAMES) for NFUA_GPU_ROOT; "nvidia" (this kind of PC)
    by default, so every older check also proves the NVIDIA levers stay as they were."""
    top = os.path.realpath(top)
    home = os.path.join(top, "home")
    cfg = os.path.join(home, ".config")
    write(os.path.join(cfg, "environment.d", "proton-fps-limit.conf"), ENVD)
    real = os.path.join(home, ".steam", "debian-installation")
    write(os.path.join(real, "compatibilitytools.d", "GE-Proton-test", "user_settings.py"), USER_SETTINGS)
    write(os.path.join(real, "compatibilitytools.d", "dxvk.conf"), "dxvk.frameRate = 141\n")
    os.symlink(real, os.path.join(home, ".steam", "root"))
    os.makedirs(os.path.join(home, ".local", "share"), exist_ok=True)
    os.symlink(real, os.path.join(home, ".local", "share", "Steam"))
    for n in ("nfua-gamemode", "nfua-power", "notify-send", "nfua-taskbar", "xfconf-query"):
        standin(top, home, n)
    if osd:
        standin(top, home, "nfua-osd")
    standin(top, home, "nfua-desktop", dict(INITIAL["nfua-desktop"], has_set=desktop_has_set))
    from nfua_common import automation
    env = {k: v for k, v in os.environ.items() if not automation.is_marker(k) and not k.startswith("NFUA_PRESETS_")}
    env.update(HOME=home, XDG_CONFIG_HOME=cfg, XDG_STATE_HOME=os.path.join(home, ".local", "state"),
               XDG_DATA_HOME=os.path.join(home, ".local", "share"), XDG_CACHE_HOME=os.path.join(home, ".cache"),
               NFUA_PRESETS_FENCE=top, NFUA_PRESETS_REFRESH="160", NFUA_PRESETS_VRR="1",
               PATH=os.path.join(home, ".local", "bin") + ":/usr/bin:/bin")
    env.pop("NFUA_GPU_ROOT", None)
    if gpu:
        import gpu_trees
        env["NFUA_GPU_ROOT"] = gpu_trees.make(top, gpu)
    env.setdefault("NFUA_HARNESS", "test")
    return env


def calls(top):
    try:
        with open(os.path.join(top, "calls.log")) as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


def state(top, name):
    try:
        return json.load(open(os.path.join(top, name + ".json")))
    except (OSError, ValueError):
        return dict(INITIAL[name])


def tree(top):
    """{relative path: bytes} of every file under TOP/home (links followed once)."""
    out = {}
    home = os.path.join(top, "home")
    for d, dirs, files in os.walk(home):
        for f in files:
            p = os.path.join(d, f)
            if "/.local/bin/" in p or "/.local/state/" in p or "/.config/nfua/" in p:
                continue
            with open(p, "rb") as fh:
                out[os.path.relpath(p, home)] = fh.read()
    return out


if __name__ == "__main__":
    print(json.dumps(make(sys.argv[1]), indent=1))
