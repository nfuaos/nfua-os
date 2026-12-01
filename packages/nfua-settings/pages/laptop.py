"""Laptop pages: Devices > Touchpad, System > Battery and Devices > Bluetooth & other devices (touchpad.py,
battery.py, chargelimit.py, bluetooth.py). Each page is left out of the window where its hardware is missing
(Page.shown: udev's database / /sys, no X call); the Battery page's charge limit rows only where the battery has a
charge limit file."""
import battery
import bluetooth
import chargelimit
import touchpad
from model import Page, choice, header, note, number, toggle, value
from pages.common import app_link

LIVE = "libinput at once (xinput set-prop); kept for the next login and plug-in (xfconf pointers, xfsettingsd)"
STORED = "xinput \"%s\" + xfconf pointers /<touchpad>/Properties/%s"


def _stored(prop):
    return STORED % (prop, prop.replace(" ", "_"))


def has_battery():
    """True when the computer has at least one system battery (/sys/class/power_supply/*)."""
    return battery.present()


def touchpad_page():
    why = touchpad.gate()                  # an automation session: every value shown, every row locked with the reason
    return [
        header("Touchpad"),
        toggle("Touchpad", touchpad.enabled, touchpad.set_enabled, key="touchpad.on", stored=_stored(touchpad.ENABLED),
               reload=LIVE, readonly=why, keywords="touchpad on off enable disable trackpad"),
        toggle("Leave touchpad on when a mouse is connected", lambda: not touchpad.off_with_mouse(),
               lambda v: touchpad.set_off_with_mouse(not v), key="touchpad.with-mouse",
               readonly=why or touchpad.off_with_mouse_ready(),
               stored=_stored(touchpad.SEND), reload=LIVE, keywords="touchpad mouse connected turn off external"),
        header("Taps", "Touchpads can do several things with taps instead of clicks."),
        toggle("Tap with a single finger to single-click", touchpad.tap, touchpad.set_tap, key="touchpad.tap",
               stored=_stored(touchpad.TAP), reload=LIVE, readonly=why, keywords="tap to click single finger"),
        toggle("Tap with two fingers to right-click", touchpad.two_finger_right, touchpad.set_two_finger_right,
               key="touchpad.two-finger", stored=_stored(touchpad.MAP) + " (1, 0 = two fingers right)", reload=LIVE,
               readonly=why, keywords="two finger tap right click"),
        header("Scroll and zoom"),
        toggle("Scrolling direction: down motion scrolls down (natural scrolling)", touchpad.natural, touchpad.set_natural,
               key="touchpad.natural", stored=_stored(touchpad.NATURAL), reload=LIVE, readonly=why,
               keywords="natural scrolling reverse direction two finger"),
        number("Scroll speed", touchpad.scroll_speed, touchpad.set_scroll_speed, minmax=(1, touchpad.SPEEDS, 1), slider=True,
               key="touchpad.scroll-speed", stored=_stored(touchpad.DIST) + " (10 fast .. 50 slow)", reload=LIVE,
               readonly=why, keywords="scroll speed two finger"),
        header("Palm rejection"),
        toggle("Turn the touchpad off while typing", touchpad.dwt, touchpad.set_dwt, key="touchpad.dwt",
               stored=_stored(touchpad.DWT), reload=LIVE, readonly=why, keywords="palm rejection disable while typing"),
        note("The pointer speed of the touchpad and its wheel lines are on the Mouse page.", key="touchpad.note"),
    ]


def battery_page():
    return [
        header("Battery"),
        value("Charge", battery.summary, key="battery.level", stored="/sys/class/power_supply (read when shown)",
              keywords="battery level charge percent time left"),
        value("Battery health", battery.health, key="battery.health",
              stored="/sys/class/power_supply: full capacity against the design capacity (read when shown)",
              keywords="battery health capacity wear design cycle"),
        header("Battery saver", "Lowers the power the computer uses (power-profiles-daemon's power-saver profile)."),
        toggle("Battery saver", battery.saver, battery.set_saver, key="battery.saver",
               stored="powerprofilesctl set power-saver (off: the profile before it)", reload="at once",
               readonly=battery.gate(),
               keywords="battery saver power saving profile"),
    ] + charge_limit_items() + [
        header("Battery usage"),
        value("Usage", battery.usage, key="battery.usage", keywords="battery usage power draw watts apps"),
    ]


