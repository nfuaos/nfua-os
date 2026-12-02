"""Search, Devices, Time & language, Update & security.

  nfua-search   ~/.config/nfua/search/config.json   polled every 2 s, the daemons never write it;
                its --keys (flyout.layout) through nfua-search --status / --set
  keyboard      fixed by rule: shown only
  updates       manual by rule: shown only; plain `check-patches` is a report (no sudo, no writes)
"""

import re

import store
import wire  # noqa: F401  (finds the library: nfua_common.apps)
from model import Job, Page, SetError, button, choice, custom, expander, header, link, note, text, toggle, value
from pages.common import Hook, JsonApp, app_cmd, app_launcher, app_link, launcher, py_launcher, read_text, root
from pages.personalisation import TASKBAR, T_LIVE  # noqa: F401

SEARCH = JsonApp(lambda: store.app_config("nfua-search", "config.json"),
                 lambda: store.project("nfua-search", "config.py"))
S_LIVE = "the search service re-reads the file within 2 seconds"
RESCAN = "Changing this makes the index re-check every location."
SEARCH_SETTINGS = py_launcher(lambda: store.project("nfua-search", "settings.py"))
# Search's own command line for its --keys (nfua-search --status / --set; the file stays Search's)
SEARCH_CLI = Hook(app_cmd("nfua-search", "run.py"), prefix="search.", live="taken at the next opening of the search box")
FLYOUT_LAYOUT = [("auto", "Automatic (Compact on a small screen, else Full)"),
                 ("full", "Full (the preview pane beside the results)"),
                 ("compact", "Compact (one narrow list; > or Right Arrow shows the preview)")]


def _searchd(word):
    def get():
        import json
        import os
        script = store.project("nfua-search", "searchd.py")
        if not os.path.isfile(script):
            raise store.Missing("%s is not installed" % store.tilde(script))
        rc, out = store.run(["/usr/bin/python3", script, "status"], timeout=6)
        try:
            d = json.loads(out)
        except ValueError:
            return "Not running"
        return word(d)
    return get


def search_index():
    def status(d):
        if d.get("config_error"):
            return "CONFIG ERROR: %s" % d["config_error"]
        ix = d.get("indexer") if isinstance(d.get("indexer"), dict) else d
        bits = ["Paused (%s)" % ix["paused"] if ix.get("paused") else str(ix.get("state") or "running").capitalize()]
        if isinstance(ix.get("entries"), int):
            bits.append("%s items indexed" % format(ix["entries"], ","))
        return ", ".join(bits)

    return [
        value("Indexing status", _searchd(status), key="search.status", keywords="index status"),
        header("Search box"),
        SEARCH_CLI.choice("Search box layout", FLYOUT_LAYOUT, "flyout.layout",
                          desc="Automatic picks Compact while the work area (the screen without the taskbar) is "
                               "smaller than 1280 x 800.",
                          keywords="search box layout size compact full small screen preview pane flyout"),
        header("Where to search"),
        value("Indexed locations", lambda: list(SEARCH.get("locations")), stored=SEARCH.stored("locations"),
              readonly="lists are edited in the Search settings window (button below): a list key replaces the "
                       "built-in list as a whole", keywords="locations folders drives"),
        value("Excluded folders", lambda: "%d paths, %d names, %d file patterns" % (
            len(SEARCH.get("exclude_paths")), len(SEARCH.get("exclude_names")), len(SEARCH.get("exclude_files"))),
              stored=SEARCH.stored("exclude_paths") + ", exclude_names, exclude_files",
              readonly="edited in the Search settings window", keywords="exclude"),
        header("What to index", RESCAN),
        SEARCH.toggle("Search inside files", "content", "enabled", reload=S_LIVE, keywords="content text"),
        SEARCH.toggle("Search inside files on network shares too", "content", "network", reload=S_LIVE),
        SEARCH.toggle("Index hidden files and folders", "index_hidden", reload=S_LIVE),
        header("Indexer performance"),
        SEARCH.toggle("Pause indexing while a full-screen window is open", "pause", "fullscreen", reload=S_LIVE,
                      keywords="game pause"),
        SEARCH.number("Pause indexing when the processor is busier than", (0, 100, 5), "pause", "cpu_percent",
                      suffix="%", desc="0 = never.", reload=S_LIVE),
        button("Locations, exclusions and index tools", "Open Search settings", SEARCH_SETTINGS,
               desc="The Search app's own settings window (lists, re-check, rebuild).", keywords="rebuild rescan"),
        expander("Advanced", "search.advanced"),
        _sadv("search.advanced", value("Nightly full re-check", lambda: SEARCH.get("nightly") or "Never",
                                       stored=SEARCH.stored("nightly"), readonly="set in the Search settings file (HH:MM)")),
    ]


