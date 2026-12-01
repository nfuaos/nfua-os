#!/usr/bin/env python3
"""Offscreen tests for Beta 1 Settings updates:
- M-196 & M-176: Hide casual compositor toggles & remove "F12 toggles it" copy
- M-199: Steam Shader Pre-Caching toggle (config.vdf, running/not-installed notices, nfua-games sync)
- M-177: Opt-in nfua-overlay global hotkeys toggle (hotkeys_enabled, default False)
"""
import json
import os
import shutil
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)
for _k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(_k)

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401
from nfua_common import testing  # noqa: E402

W = tempfile.mkdtemp(prefix="nfua-settings-beta1-")
os.environ["W"] = W
os.environ["HOME"] = W + "/home"
os.environ["XDG_CONFIG_HOME"] = W + "/home/.config"
os.environ["XDG_DATA_HOME"] = W + "/home/.local/share"
os.environ["XDG_CACHE_HOME"] = W + "/home/.cache"
os.environ["XDG_STATE_HOME"] = W + "/home/.local/state"
os.environ["NFUA_SETTINGS_CALLS"] = W + "/calls"
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["NFUA_SETTINGS_APPS"] = W + "/home/apps"
os.environ["NFUA_SETTINGS_PROC"] = W + "/proc"
os.environ["NFUA_SETTINGS_STEAM_ROOT"] = W + "/steam"
os.environ["PATH"] = W + "/bin:" + os.environ.get("PATH", "")

import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.seed_display(W)

from PyQt6.QtTest import QTest  # noqa: E402
import app as appmod  # noqa: E402
import display  # noqa: E402
import pages  # noqa: E402
import pages.gaming as gaming_page  # noqa: E402
import pages.personalisation as pers_page  # noqa: E402
import pages.system as sys_page  # noqa: E402
import steamshader  # noqa: E402
import store  # noqa: E402
from model import SetError  # noqa: E402

qapp = appmod.make_app()
PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, extra)


