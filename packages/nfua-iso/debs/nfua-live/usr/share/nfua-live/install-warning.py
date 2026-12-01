"""The installer's warning window (install-warning TITLE TEXT): exit 0 = continue (the default
button, also when the window is closed), 3 = stop, 4 = no window could be shown."""
import os
import sys

CONTINUE, STOP = 0, 3

CSS = b"""
dialog, .nfua-warning-dialog {
    background-color: #202020;
    color: #ffffff;
}
.nfua-warning-banner {
    background-color: #2b2b2b;
    border-left: 4px solid #ffb900;
    border-radius: 2px;
    padding: 12px 14px;
}
.nfua-warning-title {
    color: #ffffff;
    font-size: 15px;
    font-weight: 600;
}
.nfua-warning-body {
    color: #dcdcdc;
    font-size: 13px;
}
button.nfua-btn-secondary {
    background-image: none;
    background-color: #333333;
    color: #ffffff;
    border: 1px solid #535353;
    border-radius: 2px;
    padding: 8px 18px;
    font-size: 13px;
    font-weight: 500;
    box-shadow: none;
}
button.nfua-btn-secondary:hover {
    background-color: #3d3d3d;
    border-color: #7a7a7a;
}
button.nfua-btn-secondary:active {
    background-color: #2b2b2b;
}
button.nfua-btn-accent {
    background-image: none;
    background-color: #0078d7;
    color: #ffffff;
    border: 1px solid #1a8ae6;
    border-radius: 2px;
    padding: 8px 20px;
    font-size: 13px;
    font-weight: 600;
    box-shadow: none;
}
button.nfua-btn-accent:hover {
    background-color: #1a8ae6;
}
button.nfua-btn-accent:active {
    background-color: #005a9e;
}
"""


def is_nvidia_iso(live_dir=None):
    """True only on an NVIDIA live ISO (hook 77-nvidia-lists wrote a non-empty remove-nvidia.list)."""
    base = live_dir or os.environ.get("NFUA_INSTALL_LIVE", "/usr/share/nfua-live")
    try:
        return os.path.getsize(os.path.join(base, "remove-nvidia.list")) > 0
    except OSError:
        return False


def is_freegpu(cmdline_path=None):
    """True when the user explicitly chose open-source graphics (`nfua.freegpu` on kernel cmdline)."""
    path = cmdline_path or os.environ.get("NFUA_INSTALL_CMDLINE", "/proc/cmdline")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "nfua.freegpu" in f.read().split()
    except OSError:
        return False


def nvidia_pci_warnings(sys_root=None, live_dir=None, cmdline_path=None):
    """Return [(pci_addr, driver_or_none)] for NVIDIA display GPUs (0x10de) with driver != 'nvidia',
    guarded to NVIDIA live ISOs when `nfua.freegpu` is not active."""
    if not is_nvidia_iso(live_dir) or is_freegpu(cmdline_path):
        return []
    sys_dir = sys_root or os.environ.get("NFUA_INSTALL_SYS", "/sys")
    devs_dir = os.path.join(sys_dir, "bus", "pci", "devices")
    if not os.path.isdir(devs_dir):
        return []
    out = []
    for addr in sorted(os.listdir(devs_dir)):
        d = os.path.join(devs_dir, addr)
        try:
            with open(os.path.join(d, "vendor"), encoding="utf-8") as f:
                vendor = f.read().strip().lower()
            with open(os.path.join(d, "class"), encoding="utf-8") as f:
                cls = f.read().strip().lower()
        except OSError:
            continue
        if vendor != "0x10de" or not cls.startswith(("0x0300", "0x0302")):
            continue
        drv = None
        drv_link = os.path.join(d, "driver")
        if os.path.islink(drv_link):
            try:
                drv = os.path.basename(os.readlink(drv_link))
            except OSError:
                drv = None
        if drv != "nvidia":
            out.append((addr, drv))
    return out


