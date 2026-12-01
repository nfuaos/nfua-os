"""Project (Win+P): PC screen only / Duplicate / Extend / Second screen only. No Qt here.

Every choice goes through the display code's safety net (display.guarded_change: the revert
helper modeguard.py is armed BEFORE anything changes and puts the old layout back after 15 s
unless "Keep changes" is pressed; a black screen never answers, so it reverts, and when the
screen is still dark after that it wakes it: each dark output once more, then the old layout).

Two ways to change the layout:
    NVIDIA driver (nvidia-settings answers CurrentMetaMode): ONE metamode with every display that
        stays on (preserving Rotation=..., portrait ViewPortIn, and user/system VRR settings);
        the outputs it leaves out are off.
    otherwise: one `xrandr --output … --mode … --rate … --pos … / --off` call.
G-SYNC / VRR are never touched. The main screen keeps its mode in force;
an added screen gets its preferred mode. Duplicate gives a screen without the main screen's size
the main screen's picture scaled (ViewPortIn / --scale-from).

Which screen is the "PC screen" (the main one) is remembered in ~/.config/nfua/settings/project.json
({"main": "HDMI-0", "main_mode": [w, h, R], "auto_show": true}), first taken from xrandr's
primary output; "auto_show" = show the choices when a display is connected (never applies one).
"""
import json
import os

import display
import store
from model import SetError

CHOICES = ("pc", "duplicate", "extend", "second")
TITLES = {"pc": "PC screen only", "duplicate": "Duplicate", "extend": "Extend", "second": "Second screen only"}


def state_file():
    return store.own_config("project.json")


