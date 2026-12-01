"""Graphics cards (0.2.10): which cards exist, which one renders a program, their numbers.

The GPU sweep's proposal (notes e847a40), merged from Overlay's `gpuinfo.py` and Presets'
`gpu.py`; Task Manager's C++ reader follows the same rules. Read only, no root, no Qt, stdlib.

    from nfua_common import gpu
    cs = gpu.cards()                       # [card dict] from sys/class/drm/cardN, by number; never "card0"
    u = gpu.usable(cs)                     # without firmware / virtual display drivers
    gpu.kind(cs)                           # "none" | "nvidia" | "amd" | "intel" | "hybrid" | "other" (by maker)
    g = gpu.real_gpus(cs)                  # 0.2.36: only real graphics processors (no management chip / USB dock)
    gpu.driver_family(cs)                  # 0.2.36: "nvidia" | "mesa" | "hybrid" | "none" (by driver family)
    card, how = gpu.render_card(cs, pid)   # the card that renders PID (the hybrid rule), and why
    g = gpu.numbers(card, sampler)         # sysfs numbers of a non-NVIDIA card (missing = absent)
    g = gpu.render_numbers(pid=pid, nvidia=my_nvml_reader)      # Overlay's one call
    gpu.dash(g.get("temp"), lambda v: "%d °C" % v)              # None -> "—"

A card dict: card ("card1"), index, path, vendor ("nvidia" | "amd" | "intel" | "other"),
vendor_id, device_id, driver, slot (= pci, "0000:03:00.0"), boot_vga, name, render (=
render_node, "/dev/dri/renderD128"), usable, real_gpu (0.2.36), power, state. Decisions go by DRIVER, not vendor: nouveau is
NVIDIA hardware on a Mesa driver (no NVML, no __GL_*, no power limit).

NVIDIA numbers are NOT read here: the caller passes its own NVML / nvidia-smi reader
(`nvidia(selector)`: None = the single-card path, else the card's PCI bus id), so an
NVIDIA-only computer keeps its exact old path. NVML bus ids: `normal_bus_id()`.

Root: `$NFUA_GPU_ROOT` (the sweep's name), else `$NFUA_SYSROOT` (nfua_common.hw's), else "/"
for every sys / proc / dev path. Stand-in trees: nfua_common.testing.gpu.

A sleeping card is never woken (0.2.32): `cards()` and `numbers()` read the wake-free
device/power/runtime_status first. For "suspended", "suspending" or "error" they read nothing
else from the device (no product_name, busy %, memory, hwmon, and no NVIDIA reader call): the
name comes from the last time the card was awake (or the vendor's plain name), and the card dict
says so: "power" (the runtime status, None when the file is missing) and "state" ("" awake,
"powered down", "unavailable" for "error"). Reading a sleeping laptop dGPU's numbers resumed it
every poll, and an old AMD card's firmware ended in runtime_status "error" until the next boot.

0.2.36 (the Overlay's last app-side rules, now here):
- "usable" = any display driver but firmware / virtual ones (the desktop may run on it: a server's
  management chip, a USB dock). A REAL GPU (`is_real_gpu`, `real_gpus`, `real_gpu_cards`, the card
  dict's "real_gpu") is a usable card on nvidia, amdgpu, radeon, i915, xe or nouveau of a known
  maker: the cards that give numbers, encode or render games. `render_numbers` counts only those,
  so one NVIDIA card next to a management chip stays a one-card computer (NVML's single-card path).
- `driver_family(cs)`: "nvidia" (only NVIDIA's driver), "mesa" (only Mesa drivers: an AMD APU next
  to a Radeon card too), "hybrid" (NVIDIA's driver next to a Mesa one), "none"; over the real GPUs.
  `kind()` keeps its meaning (by maker: the same APU + Radeon pair is "hybrid" there).
- A sleeping NVIDIA card is never asked: `render_numbers` reads the PCI device's wake-free
  power/runtime_status for a card listed only in /proc/driver/nvidia/gpus (no DRM card,
  `nvidia_sleeping()`), `render_card` skips NVML's process list (`nvidia_pids`) for a sleeping
  card, and the sleeping card's reading keeps the name the caller's reader gave while it was awake
  (else the vendor's plain name).
"""
import glob
import os
import re
import time

