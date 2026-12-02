"""System: display, storage, notifications & actions, clipboard, event notifications, multitasking,
Alt+Tab switcher, about.

Sources (see SETTINGS-MAP.md):
  nfua-actioncenter  run.py --status / --set (hook round 2026-11-14); the per-app switches stay in
                     notifyrc, which it reads at every notification
  nfua-clipboard     run.py --status / --set
  nfua-eventviewer   watcher.py --status / --set
  nfua-alttab        nfua-alttab --status / --set (on nfua-common since its 55d86cb)
  display            xfconf xfwm4 (compositor: shown only), gsync on|off|status, brightness-toggle
"""

import os
import re

import store
import wire  # noqa: F401  (finds nfua-common)
from nfua_common import automation, fmt
from model import Job, Page, SetError, button, choice, custom, expander, header, link, list_item, note, number, text, toggle, value
from pages.common import Hook, JsonApp, app_link, desktop_names, hook_installed, launcher, not_installed_card, on_path, open_url, py_script, read_text, root

# ------------------------------------------------------------------ Display


SCALE_STEPS = (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 2.75, 3.0)    # 100 to 300 %
def scale_recommended(outs=None):
    """The library's rule, `nfua_common.scale.fit_scale()` (0.2.33+), of the widest screen in use: the same
    value a fresh user gets as the default (`default_shell_scale`) and the login screen's "auto" scale
    (density / 96 dpi in 25 % steps, never fewer than 720 logical pixels in height; a 32" 4K monitor 150 %,
    a 15.6" 1080p laptop 150 %, a 24" 1080p 100 %, a 13" 2560 x 1600 200 %). Without a believable size in
    the EDID: 200 % from 2000 px high, else 100 %. No screen: 100 %."""
    import display
    from nfua_common import scale
    try:
        outs = display.outputs(current=True) if outs is None else outs
    except store.Missing:
        outs = []
    used = [x for x in outs if x.get("current")]
    if not used:
        return 1.0
    o = max(used, key=lambda x: x["current"]["w"])
    return float(scale.fit_scale(o["current"]["w"], o["current"]["h"], o.get("width_mm", 0), o.get("height_mm", 0)))


def scale_options(rec=None):
    rec = scale_recommended() if rec is None else rec
    return [(v, "%d%%%s" % (round(v * 100), " (Recommended)" if v == rec else "")) for v in SCALE_STEPS]


def _scale_get():
    from nfua_common import scale
    return float(scale.shell_scale())


def _change_gate(what):
    """None, or why this process may not change the real system (full-control rule: an automation session only reads;
    a test may write only its own sandbox file)."""
    import netedit
    if netedit.test_bus() or (os.environ.get("NFUA_SETTINGS_CALLS") and
                              os.environ.get("NFUA_SHELL_SCALE_FILE", "").startswith(os.environ.get("W", "") + "/")):
        return None
    if automation.in_environ() or netedit._ancestors_env_automation():
        return "started from an automation session: %s only from Settings opened on the desktop" % what
    if os.environ.get("NFUA_SETTINGS_CALLS"):
        return "a test run changes only its own sandbox"
    return None


def _propagate_scale_env(v):
    """Push the new scale's environment variables (from nfua_common.signin.env_values, including
    WINIT_X11_SCALE_FACTOR for Rust/winit/egui apps) to the D-Bus / systemd activation environment
    so newly launched apps inherit them immediately. Best-effort; guarded in tests and automation."""
    import netedit
    from nfua_common import signin
    exe = store.which("dbus-update-activation-environment")
    if not exe:
        return False
    if os.environ.get("NFUA_SETTINGS_CALLS") or store.harness():
        if not netedit.sandboxed(exe):
            return False
    elif automation.in_environ() or netedit._ancestors_env_automation():
        return False
    try:
        vals = dict(signin.env_values(v))
    except Exception:
        return False
    if "WINIT_X11_SCALE_FACTOR" not in vals:
        vals["WINIT_X11_SCALE_FACTOR"] = "%g" % float(v)
    pairs = ["%s=%s" % (k, val) for k, val in vals.items() if val]
    if not pairs:
        return False
    rc, _out = store.run([exe, "--systemd"] + pairs, timeout=6)
    return rc == 0


def _scale_set(v):
    """Only from the user's choice: through the library (scale.json), never xsettings or ~/.xsessionrc;
    also propagates the scale env (including WINIT_X11_SCALE_FACTOR) to the activation environment."""
    from nfua_common import scale
    why = _change_gate("the scale is changed")
    if why:
        raise SetError(why)
    v = float(v)
    if v not in SCALE_STEPS:
        raise SetError("the scale is one of %s" % ", ".join("%d%%" % round(x * 100) for x in SCALE_STEPS))
    scale.set_shell_scale(v)
    _propagate_scale_env(v)
    store.log_change("display scale", None, v, "~/.config/nfua/shell/scale.json")
    return "Saved: %d%% from the next sign-in." % round(v * 100)     # the sign-out line stays once, under it


