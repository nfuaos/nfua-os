"""The Overlay's view of the graphics cards: the library's reader `nfua_common.gpu` plus the few
things only the Overlay has (audit H-41: no second copy of the reader here).

Everything that reads sysfs / proc (card list, fdinfo, environ, the hybrid rule, sysfs numbers,
the encoder card, the NVIDIA-driver test, the sleeping-card rules) is `nfua_common.gpu` (needs
0.2.36, wire.LIBRARY), under its root variable `$NFUA_GPU_ROOT` (else `$NFUA_SYSROOT`, the
harness's hardware profiles; unset = "/"). NVIDIA numbers come from the caller's NVML /
nvidia-smi reader (`stats.py`), matched by PCI bus id.

From the library since 0.2.36 (were app-side rules here):
- `usable_cards` = `gpu.real_gpu_cards`: only cards on a driver that gives numbers or encodes
  (nvidia, amdgpu, radeon, i915, xe, nouveau) of a known maker count; a server's management chip
  or a USB dock does not turn one NVIDIA card into a "several cards" computer.
- `numbers` = `gpu.render_numbers` with the Overlay's sampler: a sleeping NVIDIA card is never
  asked (no DRM card: its PCI device's runtime_status; NVML's process list skipped), and keeps the
  name NVML gave while it was awake.
App-only by nature: `capture_vendor` (gpu-screen-recorder's card), `summary` (--status / --plan),
`text` (the panel line).
"""
from nfua_common import gpu as _gpu

# the library's, under the names the Overlay's callers use
root = _gpu.root
path = _gpu.path
cards = _gpu.cards
display_card = _gpu.display_card
nvidia_present = _gpu.nvidia_present
encode_card = _gpu.encode_card
usable_cards = _gpu.real_gpu_cards                                      # numbers / encoders: real GPUs only

FIELDS = ("temp", "load", "vram", "clock", "fan", "power")              # the panel line, in order
_SAMPLER = _gpu.Sampler()                                               # busy % / energy between two polls


def busy_from_fdinfo(pid, pci, env=None, now=None):
    """The busiest engine's % for `pid` on card `pci` between two calls (None at the first)."""
    b = _SAMPLER.busy(pid, pci, env, now)
    return None if b is None else b["load"]


def numbers(env=None, pid=None, nvidia=None, nvidia_pids=None):
    """The numbers of the card that renders `pid` (a pid, a callable giving one, or None), or None:
    nfua_common.gpu.render_numbers. `nvidia(selector)` reads an NVIDIA card (selector None = the
    single-card path, else its PCI bus id). A pid is looked up only on computers with several cards
    or an Intel card."""
    return _gpu.render_numbers(env, pid, nvidia, nvidia_pids, _SAMPLER)


def capture_vendor(env=None):
    """The vendor gpu-screen-recorder encodes on: it uses the card that drives the X screen
    (boot_vga); 'none' without a usable card."""
    cs = usable_cards(env)
    c = display_card(cs)
    if c is None:
        return "nvidia" if nvidia_present(env, cs=cs) else "none"
    if c["driver"] == "nvidia":
        return "nvidia"
    return c["vendor"] if c["driver"] in _gpu.VAAPI else "none"


def summary(env=None):
    """JSON-able facts for --plan / --status."""
    api, ec = encode_card(env)
    return {"cards": [dict({k: c[k] for k in ("card", "vendor", "driver", "pci", "boot_vga", "render", "name")},
                           usable=c["real_gpu"], **({"state": c["state"]} if c["state"] else {})) for c in cards(env)],
            "encode": api, "encode_card": ec["card"] if ec else None,
            "render_node": ec["render"] if ec and api == "vaapi" else None,
            "capture_vendor": capture_vendor(env)}


def text(g, fmt):
    """The panel's numbers line; every missing number is "—". `fmt` = nfua_common.fmt. A sleeping
    card: its name and "powered down" / "unavailable"."""
    dash = _gpu.DASH
    if g.get("state"):
        return "%s:  %s" % (g.get("name") or "Graphics card", g["state"])

    def n(key):
        return fmt.num(g[key], 0) if g.get(key) is not None else dash
    if g.get("vram_used") is not None and g.get("vram_total"):
        mem = "%s / %s" % (fmt.size(g["vram_used"]), fmt.size(g["vram_total"]))
    else:
        mem = dash
    bits = ["%s °C" % n("temp"), "load %s %%" % n("load") if g.get("load") is not None else "load " + dash,
            "memory " + mem, "%s MHz" % n("clock"),
            "fan %s %%" % n("fan") if g.get("fan") is not None else "fan " + dash, "%s W" % n("power")]
    return "%s:  %s" % (g.get("name") or "Graphics card", "  ·  ".join(bits))
