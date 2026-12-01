"""Gaming Settings category (M-107): 6 pages covering Game Mode, Performance & Latency,
Overlay & Capture, Preset Wheel, Compatibility & Storage, and Controllers & Audio."""
import os

from model import Page, button, choice, custom, header, link, note, number, toggle, value
from pages.common import Hook, app_link, hook_installed, launcher, not_installed_card, on_path
import store


class _GameModeHook(Hook):
    def status(self, fresh=False):
        try:
            return super().status(fresh=fresh)
        except store.Missing as e:
            if "a test must not use the real folder" in str(e):
                raise store.NoScreen(str(e))
            raise


GAMEMODE_HOOK = _GameModeHook(on_path("nfua-gamemode"), where="settings", eq=True, prefix="gaming.gm.",
                              live="applied by Game Mode on next or active run")
OVERLAY_HOOK = Hook(on_path("nfua-overlay"), where="settings", eq=True, prefix="gaming.ov.",
                    live="nfua-overlay applies it at once")
PRESETS_HOOK = Hook(on_path("nfua-presets"), where="settings", eq=True, prefix="gaming.pre.",
                    live="nfua-presets applies it at once")


def _gm_status():
    exe = store.tool("nfua-gamemode")
    if not exe:
        raise store.Missing("nfua-gamemode is not installed")
    rc, out, err = store.run_split([exe, "--status"], timeout=5)
    if rc != 0:
        msg = (err or out).strip()
        if "a test must not use the real folder" in msg:
            raise store.NoScreen(msg)
        raise store.Missing("nfua-gamemode did not respond")
    import json
    return json.loads(out)


def _gm_on():
    return bool(_gm_status().get("on"))


def _gm_set(on):
    exe = store.tool("nfua-gamemode")
    if not exe:
        from model import SetError
        raise SetError("nfua-gamemode is not installed")
    rc, _out, err = store.run_split([exe, "--on" if on else "--off"], timeout=10)
    if rc != 0:
        from model import SetError
        raise SetError((err or "").strip() or "Could not switch Game Mode")


def gamemode_page():
    if not hook_installed(GAMEMODE_HOOK):
        return [
            header("Game Mode", "Frees CPU cores for the active game and freezes selected background apps (Win+G)."),
            not_installed_card("Game Mode", "nfua-gamemode", select="gamemode",
                               desc="One key pauses chosen background programs and gives the active game its own CPU cores.",
                               key="gaming.gm.not_installed"),
        ]

    def summary():
        st = _gm_status()
        parts = [
            "State: " + ("On" if st.get("on") else "Off"),
            "Game detected: " + ("Yes" if st.get("game_running") else "No"),
            "Frozen background apps: %d" % int(st.get("frozen", 0)),
            "CPU split active: " + ("Yes" if st.get("split") else "No"),
        ]
        return " · ".join(parts)

    return [
        header("Game Mode", "Frees CPU cores for the active game and freezes selected background apps (Win+G)."),
        toggle("Game Mode", _gm_on, _gm_set, key="gaming.gamemode",
               stored="nfua-gamemode --on | --off (Win+G toggles anytime)",
               reload="at once", keywords="game mode cpu cores freeze win+g"),
        value("Live Game Mode status", summary, key="gaming.gm.summary", follows=("gaming.gamemode",),
              keywords="game mode frozen apps split status"),
        GAMEMODE_HOOK.choice("CPU core assignment", [("auto", "Auto (by CPU topology)"), ("manual", "Manual core map"),
                                                     ("off", "Off (no core split)")], "cpu_mode",
                             keywords="cpu split core affinity topology game mode"),
        header("Benchmarks & tools"),
        app_link("Open Game Mode & Frame-Time Comparison", "nfua-gamemode", title="Game Mode",
                 key="gaming.gm.open", desc="Inspect frozen app rules and compare normal vs Game Mode frame times.",
                 keywords="game mode frame time comparison"),
        app_link("Run NFUA Performance Index", "nfua-bench", title="NFUA Performance Index",
                 key="gaming.gm.bench", desc="Measure CPU, memory, storage, and graphics performance.",
                 keywords="performance index benchmark score"),
    ]