def _sign_out():
    """"Sign out now": asks first; the logout is xfce4-session-logout --logout (house rule)."""
    from PyQt6.QtWidgets import QApplication, QMessageBox
    why = _change_gate("signing out is done")
    if why:
        raise SetError(why)
    exe = store.tool("xfce4-session-logout")
    if not exe:
        raise SetError("xfce4-session-logout is not installed")
    parent = QApplication.activeWindow()
    box = QMessageBox(QMessageBox.Icon.Question, "Sign out now",
                      "Sign out now? Every open program is closed: save your work first.",
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    _sign_out.box = box

    def answer(btn):
        if box.standardButton(btn) == QMessageBox.StandardButton.Yes:
            store.spawn([exe, "--logout"])
    box.buttonClicked.connect(answer)
    box.open()
    return "Asked."


def _project_open():
    if not store.spawn(["/usr/bin/python3", os.path.join(store.HERE, "run.py"), "--project"]):
        raise SetError("could not start the Project switcher")
    return "Opened."


def _project_auto():
    import project
    return project.auto_show()


def _project_auto_set(v):
    import project
    project.set_auto_show(bool(v))


OSD = Hook(on_path("nfua-osd"), eq=True, live="applied by the OSD at once")
NL_SCHEDULES = [("off", "Off (only the switch)"), ("hours", "Set hours"), ("sunset", "Sunset to sunrise")]


def _nl_status():
    """nfua-osd nightlight status --json (dict); store.Missing when the OSD is not installed or does not answer."""
    import json
    exe = store.tool("nfua-osd")
    if not exe:
        raise store.Missing("the OSD (nfua-osd) is not installed")
    rc, out = store.run([exe, "nightlight", "status", "--json"], timeout=8)
    try:
        return json.loads(out[out.index("{"):])
    except ValueError:
        raise store.Missing("nfua-osd nightlight status gave no answer (%s)" % (out.strip().splitlines() or ["exit %s" % rc])[-1])


def _nl_on():
    return bool(_nl_status().get("on"))


def _nl_set(on):
    exe = store.tool("nfua-osd")
    if not exe:
        raise SetError("the OSD (nfua-osd) is not installed")
    rc, out = store.run([exe, "nightlight", "on" if on else "off"], timeout=15)
    if rc != 0:
        raise SetError((out.strip().splitlines() or ["nfua-osd nightlight refused (exit %s)" % rc])[-1])
    store.log_change("night light", not on, on, "nfua-osd nightlight on|off")


def _nl_state():
    st = _nl_status()
    nxt = st.get("next_change")
    word = "On" if st.get("on") else "Off"
    why = {"schedule": " (by the schedule)", "manual": " (switched by hand)"}.get(st.get("why"), "")
    return "%s%s%s" % (word, why, ("   ·   next change %s" % nxt) if nxt else "")


def night_light():
    return [
        header("Night light", "Warmer colours at night: less blue light, easier on the eyes in the dark."),
        toggle("Night light", _nl_on, _nl_set, key="nightlight.on", stored="nfua-osd nightlight on|off",
               reload="at once (holds until the schedule's next change)", keywords="night light blue light warm colour"),
        value("State", _nl_state, key="nightlight.state", stored="nfua-osd nightlight status --json"),
        OSD.number("Strength", (0, 100, 5), "nightlight_strength", slider=True, suffix="%", key="nightlight.strength",
                   desc="0 = daylight colours (6500 K), 100 = the warmest (2000 K).", keywords="night light strength warmth kelvin"),
        header("Schedule"),
        OSD.choice("Schedule night light", NL_SCHEDULES, "nightlight_schedule", key="nightlight.schedule",
                   keywords="night light schedule hours sunset sunrise"),
        OSD.text("Turn on", "nightlight_from", key="nightlight.from", desc="HH:MM (Set hours)", keywords="night light start time"),
        OSD.text("Turn off", "nightlight_to", key="nightlight.to", desc="HH:MM (Set hours)", keywords="night light end time"),
        OSD.text("Latitude", "nightlight_lat", key="nightlight.lat", desc="For sunset to sunrise, e.g. 50.45 (empty: the hours).",
                 keywords="night light location latitude sunset"),
        OSD.text("Longitude", "nightlight_lon", key="nightlight.lon", desc="e.g. 30.52", keywords="night light location longitude"),
        OSD.number("Fade", (0, 600000, 500), "nightlight_fade_ms", suffix="ms", key="nightlight.fade",
                   desc="How long the change of colour takes.", keywords="night light fade transition"),
        note("A schedule runs while the night light helper runs; it starts at sign-in after the next update of the OSD.",
             key="nightlight.signin"),
    ]


def _display_vrr():
    """Explicit VRR / adaptive sync toggle on the Display page (hidden when unsupported, reflects Xorg block)."""
    import display
    has_vrr = display.vrr_supported()
    blk = display.xorg_vrr_block()
    if not has_vrr:
        if blk["blocked"]:
            return [
                header("Variable refresh rate"),
                note("Variable refresh rate is disabled at X startup by a system xorg.conf.d configuration file.",
                     key="display.vrr-xorg-note"),
            ]
        return []
    if blk["blocked"]:
        desc = ("Blocked at X startup by a system xorg.conf.d configuration file; turning it on here applies to "
                "this session only without modifying that file. Your monitor's own variable-refresh setting must match.")
    else:
        desc = ("Matches your monitor's refresh rate to game frame rates (adaptive sync / VRR) to reduce tearing. "
                "Your monitor's own variable-refresh setting must match.")
    reload_text = ("gsync on | off, at once; lasts until log-off"
                   if display.nvidia_driver() and display.tool("gsync") else "at once")
    return [
        header("Variable refresh rate"),
        toggle("Variable refresh rate", lambda: display.gsync_status()["on"], display.gsync_set, key="display.vrr",
               desc=desc,
               stored=("Blocked at X startup (xorg.conf.d)" if blk["blocked"]
                       else "Driver / X11 VRR state (display-vrr.json)"),
               reload=reload_text,
               keywords="variable refresh rate adaptive sync vrr gsync freesync"),
    ]


def display():
    def brightness(win):
        import brightnesspage
        return brightnesspage.BrightnessWidget(win)

    def mode(win):
        import displaypage
        return displaypage.DisplayModeBlock(win)

    return [
        header("Brightness"),
        custom("Change brightness", brightness, key="brightness",
               keywords="brightness dim night monitor slider ddc"),
        toggle("Night light", _nl_on, _nl_set, key="display.nightlight", stored="nfua-osd nightlight on|off",
               reload="at once", keywords="night light blue light warm colour"),
        link("Night light settings", lambda: ("page", "nightlight"), key="display.nightlight-settings",
             keywords="night light settings schedule strength"),
        header("Scale and layout"),
        choice("Change the size of text, apps, and other items", scale_options(), _scale_get, _scale_set,
               key="display.scale", stored="~/.config/nfua/shell/scale.json (nfua-common)",
               reload="at the next sign-in (nfua-scale-signin)",
               keywords="scale scaling size text apps dpi zoom 100 125 150 175 200 225 250 300 percent hidpi"),
        note("A new size takes effect when you sign out and in again.", key="display.scale-note"),
        link("Sign out now", _sign_out, key="display.signout", keywords="sign out log off logout",
             desc="Ends this session after you confirm: save your work first."),
        custom("Display resolution and refresh rate", mode, key="display-resolution",
               keywords="display resolution refresh rate hz mode monitor keep these display settings revert"),
    ] + _display_vrr() + [
        header("Multiple displays"),
        link("Project to a second screen or TV (Win+P)", _project_open, key="display.project",
             desc="PC screen only, Duplicate, Extend or Second screen only, each with the 15-second keep-or-revert question.",
             keywords="project projector second screen tv duplicate extend mirror multiple displays win+p"),
        toggle("Show these choices when a display is connected", _project_auto, _project_auto_set, key="display.project-auto",
               stored="~/.config/nfua/settings/project.json", reload="at once (the resident Win+P copy reads it at each connection)",
               keywords="project hotplug connect tv monitor auto show"),
    ] + (_gpu_power() if _nvidia() else []) + [
        header("Other display settings"),
        link("Advanced display settings", lambda: ("page", "advanced-display"), key="display-advanced",
             desc="Monitor, resolution, refresh rate, variable refresh, driver switches and everything "
                  "else that decides input lag.",
             keywords="resolution refresh rate scale monitor input lag advanced"),
    ]


def _nvidia():
    """Is NVIDIA's own driver driving a card here (display.nvidia_driver)? The power limit block exists only then
    (Wave B2: hidden on other graphics cards, where nvidia-smi has nothing to set)."""
    import display
    try:
        return bool(display.nvidia_driver())
    except Exception:                                      # noqa: BLE001  (unreadable: leave the block out)
        return False


def _gpu_power():
    return [header("Graphics"),
            custom("Power limit of the graphics card", lambda win: __import__("gpupage").GpuPowerWidget(win),
                   key="gpu-power", keywords="gpu graphics card power limit cap watts tdp")]


# ------------------------------------------------------------------ Advanced display


def advanced_display():
    import display

    def gsync_line():
        st = display.gsync_status()
        return (st.get("line") or "").splitlines()[:2] or ["(no answer)"]

    def scale_text():
        main, details = display.scale_parts(display.scale())     # the effective scale, not GDK's whole number (H-21)
        if not main:
            raise store.Missing("nothing says the scale (no shell scale, no window scaling factor)")
        return main + ("   (%s)" % ", ".join(details) if details else "")

    def info(win):
        import displaypage
        return displaypage.AdvancedDisplayWidget(win)

    def mode(win):
        import displaypage
        return displaypage.ModeWidget(win, win.widget_for("display-info").control)

    has_vrr = display.vrr_supported()
    has_nv = display.nvidia_driver() and bool(display.tool("nvidia-settings"))
    return [
        header("Display information"),
        custom("Display information", info, key="display-info",
               keywords="monitor edid connection hdmi resolution refresh rate hz colour format bit depth scale "
                        "g-sync gsync vrr freesync compositor sync to vblank vsync allow flipping graphics card "
                        "gpu driver nvidia power cap frame cap fps input lag latency"),
        header("Resolution and refresh rate"),
        custom("Display resolution and refresh rate", mode, key="display-mode",
               keywords="display resolution refresh rate hz mode keep these display settings revert"),
    ] + (_vrr(display) if has_vrr else []) + ([
        header("Driver"),
        toggle("Sync to VBlank", lambda: display.nv_switch("SyncToVBlank"),
               lambda v: display.nv_set_switch("SyncToVBlank", v), key="nv.SyncToVBlank", screen=True,
               desc="The driver's V-Sync for OpenGL programs that leave the choice to the driver. A program's or "
                    "game's own V-Sync setting wins.",
               stored="X server state, set with nvidia-settings -a SyncToVBlank", reload=display.nv_persistence(),
               keywords="vsync v-sync vertical sync tearing nvidia"),
        toggle("Allow Flipping", lambda: display.nv_switch("AllowFlipping"),
               lambda v: display.nv_set_switch("AllowFlipping", v), key="nv.AllowFlipping", screen=True,
               desc="Lets full-screen OpenGL programs hand their frames straight to the screen (page flipping) "
                    "instead of copying them: less lag. Leave it on.",
               stored="X server state, set with nvidia-settings -a AllowFlipping", reload=display.nv_persistence(),
               keywords="flipping page flip nvidia latency"),
    ] if has_nv else []) + [
        header("Games"),
        toggle("Auto-sync game FPS cap to display refresh rate (Hz - 3)",
               lambda: __import__("pages.gaming", fromlist=["_auto_fps_get"])._auto_fps_get(),
               lambda v: __import__("pages.gaming", fromlist=["_auto_fps_set"])._auto_fps_set(v),
               key="display.auto_fps_sync", stored="nfua-presets → auto_fps_sync / --sync-fps",
               reload="at once (updates compatibility and HUD frame caps)",
               keywords="auto sync game fps cap refresh rate hz vrr presets dxvk vkd3d"),
        (note("The frame cap for games is set by Performance Presets.", key="display-cap")
         if not os.path.exists(display.cap_file()) else
         number("Frame cap for games (Proton)", display.cap_value, display.cap_write, minmax=(0, 1000, 1), suffix="fps",
               key="display-cap",
               desc="For games run through Proton (DXVK and VKD3D); native Linux games are not affected. "
                    "0 = no cap (also when the file sets none); otherwise 30 to 1000.",
               stored="~/.config/environment.d/proton-fps-limit.conf → DXVK_FRAME_RATE, VKD3D_FRAME_RATE",
               reload="games started after the next login (Steam keeps the old value until it is started in a "
                      "fresh session)",
               keywords="frame cap fps limit proton dxvk vkd3d games steam")),
        header("Related settings"),
        link("Mouse", lambda: ("page", "mouse"), key="display-mouse", desc="Pointer speed and acceleration.",
             keywords="mouse pointer"),
    ] + ([link("Graphics driver settings", launcher("nvidia-settings"), key="display-nvidia",
               desc=("The driver's own window. Variable refresh is blocked at X startup by a system "
                     "xorg.conf.d file; use the switch on this page to toggle it for this session."
                     if display.xorg_vrr_block()["blocked"] else "The driver's own window."),
               keywords="nvidia settings graphics driver")]
         if has_nv else []) + [
        link("Xfce display settings", launcher("xfce4-display-settings"), key="display-xfce",
             desc="Xfce's own window for resolution, rotation and several monitors.", keywords="xfce display"),
        expander("Advanced", "display.advanced"),
    ] + [_under("display.advanced", it) for it in (
        value("Scale of text, apps and other items", scale_text, key="display-scale",
              stored="xfconf channel xsettings → /Gdk/WindowScalingFactor, and QT_SCREEN_SCALE_FACTORS in ~/.xsessionrc",
              readonly="change it on the Display page; it needs a log-off",
              keywords="scale scaling 200 dpi hidpi size of text"),
        link("Open Appearance (Window Scaling is on its Settings tab)", launcher("xfce4-appearance-settings"),
             key="display-appearance", keywords="window scaling appearance xfce"),
    ) if it is not None] + ([_under("display.advanced", value("Variable refresh status", gsync_line, key="gsync.status"))]
                            if has_vrr else [])


def _vrr(display):
    """The variable refresh switch: shown when `gsync` or a native VRR backend is available."""
    blk = display.xorg_vrr_block()
    reload_text = ("gsync on | off, at once; lasts until log-off"
                   if display.nvidia_driver() and display.tool("gsync") else "at once")
    stored_text = ("X server state; blocked at start by a file in the X configuration (xorg.conf.d)"
                   if blk["blocked"] else "X server / display driver VRR state (display-vrr.json)")
    return [header("Variable refresh rate"),
            toggle("Variable refresh rate", lambda: display.gsync_status()["on"], display.gsync_set, key="gsync",
                   desc="The monitor's own variable-refresh switch (in its menu) must match. Changing that switch "
                        "while the desktop runs can black out the screen.",
                   stored=stored_text,
                   reload=reload_text,
                   keywords="gsync g-sync vrr freesync variable refresh adaptive sync")]


# ------------------------------------------------------------------ Storage (Storage Sense + read-only drives)

CLEANUP = Hook(on_path("nfua-cleanup"), where="settings", eq=True, prefix="cleanup.",
               live="applied by nfua-cleanup at once")


def _cleanup_sense_get():
    try:
        return bool(CLEANUP.get("storage_sense"))
    except store.Missing:
        return False


def _cleanup_sense_set(on):
    CLEANUP.set("storage_sense", bool(on))


def storage_page():
    def widget(win):
        import storagepage
        return storagepage.StorageWidget(win)
    return [
        header("Storage Sense", "Optional automatic cleanup. Off until you turn it on."),
        toggle("Storage Sense (auto-empty Trash older than 30 days & low-space notice)",
               _cleanup_sense_get, _cleanup_sense_set, key="storage.sense",
               stored="~/.config/nfua/cleanup/settings.json (nfua-cleanup)",
               reload="at once",
               keywords="storage sense auto empty trash 30 days cleanup low space"),
        app_link("Open Disk Cleanup", "nfua-cleanup", title="Disk Cleanup", key="storage.cleanup",
                 desc="Empty Recycle Bin and clean caches or run Storage Sense now.",
                 keywords="disk cleanup trash recycle bin storage sense"),
        custom("Storage", widget, key="storage",
               keywords="disk drive space free used ssd nvme hdd smb share health smart "
                        "temperature backup clone"),
    ]


# ------------------------------------------------------------------ Notifications & actions

AC = Hook(py_script("nfua-actioncenter", "run.py"), where=None, prefix="ac.",
          live="applied by the Notification Center at once")
NOTIFYRC = lambda: store.app_config("nfua-actioncenter", "notifyrc")
# the Notification Center's quick actions (its tiles.py ALL / options.py TILE_IDS, as of af14c2d): id, title, sign.
# An id the Notification Center reports that is not here is shown by its id.
AC_TILES = (("settings", "All settings", 0xE713), ("network", "Network", 0xE968), ("dnd", "Focus assist", 0xE708),
            ("snip", "Screen snip", 0xE8C6), ("compositor", "Compositor", 0xE81E), ("ventilation", "Ventilation", 0xE9CA),
            ("mic", "Microphone", 0xE720), ("screen_off", "Screen off", 0xE7F4), ("clipboard", "Clipboard", 0xE77F),
            ("brightness", "Brightness", 0xE706), ("taskmgr", "Task Manager", 0xE9D9), ("search", "Search", 0xE721))
AC_TILE_DEFAULTS = ["settings", "network", "dnd", "snip", "compositor", "ventilation", "mic", "screen_off", "clipboard"]


def _source_name(v):
    return str(v[1] if isinstance(v, (list, tuple)) and len(v) > 1 else v[0] if isinstance(v, (list, tuple)) and v else v)


def _source_key(v):
    return str(v[0] if isinstance(v, (list, tuple)) and v else v)


def _app_state(entry):
    sec = store.ini_sections(NOTIFYRC()).get("Applications][" + entry, {})
    pop = sec.get("ShowPopups", "").replace(" ", "") == "false"
    hist = sec.get("ShowInHistory", "").replace(" ", "") == "false"
    return {(False, False): "on", (True, False): "quiet", (True, True): "off"}.get((pop, hist), "history-off")


def _app_set(entry, state):
    sec = "Applications][" + entry
    want = {"on": (False, False), "quiet": (True, False), "off": (True, True)}.get(state)
    if want is None:
        raise SetError("unknown choice")
    try:
        for key, off in zip(("ShowPopups", "ShowInHistory"), want):
            if off:
                store.ini_set(NOTIFYRC(), sec, key, "false", create=True)
            else:
                try:
                    store.ini_remove(NOTIFYRC(), sec, key)
                except store.Missing:
                    pass
    except OSError as e:
        raise SetError("could not write %s: %s" % (store.tilde(NOTIFYRC()), e))


def _class_name(text):
    name = text.strip()
    if not name or len(name) > 100 or "," in name:
        raise SetError("Type one window class name (no commas).")
    return name


def _rule_text(rule):
    if not isinstance(rule, dict):
        return str(rule)
    bits = [str(rule.get("source") or "(any source)")]
    if rule.get("event_id") not in (None, ""):
        bits.append("event %s" % rule["event_id"])
    if rule.get("contains"):
        bits.append('text contains "%s"' % rule["contains"])
    return "   ·   ".join(bits)


def _app_missing(entry):
    """The Notification Center marks a section it keeps for a gone app (it holds a real choice) with Installed=false;
    it alone writes or removes that line (nfua-actioncenter d09d4e4)."""
    sec = store.ini_sections(NOTIFYRC()).get("Applications][" + entry, {})
    return sec.get("Installed", "").strip() == "false"


def notification_apps():
    try:
        secs = store.ini_sections(NOTIFYRC())
    except store.Missing:
        return []
    return sorted((s.split("][", 1)[1] for s in secs if s.startswith("Applications][")),
                  key=lambda e: desktop_names(e).lower())


def notifications():
    tile = {t[0]: (t[1], t[2]) for t in AC_TILES}

    def focus():
        f = AC.get("focus_assist")
        return bool(f.get("on")) if isinstance(f, dict) else bool(f)

    def toast_ms():
        return int(AC.get("toast_ms") or 5000)

    adv = "ac.advanced"
    items = [
        header("Notifications"),
        toggle("Focus assist", focus, lambda v: AC.set("focus_assist", "on" if v else "off"), key="ac.focus_assist",
               stored=AC.stored("focus_assist"), reload=AC.live,
               desc="No pop-ups; notifications still go to the Notification Center. Timed focus assist is in the "
                    "Notification Center's gear menu.",
               keywords="do not disturb dnd quiet hours"),
        AC.toggle("Show pop-ups over full-screen windows", "toasts_over_fullscreen", keywords="game fullscreen"),
        number("Time a pop-up stays on screen", toast_ms, lambda v: AC.set("toast_ms", int(v)),
               minmax=(1000, 60000, 500), suffix="ms", key="ac.toast_ms", stored=AC.stored("toast_ms"),
               reload=AC.live, keywords="toast popup duration timeout"),
        header("Get notifications from these senders"),
    ]
    apps = notification_apps()
    opts = [("on", "On"), ("quiet", "Notification Center only, no pop-up"), ("off", "Off")]
    for e in apps:
        gone = _app_missing(e)
        items.append(choice(desktop_names(e) + (" (not installed)" if gone else ""), opts, lambda e=e: _app_state(e),
                            lambda v, e=e: _app_set(e, v), faded=gone,
                            key="notify:" + e, keywords="notifications app sender " + e,
                            stored="%s → [Applications][%s] ShowPopups, ShowInHistory" % (store.tilde(NOTIFYRC()), e),
                            reload="read at the next notification"))
    if not apps:
        items.append(note("No app has sent a notification yet."))
    items += [
        header("Quick actions"),
        list_item("Edit your quick actions", AC.list_spec(
            "tiles", known=lambda: [t[0] for t in AC_TILES], label=lambda v: tile.get(v, (v, None))[0],
            glyph=lambda v: tile.get(v, (v, None))[1], defaults=AC_TILE_DEFAULTS), "ac.tiles",
            keywords="quick actions tiles notification center add remove rearrange pin order",
            desc="The tiles at the bottom of the Notification Center: tick the ones to show, drag to put them in order."),
        link("Open the Notification Center", launcher("nfua-actioncenter"), keywords="notification center"),
        expander("Advanced", adv),
    ] + [_under(adv, it) for it in (
        AC.toggle("Show pop-ups for low-priority notifications", "low_urgency_toasts"),
        AC.toggle("Keep low-priority notifications in the Notification Center", "keep_low_urgency"),
        AC.toggle("Show the Notification Center's own tray icon", "tray_icon"),
        list_item("Apps turned off in the Notification Center", AC.list_spec(
            "muted", free=True, order=False, label=_source_name, ident=_source_key, make=lambda s: [s, s],
            add_hint="Add an app by its key (as the Notification Center names it)", empty="No app is turned off."),
            "ac.muted", keywords="muted turned off apps notifications block",
            desc="Their notifications are dropped. Remove an app here to turn it on again."),
        list_item("Apps delivered quietly", AC.list_spec(
            "quiet", free=True, order=False, label=_source_name, ident=_source_key, make=lambda s: [s, s],
            add_hint="Add an app by its key", empty="No app is delivered quietly."),
            "ac.quiet", keywords="quiet apps history no pop-up",
            desc="Their notifications go to the Notification Center without a pop-up."),
        value("Notification Center", AC.state(), key="ac.status"),
    )]
    return items


# ------------------------------------------------------------------ Clipboard

CLIP = Hook(py_script("nfua-clipboard", "run.py"), prefix="clip.", live="applied by the clipboard history at once")


def clipboard():
    if not hook_installed(CLIP):
        return [
            header("Clipboard history"),
            not_installed_card("Clipboard history", "nfua-clipboard", key="clip.not_installed"),
        ]

    def clear():
        exe = store.which("gdbus")
        if not exe:
            raise SetError("gdbus is not installed")
        return Job([exe, "call", "--session", "--dest", "net.local.Clipboard", "--object-path", "/Clipboard",
                    "--method", "net.local.Clipboard.Clear"], timeout=10)

    return [
        header("Clipboard history"),
        CLIP.choice("Where the history opens (Win+V, Insert)",
                    [("tray", "Above the taskbar clock"), ("screen", "Centre of the screen"),
                     ("window", "Centre of the active window"), ("mouse", "At the mouse pointer")],
                    "position", key="position", keywords="win+v position flyout"),
        CLIP.number("Recent items kept", (1, 500, 1), "history_size", keywords="history size limit"),
        toggle("Keep the history across restarts", lambda: bool(CLIP.get("persistence")),
               lambda v: CLIP.set("persistence", "on" if v else "off"), key="clip.persistence",
               stored=CLIP.stored("persistence"), reload=CLIP.live,
               desc="Off: recent items are dropped when the clipboard history starts and quits. Pinned items stay."),
        list_item("Apps whose copies are never recorded", CLIP.list_spec(
            "excluded_apps", free=True, order=False, defaults=[], add_hint="Add a window class name, e.g. keepassxc",
            make=_class_name, empty="No app is excluded."), "clip.excluded_apps", keywords="exclude excluded apps private password",
            desc="Window class names. Passwords and other secrets are skipped anyway; that rule cannot be switched off."),
        header("Clear clipboard data"),
        button("Clear the history", "Clear", clear, stored="~/.local/share/nfua/clipboard/",
               desc="Pinned items stay; the last cleared batches can be restored in the history.",
               reload="D-Bus net.local.Clipboard.Clear", keywords="clear delete history"),
        link("Open clipboard history", launcher("nfua-clipboard")),
        expander("Advanced", "clip.advanced"),
    ] + [_under("clip.advanced", it) for it in (
        CLIP.number("Most items that can be pinned", (1, 500, 1), "pinned_limit"),
        CLIP.number("Disk space for the recent items", (16, 4096, 16), "size_budget_mb", suffix="MB"),
        value("Clipboard history", CLIP.state(), key="clip.status"),
    )]


def _under(key, item):
    """A row under the page's Advanced expander `key`."""
    item.under = key
    return item


# ------------------------------------------------------------------ Event notifications

WATCH = Hook(py_script("nfua-eventviewer", "watcher.py"), live="applied by the tray watcher at once")
LEVELS = [("critical", "Critical only"), ("critical,error", "Critical and Error"),
          ("critical,error,warning", "Critical, Error and Warning")]


def _watch_dev_key():
    """Find the dev-session ignore key in Event Viewer watcher settings."""
    try:
        settings = WATCH.status().get("settings") or {}
    except Exception:
        settings = {}
    if "ignore_automation_sessions" in settings:
        return "ignore_automation_sessions"
    for k in settings:
        if k.startswith("ignore_") and k.endswith("_sessions") and k != "ignore_selftest":
            return k
    return "ignore_automation_sessions"


def _levels(key):
    order = ["critical", "error", "warning"]
    get = lambda: ",".join(sorted(WATCH.get(key), key=lambda x: order.index(x) if x in order else 9))
    return get, lambda v: WATCH.set(key, v.split(","))


def events():
    if not hook_installed(WATCH):
        return [
            header("Event Viewer tray watcher"),
            not_installed_card("Event Viewer", "nfua-eventviewer", key="events.not_installed"),
        ]
    bg, bs = _levels("badge_levels")
    ig, is_ = _levels("inbox_levels")
    return [
        header("Event Viewer tray watcher"),
        WATCH.toggle("Show a notification for Critical events", "notify_critical",
                     keywords="event viewer errors critical"),
        WATCH.choice("Show the tray icon", [("critical", "Only while there are Critical events"),
                                            ("errors", "While there are errors"), ("always", "Always")],
                     "show_icon"),
        choice("Events counted on the tray badge", LEVELS, bg, bs, key="badge_levels",
               stored=WATCH.stored("badge_levels"), reload=WATCH.live),
        list_item("Ignore rules", WATCH.list_spec(
            "ignore", free=True, add=False, order=False, label=_rule_text, defaults=[], empty="No ignore rule."), "watch.ignore",
            keywords="ignore rules events tray notifications",
            desc="Events the tray watcher keeps quiet about. A rule is made in Event Viewer (right-click an event > "
                 "Ignore in tray notifications); remove it here to hear of such events again."),
        link("Open Event Viewer", launcher("/usr/bin/python3", store.project("nfua-eventviewer", "eventviewer.py"))),
        expander("Advanced", "watch.advanced"),
    ] + [_under("watch.advanced", it) for it in (
        choice("Events sent to the error-handler inbox", LEVELS, ig, is_, key="inbox_levels",
               stored=WATCH.stored("inbox_levels"), reload=WATCH.live),
        WATCH.number("Treat a repeated event as the same for", (0, 1440, 1), "dedup_minutes", suffix="min"),
        WATCH.number("Notifications per hour, at most", (0, 1000, 1), "notify_per_hour"),
        WATCH.number("Inbox files per hour, at most", (0, 1000, 1), "inbox_per_hour"),
        WATCH.number("Journal lines kept around an event in an inbox file", (0, 1000, 5), "context_lines"),
        toggle("Ignore errors from development test runs",
               lambda: WATCH.get(_watch_dev_key()),
               lambda v: WATCH.set(_watch_dev_key(), bool(v)),
               key="ignore_automation_sessions",
               stored=WATCH.stored("ignore_automation_sessions"), reload=WATCH.live),
        WATCH.toggle("Ignore the test suites' own self-test events", "ignore_selftest"),
        value("Hook command", lambda: WATCH.get("hook") or "(none)", stored="~/.config/nfua/eventviewer/watcher.json → hook",
              readonly="it runs a command, so the watcher takes it from the file only (edited by hand)"),
        value("Files whose contents are always blanked out", lambda: list(WATCH.get("secret_files")) or ["(none)"],
              stored="~/.config/nfua/eventviewer/watcher.json → secret_files",
              readonly="removing an entry weakens the redaction; the watcher refuses it from outside"),
        value("Tray watcher", WATCH.state(), key="watch.status"),
    )]


# ------------------------------------------------------------------ Multitasking

EDGE = JsonApp(lambda: store.config_home("nfua", "edge-grab", "settings.json"),
               fallbacks={"no_invisible_borders": True, "keep_size_on_compositor_switch": True})

def multitasking():
    def x(prop):
        return lambda: {"true": "On", "false": "Off"}.get(store.xfconf_get("xfwm4", prop, "(not set)"),
                                                          store.xfconf_get("xfwm4", prop, "(not set)"))

    def spots():
        import windowplaces
        d = windowplaces.folder()
        try:
            names = sorted(n for n in os.listdir(d) if not n.endswith(".lock"))
        except OSError:
            raise store.Missing("%s does not exist" % store.tilde(d))
        out = []
        for n in names:
            try:
                with open(os.path.join(d, n)) as f:
                    v = f.read().split()
                out.append("%s: %s × %s at %s, %s" % (n, v[2], v[3], v[0], v[1]))
            except (OSError, IndexError):
                out.append(n)
        return out or ["(none)"]

    return [
        header("Snap windows"),
        value("Snap a window when it is dragged to a screen edge", x("/general/tile_on_move"),
              stored="xfconf channel xfwm4 → /general/tile_on_move",
              readonly="the window manager's own setting; snapping needs it on",
              keywords="snap tile aero"),
        value("Wrap windows to the next workspace", x("/general/wrap_windows"),
              stored="xfconf channel xfwm4 → /general/wrap_windows",
              readonly="stays off: snapping does not work with it on"),
        value("Wide resize zone around windows (edge-grab)",
              lambda: "Running" if store.running(r"(^|/)edge-grab( |$)") else "Not running",
              stored="zone 6 px, corner 24 px are start-time defaults",
              readonly="on / off at login is in NFUA Startup", keywords="resize border edge"),
        EDGE.toggle("No invisible window borders", "no_invisible_borders",
                    desc="Chrome and GTK apps draw no shadow margin around their windows, so the visible edge is "
                         "the real edge for resizing and snapping.",
                    reload="edge-grab picks it up at the next compositor switch or its next start; apps: newly "
                           "opened windows", keywords="shadow margin csd border gtk chrome"),
        EDGE.toggle("Keep window size when the compositor turns on or off", "keep_size_on_compositor_switch",
                    reload="edge-grab picks it up at the next compositor switch", keywords="compositor size"),
        ALTTAB.toggle("When I snap a window, show what I can snap next to it", "snap_assist",
                      desc="Snap Assist: after a window is snapped to a half or a quarter of the screen, the free "
                           "part shows the other windows; a click puts one there, Esc dismisses.",
                      keywords="snap assist side by side half quarter"),
        link("Alt+Tab switcher settings", lambda: ("page", "alttab"), keywords="alt tab task switcher"),
        header("Remembered window places",
               "Apps that remember where their window was put it back there (nfua-window-memory)."),
        custom("Remembered window places", lambda win: __import__("windowplaces").widget(win),
               key="multitasking.places", keywords="window position memory remembered places forget size nfua-window-memory"),
        app_link("Migrate legacy window-memory spots", "nfua-window-memory", "--migrate", title="Window Memory",
                 key="multitasking.windowmemory", keywords="window memory places geometry spots"),
    ]


# ------------------------------------------------------------------ Alt+Tab switcher

ALTTAB = Hook(on_path("nfua-alttab"), prefix="alttab.", live="applied by the switcher at once")


def alttab():
    if not hook_installed(ALTTAB):
        return [
            header("Alt+Tab switcher"),
            not_installed_card("Alt+Tab switcher", "nfua-alttab", key="alttab.not_installed"),
        ]

    def state():
        d = ALTTAB.status()
        if not d.get("running"):
            return "Not running (changes are saved and used when it starts)"
        return "Running, %s" % ("holds Alt+Tab" if d.get("grab") else "Alt+Tab is held by another program")

    def live_on():
        try:
            return bool(ALTTAB.get("live"))
        except store.Missing:
            return True

    adv = "alttab.advanced"
    return [
        header("Alt+Tab switcher"),
        ALTTAB.number("Wait before the panel shows", (0, 2000, 10), "show_delay_ms", suffix="ms",
                      desc="A quicker tap switches without showing it; 0 = show at once.", keywords="alt tab delay"),
        ALTTAB.toggle("Live pictures while the panel is open", "live",
                      desc="Off: only the stored snapshots are shown.", keywords="thumbnail live"),
        ALTTAB.toggle("Show only windows of the current workspace", "this_workspace_only"),
        ALTTAB.toggle("Ctrl+Alt+Tab keeps the panel open until Enter, Esc or a click", "sticky"),
        expander("Advanced", adv),
    ] + [_under(adv, it) for it in (
        ALTTAB.number("Picture height", (48, 400, 4), "thumb_height", suffix="px", keywords="thumbnail size"),
        ALTTAB.number("Live refreshes per second, per window", (1, 60, 1), "live_fps", shown_if=live_on,
                      follows=("alttab.live",)),
        ALTTAB.toggle("Take a small picture of a window when it comes to the front", "snapshot_on_focus",
                      desc="Off: nothing happens while the panel is closed; minimised windows then show icons."),
        text("Title font", lambda: str(ALTTAB.get("font")), lambda v: ALTTAB.set("font", str(v).strip()),
             key="alttab.font", stored=ALTTAB.stored("font"), reload=ALTTAB.live, keywords="font"),
        ALTTAB.number("Title size", (8, 40, 1), "font_px", suffix="px"),
        choice("Scale", [(0, "The desktop's scale"), (1, "100 %"), (2, "200 %"), (3, "300 %"), (4, "400 %")],
               lambda: int(ALTTAB.get("scale")), lambda v: ALTTAB.set("scale", int(v)), key="alttab.scale",
               stored=ALTTAB.stored("scale"), reload=ALTTAB.live),
        value("Switcher", state, key="alttab.status"),
    )]


# ------------------------------------------------------------------ About

COMMUNITY_LINKS = (
    ("website", "Website", "https://nfuaos.org", "NFUA OS home page and documentation"),
    ("patches", "Patch Notes", "https://nfuaos.org/patches", "Release notes and recent updates"),
    ("github", "GitHub", "https://github.com/nfuaos", "Source repositories and development"),
    ("issues", "Report a Bug", "https://github.com/nfuaos/nfua-os/issues", "File an issue or track bug reports"),
    ("discord", "Discord", "https://nfuaos.org/discord", "Join the community chat and support"),
)


def _community_card(_win):
    """Community & Support card on System > About (lazy Qt import so --list-pages stays Qt-free)."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout
    import look

    card = QFrame()
    card.setObjectName("communityCard")
    look.styled(card, "QFrame#communityCard { background:%(s_card)s; border:1px solid %(s_popup_border)s; "
                      "border-radius:4px; }")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 12, 16, 12)
    lay.setSpacing(6)
    card.links = {}
    card.urls = {}
    msg = QLabel("")
    msg.setObjectName("err")
    msg.setWordWrap(True)
    msg.setStyleSheet("background:transparent;")
    msg.hide()
    card.msg = msg

    def _go(url):
        try:
            open_url(url)
            msg.hide()
        except SetError as e:
            msg.setText(str(e))
            msg.show()

    for slug, title, url, desc in COMMUNITY_LINKS:
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(12)
        btn = QPushButton(title)
        btn.setObjectName("link")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(url)
        btn.setProperty("url", url)
        btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        btn.clicked.connect(lambda _checked=False, u=url: _go(u))
        row.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        info = QLabel(desc)
        info.setObjectName("dim")
        info.setWordWrap(True)
        info.setStyleSheet("background:transparent;")
        info.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row.addWidget(info, 1)
        lay.addLayout(row)
        card.links[slug] = btn
        card.urls[slug] = url

    lay.addWidget(msg)
    return card


def about():
    def os_name():
        m = re.search(r'^PRETTY_NAME="?([^"\n]+)', read_text(root("/etc/os-release")), re.M)
        return m.group(1) if m else "(unknown)"

    def cpu():
        m = re.search(r"^model name\s*:\s*(.+)$", read_text("/proc/cpuinfo"), re.M)
        return m.group(1) if m else "(unknown)"

    def ram():
        m = re.search(r"^MemTotal:\s*(\d+)", read_text("/proc/meminfo"), re.M)
        return "%s GB" % fmt.num(int(m.group(1)) / 1048576, 1) if m else "(unknown)"

    def copy_specs():
        import sysinfo
        from PyQt6.QtWidgets import QApplication
        text = sysinfo.specs_block()
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        return "Copied specs to clipboard."

    return [
        header("Device specifications"),
        value("Device name", lambda: os.uname().nodename),
        value("Processor", cpu),
        value("Installed RAM", ram),
        button("Shareable device summary (no usernames, hostnames, IPs, or serials)", "Copy specs",
               copy_specs, key="about.copy-specs",
               keywords="copy specs share specifications hardware os cpu gpu ram display"),
        header("System"),
        value("Edition", os_name, stored="/etc/os-release"),
        value("Kernel", lambda: os.uname().release),
        value("Desktop", lambda: "%s on %s" % (os.environ.get("XDG_CURRENT_DESKTOP", "(unknown)"),
                                               (os.environ.get("XDG_SESSION_TYPE") or "x11").upper())),
        link("Open Task Manager", launcher("nfua-taskmgr", "--show", "performance")),
        link("Performance & CPU Mitigations", lambda: ("page", "performance"), key="about.performance",
             keywords="performance cpu mitigations zram memory"),
        app_link("NFUA Performance Index", "nfua-bench", title="NFUA Performance Index", key="about.bench",
                 desc="Measure CPU, memory, disk, and GPU scores.", keywords="performance index benchmark score"),
    ] + ([link("Device Manager", launcher("nfua-devmgr"), key="device-manager", keywords="devices hardware drivers")]
         if store.tool("nfua-devmgr") else []) + [        # only when it is installed
        header("Community & Support", "Project website, release notes, source code, issue tracker, and community chat."),
        custom("Community & Support", _community_card, key="about.community",
               keywords="community support website patch notes github report a bug issues discord help feedback"),
    ]


def performance_page():
    """System -> Performance (M-106 CPU Mitigations, Memory & ZRAM, NFUA Performance Index, Boot & Restore)."""
    def mit_widget(win):
        import performancepage
        return performancepage.MitigationsWidget(win)

    def mem_widget(win):
        import performancepage
        return performancepage.MemoryZramWidget(win)

    return [
        header("CPU Security Mitigations", "Control speculative-execution protections (takes effect at next reboot)."),
        custom("CPU Security Mitigations", mit_widget, key="perf.mitigations",
               keywords="cpu mitigations speculative execution spectre meltdown safety max performance reboot grub"),
        header("Memory & ZRAM", "Live RAM, compressed swap (ZRAM), and kernel VM tuning."),
        custom("Memory & ZRAM", mem_widget, key="perf.memory",
               keywords="memory ram zram compressed swap swappiness page-cluster"),
        header("NFUA Performance Index"),
        app_link("Run NFUA Performance Index", "nfua-bench", title="NFUA Performance Index", key="perf.bench",
                 desc="Benchmark processor, memory, storage, and graphics performance.",
                 keywords="performance index benchmark wei rating score"),
        header("Boot & Recovery tools"),
        _tool_link_or_note("Startup and Recovery (GRUB & boot menu)", "nfua-sysprop", "--startup",
                           key="perf.startup"),
        _tool_link_or_note("System Restore", "nfua-restore", key="perf.restore"),
        _tool_link_or_note("Disk Cleanup", "nfua-cleanup", key="perf.cleanup"),
        _tool_link_or_note("Resource Monitor", "nfua-resmon", key="perf.resmon"),
        _tool_link_or_note("Task Manager (Performance tab)", "nfua-taskmgr", "--show", "performance",
                           key="perf.taskmgr"),
    ]


def _tool_link_or_note(label, tool, *args, **kw):
    if store.tool(tool):
        return link(label, launcher(tool, *args), **kw)
    return link(label, launcher(tool, *args), readonly="%s is not installed" % tool, **kw)


# ------------------------------------------------------------------ Sound


POWER = Hook(on_path("nfua-power"), where="settings", prefix="power.", live="nfua-power takes it at once")
POWER_MINUTES = [1, 2, 3, 5, 10, 15, 20, 25, 30, 45, 60, 120, 180, 240, 300, 0]      # 0 = Never


def _minutes(m):
    if m == 0:
        return "Never"
    if m < 60:
        return "%d minute%s" % (m, "" if m == 1 else "s")
    return "%d hour%s" % (m // 60, "" if m == 60 else "s")


def power_sleep():
    """System > Power & sleep through nfua-power (--status / --set); "Additional power settings"
    opens nfua-power's own window (Power Options)."""
    import pages.laptop as laptop

    opts = [(m, _minutes(m)) for m in POWER_MINUTES]

    def power_caps():
        try:
            st = POWER.status()
            return st.get("can_suspend"), st.get("can_hibernate")
        except store.Missing:
            return None, None

    cs, ch = power_caps()
    why = None if (cs is None or cs == "yes") else "this PC cannot sleep, so the sleep timer is not offered"
    has_bat = laptop.has_battery()

    items = [header("Screen")]
    if has_bat:
        items.append(POWER.choice("On battery power, turn off after", opts, "display_off_battery",
                                  reload="nfua-power takes it at once",
                                  keywords="battery screen off display timeout blank monitor turn off after"))
    items.append(POWER.choice("When plugged in, turn off after", opts, "display_off",
                              reload="nfua-power takes it at once",
                              keywords="screen off display timeout blank monitor turn off after"))
    items.append(header("Sleep"))
    if has_bat:
        items.append(
            POWER.choice("On battery power, PC goes to sleep after", opts, "sleep_after_battery",
                         reload="nfua-power takes it at once",
                         keywords="battery sleep suspend timeout idle", readonly=why) if why is None else
            value("On battery power, PC goes to sleep after", lambda: "Never", key="power.sleep_after_battery",
                  readonly=why, keywords="battery sleep suspend timeout idle")
        )
    items.append(
        POWER.choice("When plugged in, PC goes to sleep after", opts, "sleep_after",
                     reload="nfua-power takes it at once",
                     keywords="sleep suspend timeout idle", readonly=why) if why is None else
        value("When plugged in, PC goes to sleep after", lambda: "Never", key="power.sleep_after", readonly=why,
              keywords="sleep suspend timeout idle")
    )
    if has_bat:
        lid_opts = [("nothing", "Do nothing")]
        if cs not in ("no", "na"):
            lid_opts.append(("sleep", "Sleep"))
        if ch not in ("no", "na"):
            lid_opts.append(("hibernate", "Hibernate"))
        lid_opts += [("shutdown", "Shut down"), ("display_off", "Turn off the display")]
        items += [
            header("Lid"),
            POWER.choice("When I close the lid (on battery)", lid_opts, "lid_battery",
                         reload="nfua-power takes it at once",
                         keywords="lid close battery sleep hibernate shut down do nothing display"),
            POWER.choice("When I close the lid (plugged in)", lid_opts, "lid",
                         reload="nfua-power takes it at once",
                         keywords="lid close plugged in sleep hibernate shut down do nothing display"),
        ]
    items += [
        header("Wake-up"),
        POWER.toggle("Password protection on wakeup", "wakeup_password", reload="nfua-power takes it at once",
                     desc="On: the lock screen locks before the PC sleeps, so waking it up asks for your password. "
                          "Off: it wakes straight to the desktop.",
                     keywords="password wakeup wake up require sign-in lock sleep resume"),
        header("Related settings"),
        link("Additional power settings", launcher("nfua-power"), key="power.more",
             desc="Power plans and what the power buttons do.",
             keywords="power options plan power button powercfg"),
    ]
    return items


SOUND_HOOK = Hook(on_path("nfua-sound"), where="settings", eq=True, prefix="sound.",
                  live="applied by nfua-sound at once")


def _event_sounds_get():
    try:
        return bool(SOUND_HOOK.get("enable_event_sounds"))
    except store.Missing:
        val = store.xfconf_get("xsettings", "/Net/EnableEventSounds", True)
        if isinstance(val, str):
            return val.strip().lower() not in ("false", "0", "no")
        return bool(val)


def _event_sounds_set(on):
    try:
        SOUND_HOOK.set("enable_event_sounds", bool(on))
        return
    except SetError as e:
        if "unknown key" not in str(e).lower() and "does not" not in str(e).lower():
            raise
    import netedit
    exe = store.tool("xfconf-query")
    why = netedit.session_gate("event sounds", sandbox=netedit.sandboxed(exe) if exe else False)
    if why:
        raise SetError(why)
    if not exe:
        raise SetError("xfconf-query is not installed")
    rc, out, err = store.run_split(
        [exe, "-c", "xsettings", "-p", "/Net/EnableEventSounds", "-n", "-t", "bool", "-s",
         "true" if on else "false"], timeout=5)
    if rc != 0:
        raise SetError((err or out).strip() or "could not update event sounds")


def sound_page():
    def widget(win):
        import soundpage
        return soundpage.SoundWidget(win)

    items = [
        custom("Sound devices", widget, key="sound",
               keywords="choose your output device master volume mute speaker choose your input device "
                        "test your microphone input volume level meter sink source"),
        header("Event sounds"),
        toggle("Enable event sounds", _event_sounds_get, _event_sounds_set, key="sound.event_sounds",
               stored="~/.config/nfua/sound/settings.json (nfua-sound) & xfconf xsettings → /Net/EnableEventSounds",
               reload="applied at once",
               keywords="event sounds notification chimes sound scheme mute system sounds"),
        header("Advanced sound options"),
        link("App volume and device preferences", launcher("nfua-taskbar", "--mixer"), key="sound-mixer",
             desc="Opens the Volume Mixer: one slider per application that plays something.",
             keywords="volume mixer app volume application"),
    ]
    if store.tool("nfua-sound"):
        items += [header("Related settings"),
                  link("Sound Control Panel", launcher("nfua-sound"), key="sound-control-panel",
                       desc="Playback, Recording, Sounds, Communications and each device's properties.",
                       keywords="sound control panel mmsys playback recording sounds communications device properties")]
    return items


PAGES = [
    Page("display", "Display", 0xE7F4, display,
         "brightness gsync compositor resolution monitor variable refresh rate adaptive sync vrr freesync"),
    Page("advanced-display", "Advanced display", 0xE7F8, advanced_display,
         "advanced display monitor resolution refresh rate hz input lag latency g-sync gsync vrr compositor vsync "
         "sync to vblank allow flipping nvidia driver gpu power cap frame cap fps scale colour format",
         aliases=("display-advanced", "advanceddisplay", "input-lag")),
    Page("nightlight", "Night light", 0xE708, night_light, "night light blue light filter warm colour schedule sunset strength",
         aliases=("nightlight-settings", "display-nightlight")),
    Page("sound", "Sound", 0xE767, sound_page,
         "sound audio master volume mute speakers headphones output input microphone mic device level mixer",
         aliases=("audio", "volume")),
    Page("powersleep", "Power & sleep", 0xE7E8, power_sleep,
         "power sleep screen off display timeout battery lid close plugged in hibernate shut down do nothing",
         aliases=("power-sleep", "powersleep-settings")),
    Page("storage", "Storage", 0xEDA2, storage_page,
         "disks drives space free used health smart temperature shares backups", aliases=("storagesense", "disks")),
    Page("notifications", "Notifications & actions", 0xE91C, notifications,
         "notifications notification center focus assist popups", aliases=("quiethours", "focusassist", "actioncenter")),
    Page("clipboard", "Clipboard", 0xE77F, clipboard, "clipboard history win+v"),
    Page("events", "Event notifications", 0xE7BA, events, "event viewer tray watcher errors",
         aliases=("eventviewer",)),
    Page("multitasking", "Multitasking", 0xE7C4, multitasking, "snap windows edge resize"),
    Page("alttab", "Alt+Tab switcher", 0xE8AB, alttab, "alt tab task switcher window pictures thumbnails",
         aliases=("alt-tab", "taskswitcher", "multitasking-alttab")),
    Page("about", "About", 0xE946, about,
         "about pc version device name community support website patch notes github report a bug discord"),
    Page("performance", "Performance", 0xE9D9, performance_page,
         "performance cpu mitigations zram memory swap index benchmark boot restore",
         aliases=("system-performance", "perf", "window-memory")),
]
