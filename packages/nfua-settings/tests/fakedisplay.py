"""Stand-ins for xrandr, nvidia-settings, nvidia-smi and xfconf-query in the test sandbox
(installed by fixtures.seed_display as $W/bin/<tool>). The screen lives in $W/display.json:

    {"output": "HDMI-0", "name": "TEST MON", "range": [48, 160], "modes": [[w, h, rate], ...],
     "mode": [w, h, rate] or null (no mode in force), "nv": {attribute: text},
     "xfconf": {"channel prop": text}, "smi": "csv line" (asked with pci.bus_id first: "smi_bus" + the line),
     "mode_fail": text or absent,
     "nv_refuse": [attributes], "sets": [[w, h, rate], ...] (every mode set, in order),
     "meta_dark": N (the next N metamode sets leave no mode in force: a black screen),
     "meta_keep": DPY (several screens: the driver keeps that entry of the metamode as it was, silently),
     "auto_dead": true (xrandr --auto brings no picture), "autos": [outputs xrandr --auto was asked for]}

Several screens (the Win+P switcher, project.py): "outputs": [{"output", "name", "range", "modes",
"mode" (or null: connected, off), "pos": [x, y]}], "primary": name. Then xrandr takes whole layouts
(--output A --mode WxH --rate R --pos XxY [--scale-from WxH] [--primary] | --off | --auto, every set
recorded in "xsets") and a metamode may name several displays ("A: WxH_R @… +X+Y {…}, B: …"; the
displays it leaves out are off). "meta_dark" then blacks out every screen for the next N sets.

Every call is logged to $NFUA_SETTINGS_CALLS as "<tool> <args>". `xfconf-query -m` passes on the
lines appended to $W/display.events (a test adds "set: /general/use_compositing").
No real screen, driver or setting is involved.
"""
import json
import os
import sys
import time

W = os.environ["W"]
STATE = W + "/display.json"


def load():
    with open(STATE) as f:
        return json.load(f)


def load_json(path):
    with open(path) as f:
        return json.load(f)