def nvidia_banner_text(sys_root=None, live_dir=None, cmdline_path=None):
    """Return (title, body) warning banner when an NVIDIA GPU has driver != 'nvidia', else None."""
    devs = nvidia_pci_warnings(sys_root=sys_root, live_dir=live_dir, cmdline_path=cmdline_path)
    if not devs:
        return None
    listed = ", ".join("%s (%s)" % (addr, drv or "no driver") for addr, drv in devs)
    title = "NVIDIA graphics driver is not active in this live session"
    body = (
        "Detected NVIDIA graphics device(s) not bound to the nvidia driver: %s.\n\n"
        "- UEFI Secure Boot: if Secure Boot is blocking the kernel module, enroll the MOK key "
        "when prompted or disable Secure Boot in firmware settings.\n"
        "- GTX 10-series (Pascal) and older GPUs: the open kernel module driver (595-open) "
        "supports Turing (GTX 1650 / RTX 20-series) and newer only; open Device Manager after "
        "installing to switch to a compatible closed-module driver branch."
        % listed
    )
    return title, body


def _make_banner(parent, title, body_text=None):
    from gi.repository import Gtk
    banner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    banner.get_style_context().add_class("nfua-warning-banner")
    head = Gtk.Label(label=title)
    head.get_style_context().add_class("nfua-warning-title")
    head.set_xalign(0.0)
    head.set_line_wrap(True)
    head.set_max_width_chars(56)
    banner.pack_start(head, False, False, 0)
    if body_text:
        sub = Gtk.Label(label=body_text)
        sub.get_style_context().add_class("nfua-warning-body")
        sub.set_xalign(0.0)
        sub.set_line_wrap(True)
        sub.set_max_width_chars(58)
        banner.pack_start(sub, False, False, 0)
    parent.pack_start(banner, False, False, 0)


def main(title, text, notice_only=False):
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk
        if not Gtk.init_check(sys.argv)[0]:
            return 4
    except Exception:           # no GTK or no display: the shell wrapper falls back
        return 4

    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-button-images", False)

    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    d = Gtk.Dialog(title=title)
    d.get_style_context().add_class("nfua-warning-dialog")
    d.set_default_size(520, -1)
    d.set_resizable(False)
    d.set_keep_above(True)
    d.set_position(Gtk.WindowPosition.CENTER)

    content = d.get_content_area()
    content.set_margin_top(20)
    content.set_margin_bottom(14)
    content.set_margin_start(24)
    content.set_margin_end(24)
    content.set_spacing(14)

    _make_banner(content, title)

    body = Gtk.Label(label=text)
    body.get_style_context().add_class("nfua-warning-body")
    body.set_xalign(0.0)
    body.set_yalign(0.0)
    body.set_line_wrap(True)
    body.set_max_width_chars(62)
    content.pack_start(body, False, False, 0)

    nv_warn = nvidia_banner_text()
    if nv_warn and nv_warn[0] != title:
        _make_banner(content, nv_warn[0], nv_warn[1])

    if not notice_only:
        stop_btn = d.add_button("Stop installing", STOP)
        stop_btn.set_always_show_image(False)
        stop_btn.get_style_context().add_class("nfua-btn-secondary")

    cont_btn = d.add_button("OK" if notice_only else "Continue installing", CONTINUE)
    cont_btn.set_always_show_image(False)
    cont_btn.get_style_context().add_class("nfua-btn-accent")
    cont_btn.set_can_default(True)

    actions = d.get_action_area()
    actions.set_spacing(10)
    actions.set_margin_top(4)
    actions.set_margin_bottom(18)
    actions.set_margin_start(24)
    actions.set_margin_end(24)

    d.set_default_response(CONTINUE)
    cont_btn.grab_default()
    d.show_all()
    r = d.run()
    d.destroy()
    return STOP if (not notice_only and r == STOP) else CONTINUE


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--check-nvidia":
        nv = nvidia_banner_text()
        sys.exit(0 if nv is None else main(nv[0], nv[1], notice_only=True))
    sys.exit(main(sys.argv[1], sys.argv[2]) if len(sys.argv) == 3 else 4)