def calls():
    try:
        with open(os.environ["NFUA_SETTINGS_CALLS"], encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


try:
    # ================================================================ M-196 & M-176
    adv_keys = {getattr(it, "key", None) for it in sys_page.advanced_display()}
    lat_keys = {getattr(it, "key", None) for it in gaming_page.latency_page()}
    vfx_keys = {getattr(it, "key", None) for it in pers_page.visual_effects()}
    check("M-196 casual compositor toggles hidden across System / Gaming / Visual Effects",
          "compositor" not in adv_keys and "gaming.compositor" not in lat_keys
          and "vfx.compositor" not in vfx_keys and "vfx.compositor-note" not in vfx_keys,
          (adv_keys, lat_keys, vfx_keys))

    f12_hits = []
    for c in pages.registry().categories:
        for p in c.pages:
            for it in p.build():
                for field in ("label", "desc", "stored", "reload", "readonly", "keywords"):
                    val = getattr(it, field, "") or ""
                    if isinstance(val, str) and "f12" in val.lower():
                        f12_hits.append((p.id, getattr(it, "key", None), field, val))
    check("M-176 zero F12 copy across all Settings pages", not f12_hits, f12_hits)

    w_comp = display.warnings({"compositor": True, "outputs": []})
    check("M-176 display.warnings mentions compositor lag without F12",
          len(w_comp) == 1 and "compositor is on" in w_comp[0] and "F12" not in w_comp[0], w_comp)

    # ================================================================ M-199: Steam Shader Pre-Caching
    # 1) Steam not installed
    compat_none = {it.key: it for it in gaming_page.compat_page() if getattr(it, "key", None)}
    sp_none = compat_none.get("gaming.steam.shader_precache")
    check("M-199 Steam missing: toggle readonly with honest notice",
          sp_none is not None and not sp_none.writable and "not installed" in sp_none.readonly.lower()
          and "gaming.steam.shader_note" in compat_none)
    try:
        steamshader.set_enabled(True)
        raised_missing = False
    except SetError as e:
        raised_missing = "not installed" in str(e).lower()
    check("M-199 Steam missing: set_enabled raises SetError", raised_missing)

    # 2) Steam installed & closed (config.vdf with comments, tabs, DisableShaderCache=1)
    vdf_path = W + "/steam/config/config.vdf"
    raw_vdf = (
        '"InstallConfigStore"\n'
        '{\n'
        '\t"Software"\n'
        '\t{\n'
        '\t\t"Valve"\n'
        '\t\t{\n'
        '\t\t\t"Steam"\n'
        '\t\t\t{\n'
        '\t\t\t\t// keep comment untouched\n'
        '\t\t\t\t"AutoUpdateWindowEnabled"\t\t"0"\n'
        '\t\t\t\t"ShaderCacheManager"\n'
        '\t\t\t\t{\n'
        '\t\t\t\t\t"HasCurrentBucket"\t\t"1"\n'
        '\t\t\t\t\t"DisableShaderCache"\t\t"1"\n'
        '\t\t\t\t\t"EnableShaderBackgroundProcessing"\t\t"0"\n'
        '\t\t\t\t}\n'
        '\t\t\t}\n'
        '\t\t}\n'
        '\t}\n'
        '}\n'
    )
    fixtures.w(vdf_path, raw_vdf)
    check("M-199 reads DisableShaderCache=1 as False", steamshader.is_enabled() is False)

    # Stand-in nfua-games advertising exact `steam_shader_precaching` key (matching nfua-games 4996cc4)
    games_state = W + "/games_hook.json"
    fixtures.w(games_state, json.dumps({"steam_shader_precaching": False}))
    fixtures.w(W + "/bin/nfua-games", """#!/usr/bin/env python3
import json, os, sys
st_path = %r
calls_path = os.environ["NFUA_SETTINGS_CALLS"]
with open(calls_path, "a") as f:
    f.write("nfua-games " + " ".join(sys.argv[1:]) + "\\n")
if sys.argv[1:3] == ["--keys", "--json"]:
    print(json.dumps({"steam_shader_precaching": {"kind": "bool", "default": False}}))
    sys.exit(0)
if sys.argv[1:2] == ["--set"]:
    d = json.load(open(st_path))
    for arg in sys.argv[2:]:
        k, v = arg.split("=", 1)
        d[k] = (v == "true")
    json.dump(d, open(st_path, "w"))
    sys.exit(0)
sys.exit(0)
""" % games_state, 0o755)

    win = appmod.SettingsWindow(pages.registry())
    win.resize(1130, 800)
    win.show()
    QTest.qWait(50)
    win.open_page("gaming-compat")
    QTest.qWait(50)
    iw_sp = win.widget_for("gaming.steam.shader_precache")
    check("M-199 UI toggle shows False when DisableShaderCache=1",
          iw_sp is not None and iw_sp.control.isEnabled() and iw_sp.control.isChecked() is False)

    iw_sp.control.click()
    QTest.qWait(60)
    updated_vdf = open(vdf_path, encoding="utf-8").read()
    gs = json.load(open(games_state))
    stamp_f = steamshader.stamp_path()
    check("M-199 toggling ON updates config.vdf cleanly and preserves comments/other keys",
          '"DisableShaderCache"\t\t"0"' in updated_vdf
          and '"EnableShaderBackgroundProcessing"\t\t"1"' in updated_vdf
          and '// keep comment untouched' in updated_vdf
          and '"AutoUpdateWindowEnabled"\t\t"0"' in updated_vdf
          and '"HasCurrentBucket"\t\t"1"' in updated_vdf
          and steamshader.is_enabled() is True, updated_vdf)
    check("M-199 syncs nfua-games steam_shader_precaching and creates stamp",
          gs["steam_shader_precaching"] is True and os.path.isfile(stamp_f), (gs, stamp_f))

    backup_files = os.listdir(store.BACKUP_DIR()) if os.path.isdir(store.BACKUP_DIR()) else []
    check("M-199 backup & changelog created",
          any(f.endswith("__config__config.vdf") for f in backup_files)
          and "Steam Shader Pre-Caching" in open(store.LOG_FILE()).read(), backup_files)

    iw_sp.control.click()
    QTest.qWait(60)
    gs2 = json.load(open(games_state))
    check("M-199 toggling OFF sets DisableShaderCache=1 & EnableShaderBackgroundProcessing=0",
          steamshader.is_enabled() is False and gs2["steam_shader_precaching"] is False)

    # Nonzero exit from nfua-games --set is NOT silently swallowed (VDF + stamp still updated)
    fixtures.w(W + "/bin/nfua-games", """#!/usr/bin/env python3
import json, sys
if sys.argv[1:3] == ["--keys", "--json"]:
    print(json.dumps({"steam_shader_precaching": {"kind": "bool", "default": False}}))
    sys.exit(0)
if sys.argv[1:2] == ["--set"]:
    print("nfua-games: refused in test", file=sys.stderr)
    sys.exit(1)
sys.exit(0)
""", 0o755)
    os.unlink(stamp_f)
    try:
        steamshader.set_enabled(True)
        sync_failed_reported = False
    except SetError as e:
        sync_failed_reported = "refused in test" in str(e) and "steam_shader_precaching" in str(e)
    check("M-199 nonzero nfua-games --set raises SetError while VDF + stamp still succeed",
          sync_failed_reported and steamshader.is_enabled() is True and os.path.isfile(stamp_f))

    # Older nfua-games with no shader keys in --keys --json still works cleanly
    fixtures.w(W + "/bin/nfua-games", """#!/usr/bin/env python3
import json, sys
if sys.argv[1:3] == ["--keys", "--json"]:
    print("{}")
sys.exit(0)
""", 0o755)
    steamshader.set_enabled(False)
    check("M-199 works cleanly when nfua-games has no shader key yet", steamshader.is_enabled() is False)

    # HOME-based steam_roots() alignment (requires steamapps/)
    home_steam = W + "/home/.local/share/Steam"
    fixtures.w(home_steam + "/config/config.vdf", raw_vdf)
    old_sr = os.environ.pop("NFUA_SETTINGS_STEAM_ROOT")
    try:
        check("M-199 steam_roots ignores dir without steamapps/", steamshader.steam_roots() == [])
        os.makedirs(home_steam + "/steamapps", exist_ok=True)
        check("M-199 steam_roots finds ~/.local/share/Steam with steamapps/",
              steamshader.steam_roots() == [os.path.realpath(home_steam)]
              and steamshader.config_path() == os.path.realpath(home_steam + "/config/config.vdf"))
    finally:
        os.environ["NFUA_SETTINGS_STEAM_ROOT"] = old_sr

    # Missing ShaderCacheManager block creates it cleanly
    minimal_vdf = (
        '"InstallConfigStore"\n'
        '{\n'
        '\t"Software"\n'
        '\t{\n'
        '\t\t"Valve"\n'
        '\t\t{\n'
        '\t\t\t"Steam"\n'
        '\t\t\t{\n'
        '\t\t\t\t"AutoUpdateWindowEnabled"\t\t"0"\n'
        '\t\t\t}\n'
        '\t\t}\n'
        '\t}\n'
        '}\n'
    )
    fixtures.w(vdf_path, minimal_vdf)
    check("M-199 missing ShaderCacheManager defaults to True", steamshader.is_enabled() is True)
    steamshader.set_enabled(False)
    check("M-199 adds ShaderCacheManager block when missing",
          steamshader.is_enabled() is False and '"ShaderCacheManager"' in open(vdf_path).read())

    # 3) Steam running -> honest warning notice & SetError
    proc_pid = W + "/proc/4242"
    os.makedirs(proc_pid, exist_ok=True)
    fixtures.w(proc_pid + "/comm", "steam\n")
    fixtures.w(proc_pid + "/stat", "4242 (steam) S 1 4242 4242 0 -1 4194304 0 0 0 0 0 0 0 0 20 0 1 0 0 0 0 0\n")
    win.open_page("gaming-compat")
    QTest.qWait(50)
    iw_run = win.widget_for("gaming.steam.shader_precache")
    note_run = win.widget_for("gaming.steam.shader_note")
    check("M-199 Steam running: toggle readonly + warning notice",
          iw_run is not None and not iw_run.control.isEnabled() and iw_run.item.readonly
          and "running" in iw_run.item.readonly.lower()
          and note_run is not None and getattr(note_run.item, "tone", None) == "warn")
    before_bytes = open(vdf_path, "rb").read()
    try:
        steamshader.set_enabled(True)
        refused_running = False
    except SetError as e:
        refused_running = "running" in str(e).lower()
    check("M-199 Steam running: set_enabled refuses and leaves config.vdf untouched",
          refused_running and open(vdf_path, "rb").read() == before_bytes)
    shutil.rmtree(W + "/proc")

    # 4) Automation gate (non-sandboxed path simulation)
    import netedit  # noqa: E402
    orig_sandboxed = netedit.sandboxed
    netedit.sandboxed = lambda *a: False
    try:
        for var in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_TEST"):
            os.environ[var] = "1"
            try:
                steamshader.set_enabled(True)
                gated = False
            except SetError:
                gated = True
            check("M-199 automation gate refuses " + var, gated)
            del os.environ[var]
    finally:
        netedit.sandboxed = orig_sandboxed

    # ================================================================ M-177: nfua-overlay hotkeys_enabled
    win.open_page("gaming-overlay")
    QTest.qWait(60)
    iw_hk = win.widget_for("gaming.ov.hotkeys_enabled")
    check("M-177 gaming-overlay has Global overlay hotkeys toggle defaulting to False (opt-in)",
          iw_hk is not None and iw_hk.control.isEnabled() and iw_hk.control.isChecked() is False)
    n0 = len(calls())
    iw_hk.control.click()
    QTest.qWait(60)
    ov_st = json.load(open(W + "/hooks/nfua-overlay.json"))["settings"]
    check("M-177 toggling ON calls nfua-overlay --set hotkeys_enabled=true",
          ov_st["hotkeys_enabled"] is True
          and "nfua-overlay --set hotkeys_enabled=true" in calls()[n0:], (ov_st, calls()[n0:]))
    iw_hk.control.click()
    QTest.qWait(60)
    ov_st2 = json.load(open(W + "/hooks/nfua-overlay.json"))["settings"]
    check("M-177 toggling OFF sets hotkeys_enabled=false", ov_st2["hotkeys_enabled"] is False)

    # Fallback when nfua-overlay does not expose hotkeys_enabled yet
    ov_hook_data = json.load(open(W + "/hooks/nfua-overlay.json"))
    ov_hook_data["settings"].pop("hotkeys_enabled", None)
    fixtures.w(W + "/hooks/nfua-overlay.json", json.dumps(ov_hook_data))
    fixtures.w(W + "/bin/nfua-overlay", """#!/usr/bin/env python3
import json, sys
if "--status" in sys.argv:
    print(json.dumps({"running": False, "settings": {"backend": "auto"}}))
    sys.exit(0)
if "--set" in sys.argv:
    print("nfua-overlay: unknown key 'hotkeys_enabled'", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
""", 0o755)
    gaming_page.OVERLAY_HOOK._at = 0.0
    check("M-177 fallback getter defaults to False without Store.Missing",
          gaming_page._ov_hotkeys_get() is False)
    gaming_page._ov_hotkeys_set(True)
    ov_cfg = store.app_config("nfua-overlay", "settings.json")
    check("M-177 fallback setter writes settings.json when --set lacks key",
          json.load(open(ov_cfg))["hotkeys_enabled"] is True and gaming_page._ov_hotkeys_get() is True)

    win.close()
finally:
    shutil.rmtree(W, ignore_errors=True)

print("beta1_gaming: %d passed, %d failed" % (PASS, FAIL))
testing.qt_exit(1 if FAIL else 0, threads=appmod.page_workers())
