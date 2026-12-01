"""Tab 1 (part B): Read-only Gaming Hardware Path & Latency Audit (/sys/bus/usb + /sys/bus/pci).

Honors $NFUA_SYSROOT via sysroot.py for deterministic testing.
Never requires root, never modifies sysfs/power settings.
"""
import os
import re

from . import sysroot

_PCI_ADDR_RE = re.compile(r"^[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-9]$")
_SPEED_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)")

# Known non-CPU-direct chipset / discrete xHCI controller vendor/device IDs
_CHIPSET_XHCI_VENDORS = frozenset({"0x1b21", "0x1106", "0x1b73", "0x1912"})
_AMD_CHIPSET_XHCI_DEVICES = frozenset({"0x43bb", "0x43bc", "0x43d5", "0x43ee", "0x43f7", "0x43f8"})

_GAMING_KEYWORDS = (
    "mouse", "gaming", "keyboard", "keychron", "wooting", "razer", "logitech", "steelseries",
    "zowie", "pulsar", "lamzu", "finalmouse", "glorious", "corsair", "hyperx", "ducky",
    "controller", "gamepad", "xbox", "dualsense", "dualshock", "8bitdo", "joystick", "flight",
    "g502", "g pro", "superlight", "deathadder", "viper", "apex", "huntsman",
)


def _read_pci_info(bdf):
    base = "/sys/bus/pci/devices/" + bdf
    cls = (sysroot.read_text(base + "/class") or "").lower()
    vendor = (sysroot.read_text(base + "/vendor") or "").lower()
    device = (sysroot.read_text(base + "/device") or "").lower()
    driver = ""
    ue = sysroot.read_text(base + "/uevent") or ""
    for line in ue.splitlines():
        if line.startswith("DRIVER="):
            driver = line.split("=", 1)[1].strip()
    if not driver:
        dl = sysroot.readlink(base + "/driver")
        if dl:
            driver = os.path.basename(dl)
    real = sysroot.realpath_under_sysroot(base)
    return {
        "bdf": bdf,
        "class": cls,
        "vendor": vendor,
        "device": device,
        "driver": driver,
        "realpath": real,
        "cur_speed": sysroot.read_text(base + "/current_link_speed") or "",
        "max_speed": sysroot.read_text(base + "/max_link_speed") or "",
        "cur_width": sysroot.read_text(base + "/current_link_width") or "",
        "max_width": sysroot.read_text(base + "/max_link_width") or "",
    }


def _parse_gt_s(text):
    m = _SPEED_RE.search(text or "")
    return float(m.group(1)) if m else None


def _parse_int(text):
    s = (text or "").strip()
    return int(s) if s.isdigit() else None


def _gen_label(gt_s):
    if gt_s is None:
        return "?"
    if gt_s >= 63.0:
        return "Gen6"
    if gt_s >= 31.0:
        return "Gen5"
    if gt_s >= 15.5:
        return "Gen4"
    if gt_s >= 7.5:
        return "Gen3"
    if gt_s >= 4.5:
        return "Gen2"
    return "Gen1"


def _classify_xhci(bdf, pci_map):
    """Classify xHCI controller as 'CPU-direct xHCI' vs 'Chipset PCIe switch'."""
    info = pci_map.get(bdf, {})
    real = info.get("realpath") or ""
    parts = [p for p in real.split("/") if _PCI_ADDR_RE.match(p)]
    upstream = [p for p in parts if p != bdf]
    vendor = info.get("vendor", "")
    device = info.get("device", "")

    if vendor in _CHIPSET_XHCI_VENDORS:
        return "chipset", "Chipset / add-in PCIe xHCI (%s:%s)" % (vendor, device)
    if vendor == "0x1022" and device in _AMD_CHIPSET_XHCI_DEVICES:
        return "chipset", "Chipset PCIe switch xHCI (%s)" % bdf
    # More than 1 PCIe bridge hop (e.g. root port -> switch upstream -> switch downstream -> xHCI)
    if len(upstream) >= 2:
        return "chipset", "Chipset PCIe switch (%d PCIe hops)" % len(upstream)
    # Single bridge hop whose bus also hosts a PCIe switch sibling (e.g. AMD chipset multi-func)
    if len(upstream) == 1:
        bus_prefix = bdf[:7]  # "0000:02"
        for obdf, oinfo in pci_map.items():
            if obdf != bdf and obdf.startswith(bus_prefix) and oinfo.get("class", "").startswith("0x0604"):
                return "chipset", "Chipset PCIe switch (%s)" % bdf
    return "cpu_direct", "CPU-direct xHCI (%s)" % bdf


