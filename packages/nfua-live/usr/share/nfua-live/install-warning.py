"""The installer's warning window (install-warning TITLE TEXT): exit 0 = continue (the default
button, also when the window is closed), 3 = stop, 4 = no window could be shown."""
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


def main(title, text):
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

    banner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    banner.get_style_context().add_class("nfua-warning-banner")
    head = Gtk.Label(label=title)
    head.get_style_context().add_class("nfua-warning-title")
    head.set_xalign(0.0)
    head.set_line_wrap(True)
    head.set_max_width_chars(56)
    banner.pack_start(head, False, False, 0)
    content.pack_start(banner, False, False, 0)

    body = Gtk.Label(label=text)
    body.get_style_context().add_class("nfua-warning-body")
    body.set_xalign(0.0)
    body.set_yalign(0.0)
    body.set_line_wrap(True)
    body.set_max_width_chars(62)
    content.pack_start(body, False, False, 0)

    stop_btn = d.add_button("Stop installing", STOP)
    stop_btn.set_always_show_image(False)
    stop_btn.get_style_context().add_class("nfua-btn-secondary")

    cont_btn = d.add_button("Continue installing", CONTINUE)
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
    return STOP if r == STOP else CONTINUE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]) if len(sys.argv) == 3 else 4)