VENDORS = {"0x10de": "nvidia", "0x1002": "amd", "0x8086": "intel"}
MESA_DRIVERS = ("amdgpu", "radeon", "i915", "xe", "nouveau")
VAAPI = ("amdgpu", "radeon", "i915", "xe")                 # drivers ffmpeg / gsr encode on through VAAPI
NOT_USABLE = ("simpledrm", "efidrm", "vesadrm", "virtio_gpu", "virtio-gpu", "vmwgfx", "qxl", "bochs-drm",
              "bochs", "cirrus", "cirrus-qemu", "hyperv_drm")
VENDOR_NAMES = {"nvidia": "NVIDIA graphics", "amd": "AMD Radeon graphics", "intel": "Intel graphics"}
REAL_GPU_DRIVERS = ("nvidia",) + MESA_DRIVERS          # 0.2.36: drivers of a real graphics processor
ENGINES = (("3D", ("gfx", "render", "rcs")), ("Copy", ("sdma", "copy", "bcs")), ("Video Decode", ("dec", "video", "vcs")),
           ("Video Encode", ("enc",)), ("Video Processing", ("video-enhance", "vecs")), ("Compute", ("compute", "ccs")))
DASH = "—"
_CARD = re.compile(r"^card(\d+)$")
ASLEEP = {"suspended": "powered down", "suspending": "powered down", "error": "unavailable"}
_NAMES = {}                 # (root, card path, slot) -> product name read while the card was awake
_NV_NAMES = {}              # (root, bus) -> the name the caller's NVIDIA reader gave while the card was awake (0.2.36)


# ------------------------------------------------------------------------------ reading
def root(env=None):
    env = os.environ if env is None else env
    return env.get("NFUA_GPU_ROOT") or env.get("NFUA_SYSROOT") or "/"


def path(env, *parts):
    return os.path.join(root(env), *[p.lstrip("/") for p in parts])


def _read(p):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def _int(p):
    try:
        return int(_read(p))
    except (TypeError, ValueError):
        return None


def nvidia_present(env=None, cs=None):
    """NVIDIA's own driver drives a card (0.2.32): /proc/driver/nvidia/gpus has an entry, or a DRM
    card with vendor 0x10de is bound to the driver "nvidia" (CS: cards() already read, else read
    now). /dev/nvidiactl alone does not count: a static device node can exist on a computer
    without an NVIDIA card, and every open of it makes the kernel log an error."""
    try:
        if os.listdir(path(env, "proc/driver/nvidia/gpus")):
            return True
    except OSError:
        pass
    cs = cards(env) if cs is None else cs
    return any(c["vendor_id"] == "0x10de" and c["driver"] == "nvidia" for c in cs)


def power_state(card_path):
    """(runtime_status, state) of a card folder (sys/class/drm/cardN): the status from
    device/power/runtime_status (wake-free; None when missing) and "" when awake, "powered down"
    (suspended / suspending) or "unavailable" (error). Read it before any other device file."""
    st = _read(os.path.join(card_path, "device", "power", "runtime_status"))
    return st, ASLEEP.get(st or "", "")


def asleep(c):
    """True when card C sleeps NOW (a fresh, wake-free read; callers keep card dicts across polls)."""
    return bool(power_state(c["path"])[1])


def normal_bus_id(bus):
    """NVML's "00000000:2B:00.0" (or any case / domain width) -> "0000:2b:00.0" (the fdinfo / uevent form)."""
    b = (bus or "").strip().lower()
    dom, sep, rest = b.partition(":")
    if sep and rest.count(":") == 1:
        return "%04x:%s" % (int(dom, 16), rest) if re.fullmatch(r"[0-9a-f]+", dom) else b
    return b