def _usb_interfaces(usb_name):
    """Return list of interface class codes (2-char hex strings) for USB device USB_NAME."""
    classes = []
    protocols = []
    subclasses = []
    prefix = usb_name + ":"
    for entry in sysroot.listdir("/sys/bus/usb/devices"):
        if not entry.startswith(prefix):
            continue
        p = "/sys/bus/usb/devices/" + entry
        ic = (sysroot.read_text(p + "/bInterfaceClass") or "").lower().zfill(2)
        isc = (sysroot.read_text(p + "/bInterfaceSubClass") or "").lower().zfill(2)
        ipr = (sysroot.read_text(p + "/bInterfaceProtocol") or "").lower().zfill(2)
        if ic:
            classes.append(ic)
        if isc:
            subclasses.append(isc)
        if ipr:
            protocols.append(ipr)
    return classes, subclasses, protocols


def _usb_input_roles(usb_name):
    """Detect input device names/roles (mouse, keyboard, controller/gamepad) under USB device tree."""
    roles = set()
    names = []
    dev_path = "/sys/bus/usb/devices/" + usb_name
    real = sysroot.path(dev_path)
    if not os.path.isdir(real):
        return roles, names
    for root, dirs, _files in os.walk(real):
        # Bound recursion depth
        rel = os.path.relpath(root, real)
        if rel.count(os.sep) > 5:
            dirs[:] = []
            continue
        base = os.path.basename(root)
        if base.startswith("input") and base[5:].isdigit():
            nm_p = os.path.join(root, "name")
            try:
                with open(nm_p, encoding="utf-8", errors="replace") as f:
                    nm = f.read().strip()
                if nm:
                    names.append(nm)
            except OSError:
                pass
            for child in dirs:
                if child.startswith("mouse"):
                    roles.add("mouse")
                elif child.startswith("js"):
                    roles.add("controller")
    return roles, names


def _classify_usb_device(usb_name, prod, mfg, dev_class, iface_classes, iface_subclasses, iface_protocols, roles):
    low = ("%s %s" % (mfg, prod)).lower()
    tags = set()
    if dev_class == "09":
        tags.add("hub")
        return tags
    if "01" in iface_classes:
        tags.add("audio")
    if "0e" in iface_classes:
        tags.add("webcam")
    if "08" in iface_classes:
        tags.add("storage")
    if "e0" in iface_classes and "01" in iface_subclasses:
        tags.add("bluetooth")
    if "video" in low or "capture" in low or "elgato" in low or "cam link" in low:
        tags.add("capture")

    is_hid = "03" in iface_classes or dev_class == "03"
    if "mouse" in roles or (is_hid and "02" in iface_protocols) or "mouse" in low:
        tags.add("mouse")
    if (is_hid and "01" in iface_protocols) or "keyboard" in low or "keychron" in low or "wooting" in low:
        tags.add("keyboard")
    if "controller" in roles or any(k in low for k in ("controller", "gamepad", "xbox", "dualsense", "dualshock", "8bitdo", "joystick")):
        tags.add("controller")
    if is_hid and not (tags & {"mouse", "keyboard", "controller"}):
        if any(k in low for k in _GAMING_KEYWORDS):
            tags.add("gaming_hid")
    return tags


def _usb_root_and_hubs(usb_name, usb_devices_by_name):
    """Return (bus_num, hub_chain_names, pci_controller_bdf)."""
    # Example usb_name: "1-4.2" -> parent hubs: ["1-4"], root hub: "usb1"
    # Example sysfs realpath: /sys/devices/pci0000:00/0000:00:08.1/0000:2d:00.3/usb1/1-4/1-4.2
    real = sysroot.realpath_under_sysroot("/sys/bus/usb/devices/" + usb_name)
    pci_addrs = [p for p in real.split("/") if _PCI_ADDR_RE.match(p)]
    ctrl_bdf = pci_addrs[-1] if pci_addrs else ""

    hubs = []
    if "-" in usb_name:
        bus, port_path = usb_name.split("-", 1)
        segs = port_path.split(".")
        for i in range(1, len(segs)):
            anc = "%s-%s" % (bus, ".".join(segs[:i]))
            anc_info = usb_devices_by_name.get(anc)
            if anc_info and anc_info.get("dev_class") == "09":
                hubs.append(anc_info.get("label") or anc)
    return ctrl_bdf, hubs