def latency_page():
    import display

    items = [
        header("Display & Frame Pacing", "Key knobs affecting render queue depth and input latency."),
    ]
    if display.vrr_supported():
        items.append(toggle("Variable refresh rate",
                            lambda: (display.gsync_status() or {}).get("on", False),
                            lambda v: display.gsync_set(bool(v)), key="gaming.vrr",
                            stored="gsync on | off", reload="at the display mode change",
                            keywords="vrr variable refresh adaptive sync"))
    items += [
        custom("Link health & CPU mitigations status",
               lambda win: __import__("performancepage").LatencyReadoutWidget(win),
               key="gaming.latency.readout",
               keywords="hdmi dp dsc uncompressed cable errors link cpu mitigations spectre meltdown"),
        link("Advanced display settings", lambda: ("page", "advanced-display"), key="gaming.advdisp",
             keywords="advanced display flipping vblank"),
        link("Configure CPU mitigations & ZRAM in System → Performance", lambda: ("page", "performance"),
             key="gaming.perfpage", keywords="performance cpu mitigations zram memory"),
    ]
    return items


def _ov_hotkeys_get():
    """Opt-in `hotkeys_enabled` (default False): prefer `nfua-overlay --status`, else its settings.json."""
    st = OVERLAY_HOOK.settings()
    if "hotkeys_enabled" in st:
        return bool(st["hotkeys_enabled"])
    try:
        data = store.read_json(store.app_config("nfua-overlay", "settings.json"))
        if isinstance(data, dict) and "hotkeys_enabled" in data:
            return bool(data["hotkeys_enabled"])
    except store.Missing:
        pass
    return False


def _ov_hotkeys_set(on):
    from model import SetError
    val = bool(on)
    try:
        OVERLAY_HOOK.set("hotkeys_enabled", val)
        return
    except SetError as e:
        msg = str(e).lower()
        if "unknown key" not in msg and "no key" not in msg:
            raise
    import netedit
    cfg = store.app_config("nfua-overlay", "settings.json")
    why = netedit.session_gate("overlay hotkeys", sandbox=netedit.sandboxed(cfg))
    if why:
        raise SetError(why)
    try:
        store.json_set(cfg, ["hotkeys_enabled"], val, create=True)
    except OSError as e:
        raise SetError("could not write %s: %s" % (store.tilde(cfg), e))


def overlay_page():
    if not hook_installed(OVERLAY_HOOK):
        return [
            header("Overlay & Capture", "Settings for nfua-overlay (Alt+Z panel, instant replay, FPS HUD, recording)."),
            not_installed_card("Overlay & Capture", "nfua-overlay",
                               desc="Alt+Z overlay panel, instant replay, FPS HUD, and screen capture.",
                               key="gaming.ov.not_installed"),
        ]
    return [
        header("Overlay & Capture", "Settings for nfua-overlay (Alt+Z panel, instant replay, FPS HUD, recording)."),
        toggle("Global overlay hotkeys", _ov_hotkeys_get, _ov_hotkeys_set,
               key="gaming.ov.hotkeys_enabled",
               desc="Opt-in: enables global X11 hotkey grabs (Alt+Z panel, instant replay, recording, FPS HUD). "
                    "Leave off when using menus or per-game launches only.",
               stored="nfua-overlay --set hotkeys_enabled",
               reload="nfua-overlay applies it at once",
               keywords="overlay hotkeys global grab opt-in alt+z key helper"),
        OVERLAY_HOOK.choice("Capture backend", [("auto", "Automatic"), ("kms", "KMS / DRM direct"),
                                                ("x11", "X11 / Xcomposite")], "backend",
                            keywords="capture backend kms x11"),
        OVERLAY_HOOK.choice("Quality preset", [("balanced", "Balanced"), ("high", "High"), ("lossless", "Lossless")],
                            "quality", keywords="recording replay quality"),
        OVERLAY_HOOK.choice("Capture frame rate", [("60", "60 fps"), ("120", "120 fps"), ("160", "160 fps")],
                            "fps", keywords="fps capture frame rate"),
        OVERLAY_HOOK.choice("Video codec", [("hevc", "HEVC (H.265)"), ("h264", "H.264"), ("av1", "AV1")],
                            "codec", keywords="codec hevc h264 av1 encoder"),
        OVERLAY_HOOK.number("Instant replay buffer", (10, 600, 10), "replay_seconds", suffix="s",
                            keywords="replay buffer seconds shadowplay"),
        OVERLAY_HOOK.number("Bitrate", (5, 200, 5), "bitrate", suffix="Mbps", keywords="bitrate mbps capture"),
        OVERLAY_HOOK.toggle("Capture mouse cursor", "cursor", keywords="cursor mouse pointer capture"),
        OVERLAY_HOOK.toggle("Capture desktop audio", "desktop_audio", keywords="desktop audio sound capture"),
        OVERLAY_HOOK.toggle("Capture microphone", "mic", keywords="mic microphone voice capture"),
        header("Open Overlay windows"),
        app_link("Open Overlay panel (Alt+Z)", "nfua-overlay", title="NFUA Overlay", key="gaming.ov.panel",
                 keywords="overlay panel alt+z"),
        app_link("Open Overlay Settings", "nfua-overlay", "--settings", title="NFUA Overlay", key="gaming.ov.settings",
                 keywords="overlay settings hotkeys hud"),
        app_link("Open Overlay Benchmark viewer", "nfua-overlay", "--benchmarks", title="NFUA Overlay",
                 key="gaming.ov.bench", keywords="overlay benchmarks charts"),
    ]