CHARGE_DESC = ("Stop charging before the battery is full. A battery that is kept at 100 % most of the time wears out "
               "sooner; stopping at 80 % keeps more of its capacity over the years. The price: about a fifth less time "
               "on battery from a full charge. 80 % is recommended for a laptop that is mostly plugged in; choose 100 % "
               "before a day away from a power outlet.")


def charge_limit_items():
    """Only where the battery has a charge limit file (chargelimit.present: sysfs only, no D-Bus); else nothing,
    so the page is exactly as before."""
    if not chargelimit.present():
        return []
    vendor = chargelimit.info()["kind"] == "vendor"
    return [
        header("Charge limit", CHARGE_DESC),
        choice("Stop charging at", chargelimit.options(), chargelimit.current, chargelimit.set_limit,
               key="battery.charge-limit",
               stored=("battery_care_limit of the laptop's own driver (80 or 100 only)" if vendor else
                       "/sys/class/power_supply/<battery>/charge_control_end_threshold") +
               " (root: Settings' helper io.github.nfuaos.ChargeLimit1, your password every time)",
               reload="at once; put back at every start by nfua-settings-charge-limit.service",
               keywords="battery charge limit threshold stop charging 80 percent care health conservation longevity"),
        note("Below the limit the battery charges as usual; above it, it is not drained, it just stops charging. "
             "A low limit means a short time on battery, even when you need a full one. "
             "Each change asks for your password." + (" This laptop's driver offers only 80 % or a full charge."
                                                      if vendor else ""), key="battery.charge-limit.note", tone="warn"),
    ]


def bluetooth_page():
    """Read only: what the adapters are (bluetooth.scan, sysfs). Turning Bluetooth on or off and connecting devices
    stay in the Notification Center and Devices and Printers."""
    s = bluetooth.scan()
    items = [header("Bluetooth")]
    for n, a in enumerate(s["working"]):
        items.append(value("Bluetooth adapter" if len(s["working"]) == 1 else "Bluetooth adapter %d" % (n + 1),
                           lambda a=a: bluetooth.working_line(a), key="bluetooth.adapter.%d" % n,
                           stored="/sys/class/bluetooth, /sys/class/rfkill (read when shown)",
                           keywords="bluetooth adapter radio on off ready"))
    for n, a in enumerate(s["no_driver"]):
        items.append(note(bluetooth.no_driver_line(a), key="bluetooth.nodriver.%d" % n, tone="warn"))
    for n, a in enumerate(s["not_started"]):
        items.append(note(bluetooth.not_started_line(a), key="bluetooth.notstarted.%d" % n, tone="warn"))
    if s["working"]:
        items += [
            note("Turn Bluetooth on or off with the Bluetooth button in the Notification Center (Win+A).",
                 key="bluetooth.onoff"),
            app_link("Add Bluetooth or other device", "nfua-devices", title="Devices and Printers",
                     key="bluetooth.add", keywords="add pair bluetooth device connect headphones mouse keyboard"),
        ]
    if s["no_driver"] or s["not_started"]:
        items.append(app_link("Open Device Manager", "nfua-devmgr", title="Device Manager", key="bluetooth.devmgr",
                              keywords="device manager driver missing unknown device"))
    items.append(app_link("Devices and printers", "nfua-devices", title="Devices and Printers", key="bluetooth.devices",
                          keywords="devices and printers"))
    return items


BLUETOOTH = [Page("bluetooth", "Bluetooth & other devices", 0xE772, bluetooth_page,
                  "bluetooth adapter radio driver missing pair devices wireless",
                  aliases=("bluetooth-devices", "connecteddevices"), shown=bluetooth.present)]
DEVICES = [Page("touchpad", "Touchpad", 0xEFA5, touchpad_page,
                "touchpad trackpad tap to click two finger natural scrolling palm rejection scroll speed",
                aliases=("devices-touchpad",), shown=touchpad.present)]
SYSTEM = [Page("batterysaver", "Battery", 0xE83F, battery_page, "battery saver level charge usage power",
               aliases=("battery", "batterysaver-settings", "batterysaver-usagedetails"), shown=battery.present)]