def save(st):
    tmp = STATE + ".%d" % os.getpid()
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def edid(name, rng):
    raw = bytearray(128)
    raw[:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    raw[17] = 33
    raw[54:72] = b"\x00\x00\x00\xfc\x00" + (name.encode() + b"\n" + b" " * 13)[:13]
    raw[72:90] = b"\x00\x00\x00\xfd\x00" + bytes([rng[0], rng[1], 30, 255, 60, 0]) + b"\n" + b" " * 6
    h = raw.hex()
    return "".join("\t\t%s\n" % h[i:i + 32] for i in range(0, len(h), 32))


def multi_listing(st):
    outs = st["outputs"]
    lit = [o for o in outs if o.get("mode")]
    wmax = max([o["pos"][0] + o["mode"][0] for o in lit] or [8])
    hmax = max([o["pos"][1] + o["mode"][1] for o in lit] or [8])
    text = "Screen 0: minimum 8 x 8, current %d x %d, maximum 32767 x 32767\n" % (wmax, hmax)
    for n, o in enumerate(outs):
        cur = o.get("mode")
        rot = o.get("rotation", "normal")
        if cur and rot in ("left", "right"):
            geo = "%dx%d+%d+%d " % (cur[1], cur[0], o["pos"][0], o["pos"][1])
        elif cur:
            geo = "%dx%d+%d+%d " % (cur[0], cur[1], o["pos"][0], o["pos"][1])
        else:
            geo = ""
        prim = "primary " if st.get("primary") == o["output"] else ""
        text += "%s connected %s%s(0x%x) %s (normal left inverted right x axis y axis) 700mm x 390mm\n" % (
            o["output"], prim, geo, 0x1be + n, rot)
        text += "\tIdentifier: 0x%x\n\tEDID: \n" % (0x1b0 + n)
        text += edid(o.get("name", "TEST MON"), o.get("range", [48, 60]))
        for k, v in (o.get("xrandr_props") or {}).items():
            text += "\t%s: %s\n" % (k, v)
        for i, mitem in enumerate(o["modes"]):
            w, h, rate = mitem[:3]
            pclk = mitem[3] if len(mitem) > 3 else 594.0
            flags = " *current" if cur and [w, h, rate] == list(cur[:3]) else ""
            flags += " +preferred" if i == 0 else ""
            text += "  %dx%d (0x%x) %.3fMHz +HSync +VSync%s\n" % (w, h, 0x200 + 0x20 * n + i, pclk, flags)
            text += "        h: width  %d start %d end %d total %d skew    0 clock 135.00KHz\n" % (w, w + 8, w + 40, w + 160)
            text += "        v: height %d start %d end %d total %d           clock %6.2fHz\n" % (h, h + 3, h + 8, h + 90, rate)
    text += "DP-5 disconnected (normal left inverted right x axis y axis)\n\tIdentifier: 0x1bd\n"
    sys.stdout.write(text)
    return 0


def _dark(st):
    if st.get("meta_dark", 0) > 0:                  # the link fails to train: no picture anywhere
        st["meta_dark"] -= 1
        for o in st["outputs"]:
            o["mode"] = None


def multi_xrandr(args, st):
    if "--output" not in args:
        return multi_listing(st)
    by = {o["output"]: o for o in st["outputs"]}
    groups, i = [], 0
    while i < len(args):
        if args[i] == "--output":
            j = i + 2
            while j < len(args) and args[j] != "--output":
                j += 1
            groups.append((args[i + 1], args[i + 2:j]))
            i = j
        else:
            i += 1
    if [g for g in groups if "--auto" in g[1]] and len(groups) == 1:
        name = groups[0][0]
        st.setdefault("autos", []).append(name)
        if not st.get("auto_dead") and name in by:
            by[name]["mode"] = by[name]["modes"][0]
        save(st)
        return 0
    st.setdefault("xsets", []).append(" ".join(args))
    if st.get("mode_fail"):
        save(st)
        print("xrandr: %s" % st["mode_fail"], file=sys.stderr)
        return 1
    for name, g in groups:
        if name not in by:
            print("xrandr: cannot find output %s" % name, file=sys.stderr)
            return 1
    for name, g in groups:
        o = by[name]
        if "--off" in g:
            o["mode"] = None
            continue
        if "--auto" in g:
            o["mode"] = o["modes"][0]
            continue
        w, h = (int(x) for x in g[g.index("--mode") + 1].split("x"))
        rate = float(g[g.index("--rate") + 1]) if "--rate" in g else None
        hit = [m for m in o["modes"] if (m[0], m[1]) == (w, h) and (rate is None or abs(m[2] - rate) < 0.006)]
        if not hit:
            print("xrandr: cannot find mode %dx%d" % (w, h), file=sys.stderr)
            return 1
        o["mode"] = hit[0]
        if "--pos" in g:
            o["pos"] = [int(x) for x in g[g.index("--pos") + 1].split("x")]
        if "--rotate" in g:
            o["rotation"] = g[g.index("--rotate") + 1]
        if "--primary" in g:
            st["primary"] = name
    _dark(st)
    save(st)
    return 0


def split_meta(text):
    out, depth, cur = [], 0, ""
    for ch in text:
        depth += ch == "{"
        depth -= ch == "}"
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    return out + ([cur.strip()] if cur.strip() else [])


def multi_meta(value, st):
    import re
    by = {o["output"]: o for o in st["outputs"]}
    plan = []
    for e in split_meta(value):
        m = re.match(r"([A-Za-z][A-Za-z0-9._-]*):\s*(\d+)x(\d+)_(\d+)\s*@(\d+)x(\d+)\s*\+(\d+)\+(\d+)", e)
        name = m.group(1) if m else None
        if name and name.startswith("DPY-") and int(name[4:]) < len(st["outputs"]):
            name = st["outputs"][int(name[4:])]["output"]           # the driver's own name for that display
        if not m or name not in by:
            return "invalid metamode entry '%s'" % e
        o = by[name]
        w, h, r = int(m.group(2)), int(m.group(3)), int(m.group(4))
        hit = [x for x in o["modes"] if (x[0], x[1]) == (w, h) and round(x[2]) == r and abs(x[2] - r) <= 0.05]
        if not hit:
            return "no mode %dx%d_%d on %s" % (w, h, r, o["output"])
        rm = re.search(r"Rotation=([A-Za-z0-9]+)", e)
        rot = rm.group(1).lower() if rm else "normal"
        plan.append((o, hit[0][:3], [int(m.group(7)), int(m.group(8))], rot))
    names = [p[0]["output"] for p in plan]
    for o in st["outputs"]:
        if o["output"] not in names:
            o["mode"] = None
    for o, mode, pos, rot in plan:
        o["mode"], o["pos"], o["rotation"] = mode, pos, rot
    if st.get("primary") not in names and names:
        st["primary"] = names[0]
    _dark(st)
    return None


def xrandr(args, st):
    if "outputs" in st:
        return multi_xrandr(args, st)
    if "--auto" in args:                                # trains the link at the preferred mode
        st.setdefault("autos", []).append(args[args.index("--output") + 1])
        if not st.get("auto_dead"):
            st["mode"] = st["modes"][0]
        save(st)
        return 0
    if "--output" in args and "--set" in args:
        out_name = args[args.index("--output") + 1]
        idx = args.index("--set")
        prop, val = args[idx + 1], args[idx + 2]
        if out_name != st["output"] or prop in st.get("xrandr_refuse", []):
            print("xrandr: cannot set property %s on %s" % (prop, out_name), file=sys.stderr)
            return 1
        st.setdefault("xrandr_props", {})[prop] = val
        save(st)
        return 0
    if "--output" in args:
        mode, rate = args[args.index("--mode") + 1], float(args[args.index("--rate") + 1])
        w, h = (int(x) for x in mode.split("x"))
        if st.get("mode_fail"):
            print("xrandr: %s" % st["mode_fail"], file=sys.stderr)
            return 1
        hit = [m for m in st["modes"] if (m[0], m[1]) == (w, h) and abs(m[2] - rate) < 0.006]
        if not hit or args[args.index("--output") + 1] != st["output"]:
            print("xrandr: cannot find mode %s" % mode, file=sys.stderr)
            return 1
        st["mode"] = hit[0]
        st.setdefault("sets", []).append(hit[0])
        save(st)
        return 0
    cur = st.get("mode")
    geo = ("%dx%d+0+0 " % (cur[0], cur[1])) if cur else ""
    out = ["Screen 0: minimum 8 x 8, current %s, maximum 32767 x 32767" % ("%d x %d" % (cur[0], cur[1]) if cur else "8 x 8"),
           "%s connected %s(0x1be) normal (normal left inverted right x axis y axis) 700mm x 390mm" % (st["output"], geo),
           "\tIdentifier: 0x1bc", "\tEDID: "]
    text = "\n".join(out) + "\n" + edid(st.get("name", "TEST MON"), st.get("range", [48, 160]))
    text += "\tBorderDimensions: 4 \n\t\tsupported: 4\n"
    for k, v in (st.get("xrandr_props") or {}).items():
        text += "\t%s: %s\n" % (k, v)
    for i, (w, h, rate) in enumerate(st["modes"]):
        flags = " *current" if cur and [w, h, rate] == list(cur) else ""
        flags += " +preferred" if i == 0 else ""
        text += "  %dx%d (0x%x) 594.000MHz +HSync +VSync%s\n" % (w, h, 0x1c0 + i, flags)
        text += "        h: width  %d start %d end %d total %d skew    0 clock 135.00KHz\n" % (w, w + 8, w + 40, w + 160)
        text += "        v: height %d start %d end %d total %d           clock %6.2fHz\n" % (h, h + 3, h + 8, h + 90, rate)
    text += "DP-0 disconnected (normal left inverted right x axis y axis)\n\tIdentifier: 0x1bd\n"
    sys.stdout.write(text)
    return 0


def nvidia_settings(args, st):
    nv = st.setdefault("nv", {})
    if "-q" in args and args[args.index("-q") + 1] == "dpys":
        outs = st.get("outputs") or [{"output": st.get("output", "HDMI-0")}]
        print("%d Display Devices on test:0\n" % len(outs))
        for n, o in enumerate(outs):
            print("    [%d] test:0[dpy:%d] (%s) (connected, enabled)\n" % (n, n, o["output"]))
            print("      Has the following names:\n        DFP\n        DFP-%d\n        DPY-%d\n        %s\n" % (n, n, o["output"]))
        return 0
    if "-q" in args:
        attr = args[args.index("-q") + 1]
        key = attr.split("/")[-1]
        if key not in nv:
            print("\nERROR: Error parsing query '%s' (Unrecognized attribute name).\n" % attr)
            return 0
        print(nv[key] + (" Hz" if key == "RefreshRate" else ""))
        print("")
        return 0
    if "-a" in args:
        attr, _, value = args[args.index("-a") + 1].partition("=")
        if attr == "CurrentMetaMode":
            import re
            st.setdefault("metas", []).append(value)
            if st.get("mode_fail"):
                save(st)                                # the attempt is on record
                print("\nERROR: Error assigning value to attribute 'CurrentMetaMode' (%s).\n" % st["mode_fail"], file=sys.stderr)
                return 1
            if "outputs" in st:
                bad = multi_meta(value, st)
                if bad:
                    save(st)
                    print("\nERROR: Error assigning value to attribute 'CurrentMetaMode' (%s).\n" % bad, file=sys.stderr)
                    return 1
                keep = st.get("meta_keep")              # the driver silently leaves THIS display's entry as it was
                if keep:
                    before = split_meta(nv.get("CurrentMetaMode", "").split("::", 1)[-1])
                    old_e = [e for e in before if e.split(":", 1)[0].strip() == keep]
                    value = ", ".join(old_e[0] if (old_e and e.split(":", 1)[0].strip() == keep) else e
                                      for e in split_meta(value))
                nv["CurrentMetaMode"] = "id=52, switchable=yes, source=nv-control :: " + value
                save(st)
                return 0
            m = re.search(r"(\d+)x(\d+)_(\d+)\b", value)
            hit = [x for x in st["modes"] if m and (x[0], x[1]) == (int(m.group(1)), int(m.group(2)))
                   and round(x[2]) == int(m.group(3)) and abs(x[2] - round(x[2])) <= 0.05]
            if st.get("meta_ignore") or not hit:        # the driver refuses silently (as on 2026-11-10)
                save(st)
                return 0
            st["mode"] = hit[0]
            if st.get("meta_dark", 0) > 0:              # the HDMI link fails to train: no mode in force
                st["meta_dark"] -= 1
                st["mode"] = None
            if st.get("meta_strip_token"):              # a driver that drops the token
                value = value.replace(", AllowGSYNCCompatible=Off", "").replace("AllowGSYNCCompatible=Off, ", "")
            nv["CurrentMetaMode"] = "id=51, switchable=yes, source=nv-control :: " + value
            save(st)
            return 0
        for i, a in enumerate(args):
            if a == "-a" and i + 1 < len(args):
                attr, _, value = args[i + 1].partition("=")
                if attr in st.get("nv_refuse", []):
                    print("\nERROR: Error assigning value %s to attribute '%s' (%s:0.0) as specified in assignment (Unknown Error).\n"
                          % (value, attr, "test"), file=sys.stderr)
                    return 1
                nv[attr] = value
                print("\n  Attribute '%s' (test:0.0) assigned value %s.\n" % (attr, value))
        save(st)
        return 0
    return 0


def xfconf_query(args, st):
    if "-m" in args:
        ev = W + "/display.events"
        open(ev, "a").close()
        with open(W + "/display.xfconf.pid", "w") as f:
            f.write(str(os.getpid()))
        print('Start monitoring channel "%s":\n' % args[args.index("-c") + 1], flush=True)
        with open(ev) as f:
            f.seek(0, 2)
            while True:
                line = f.readline()
                if line:
                    sys.stdout.write(line)
                    sys.stdout.flush()
                else:
                    time.sleep(0.03)
    key = "%s %s" % (args[args.index("-c") + 1], args[args.index("-p") + 1])
    xf = st.setdefault("xfconf", {})
    if "-s" in args:
        xf[key] = args[args.index("-s") + 1]
        save(st)
        with open(W + "/display.events", "a") as f:
            f.write("set: %s\n" % key.split(" ", 1)[1])
        return 0
    if key not in xf:
        print('Property "%s" does not exist on channel "%s".' % tuple(reversed(key.split(" ", 1))), file=sys.stderr)
        return 1
    print(xf[key])
    return 0


def main(which, args):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("%s %s\n" % (which, " ".join(args)))
    st = load()
    if which == "xrandr":
        return xrandr(args, st)
    if which == "nvidia-settings":
        return nvidia_settings(args, st)
    if which == "nvidia-smi":
        bus = any(a.startswith("--query-gpu=pci.bus_id,") for a in args)    # one row per card, the bus id first
        lead = (st.get("smi_bus", "00000000:2B:00.0") + ", ") if bus else ""
        if any("power.min_limit" in a for a in args):      # Display > Graphics: current, default, min, max
            card = W + "/root/gpu.json"                     # the GPU helper's stand-in card (tests/gpufix.py)
            if os.path.exists(card):
                g = load_json(card)
                print(lead + "%.2f, %.2f, %.2f, %.2f" % (g["current"], g["default"], g["min"], g["max"]))
            else:
                print(lead + st.get("smi_power", "240.00, 285.00, 100.00, 285.00"))
            return 0
        if not st.get("smi"):
            print("NVIDIA-SMI has failed", file=sys.stderr)
            return 9
        print(lead + st["smi"])
        return 0
    if which == "xfconf-query":
        return xfconf_query(args, st)
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1], sys.argv[2:]))
    except (BrokenPipeError, KeyboardInterrupt):
        sys.exit(0)