def _sadv(key, item):
    item.under = key
    return item


def search_privacy():
    return [
        header("History"),
        SEARCH.toggle("Remember my searches and opened items", "results", "history", reload=S_LIVE,
                      keywords="history recent"),
        note("Clear the history in the Search settings window (button below)."),
        header("Web"),
        SEARCH.toggle("Show \"Search the web\" in the results", "web", "enabled", reload=S_LIVE, keywords="google"),
        header("Privacy rules for the index", RESCAN),
        SEARCH.toggle("Never read files only their owner may read", "content", "skip_private", reload=S_LIVE,
                      keywords="private secret keys"),
        SEARCH.toggle("Skip browser and app profile folders", "skip_browser_profiles", reload=S_LIVE,
                      keywords="chrome profile"),
        SEARCH.toggle("Skip Wine and Proton prefixes", "skip_wine_prefixes", reload=S_LIVE, keywords="games"),
        SEARCH.toggle("Skip folders marked .nosearch, .noindex or CACHEDIR.TAG", "skip_marked", reload=S_LIVE),
        button("History and lists", "Open Search settings", SEARCH_SETTINGS, key="search.settings2"),
        expander("Advanced", "search.advanced2"),
        _sadv("search.advanced2", value("Web search address", lambda: SEARCH.get("web", "url"),
                                        stored=SEARCH.stored("web", "url"), readonly="set in the Search settings file")),
    ]


# ------------------------------------------------------------------ Devices

FIXED = "fixed by the shell's keyboard set-up: shown, never changed here"


def _xkb():
    exe = store.which("setxkbmap")
    if not exe:
        raise store.Missing("setxkbmap is not installed")
    rc, out = store.run([exe, "-query"], timeout=4)
    if rc != 0:
        raise store.Missing("setxkbmap -query failed")
    return dict((k.strip(), v.strip()) for k, v in (l.split(":", 1) for l in out.splitlines() if ":" in l))


def typing():
    def repeat():
        return "delay %s ms, %s per second" % (store.xfconf_get("keyboards", "/Default/KeyRepeat/Delay", "?"),
                                               store.xfconf_get("keyboards", "/Default/KeyRepeat/Rate", "?"))

    return [
        header("Keyboard"),
        value("Keyboard options", lambda: _xkb().get("options", "(none)"),
              stored="~/.local/bin/xfce-keyboard-setup (run at login)",
              readonly="set by the shell's keyboard set-up at sign-in",
              keywords="caps lock menu key xkb"),
        value("NumLock at login", lambda: {"true": "On", "false": "Off"}.get(
            store.xfconf_get("keyboards", "/Default/Numlock", "?"), "?"),
            stored="xfconf channel keyboards → /Default/Numlock (+ the login script)", readonly=FIXED),
        value("Key repeat", repeat, stored="xfconf channel keyboards → /Default/KeyRepeat/Delay, /Rate",
              readonly="Xfce's own setting: change it in Xfce keyboard settings (link below)"),
        link("Keyboard shortcuts", lambda: ("page", "keyboard-shortcuts"), key="typing.shortcuts",
             keywords="shortcuts hotkeys key bindings"),
        link("Xfce keyboard settings", lambda: _spawn("xfce4-keyboard-settings"), keywords="repeat"),
        header("Related settings"),
        link("Mouse settings", lambda: ("page", "mouse"), keywords="mouse wheel pointer speed cursor"),
    ]


