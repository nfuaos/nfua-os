"""The display, read and changed cleanly (no Qt here):

    xrandr            the monitor, its modes, the mode in force: to READ (and mode/VRR on non-NVIDIA)
    nvidia-settings   -q to read; -a to set SyncToVBlank, AllowFlipping, VRR, and CurrentMetaMode
                      (preserving Rotation, portrait ViewPortIn, and user/system VRR preference)
    nvidia-smi        GPU name, driver, power cap (read only)
    gsync             G-SYNC helper when installed: `gsync status`, `gsync on`, `gsync off`
    xfconf-query      xfwm4's compositor (/general/use_compositing), window scaling
    ~/.config/environment.d/proton-fps-limit.conf     the frame cap of Proton games (DXVK / VKD3D)

The two driver tools are started only while NVIDIA's own driver drives a card (nfua_common.gpu.nvidia_present:
/proc/driver/nvidia/gpus or a card bound to "nvidia"; H-19). An installed tool alone is not enough: on a computer
without an active NVIDIA driver every start of them opens /dev/nvidiactl and the kernel logs an error.

Never: xorg.conf, sudo, the monitor's own menu, ~/.nvidia-settings-rc. Nothing here runs by
itself: the page reads when it is opened and changes only what the user clicked. Under the test
harness ($NFUA_SETTINGS_CALLS set) only tools inside the sandbox ($W) are started, so a test
can never reach the real screen, driver or G-SYNC, even when a stand-in is missing.
"""
import glob
import json
import os
import re

import store
from model import SetError

COMPOSITING = ("xfwm4", "/general/use_compositing")
SCALING = ("xsettings", "/Gdk/WindowScalingFactor")
CAP_VARS = ("DXVK_FRAME_RATE", "VKD3D_FRAME_RATE")
NV_SWITCHES = {"SyncToVBlank": "Sync to VBlank", "AllowFlipping": "Allow Flipping"}
COLOUR_SPACE = {"0": "RGB", "1": "YCbCr 4:2:2", "2": "YCbCr 4:4:4", "3": "YCbCr 4:2:0"}
COLOUR_RANGE = {"0": "full range", "1": "limited range"}
NV_TOOLS = ("nvidia-smi", "nvidia-settings")     # started only while the NVIDIA driver is active (nvidia_driver)


def cap_file():
    return store.config_home("environment.d", "proton-fps-limit.conf")


def tool(name):
    """Full path of a tool, or None. In a test: only a stand-in inside the sandbox."""
    exe = store.tool(name)
    if exe and os.environ.get("NFUA_SETTINGS_CALLS"):
        w = os.environ.get("W", "")
        if not (w and os.path.realpath(exe).startswith(os.path.realpath(w) + "/")):
            return None
    return exe


def nvidia_driver():
    """Does NVIDIA's own driver drive a card now? The library's driver-present rule (0.2.32), so a static
    /dev/nvidiactl or an installed nvidia-smi without a card never counts. $NFUA_GPU_ROOT in tests."""
    try:
        from nfua_common import gpu as libgpu
        return bool(libgpu.nvidia_present())
    except Exception:
        return False


def _run(name, args, timeout=8):
    """(rc, stdout, stderr) of a tool with the C locale (nvidia-settings prints 160,00 otherwise).
    The NVIDIA tools only while the driver is active: else store.Missing, and nothing is started."""
    if name in NV_TOOLS and not nvidia_driver():
        raise store.Missing("no NVIDIA driver is active on this computer")
    exe = tool(name)
    if not exe:
        raise store.Missing("%s is not installed" % name)
    return store.run_split([exe] + list(args), timeout=timeout, env=dict(os.environ, LC_ALL="C"))


def _out(name, args, timeout=8):
    rc, out, err = _run(name, args, timeout)
    if rc != 0:
        line = (err or out).strip().splitlines()
        raise store.Missing("%s gave no answer (%s)" % (name, line[-1] if line else "exit code %s" % rc))
    return out


