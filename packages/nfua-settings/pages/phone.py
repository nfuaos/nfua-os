"""Phone Link settings page (M-107, backed by nfua-phonelink)."""
import json

from model import Page, header, note, value
from pages.common import app_link, not_installed_card
import store


def _phonelink_status():
    exe = store.tool("nfua-phonelink")
    if not exe:
        raise store.Missing("nfua-phonelink is not installed")
    rc, out, _err = store.run_split([exe, "--status", "--json"], timeout=5)
    if rc != 0 or not out.strip():
        raise store.Missing("nfua-phonelink --status failed")
    return json.loads(out)


def phonelink_page():
    if not store.tool("nfua-phonelink"):
        return [
            header("Phone Link", "Link mobile devices for notifications, media control, file sharing, and clipboard sync."),
            not_installed_card("Phone Link", "nfua-phonelink",
                               desc="Link mobile devices for notifications, media control, file sharing, and clipboard sync.",
                               key="phone.not_installed"),
        ]

    def host_info():
        st = _phonelink_status()
        return "%s · port %s · %s" % (
            st.get("name", "?"), st.get("port", "?"), "Running" if st.get("running") else "Stopped")

    def paired_info():
        st = _phonelink_status()
        devs = st.get("devices") or []
        if not devs:
            return ["No devices paired yet."]
        out = []
        for d in devs:
            reach = "reachable" if d.get("reachable") else d.get("state", "paired")
            out.append("%s (%s) — %s" % (d.get("name", d.get("id", "?")), d.get("type", "phone"), reach))
        return out

    return [
        header("Phone Link", "Link mobile devices for notifications, media control, file sharing, and clipboard sync."),
        value("Desktop Phone Link service", host_info, key="phone.host",
              keywords="phone link desktop port running service"),
        value("Paired devices", paired_info, key="phone.devices",
              keywords="phone iphone android paired devices reachable"),
        app_link("Open Phone Link", "nfua-phonelink", title="Phone Link", key="phone.open",
                 desc="Pair new devices, view notifications, browse files, and manage sync options.",
                 keywords="phone link pair connect"),
    ]


PAGES_PHONE = [
    Page("phone-link", "Phone Link", 0xE8EA, phonelink_page,
         "phone link iphone android pair notifications sms clipboard",
         aliases=("phone", "mobile-devices")),
]