# ------------------------------------------------------------------------------ cards
def cards(env=None):
    """Every DRM card under the root, in card-number order (not cardN-CONNECTOR, not renderD*)."""
    base = path(env, "sys/class/drm")
    try:
        names = os.listdir(base)
    except OSError:
        return []
    out = []
    for n in names:
        m = _CARD.match(n)
        if not m:
            continue
        d = os.path.join(base, n)
        dev = os.path.join(d, "device")
        power, state = power_state(d)                         # first, and wake-free (0.2.32)
        vid = (_read(os.path.join(dev, "vendor")) or "").lower()
        ue = {}
        for line in (_read(os.path.join(dev, "uevent")) or "").splitlines():
            k, _, v = line.partition("=")
            ue[k.strip()] = v.strip()
        try:
            drv = os.path.basename(os.readlink(os.path.join(dev, "driver")))
        except OSError:
            drv = ue.get("DRIVER", "")
        vendor = VENDORS.get(vid, "other")
        render = sorted(glob.glob(os.path.join(dev, "drm", "renderD*")))
        node = "/dev/dri/" + os.path.basename(render[0]) if render else None
        slot = (ue.get("PCI_SLOT_NAME") or "").lower() or None
        key = (root(env), d, slot)
        if state:                                             # asleep: never product_name
            name = _NAMES.get(key)
        else:
            name = _read(os.path.join(dev, "product_name"))
            if name:
                _NAMES[key] = name
        out.append({"card": n, "index": int(m.group(1)), "path": d, "vendor": vendor, "vendor_id": vid or None,
                    "device_id": (_read(os.path.join(dev, "device")) or "").lower() or None, "driver": drv or "",
                    "slot": slot, "pci": slot or "", "boot_vga": _read(os.path.join(dev, "boot_vga")) == "1",
                    "name": name or VENDOR_NAMES.get(vendor) or drv or n,
                    "render": node, "render_node": node, "usable": bool(drv) and drv not in NOT_USABLE,
                    "power": power, "state": state})
        out[-1]["real_gpu"] = is_real_gpu(out[-1])
    out.sort(key=lambda c: c["index"])
    return out


def usable(cs):
    """Every card but firmware / virtual display ones (a management chip and a USB dock count: the
    desktop may run on them). For the cards that give numbers or render games: real_gpus()."""
    return [c for c in cs if c["usable"]]


def usable_cards(env=None):
    return usable(cards(env))


def is_real_gpu(c):
    """0.2.36: a usable card on a driver of a real graphics processor (nvidia, amdgpu, radeon, i915,
    xe, nouveau) of a known maker. Not a server's management chip (ast), a USB dock (evdi / udl) or
    any other plain display driver."""
    return bool(c.get("usable")) and c.get("driver") in REAL_GPU_DRIVERS and c.get("vendor") in VENDOR_NAMES


def real_gpus(cs):
    """0.2.36: the real graphics processors among CS (is_real_gpu), in CS's order."""
    return [c for c in cs if is_real_gpu(c)]


def real_gpu_cards(env=None):
    return real_gpus(cards(env))


def nvidia_cards(cs):
    """Cards on NVIDIA's own driver. nouveau is Mesa."""
    return [c for c in cs if c["driver"] == "nvidia"]


def mesa_cards(cs):
    return [c for c in cs if c["driver"] in MESA_DRIVERS]


def has_nvidia(cs):
    return bool(nvidia_cards(cs))


def has_mesa(cs):
    return bool(mesa_cards(cs))


def kind(cs):
    """"none" | "nvidia" | "amd" | "intel" | "hybrid" (two or more usable cards of different
    vendors, or an NVIDIA card next to another) | "other"."""
    u = usable(cs)
    if not u:
        return "none"
    vendors = {c["vendor"] for c in u}
    if len(vendors) > 1 or (len(u) > 1 and not all(c["boot_vga"] for c in u) and any(c["boot_vga"] for c in u)):
        return "hybrid"
    return u[0]["vendor"]


def driver_family(cs):
    """0.2.36: the driver family of the real GPUs (what OpenGL / power levers go by): "nvidia"
    (only NVIDIA's driver), "mesa" (only Mesa drivers: AMD, Intel, nouveau, also an AMD APU next to
    a Radeon card), "hybrid" (NVIDIA's driver next to a Mesa one) or "none". kind() goes by maker."""
    g = real_gpus(cs)
    if not g:
        return "none"
    nv = nvidia_cards(g)
    if not nv:
        return "mesa"
    return "hybrid" if len(nv) < len(g) else "nvidia"