def scan():
    """Return full read-only Gaming Hardware Path & Latency Audit dict."""
    pci_map = {}
    for bdf in sysroot.listdir("/sys/bus/pci/devices"):
        if _PCI_ADDR_RE.match(bdf):
            pci_map[bdf] = _read_pci_info(bdf)

    # Scan USB devices first so hubs and sibling bandwidth devices are known
    usb_all = {}
    for name in sysroot.listdir("/sys/bus/usb/devices"):
        if ":" in name or name.startswith("usb"):
            continue
        p = "/sys/bus/usb/devices/" + name
        dev_class = (sysroot.read_text(p + "/bDeviceClass") or "").lower().zfill(2)
        prod = sysroot.read_text(p + "/product") or ""
        mfg = sysroot.read_text(p + "/manufacturer") or ""
        vid = (sysroot.read_text(p + "/idVendor") or "").lower()
        pid = (sysroot.read_text(p + "/idProduct") or "").lower()
        speed = sysroot.read_text(p + "/speed") or ""
        pwr_ctrl = (sysroot.read_text(p + "/power/control") or "").lower()
        ic, isc, ipr = _usb_interfaces(name)
        roles, in_names = _usb_input_roles(name)
        label = ("%s %s" % (mfg, prod)).strip() or (in_names[0] if in_names else "") or (
            "USB %s:%s" % (vid, pid) if vid and pid else name
        )
        tags = _classify_usb_device(name, prod, mfg, dev_class, ic, isc, ipr, roles)
        usb_all[name] = {
            "id": name,
            "label": label,
            "vendor_id": vid,
            "product_id": pid,
            "dev_class": dev_class,
            "speed_mbps": speed,
            "power_control": pwr_ctrl,
            "tags": tags,
        }

    # Resolve controller BDF & intermediate hubs for every USB device
    by_ctrl = {}
    for name, u in usb_all.items():
        ctrl_bdf, hubs = _usb_root_and_hubs(name, usb_all)
        u["controller_bdf"] = ctrl_bdf
        u["hubs"] = hubs
        if ctrl_bdf:
            by_ctrl.setdefault(ctrl_bdf, []).append(u)

    usb_findings = []
    gaming_tags = {"mouse", "keyboard", "controller", "gaming_hid"}
    noisy_tags = {"audio", "webcam", "capture", "storage"}

    for name, u in sorted(usb_all.items()):
        if not (u["tags"] & gaming_tags):
            continue
        ctrl_bdf = u["controller_bdf"]
        ctrl_kind, ctrl_desc = _classify_xhci(ctrl_bdf, pci_map) if ctrl_bdf else ("unknown", "Unknown USB controller")
        siblings = [
            s for s in by_ctrl.get(ctrl_bdf, [])
            if s["id"] != name and (s["tags"] & noisy_tags)
        ]
        issues = []
        severity = "ok"

        if u["hubs"]:
            severity = "warn"
            issues.append("Through USB hub (%s)" % " -> ".join(u["hubs"]))
        if u["power_control"] == "auto":
            severity = "warn"
            issues.append("USB autosuspend is 'auto' (may add wake stutter)")
        if ctrl_kind == "chipset":
            if severity == "ok":
                severity = "info"
            issues.append("On chipset PCIe switch (%s)" % ctrl_desc)
        if siblings:
            if severity == "ok":
                severity = "warn"
            sib_desc = ", ".join("%s (%s)" % (s["label"], "/".join(sorted(s["tags"] & noisy_tags))) for s in siblings[:3])
            issues.append("Shares xHCI controller with %s" % sib_desc)

        advice = ""
        if u["hubs"]:
            advice = "Plug directly into a rear motherboard USB port instead of a monitor or external hub."
        elif ctrl_kind == "chipset" or siblings:
            advice = ("Move to a CPU-direct rear USB port (usually upper rear I/O) away from audio/webcam/USB storage."
                      if ctrl_kind == "chipset" else
                      "Move high-bandwidth audio/webcam/USB drive to a different USB controller bank.")
        elif u["power_control"] == "auto":
            advice = "Set USB power control to 'on' (disable autosuspend) if pointer wakes sluggishly."

        usb_findings.append({
            "id": name,
            "name": u["label"],
            "role": ", ".join(sorted(u["tags"] & gaming_tags)),
            "speed_mbps": u["speed_mbps"],
            "controller_bdf": ctrl_bdf,
            "controller_kind": ctrl_kind,
            "controller_label": ctrl_desc,
            "hubs": u["hubs"],
            "power_control": u["power_control"] or "unknown",
            "shared_with": [s["label"] for s in siblings],
            "severity": severity,
            "issues": issues,
            "advice": advice or "Direct clean path.",
        })

    # PCIe link width & generation audit for GPU (0x0300/0x0302) and NVMe (0x0108)
    pcie_findings = []
    for bdf, info in sorted(pci_map.items()):
        cls = info["class"]
        if cls.startswith(("0x0300", "0x0302")):
            dev_type = "GPU"
        elif cls.startswith("0x0108"):
            dev_type = "NVMe"
        else:
            continue
        cur_w = _parse_int(info["cur_width"])
        max_w = _parse_int(info["max_width"])
        cur_s = _parse_gt_s(info["cur_speed"])
        max_s = _parse_gt_s(info["max_speed"])

        # Integrated GPUs (e.g. 0000:00:02.0 i915/xe) have no external PCIe slot link (0/255 or missing width).
        no_pcie_link = (
            (cur_w is not None and cur_w <= 0)
            or (max_w is not None and max_w in (0, 255))
            or (dev_type == "GPU" and bdf.startswith("0000:00:") and cur_w is None and max_w is None)
        )
        if no_pcie_link:
            pcie_findings.append({
                "bdf": bdf,
                "type": dev_type,
                "driver": info["driver"] or "none",
                "current": "Integrated",
                "max": "N/A",
                "cur_width": cur_w,
                "max_width": max_w,
                "cur_speed_gts": cur_s,
                "max_speed_gts": max_s,
                "status": "ok",
                "note": "Integrated / no PCIe slot link",
                "advice": "",
            })
            continue

        status = "ok"
        note = "Full link (%s x%s)" % (_gen_label(cur_s), cur_w if cur_w is not None else "?")
        advice = ""
        if cur_w is not None and max_w is not None and cur_w < max_w:
            status = "warn"
            note = "Link width downgraded: x%d active (device supports x%d)" % (cur_w, max_w)
            advice = (
                "Ensure the GPU is in the primary top x16 CPU slot and check BIOS/riser seating."
                if dev_type == "GPU"
                else "Check M.2 slot lane sharing in motherboard manual (chipset/SATA sharing)."
            )
        elif cur_s is not None and max_s is not None and cur_s < max_s:
            # GPUs drop link speed to 2.5 GT/s at idle (PCIe ASPM), whereas NVMe below max at x4 may indicate Gen3 slot
            if dev_type == "GPU" and cur_w == max_w:
                status = "ok"
                note = "Idle power-saving speed (%s, full x%d width; max %s)" % (
                    _gen_label(cur_s), cur_w or 0, _gen_label(max_s),
                )
            else:
                status = "info"
                note = "Link speed %s x%s (device max %s x%s)" % (
                    _gen_label(cur_s), cur_w if cur_w is not None else "?",
                    _gen_label(max_s), max_w if max_w is not None else "?",
                )
                advice = "Verify M.2/PCIe slot generation (CPU-direct Gen4/Gen5 vs chipset Gen3 slot)."

        pcie_findings.append({
            "bdf": bdf,
            "type": dev_type,
            "driver": info["driver"] or "none",
            "current": "%s x%s" % (_gen_label(cur_s), cur_w if cur_w is not None else "?"),
            "max": "%s x%s" % (_gen_label(max_s), max_w if max_w is not None else "?"),
            "cur_width": cur_w,
            "max_width": max_w,
            "cur_speed_gts": cur_s,
            "max_speed_gts": max_s,
            "status": status,
            "note": note,
            "advice": advice,
        })

    return {
        "usb_peripherals": usb_findings,
        "pcie_devices": pcie_findings,
        "has_warnings": any(u["severity"] == "warn" for u in usb_findings)
        or any(p["status"] == "warn" for p in pcie_findings),
    }
