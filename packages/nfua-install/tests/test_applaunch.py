"""Detached app launching (applaunch.spawn_detached, launch_app, notify_steam_bootstrap, and alternatives.open_url):
verifies PPID detachment, zero zombie child processes, systemd-run --user stand-in path, and double-fork fallback.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402
from nfua_install import alternatives as alt       # noqa: E402
from nfua_install import applaunch                 # noqa: E402

t = Checks("applaunch")
W = tempfile.mkdtemp(prefix="nfua-install-applaunch-")
fx = fixture.build(W)
fx.apply_env()


def wait_file(path, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return True
        time.sleep(0.02)
    return os.path.isfile(path) and os.path.getsize(path) > 0


def wait_cond(fn, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.02)
    return bool(fn())


def child_zombies(mypid):
    out = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % entry, encoding="utf-8", errors="replace") as f:
                s = f.read()
            rp = s.rfind(")")
            if rp < 0:
                continue
            fields = s[rp + 2:].split()
            if int(fields[1]) == mypid and fields[0] == "Z":
                out.append(int(entry))
        except (OSError, ValueError, IndexError):
            continue
    return out


try:
    bin_dir = os.path.join(W, "bin")
    os.makedirs(bin_dir, exist_ok=True)
    probe = os.path.join(bin_dir, "probe-app")
    with open(probe, "w", encoding="utf-8") as f:
        f.write(
            "#!/bin/sh\n"
            "out=\"$1\"\n"
            "shift\n"
            "printf '%s %s %s\\n' \"$$\" \"$PPID\" \"$*\" > \"$out\"\n"
            "sleep 0.15\n"
        )
    os.chmod(probe, 0o755)

    # 1. Default test harness environment must NEVER enable real systemd-run
    t.eq(applaunch._can_use_systemd_run(), False,
         "default test harness refuses real systemd-run")
    t.eq(applaunch._can_use_systemd_run({"PATH": "/usr/bin:/bin", "NFUA_INSTALL_TEST_SYSTEMD_RUN": "1"}), False,
         "test opt-in still refuses system /usr/bin/systemd-run")

    # 2. Double-fork fallback: runs cleanly, detaches PPID, preserves shell metacharacters literally, zero zombies
    out1 = os.path.join(W, "out1.txt")
    env_df = fx.env(NFUA_INSTALL_NO_SYSTEMD_RUN="1")
    t.ok(applaunch.spawn_detached([probe, out1, "argA", "argB"], env=env_df),
         "spawn_detached succeeds via double-fork fallback")
    t.ok(wait_file(out1), "detached target wrote probe output")
    parts1 = open(out1, encoding="utf-8").read().strip().split(" ", 2)
    t.ok(len(parts1) == 3 and int(parts1[1]) != os.getpid() and parts1[2] == "argA argB",
         "detached target has PPID != os.getpid() and received argv", parts1)

    meta_probe = os.path.join(bin_dir, "meta-probe")
    meta_out = os.path.join(W, "meta-args.txt")
    meta_pwn = os.path.join(W, "pwned")
    with open(meta_probe, "w", encoding="utf-8") as f:
        f.write(
            "#!" + sys.executable + "\n"
            "import json, sys\n"
            "with open(sys.argv[1], 'w', encoding='utf-8') as out:\n"
            "    json.dump(sys.argv[2:], out)\n"
        )
    os.chmod(meta_probe, 0o755)
    meta_args = ["$(touch %s)" % meta_pwn, "; true", "two words", "'single'", '"double"', "$HOME"]
    t.ok(applaunch.spawn_detached([meta_probe, meta_out] + meta_args, env=env_df),
         "spawn_detached passes shell metacharacters without shell evaluation")
    t.ok(wait_file(meta_out), "meta_probe wrote exact argv")
    t.eq(json.loads(open(meta_out, encoding="utf-8").read()), meta_args,
         "shell metacharacters preserved verbatim as literal arguments")
    t.ok(not os.path.exists(meta_pwn), "shell metacharacters never executed")
    time.sleep(0.25)
    t.eq(child_zombies(os.getpid()), [], "zero zombie child processes after double-fork exit")

    # 3. Fake systemd-run stand-in under NFUA_INSTALL_TEST_SYSTEMD_RUN=1 (with --setenv + timeout fallback)
    sd_dir = os.path.join(W, "sd-bin")
    os.makedirs(sd_dir, exist_ok=True)
    sd_log = os.path.join(W, "sd-calls.jsonl")
    sd_fail_flag = os.path.join(W, "sd-fail")
    sd_sleep_flag = os.path.join(W, "sd-sleep")
    sd_bin = os.path.join(sd_dir, "systemd-run")
    with open(sd_bin, "w", encoding="utf-8") as f:
        f.write(
            "#!" + sys.executable + "\n"
            "import json, os, subprocess, sys, time\n"
            "log = os.environ['SD_CALLS_LOG']\n"
            "with open(log, 'a', encoding='utf-8') as lf:\n"
            "    lf.write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "if os.path.exists(os.environ['SD_SLEEP_FLAG']):\n"
            "    time.sleep(6.0)\n"
            "    sys.exit(0)\n"
            "if os.path.exists(os.environ['SD_FAIL_FLAG']):\n"
            "    sys.exit(1)\n"
            "idx = sys.argv.index('--')\n"
            "cmd = sys.argv[idx + 1:]\n"
            "subprocess.run(['/bin/sh', '-c', '\"$@\" </dev/null >/dev/null 2>&1 &', '_'] + cmd,\n"
            "               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\n"
            "               start_new_session=True, check=False)\n"
        )
    os.chmod(sd_bin, 0o755)

    env_sd = fx.env(
        PATH=sd_dir + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
        NFUA_INSTALL_TEST_SYSTEMD_RUN="1",
        SD_CALLS_LOG=sd_log,
        SD_FAIL_FLAG=sd_fail_flag,
        SD_SLEEP_FLAG=sd_sleep_flag,
        NFUA_TEST_CUSTOM_OVERRIDE="override1",
    )
    t.eq(applaunch._can_use_systemd_run(env_sd), True,
         "fake systemd-run enabled when NFUA_INSTALL_TEST_SYSTEMD_RUN=1")

    out2 = os.path.join(W, "out2.txt")
    t.ok(applaunch.spawn_detached([probe, out2, "sd-arg"], env=env_sd),
         "spawn_detached succeeds via fake systemd-run")
    t.ok(wait_file(out2), "fake systemd-run launched target")
    sd_calls = [json.loads(l) for l in open(sd_log, encoding="utf-8") if l.strip()]
    last_sd = sd_calls[-1]
    sep_i = last_sd.index("--")
    t.eq(last_sd[:3], ["--user", "--quiet", "--collect"], "systemd-run starts with --user --quiet --collect")
    t.ok("--setenv=NFUA_TEST_CUSTOM_OVERRIDE=override1" in last_sd[3:sep_i],
         "systemd-run forwards custom differing env via --setenv", last_sd)
    t.ok("--setenv=HOME=" + fx.home not in last_sd[3:sep_i],
         "systemd-run does not redundantly emit unchanged os.environ keys", last_sd)
    t.eq(last_sd[sep_i + 1:], [probe, out2, "sd-arg"], "systemd-run passes exact argv after --")
    parts2 = open(out2, encoding="utf-8").read().strip().split(" ", 2)
    t.ok(len(parts2) == 3 and int(parts2[1]) != os.getpid() and parts2[2] == "sd-arg",
         "systemd-run target detached from caller", parts2)
    time.sleep(0.25)
    t.eq(child_zombies(os.getpid()), [], "zero zombie child processes after systemd-run target exit")

    # 4. When systemd-run fails (exit 1) or times out (TimeoutExpired), spawn_detached falls back cleanly
    with open(sd_fail_flag, "w", encoding="utf-8") as f:
        f.write("1")
    out3 = os.path.join(W, "out3.txt")
    t.ok(applaunch.spawn_detached([probe, out3, "fallback-arg"], env=env_sd),
         "spawn_detached falls back to double-fork when systemd-run fails")
    t.ok(wait_file(out3), "double-fork fallback ran target after systemd-run failure")
    parts3 = open(out3, encoding="utf-8").read().strip().split(" ", 2)
    t.ok(len(parts3) == 3 and int(parts3[1]) != os.getpid() and parts3[2] == "fallback-arg",
         "fallback target detached cleanly", parts3)
    os.unlink(sd_fail_flag)

    with open(sd_sleep_flag, "w", encoding="utf-8") as f:
        f.write("1")
    out3t = os.path.join(W, "out3t.txt")
    t.ok(applaunch.spawn_detached([probe, out3t, "timeout-fallback"], env=env_sd),
         "spawn_detached falls back to double-fork on systemd-run TimeoutExpired")
    t.ok(wait_file(out3t), "double-fork fallback ran target after systemd-run timeout")
    parts3t = open(out3t, encoding="utf-8").read().strip().split(" ", 2)
    t.ok(len(parts3t) == 3 and int(parts3t[1]) != os.getpid() and parts3t[2] == "timeout-fallback",
         "timeout fallback target detached cleanly", parts3t)
    os.unlink(sd_sleep_flag)
    time.sleep(0.25)
    t.eq(child_zombies(os.getpid()), [], "zero zombies after fallback exits")

    # 5. launch_app detaches target and handles missing executable + notify_steam_bootstrap
    out4 = os.path.join(W, "out4.txt")
    res_ok = applaunch.launch_app({"pkg": "probe", "exec": [probe, out4, "launched"], "title": "Probe"}, home=fx.home)
    t.eq(res_ok, {"launched": True, "steam_bootstrap": False}, "launch_app returns launched=True")
    t.ok(wait_file(out4), "launch_app ran detached target")
    parts4 = open(out4, encoding="utf-8").read().strip().split(" ", 2)
    t.ok(int(parts4[1]) != os.getpid() and parts4[2] == "launched", "launch_app target detached", parts4)
    res_missing = applaunch.launch_app({"pkg": "missing", "exec": ["/nonexistent/missing-app"], "title": "Missing"})
    t.eq(res_missing, {"launched": False, "steam_bootstrap": False}, "launch_app fails cleanly on missing binary")

    nc0 = len(fx.calls("notify-send"))
    t.eq(applaunch.notify_steam_bootstrap(), True, "notify_steam_bootstrap uses stand-in notify-send")
    t.ok(wait_cond(lambda: len(fx.calls("notify-send")) == nc0 + 1), "notify-send call recorded")
    last_nc = fx.calls("notify-send")[-1]
    t.ok("--app-name=App Installer" in last_nc["args"] and "--icon=nfua-install" in last_nc["args"],
         "notify_steam_bootstrap passes expected flags", last_nc["args"])

    # Missing notify-send on PATH returns False cleanly
    old_path = os.environ["PATH"]
    os.environ["PATH"] = bin_dir
    try:
        t.eq(applaunch.notify_steam_bootstrap(), False, "notify_steam_bootstrap returns False when notify-send missing")
    finally:
        os.environ["PATH"] = old_path

    # 6. alternatives.open_url uses spawn_detached, preserves ValueError and missing xdg-open error
    xo0 = len(fx.calls("xdg-open"))
    u = alt.open_url(alt.item("webedit"))
    t.eq(u, "https://web.example.invalid/", "open_url returns URL")
    t.ok(wait_cond(lambda: len(fx.calls("xdg-open")) == xo0 + 1), "open_url recorded stand-in xdg-open call")
    t.raises(ValueError, lambda: alt.open_url({"kind": "web", "url": "http://insecure.example/"}),
             "open_url still rejects non-https URLs")
    os.environ["PATH"] = bin_dir
    try:
        t.raises(FileNotFoundError, lambda: alt.open_url(alt.item("webedit")),
                 "open_url raises FileNotFoundError when xdg-open missing")
    finally:
        os.environ["PATH"] = old_path

    time.sleep(0.25)
    t.eq(child_zombies(os.getpid()), [], "zero zombies at end of applaunch suite")

    # 7. Item 15A: preseed_steam_shader_cache
    from nfua_common import automation as _auto
    h1 = os.path.join(W, "steam-fresh-home")
    os.makedirs(h1, exist_ok=True)
    r1 = applaunch.preseed_steam_shader_cache(home=h1, is_flatpak=False, environ={"HOME": h1})
    exp_cfg1 = os.path.join(h1, ".steam", "debian-installation", "config", "config.vdf")
    exp_stamp1 = os.path.join(h1, ".local", "state", "nfua", "games", "steam-shader-default-applied")
    t.eq(r1, {"preseeded": True, "config_path": exp_cfg1, "stamp_path": exp_stamp1},
         "15A: fresh home preseeds debian-installation config.vdf and stamp")
    vdf1 = open(exp_cfg1, encoding="utf-8").read()
    t.ok('"DisableShaderCache"\t\t"1"' in vdf1 and '"EnableShaderBackgroundProcessing"\t\t"0"' in vdf1,
         "15A: VDF disables shader cache and background processing", vdf1)
    t.eq(os.stat(exp_cfg1).st_mode & 0o777, 0o600, "15A: config.vdf mode is 0600")
    t.ok(not os.path.exists(os.path.join(h1, ".steam", "steam"))
         and not os.path.exists(os.path.join(h1, ".steam", "root")),
         "15A: never creates ~/.steam/steam or ~/.steam/root directories")
    stamp_json = json.loads(open(exp_stamp1, encoding="utf-8").read())
    t.eq((stamp_json["format"], stamp_json["source"], stamp_json["disable_shader_cache"],
          stamp_json["enable_background_processing"]),
         (1, "preseed", "1", "0"), "15A: stamp JSON fields match", stamp_json)

    # Already applied -> untouched
    r1_again = applaunch.preseed_steam_shader_cache(home=h1, is_flatpak=False, environ={"HOME": h1})
    t.eq(r1_again, {"preseeded": False, "reason": "already_applied"}, "15A: existing stamp skips preseed")

    # Flatpak Steam -> targets Flatpak path
    h2 = os.path.join(W, "steam-flatpak-home")
    os.makedirs(h2, exist_ok=True)
    r2 = applaunch.preseed_steam_shader_cache(home=h2, is_flatpak=True, environ={"HOME": h2})
    exp_cfg2 = os.path.join(h2, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam",
                            "config", "config.vdf")
    t.ok(r2.get("preseeded") and r2.get("config_path") == exp_cfg2 and os.path.isfile(exp_cfg2),
         "15A: flatpak Steam preseeds flatpak Steam config.vdf", r2)

    # Existing config.vdf in any candidate -> untouched
    h3 = os.path.join(W, "steam-existing-home")
    existing_cfg = os.path.join(h3, ".local", "share", "Steam", "config", "config.vdf")
    os.makedirs(os.path.dirname(existing_cfg), exist_ok=True)
    with open(existing_cfg, "w", encoding="utf-8") as f:
        f.write('"InstallConfigStore"\n{\n\t"UserKept"\t\t"1"\n}\n')
    r3 = applaunch.preseed_steam_shader_cache(home=h3, is_flatpak=False, environ={"HOME": h3})
    t.eq(r3, {"preseeded": False, "reason": "config_exists"}, "15A: existing config.vdf untouched")
    t.ok('"UserKept"' in open(existing_cfg, encoding="utf-8").read(), "15A: existing config.vdf content preserved")

    # Existing config.vdf in real ~/.steam/steam directory -> untouched
    h3b = os.path.join(W, "steam-realdir-home")
    realdir_cfg = os.path.join(h3b, ".steam", "steam", "config", "config.vdf")
    os.makedirs(os.path.dirname(realdir_cfg), exist_ok=True)
    with open(realdir_cfg, "w", encoding="utf-8") as f:
        f.write('"InstallConfigStore"\n{\n\t"RealDir"\t\t"1"\n}\n')
    r3b = applaunch.preseed_steam_shader_cache(home=h3b, is_flatpak=False, environ={"HOME": h3b})
    t.eq(r3b, {"preseeded": False, "reason": "config_exists"},
         "15A: existing ~/.steam/steam real-dir config.vdf skips preseed")
    t.ok(not os.path.exists(os.path.join(h3b, ".steam", "debian-installation", "config", "config.vdf")),
         "15A: debian-installation not preseeded when ~/.steam/steam already has config.vdf")

    # Hostile symlink escaping home -> refused
    h4 = os.path.join(W, "steam-symlink-home")
    outside = os.path.join(W, "outside-dir")
    os.makedirs(os.path.join(h4, ".steam"), exist_ok=True)
    os.makedirs(outside, exist_ok=True)
    os.symlink(outside, os.path.join(h4, ".steam", "debian-installation"))
    r4 = applaunch.preseed_steam_shader_cache(home=h4, is_flatpak=False, environ={"HOME": h4})
    t.eq(r4, {"preseeded": False, "reason": "unsafe_path"}, "15A: symlink escaping home refused")
    t.ok(not os.path.exists(os.path.join(outside, "config")), "15A: nothing created outside home")

    # Automation marker with home=None -> gated; test marker with non-/tmp HOME and home=None -> gated
    marker_key = _auto.prefixes()[0] + "TEST_SESSION"
    r5 = applaunch.preseed_steam_shader_cache(home=None, is_flatpak=False,
                                              environ={marker_key: "1", "HOME": h1})
    t.eq(r5, {"preseeded": False, "reason": "gated"}, "15A: gated in automation session when home=None")
    r5b = applaunch.preseed_steam_shader_cache(home=None, is_flatpak=False,
                                               environ={"NFUA_HARNESS": "1", "HOME": "/var/tmp/non-temp-home"})
    t.eq(r5b, {"preseeded": False, "reason": "gated"},
         "15A: gated in test harness when home=None and HOME is outside /tmp")

    # launch_app wires preseed for is_steam=True (deb and Flatpak), skips preseed when binary missing
    h5 = os.path.join(W, "steam-launch-home")
    os.makedirs(h5, exist_ok=True)
    res_bad_steam = applaunch.launch_app({"pkg": "steam-installer", "exec": ["/nonexistent/steam"],
                                          "title": "Steam", "is_steam": True}, home=h5)
    t.eq(res_bad_steam["launched"], False, "15A: missing steam binary does not launch")
    t.ok(not os.path.exists(os.path.join(h5, ".steam", "debian-installation", "config", "config.vdf")),
         "15A: failed executable check does not preseed")
    out_st = os.path.join(W, "out-steam.txt")
    res_ok_steam = applaunch.launch_app({"pkg": "steam-installer", "exec": [probe, out_st],
                                         "title": "Steam", "is_steam": True}, home=h5)
    t.eq(res_ok_steam, {"launched": True, "steam_bootstrap": True}, "15A: steam launch returns bootstrap=True")
    t.ok(os.path.isfile(os.path.join(h5, ".steam", "debian-installation", "config", "config.vdf")),
         "15A: launch_app preseeded Steam config.vdf before launch")
    t.ok(wait_file(out_st), "15A: steam probe launched cleanly")

    h6 = os.path.join(W, "steam-flatpak-launch-home")
    os.makedirs(h6, exist_ok=True)
    out_fp = os.path.join(W, "out-steam-fp.txt")
    res_fp_steam = applaunch.launch_app(
        {"pkg": None, "flatpak_id": "com.valvesoftware.Steam", "exec": [probe, out_fp],
         "title": "Steam", "is_steam": True},
        home=h6,
    )
    t.eq(res_fp_steam, {"launched": True, "steam_bootstrap": True}, "15A: flatpak steam launch returns launched=True")
    t.ok(os.path.isfile(os.path.join(h6, ".var", "app", "com.valvesoftware.Steam",
                                     ".local", "share", "Steam", "config", "config.vdf")),
         "15A: launch_app with flatpak_id preseeds flatpak Steam config.vdf")
    t.ok(not os.path.exists(os.path.join(h6, ".steam", "debian-installation", "config", "config.vdf")),
         "15A: launch_app with flatpak_id does not preseed debian-installation")
    t.ok(wait_file(out_fp), "15A: flatpak steam probe launched cleanly")
    time.sleep(0.25)
    t.eq(child_zombies(os.getpid()), [], "zero zombies after steam launch test")
finally:
    fixture.remove(W)
sys.exit(t.finish())