def shortcuts_page():
    def widget(win):
        import shortcutspage
        return shortcutspage.ShortcutsWidget(win)
    return [custom("Keyboard shortcuts", widget, key="keyboard-shortcuts",
                   keywords="keyboard shortcuts hotkeys key bindings keys accelerator win alt ctrl hotkey xfwm4 "
                            "custom commands add remove change conflict export",
                   desc="Every global key of this desktop: the shortcuts that start programs and the window manager keys "
                        "(change, add, remove: Apply writes), and the keys the shell's own programs hold (read-only).")]


def mouse_page():
    def widget(win):
        import mousepage
        return mousepage.MouseWidget(win)
    return [custom("Mouse", widget, key="mouse",
                   keywords="mouse primary button left right handed cursor speed pointer wheel scroll lines "
                            "middle-click paste primary paste middle click "
                            "additional mouse options cursor size pointers scheme double-click")]


def _spawn(name):
    exe = store.tool(name)
    if not exe:
        raise SetError("%s is not installed" % name)
    store.spawn([exe])
    return "Opened."


# ------------------------------------------------------------------ Time & language: pages/timelang.py


# ------------------------------------------------------------------ Update & security

def update():
    import updates

    def periodic():
        text = read_text(root("/etc/apt/apt.conf.d/99-no-auto-updates"))
        vals = dict(re.findall(r'^APT::Periodic::([\w-]+)\s+"(\d+)"', text, re.M))
        if not vals:
            return "No APT::Periodic lines found in the file"
        on = [k for k, v in vals.items() if v != "0"]
        return "ON: " + ", ".join(on) if on else "Off (all %d switches are 0)" % len(vals)

    def timers():
        exe = store.which("systemctl")
        if not exe:
            raise store.Missing("systemctl is not installed")
        units = ["apt-daily.timer", "apt-daily-upgrade.timer", "unattended-upgrades.service", "nfua-update.timer"]
        rc, out = store.run([exe, "is-enabled"] + units, timeout=5)
        states = out.splitlines()
        return ["%s: %s" % (u, states[i] if i < len(states) else "?") for i, u in enumerate(units)]

    def prompt():
        m = re.search(r"^Prompt=(\S+)", read_text(root("/etc/update-manager/release-upgrades")), re.M)
        return m.group(1) if m else "(not set)"

    def patches():
        exe = store.tool("check-patches")
        if not exe:
            raise SetError("check-patches is not installed")
        return Job([exe], timeout=60)          # no arguments = report only

    def card(win):
        import updatepage
        return updatepage.UpdateCard(win)

    def advanced(win):
        import updatepage
        return updatepage.Expander("Advanced options", [
            ("apt's own automatic updates (the old switches)", periodic, "/etc/apt/apt.conf.d/99-no-auto-updates; "
             "the engine's own timer replaces them"),
            ("Update timers", timers, "systemctl is-enabled"),
            ("Offer of a new Ubuntu release", prompt, "/etc/update-manager/release-upgrades: stays never, no release upgrade"),
        ])

    def auto(key):
        def get():
            a = updates.state().get("auto") or {}
            if key == "enabled":
                return bool(a.get("enabled"))
            if key not in a:
                raise store.Missing("App Installer gives no automatic-update %s yet" % key)
            return a[key]
        return get

    def auto_runs():
        a = updates.state().get("auto") or {}
        t, last = a.get("timer") or {}, a.get("last_run") or {}
        out = ["Next: %s" % (updates.when(t.get("next")) if t.get("enabled") and t.get("next") else "none (switched off)")]
        if last.get("time"):
            out.append("Last: %s, %s%s" % (updates.when(last["time"]), last.get("result") or "?",
                                          (" (set %s)" % last["set"]) if last.get("set") else ""))
        else:
            out.append("Last: never")
        return out

    def auto_ready():
        try:
            st = updates.state()
        except store.Missing as e:
            return str(e)
        if not ((st.get("helper") or {}).get("can") or {}).get("auto"):
            return "comes with App Installer's next system part (the engine's own timer)"
        return st.get("read_only_reason") or None

    why = auto_ready() if updates.installed() else "App Installer (nfua-install) is not installed"
    live = "App Installer's engine (its root helper and password prompt), at once"
    where = "nfua-install --updates auto"
    return [
        custom("Update status", card, key="update.card",
               keywords="update updates check for updates install now progress history undo revert remove old clean "
                        "nfua os ubuntu app installer patch notes release notes changelog"),
        header("Automatic updates", "Off on this PC until you turn it on. A run waits while Game Mode or a game runs, "
                                    "on battery and on a metered connection; every run can be undone like your own."),
        toggle("Automatic updates", auto("enabled"), updates.auto_set, key="update.auto", readonly=why,
               stored=where + " on|off", reload=live, keywords="automatic updates auto update schedule unattended"),
        choice("How often", updates.SCHEDULES, auto("schedule"), lambda v: updates.auto_option("schedule", v),
               key="update.auto-schedule", readonly=why, stored=where + " set schedule=…", reload=live,
               keywords="automatic updates schedule daily weekly"),
        choice("Day (weekly)", list(enumerate(updates.DAYS)), auto("day"), lambda v: updates.auto_option("day", v),
               key="update.auto-day", readonly=why, stored=where + " set day=…", reload=live),
        text("Time", auto("time"), lambda v: updates.auto_option("time", v), key="update.auto-time", readonly=why,
             stored=where + " set time=HH:MM", reload=live),
        choice("What", updates.WHATS, auto("what"), lambda v: updates.auto_option("what", v), key="update.auto-what",
               readonly=why, stored=where + " set what=…", reload=live, keywords="security updates only all"),
        choice("Then", updates.MODES, auto("mode"), lambda v: updates.auto_option("mode", v), key="update.auto-mode",
               readonly=why, stored=where + " set mode=…", reload=live, keywords="check only notify install"),
        value("Automatic runs", auto_runs, key="update.auto-runs",
              stored="nfua-install --updates list → auto.timer / auto.last_run", keywords="last automatic update next run"),
        custom("Advanced options", advanced, key="update.advanced",
               keywords="apt periodic timers release upgrade unattended advanced"),
        header("Local patches"),
        button("Check that the local patches to packaged files are still in place", "Check patches", patches,
               desc="Runs check-patches without arguments: a report only (no sudo, nothing is changed). "
                    "Re-applying is check-patches --fix, by hand in a terminal.",
               keywords="check-patches patches", key="update.patches"),
        app_link("View update history in App Installer", "nfua-install", "--page", "history", title="App Installer",
                 key="update.history", keywords="update history installed updates jobs"),
        link("Open Event Viewer", lambda: _py(store.project("nfua-eventviewer", "eventviewer.py"))),
    ]