def display_card(cs):
    """The card that drives the desktop: boot_vga, else the first one."""
    for c in cs:
        if c["boot_vga"]:
            return c
    return cs[0] if cs else None


def games_card(cs):
    """The card games use when nothing says otherwise: a card that does not drive the desktop
    (the PRIME offload target), NVIDIA's first; else the desktop's card."""
    u = usable(cs)
    off = [c for c in u if not c["boot_vga"]]
    if off and any(c["boot_vga"] for c in u):
        return (nvidia_cards(off) or off)[0]
    return display_card(u)


# ------------------------------------------------------------------------------ per process
_UNITS = {"": 1, "B": 1, "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "kB": 1024}


def fdinfo(pid, env=None):
    """{slot: {"driver", "time": {engine: ns}, "cycles": {engine: (cycles, total)}, "capacity":
    {engine: n}, "vram": bytes, "clients": {ids}}} of one process; each drm-client-id once.
    Memory: drm-resident-* preferred over drm-memory-*; KiB / MiB / GiB / bytes. A process of
    another user (unreadable) gives {}."""
    out, seen = {}, set()
    d = path(env, "proc/%d/fdinfo" % int(pid))
    try:
        fds = os.listdir(d)
    except OSError:
        return out
    for fd in fds:
        txt = _read(os.path.join(d, fd))
        if not txt or "drm-pdev" not in txt:
            continue
        kv = {}
        for ln in txt.splitlines():
            k, sep, v = ln.partition(":")
            if sep:
                kv[k.strip()] = v.strip()
        slot, cid = kv.get("drm-pdev", "").lower(), kv.get("drm-client-id")
        if not slot or cid is None or (slot, cid) in seen:
            continue                                     # a DRM fd without a client id is not a client
        seen.add((slot, cid))
        e = out.setdefault(slot, {"driver": kv.get("drm-driver", ""), "time": {}, "cycles": {}, "capacity": {},
                                  "vram": 0, "clients": set()})
        e["clients"].add(cid)
        resident, memory = 0, 0
        for k, v in kv.items():
            bits = v.split()
            if not bits or not bits[0].isdigit():
                continue
            n = int(bits[0])
            if k.startswith("drm-engine-capacity-"):
                e["capacity"][k[20:]] = max(1, n)
            elif k.startswith("drm-engine-"):
                e["time"][k[11:]] = e["time"].get(k[11:], 0) + n
            elif k.startswith("drm-total-cycles-"):
                c = e["cycles"].get(k[17:], (0, 0))
                e["cycles"][k[17:]] = (c[0], c[1] + n)
            elif k.startswith("drm-cycles-"):
                c = e["cycles"].get(k[11:], (0, 0))
                e["cycles"][k[11:]] = (c[0] + n, c[1])
            elif k in ("drm-resident-vram0", "drm-resident-local0", "drm-resident-vram"):
                resident += n * _UNITS.get(bits[1] if len(bits) > 1 else "", 1)
            elif k == "drm-memory-vram":
                memory += n * _UNITS.get(bits[1] if len(bits) > 1 else "", 1)
        e["vram"] += resident or memory
    return out


def activity(e):
    """Engine time + cycles of one fdinfo entry (which card a program uses most)."""
    return sum(e["time"].values()) + sum(c for c, _t in e["cycles"].values())


def engine_group(name):
    """An fdinfo engine name -> "3D" | "Copy" | "Video Decode" | ... ; the name itself when unknown."""
    for group, names in ENGINES:
        if name in names:
            return group
    return name


def proc_environ(pid, env=None):
    try:
        with open(path(env, "proc/%d/environ" % int(pid)), "rb") as f:
            raw = f.read()
    except (OSError, ValueError, TypeError):
        return {}
    out = {}
    for item in raw.split(b"\0"):
        k, sep, v = item.partition(b"=")
        if sep:
            out[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return out


def parse_dri_prime(value, cs=None):
    """DRI_PRIME's value -> a PCI slot ("pci-0000_03_00_0", or "1002:73bf" vendor:device when CS
    has that card), "other" (any other non-zero value: the card that is not the desktop's), or
    None ("0" / empty)."""
    v = (value or "").strip()
    if not v or v == "0":
        return None
    if v.startswith("pci-"):
        s = v[4:].replace("_", ":")
        if s.count(":") == 3:
            i = s.rfind(":")
            s = s[:i] + "." + s[i + 1:]
        return s.lower()
    m = re.fullmatch(r"([0-9a-fA-F]{4}):([0-9a-fA-F]{4})!?", v)
    if m and cs is not None:
        for c in cs:
            if (c["vendor_id"] or "").lower() == "0x" + m.group(1).lower() and (c["device_id"] or "").lower() == "0x" + m.group(2).lower():
                return c["slot"]
    return "other"


def render_card(cs, pid=None, nvidia_pids=None, env=None):
    """(card, how) that renders PID (a pid or a list of pids: the first with an answer wins)
    among the usable cards of CS (the hybrid rule; pass real_gpus(cs) for game cards only): 1. fdinfo
    (the slot with the most engine time); 2. NVML's graphics process list per awake NVIDIA card
    (`nvidia_pids(slot)`, never asked for a sleeping one, 0.2.36); 3. the
    environment (__NV_PRIME_RENDER_OFFLOAD=1, DRI_PRIME); 4. the desktop's card. Without a pid:
    games_card(). (None, "no card") without a usable card."""
    u = usable(cs)
    if not u:
        return None, "no card"
    if len(u) == 1:
        return u[0], "only card"
    pids = [pid] if isinstance(pid, int) or (isinstance(pid, str) and pid.isdigit()) else list(pid or ())
    if not pids:
        c = games_card(u)
        return c, "games card" if not c["boot_vga"] else "boot_vga"
    by_slot = {c["slot"]: c for c in u if c["slot"]}
    for p in pids:
        fi = {s: e for s, e in fdinfo(p, env).items() if s in by_slot and activity(e) > 0}
        if fi:
            return by_slot[max(fi, key=lambda s: activity(fi[s]))], "fdinfo"
        if nvidia_pids:
            for c in nvidia_cards(u):
                if asleep(c):                        # 0.2.36: NVML's process list would wake it
                    continue
                try:
                    if int(p) in (nvidia_pids(c["slot"]) or ()):
                        return c, "nvml processes"
                except Exception:                    # noqa: BLE001 (the caller's reader)
                    pass
        e = proc_environ(p, env)
        if e.get("__NV_PRIME_RENDER_OFFLOAD") == "1" and nvidia_cards(u):
            return nvidia_cards(u)[0], "environ __NV_PRIME_RENDER_OFFLOAD"
        prime = parse_dri_prime(e.get("DRI_PRIME"), u)
        if prime == "other":
            off = [c for c in u if not c["boot_vga"]]
            if off:
                return off[0], "environ DRI_PRIME"
        elif prime in by_slot:
            return by_slot[prime], "environ DRI_PRIME"
    return display_card(u), "boot_vga"


# ------------------------------------------------------------------------------ numbers
class Sampler:
    """Previous readings for the rate numbers (busy % from fdinfo, Intel energy -> W). One per app."""

    def __init__(self):
        self.prev = {}

    def rate(self, key, value, now=None):
        now = time.monotonic() if now is None else now
        prev = self.prev.get(key)
        self.prev[key] = (value, now)
        if value is None or not prev or prev[0] is None or now <= prev[1] or value < prev[0]:
            return None
        return (value - prev[0]) / (now - prev[1])

    def busy(self, pid, slot, env=None, now=None):
        """{"load": the busiest engine's %, "engine": its group} for PID on card SLOT between two
        calls (None at the first)."""
        e = fdinfo(pid, env).get(slot)
        now = time.monotonic() if now is None else now
        key = ("busy", root(env), int(pid), slot)
        prev = self.prev.get(key)
        self.prev[key] = (e, now)
        if not e or not prev or not prev[0] or now <= prev[1]:
            return None
        best, name, dt = None, None, (now - prev[1]) * 1e9
        for k, ns in e["time"].items():
            d = ns - prev[0]["time"].get(k, ns)
            if d >= 0:
                pct = 100.0 * d / dt / e["capacity"].get(k, 1)
                if best is None or pct > best:
                    best, name = pct, k
        for k, (cyc, tot) in e["cycles"].items():
            pc, pt = prev[0]["cycles"].get(k, (cyc, tot))
            if tot > pt and cyc >= pc:
                pct = 100.0 * (cyc - pc) / (tot - pt)
                if best is None or pct > best:
                    best, name = pct, k
        return None if best is None else {"load": round(min(100.0, best)), "engine": engine_group(name)}


_default = Sampler()


def _hwmon(dev, names):
    for h in sorted(glob.glob(os.path.join(dev, "hwmon", "hwmon*"))):
        if (_read(os.path.join(h, "name")) or "") in names:
            return h
    return None


def numbers(c, sampler=None, env=None, pid=None):
    """Numbers of a non-NVIDIA card from sysfs: load, vram_used / vram_total, gtt_used /
    gtt_total (bytes), temp (°C), power / power_limit (W), fan (%), fan_rpm, clock / clock_max /
    mem_clock (MHz), plus name / vendor / driver / card / pci. A number the driver does not give
    is left out (never an exception). Intel has no busy % in sysfs: with PID, the load comes from
    its fdinfo (two calls needed).

    0.2.32: a sleeping card (runtime_status suspended / suspending / error, read fresh) gives only
    the dict's names plus "state" ("powered down" / "unavailable"): no device read wakes it."""
    s = sampler or _default
    dev = os.path.join(c["path"], "device")
    drv = c["driver"]
    out = {"name": c["name"], "vendor": c["vendor"], "driver": drv, "card": c["card"], "pci": c["pci"]}
    state = power_state(c["path"])[1]
    if state:
        out["state"] = state
        return out

    def put(key, value):
        if value is not None:
            out[key] = value
    if drv in ("amdgpu", "radeon"):
        put("load", _int(os.path.join(dev, "gpu_busy_percent")))
        put("vram_used", _int(os.path.join(dev, "mem_info_vram_used")))
        put("vram_total", _int(os.path.join(dev, "mem_info_vram_total")) or None)
        put("gtt_used", _int(os.path.join(dev, "mem_info_gtt_used")))
        put("gtt_total", _int(os.path.join(dev, "mem_info_gtt_total")) or None)
        h = _hwmon(dev, ("amdgpu", "radeon"))
        if h:
            t = _int(os.path.join(h, "temp1_input"))
            put("temp", round(t / 1000) if t is not None else None)
            p = _int(os.path.join(h, "power1_average"))
            p = _int(os.path.join(h, "power1_input")) if p is None else p
            put("power", round(p / 1e6) if p is not None else None)
            cap = _int(os.path.join(h, "power1_cap"))
            put("power_limit", round(cap / 1e6) if cap else None)
            pwm = _int(os.path.join(h, "pwm1"))
            put("fan", round(pwm * 100 / 255) if pwm is not None else None)
            put("fan_rpm", _int(os.path.join(h, "fan1_input")))
            f = _int(os.path.join(h, "freq1_input"))
            put("clock", round(f / 1e6) if f else None)
            f = _int(os.path.join(h, "freq2_input"))
            put("mem_clock", round(f / 1e6) if f else None)
    elif drv in ("i915", "xe"):
        if drv == "i915":
            f = _int(os.path.join(c["path"], "gt_act_freq_mhz"))
            f = _int(os.path.join(c["path"], "gt_cur_freq_mhz")) if f is None else f
            fmax = _int(os.path.join(c["path"], "gt_max_freq_mhz"))
        else:
            fq = os.path.join(dev, "tile0", "gt0", "freq0")
            f = _int(os.path.join(fq, "act_freq"))
            f = _int(os.path.join(fq, "cur_freq")) if f is None else f
            fmax = _int(os.path.join(fq, "max_freq"))
        put("clock", f)
        put("clock_max", fmax or None)
        h = _hwmon(dev, (drv,))
        if h:
            t = _int(os.path.join(h, "temp1_input"))
            put("temp", round(t / 1000) if t is not None else None)
            cap = _int(os.path.join(h, "power1_max"))
            put("power_limit", round(cap / 1e6) if cap else None)
            w = s.rate(("energy", h), _int(os.path.join(h, "energy1_input")))
            put("power", round(w / 1e6) if w is not None else None)
        if pid and c["slot"]:
            b = s.busy(pid, c["slot"], env)
            if b:
                out["load"], out["engine"] = b["load"], b["engine"]
    elif drv == "nouveau":
        h = _hwmon(dev, ("nouveau",))
        t = _int(os.path.join(h, "temp1_input")) if h else None
        put("temp", round(t / 1000) if t is not None else None)
    return out


def _nvidia_buses(env=None):
    try:
        return sorted(normal_bus_id(b) for b in os.listdir(path(env, "proc/driver/nvidia/gpus")))
    except OSError:
        return []


def nvidia_sleeping(env=None):
    """0.2.36: (bus, "powered down" / "unavailable") of the first card listed in
    /proc/driver/nvidia/gpus whose PCI device sleeps (sys/bus/pci/devices/<bus>/power/runtime_status,
    wake-free), else None. For a card no DRM card shows."""
    for bus in _nvidia_buses(env):
        st = ASLEEP.get(_read(path(env, "sys/bus/pci/devices", bus, "power", "runtime_status")) or "")
        if st:
            return bus, st
    return None


def _nv_key(env, c=None, bus=None):
    return (root(env), normal_bus_id(c["slot"]) if c is not None and c["slot"] else bus or (c or {}).get("card"))


def render_numbers(env=None, pid=None, nvidia=None, nvidia_pids=None, sampler=None):
    """The numbers of the real GPU that renders PID (a pid, a callable giving one, or None), or
    None. `nvidia(selector)` reads an NVIDIA card (None = the single-card path, else its bus
    id). A pid is looked up only on multi-card or Intel machines (one NVIDIA card: no extra reads).
    Only real GPUs count (0.2.36): a management chip or a USB dock next to one NVIDIA card keeps
    the single-card path. A sleeping NVIDIA card (DRM card or only a /proc/driver/nvidia/gpus entry)
    is never asked: {name (the reader's last awake name, else the vendor's), vendor, driver, pci,
    state[, card, chosen_by]}."""
    every = cards(env)
    cs = real_gpus(every)
    if not cs:
        if not (nvidia and nvidia_present(env, every)):
            return None
        sleeping = nvidia_sleeping(env)
        if sleeping:                                       # no DRM card, the driver's card sleeps: not asked
            bus, state = sleeping
            return {"name": _NV_NAMES.get(_nv_key(env, bus=bus)) or VENDOR_NAMES["nvidia"], "vendor": "nvidia",
                    "driver": "nvidia", "pci": bus, "state": state}
        g = nvidia(None)
        buses = _nvidia_buses(env)
        if g and g.get("name") and len(buses) == 1:
            _NV_NAMES[_nv_key(env, bus=buses[0])] = g["name"]
        return g
    want_pid = len(cs) > 1 or cs[0]["driver"] in ("i915", "xe")
    p = (pid() if callable(pid) else pid) if want_pid else None
    c, how = render_card(cs, p, nvidia_pids, env) if p else ((cs[0], "only card") if len(cs) == 1 else (display_card(cs), "boot_vga"))
    if c["driver"] == "nvidia":
        key = _nv_key(env, c)
        state = power_state(c["path"])[1]                  # fresh and wake-free (0.2.32)
        if state:                                          # asleep: NVML / nvidia-smi would wake it
            return {"name": _NV_NAMES.get(key) or c["name"], "vendor": c["vendor"], "driver": "nvidia",
                    "card": c["card"], "pci": c["pci"], "state": state, "chosen_by": how}
        if not nvidia:
            return None
        g = nvidia(None) if len(cs) == 1 else nvidia(c["slot"])   # one NVIDIA card: exactly the old path
        if g and g.get("name"):
            _NV_NAMES[key] = g["name"]                     # the name shown while it sleeps later
        if g is not None and len(cs) > 1:
            g = dict(g, vendor="nvidia", driver="nvidia", card=c["card"], pci=c["pci"], chosen_by=how)
        return g
    g = numbers(c, sampler, env, p)
    g["chosen_by"] = how
    return g


def encode_card(env=None):
    """(api, card): "nvenc" with NVIDIA's driver loaded, "vaapi" on the desktop's AMD / Intel
    card (its render node), else ("software", None)."""
    cs = usable_cards(env)
    if nvidia_present(env, cs):
        return "nvenc", next((c for c in cs if c["driver"] == "nvidia"), None)
    vcs = [c for c in cs if c["driver"] in VAAPI and c["render"]]
    c = display_card([c for c in vcs if c["boot_vga"]] or vcs)
    return ("vaapi", c) if c else ("software", None)


def encoder(card):
    """The ffmpeg video encoder for CARD: "h264_nvenc" (NVIDIA's driver), "h264_vaapi" (Mesa
    VAAPI drivers), else "libx264" (the CPU)."""
    if card and card["driver"] == "nvidia":
        return "h264_nvenc"
    if card and card["driver"] in VAAPI and card["render"]:
        return "h264_vaapi"
    return "libx264"


def dash(value, fmt=None):
    """None -> "—", else FMT(value) (or str)."""
    if value is None:
        return DASH
    return fmt(value) if fmt else str(value)


def summary(env=None):
    """JSON-able facts (an app's --status / --plan)."""
    cs = cards(env)
    api, ec = encode_card(env)
    rc, how = render_card(cs, None, None, env)
    return {"cards": [{k: c[k] for k in ("card", "vendor", "driver", "slot", "boot_vga", "render", "name", "usable", "real_gpu",
                                          "power", "state")} for c in cs],
            "kind": kind(cs), "driver_family": driver_family(cs), "games_card": rc["card"] if rc else None, "games_card_why": how,
            "encode": api, "encode_card": ec["card"] if ec else None}

# ------------------------------------------------------------------------------ connectors, PCI parent (0.2.37)
PCI_ADDR = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$")


def connectors(env, card):
    """[(name, type)] of CARD's connectors (CARD: "card1" or a cards() entry) from the sys/class/drm
    folder listing alone, never a connector's files: card1-eDP-1 -> ("eDP-1", "eDP"). Wakes nothing.
    ENV: None = os.environ (the root as path() finds it). Moved in from the hardware setup (detect.py)."""
    if isinstance(card, dict):
        card = card.get("card")
    if not card:
        return []
    try:
        names = sorted(os.listdir(path(env, "sys/class/drm")))
    except OSError:
        return []
    out = []
    for n in names:
        if n.startswith(card + "-"):
            name = n[len(card) + 1:]
            out.append((name, re.sub(r"-\d+$", "", name)))
    return out


def pci_parent(env, slot):
    """The PCI device above SLOT (its upstream port / bridge) from the sysfs device path, or None when
    SLOT sits on the root bus or is not found: {"slot", "class", "bridge", "vendor_id", "device_id",
    "power_control", "runtime_status", "path"}. Reads only its class, ids and power-management files
    (no config space: a sleeping card behind it stays asleep). Moved in from the hardware setup."""
    if not slot:
        return None
    real = os.path.realpath(path(env, "sys/bus/pci/devices", slot))
    if not os.path.isdir(real):
        return None
    up = os.path.dirname(real)
    name = os.path.basename(up)
    if not PCI_ADDR.match(name):
        return None
    cls = (_read(os.path.join(up, "class")) or "").lower()
    return {"slot": name, "class": cls, "bridge": cls.startswith("0x0604"),
            "vendor_id": (_read(os.path.join(up, "vendor")) or "").lower() or None,
            "device_id": (_read(os.path.join(up, "device")) or "").lower() or None,
            "power_control": _read(os.path.join(up, "power", "control")),
            "runtime_status": _read(os.path.join(up, "power", "runtime_status")),
            "path": "/sys/bus/pci/devices/" + name}



def main(argv=None):
    import json
    import sys
    print(json.dumps(summary(), indent=1))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