def presets_page():
    if not hook_installed(PRESETS_HOOK):
        return [
            header("Preset Wheel", "Quickly switch visual, GPU, fan, and frame-rate profiles from the radial wheel."),
            not_installed_card("Preset Wheel", "nfua-presets", select="presets",
                               desc="Switch Game Mode, the frame cap, V-Sync, and power settings from one radial wheel.",
                               key="gaming.pre.not_installed"),
        ]

    def cur_preset():
        st = PRESETS_HOOK.status()
        ap = st.get("applied")
        if isinstance(ap, dict):
            return ap.get("name") or ap.get("id") or "Default"
        return str(ap or "Default")

    return [
        header("Preset Wheel", "Quickly switch visual, GPU, fan, and frame-rate profiles from the radial wheel."),
        value("Active preset", cur_preset, key="gaming.pre.active", keywords="preset wheel active profile"),
        PRESETS_HOOK.toggle("Show confirmation on screen when switching", "osd", keywords="osd preset confirmation"),
        PRESETS_HOOK.choice("Wheel & editor theme", [("follow", "Follow shell"), ("dark", "Dark"), ("light", "Light")],
                            "theme", keywords="preset wheel theme dark light"),
        header("Configure presets"),
        app_link("Open Preset Wheel Editor", "nfua-presets", "--configure", title="NFUA Presets",
                 key="gaming.pre.edit", desc="Edit Max FPS, Max Smoothness, Normal, and Max Beauty wheel slices.",
                 keywords="preset wheel editor configure max fps smooth beauty"),
    ]


def _auto_fps_get():
    try:
        return bool(PRESETS_HOOK.get("auto_fps_sync"))
    except store.Missing:
        return False


def _auto_fps_set(on):
    PRESETS_HOOK.set("auto_fps_sync", bool(on))
    if on:
        exe = store.tool("nfua-presets")
        if exe:
            from nfua_common import automation
            if not automation.in_environ() or os.environ.get("NFUA_SETTINGS_CALLS"):
                store.run_split([exe, "--sync-fps"], timeout=10)


