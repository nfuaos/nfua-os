"""The categories and pages of NFUA Settings (order = home page order)."""

from model import Category, Registry


def _here(pages):
    """The pages that apply to this computer (a Page's `shown` decides; a failing check shows it)."""
    out = []
    for p in pages:
        try:
            ok = p.shown is None or bool(p.shown())
        except Exception:
            ok = True
        if ok:
            out.append(p)
    return out


def _after(pages, anchor, more):
    ids = [p.id for p in pages]
    i = ids.index(anchor) + 1 if anchor in ids else len(pages)
    return pages[:i] + more + pages[i:]


def registry():
    from pages import accessibility, accounts, apps, gaming, laptop, others, personalisation, phone, system, timelang
    return Registry([
        Category("system", "System", "Display, notifications, clipboard, performance", 0xE770,
                 _here(_after(system.PAGES, "powersleep", laptop.SYSTEM))),
        Category("devices", "Devices", "Printers, mouse, keyboard", 0xE772, _here(laptop.BLUETOOTH + _after(others.PAGES_DEVICES, "mouse", laptop.DEVICES))),
        Category("network", "Network & Internet", "Status, adapters, addresses", 0xE774, others.PAGES_NETWORK),
        Category("personalisation", "Personalisation", "Background, taskbar, Start, colours", 0xE771,
                 personalisation.PAGES),
        Category("apps", "Apps", "Default apps, startup, app options", 0xE71D, apps.PAGES),
        Category("accounts", "Accounts", "Sign-in options, automatic sign-in", 0xE77B, accounts.PAGES),
        Category("time", "Time & language", "Clock, region, languages, keyboards", 0xE775, timelang.PAGES),
        Category("gaming", "Gaming", "Game Mode, latency, overlay, presets, controllers", 0xE7FC, gaming.PAGES_GAMING),
        Category("accessibility", "Accessibility", "Vision, voice & dictation, keyboard ease", 0xE776,
                 accessibility.PAGES_ACCESSIBILITY),
        Category("phone", "Phone", "Phone Link, mobile notifications, paired devices", 0xE8EA, phone.PAGES_PHONE),
        Category("search", "Search", "Index locations, permissions", 0xE721, others.PAGES_SEARCH),
        Category("update", "Update & security", "Updates are manual; local patches", 0xE895, others.PAGES_UPDATE),
    ])