# ---------------------------------------------------------------- xrandr
def edid_facts(hexdump):
    """{"name", "vrr": (low, high) or None, "year"} from an EDID in hex."""
    try:
        raw = bytes.fromhex("".join(hexdump.split()))
    except ValueError:
        return {}
    out = {}
    if len(raw) < 128 or raw[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return out
    out["year"] = 1990 + raw[17]
    for at in (54, 72, 90, 108):
        d = raw[at:at + 18]
        if d[:3] != b"\x00\x00\x00":
            continue
        if d[3] == 0xFC:
            out["name"] = d[5:18].split(b"\n")[0].decode("ascii", "replace").strip()
        elif d[3] == 0xFD:
            lo, hi = d[5], d[6]
            if d[4] & 0x01:
                lo += 255
            if d[4] & 0x02:
                hi += 255
            out["range"] = (lo, hi)
    return out


def parse_xrandr(text):
    """The connected outputs of `xrandr --verbose`:
    [{"output", "primary", "connection", "rotation", "props", "width_mm", "height_mm", "name", "range",
    "modes": [{"w", "h", "rate", "pixel_clock_mhz", "current", "preferred"}], "current": mode or None}];
    the first one with a mode in force comes first."""
    outs, cur, in_edid, mode = [], None, False, None
    for line in text.splitlines():
        m = re.match(r"^(\S+) (connected|disconnected)( primary)?(.*)$", line)
        if m:
            cur = None
            if m.group(2) == "connected":
                rest = m.group(4)
                mm = re.search(r"(\d+)mm x (\d+)mm", rest)
                pos = re.match(
                    r"\s*(\d+)x(\d+)\+(\d+)\+(\d+)(?:\s+(?:\(0x[0-9a-f]+\)\s+)?(normal|left|inverted|right)(?=\s*\())?",
                    rest,
                )
                rot = pos.group(5) if (pos and pos.group(5)) else None
                if not rot:
                    rm = re.search(r"\b(normal|left|inverted|right)\s+\(normal\b", rest)
                    rot = rm.group(1) if rm else "normal"
                cur = {"output": m.group(1), "primary": bool(m.group(3)), "modes": [], "edid": "",
                       "props": {}, "rotation": rot,
                       "x": int(pos.group(3)) if pos else 0, "y": int(pos.group(4)) if pos else 0,
                       "connection": re.sub(r"-\d+(?:[-.]\d+)*$", "", m.group(1)),   # HDMI-0, DP-1-1, DP-0.1 (MST)
                       "width_mm": int(mm.group(1)) if mm else 0, "height_mm": int(mm.group(2)) if mm else 0}
                outs.append(cur)
            in_edid, mode = False, None
            continue
        if cur is None:
            continue
        if re.match(r"^\tEDID:", line):
            in_edid = True
            continue
        if in_edid:
            if re.match(r"^\t\t[0-9a-fA-F]+\s*$", line):
                cur["edid"] += line.strip()
                continue
            in_edid = False
        if mode is None:
            pm = re.match(r"^\t(max bpc|Colorspace|Broadcast RGB):\s*(.+?)\s*$", line)
            if pm:
                cur["props"][pm.group(1)] = pm.group(2)
                continue
        m = re.match(r"^  (\d+)x(\d+)(i?)\s+\(0x[0-9a-f]+\)\s+([\d.]+)MHz(.*)$", line)
        if m:
            mode = {"w": int(m.group(1)), "h": int(m.group(2)), "interlaced": bool(m.group(3)), "rate": 0.0,
                    "pixel_clock_mhz": float(m.group(4)),
                    "current": "*current" in m.group(5), "preferred": "+preferred" in m.group(5)}
            continue
        m = re.match(r"^\s+v:.*clock\s+([\d.]+)Hz", line)
        if m and mode is not None:
            mode["rate"] = float(m.group(1))
            if not mode["interlaced"]:
                cur["modes"].append(mode)
            mode = None
    for o in outs:
        facts = edid_facts(o.pop("edid"))
        o["name"], o["range"] = facts.get("name", ""), facts.get("range")
        o["current"] = next((m for m in o["modes"] if m["current"]), None)
    outs.sort(key=lambda o: (o["current"] is None, not o["primary"]))
    return outs


def outputs(current=False):
    """The connected outputs. current=True: what X knows already, without probing the connectors
    again (`xrandr --current`: quick; a fresh probe can take a while on some drivers)."""
    return parse_xrandr(_out("xrandr", ["--verbose"] + (["--current"] if current else [])))


def rate_text(rate):
    return ("%.2f" % rate).rstrip("0").rstrip(".") + " Hz"


def sizes(output):
    """[(w, h)] of an output's modes, largest first."""
    return sorted({(m["w"], m["h"]) for m in output["modes"]}, key=lambda s: (-s[0] * s[1], -s[0]))


def rates(output, w, h):
    """The refresh rates of one resolution, highest first (two modes of the same rounded rate count once)."""
    seen, out = set(), []
    for r in sorted((m["rate"] for m in output["modes"] if (m["w"], m["h"]) == (w, h)), reverse=True):
        key = "%.2f" % r
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


# ---------------------------------------------------------------- a mode change with its safety net
# On NVIDIA X11, modes are set as a metamode (preserving Rotation=..., portrait ViewPortIn, and any
# user or system Xorg VRR setting). On other drivers, modes go through xrandr.
KEEP_SECONDS = 15               # "Keep these display settings?" countdown
GUARD = os.path.join(os.path.dirname(os.path.realpath(__file__)), "modeguard.py")
TOKEN = "AllowGSYNCCompatible=Off"
RATE_TOLERANCE = 0.05
DISPLAY_AUTOSTART = "nfua-display-mode.desktop"
_GUARDED_MODES = {}             # guard folder -> mode details captured during guarded_set_mode
# what the texts tell the user to do with a black screen (generic: no hotkey of one computer; Wave B2 X2)
BLACK_FIX = "switch the monitor off and on, or unplug its cable and plug it in again"


def _root_path(path):
    r = os.environ.get("NFUA_DISPLAY_DEV_ROOT") or os.environ.get("NFUA_SETTINGS_ROOT") or ""
    return os.path.join(r, path.lstrip("/")) if r else path


def xorg_vrr_block():
    """Detect whether an /etc/X11/xorg.conf.d/*no-gsync* config actively blocks G-SYNC Compatible at X startup."""
    if os.environ.get("NFUA_SETTINGS_CALLS") and not (
            os.environ.get("NFUA_DISPLAY_DEV_ROOT") or os.environ.get("NFUA_SETTINGS_ROOT")):
        return {"blocked": False, "files": []}
    hits = []
    for path in sorted(glob.glob(_root_path("/etc/X11/xorg.conf.d/*no-gsync*"))):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        active = False
        for line in lines:
            code = line.split("#", 1)[0].strip()
            if code and "allowgsynccompatible=off" in code.lower():
                active = True
                break
        if active:
            hits.append(path)
    return {"blocked": bool(hits), "files": hits}


def vrr_pref_file():
    env = os.environ.get("NFUA_SETTINGS_DISPLAY_VRR")
    if env:
        import wire  # noqa: F401
        from nfua_common import paths
        return paths.guard(env)
    return store.own_config("display-vrr.json")


def load_vrr_pref():
    """Saved user VRR opt-in/opt-out (True, False, or None when unset)."""
    try:
        with open(vrr_pref_file(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("vrr"), bool):
            return d["vrr"]
    except (OSError, ValueError):
        pass
    return None


def save_vrr_pref(on):
    path = vrr_pref_file()
    store.atomic_write(path, json.dumps({"vrr": bool(on)}, indent=1) + "\n")


def vrr_block_required():
    """True when AllowGSYNCCompatible=Off must be kept (explicit user opt-out or active Xorg no-gsync config without override)."""
    pref = load_vrr_pref()
    if pref is False:
        return True
    if pref is True:
        return False
    return xorg_vrr_block()["blocked"]


def vrr_metamode_token(live_entry=None, desired=None):
    """Return the AllowGSYNCCompatible token to include in a metamode entry, or None to leave default VRR enabled."""
    if desired is not None:
        return "AllowGSYNCCompatible=Off" if desired is False else "AllowGSYNCCompatible=On"
    pref = load_vrr_pref()
    if pref is False:
        return "AllowGSYNCCompatible=Off"
    if pref is True:
        return "AllowGSYNCCompatible=On"
    if live_entry:
        m = re.search(r"\bAllowGSYNCCompatible=(On|Off)\b", live_entry, re.I)
        if m:
            return "AllowGSYNCCompatible=" + ("On" if m.group(1).lower() == "on" else "Off")
    if xorg_vrr_block()["blocked"]:
        return "AllowGSYNCCompatible=Off"
    return None


def clean_rate(rate):
    """The whole number a refresh rate has in a driver mode name (WxH_R), or None when the rate has
    no clean name (59.94, 119.88 …): such a pair is not offered."""
    r = int(round(rate))
    return r if r > 0 and abs(rate - r) <= 0.05 else None


def offered(output, exact=False):
    """[((w, h), [R, …])]: the resolutions with their refresh rates, largest resolution first, highest rate
    first. Driver path: only rates with a clean driver mode name (whole numbers). exact=True (the xrandr
    path, no NVIDIA driver): every rate as xrandr lists it, 59.94 and 119.88 included (2 decimals)."""
    out = []
    for w, h in sizes(output):
        rs = []
        for r in rates(output, w, h):
            c = round(r, 2) if exact else clean_rate(r)
            if c is not None and c not in rs:
                rs.append(c)
        if rs:
            out.append(((w, h), rs))
    return out


def current_mode(output, exact=False):
    """(w, h, R) of the mode in force (R whole on the driver path, else as xrandr gives it), or None."""
    cur = output.get("current")
    if not cur:
        return None
    if exact:
        return (cur["w"], cur["h"], round(cur["rate"], 2))
    if clean_rate(cur["rate"]) is None:
        return None
    return (cur["w"], cur["h"], clean_rate(cur["rate"]))


def backend():
    """"nvidia" when the driver answers CurrentMetaMode (modes go through it, with the token), else "xrandr"."""
    return "nvidia" if nv_query("CurrentMetaMode") else "xrandr"


def dpy_aliases():
    """{every name the driver knows a display by (DPY-0, DFP-0, HDMI-0 …): its connector name (HDMI-0)},
    from `nvidia-settings -q dpys`; {} when the driver does not answer."""
    try:
        rc, out, _err = _run("nvidia-settings", ["-q", "dpys"], timeout=6)
    except store.Missing:
        return {}
    if rc != 0:
        return {}
    names, cur = {}, None
    for line in out.splitlines():
        m = re.match(r"^\s*\[\d+\]\s+\S+\[dpy:\d+\]\s+\(([^)]+)\)", line)
        if m:
            cur = m.group(1)
            names[cur] = cur
            continue
        m = re.match(r"^\s{6,}(\S+)\s*$", line)
        if m and cur and m.group(1) not in ("DFP", "CRT", "TV"):
            names[m.group(1)] = cur
    return names


def xrandr_now(outs):
    """The layout in force as one xrandr call (what the revert helper puts back without the driver)."""
    args = []
    for o in outs:
        c = o.get("current")
        if c:
            rot = o.get("rotation")
            rot_args = ["--rotate", rot] if rot in ("left", "right", "inverted") else []
            args += ["--output", o["output"], "--mode", "%dx%d" % (c["w"], c["h"]), "--rate", "%.2f" % c["rate"],
                     "--pos", "%dx%d" % (o.get("x", 0), o.get("y", 0))] + rot_args + (["--primary"] if o.get("primary") else [])
        else:
            args += ["--output", o["output"], "--off"]
    return args


def metamode():
    """The metamode in force as the driver gives it back, without its "id=…, source=… ::" head.
    Missing when the driver does not answer."""
    v = nv_query("CurrentMetaMode")
    if not v:
        raise store.Missing("nvidia-settings does not give CurrentMetaMode")
    return v.split("::", 1)[1].strip() if "::" in v else v.strip()


DPY_NAME = re.compile(r"\s*([A-Za-z][A-Za-z0-9._-]*)\s*:")      # DPY-0, HDMI-0, HDMI-A-1, DP-1-1, DP-0.1 (MST)


def metamode_dpy(text):
    """The display name an entry of a metamode starts with ("HDMI-A-1: 3840x2160_60 …" -> "HDMI-A-1"), or None."""
    m = DPY_NAME.match(text)
    return m.group(1) if m else None


def entry_for(entries, names):
    """The index of the metamode entry whose display is one of NAMES (a set of names one display goes by), or None."""
    for n, e in enumerate(entries):
        if metamode_dpy(e) in names:
            return n
    return None


def same_display(name, aliases):
    """Every name the display NAME goes by: itself, its connector, and the driver's other names for it."""
    conn = aliases.get(name, name)
    return {name, conn} | {k for k, v in aliases.items() if v == conn}


_UNSET = object()


def _norm_rotation(rot):
    if not rot:
        return None
    s = str(rot).strip()
    low = s.lower()
    if low in ("normal", "0", "none"):
        return None
    if low in ("left", "right", "inverted", "90", "180", "270"):
        return low if low in ("left", "right", "inverted") else s
    return None


def _is_portrait_rotation(rot):
    return str(rot or "").strip().lower() in ("left", "right", "90", "270")


def _parse_meta_options(entry):
    """Extract rotation, VRR token, ViewPortIn, and any extra driver options from a metamode entry."""
    rot = None
    vrr = None
    vin = None
    extras = []
    if "{" in entry and "}" in entry:
        inner = entry[entry.index("{") + 1:entry.rindex("}")]
        for raw in inner.split(","):
            tok = raw.strip()
            if not tok:
                continue
            k, sep, v = tok.partition("=")
            kl = k.strip().lower()
            vl = v.strip()
            if kl == "rotation" and sep:
                rot = _norm_rotation(vl)
            elif kl == "allowgsynccompatible" and sep:
                vrr = "AllowGSYNCCompatible=" + ("On" if vl.lower() == "on" else "Off")
            elif kl == "viewportin" and sep:
                m = re.match(r"(\d+)x(\d+)", vl)
                if m:
                    vin = (int(m.group(1)), int(m.group(2)))
            elif kl == "viewportout":
                continue
            else:
                extras.append(tok)
    return {"rotation": rot, "vrr": vrr, "vin": vin, "extras": extras}


def metamode_for(w, h, r, dpy, x=0, y=0, rotation=None, vin=None, token=_UNSET, extra=None):
    """Build an NVIDIA metamode entry preserving rotation, portrait ViewPortIn, and explicit VRR policy."""
    rot = _norm_rotation(rotation)
    if vin is None:
        vw, vh = (h, w) if _is_portrait_rotation(rot) else (w, h)
    else:
        vw, vh = int(vin[0]), int(vin[1])
    opts = ["ViewPortIn=%dx%d" % (vw, vh), "ViewPortOut=%dx%d+0+0" % (w, h)]
    if rot:
        opts.append("Rotation=%s" % rot)
    tok = vrr_metamode_token() if token is _UNSET else token
    if tok:
        opts.append(tok)
    if extra:
        opts.extend(extra)
    return "%s: %dx%d_%d @%dx%d +%d+%d {%s}" % (dpy, w, h, r, vw, vh, x, y, ", ".join(opts))


def meta_entries(text):
    """The display entries of a metamode ("A: … {…}, B: … {…}"), split at the commas outside braces."""
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def with_token(text, token=TOKEN):
    """A metamode string whose every display entry carries `token`."""
    parts = meta_entries(text)
    if len(parts) > 1:
        return ", ".join(_with_token1(p, token) for p in parts)
    return _with_token1(text, token)


def _with_token1(text, token=TOKEN):
    if not token:
        return text
    if token in text:
        return text
    text = re.sub(r",?\s*AllowGSYNCCompatible=\w+", "", text)
    if "{" in text and "}" in text:
        inner = text[text.index("{") + 1:text.rindex("}")].strip().strip(",").strip()
        return text[:text.index("{")] + "{" + (inner + ", " if inner else "") + token + "}"
    return text.rstrip() + " {" + token + "}"


def with_vrr_policy(text):
    """Apply AllowGSYNCCompatible=Off only when system Xorg config or user preference blocks VRR."""
    if not vrr_block_required():
        return text
    parts = meta_entries(text)
    out = []
    for p in parts:
        tok = vrr_metamode_token(p)
        out.append(_with_token1(p, tok) if tok == TOKEN else p)
    return ", ".join(out)


def set_metamode(text):
    """Set CurrentMetaMode through the NVIDIA driver. Protects systems with an active Xorg no-gsync block."""
    if not text or not text.strip():
        raise SetError("refused: empty metamode")
    if vrr_block_required():
        entries = meta_entries(text)
        if any(TOKEN not in e and "AllowGSYNCCompatible=On" not in e for e in entries):
            raise SetError("refused: a metamode without %s would permit variable refresh" % TOKEN)
    try:
        rc, out, err = _run("nvidia-settings", ["-a", "CurrentMetaMode=" + text], timeout=20)
    except store.Missing as e:
        raise SetError(str(e))
    if rc != 0 or "ERROR" in (out + err):
        line = [x for x in (err or out).strip().splitlines() if x.strip()]
        raise SetError(line[-1].strip() if line else "nvidia-settings refused the mode")


def check_metamode(want_name=None, names=None, require_token=_UNSET):
    """Read the metamode back. Returns it; raises SetError when the driver did not take that mode
    or when a required VRR token was stripped."""
    try:
        now = metamode()
    except store.Missing as e:
        raise SetError("the mode could not be read back (%s)" % e)
    entries = meta_entries(now)
    req = (TOKEN if vrr_block_required() else None) if require_token is _UNSET else require_token
    if req and any(req not in e for e in entries):
        raise SetError("the metamode in force has no %s (variable refresh is permitted): %s" % (req, now))
    if want_name:
        where = now
        if names and len(entries) > 1:
            n = entry_for(entries, names)
            if n is None:
                raise SetError("the driver did not take %s: %s is not in the metamode in force (%s)"
                               % (want_name, "/".join(sorted(names)), now))
            where = entries[n]
        if not re.search(r"(?<![\w.])%s(?![\w.])" % re.escape(want_name), where):
            raise SetError("the driver did not take %s; in force: %s" % (want_name, now))
    return now


def guarded_set_mode(new, seconds=None, output=None):
    """Change the mode of ONE display with the revert helper armed FIRST. new = (w, h, R); output = its
    xrandr name (None: the first / only one). Every other display keeps its mode, place, and rotation."""
    if backend() == "xrandr":
        return _guarded_xrandr(new, seconds, output)
    try:
        old = metamode()
    except store.Missing as e:
        raise SetError("%s: the mode was not changed" % e)
    entries = meta_entries(old)
    aliases = dpy_aliases() if (output and len(entries) > 1) else {}
    idx = 0
    if output and len(entries) > 1:
        idx = entry_for(entries, same_display(output, aliases))
        if idx is None:
            raise SetError("%s is not in the metamode in force (%s): the mode was not changed" % (output, old))
    dpy = metamode_dpy(entries[idx]) if entries else None
    if not dpy:
        raise SetError("the metamode in force names no display (%s): the mode was not changed" % old)
    names = same_display(dpy, aliases) | ({output} if output else set())
    want = _build_nvidia_metamode(old, output or dpy, new[0], new[1], new[2])
    req_tok = TOKEN if any(TOKEN in e for e in meta_entries(want)) else None
    folder = guarded_change(with_vrr_policy(old), lambda: set_metamode(want),
                            lambda: check_metamode("%dx%d_%d" % new, names, require_token=req_tok), seconds)
    out_name = output or (aliases or (dpy_aliases() if dpy.startswith("DPY-") else {})).get(dpy, dpy)
    _GUARDED_MODES[folder] = {
        "backend": "nvidia",
        "output": out_name,
        "w": int(new[0]),
        "h": int(new[1]),
        "rate": float(new[2]),
        "metamode": with_vrr_policy(want),
    }
    store.log_change("display metamode", old, want, "nvidia-settings -a CurrentMetaMode")
    return folder


def _guarded_xrandr(new, seconds, output):
    try:
        outs = outputs(current=True)
    except store.Missing as e:
        raise SetError("%s: the mode was not changed" % e)
    lit = [o for o in outs if o.get("current")]
    o = next((x for x in outs if x["output"] == output), None) if output else (lit[0] if lit else None)
    if o is None or not o.get("current"):
        raise SetError("%s shows no picture: the mode was not changed" % (output or "no display"))
    rate = next((m["rate"] for m in o["modes"] if (m["w"], m["h"]) == (new[0], new[1]) and abs(m["rate"] - new[2]) < 0.006),
                float(new[2]))
    args = ["--output", o["output"], "--mode", "%dx%d" % (new[0], new[1]), "--rate", "%.2f" % rate]
    back = XR_PREFIX + json.dumps(xrandr_now(outs))

    def apply():
        try:
            rc, out, err = _run("xrandr", args, timeout=20)
        except store.Missing as e:
            raise SetError(str(e))
        if rc != 0:
            raise SetError((err or out).strip().splitlines()[-1] if (err or out).strip() else "xrandr refused the mode")

    def check():
        try:
            now = next((x for x in outputs(current=True) if x["output"] == o["output"]), None)
        except store.Missing as e:
            raise SetError("the mode could not be read back (%s)" % e)
        c = now and now.get("current")
        if not c or (c["w"], c["h"]) != (new[0], new[1]) or abs(c["rate"] - rate) > 0.05:
            raise SetError("xrandr did not take %dx%d at %s" % (new[0], new[1], rate_text(rate)))
    folder = guarded_change(back, apply, check, seconds)
    _GUARDED_MODES[folder] = {
        "backend": "xrandr",
        "output": o["output"],
        "w": int(new[0]),
        "h": int(new[1]),
        "rate": float(rate),
        "metamode": None,
    }
    store.log_change("display mode (xrandr)", "", " ".join(args), "xrandr")
    return folder


def guarded_change(back, apply, check, seconds=None):
    """The safety net around one change of the screen: the revert helper (modeguard.py) is started
    and armed with `back` (what restore() puts back) BEFORE apply() runs. apply() and check() raise
    SetError; when apply() fails nothing changed, when check() fails `back` is put back at once.
    Returns the helper's state folder (see guarded_set_mode)."""
    import subprocess
    import sys
    import tempfile
    import time
    seconds = KEEP_SECONDS if seconds is None else seconds
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    folder = tempfile.mkdtemp(prefix="nfua-settings-mode-", dir=base)
    try:
        subprocess.Popen([sys.executable or "/usr/bin/python3", GUARD, folder, str(seconds), back],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)                     # outlives Settings, whatever happens to it
    except OSError as e:
        raise SetError("the revert helper could not be started (%s): the mode was not changed" % e)
    end = time.monotonic() + 5
    while not os.path.exists(os.path.join(folder, "armed")):
        if time.monotonic() > end:
            guard_answer(folder, "kept")
            raise SetError("the revert helper did not start: the mode was not changed")
        time.sleep(0.02)
    try:
        apply()
    except SetError:
        guard_answer(folder, "kept")                                 # nothing changed: nothing to put back
        raise
    try:
        check()
    except SetError as e:
        guard_answer(folder, "kept")                                 # put it back ourselves, now, once
        try:
            restore(back)
            put = "The previous mode was put back."
        except SetError as e2:
            put = "The previous mode could NOT be put back (%s): %s." % (e2, BLACK_FIX)
        if screen_dark(layout_names(back)):                          # the link did not come back: wake it
            wake_screen(back)
            if screen_dark(layout_names(back)):
                put = "The previous mode was set again but the screen shows nothing: %s." % BLACK_FIX
        raise SetError("%s. %s" % (e, put))
    return folder


# ---- what the revert helper puts back: a driver metamode string, or (no NVIDIA driver) an xrandr layout
XR_PREFIX = "xrandr\t"              # + JSON list of xrandr arguments


def restore(old):
    """Put a layout back as the guard was given it, and check it. Raises SetError."""
    if old.startswith(XR_PREFIX):
        import json
        args = json.loads(old[len(XR_PREFIX):])
        try:
            rc, out, err = _run("xrandr", args, timeout=20)
        except store.Missing as e:
            raise SetError(str(e))
        if rc != 0:
            raise SetError((err or out).strip() or "xrandr refused the layout")
        want = layout_names(old)
        try:
            lit = {o["output"] for o in outputs(current=True) if o.get("current")}
        except store.Missing as e:
            raise SetError("the layout could not be read back (%s)" % e)
        if want and lit != set(want):
            raise SetError("the layout read back shows %s, not %s" % (", ".join(sorted(lit)) or "nothing", ", ".join(want)))
        return
    fixed = with_vrr_policy(old)
    set_metamode(fixed)
    req_tok = TOKEN if any(TOKEN in e for e in meta_entries(fixed)) else None
    check_metamode(require_token=req_tok)


def layout_names(old):
    """The outputs a layout lights: connector names of a metamode's entries (a driver's own DPY-n
    names are left out: they are not xrandr's), or the outputs of an xrandr layout not turned off."""
    if old.startswith(XR_PREFIX):
        import json
        args, names, i = json.loads(old[len(XR_PREFIX):]), [], 0
        while i < len(args):
            if args[i] == "--output" and i + 1 < len(args):
                j = i + 2
                group = []
                while j < len(args) and args[j] != "--output":
                    group.append(args[j])
                    j += 1
                if "--off" not in group:
                    names.append(args[i + 1])
                i = j
            else:
                i += 1
        return names
    names = [metamode_dpy(e) for e in meta_entries(old)]
    if any(n and n.startswith("DPY-") for n in names):
        al = dpy_aliases()
        names = [al.get(n, n) for n in names]
    return [n for n in names if n and not n.startswith("DPY-")]


def screen_dark(names=None):
    """True when the screen is black: no connected output shows a mode (or, with `names`, one of
    those outputs is connected without a mode in force: its HDMI link did not come up). False when
    it shows a picture, None when xrandr cannot tell."""
    try:
        outs = outputs()
    except store.Missing:
        return None
    if not outs:
        return False
    known = [o for o in outs if o["output"] in (names or ())]
    if known:
        return any(o.get("current") is None for o in known)
    return outs[0].get("current") is None


def wake_screen(old):
    """After a revert left the screen black: bring the link back, mildest step first, as the
    black-screen fix does. 1) `xrandr --output OUT --auto` for each dark output the layout uses (the
    ONLY mode set through xrandr on the NVIDIA path: it just trains the link at the monitor's
    preferred mode), immediately followed by 2) the old layout again (on the driver path: the
    metamode, so the token is back at once); 3) `display-fix` when that command is installed.
    Returns the list of steps taken; never raises."""
    steps = []
    names = layout_names(old)
    try:
        outs = outputs()
    except store.Missing as e:
        return ["xrandr cannot be read: %s" % e]
    if not screen_dark(names):
        return steps
    known = [o for o in outs if o["output"] in names]
    dark = [o["output"] for o in (known or outs[:1]) if o.get("current") is None]
    for out in dark:
        try:
            rc, _o, err = _run("xrandr", ["--output", out, "--auto"], timeout=15)
            steps.append("xrandr --output %s --auto: %s" % (out, "ok" if rc == 0 else (err.strip() or rc)))
        except store.Missing as e:
            steps.append(str(e))
    try:
        restore(old)
        steps.append("previous %s set again" % ("layout" if old.startswith(XR_PREFIX) else "metamode"))
    except SetError as e:
        steps.append("previous %s: %s" % ("layout" if old.startswith(XR_PREFIX) else "metamode", e))
    if screen_dark(names) and tool("display-fix"):
        try:
            rc, _o, _e = _run("display-fix", [], timeout=60)
            steps.append("display-fix: exit %s" % rc)
        except store.Missing as e:
            steps.append(str(e))
    if screen_dark(names):
        steps.append("still no picture")
    return steps


def guard_answer(folder, word):
    """Tell the revert helper "kept" or "revert"."""
    try:
        with open(os.path.join(folder, word), "w") as f:
            f.write(word + "\n")
    except OSError:
        pass                                                         # it then reverts by itself: the safe side


def guard_pid(folder):
    try:
        with open(os.path.join(folder, "pid")) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def guard_result(folder, timeout=None):
    """What the helper did: "kept", "reverted" or "failed: …" ("" when it never said). Removes its folder."""
    import shutil
    import time
    end = time.monotonic() + (KEEP_SECONDS + 10 if timeout is None else timeout)
    path, text = os.path.join(folder, "result"), ""
    while time.monotonic() < end:
        try:
            with open(path) as f:
                text = f.read().strip()
            break
        except OSError:
            time.sleep(0.05)
    if text and os.path.basename(folder).startswith("nfua-settings-mode-"):
        shutil.rmtree(folder, ignore_errors=True)
    return text


# ---------------------------------------------------------------- driver
def nv_query(attr):
    """A driver attribute as text, or None when the driver does not give it."""
    try:
        rc, out, _err = _run("nvidia-settings", ["-t", "-q", attr], timeout=6)
    except store.Missing:
        return None
    out = out.strip()
    if rc != 0 or not out or "ERROR" in out:
        return None
    return out.splitlines()[0].strip()


def nv_switch(attr):
    v = nv_query(attr)
    if v is None:
        raise store.NoScreen("this display's driver gives no %s (nvidia-settings)" % attr)
    return v == "1"


def nv_set_switch(attr, on):
    if attr not in NV_SWITCHES:
        raise SetError("not a switch Settings changes: %s" % attr)
    old = nv_query(attr)
    try:
        rc, out, err = _run("nvidia-settings", ["-a", "%s=%d" % (attr, 1 if on else 0)], timeout=10)
    except store.Missing as e:
        raise SetError(str(e))
    if rc != 0 or "ERROR" in (out + err):
        line = [x for x in (err or out).strip().splitlines() if x.strip()]
        raise SetError(line[-1].strip() if line else "nvidia-settings refused the change")
    store.log_change("driver %s" % attr, old, "1" if on else "0", "nvidia-settings -a")


def nv_rows(fields, nounits=False):
    """[{"bus": "0000:2b:00.0", "values": [text per field]}]: one row per card nvidia-smi lists (one call, no -i;
    the bus id first). Missing when no NVIDIA driver is active (nothing is started then) or nvidia-smi fails."""
    out = _out("nvidia-smi", ["--query-gpu=pci.bus_id," + ",".join(fields),
                              "--format=csv,noheader" + (",nounits" if nounits else "")], timeout=8)
    rows = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == len(fields) + 1:
            rows.append({"bus": _norm_bus(parts[0]), "values": parts[1:]})
    return rows


def _norm_bus(bus):
    try:
        from nfua_common import gpu as libgpu
        return libgpu.normal_bus_id(bus)
    except Exception:                                   # noqa: BLE001
        return (bus or "").strip().lower()


def _lib_cards():
    """The library's cards (nfua_common.gpu.cards: any vendor, wake-free), [] when it cannot read them."""
    try:
        from nfua_common import gpu as libgpu
        return libgpu.cards()
    except Exception:                                   # noqa: BLE001
        return []


def nv_pick(rows, cs=None):
    """THE NVIDIA card, by the GPU helper's rule (service/gpu_helper.py pick_card): the one that drives the
    desktop (boot_vga), else the lowest PCI bus id. A single row is that card whatever its bus id says."""
    if not rows:
        return None
    if len(rows) == 1:
        return rows[0]
    cs = _lib_cards() if cs is None else cs
    boot = {(c.get("slot") or "").lower() for c in cs if c.get("boot_vga")}
    ordered = sorted(rows, key=lambda r: r["bus"])
    return next((r for r in ordered if r["bus"] in boot), ordered[0])


def _watts(t):
    m = re.match(r"([\d.]+)", t or "")
    return ("%d W" % round(float(m.group(1)))) if m else ""


def _module_version(driver):
    try:
        from nfua_common import gpu as libgpu
        with open(libgpu.path(None, "sys/module", driver, "version"), encoding="utf-8") as f:
            return f.read().strip()
    except Exception:                                   # noqa: BLE001
        return ""


def gpu():
    """The graphics card that drives the desktop, any vendor, through nfua_common.gpu (H-34):
    {"name", "vendor", "driver" (the kernel driver and its version: "i915", "amdgpu", "nvidia 595.99.02"),
    "slot", "others" [names of the other usable cards], and for a card on NVIDIA's own driver "cap",
    "cap_default", "cap_max", "cap_card" (nvidia-smi, watts as text)}; {} when there is no card.
    nvidia-smi is started only while NVIDIA's driver is active (display._run's driver-present rule)."""
    cs = _lib_cards()
    try:
        from nfua_common import gpu as libgpu
        usable = libgpu.usable(cs)
        main = libgpu.display_card(usable)
    except Exception:                                   # noqa: BLE001
        usable, main = [], None
    rows = []
    try:
        rows = nv_rows(["name", "driver_version", "power.limit", "power.default_limit", "power.max_limit"])
    except store.Missing:
        pass
    nv = nv_pick(rows, cs)
    by_bus = {r["bus"]: r for r in rows}

    def name_of(c):
        r = by_bus.get((c.get("slot") or "").lower()) or (nv if c.get("driver") == "nvidia" and len(rows) == 1 else None)
        return r["values"][0] if r and c.get("driver") == "nvidia" else c.get("name") or ""

    if main is None:
        if not nv:
            return {}
        out = {"name": nv["values"][0], "vendor": "nvidia", "driver": "nvidia %s" % nv["values"][1], "slot": nv["bus"],
               "others": []}
    else:
        drv = main.get("driver") or ""
        r = by_bus.get((main.get("slot") or "").lower()) or (nv if drv == "nvidia" and len(rows) == 1 else None)
        version = r["values"][1] if (r and drv == "nvidia") else _module_version(drv) if drv else ""
        out = {"name": name_of(main), "vendor": main.get("vendor") or "", "driver": " ".join(x for x in (drv, version) if x),
               "slot": main.get("slot") or "", "others": [name_of(c) for c in usable if c is not main]}
    if nv:
        same = main is None or (main.get("driver") == "nvidia" and (len(rows) == 1 or nv["bus"] == out["slot"].lower()))
        out.update(cap=_watts(nv["values"][2]), cap_default=_watts(nv["values"][3]), cap_max=_watts(nv["values"][4]),
                   cap_card="" if same else nv["values"][0])       # the card the cap belongs to, when not the desktop's
    return out


def rc_loaded_at_login():
    """Does a login load ~/.nvidia-settings-rc (the autostart entry `nvidia-settings --load-config-only`)?
    The user's own autostart file of the same name overrides the system's (here it runs `true`)."""
    for path in (store.config_home("autostart", "nvidia-settings-autostart.desktop"),
                 "/etc/xdg/autostart/nvidia-settings-autostart.desktop"):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        if re.search(r"^Hidden\s*=\s*true", text, re.M | re.I):
            return False
        m = re.search(r"^Exec\s*=(.*)$", text, re.M)
        return bool(m and "--load-config-only" in m.group(1))
    return False


def nv_persistence():
    """In words: what becomes of a driver switch set here at the next login."""
    if rc_loaded_at_login():
        return "at once; at the next login the saved file ~/.nvidia-settings-rc sets it again"
    return ("at once; lasts until log-off (the next login starts with the driver's own value: "
            "~/.nvidia-settings-rc is not loaded at login here)")


# ---------------------------------------------------------------- variable refresh, compositor, scale
def _nv_vrr():
    """Query NVIDIA VRR attributes via nvidia-settings; returns (on, attrs) or None if unsupported."""
    g = nv_query("AllowGSYNC")
    c = nv_query("AllowGSYNCCompatible")
    if g is not None or c is not None:
        attrs = ([("AllowGSYNC", g)] if g is not None else []) + ([("AllowGSYNCCompatible", c)] if c is not None else [])
        if g is not None and c is not None:
            on = (g == "1") and (c == "1")
        else:
            on = (g == "1") if g is not None else (c == "1")
        return on, [k for k, _ in attrs]
    v = nv_query("AllowVRR")
    if v is not None:
        return (v == "1"), ["AllowVRR"]
    return None


def _xrandr_vrr():
    """Connected outputs from `xrandr --props` that advertise VRR: [{"output", "prop", "on"}]."""
    if not tool("xrandr"):
        return []
    try:
        out = _out("xrandr", ["--props"], timeout=8)
    except store.Missing:
        return []
    found, cur = [], None
    for line in out.splitlines():
        m = re.match(r"^(\S+) (connected|disconnected)\b", line)
        if m:
            cur = {"output": m.group(1), "props": {}} if m.group(2) == "connected" else None
            if cur is not None:
                found.append(cur)
            continue
        if cur is None:
            continue
        pm = re.match(r"^\s+(vrr_capable|VariableRefresh):\s*(\S+)", line)
        if pm:
            cur["props"][pm.group(1)] = pm.group(2).lower()
    vrr = []
    for o in found:
        p = o["props"]
        if p.get("vrr_capable") == "1" or ("vrr_capable" not in p and "VariableRefresh" in p):
            prop = "VariableRefresh" if "VariableRefresh" in p else "vrr_capable"
            on = p[prop] in ("1", "true", "on")
            vrr.append({"output": o["output"], "prop": prop, "on": on})
    return vrr


def gsync_status(nv_active=None):
    """{"supported", "backend", "on", "indicator", "permission", "xorg_blocked", "line"}."""
    blk = xorg_vrr_block()
    if nv_active is not False and nvidia_driver() and tool("gsync"):
        out = _out("gsync", ["status"], timeout=6)
        m = re.search(r"G-SYNC:\s*(\w+)", out)
        if not m:
            raise store.Missing("gsync status gave no answer (%s)" % (out.splitlines()[0] if out else "nothing"))
        ind = re.search(r"indicator:\s*(\w+)", out)
        per = re.search(r"permission:\s*(\w+)", out)
        return {"supported": True, "backend": "gsync", "on": m.group(1).lower() == "on",
                "indicator": bool(ind and ind.group(1).lower() == "on"),
                "permission": bool(per and per.group(1).lower() == "yes"),
                "xorg_blocked": blk["blocked"], "xorg_files": blk["files"],
                "line": out.splitlines()[0].strip()}
    if nv_active is not False and nvidia_driver() and tool("nvidia-settings"):
        nv = _nv_vrr()
        if nv is not None:
            on, _attrs = nv
            return {"supported": True, "backend": "nvidia", "on": on, "indicator": False, "permission": True,
                    "xorg_blocked": blk["blocked"], "xorg_files": blk["files"],
                    "line": "Variable refresh: %s (driver)" % ("on" if on else "off")}
    vrr = _xrandr_vrr()
    if vrr:
        on = any(o["on"] for o in vrr)
        line = ", ".join("%s: %s=%s" % (o["output"], o["prop"], "1" if o["on"] else "0") for o in vrr)
        return {"supported": True, "backend": "xrandr", "output": vrr[0]["output"], "prop": vrr[0]["prop"],
                "on": on, "indicator": False, "permission": True,
                "xorg_blocked": False, "xorg_files": [],
                "line": line}
    raise store.Missing("variable refresh is not supported on this display")


def vrr_supported():
    """True when `gsync` (with NVIDIA driver) or a native VRR backend answers."""
    if nvidia_driver() and tool("gsync"):
        return True
    try:
        return bool(gsync_status().get("supported"))
    except store.Missing:
        return False


def _sync_metamode_vrr(on):
    """Update AllowGSYNCCompatible=On/Off in the live CurrentMetaMode when present."""
    live = _read_metamode_safe()
    if not live:
        return
    tok = "AllowGSYNCCompatible=On" if on else "AllowGSYNCCompatible=Off"
    updated = with_token(live, tok)
    if updated != live:
        set_metamode(updated)


def gsync_set(on):
    if nvidia_driver() and tool("gsync"):
        try:
            rc, out, err = _run("gsync", ["on" if on else "off"], timeout=15)
        except store.Missing as e:
            raise SetError(str(e))
        if rc != 0:
            raise SetError("gsync %s failed: %s" % ("on" if on else "off", (err or out)[-300:]))
        if not xorg_vrr_block()["blocked"]:
            try:
                save_vrr_pref(bool(on))
            except OSError:
                pass
        store.log_change("G-SYNC", "off" if on else "on", "on" if on else "off", "gsync")
        return
    if nvidia_driver() and tool("nvidia-settings"):
        nv = _nv_vrr()
        if nv is not None:
            _cur, attrs = nv
            val = 1 if on else 0
            args = (["-a", "AllowGSYNC=%d" % val, "-a", "AllowGSYNCCompatible=%d" % val]
                    if "AllowGSYNC" in attrs else ["-a", "%s=%d" % (attrs[0], val)])
            try:
                rc, out, err = _run("nvidia-settings", args, timeout=10)
            except store.Missing as e:
                raise SetError(str(e))
            if (rc != 0 or "ERROR" in (out + err)) and args == ["-a", "AllowGSYNC=%d" % val, "-a", "AllowGSYNCCompatible=%d" % val] and "AllowGSYNCCompatible" not in attrs:
                rc, out, err = _run("nvidia-settings", ["-a", "AllowGSYNC=%d" % val], timeout=10)
            if rc != 0 or "ERROR" in (out + err):
                line = [x for x in (err or out).strip().splitlines() if x.strip()]
                raise SetError(line[-1].strip() if line else "nvidia-settings refused variable refresh")
            if not xorg_vrr_block()["blocked"]:
                try:
                    save_vrr_pref(bool(on))
                except OSError:
                    pass
            try:
                _sync_metamode_vrr(bool(on))
            except SetError:
                pass
            store.log_change("Variable refresh", "off" if on else "on", "on" if on else "off", "nvidia-settings -a")
            return
    vrr = _xrandr_vrr()
    if vrr:
        val = "1" if on else "0"
        for o in vrr:
            try:
                rc, out, err = _run("xrandr", ["--output", o["output"], "--set", o["prop"], val], timeout=10)
            except store.Missing as e:
                raise SetError(str(e))
            if rc != 0:
                line = (err or out).strip().splitlines()
                raise SetError(line[-1].strip() if line else "xrandr refused variable refresh")
        if not xorg_vrr_block()["blocked"]:
            try:
                save_vrr_pref(bool(on))
            except OSError:
                pass
        store.log_change("Variable refresh", "off" if on else "on", "on" if on else "off", "xrandr --set")
        return
    raise SetError("variable refresh is not supported on this display")


def _xfconf(channel, prop):
    rc, out, err = _run("xfconf-query", ["-c", channel, "-p", prop], timeout=5)
    if rc != 0 and store.xfconf_unreachable(err):
        raise store.NoScreen(store.NO_BUS)
    return out.strip() if rc == 0 else None


def compositor():
    v = _xfconf(*COMPOSITING)
    if v is None:
        raise store.Missing("xfconf has no %s %s" % COMPOSITING)
    return v == "true"


def compositor_set(on):
    try:
        rc, out, err = _run("xfconf-query", ["-c", COMPOSITING[0], "-p", COMPOSITING[1], "-s", "true" if on else "false"])
    except store.Missing as e:
        raise SetError(str(e))
    if rc != 0:
        raise SetError((err or out).strip() or "xfconf-query refused the change")
    store.log_change("xfwm4 compositor", "off" if on else "on", "on" if on else "off", "xfconf-query")


def compositor_watch_cmd():
    """The command whose output lines announce a change of xfwm4's settings."""
    exe = tool("xfconf-query")
    return [exe, "-c", COMPOSITING[0], "-m"] if exe else None


def scale():
    """{"gtk": window scaling factor or None, "qt": QT_SCREEN_SCALE_FACTORS of ~/.xsessionrc or None,
    "shell": the shell's scale setting (nfua_common.scale, scale.json; applied at sign-in) or None,
    "session": the scale this session runs at (its Qt factor, set at sign-in from the shell scale) or None}.
    GDK's window scaling is a whole number (1 at 150 % and 175 %): never the scale itself (H-21)."""
    try:
        v = _xfconf(*SCALING)
    except store.Missing:
        v = None
    qt = None
    try:
        with open(store.home(".xsessionrc"), encoding="utf-8", errors="replace") as f:
            m = re.search(r"QT_SCREEN_SCALE_FACTORS=([\d.]+)", f.read())
            qt = m.group(1) if m else None
    except OSError:
        pass
    shell = session = None
    try:
        from nfua_common import scale as libscale
        shell = float(libscale.shell_scale())
        session = libscale.from_qt_env(libscale.original_env())
    except Exception:                       # noqa: BLE001  (no library: only the details below)
        pass
    return {"gtk": v if v and re.fullmatch(r"\d+", v) else None, "qt": qt, "shell": shell, "session": session}


def percent(v):
    return "%d %%" % round(float(v) * 100)


def scale_parts(sc):
    """(the effective scale as text, [detail texts]) of a scale() reading, or (None, details) when nothing says it.
    The effective scale is the session's own (its Qt factor), else the shell setting; a setting that differs
    from the session's is added as "N % from the next sign-in". 175 % on a 1.75x laptop, never GDK's 100 %."""
    now = sc.get("session") or sc.get("shell") or (float(sc["gtk"]) if sc.get("gtk") else None)
    details = (["Xfce window scaling %s" % sc["gtk"]] if sc.get("gtk") else []) + \
              (["Qt programs %s" % sc["qt"]] if sc.get("qt") else [])
    if not now:
        return None, details
    text = percent(now)
    if sc.get("shell") and abs(float(sc["shell"]) - float(now)) > 0.01:
        text += "   ·   %s from the next sign-in" % percent(sc["shell"])
    return text, details


# ---------------------------------------------------------------- frame cap of Proton games
def cap_read():
    """{"DXVK_FRAME_RATE": int or None, "VKD3D_FRAME_RATE": int or None}; Missing when the file is not there."""
    try:
        with open(cap_file(), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        raise store.Missing("%s does not exist" % store.tilde(cap_file()))
    out = {}
    for var in CAP_VARS:
        m = re.search(r"^\s*%s=(\d+)\s*$" % var, text, re.M)
        out[var] = int(m.group(1)) if m else None
    return out


def cap_value():
    """The frame cap in force; 0 = no cap (also when the file sets none: the normal state since the Performance
    Presets own the cap, 2026-11-20)."""
    vals = cap_read()
    got = [v for v in vals.values() if v is not None]
    return min(got) if got else 0


def cap_write(value):
    """Both variables to `value` in the existing file, every other line kept (0 = no cap, DXVK's own meaning)."""
    v = int(value)
    if not (v == 0 or 30 <= v <= 1000):
        raise SetError("A frame cap is 30 to 1000 frames a second, or 0 for none.")
    try:
        with open(cap_file(), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        raise SetError("%s does not exist: the cap was never set up here" % store.tilde(cap_file()))
    old = cap_read()
    for var in CAP_VARS:
        hit = [i for i, line in enumerate(lines) if re.match(r"^\s*%s=" % var, line)]
        if hit:
            lines[hit[0]] = "%s=%d" % (var, v)
        else:
            lines.append("%s=%d" % (var, v))
    try:
        store.atomic_write(cap_file(), "\n".join(lines) + "\n")
    except OSError as e:
        raise SetError("could not write %s: %s" % (store.tilde(cap_file()), e))
    store.log_change("Proton frame cap", min([x for x in old.values() if x is not None] or [0]), v, store.tilde(cap_file()))


# ---------------------------------------------------------------- everything the readout shows
class _NoDriverScreen(Exception):
    pass


def read():
    """One reading of every line. A part that cannot be read is None / {} / an "error" text: never an exception."""
    d = {"errors": {}}

    def part(key, fn, default=None):
        try:
            d[key] = fn()
        except store.Missing as e:
            d[key] = default
            d["errors"][key] = str(e)
        except Exception as e:                       # a tool's odd answer must not take the page down
            d[key] = default
            d["errors"][key] = "could not be read: %s" % e

    part("outputs", outputs, [])
    part("backend", backend, "nvidia")
    part("gsync", lambda: gsync_status(nv_active=(d["backend"] == "nvidia")))
    part("compositor", compositor)
    part("scale", scale, {})
    part("gpu", gpu, {})
    part("cap", cap_read, {})
    out = d["outputs"][0]["output"] if d["outputs"] else None
    nv = {}
    try:
        if d["backend"] == "xrandr":                 # no NVIDIA X screen (Intel, AMD, an offload laptop): no
            raise _NoDriverScreen()                  # nvidia-settings call past backend()'s one probe (H-34)
        for attr in ("SyncToVBlank", "AllowFlipping", "CurrentMetaMode", "NvidiaDriverVersion"):
            nv[attr] = nv_query(attr)
        if out:
            for attr in ("CurrentColorSpace", "ColorRange", "Dithering", "CurrentDitheringDepth", "DisplayVRRMode",
                         "DisplayVRREnabled", "RefreshRate"):
                nv[attr] = nv_query("[dpy:%s]/%s" % (out, attr))
    except _NoDriverScreen:
        pass
    except Exception as e:
        d["errors"]["driver"] = str(e)
    d["nv"] = nv
    try:
        import displaylink
        d["link"] = displaylink.inspect(d.get("outputs"), nv)
    except Exception:
        d["link"] = {}
    d["warnings"] = warnings(d)
    return d


def top_rate(output):
    """The highest refresh rate the monitor offers at its mode in force's resolution."""
    cur = output.get("current")
    if not cur:
        return None
    rs = rates(output, cur["w"], cur["h"])
    return rs[0] if rs else None


def warnings(d):
    """Lines for what adds input lag (against compositor off, variable refresh off, the highest refresh rate)."""
    out = []
    if d.get("compositor"):
        out.append("The compositor is on: every frame waits for it (more input lag).")
    if d.get("gsync") and d["gsync"]["on"]:
        out.append("Variable refresh is on: it can flicker and adds a few ms of lag.")
    o = d["outputs"][0] if d.get("outputs") else None
    if o and o.get("current"):
        best = top_rate(o)
        if best and o["current"]["rate"] < best - 0.5:
            out.append("The refresh rate is %s; the monitor offers %s at this resolution." %
                       (rate_text(o["current"]["rate"]), rate_text(best)))
    elif o is not None:
        out.append("The monitor has no mode in force (a black screen): %s." % BLACK_FIX)
    return out


# ---------------------------------------------------------------- persistent kept display mode (sign-in restore)
def saved_mode_file():
    """Path to the persisted kept display mode JSON (overrideable via $NFUA_SETTINGS_DISPLAY_MODE or XDG_CONFIG_HOME/HOME)."""
    import wire  # noqa: F401
    from nfua_common import paths
    env = os.environ.get("NFUA_SETTINGS_DISPLAY_MODE")
    if env:
        return paths.guard(env)
    return paths.config_dir("settings", "display-mode.json")


def autostart_file():
    """User autostart entry restoring the kept display mode at sign-in."""
    import wire  # noqa: F401
    from nfua_common import paths
    return paths.guard(store.config_home("autostart", DISPLAY_AUTOSTART))


def autostart_text():
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Restore display mode\n"
            "Comment=Settings > Display: restores the kept resolution and refresh rate at sign-in\n"
            "Exec=nfua-settings --apply-display-mode\n"
            "NoDisplay=true\n"
            "X-GNOME-Autostart-enabled=true\n"
            "OnlyShowIn=XFCE;\n")


def _read_metamode_safe():
    try:
        return metamode()
    except store.Missing:
        return None


def _build_nvidia_metamode(live_meta, output, w, h, r):
    """Build a metamode string updating only `output` when multi-monitor, preserving rotation,
    portrait ViewPortIn, extra driver options, and explicit user/system VRR policy."""
    entries = meta_entries(live_meta) if live_meta else []
    aliases = dpy_aliases() if (output and entries) else {}
    idx = entry_for(entries, same_display(output, aliases)) if (output and entries) else (0 if entries else None)
    if idx is None:
        return metamode_for(w, h, r, output)
    entry = entries[idx]
    dpy = metamode_dpy(entry) or output
    pos = re.search(r"\+(\d+)\+(\d+)", re.sub(r"\{.*?\}", "", entry))
    x, y = (int(pos.group(1)), int(pos.group(2))) if pos else (0, 0)
    opts = _parse_meta_options(entry)
    rot = opts["rotation"]
    if rot is None and opts["vin"]:
        # Infer portrait orientation if ViewPortIn was swapped relative to the entry's physical WxH
        mm = re.search(r":\s*(\d+)x(\d+)_\d+", entry)
        if mm and (int(mm.group(1)), int(mm.group(2))) == (opts["vin"][1], opts["vin"][0]) and int(mm.group(1)) != int(mm.group(2)):
            rot = "left"
    tok = vrr_metamode_token(entry)
    mine = metamode_for(w, h, r, dpy, x, y, rotation=rot, token=tok, extra=opts["extras"])
    def _keep_other(e):
        t = vrr_metamode_token(e)
        return _with_token1(e, t) if t == TOKEN and vrr_block_required() else e
    return ", ".join(mine if n == idx else _keep_other(e) for n, e in enumerate(entries))


def save_kept_mode(output=None, w=None, h=None, rate=None, backend_name=None, metamode=None, folder=None):
    """Atomically save the kept display mode to display-mode.json and ensure the sign-in autostart entry exists."""
    captured = _GUARDED_MODES.pop(folder, {}) if folder else {}
    backend_name = backend_name or captured.get("backend")
    output = output or captured.get("output")
    w = captured.get("w") if w is None else w
    h = captured.get("h") if h is None else h
    rate = captured.get("rate") if rate is None else rate
    meta_str = metamode if metamode is not None else captured.get("metamode")

    if backend_name is None:
        backend_name = backend()
    if backend_name not in ("nvidia", "xrandr"):
        raise SetError("unknown display backend %r" % (backend_name,))

    if output is None or w is None or h is None or rate is None:
        outs = outputs(current=True)
        lit = [o for o in outs if o.get("current")]
        target = next((o for o in outs if o["output"] == output), None) if output else (lit[0] if lit else None)
        if target is None or not target.get("current"):
            raise SetError("cannot save display mode: no active output")
        cur = target["current"]
        output = output or target["output"]
        w = cur["w"] if w is None else w
        h = cur["h"] if h is None else h
        rate = cur["rate"] if rate is None else rate

    w_i, h_i, rate_f = int(w), int(h), float(rate)
    if backend_name == "nvidia":
        r_clean = clean_rate(rate_f) or int(round(rate_f))
        if not meta_str:
            live = _read_metamode_safe()
            meta_str = _build_nvidia_metamode(live, output, w_i, h_i, r_clean)
        else:
            meta_str = with_vrr_policy(meta_str)
    else:
        meta_str = None

    data = {
        "backend": backend_name,
        "output": str(output),
        "w": w_i,
        "h": h_i,
        "rate": rate_f,
        "metamode": meta_str,
    }
    path = saved_mode_file()
    store.atomic_write(path, json.dumps(data, indent=1) + "\n")
    auto_path = autostart_file()
    store.atomic_write(auto_path, autostart_text())
    store.log_change("display mode (saved)", "", "%s %dx%d@%.2f (%s)" % (output, w_i, h_i, rate_f, backend_name),
                     store.tilde(path))
    return data


def _valid_saved_mode(data):
    if not isinstance(data, dict):
        return None
    b = data.get("backend")
    out = data.get("output")
    w = data.get("w")
    h = data.get("h")
    rate = data.get("rate")
    meta = data.get("metamode")
    if b not in ("nvidia", "xrandr"):
        return None
    if not isinstance(out, str) or not out.strip():
        return None
    if isinstance(w, bool) or not isinstance(w, int) or w <= 0:
        return None
    if isinstance(h, bool) or not isinstance(h, int) or h <= 0:
        return None
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or float(rate) <= 0:
        return None
    if meta is not None:
        if not isinstance(meta, str):
            return None
        meta = with_vrr_policy(meta) if meta.strip() else None
    return {
        "backend": b,
        "output": out.strip(),
        "w": w,
        "h": h,
        "rate": float(rate),
        "metamode": meta,
    }


def load_saved_mode(path=None):
    """Read and validate display-mode.json; returns None when missing or corrupt."""
    p = path or saved_mode_file()
    try:
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return None
    return _valid_saved_mode(raw)


def _select_nvidia_metamode(saved, out, w, h, rate):
    r_clean = clean_rate(rate) or int(round(rate))
    live = _read_metamode_safe()
    live_entries = meta_entries(live) if live else []
    if len(live_entries) > 1:
        return with_vrr_policy(_build_nvidia_metamode(live, out, w, h, r_clean))
    saved_meta = saved.get("metamode")
    if saved_meta:
        saved_entries = meta_entries(saved_meta)
        if len(saved_entries) == 1:
            return with_vrr_policy(saved_meta)
    return with_vrr_policy(_build_nvidia_metamode(live, out, w, h, r_clean))


def apply_saved_mode(plan_only=False):
    """Restore the saved kept display mode if connected, offered, and not already active.
    Never mutates displays from an automation session or when plan_only=True."""
    if not plan_only:
        import netedit
        why = netedit.session_gate("display mode is applied", sandbox=netedit.sandboxed())
        if why:
            return "Refused: %s." % why

    path = saved_mode_file()
    if not os.path.exists(path):
        return "No saved display mode."
    saved = load_saved_mode(path)
    if saved is None:
        return "Saved display mode is invalid or incomplete; nothing changed."

    out, w, h, rate = saved["output"], saved["w"], saved["h"], saved["rate"]
    try:
        outs = outputs()
    except store.Missing as e:
        return "Display mode not applied: %s." % e

    target = next((o for o in outs if o["output"] == out), None)
    if target is None:
        return "Saved output %s is disconnected; nothing changed." % out

    matches = [
        m for m in target.get("modes", [])
        if m["w"] == w and m["h"] == h and abs(m["rate"] - rate) <= RATE_TOLERANCE
    ]
    if not matches:
        return "Saved mode %dx%d at %s is not offered by %s; nothing changed." % (w, h, rate_text(rate), out)

    match_mode = min(matches, key=lambda m: abs(m["rate"] - rate))
    apply_rate = match_mode["rate"]

    cur = target.get("current")
    if cur and cur["w"] == w and cur["h"] == h and abs(cur["rate"] - rate) <= RATE_TOLERANCE:
        return "Display %s is already at %dx%d at %s; nothing changed." % (out, w, h, rate_text(apply_rate))

    use_nvidia = backend() == "nvidia"
    backend_label = "nvidia" if use_nvidia else "xrandr"
    if plan_only:
        return "Dry run: would apply %dx%d at %s on %s (%s)." % (w, h, rate_text(apply_rate), out, backend_label)

    if use_nvidia:
        want = _select_nvidia_metamode(saved, out, w, h, apply_rate)
        try:
            set_metamode(want)
        except SetError as e:
            return "Display mode not applied: %s." % e
        store.log_change("display mode (login)", "", want, "nvidia-settings -a CurrentMetaMode")
        return "Applied %dx%d at %s on %s (nvidia)." % (w, h, rate_text(apply_rate), out)

    args = ["--output", out, "--mode", "%dx%d" % (w, h), "--rate", "%.2f" % apply_rate]
    try:
        rc, out_txt, err_txt = _run("xrandr", args, timeout=20)
    except store.Missing as e:
        return "Display mode not applied: %s." % e
    if rc != 0:
        msg = (err_txt or out_txt).strip().splitlines()
        return "Display mode not applied: %s." % (msg[-1].strip() if msg else "xrandr refused the mode")
    store.log_change("display mode (login)", "", "%s %dx%d@%.2f" % (out, w, h, apply_rate), "xrandr")
    return "Applied %dx%d at %s on %s (xrandr)." % (w, h, rate_text(apply_rate), out)
