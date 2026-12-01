"""One-time Steam Shader Pre-Caching opt-out and Gaming Settings toggle (M-199):
only against stand-in Steam folders under $W. Covers Steam-running guard, automation/read-only
gates, atomic VDF update, stamp preventing re-apply after user re-enable, JSON/VDF roundtrip,
and the real Steam config.vdf left untouched."""
import glob
import hashlib
import json
import os
import pwd
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from nfua_games import wire  # noqa: E402,F401
from nfua_common import automation, testing  # noqa: E402

testing.require_harness()
from nfua_common.testing.check import Checks  # noqa: E402
import fixtures  # noqa: E402

W = os.environ["W"]


def real_configs():
    home = pwd.getpwuid(os.getuid()).pw_dir
    out = []
    seen = set()
    for rel in (".steam/steam/config/config.vdf", ".steam/debian-installation/config/config.vdf"):
        for f in sorted(glob.glob(os.path.join(home, rel))):
            rf = os.path.realpath(f)
            if rf in seen:
                continue
            seen.add(rf)
            try:
                with open(f, "rb") as fh:
                    out.append((f, hashlib.sha256(fh.read()).hexdigest()))
            except OSError:
                pass
    return out


REAL_BEFORE = real_configs()
P = fixtures.build(os.path.join(W, "lib-sh"))
fixtures.apply(P)
from nfua_games import launch, shaders, steam, vdf, vdfedit  # noqa: E402

t = Checks("shaders")
RUN = [sys.executable, os.path.join(HERE, "run.py")]
CFG = os.path.join(P["steam"], "config", "config.vdf")
ORIG_CFG = open(CFG, "rb").read()