def load_state():
    try:
        with open(state_file(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(d):
    try:
        store.atomic_write(state_file(), json.dumps(d, indent=1) + "\n")
    except OSError:
        pass


def auto_show():
    return load_state().get("auto_show", True) is not False


def set_auto_show(on):
    d = load_state()
    old = d.get("auto_show", True)
    d["auto_show"] = bool(on)
    try:
        store.atomic_write(state_file(), json.dumps(d, indent=1) + "\n")
    except OSError as e:
        raise SetError("could not write %s: %s" % (store.tilde(state_file()), e))
    store.log_change("Project: show when a display is connected", old, bool(on), store.tilde(state_file()))


# ---------------------------------------------------------------- reading
def backend():
    """"nvidia" when the driver answers CurrentMetaMode, else "xrandr" (display.backend)."""
    return display.backend()


def main_name(outs, st):
    names = [o["output"] for o in outs]
    if st.get("main") in names:
        return st["main"]
    lit = [o for o in outs if o.get("current")]
    prim = [o for o in lit if o.get("primary")]
    if prim:
        return prim[0]["output"]
    return lit[0]["output"] if lit else (outs[0]["output"] if outs else None)


def choice_of(outs, main):
    """The choice the layout in force matches, or None (one screen, or no picture)."""
    if len(outs) < 2 or main is None:
        return None
    m = next(o for o in outs if o["output"] == main)
    others = [o for o in outs if o["output"] != main]
    lit = [o for o in others if o.get("current")]
    if m.get("current") is None:
        return "second" if lit else None
    if not lit:
        return "pc"
    if all(o["x"] == m["x"] and o["y"] == m["y"] for o in lit):
        return "duplicate"
    return "extend"


def read(probe=False):
    """{"outs", "main", "choice", "backend"}; the main screen's mode is remembered while it shows one.
    probe=False reads what X knows (`xrandr --current`, quick); True asks the connectors again (Detect)."""
    outs = display.outputs(current=not probe)
    st = load_state()
    main = main_name(outs, st)
    if main:
        m = next(o for o in outs if o["output"] == main)
        mode = display.current_mode(m)
        changed = st.get("main") != main or (mode and st.get("main_mode") != list(mode))
        if mode:
            st["main_mode"] = list(mode)
        st["main"] = main
        if changed:
            save_state(st)
    return {"outs": outs, "main": main, "choice": choice_of(outs, main), "backend": backend()}


# ---------------------------------------------------------------- planning
def best_mode(o):
    """(w, h, R) for a screen being turned on: its preferred mode (a TV may list
    faster modes its cable cannot carry), else the highest clean rate at the preferred size, else
    the largest size that has one."""
    offered = display.offered(o)
    pm = next((m for m in o["modes"] if m.get("preferred")), None)
    pref = (pm["w"], pm["h"]) if pm else None
    if pm and display.clean_rate(pm["rate"]) is not None:
        return (pm["w"], pm["h"], display.clean_rate(pm["rate"]))
    for size, rs in offered:
        if size == pref:
            return (size[0], size[1], rs[0])
    return (offered[0][0][0], offered[0][0][1], offered[0][1][0]) if offered else None


def main_mode(o, st):
    """The main screen's mode: the one in force, else the remembered one, else its best."""
    cur = display.current_mode(o)
    if cur:
        return cur
    want = tuple(st.get("main_mode") or ())
    if len(want) == 3 and any(size == tuple(want[:2]) and want[2] in rs for size, rs in display.offered(o)):
        return want
    return best_mode(o)


def plan(choice, outs, main, st=None):
    """[{"output", "w", "h", "r", "x", "y", "vin": (w, h) or None}] of the screens that stay on.
    Raises SetError when the choice cannot be made with these screens."""
    if choice not in CHOICES:
        raise SetError("not a choice: %s" % choice)
    st = load_state() if st is None else st
    if len(outs) < 2:
        raise SetError("Only one display is connected.")
    m = next((o for o in outs if o["output"] == main), None)
    if m is None:
        raise SetError("the main screen %s is not connected" % main)
    others = [o for o in outs if o["output"] != main]
    mm = main_mode(m, st)
    if not mm and choice != "second":
        raise SetError("%s offers no mode with a clean refresh rate" % main)
    entry = lambda o, mode, x: {"output": o["output"], "w": mode[0], "h": mode[1], "r": mode[2],
                                "x": x, "y": 0, "vin": None, "rotation": o.get("rotation", "normal")}
    if choice == "pc":
        return [entry(m, mm, 0)]
    if choice == "duplicate":
        out = [entry(m, mm, 0)]
        for o in others:
            same = next((rs for size, rs in display.offered(o) if size == (mm[0], mm[1])), None)
            if same:
                out.append(entry(o, (mm[0], mm[1], same[0]), 0))
            else:
                b = best_mode(o)
                if not b:
                    raise SetError("%s offers no mode with a clean refresh rate" % o["output"])
                e = entry(o, b, 0)
                e["vin"] = (mm[0], mm[1])                     # the main screen's picture, scaled
                out.append(e)
        return out
    out, x = [], 0
    if choice == "extend":
        e = entry(m, mm, 0)
        out.append(e)
        x = mm[1] if e["rotation"] in ("left", "right") else mm[0]
    for o in others:
        b = best_mode(o)
        if not b:
            raise SetError("%s offers no mode with a clean refresh rate" % o["output"])
        e = entry(o, b, x)
        out.append(e)
        x += b[1] if e["rotation"] in ("left", "right") else b[0]
    return out


def metamode_of(p, live_meta=None):
    """The driver's metamode for a plan, preserving rotation, portrait ViewPortIn, and VRR policy."""
    live_entries = display.meta_entries(live_meta) if live_meta else []
    aliases = display.dpy_aliases() if live_entries else {}
    parts = []
    for e in p:
        live_e = None
        if live_entries:
            idx = display.entry_for(live_entries, display.same_display(e["output"], aliases))
            if idx is not None:
                live_e = live_entries[idx]
        opts = display._parse_meta_options(live_e) if live_e else {"rotation": None, "extras": []}
        rot = e.get("rotation")
        if not rot or rot == "normal":
            rot = opts["rotation"]
        tok = display.vrr_metamode_token(live_e)
        parts.append(display.metamode_for(
            e["w"], e["h"], e["r"], e["output"], e["x"], e["y"],
            rotation=rot, vin=e["vin"], token=tok, extra=opts["extras"],
        ))
    return ", ".join(parts)


def _rate_of(o, w, h, r):
    """The exact rate xrandr lists for a clean rate (159.98 for 160)."""
    for m in o["modes"]:
        if (m["w"], m["h"]) == (w, h) and display.clean_rate(m["rate"]) == r:
            return m["rate"]
    return float(r)


def xrandr_args_of(p, outs, main):
    """One xrandr call for a plan: every output it names on, every other connected output off."""
    by = {o["output"]: o for o in outs}
    names = [e["output"] for e in p]
    args = []
    for e in p:
        args += ["--output", e["output"], "--mode", "%dx%d" % (e["w"], e["h"]),
                 "--rate", "%.2f" % _rate_of(by[e["output"]], e["w"], e["h"], e["r"]), "--pos", "%dx%d" % (e["x"], e["y"])]
        if e.get("rotation") in ("left", "right", "inverted"):
            args += ["--rotate", e["rotation"]]
        if e["vin"]:
            args += ["--scale-from", "%dx%d" % e["vin"]]
        if e["output"] == main or (main not in names and e is p[0]):
            args += ["--primary"]
    for o in outs:
        if o["output"] not in names:
            args += ["--output", o["output"], "--off"]
    return args


def xrandr_now(outs):
    """The layout in force as one xrandr call (display.xrandr_now)."""
    return display.xrandr_now(outs)


# ---------------------------------------------------------------- the change
def guarded_apply(choice, seconds=None):
    """Make `choice` with the revert helper armed first. Returns the helper's folder (answer it with
    display.guard_answer "kept" / "revert"; display.guard_result tells what happened), or None when
    the layout in force already is that choice. Raises SetError (nothing changed, or put back at once)."""
    try:
        r = read()
    except store.Missing as e:
        raise SetError("%s: nothing was changed" % e)
    outs, main = r["outs"], r["main"]
    if r["choice"] == choice:
        return None
    p = plan(choice, outs, main)
    want = {e["output"] for e in p}

    def lit_check():
        try:
            now = display.outputs(current=True)
        except store.Missing as e:
            raise SetError("the layout could not be read back (%s)" % e)
        lit = {o["output"] for o in now if o.get("current")}
        if lit != want:
            raise SetError("the screens on now are %s, not %s" % (", ".join(sorted(lit)) or "none", ", ".join(sorted(want))))

    if r["backend"] == "nvidia":
        try:
            old = display.metamode()
        except store.Missing as e:
            raise SetError("%s: nothing was changed" % e)
        new = metamode_of(p, live_meta=old)
        req_tok = display.TOKEN if any(display.TOKEN in e for e in display.meta_entries(new)) else None

        def check():
            display.check_metamode(require_token=req_tok)
            lit_check()
        folder = display.guarded_change(display.with_vrr_policy(old), lambda: display.set_metamode(new), check, seconds)
        store.log_change("Project: %s" % TITLES[choice], old, new, "nvidia-settings -a CurrentMetaMode")
        return folder
    old = display.XR_PREFIX + json.dumps(xrandr_now(outs))
    args = xrandr_args_of(p, outs, main)

    def apply():
        try:
            rc, out, err = display._run("xrandr", args, timeout=20)
        except store.Missing as e:
            raise SetError(str(e))
        if rc != 0:
            raise SetError((err or out).strip().splitlines()[-1] if (err or out).strip() else "xrandr refused the layout")
    folder = display.guarded_change(old, apply, lit_check, seconds)
    store.log_change("Project: %s" % TITLES[choice], old, "xrandr " + " ".join(args), "xrandr")
    return folder


def rate_choices(info=None):
    """Supported clean refresh rates for the active/main display in Win+P (M-122 #7)."""
    outs = (info or {}).get("outs") or []
    main = (info or {}).get("main")
    m = next((o for o in outs if o["output"] == main and o.get("current")), None)
    if m is None:
        m = next((o for o in outs if o.get("current")), None)
    if m is None:
        return {"output": None, "mode": None, "current": None, "rates": []}
    cur = display.current_mode(m)
    if cur is None:
        return {"output": m["output"], "mode": None, "current": None, "rates": []}
    w, h, cur_r = cur
    offered = display.offered(m)
    rates = next((rs for size, rs in offered if size == (w, h)), [])
    if len(rates) <= 1:
        return {"output": m["output"], "mode": (w, h), "current": cur_r, "rates": []}
    sorted_r = sorted(set(rates))
    if len(sorted_r) > 6:
        wanted = [60, 75, 100, 120, 144, 160, 165, 180, 240]
        picked = [r for r in sorted_r if r in wanted or r == cur_r]
        if len(picked) >= 2:
            sorted_r = picked[:6]
        else:
            sorted_r = sorted_r[:6]
    return {"output": m["output"], "mode": (w, h), "current": cur_r, "rates": sorted_r}


def guarded_set_rate(rate, output=None, seconds=None):
    """Switch active display refresh rate using display.guarded_set_mode (15s keep/revert)."""
    outs = display.outputs(current=True)
    st = load_state()
    main = output or main_name(outs, st)
    m = next((o for o in outs if o["output"] == main and o.get("current")), None)
    if m is None:
        m = next((o for o in outs if o.get("current")), None)
    if m is None:
        raise SetError("No active display output.")
    cur = display.current_mode(m)
    if cur is None:
        raise SetError("Could not read current mode for %s." % m["output"])
    if int(rate) == int(cur[2]):
        return None
    return display.guarded_set_mode((cur[0], cur[1], int(rate)), seconds=seconds, output=m["output"])