def _py(path):
    return py_launcher(lambda: path)()


PAGES_SEARCH = [
    Page("search-index", "Searching", 0xE721, search_index, "search index locations",
         aliases=("search",)),
    Page("search-permissions", "Permissions & history", 0xE72E, search_privacy, "search privacy history web",
         aliases=("search-privacy",)),
]
AUTOPLAY_CHOICES = [("ask", "Ask me every time"), ("open", "Open folder to view files (File Explorer)"),
                    ("nothing", "Take no action")]


def autoplay_page():
    def use_get():
        return TASKBAR.get("drives", "autoplay") != "nothing"

    def use_set(on):
        now = TASKBAR.get("drives", "autoplay")
        if on and now == "nothing":
            TASKBAR.set(("drives", "autoplay"), "ask")
        elif not on and now != "nothing":
            TASKBAR.set(("drives", "autoplay"), "nothing")

    return [
        header("AutoPlay"),
        toggle("Use AutoPlay for all media and devices", use_get, use_set, key="autoplay.use",
               stored=TASKBAR.stored("drives", "autoplay") + " (off = nothing)", reload=T_LIVE,
               follows=("autoplay.removable",),          # the same key: "Take no action" turns it off
               keywords="autoplay auto play usb removable drive media devices plug in"),
        header("Choose AutoPlay defaults"),
        TASKBAR.choice("Removable drive", AUTOPLAY_CHOICES, "drives", "autoplay", key="autoplay.removable",
                       follows=("autoplay.use",),      # the switch writes this key (off = nothing, on = ask)
                       keywords="autoplay removable drive usb stick memory card open folder ask take no action"),
        header("Photos and videos"),
        # NFUA OS: the photo import has no menu entry of its own (M3 W-DEFAULTS); Settings only starts it
        app_link("Import photos and videos", "nfua-import", title="Import photos and videos", key="autoplay.import",
                 desc="Copy new photos and videos from a phone, a camera or a memory card into Pictures and Videos.",
                 keywords="import photos pictures videos phone iphone android camera memory card sd card copy"),
        header("Safely Remove"),
        TASKBAR.toggle("Show the Safely Remove Hardware and Eject Media icon", "drives", "enabled", key="autoplay.drives",
                       desc="In the notification area while a removable drive is plugged in. Off also stops AutoPlay "
                            "for removable drives.",
                       keywords="safely remove hardware eject media icon usb drive tray"),
    ]