def cli(*args, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(RUN + list(args), capture_output=True, text=True, env=e, timeout=60)


def scm(path=CFG):
    return vdf.get(vdf.load(path), "InstallConfigStore", "Software", "Valve", "Steam", "ShaderCacheManager", default={})


def test_initial_read():
    st = shaders.read_config()
    t.eq((st["available"], st["enabled"], st["stamp_applied"]), (True, True, False),
         "initial config.vdf without ShaderCacheManager reads as enabled, stamp absent")
    want_default = os.path.join(os.path.expanduser("~"), ".local", "state", "nfua", "games",
                                "steam-shader-default-applied")
    if os.environ.get("XDG_STATE_HOME"):
        want_default = os.path.join(os.environ["XDG_STATE_HOME"], "nfua", "games", "steam-shader-default-applied")
    t.eq(st["stamp_path"], want_default, "default stamp path is $HOME/.local/state/nfua/games/...")
    custom_state = os.path.join(W, "custom-state")
    t.eq(shaders.stamp_path(environ=dict(os.environ, XDG_STATE_HOME=custom_state)),
         os.path.join(custom_state, "nfua", "games", "steam-shader-default-applied"),
         "stamp_path honors $XDG_STATE_HOME")
    r = cli("--get", "steam_shader_precaching")
    t.eq((r.returncode, r.stdout.strip()), (0, "true"), "--get steam_shader_precaching reads live config.vdf")
    r = cli("--shader-precaching", "status")
    t.eq((r.returncode, json.loads(r.stdout)["enabled"]), (0, True), "--shader-precaching status JSON")


def test_steam_running_guard():
    fake = fixtures.fake_steam(P)
    try:
        res = shaders.apply_default_once()
        t.eq((res["applied"], res["reason"]), (False, "steam_running"), "apply_default_once refuses while Steam runs")
        t.ok(not os.path.exists(shaders.stamp_path()), "... and does not create the stamp")
        t.eq(open(CFG, "rb").read(), ORIG_CFG, "... config.vdf untouched byte for byte")
        t.raises(launch.Refused, lambda: shaders.set_enabled(False), "set_enabled refuses while Steam runs")
        r = cli("--set", "steam_shader_precaching=off")
        t.eq(r.returncode, 1, "--set steam_shader_precaching=off refuses while Steam runs")
        r2 = cli("--shader-precaching", "off")
        t.eq(r2.returncode, 1, "--shader-precaching off refuses while Steam runs")
        t.eq(open(CFG, "rb").read(), ORIG_CFG, "... config.vdf still untouched")
    finally:
        fake.terminate()
        fake.wait(timeout=5)


def test_gates_and_fence():
    for prefix in automation.prefixes():
        key = prefix + "TEST_MARKER"
        res = shaders.apply_default_once(environ=dict(os.environ, **{key: "1"}))
        t.eq((res["applied"], res["reason"]), (False, "gated"), "automation marker %s blocks apply_default_once" % key)
        r = cli("--set", "steam_shader_precaching=off", env={key: "1"})
        t.eq(r.returncode, 1, "automation marker %s blocks --set" % key)
        r2 = cli("--get", "steam_shader_precaching", env={key: "1"})
        t.eq((r2.returncode, r2.stdout.strip()), (0, "true"), "automation marker %s allows --get (read only)" % key)
        r3 = cli("--shader-precaching", "status", env={key: "1"})
        t.eq(r3.returncode, 0, "automation marker %s allows --shader-precaching status" % key)
    res = shaders.apply_default_once(environ=dict(os.environ, NFUA_GAMES_READONLY="1"))
    t.eq((res["applied"], res["reason"]), (False, "gated"), "NFUA_GAMES_READONLY blocks apply_default_once")
    t.eq(cli("--set", "steam_shader_precaching=off", env={"NFUA_GAMES_READONLY": "1"}).returncode, 1,
         "NFUA_GAMES_READONLY blocks --set")
    t.eq(open(CFG, "rb").read(), ORIG_CFG, "gated checks leave config.vdf untouched")
    t.raises(launch.Refused, lambda: shaders._gate_write(os.path.join(os.path.dirname(W), "outside.vdf")),
             "fence blocks writes outside $NFUA_GAMES_FENCE")


def test_incomplete_config_guard():
    alt = os.path.join(W, "steam-incomplete")
    os.makedirs(os.path.join(alt, "steamapps"), exist_ok=True)
    os.makedirs(os.path.join(alt, "config"), exist_ok=True)
    alt_env = dict(os.environ, NFUA_GAMES_STEAM_ROOT=alt)
    res = shaders.apply_default_once(environ=alt_env)
    t.eq((res["applied"], res["reason"]), (False, "no_config"), "missing config.vdf: nothing applied, no stamp")
    alt_cfg = os.path.join(alt, "config", "config.vdf")
    with open(alt_cfg, "w", encoding="utf-8") as f:
        f.write('"InstallConfigStore"\n{\n}\n')
    res = shaders.apply_default_once(environ=alt_env)
    t.eq((res["applied"], res["reason"]), (False, "incomplete_config"), "incomplete config.vdf: nothing applied, no stamp")
    t.ok(not os.path.exists(shaders.stamp_path()), "still no stamp created")


def test_apply_once_and_stamp_guard():
    res = shaders.apply_default_once()
    t.eq((res["applied"], res["changed"]), (True, True), "one-time opt-out applied when Steam is closed")
    t.ok(os.path.isfile(shaders.stamp_path()), "stamp created")
    bak = CFG + ".nfua-games.bak"
    t.ok(os.path.isfile(bak), "one-time backup created before first edit")
    t.eq(open(bak, "rb").read(), ORIG_CFG, "backup holds exact original config.vdf bytes")
    t.eq(oct(os.stat(bak).st_mode & 0o777), "0o600", "backup has 0o600 permissions")
    vals = scm()
    t.eq((vals.get("DisableShaderCache"), vals.get("EnableShaderBackgroundProcessing")), ("1", "0"),
         "ShaderCacheManager keys written to config.vdf")
    compat = vdf.get(vdf.load(CFG), "InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping")
    t.eq(compat["0"]["name"], "GE-Proton10-1", "existing CompatToolMapping preserved")
    t.eq((cli("--get", "steam_shader_precaching").stdout.strip(), shaders.is_enabled()), ("false", False),
         "--get and is_enabled report false after opt-out")

    # User re-enables Shader Pre-Caching in Settings -> must survive future startups/syncs
    r = cli("--set", "steam_shader_precaching=on")
    t.eq((r.returncode, r.stdout.strip()), (0, "true"), "--set steam_shader_precaching=on")
    t.eq(open(bak, "rb").read(), ORIG_CFG, "subsequent edit never overwrites one-time backup")
    vals = scm()
    t.eq((vals.get("DisableShaderCache"), vals.get("EnableShaderBackgroundProcessing")), ("0", "1"),
         "user re-enable sets DisableShaderCache=0, EnableShaderBackgroundProcessing=1")
    r_st = cli("--shader-precaching", "status")
    js = json.loads(r_st.stdout)
    t.eq((js["enabled"], js["stamp_applied"], js["disable_shader_cache"], js["enable_background_processing"]),
         (True, True, "0", "1"), "JSON status reflects user re-enable + stamp")

    res2 = shaders.apply_default_once()
    t.eq((res2["applied"], res2["reason"]), (False, "already_applied"), "stamp prevents re-applying opt-out")
    r_watch = cli("--steam-watch", "--start")
    t.eq(r_watch.returncode, 0, "--steam-watch --start runs cleanly with stamp present")
    vals = scm()
    t.eq((vals.get("DisableShaderCache"), vals.get("EnableShaderBackgroundProcessing")), ("0", "1"),
         "user choice is never overridden after stamp exists")


def test_roundtrip_and_close_steam():
    # Existing unrelated keys inside ShaderCacheManager must survive roundtrips
    raw = open(CFG, "rb").read()
    doc = vdfedit.Doc(raw)
    mgr = doc.find("InstallConfigStore", "Software", "Valve", "Steam", "ShaderCacheManager")
    doc.set_value(mgr, "CustomKey", "42")
    with open(CFG, "wb") as f:
        f.write(doc.result())

    fake = fixtures.fake_steam(P)
    fixtures.clear_calls(P)
    r = cli("--shader-precaching", "off", "--close-steam")
    fake.wait(timeout=5)
    t.eq(r.returncode, 0, "--shader-precaching off --close-steam succeeds")
    t.ok("steam -shutdown" in fixtures.calls(P), "Steam closed cleanly with steam -shutdown")
    vals = scm()
    t.eq((vals.get("DisableShaderCache"), vals.get("EnableShaderBackgroundProcessing"), vals.get("CustomKey")),
         ("1", "0", "42"), "toggled off and unrelated ShaderCacheManager key preserved")

    r = cli("--set", "steam_shader_precaching=true")
    t.eq((r.returncode, r.stdout.strip()), (0, "true"), "--set steam_shader_precaching=true")
    vals = scm()
    t.eq((vals.get("DisableShaderCache"), vals.get("EnableShaderBackgroundProcessing"), vals.get("CustomKey")),
         ("0", "1", "42"), "toggled back on and CustomKey preserved")


def test_user_set_before_default():
    os.remove(shaders.stamp_path())
    r = cli("--set", "steam_shader_precaching=true")
    t.eq(r.returncode, 0, "explicit --set before default runs")
    t.ok(os.path.isfile(shaders.stamp_path()), "explicit user set creates stamp")
    res = shaders.apply_default_once()
    t.eq((res["applied"], res["reason"]), (False, "already_applied"),
         "subsequent apply_default_once never overrides explicit user choice")
    t.eq(scm().get("DisableShaderCache"), "0", "user choice kept")


def test_write_hardening():
    # 1. Mid-write Steam start aborts before os.replace and leaves no temp file
    before_bytes = open(CFG, "rb").read()
    cur_on = shaders.is_enabled()
    t.raises(launch.Refused, lambda: shaders._write_config(CFG, not cur_on, steam_check=lambda: True),
             "mid-write steam_check=True aborts _write_config")
    t.eq(open(CFG, "rb").read(), before_bytes, "config.vdf unchanged after mid-write abort")
    leftover = [n for n in os.listdir(os.path.dirname(CFG)) if n.startswith(".config.vdf.nfua-")]
    t.eq(leftover, [], "no leftover temp files after mid-write abort")

    # 2. Symlink config.vdf is resolved via realpath (symlink preserved, real target + 0600 .bak written)
    sym_dir = os.path.join(P["W"], "sym-steam", "config")
    os.makedirs(sym_dir, exist_ok=True)
    real_cfg = os.path.join(sym_dir, "real-config.vdf")
    with open(real_cfg, "wb") as f:
        f.write(ORIG_CFG)
    os.chmod(real_cfg, 0o644)
    link_cfg = os.path.join(sym_dir, "config.vdf")
    os.symlink(real_cfg, link_cfg)
    changed = shaders._write_config(link_cfg, False)
    t.eq(changed, True, "symlinked config.vdf updated")
    t.ok(os.path.islink(link_cfg), "config.vdf symlink itself preserved (not replaced)")
    t.eq(oct(os.stat(real_cfg).st_mode & 0o777), "0o644", "real target mode preserved")
    sym_bak = real_cfg + ".nfua-games.bak"
    t.ok(os.path.isfile(sym_bak), "one-time backup created next to real target")
    t.eq(open(sym_bak, "rb").read(), ORIG_CFG, "symlink target backup matches original bytes")
    t.eq(oct(os.stat(sym_bak).st_mode & 0o777), "0o600", "symlink target backup has 0o600 permissions")
    t.eq([n for n in os.listdir(sym_dir) if n.startswith(".config.vdf.nfua-")], [], "no leftover temp files in sym_dir")


MINIMAL_PRESEED_VDF = (
    '"InstallConfigStore"\n'
    '{\n'
    '\t"Software"\n'
    '\t{\n'
    '\t\t"Valve"\n'
    '\t\t{\n'
    '\t\t\t"Steam"\n'
    '\t\t\t{\n'
    '\t\t\t\t"ShaderCacheManager"\n'
    '\t\t\t\t{\n'
    '\t\t\t\t\t"DisableShaderCache"\t\t"1"\n'
    '\t\t\t\t\t"EnableShaderBackgroundProcessing"\t\t"0"\n'
    '\t\t\t\t}\n'
    '\t\t\t}\n'
    '\t\t}\n'
    '\t}\n'
    '}\n'
)


def test_preseeded_before_and_after_first_launch():
    pre_home = os.path.join(P["W"], "preseed-home")
    pre_state = os.path.join(P["W"], "preseed-state")
    debian_inst = os.path.join(pre_home, ".steam", "debian-installation")
    pre_cfg = os.path.join(debian_inst, "config", "config.vdf")
    os.makedirs(os.path.dirname(pre_cfg), exist_ok=True)
    with open(pre_cfg, "wb") as f:
        f.write(MINIMAL_PRESEED_VDF.encode("utf-8"))

    pre_env = dict(os.environ, HOME=pre_home, XDG_STATE_HOME=pre_state)
    pre_env.pop("NFUA_GAMES_STEAM_ROOT", None)

    stamp = shaders.stamp_path(pre_env)
    os.makedirs(os.path.dirname(stamp), exist_ok=True)
    with open(stamp, "w", encoding="utf-8") as f:
        json.dump({"format": 1, "applied_at": 1700000000, "source": "preseed"}, f)

    # Before Steam's first launch: ~/.steam/steam and steamapps/ do not exist yet
    t.eq(steam.root(pre_env), None, "pre-seeded tree without steamapps/ is not an initialized library root")
    t.eq(shaders.config_path(pre_env), os.path.realpath(pre_cfg),
         "config_path finds pre-seeded ~/.steam/debian-installation/config/config.vdf before first launch")

    st = shaders.read_config(pre_env)
    t.eq((st["available"], st["enabled"], st["disable_shader_cache"],
          st["enable_background_processing"], st["stamp_applied"]),
         (True, False, "1", "0", True),
         "minimal pre-seeded config.vdf + preseed stamp reads as available=True, enabled=False, stamp_applied=True")
    t.eq(shaders.is_enabled(pre_env), False, "is_enabled returns False on minimal pre-seeded config")

    res = shaders.apply_default_once(pre_env)
    t.eq((res["applied"], res["reason"]), (False, "already_applied"),
         "apply_default_once respects preseed stamp and skips")
    t.eq(open(pre_cfg, "r", encoding="utf-8").read(), MINIMAL_PRESEED_VDF,
         "minimal pre-seeded config.vdf untouched by apply_default_once")
    t.ok(not os.path.exists(pre_cfg + ".nfua-games.bak"), "no backup created when apply_default_once skips")

    # User toggles ON -> cleanly edits minimal pre-seeded VDF to "0" / "1"
    out = shaders.set_enabled(True, environ=pre_env)
    t.eq((out["changed"], out["enabled"], out["disable_shader_cache"],
          out["enable_background_processing"], out["stamp_applied"]),
         (True, True, "0", "1", True),
         "set_enabled(True) cleanly updates minimal pre-seeded config.vdf to 0/1")
    vals = scm(pre_cfg)
    t.eq((vals.get("DisableShaderCache"), vals.get("EnableShaderBackgroundProcessing")), ("0", "1"),
         "minimal VDF on disk holds DisableShaderCache=0 and EnableShaderBackgroundProcessing=1")
    t.eq(open(pre_cfg + ".nfua-games.bak", "r", encoding="utf-8").read(), MINIMAL_PRESEED_VDF,
         "one-time backup preserves original minimal pre-seeded bytes")
    with open(stamp, "r", encoding="utf-8") as f:
        t.eq(json.load(f).get("source"), "preseed", "existing preseed stamp metadata preserved")

    # Subsequent apply_default_once MUST still return already_applied and NEVER revert to OFF
    res2 = shaders.apply_default_once(pre_env)
    t.eq((res2["applied"], res2["reason"]), (False, "already_applied"),
         "subsequent apply_default_once still returns already_applied after user toggle")
    t.eq(shaders.is_enabled(pre_env), True, "user toggle ON is never reverted back to OFF")

    # Roundtrip OFF -> ON on minimal VDF restores exact formatting
    out_off = shaders.set_enabled(False, environ=pre_env)
    t.eq((out_off["changed"], out_off["enabled"]), (True, False), "set_enabled(False) toggles back OFF")
    t.eq(open(pre_cfg, "r", encoding="utf-8").read(), MINIMAL_PRESEED_VDF,
         "toggling back OFF reproduces exact minimal VDF formatting")
    shaders.set_enabled(True, environ=pre_env)

    # After Steam's first launch: steamapps/ exists and ~/.steam/steam -> ~/.steam/debian-installation
    os.makedirs(os.path.join(debian_inst, "steamapps"), exist_ok=True)
    os.symlink(debian_inst, os.path.join(pre_home, ".steam", "steam"))
    t.eq(steam.root(pre_env), os.path.realpath(debian_inst),
         "after first launch steam.root resolves ~/.steam/steam to debian-installation")
    t.eq(shaders.config_path(pre_env), os.path.realpath(pre_cfg),
         "config_path resolves to the same config.vdf after Steam first launch")
    st_after = shaders.read_config(pre_env)
    t.eq((st_after["available"], st_after["enabled"], st_after["disable_shader_cache"],
          st_after["enable_background_processing"], st_after["stamp_applied"]),
         (True, True, "0", "1", True),
         "user-enabled state persists across Steam first launch")
    res3 = shaders.apply_default_once(pre_env)
    t.eq((res3["applied"], res3["reason"]), (False, "already_applied"),
         "apply_default_once after first launch still returns already_applied")


def test_manual_terminal_install_fallback():
    man_home = os.path.join(P["W"], "manual-home")
    man_state = os.path.join(P["W"], "manual-state")
    man_env = dict(os.environ, HOME=man_home, XDG_STATE_HOME=man_state)
    man_env.pop("NFUA_GAMES_STEAM_ROOT", None)

    t.eq(shaders.config_path(man_env), None, "no config.vdf before manual Steam install")
    t.eq(shaders.read_config(man_env)["available"], False, "unavailable before manual Steam install")
    t.eq((shaders.apply_default_once(man_env)["applied"], shaders.apply_default_once(man_env)["reason"]),
         (False, "no_config"), "apply_default_once reports no_config before Steam install")

    debian_inst = os.path.join(man_home, ".steam", "debian-installation")
    os.makedirs(os.path.join(debian_inst, "steamapps"), exist_ok=True)
    os.symlink(debian_inst, os.path.join(man_home, ".steam", "steam"))
    man_cfg = os.path.join(debian_inst, "config", "config.vdf")
    os.makedirs(os.path.dirname(man_cfg), exist_ok=True)
    orig_manual = (
        '"InstallConfigStore"\n'
        '{\n'
        '\t"Software"\n'
        '\t{\n'
        '\t\t"Valve"\n'
        '\t\t{\n'
        '\t\t\t"Steam"\n'
        '\t\t\t{\n'
        '\t\t\t\t"Accounts"\n'
        '\t\t\t\t{\n'
        '\t\t\t\t}\n'
        '\t\t\t}\n'
        '\t\t}\n'
        '\t}\n'
        '}\n'
    )
    with open(man_cfg, "wb") as f:
        f.write(orig_manual.encode("utf-8"))

    st = shaders.read_config(man_env)
    t.eq((st["available"], st["enabled"], st["stamp_applied"]), (True, True, False),
         "fresh unstamped config.vdf without ShaderCacheManager reads as enabled=True, stamp_applied=False")

    res = shaders.apply_default_once(man_env)
    t.eq((res["applied"], res["changed"]), (True, True),
         "fallback apply_default_once disables shader pre-caching on fresh unstamped config.vdf")
    bak = man_cfg + ".nfua-games.bak"
    t.ok(os.path.isfile(bak), "fallback creates .nfua-games.bak")
    t.eq(open(bak, "r", encoding="utf-8").read(), orig_manual, "fallback backup keeps original bytes")
    t.eq(oct(os.stat(bak).st_mode & 0o777), "0o600", "fallback backup has 0o600 permissions")
    t.ok(os.path.isfile(shaders.stamp_path(man_env)), "fallback creates stamp")
    vals = scm(man_cfg)
    t.eq((vals.get("DisableShaderCache"), vals.get("EnableShaderBackgroundProcessing")), ("1", "0"),
         "fallback writes DisableShaderCache=1 and EnableShaderBackgroundProcessing=0")
    t.eq(shaders.is_enabled(man_env), False, "is_enabled is False after fallback apply")
    res2 = shaders.apply_default_once(man_env)
    t.eq((res2["applied"], res2["reason"]), (False, "already_applied"),
         "second apply_default_once returns already_applied")


def test_real_untouched():
    after = real_configs()
    t.eq(after, REAL_BEFORE, "real Steam config.vdf files untouched (%d)" % len(after))


for fn in (test_initial_read, test_steam_running_guard, test_gates_and_fence, test_incomplete_config_guard,
           test_apply_once_and_stamp_guard, test_roundtrip_and_close_steam, test_user_set_before_default,
           test_write_hardening, test_preseeded_before_and_after_first_launch,
           test_manual_terminal_install_fallback, test_real_untouched):
    t.section(fn)
sys.exit(t.finish())