def compat_page():
    import display
    import steamshader

    st = steamshader.status()
    if not st["installed"]:
        shader_items = [
            toggle("Steam Shader Pre-Caching", lambda: False, None,
                   key="gaming.steam.shader_precache",
                   readonly="Steam is not installed (no config.vdf found).",
                   desc="Downloads and pre-compiles GPU shaders in Steam to reduce in-game stutter.",
                   stored="Steam config/config.vdf → ShaderCacheManager",
                   keywords="steam shader pre-caching cache vulkan dxvk"),
            note("Steam is not installed on this computer.", key="gaming.steam.shader_note"),
        ]
    elif st["running"]:
        shader_items = [
            toggle("Steam Shader Pre-Caching", steamshader.is_enabled, steamshader.set_enabled,
                   key="gaming.steam.shader_precache",
                   readonly="Steam is running: close Steam first so it does not overwrite config.vdf on exit.",
                   desc="Downloads and pre-compiles GPU shaders in Steam to reduce in-game stutter.",
                   stored="%s → ShaderCacheManager" % store.tilde(st["path"]),
                   keywords="steam shader pre-caching cache vulkan dxvk"),
            note("Steam is currently running. Close Steam to change Shader Pre-Caching.",
                 key="gaming.steam.shader_note", tone="warn"),
        ]
    else:
        shader_items = [
            toggle("Steam Shader Pre-Caching", steamshader.is_enabled, steamshader.set_enabled,
                   key="gaming.steam.shader_precache",
                   desc="Downloads and pre-compiles GPU shaders in Steam to reduce in-game stutter.",
                   stored="%s → DisableShaderCache, EnableShaderBackgroundProcessing" % store.tilde(st["path"]),
                   reload="next Steam start",
                   keywords="steam shader pre-caching cache vulkan dxvk"),
        ]

    return [
        header("Compatibility Frame Cap", "Environment-level FPS limiters used by compatibility translation layers."),
        toggle("Auto-sync game FPS cap to display refresh rate (Hz - 3)", _auto_fps_get, _auto_fps_set,
               key="gaming.auto_fps_sync", stored="nfua-presets → auto_fps_sync / --sync-fps",
               reload="at once (updates Proton / DXVK / VKD3D / MangoHud cap)",
               desc="Keeps compatibility and HUD frame caps slightly below the active monitor refresh rate for VRR.",
               keywords="auto sync game fps cap refresh rate hz vrr presets dxvk vkd3d mangohud"),
        (note("The compatibility frame cap is set by Preset Wheel.", key="gaming.cap")
         if not os.path.exists(display.cap_file()) else
         number("Global compatibility frame cap", display.cap_value, display.cap_write, minmax=(0, 1000, 1), suffix="fps",
                key="gaming.cap",
                desc="Sets DXVK_FRAME_RATE and VKD3D_FRAME_RATE (0 = unlimited, or 30–1000 fps).",
                stored="~/.config/environment.d/proton-fps-limit.conf",
                reload="next launch of a compatible game",
                keywords="frame cap fps limit dxvk vkd3d compatibility")),
        header("Steam Shader Pre-Caching"),
    ] + shader_items + [
        header("Games & Storage"),
        app_link("Open NFUA Games launcher", "nfua-games", title="NFUA Games", key="gaming.compat.games",
                 keywords="games library launcher"),
        app_link("Open Disk Cleanup", "nfua-cleanup", title="Disk Cleanup", key="gaming.compat.cleanup",
                 keywords="disk cleanup cache shader temp"),
        link("Storage settings", lambda: ("page", "storage"), key="gaming.compat.storage",
             keywords="storage ssd drives free space"),
    ]


def controllers_page():
    import sound

    def audio_out():
        d = sound.read()
        s = next((x for x in d.get("sinks", []) if x["name"] == d.get("default_sink")), None)
        return "%s (%d%%%s)" % (s["description"], s["volume"], ", muted" if s.get("mute") else "") if s else "Unknown"

    def tester(win):
        import gamepadwidget
        return gamepadwidget.GamepadTester(win)

    return [
        header("Audio output"),
        value("Current playback device", audio_out, key="gaming.audio.out", keywords="audio speakers headphones"),
        link("Sound settings", lambda: ("page", "sound"), key="gaming.audio.sound", keywords="sound volume audio"),
        app_link("Classic Sound Dialog", "nfua-sound", title="Sound", key="gaming.audio.mmsys",
                 keywords="sound dialog playback recording"),
        header("Game controllers", "Live evdev / joystick input tester (/dev/input/js*, opened only while viewing this page)."),
        custom("Controller stick & button tester", tester, key="gaming.controllers.tester",
               keywords="gamepad controller joystick stick button trigger tester evdev js0"),
    ]


PAGES_GAMING = [
    Page("gaming-gamemode", "Game Mode", 0xE7FC, gamemode_page,
         "game mode win+g cpu cores freeze background apps", aliases=("gamemode",)),
    Page("gaming-latency", "Performance & Latency", 0xE9D9, latency_page,
         "latency fps vrr mitigations display link performance", aliases=("gaming-performance",)),
    Page("gaming-overlay", "Overlay & Capture", 0xE714, overlay_page,
         "overlay replay record fps hud capture screenshot bitrate hotkeys opt-in", aliases=("overlay", "capture")),
    Page("gaming-presets", "Preset Wheel", 0xE771, presets_page,
         "presets wheel max fps smooth beauty profiles", aliases=("presets",)),
    Page("gaming-compat", "Compatibility & Storage", 0xEDA2, compat_page,
         "compatibility frame cap dxvk vkd3d games storage disk cleanup steam shader pre-caching",
         aliases=("gaming-storage",)),
    Page("gaming-controllers", "Controllers & Audio", 0xE7FC, controllers_page,
         "controller gamepad joystick stick button audio headset sound", aliases=("controllers", "gamepad")),
]