def printers_page():
    """Devices -> Printers & scanners (always visible on desktops, backed by nfua-devices / CUPS)."""
    def printer_state():
        exe = store.tool("nfua-devices")
        if exe:
            rc, out, _ = store.run_split([exe, "--list", "--json"], timeout=6)
            if rc == 0 and out.strip():
                import json
                try:
                    d = json.loads(out)
                    printers = [t for t in d.get("tiles", []) if t.get("section") == "printers"]
                    if not printers:
                        return "No printers configured"
                    return ["%s (%s)%s" % (p.get("name", "?"), p.get("status", ""),
                                           " [Default]" if p.get("default") else "") for p in printers]
                except ValueError:
                    pass
        lp = store.tool("lpstat")
        if lp:
            rc, out, _ = store.run_split([lp, "-p"], timeout=4)
            lines = [ln for ln in out.splitlines() if ln.strip()]
            return lines or "No printers configured"
        return "Print queue inspection unavailable (install nfua-devices or cups-client)"

    return [
        header("Printers & scanners", "Manage local and network printers and print queues."),
        value("Configured printers", printer_state, key="devices.printers.list",
              keywords="printers scanners queue cups default ipp"),
        app_link("Open Devices & Printers", "nfua-devices", "--printers", title="Devices and Printers",
                 key="devices.printers.open", desc="Add printers, manage print queues, set default printer.",
                 keywords="printers scanners add printer queue default"),
    ]


def camera_page():
    def widget(win):
        import camerapage
        return camerapage.CameraWidget(win)
    return [
        header("Camera", "Check connected webcams with a compact live preview (only active while testing)."),
        custom("Test camera", widget, key="devices.camera",
               keywords="camera webcam video test preview v4l2 privacy"),
    ]


