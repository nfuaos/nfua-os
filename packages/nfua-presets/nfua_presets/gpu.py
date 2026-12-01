"""Which graphics cards this PC has, and which one renders a game: the library's reader
`nfua_common.gpu` (audit H-41: no second copy of it here; needs 0.2.36, wire.LIBRARY) plus the
presets' own words.

    cards(env)                    nfua_common.gpu.cards: [card dicts], one per DRM card
    nvidia(cs) / mesa(cs)         the cards on NVIDIA's own driver / on a Mesa driver (the library's)
    usable(cs)                    the real graphics processors (nfua_common.gpu.real_gpus, 0.2.36):
                                  nvidia, amdgpu, radeon, i915, xe, nouveau of a known maker; not a
                                  server's management chip or a USB dock
    kind(cs)                      "nvidia" | "mesa" | "hybrid" | "none": nfua_common.gpu.driver_family
                                  (by driver family, 0.2.36; the library's kind() goes by maker)
    render_card(cs, pids, env)    (card, why): the library's hybrid rule over the real GPUs, the reason
                                  in the presets' words

Everything is read under the library's root variable `$NFUA_GPU_ROOT` (else `$NFUA_SYSROOT`, the
harness's hardware profiles; unset = "/"). A card dict is the library's: card, index, path,
vendor, vendor_id, device_id, driver ("" when unknown), slot (lower case, None without a PCI
slot), pci, boot_vga, name, render, usable, real_gpu, power (the raw runtime status) and state (""
awake, "powered down", "unavailable"). A sleeping card is never woken (the library reads only its
runtime status, audit H-09) and still counts for the levers.
"""
from nfua_common import gpu as _gpu

cards = _gpu.cards
usable = _gpu.real_gpus
nvidia = _gpu.nvidia_cards
mesa = _gpu.mesa_cards
kind = _gpu.driver_family

# the library's reason -> the presets' words (shown in the plans: "games render on X (why)")
WHY = {"no card": "no usable graphics card", "only card": "the only graphics card",
       "fdinfo": "the running game uses it", "nvml processes": "the running game uses it",
       "games card": "games are offloaded to it (PRIME)"}


def render_card(cs, pids=(), env=None):
    """(card, why) of the card that renders a game, or (None, why) without a usable card.
    PIDS: running game processes (first one with an answer wins). nfua_common.gpu.render_card over the
    real GPUs:
    the game's fdinfo, its environment (PRIME offload), else the desktop's card; no game: the
    card games are offloaded to."""
    pids = [p for p in (pids or ()) if str(p).isdigit()]
    c, how = _gpu.render_card(_gpu.real_gpus(cs), pids, None, env)
    if how.startswith("environ"):
        return c, "the running game is offloaded to it"
    if how == "boot_vga":
        return c, ("the running game is not offloaded: it uses the desktop's card" if pids else "it drives the desktop")
    return c, WHY.get(how, how)
