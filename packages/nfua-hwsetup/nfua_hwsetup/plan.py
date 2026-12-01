"""From what detect.py found to what would be installed: one plan per part, each saying why (pure, no I/O
but reading the repo's own files).

    parts = system_plan(detect.hybrid(), detect.nics())   # [xconf, bridge, route, regdomain]
    u = user_plan(detect.hybrid())                        # the iGPU part for Chromium-based apps

A part: {"id", "title", "install": bool, "why", "notes": [], "warnings": [], "files": [(dest, bytes, mode)],
         "after": [argv], "attrs": {sysfs path: value}, "sysctl": {key: value}}.
"""
import os

from nfua_hwsetup import detect

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
XCONF = "/etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf"
BRIDGE_RULE = "/etc/udev/rules.d/80-nfua-hybrid-gpu-bridge-pm.rules"
DGPU_PM_RULE = "/etc/udev/rules.d/80-nfua-hybrid-dgpu-pm.rules"
NVIDIA_SLEEP_MODPROBE = "/etc/modprobe.d/60-nfua-nvidia-sleep.conf"
NVIDIA_SLEEP_MARK = "# nfua-hwsetup, NVIDIA sleep memory preservation"
NVIDIA_SLEEP_DIRS = ("/etc/modprobe.d", "/usr/lib/modprobe.d", "/lib/modprobe.d")
SYSCTL = "/etc/sysctl.d/90-nfua-route-heal.conf"
DISPATCHER = "/etc/NetworkManager/dispatcher.d/90-nfua-route-heal"
ROUTE_SYSCTL = (("net.ipv4.conf.all.arp_ignore", "1"), ("net.ipv4.conf.all.arp_announce", "2"))
UNDO = "python3 install.py --system --undo"
HELPER_DIR = "/usr/local/libexec/nfua-hwsetup"
HELPER = HELPER_DIR + "/nfua-hwsetup-helper"
HELPER_CONF = "/etc/dbus-1/system.d/io.github.nfuaos.HwSetup1.conf"
HELPER_SERVICE = "/usr/share/dbus-1/system-services/io.github.nfuaos.HwSetup1.service"
HELPER_POLICY = "/usr/share/polkit-1/actions/io.github.nfuaos.hwsetup.policy"
COMMON_STUB = b"# NFUA helper bundle\n"
HELPER_BUNDLE = (
    HELPER_DIR + "/nfua_common/__init__.py",
    HELPER_DIR + "/nfua_common/automation.py",
    HELPER_DIR + "/nfua_common/data/automation.txt",
)
# the same helper as the package nfua-hwsetup ships it (NFUA OS, contract K1: install.py --system --destdir)
HELPER_BUS = "io.github.nfuaos.HwSetup1"
PACKAGED_HELPER = "/usr/libexec/nfua/nfua-hwsetup-helper"
PACKAGED_FIRSTBOOT = "/usr/libexec/nfua/nfua-gpu-firstboot"
DBUS_RELOAD = ["busctl", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReloadConfig"]
PART_IDS = ("xconf", "bridge", "route", "regdomain", "distributor")
# the name GRUB shows for this system: a drop-in read after /etc/default/grub (it wins over the
# GRUB_DISTRIBUTOR there), and a menu-colour keeper (see colors_script_text)
DISTRIBUTOR = "NFUA OS"
GRUB_DEFAULT = "/etc/default/grub"
GRUB_D = "/etc/default/grub.d"
DISTRIBUTOR_FILE = GRUB_D + "/60-nfua-distributor.cfg"
COLORS_SCRIPT = "/etc/grub.d/06_nfua_menu_colors"
UPDATE_GRUB = ["update-grub"]
GRUB_PROGRAMS = ("/usr/sbin/update-grub", "/usr/sbin/grub-mkconfig")


def _part(pid, title):
    return {"id": pid, "title": title, "install": False, "why": "", "notes": [], "warnings": [], "files": [],
            "after": [], "attrs": {}, "sysctl": {}}


def xconf_text(h):
    ig = h["igpu"]
    dg = h["dgpus"]
    outs = sorted({o for d in dg for o in d["outputs"]})
    return ("# nfua-hwsetup, hybrid GPU sleep. Installed because the integrated GPU (%s, %s, %s) drives the\n"
            "# built-in panel and the discrete GPU (%s) is only needed on request.\n"
            "# The X server no longer opens the discrete GPU as a second GPU screen, so it can power down.\n"
            "# Still works: PRIME render offload through the render node, DRI_PRIME=1 <program> (OpenGL, Vulkan).\n"
            "# Does not work while this file is here: screens on outputs wired to the discrete GPU (%s);\n"
            "# xrandr --listproviders shows one provider. Takes effect at the next sign-in. Remove: %s\n"
            "Section \"ServerFlags\"\n"
            "    Option \"AutoAddGPU\" \"off\"\n"
            "EndSection\n" % (ig["card"], ig["driver"], ig["slot"],
                              ", ".join("%s, %s, %s" % (d["card"], d["driver"], d["slot"]) for d in dg),
                              ", ".join(outs) or "none on this laptop", UNDO)).encode()


def bridge_rule_text(pairs):
    lines = ["# nfua-hwsetup, hybrid GPU sleep: the PCIe port above the discrete GPU may power down while the GPU",
             "# sleeps (runtime power management \"auto\"). Remove: %s" % UNDO]
    for d, b in pairs:
        lines.append("# %s above %s (%s)" % (b["slot"], d["slot"], d["driver"]))
        match = ['ACTION=="add|change"', 'SUBSYSTEM=="pci"', 'KERNEL=="%s"' % b["slot"]]
        if b.get("vendor_id"):
            match.append('ATTR{vendor}=="%s"' % b["vendor_id"])
        if b.get("device_id"):
            match.append('ATTR{device}=="%s"' % b["device_id"])
        lines.append(", ".join(match + ['ATTR{power/control}="auto"']))
    return ("\n".join(lines) + "\n").encode()


def sysctl_text(n, keys=ROUTE_SYSCTL, undo=UNDO):
    names = ", ".join("%s (%s)" % (p["name"], p["kind"]) for p in n["physical"])
    return ("# nfua-hwsetup, dual network route protection. Installed because this computer has %d physical\n"
            "# network interfaces: %s. With two of them up on one subnet (cable + wireless on the same\n"
            "# network) the kernel answers ARP for every address on every interface, so the router learns the\n"
            "# wrong port and replies flip between them. arp_ignore=1: answer only on the interface that holds\n"
            "# the address; arp_announce=2: always use that interface's own address as the ARP source.\n"
            "# Remove: %s\n" % (n["count"], names, undo)
            + "".join("%s = %s\n" % kv for kv in keys)).encode()


def dispatcher_bytes():
    with open(os.path.join(HERE, "system", "90-nfua-route-heal"), "rb") as f:
        return f.read()


def system_plan(h, n, rule_now=None, skip=(), grub=None, packaged=False):
    """RULE_NOW: the text of the bridge rule installed now (None = none), so a port this installer's own
    rule set to "auto" still counts as planned. SKIP: the part ids the user opted out of (the record's
    `skip`, set with install.py --system --skip ID): planned as skipped, whatever the hardware says.
    GRUB: what grub_state() read (None = not read: the distributor part plans nothing). PACKAGED: the package
    nfua-hwsetup's helper is installed (PACKAGED_HELPER exists): the Wi-Fi country helper part is dpkg's."""
    parts = [xconf_plan(h), bridge_plan(h, rule_now), route_plan(n), helper_plan(n, packaged),
             distributor_plan(grub, UNDO, update=True)]
    for p in parts:
        if p["id"] in skip:
            was = p["why"]
            p.update(install=False, files=[], after=[], attrs={}, sysctl={}, warnings=[], notes=[])
            p["why"] = ("skipped by your choice (install.py --system --skip %s; back: --skip none). The hardware "
                        "check said: %s" % (p["id"], was))
    return parts


def xconf_plan(h):
    p = _part("xconf", "Hybrid GPU sleep: the X server leaves the discrete GPU alone (%s)" % XCONF)
    if h["verdict"] != "hybrid":
        p["why"] = h["reason"]
        return p
    nv = [d for d in h["dgpus"] if d["driver"] not in detect.MESA_DGPU_DRIVERS]
    if nv:
        p["why"] = ("the discrete GPU %s is on the nvidia driver: its PRIME render offload needs the card as an "
                    "X GPU screen, which this file would remove; that driver's own runtime power management "
                    "keeps the card asleep instead. Not installed" % ", ".join(d["card"] for d in nv))
        p["notes"].append("Programs opt in to the discrete GPU with prime-run <program> "
                          "(games: prime-run %command% in their launch options).")
        return p
    busy = [(d["card"], o) for d in h["dgpus"] for o in d["outputs_in_use"]]
    if busy:
        p["why"] = ("a screen is connected to an output of the discrete GPU now (%s): with this file it would "
                    "stay dark after the next sign-in. Not installed" % ", ".join("%s %s" % b for b in busy))
        return p
    p["install"] = True
    p["why"] = h["reason"]
    p["files"].append((XCONF, xconf_text(h), 0o644))
    p["notes"].append("Still works: DRI_PRIME=1 <program> renders on the discrete GPU through its render node "
                      "(OpenGL and Vulkan); games opt in with DRI_PRIME=1 in their launch options.")
    p["notes"].append("Takes effect at the next sign-in (the X server reads it when it starts).")
    outs = sorted({o for d in h["dgpus"] for o in d["outputs"]})
    if outs:
        p["warnings"].append("Outputs wired to the discrete GPU (%s) will not show a picture while this file is "
                             "installed (no reverse PRIME without the GPU screen). To use them: %s"
                             % (", ".join(outs), UNDO))
    err = [d["card"] for d in h["dgpus"] if d["power"] == "error"]
    if err:
        p["notes"].append("The discrete GPU %s is in runtime power state \"error\" now (its firmware failed after "
                          "repeated wake-ups); it stays unavailable until the next start." % ", ".join(err))
    return p


def rule_slots(text):
    """The port addresses an installed bridge rule names."""
    import re
    return set(re.findall(r'KERNEL=="([0-9a-f:.]+)"', text or ""))


def bridge_plan(h, rule_now=None):
    p = _part("bridge", "Hybrid GPU sleep: the PCIe port above the discrete GPU may power down (%s)" % BRIDGE_RULE)
    if h["verdict"] != "hybrid":
        p["why"] = h["reason"]
        return p
    pairs, skip = [], []
    for d in h["dgpus"]:
        b = d["bridge"]
        if not b or not b["bridge"]:
            skip.append("%s (%s): no PCIe bridge above it" % (d["card"], d["slot"]))
        elif b["power_control"] == "auto" and b["slot"] in rule_slots(rule_now):
            pairs.append((d, dict(b, power_control="auto (set by this installer's rule)")))
        elif b["power_control"] == "auto":
            skip.append("%s: the port %s is already \"auto\"" % (d["card"], b["slot"]))
        else:
            pairs.append((d, b))
    if not pairs:
        p["why"] = "nothing to do: " + "; ".join(skip)
        return p
    p["install"] = True
    p["why"] = "; ".join("port %s above %s: %s" % (b["slot"], d["card"], b["power_control"] if b["power_control"].startswith(
        "auto") else "\"%s\" (never powers down)" % b["power_control"]) for d, b in pairs)
    p["files"].append((BRIDGE_RULE, bridge_rule_text(pairs), 0o644))
    p["after"].append(["udevadm", "control", "--reload"])
    for _d, b in pairs:
        p["attrs"][b["path"] + "/power/control"] = "auto"
    p["notes"] += skip
    p["notes"].append("The rule applies at every start; the port is set to \"auto\" now as well.")
    return p


def dgpu_pm_rule_text(cards, undo=UNDO):
    """udev rule enabling runtime D3 (power/control=auto) on hybrid discrete GPU devices."""
    lines = ["# nfua-hwsetup, hybrid GPU sleep: the discrete GPU may enter runtime D3 when idle",
             "# (runtime power management \"auto\"). Remove: %s" % undo]
    for d in cards:
        lines.append("# %s (%s)" % (d["slot"], d.get("driver") or "no driver"))
        match = ['ACTION=="add|bind|change"', 'SUBSYSTEM=="pci"', 'KERNEL=="%s"' % d["slot"]]
        if d.get("vendor_id"):
            match.append('ATTR{vendor}=="%s"' % d["vendor_id"])
        if d.get("device_id"):
            match.append('ATTR{device}=="%s"' % d["device_id"])
        match.append('TEST=="power/control"')
        lines.append(", ".join(match + ['ATTR{power/control}="auto"']))
    return ("\n".join(lines) + "\n").encode()


def dgpu_pm_plan(h, dgpu_controls=None, rule_now=None, undo=UNDO):
    """Plan runtime D3 (power/control=auto) for non-sleeping hybrid discrete GPUs whose control is 'on'.
    DGPU_CONTROLS: {slot: current_power_control_str} read without waking suspended GPUs."""
    p = _part("dgpu-pm", "Hybrid GPU sleep: discrete GPU runtime power management (%s)" % DGPU_PM_RULE)
    if h["verdict"] != "hybrid":
        p["why"] = h["reason"]
        return p
    dgpu_controls = dgpu_controls or {}
    owned = rule_slots(rule_now)
    need, skip = [], []
    for d in h["dgpus"]:
        slot = d.get("slot")
        if not slot:
            continue
        ctrl = dgpu_controls.get(slot)
        asleep = d.get("power") in ("suspended", "suspending", "error")
        if ctrl == "on" or (ctrl == "auto" and slot in owned) or (asleep and slot in owned):
            need.append(d)
        elif d.get("power") in ("suspended", "suspending"):
            skip.append("%s (%s): already %s" % (d["card"], slot, d["power"]))
        elif ctrl == "auto":
            skip.append("%s (%s): power/control is already \"auto\"" % (d["card"], slot))
        else:
            skip.append("%s (%s): power/control unavailable" % (d["card"], slot))
    if not need:
        p["why"] = "nothing to do: " + ("; ".join(skip) or "no discrete GPU needing runtime D3")
        return p
    p["install"] = True
    p["why"] = "; ".join(
        "%s (%s): %s" % (
            d["card"], d["slot"],
            "power/control is %s" % dgpu_controls[d["slot"]]
            if d["slot"] in dgpu_controls
            else "runtime state %s (rule kept)" % d.get("power"),
        )
        for d in need
    )
    p["files"].append((DGPU_PM_RULE, dgpu_pm_rule_text(need, undo=undo), 0o644))
    p["after"].append(["udevadm", "control", "--reload"])
    for d in need:
        if d.get("power") not in ("suspended", "suspending", "error"):
            p["attrs"]["/sys/bus/pci/devices/%s/power/control" % d["slot"]] = "auto"
    p["notes"] += skip
    return p


def nvidia_sleep_text(undo=UNDO):
    return ("%s.\n"
            "# Preserves GPU video memory allocations across suspend and hibernate.\n"
            "# Remove: %s\n"
            "options nvidia NVreg_PreserveVideoMemoryAllocations=1\n" % (NVIDIA_SLEEP_MARK, undo)).encode()


def nvidia_sleep_plan(h, own=None, undo=UNDO):
    """Preserve NVIDIA video memory across suspend when an nvidia GPU is present and no other modprobe.d
    file already sets NVreg_PreserveVideoMemoryAllocations."""
    p = _part("nvidia-sleep", "NVIDIA sleep memory preservation (%s)" % NVIDIA_SLEEP_MODPROBE)
    nv = [c for c in h.get("cards", []) if c.get("real_gpu") and c.get("driver") == "nvidia"]
    if not nv:
        p["why"] = "no GPU on the nvidia driver: nothing to do"
        return p
    if own:
        p["why"] = "NVreg_PreserveVideoMemoryAllocations is already configured (%s: %s): left alone" % own
        return p
    p["install"] = True
    p["why"] = "GPU on the nvidia driver (%s) without NVreg_PreserveVideoMemoryAllocations" % ", ".join(
        c["card"] for c in nv)
    p["files"].append((NVIDIA_SLEEP_MODPROBE, nvidia_sleep_text(undo=undo), 0o644))
    return p


def route_plan(n):
    p = _part("route", "Dual network route protection (%s + %s)" % (SYSCTL, DISPATCHER))
    have = ", ".join("%s (%s, %s)" % (x["name"], x["kind"], x["operstate"]) for x in n["physical"]) or "none"
    if n["count"] < 2:
        p["why"] = "%d physical network interface (%s): nothing to do" % (n["count"], have)
        return p
    p["install"] = True
    p["why"] = "%d physical network interfaces: %s" % (n["count"], have)
    p["files"].append((SYSCTL, sysctl_text(n), 0o644))
    p["after"].append(["sysctl", "-q", "-p", SYSCTL])
    p["sysctl"] = dict(ROUTE_SYSCTL)
    if n["networkmanager"]:
        p["files"].append((DISPATCHER, dispatcher_bytes(), 0o755))
        p["notes"].append("The dispatcher script runs when an interface comes up or changes: when two physical "
                          "interfaces hold addresses on one subnet and one of them lost its subnet route, it puts "
                          "the route back with that interface's own metric, so the lower-metric (cable) route "
                          "stays preferred.")
    else:
        p["notes"].append("NetworkManager is not installed: only the ARP settings are installed.")
    p["notes"].append("Changes nothing while only one interface is connected.")
    return p


def _repo(rel):
    with open(os.path.join(HERE, rel), "rb") as f:
        return f.read()


def _common_bundle_files():
    """Minimal stdlib-only nfua_common.automation bundle for dev `--system` installs under
    /usr/local/libexec/nfua-hwsetup/ (python3 -I -B ignores PYTHONPATH; the packaged distro uses
    /usr/lib/python3/dist-packages/nfua_common)."""
    env_lib = os.environ.get("NFUA_COMMON")
    if env_lib and os.path.isdir(os.path.join(env_lib, "nfua_common")):
        pkg = os.path.join(os.path.realpath(env_lib), "nfua_common")
    else:
        import nfua_common
        pkg = os.path.dirname(os.path.realpath(nfua_common.__file__))
    out = [(HELPER_BUNDLE[0], COMMON_STUB, 0o644)]
    for dest, rel in zip(HELPER_BUNDLE[1:], ("automation.py", os.path.join("data", "automation.txt"))):
        with open(os.path.join(pkg, rel), "rb") as f:
            out.append((dest, f.read(), 0o644))
    return out


def helper_plan(n, packaged=False):
    """The Wi-Fi country helper (io.github.nfuaos.HwSetup1): only on a computer with a Wi-Fi adapter, and not
    where the package nfua-hwsetup already ships it (PACKAGED: dpkg owns those files)."""
    p = _part("regdomain", "Wi-Fi country helper for Network Settings (io.github.nfuaos.HwSetup1)")
    wifi = [x["name"] for x in n["physical"] if x["kind"] == "wireless"]
    phys = n.get("wifi_phys") or []
    if not wifi and not phys:
        p["why"] = "no Wi-Fi adapter: nothing to do"
        return p
    if packaged:
        p["why"] = ("the package nfua-hwsetup ships this helper (%s, bus-activated): nothing to do (dpkg keeps "
                    "its files)" % PACKAGED_HELPER)
        return p
    p["install"] = True
    p["why"] = "Wi-Fi adapter: %s" % ", ".join(wifi or phys)
    p["files"] += [(HELPER, _repo("nfua_hwsetup/helper.py"), 0o755),
                   (HELPER_CONF, _repo("system/io.github.nfuaos.HwSetup1.conf"), 0o644),
                   (HELPER_SERVICE, _repo("system/io.github.nfuaos.HwSetup1.service"), 0o644),
                   (HELPER_POLICY, _repo("system/io.github.nfuaos.hwsetup.policy"), 0o644)] + _common_bundle_files()
    p["after"].append(list(DBUS_RELOAD))
    p["notes"].append("Network Settings > Wi-Fi > Country or region > Change… asks it to set the country: the "
                      "password every time (polkit auth_admin), kept in /etc/modprobe.d/nfua-regdom.conf and "
                      "applied at once with iw reg set.")
    return p


# Hardware video decoding in Chromium-based browsers (M-16). The browser's VA-API path on X11 (its GL /
# ANGLE back end) is switched on by these features; the old names they replaced are not written. Only for a
# GPU on a Mesa / VA-API driver: NVIDIA's own driver (and nouveau, whose decoding needs firmware most cards
# lack) get nothing, so a computer with only such a card changes nothing.
VAAPI_DRIVERS = ("i915", "xe", "amdgpu", "radeon")
VAAPI_FEATURES = ("AcceleratedVideoDecodeLinuxGL", "AcceleratedVideoDecodeLinuxZeroCopyGL",
                  "AcceleratedVideoEncoder")


def decode_card(h):
    """The card a Chromium-based browser decodes video on: the integrated GPU of a hybrid laptop (the
    render-node override sends it there), else the card that drives the desktop (boot_vga, else the first
    real GPU). None without a real GPU."""
    if h["verdict"] == "hybrid":
        return h["igpu"]
    real = [c for c in h.get("cards", []) if c.get("real_gpu")]
    for c in real:
        if c.get("boot_vga"):
            return c
    return real[0] if real else None


def video_plan(h):
    """{"card", "driver", "features"} when the browser's hardware video decoding can be switched on here,
    else (None, why)."""
    c = decode_card(h)
    if c is None:
        return None, "no graphics processor found"
    if c.get("driver") not in VAAPI_DRIVERS:
        return None, ("%s is on the %s driver: browser video decoding is set up only on the %s drivers"
                      % (c["card"], c.get("driver") or "no", " / ".join(VAAPI_DRIVERS)))
    return {"card": c["card"], "driver": c["driver"], "features": list(VAAPI_FEATURES)}, ""


def user_plan(h):
    """The user part: Chromium-based apps decode video on the GPU (VA-API features in the browsers' flags
    files) and, on a hybrid laptop, render on the integrated GPU (environment.d + the render-node override).
    p["igpu"] = the hybrid half or None, p["video"] = the decode half or None; install = either."""
    p = _part("igpu-apps", "Chromium-based apps: video decoding on the GPU, the integrated GPU on a hybrid laptop "
                           "(your home folder)")
    p["igpu"] = None
    p["video"], vwhy = video_plan(h)
    why = []
    if h["verdict"] != "hybrid":
        why.append(h["reason"])
    else:
        ig = h["igpu"]
        if not ig.get("render"):
            why.append("the integrated GPU %s has no render node: no render-node override" % ig["card"])
        elif not ig.get("render_present"):
            why.append("the integrated GPU's render node %s is not in /dev/dri: no render-node override"
                       % ig["render"])
        else:
            p["igpu"] = {"slot": ig["slot"], "render": ig["render"], "tag": detect.pci_tag(ig["slot"])}
            why.append(h["reason"])
    if vwhy:
        why.append(vwhy)
    p["install"] = bool(p["igpu"] or p["video"])
    p["why"] = "; ".join(why)
    if p["video"]:
        p["notes"].append("--enable-features=%s in ~/.config/chromium-flags.conf and in the flags file of every "
                          "Chromium-based browser App Installer set up (one --enable-features line: the browser "
                          "reads only the last one, so your own features are merged into it): hardware video "
                          "decoding on %s (%s)." % (",".join(p["video"]["features"]), p["video"]["card"],
                                                    p["video"]["driver"]))
    if p["igpu"]:
        nv_hybrid = detect.is_nvidia_hybrid(h)
        if not nv_hybrid:
            p["notes"].append("DRI_PRIME=%s in ~/.config/environment.d: every OpenGL / Vulkan program of the session "
                              "uses the integrated GPU by its PCI address, not by the order the drivers loaded in."
                              % p["igpu"]["tag"])
        p["notes"].append("--render-node-override=%s in ~/.config/chromium-flags.conf, electron-flags.conf and "
                          "the browsers' own flags files (read by the launchers that support a flags file): the "
                          "browser's GPU process and video decoding open the integrated GPU's render node instead "
                          "of the first one (which can be the discrete GPU's), so the discrete GPU stays asleep. "
                          "Kept current at every sign-in." % p["igpu"]["render"])
        if nv_hybrid:
            p["notes"].append("The discrete GPU uses the nvidia driver: no DRI_PRIME environment entry is written; "
                              "programs opt in to the discrete GPU with prime-run <program> "
                              "(games: prime-run %command% in their launch options).")
        else:
            p["notes"].append("Games opt in to the discrete GPU with DRI_PRIME=1 in their launch options "
                              "(it replaces the session's value for that program).")
    return p


# ------------------------------------------------------------------------------ the GRUB name
def distributor_text(mark, undo):
    return ("%s\n"
            "# The name GRUB gives this system in its boot menu (and its menu entries' class). Only this one\n"
            "# variable: the kernel command line and every other GRUB setting stay where they are\n"
            "# (%s). update-grub reads this folder after %s, so this value wins over a\n"
            "# GRUB_DISTRIBUTOR there. Remove: %s\n"
            "GRUB_DISTRIBUTOR=\"%s\"\n" % (mark, GRUB_DEFAULT, GRUB_DEFAULT, undo, DISTRIBUTOR)).encode()


def colors_script_text(mark, undo):
    """The base distribution's menu theme script (/etc/grub.d/05_debian_theme) keeps the monochrome menu
    (white on black) only for its own distributor names and gives every other name cyan on blue; this
    script runs after it and sets the monochrome colours again (a background picture's colours stay)."""
    return ("#!/bin/sh\n"
            "%s\n"
            "# Keeps GRUB's menu white on black, as before the name %s: the theme script 05_debian_theme\n"
            "# keeps that look only for the base distribution's own names and switches any other name to\n"
            "# cyan on blue. This runs after it (06) and only sets the two menu colours. Remove: %s\n"
            "set -e\n"
            "echo \"set menu_color_normal=white/black\"\n"
            "echo \"set menu_color_highlight=black/light-gray\"\n" % (mark, DISTRIBUTOR, undo)).encode()


def grub_override(dropins):
    """(file, line) of a grub.d file read after ours that sets GRUB_DISTRIBUTOR itself (its value would win),
    else None. DROPINS: {file name: text}."""
    import re
    own = os.path.basename(DISTRIBUTOR_FILE)
    rx = re.compile(r"^\s*(export\s+)?GRUB_DISTRIBUTOR=.*$", re.M)
    for name in sorted(dropins):
        if name <= own or not name.endswith(".cfg"):
            continue
        m = rx.search(dropins[name] or "")
        if m:
            return GRUB_D + "/" + name, m.group(0).strip()
    return None


def distributor_plan(grub, undo, update, mark=None):
    """GRUB: {"has_grub": bool, "dropins": {name: text}, "name_now": str or None}. UPDATE: run update-grub
    after writing (an installed system; the ISO's boot loader step makes grub.cfg itself)."""
    p = _part("distributor", "GRUB boot menu name \"%s\" (%s)" % (DISTRIBUTOR, DISTRIBUTOR_FILE))
    mark = mark or "# Written by nfua-hwsetup install.py --system (NFUA OS boot menu name)."
    if not grub:
        p["why"] = "the GRUB setup was not read: nothing to do"
        return p
    if not grub.get("has_grub"):
        p["why"] = "GRUB is not set up here (no %s, update-grub or grub-mkconfig): nothing to do" % GRUB_DEFAULT
        return p
    over = grub_override(grub.get("dropins") or {})
    if over:
        p["why"] = ("%s sets the name itself and is read after this file (%s): left alone" % over)
        return p
    p["install"] = True
    p["why"] = "GRUB_DISTRIBUTOR=\"%s\"%s" % (DISTRIBUTOR, " (now: %s)" % grub["name_now"] if grub.get("name_now") else "")
    p["files"].append((DISTRIBUTOR_FILE, distributor_text(mark, undo), 0o644))
    p["files"].append((COLORS_SCRIPT, colors_script_text(mark, undo), 0o755))
    if update:
        p["after"].append(list(UPDATE_GRUB))
        p["after_if_written"] = True
        p["notes"].append("update-grub then writes the boot menu again; the kernel command line (every option, "
                          "mitigations=off too) is not touched: the file sets only GRUB_DISTRIBUTOR.")
    p["notes"].append("The menu entry reads \"%s GNU/Linux\" (GRUB adds GNU/Linux to every name but the base "
                      "distribution's own); the menu stays white on black (%s)." % (DISTRIBUTOR, COLORS_SCRIPT))
    return p


def grub_name_now(default_text, dropins):
    """The GRUB_DISTRIBUTOR value the files set now (the last assignment wins), unquoted; None = not set."""
    import re
    val = None
    texts = [default_text or ""] + [dropins[n] or "" for n in sorted(dropins) if n.endswith(".cfg")]
    for t in texts:
        for m in re.finditer(r"^\s*(?:export\s+)?GRUB_DISTRIBUTOR=(.*)$", t, re.M):
            val = m.group(1).strip().strip("'\"")
    return val