PAGES_DEVICES = [
    Page("printers", "Printers & scanners", 0xE749, printers_page,
         "printers scanners print queue default ipp cups devices",
         aliases=("printers-scanners", "devices-printers")),
    Page("camera", "Camera", 0xEB9F, camera_page, "camera webcam video preview test v4l2 privacy",
         aliases=("devices-camera", "webcam", "privacy-camera")),
    Page("mouse", "Mouse", 0xE962, mouse_page,
         "mouse primary button cursor speed wheel scroll pointer pointers middle-click paste primary paste middle click",
         aliases=("mousetouchpad", "mouse-settings", "easeofaccess-mouse")),
    Page("autoplay", "AutoPlay", 0xEC57, autoplay_page, "autoplay auto play usb removable drive media devices safely remove eject "
                                                     "import photos videos camera phone",
         aliases=("autoplay-settings",)),
    Page("typing", "Typing", 0xE765, typing, "keyboard caps lock key repeat", aliases=("keyboard",)),
    Page("keyboard-shortcuts", "Keyboard shortcuts", 0xE92E, shortcuts_page,
         "keyboard shortcuts hotkeys key bindings keys", aliases=("shortcuts", "hotkeys", "keybindings")),
]
NETWORK_APP = "nfua-network"
# Settings page id -> (title, nfua-network page, deep-link aliases, glyph, keywords, what it holds)
NETWORK_PAGES = [
    ("network-ethernet", "Ethernet", "ethernet", ("ethernet",), 0xE839,
     "ethernet wired cable lan adapter connection properties ip dns metered",
     "Wired connections: their properties, IP and DNS settings, metered connection."),
    ("network-wifi", "Wi-Fi", "wifi", ("wifi", "network-wifisettings", "network-wificalling"), 0xE701,
     "wifi wi-fi wireless wlan ssid hidden network known networks password random hardware addresses",
     "Wi-Fi on / off, available and known networks, hidden networks, random hardware addresses."),
    ("network-airplanemode", "Airplane mode", "airplane", ("airplanemode", "airplane", "network-airplane"), 0xE709,
     "airplane flight mode radios wireless bluetooth off",
     "Turns every wireless radio off or on (Wi-Fi, Bluetooth)."),
    ("network-mobilehotspot", "Mobile hotspot", "hotspot", ("hotspot", "mobilehotspot"), 0xE704,
     "mobile hotspot share internet connection tethering access point",
     "Share this PC's internet connection with other devices."),
    ("network-vpn", "VPN", "vpn", ("vpn",), 0xE705,
     "vpn virtual private network wireguard openvpn add a vpn connection import",
     "Add, connect and remove VPN connections (WireGuard, OpenVPN and the installed plugins)."),
    ("network-proxy", "Proxy", "proxy", ("proxy",), 0xE774,
     "proxy server automatic proxy setup script pac manual proxy http https socks",
     "Automatic or manual proxy setup."),
]


def _network_link(label, *args, **kw):
    """A link into the Network Settings app; greyed while it is not installed."""
    from nfua_common import apps
    if apps.run_args(NETWORK_APP) is None:
        kw["readonly"] = "Network Settings (nfua-network) is not installed"
    return link(label, app_launcher(NETWORK_APP, *args), **kw)


def network():
    def widget(win):
        import networkpage
        return networkpage.NetworkWidget(win)
    return [custom("Status", widget, key="network",
                   keywords="network internet status ethernet wired wifi adapter ip address ipv4 ipv6 gateway dns "
                            "mac link speed connected data usage shares properties"),
            header("Change your network settings"),
            _network_link("Change adapter options", "--page", "adapters", key="network.adapters",
                          desc="View network adapters and change connection settings.",
                          keywords="adapter options network connections ncpa enable disable rename"),
            _network_link("Network and Sharing Center", "--page", "status", key="network.center",
                          desc="For the networks you connect to, decide what you want to share.",
                          keywords="network and sharing center status"),
            _network_link("Network reset", "--page", "reset", key="network.reset",
                          keywords="network reset remove reinstall adapters default"),
            _installed_link("Change advanced sharing settings", "nfua-sharing", "--advanced", key="network.sharing",
                            keywords="sharing share samba smb network discovery password protected sharing public folder"),
            _installed_link("NFUA Firewall", "nfua-firewall", key="network.firewall",
                            keywords="firewall ufw allow app ports")]


