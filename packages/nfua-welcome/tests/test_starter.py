"""Unit + offscreen Qt UI tests for Step 3 Starter Packs, Browser Picker, and Curated Essentials.

Runs under `nfua_offscreen` with fenced stand-ins (`nfua-install`, `xdg-mime`, `nfua-taskbar`).
Validates:
1. Every Starter Pack / Browser / Curated app ID resolves cleanly inside `nfua-install`'s catalog
   (real sibling `nfua-install/catalog/*.json` when present, plus stand-in catalog fixture).
2. No forbidden items (Telegram, qBittorrent) appear in the Step 3 wizard catalog.
3. CLI `--list --json`, `--plan`, `--finish --yes`, and automation-gate refusals.
4. Step 3 UI: 1-click Starter Pack toggle + sync, Browser Picker + default/pin, Finish hand-off to
   `nfua-install --page browse --entry <id>`, Done page per-app launch buttons, 1366x768 fit,
   and NVIDIA warning banner compatibility.
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))

from nfua_welcome import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402

TMP = offscreen.setup(app="nfua-welcome", model="B", scale="1")
os.environ.setdefault("W", TMP)
testing.require_harness()
import world  # noqa: E402

world.check_harness()
BEFORE = world.fingerprint()
for k in automation.keys():
    del os.environ[k]

from PyQt6.QtCore import QEventLoop, QPoint, QTimer  # noqa: E402
from PyQt6.QtWidgets import QCheckBox, QPushButton, QTextEdit  # noqa: E402
from nfua_common.qt import accesskeys  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
from nfua_welcome import finish, gpu, keyboard, safety, starter, studio  # noqa: E402
from nfua_welcome.ui import app as appmod  # noqa: E402

t = Checks("welcome-starter")
RUN = os.path.join(HERE, "run.py")

FIXTURE_CATALOG = {
    "curated": [{"id": "classic-web-fonts", "title": "Classic web fonts", "installed": None, "available": True}],
    "categories": [
        {"id": "games", "name": "Games", "apps": [
            {"name": "steam-installer", "installed": None},
            {"name": "lutris", "installed": None},
            {"name": "mangohud", "installed": None},
            {"name": "goverlay", "installed": None},
        ]},
        {"id": "video", "name": "Video, audio and streaming", "apps": [
            {"name": "obs-studio", "installed": None},
            {"name": "vlc", "installed": None},
        ]},
        {"id": "graphics", "name": "Graphics and photos", "apps": [
            {"name": "gimp", "installed": None},
        ]},
        {"id": "office", "name": "Office", "apps": [
            {"name": "libreoffice", "installed": None},
        ]},
        {"id": "internet", "name": "Internet", "apps": [
            {"program_id": "firefox", "name": "firefox", "installed": "133.0"},
            {"program_id": "chrome", "name": "google-chrome-stable", "installed": None},
            {"program_id": "brave", "name": "com.brave.Browser", "installed": None},
            {"program_id": "chromium", "name": "org.chromium.Chromium", "installed": None},
            {"program_id": "ungoogled-chromium", "name": "io.github.ungoogled_software.ungoogled_chromium", "installed": None},
            {"program_id": "discord", "name": "discord", "installed": None},
        ]},
        {"id": "system", "name": "System tools", "apps": [
            {"program_id": "vscode", "name": "code", "installed": None},
        ]},
    ],
}

FIXTURE_GAMING = [
    {"id": "launchers", "name": "Launchers", "programs": [
        {"id": "steam", "package": "steam-installer", "installed": None, "available": True},
        {"id": "heroic", "flatpak": "com.heroicgameslauncher.hgl", "installed": None, "available": True},
        {"id": "lutris", "package": "lutris", "installed": None, "available": True},
    ]},
    {"id": "voice", "name": "Voice & remote play", "programs": [
        {"id": "discord", "package": "discord", "installed": None, "available": True},
        {"id": "sunshine", "flatpak": "dev.lizardbyte.app.Sunshine", "installed": None, "available": True},
        {"id": "moonlight", "flatpak": "com.moonlight_stream.Moonlight", "installed": None, "available": True},
    ]},
]

FIXTURE_EXTRAS = {
    "components": [
        {"id": "voice", "name": "Voice commands", "state": "not installed", "detail": ""},
        {"id": "gamemode", "name": "Game Mode", "state": "not installed", "detail": ""},
    ],
    "bundles": [
        {"id": "gamer", "name": "Gamer", "parts": ["apt:steam-installer", "apt:mangohud", "gamemode"]},
    ],
}


def spin(ms=40):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(40)
    return bool(cond())


def cli(w, *args, extra=None):
    p = subprocess.run([sys.executable, RUN] + list(args), capture_output=True, text=True, timeout=60,
                       env=w.child_env(**(extra or {})))
    return p.returncode, p.stdout, p.stderr


# ------------------------------------------------------------------ 1. Catalog 1:1 resolution
def t_catalog_resolution():
    # Validate against stand-in catalog fixture
    known_fixture = set()
    for e in FIXTURE_CATALOG["curated"]:
        known_fixture.add(e["id"])
    for c in FIXTURE_CATALOG["categories"]:
        for a in c["apps"]:
            if a.get("program_id"):
                known_fixture.add(a["program_id"])
            if a.get("name"):
                known_fixture.add(a["name"])
    for sec in FIXTURE_GAMING:
        for p in sec["programs"]:
            known_fixture.add(p["id"])
    known_fixture.add("ge-proton")

    for eid in starter.ALL_ENTRY_IDS:
        info = starter.app_info(eid)
        pkg = info.get("package")
        t.ok(eid in known_fixture or (pkg and pkg in known_fixture),
             "fixture catalog resolves %s" % eid, info)

    # Validate against real sibling nfua-install catalog when present
    inst_dir = os.path.join(os.path.dirname(HERE), "nfua-install", "catalog")
    prog_path = os.path.join(inst_dir, "programs.json")
    feat_path = os.path.join(inst_dir, "featured.json")
    ext_path = os.path.join(inst_dir, "extras.json")
    if os.path.isfile(prog_path) and os.path.isfile(feat_path):
        with open(prog_path, encoding="utf-8") as f:
            pdata = json.load(f)
        with open(feat_path, encoding="utf-8") as f:
            fdata = json.load(f)
        with open(ext_path, encoding="utf-8") as f:
            edata = json.load(f)
        prog_ids = {p["id"]: p for p in pdata.get("programs", [])}
        curated_ids = {e["id"]: e for e in fdata.get("curated", [])}
        cat_pkgs = {p for c in fdata.get("categories", []) for p in c.get("packages", [])}
        extra_ids = {c["id"] for c in edata.get("components", [])} | {b["id"] for b in edata.get("bundles", [])}

        for b in starter.BROWSERS:
            t.ok(b["id"] in prog_ids, "real programs.json has browser %s" % b["id"])
        for p in starter.STARTER_PACKS:
            for aid in p["apps"]:
                t.ok(aid in starter.ALL_ENTRY_IDS, "starter pack %s app %s in APP_MAP" % (p["id"], aid))
        for eid in starter.ALL_ENTRY_IDS:
            info = starter.app_info(eid)
            pkg = info.get("package")
            resolves = (
                eid in prog_ids
                or eid in curated_ids
                or eid in cat_pkgs
                or (pkg and pkg in cat_pkgs)
                or eid == "ge-proton"
            )
            t.ok(resolves, "real nfua-install catalog resolves %s" % eid, info)
        t.ok("voice" in extra_ids, "real extras.json has voice component")

    t.ok("telegram" not in starter.ALL_ENTRY_IDS and "qbittorrent" not in starter.ALL_ENTRY_IDS,
         "Telegram and qBittorrent excluded from first-boot wizard")
    t.raises(ValueError, lambda: starter.normal_apps(["bad-app"]), "unknown app id refused")
    t.raises(ValueError, lambda: starter.normal_browser("netscape"), "unknown browser id refused")
    t.eq(starter.normal_apps("steam, discord, steam"), ["steam", "discord"], "normal_apps deduplicates")


# ------------------------------------------------------------------ 2. Logic, CLI & automation gate
def t_starter_cli_and_gate():
    w = world.World(
        install=FIXTURE_EXTRAS,
        catalog=FIXTURE_CATALOG,
        gaming=FIXTURE_GAMING,
        ge_proton={"installed": []},
        desktops=["firefox.desktop"],
    ).apply()
    world.clear_home_state()

    rc, out, err = cli(w, "--list", "--json")
    d = json.loads(out) if rc == 0 else {}
    t.ok(rc == 0 and "starter" in d and len(d["starter"]["packs"]) == 2 and len(d["starter"]["browsers"]) == 5,
         "--list --json includes starter packs and 5 browsers", err)

    rc, out, err = cli(w, "--plan", "--apps", "steam,discord,classic-web-fonts",
                       "--browser", "chrome", "--default-browser", "--pin-browser")
    p = json.loads(out) if rc == 0 else {}
    ex = (p.get("parts") or {}).get("extras") or {}
    t.ok(rc == 0 and [a["id"] for a in ex.get("apps", [])] == ["chrome", "steam", "discord", "classic-web-fonts"],
         "--plan queues uninstalled browser and starter pack apps", err)
    t.eq(ex.get("opens")[-3:], ["--page", "browse", "--entry"] if False else ["browse", "--entry", "chrome"],
         "--plan opens App Installer on first queued entry")
    t.ok(any("classic-web-fonts" in ln or "Classic Web Fonts" in ln for ln in p.get("text", [])),
         "--plan text includes Classic Web Fonts")
    t.ok(w.read("install-opened.json") is None, "--plan launches nothing")

    # --finish with installed firefox + default/pin + steam
    rc, out, err = cli(w, "--finish", "--apps", "steam,discord",
                       "--browser", "firefox", "--default-browser", "--pin-browser", "--yes")
    res = json.loads(out) if rc == 0 else {}
    t.ok(rc == 0 and res.get("ok"), "--finish --yes applies browser default/pin and launches App Installer", err)
    t.eq((w.read("install-opened.json") or {}).get("args"), ["--page", "browse", "--entry", "steam"],
         "App Installer opened on --page browse --entry steam")
    t.eq((w.read("default-browser.json") or {}).get("desktop"), "firefox.desktop",
         "xdg-mime set firefox.desktop as default")
    t.eq((w.read("taskbar-pins.json") or {}).get("pinned"), ["firefox.desktop"],
         "nfua-taskbar --pin pinned firefox.desktop")

    # Automation gate blocks all mutations
    for var in ("CLAUDE_CODE_ENTRYPOINT", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
        os.environ[var] = "test"
        try:
            t.raises(safety.Refused, lambda: starter.launch_entry("chrome"), "gate blocks launch_entry (%s)" % var)
            t.raises(safety.Refused, lambda: starter.apply_browser_actions({"id": "firefox", "set_default": True, "pin": True}),
                     "gate blocks apply_browser_actions (%s)" % var)
            rc_g, out_g, _e = cli(w, "--finish", "--apps", "steam", "--yes", extra={var: "test"})
            t.ok(rc_g == 1 and "automation session" in out_g, "gate blocks CLI --finish --apps (%s)" % var)
        finally:
            os.environ.pop(var, None)
    w.clean()


# ------------------------------------------------------------------ 3. Offscreen UI Step 3 tests
def t_starter_ui():
    w = world.World(
        install=FIXTURE_EXTRAS,
        catalog=FIXTURE_CATALOG,
        gaming=FIXTURE_GAMING,
        ge_proton={"installed": []},
        desktops=["firefox.desktop"],
        gpus=[{"slot": "0000:01:00.0", "vendor": "0x10de", "class": "0x030000",
               "device": "0x1c03", "driver": "nouveau"}],
    ).apply()
    world.clear_home_state()

    app, win = appmod.build(scale_factor=1.0, first_sign_in=False)
    win.resize(1366, 768)
    win.show()
    until(lambda: all(win.ready.values()), 20)
    win.go(3)
    spin(80)

    t.eq(win.status()["step"], "extras", "UI navigated to Step 3")
    t.ok(win.gpu_banner.isVisibleTo(win), "Wave B3b GPU warning banner stays visible on Step 3")
    t.ok(set(win.pack_btns) == {"gamer-pack", "streamer-pack"}, "both Starter Pack buttons rendered")
    t.ok(set(win.browser_btns) == {"firefox", "chrome", "brave", "chromium", "ungoogled-chromium"},
         "all 5 Browser Picker buttons rendered")
    t.ok("voice" in win.ex_checks, "voice component wired into ex_checks")

    # Zero forced defaults
    t.eq(win.apps_choice(), None, "zero apps pre-selected (no forced installs)")
    t.eq(win.browser_choice(), None, "no browser pre-selected")

    # 1366x768 fit & access key uniqueness
    page = win.pages.widget(3)
    inner = page.widget()
    for wid in inner.findChildren(QPushButton) + inner.findChildren(QCheckBox):
        if wid.isVisible():
            t.ok(wid.mapTo(inner, QPoint(0, 0)).x() + wid.width() <= inner.width() + 1,
                 "Step 3 control %r fits inside 1366x768 width" % accesskeys.plain(wid.text()))

    # Click Gamer Starter Pack -> checks steam, discord, classic-web-fonts
    win.pack_btns["gamer-pack"].click()
    spin(40)
    t.ok(win.pack_btns["gamer-pack"].isChecked() and "Selected" in win.pack_btns["gamer-pack"].text(),
         "Gamer Starter Pack button marks Selected")
    t.eq(set(win.apps_choice() or ()), {"steam", "discord", "classic-web-fonts"},
         "Gamer Starter Pack selects steam, discord, classic-web-fonts")

    # Uncheck one -> pack untoggles
    win.app_checks["discord"].setChecked(False)
    spin(40)
    t.ok(not win.pack_btns["gamer-pack"].isChecked(), "unchecking a pack app untoggles pack button")

    # Click Streamer / Creator Pack -> selects obs, vlc, gimp, classic-web-fonts
    win.pack_btns["streamer-pack"].click()
    spin(40)
    t.ok(win.pack_btns["streamer-pack"].isChecked()
         and {"obs", "vlc", "gimp", "classic-web-fonts"}.issubset(set(win.apps_choice() or ())),
         "Streamer / Creator Pack selects obs, vlc, gimp, classic-web-fonts")

    # Pick installed Firefox + set default & pin
    win.browser_btns["firefox"].click()
    spin(30)
    t.ok(win.browser_default_pin.isEnabled(), "picking browser enables default & pin checkbox")
    win.browser_default_pin.setChecked(True)
    spin(30)
    t.ok("default and pinned" in win.browser_note.text(), "browser note confirms default & pin for installed Firefox")

    # Plan dialog reflects picks
    win.show_plan()
    dlg = win.plan_dialog
    until(lambda: "OBS Studio" in dlg.findChild(QTextEdit).toPlainText(), 15)
    ptxt = dlg.findChild(QTextEdit).toPlainText()
    t.ok("OBS Studio" in ptxt and "Classic Web Fonts" in ptxt and "firefox.desktop" in ptxt,
         "What Finish will do lists picked apps and Firefox default/pin")
    dlg.reject()

    # Finish -> launches first app in App Installer + sets Firefox default & pin + shows Done entry buttons
    win.next()
    t.ok(until(lambda: win.status()["step"] == "done", 20), "Finish reaches Done page")
    t.eq((w.read("default-browser.json") or {}).get("desktop"), "firefox.desktop", "UI Finish sets Firefox default")
    t.eq((w.read("taskbar-pins.json") or {}).get("pinned"), ["firefox.desktop"], "UI Finish pins Firefox to taskbar")
    opened1 = (w.read("install-opened.json") or {}).get("args")
    t.ok(opened1 and opened1[:3] == ["--page", "browse", "--entry"], "UI Finish launches App Installer on --page browse --entry")
    t.ok("vlc" in win.entry_btns and "gimp" in win.entry_btns, "Done page lists remaining queued apps with Open buttons")

    win.entry_btns["vlc"].click()
    t.ok(until(lambda: (w.read("install-opened.json") or {}).get("args") == ["--page", "browse", "--entry", "vlc"], 10),
         "Done page Open button launches App Installer on --page browse --entry vlc")

    win.close()
    w.clean()

    # Missing App Installer degrades gracefully
    w_miss = world.World(programs=["xfconf-query", "setxkbmap"]).apply()
    world.clear_home_state()
    _a2, win2 = appmod.build(scale_factor=1.0, first_sign_in=False)
    win2.resize(1366, 768)
    win2.show()
    until(lambda: all(win2.ready.values()), 20)
    win2.go(3)
    spin(40)
    t.ok("not installed" in win2.ex_note.text() and not win2.ex_checks and not win2.app_checks,
         "missing nfua-install degrades gracefully with empty ex_checks/app_checks")
    win2.close()
    w_miss.clean()


def t_packaged_x4_guard():
    w = world.World().apply()
    saved_argv0 = sys.argv[0]
    keys = (
        "NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY", "NFUA_WELCOME_TEST", "NFUA_COMMON_RESTART_TEST",
        "NFUA_WELCOME_APP_DIRS", "NFUA_WELCOME_STANDINS", "NFUA_WELCOME_XKB_RULES",
        "NFUA_WELCOME_SYSTEM_KEYBOARD", "NFUA_WELCOME_PROC", "NFUA_WELCOME_SYSROOT",
        "NFUA_SYSROOT", "NFUA_WELCOME_BACKGROUNDS",
    )
    saved_env = {k: os.environ.get(k) for k in keys}
    try:
        sys.argv[0] = "/usr/lib/nfua/nfua-welcome/run.py"
        os.environ["NFUA_HARNESS"] = "1"
        os.environ["NFUA_WELCOME_TEST"] = "1"
        os.environ["NFUA_WELCOME_APP_DIRS"] = "/tmp/fake"
        os.environ["NFUA_WELCOME_STANDINS"] = "/tmp/fake-standins"
        os.environ["NFUA_WELCOME_XKB_RULES"] = "/tmp/fake-rules.lst"
        os.environ["NFUA_WELCOME_SYSTEM_KEYBOARD"] = "/tmp/fake-kbd"
        os.environ["NFUA_WELCOME_PROC"] = "/tmp/fake-proc"
        os.environ["NFUA_WELCOME_SYSROOT"] = "/tmp/fake-sysroot"
        os.environ["NFUA_SYSROOT"] = "/tmp/fake-sysroot2"
        os.environ["NFUA_WELCOME_BACKGROUNDS"] = "/tmp/fake-bg"
        t.ok(safety.in_harness() is False,
             "Fable X-4: packaged /usr/ entrypoint ignores NFUA_HARNESS / NFUA_WELCOME_TEST")
        app_dirs = starter._application_dirs()
        t.ok("/tmp/fake" not in app_dirs and any(d.endswith("/applications") for d in app_dirs),
             "Fable X-4: packaged /usr/ entrypoint ignores NFUA_WELCOME_APP_DIRS", app_dirs)
        t.eq(safety.check_program("/usr/bin/true"), "/usr/bin/true",
             "Fable X-4: packaged /usr/ entrypoint ignores NFUA_WELCOME_STANDINS in check_program()")
        t.eq(keyboard.rules_path(), keyboard.RULES,
             "Fable X-4: packaged /usr/ entrypoint ignores NFUA_WELCOME_XKB_RULES")
        t.eq(keyboard.system_keyboard_path(), keyboard.SYSTEM_KEYBOARD,
             "Fable X-4: packaged /usr/ entrypoint ignores NFUA_WELCOME_SYSTEM_KEYBOARD")
        t.eq(keyboard.proc_root(), "/proc",
             "Fable X-4: packaged /usr/ entrypoint ignores NFUA_WELCOME_PROC")
        t.eq(gpu.sysroot(), "/",
             "Fable X-4: packaged /usr/ entrypoint ignores NFUA_WELCOME_SYSROOT / NFUA_SYSROOT")
        t.ok("/tmp/fake-bg" not in studio.wallpaper_dirs(),
             "Fable X-4: packaged /usr/ entrypoint ignores NFUA_WELCOME_BACKGROUNDS")

        # Non-packaged script WITHOUT NFUA_HARNESS / NFUA_HIDDEN_DISPLAY must NOT enter harness
        sys.argv[0] = os.path.join(HERE, "run.py")
        os.environ.pop("NFUA_HARNESS", None)
        os.environ.pop("NFUA_HIDDEN_DISPLAY", None)
        os.environ["NFUA_WELCOME_TEST"] = "1"
        os.environ["NFUA_COMMON_RESTART_TEST"] = "1"
        t.ok(safety.in_harness() is False,
             "Fable X-4: non-packaged entrypoint without NFUA_HARNESS/NFUA_HIDDEN_DISPLAY has in_harness() == False")
        t.eq(keyboard.rules_path(), keyboard.RULES,
             "Fable X-4: test env switches ignored without NFUA_HARNESS/NFUA_HIDDEN_DISPLAY")
        t.eq(gpu.sysroot(), "/",
             "Fable X-4: GPU sysroot override ignored without NFUA_HARNESS/NFUA_HIDDEN_DISPLAY")
    finally:
        sys.argv[0] = saved_argv0
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        w.clean()


for fn in (t_catalog_resolution, t_starter_cli_and_gate, t_starter_ui, t_packaged_x4_guard):
    t.section(fn)
world.clear_home_state()
t.eq(world.fingerprint(), BEFORE, "the real keyboard settings, Studio files and Welcome marker are unchanged")
testing.qt_exit(t)