def _network_page(title, target, desc):
    def build():
        return [_network_link("Open %s settings" % title, "--page", target, key="network.open." + target, desc=desc,
                              keywords=title.lower()),
                note("These settings live in the Network Settings app (nfua-network); Settings opens it on this page.",
                     key="network.note." + target)]
    return build


def _installed_link(label, tool, *args, **kw):
    """A link to one of the shell's apps; greyed with "not installed" while its launcher is missing."""
    if store.tool(tool):
        return link(label, launcher(tool, *args), **kw)
    return link(label, launcher(tool, *args), readonly="%s is not installed yet" % tool, **kw)


SECURITY_AREAS = (("firewall", "Firewall & network protection", "firewall network protection ufw"),
                  ("updates", "Updates", "updates patches security updates"),
                  ("restore", "Restore points", "restore points system restore snapshots"),
                  ("backup", "Backup", "backup back up files"),
                  ("encryption", "Device encryption", "encryption disk luks"),
                  ("secureboot", "Secure Boot", "secure boot uefi firmware"),
                  ("account", "Account protection", "account password sign in"),
                  ("firmware", "Firmware", "firmware bios uefi updates fwupd"),
                  ("antivirus", "Virus & threat protection", "virus threat antivirus malware scanner clamav"))


def windows_security():
    """Update & security > Security: NFUA Security (nfua-security, read-only dashboard), one link per area."""
    items = [header("Security at a glance", "NFUA Security shows whether this PC is protected, one area at a time."),
             app_link("Open NFUA Security", "nfua-security", title="NFUA Security", key="security.open",
                      keywords="security status protection dashboard")]
    items.append(header("Protection areas"))
    for area, title, words in SECURITY_AREAS:
        items.append(app_link(title, "nfua-security", "--page", area, title="NFUA Security", key="security." + area,
                              keywords=words))
    items += [header("Firewall settings"),
              _installed_link("Allow an app through firewall", "nfua-firewall", "--page", "apps", key="security.allow",
                              keywords="allow app firewall ports"),
              _installed_link("Advanced settings", "nfua-firewall", "--page", "advanced", key="security.advanced",
                              keywords="firewall advanced inbound outbound rules wf.msc")]
    return items


PAGES_NETWORK = [
    Page("network", "Status", 0xE774, network, "network internet ethernet wifi adapter ip address gateway dns mac",
         aliases=("network-status",)),
] + [Page(pid, title, glyph, _network_page(title, target, desc), words, aliases=aliases)
     for pid, title, target, aliases, glyph, words, desc in NETWORK_PAGES]


def network_redirect(name):
    """For a --page name from outside Settings: the Network Settings app's command line for the
    pages that live there (Settings is not opened then), else None."""
    name = (name or "").strip().lower()
    if name.startswith("ms-settings:"):
        name = name[len("ms-settings:"):]
    for pid, _t, target, aliases, *_r in NETWORK_PAGES:
        if name == pid or name in aliases:
            from nfua_common import apps
            return apps.run_args(NETWORK_APP, "--page", target)
    return None
def backup_page():
    return [
        header("Back up using Backup and Restore",
               "Versioned backups of your files and settings to a folder or a drive, on a schedule or now."),
        app_link("Back up files or restore them", "nfua-backup", title="Backup and Restore", key="backup.open",
                 desc="Opens Backup and Restore: choose the drive, what to back up and when, restore a version.",
                 keywords="backup back up restore files versions drive schedule file history"),
        link("Drives and their backup rows", lambda: ("page", "storage"), key="backup.storage",
             keywords="storage drives backup state"),
    ]


PAGES_UPDATE = [
    Page("update", "Update", 0xE895, update, "updates patches check for updates app installer patch notes release notes"),
    Page("backup", "Backup", 0xE8F1, backup_page, "backup back up restore files versions file history",
         aliases=("backup-restore", "filehistory")),
    Page("security", "Security", 0xE83D, windows_security, "security firewall network protection"),
]
