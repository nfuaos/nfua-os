"""M-201 (Universal cooling tiers 1-3 + verified hwmon probe) and M-190 (per-plan timeouts)."""
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import common as c
from common import clear_calls, cli, up_set, wait

import cooling
import power
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from nfua_common import automation, config

t = c.Checks("cooling-timeouts")
SYS = tempfile.mkdtemp(prefix="nfua-power-sysfs-", dir=c.W)


def write_sys(rel, text, mode=0o644):
    p = os.path.join(SYS, rel.lstrip("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.exists(p):
        os.chmod(p, 0o644)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(p, mode)
    return p


def read_sys(rel):
    with open(os.path.join(SYS, rel.lstrip("/")), "r", encoding="utf-8") as f:
        return f.read().strip()


try:
    os.environ["NFUA_POWER_SYSROOT"] = SYS
    os.environ["FAKE_PPD_PERF"] = "1"
    c.logind("--can-suspend", "yes", "--can-hibernate", "na")

    # ---- M-201 Unit: Tier 2 probe rejects EINVAL / EOPNOTSUPP / PermissionError / silent ignore
    pwm_ro = write_sys("sys/class/hwmon/hwmon0/pwm1_enable", "2\n", mode=0o444)
    write_sys("sys/class/hwmon/hwmon0/name", "ro_fan\n")
    cooling.clear_cache()
    res_ro = cooling.probe_hwmon_pwm(pwm_ro, root=SYS)
    t.eq(res_ro["verified"], False, "Tier 2 read-only pwm1_enable: not verified", res_ro)
    t.ok("PermissionError" in res_ro["reason"], "Tier 2 read-only reports PermissionError", res_ro["reason"])

    pwm_rw = write_sys("sys/class/hwmon/hwmon1/pwm1_enable", "2\n", mode=0o644)
    write_sys("sys/class/hwmon/hwmon1/name", "test_fan\n")

    def raise_einval(_p, _v):
        raise OSError(errno.EINVAL, "Invalid argument")

    def raise_eopnotsupp(_p, _v):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    cooling.clear_cache()
    res_einval = cooling.probe_hwmon_pwm(pwm_rw, reader=lambda _p: "2", writer=raise_einval, root=SYS)
    t.eq(res_einval["verified"], False, "Tier 2 EINVAL rejected (never exposes fake toggle)")
    res_eop = cooling.probe_hwmon_pwm(pwm_rw, reader=lambda _p: "2", writer=raise_eopnotsupp, root=SYS)
    t.eq(res_eop["verified"], False, "Tier 2 EOPNOTSUPP rejected")
    res_ign = cooling.probe_hwmon_pwm(pwm_rw, reader=lambda _p: "2", writer=lambda _p, _v: None, root=SYS)
    t.eq(res_ign["verified"], False, "Tier 2 silent write-ignore rejected on readback mismatch", res_ign["reason"])

    # Real writable temp sysfs probe succeeds and restores original value
    cooling.clear_cache()
    res_ok = cooling.probe_hwmon_pwm(pwm_rw, root=SYS)
    t.eq((res_ok["verified"], res_ok["current"], read_sys("sys/class/hwmon/hwmon1/pwm1_enable")),
         (True, "2", "2"), "Tier 2 writable pwm1_enable verified and restored to 2")

    # ---- Negative caching & OSError best-effort restore in probe_hwmon_pwm()
    hwmon2_dir = os.path.join(SYS, "sys/class/hwmon/hwmon2")
    pwm_neg = write_sys("sys/class/hwmon/hwmon2/pwm1_enable", "2\n", mode=0o644)
    write_sys("sys/class/hwmon/hwmon2/name", "neg_fan\n")
    cooling.clear_cache()
    orig_write_text = cooling._write_text
    neg_writes = []

    def failing_write_text(p, v):
        neg_writes.append((p, v))
        raise OSError(errno.EINVAL, "Invalid argument")

    cooling._write_text = failing_write_text
    try:
        r1 = cooling.probe_hwmon_pwm(pwm_neg, root=SYS)
        r2 = cooling.probe_hwmon_pwm(pwm_neg, root=SYS)
        t.eq((r1["verified"], r2["verified"], len(neg_writes)), (False, False, 1),
             "negative probe result cached: second call does not write hwmon again", (r1, r2, neg_writes))
        r3 = cooling.probe_hwmon_pwm(pwm_neg, root=SYS, force=True)
        t.eq((r3["verified"], len(neg_writes)), (False, 2),
             "force=True bypasses negative cache and re-probes", (r3, neg_writes))
    finally:
        cooling._write_text = orig_write_text
        shutil.rmtree(hwmon2_dir, ignore_errors=True)
        cooling.clear_cache()

    # Custom reader/writer: OSError during readback attempts best-effort restore of original value
    io_writes = []
    read_calls = [0]

    def read_fail_second(_p):
        read_calls[0] += 1
        if read_calls[0] == 1:
            return "2"
        raise OSError(errno.EIO, "Input/output error")

    def rec_writer(p, v):
        io_writes.append((p, v))

    res_io = cooling.probe_hwmon_pwm(pwm_rw, reader=read_fail_second, writer=rec_writer, root=SYS)
    t.eq((res_io["verified"], io_writes), (False, [(pwm_rw, "0"), (pwm_rw, "2")]),
         "OSError on readback triggers best-effort restore write of original value", res_io)
    t.ok("OSError" in res_io["reason"], "readback OSError recorded in reason", res_io["reason"])

    # If initial write itself raises OSError, no restore write is attempted
    err_writes = []

    def err_writer(p, v):
        err_writes.append((p, v))
        raise OSError(errno.EINVAL, "Invalid argument")

    res_werr = cooling.probe_hwmon_pwm(pwm_rw, reader=lambda _p: "2", writer=err_writer, root=SYS)
    t.eq((res_werr["verified"], err_writes), (False, [(pwm_rw, "0")]),
         "OSError on initial write does not attempt restore write", res_werr)

    # Restore write failure inside except OSError is swallowed cleanly
    read_calls2 = [0]

    def read_fail_second2(_p):
        read_calls2[0] += 1
        if read_calls2[0] == 1:
            return "2"
        raise OSError(errno.EIO, "read error")

    restore_err_writes = []

    def write_fail_second(p, v):
        restore_err_writes.append((p, v))
        if len(restore_err_writes) >= 2:
            raise OSError(errno.EIO, "restore error")

    res_rerr = cooling.probe_hwmon_pwm(pwm_rw, reader=read_fail_second2, writer=write_fail_second, root=SYS)
    t.eq((res_rerr["verified"], restore_err_writes), (False, [(pwm_rw, "0"), (pwm_rw, "2")]),
         "OSError during best-effort restore is caught cleanly", res_rerr)

    # ---- Agent gate keeps cooling writes read-only
    for prefix in automation.prefixes():
        marker = prefix + "TEST"
        os.environ[marker] = "1"
        try:
            ok1, msg1 = cooling.set_hwmon_fan_boost(True, root=SYS)
            ok2, msg2 = cooling.set_platform_profile("performance", root=SYS)
            ok3, msg3 = cooling.set_vendor_fan_mode(2, root=SYS)
            t.ok(not ok1 and not ok2 and not ok3, "Agent gate (%s) refuses all sysfs cooling writes" % marker)
            t.eq(read_sys("sys/class/hwmon/hwmon1/pwm1_enable"), "2", "pwm1_enable untouched under " + marker)
        finally:
            os.environ.pop(marker, None)

    # ---- Tier 1 (ACPI platform_profile) + Tier 3 (lg-laptop/fan_mode) + CLI
    write_sys("sys/firmware/acpi/platform_profile_choices", "low-power balanced performance\n")
    write_sys("sys/firmware/acpi/platform_profile", "balanced\n")
    write_sys("sys/devices/platform/lg-laptop/fan_mode", "0\n")

    rc, out, err = cli("--set", "plan=performance")
    t.eq(rc, 0, "--set plan=performance exits 0", err)
    t.eq(read_sys("sys/firmware/acpi/platform_profile"), "performance", "Tier 1 platform_profile synced to performance")
    t.eq(read_sys("sys/devices/platform/lg-laptop/fan_mode"), "2", "Tier 3 lg-laptop fan_mode synced to 2 (High/Performance)")

    rc, out, err = cli("--set", "plan=power-saver")
    t.eq(rc, 0, "--set plan=power-saver exits 0", err)
    t.eq(read_sys("sys/firmware/acpi/platform_profile"), "low-power", "Tier 1 platform_profile synced to low-power")
    t.eq(read_sys("sys/devices/platform/lg-laptop/fan_mode"), "1", "Tier 3 lg-laptop fan_mode synced to 1 (Low/Silent)")

    rc, out, err = cli("--plan", "balanced")
    t.eq(rc, 0, "--plan balanced exits 0", err)
    t.eq(read_sys("sys/firmware/acpi/platform_profile"), "balanced", "Tier 1 platform_profile synced to balanced")
    t.eq(read_sys("sys/devices/platform/lg-laptop/fan_mode"), "0", "Tier 3 lg-laptop fan_mode synced to 0 (Normal)")

    # Explicit vendor fan mode 3 = No Noise
    rc, out, err = cli("--set", "vendor_fan_mode=no-noise")
    t.eq(rc, 0, "--set vendor_fan_mode=no-noise exits 0", err)
    ok_v, msg_v = cooling.set_vendor_fan_mode(3, root=SYS)
    t.eq((ok_v, read_sys("sys/devices/platform/lg-laptop/fan_mode")), (True, "3"), "Tier 3 mode 3 = No Noise")
    t.eq(cooling.vendor_fan_info(SYS)["mode_name"], "No Noise", "Tier 3 readout names No Noise")
    cli("--set", "vendor_fan_mode=auto")

    # Fallback: when Tier 1 choices do NOT include performance, verified Tier 2 engages on performance
    write_sys("sys/firmware/acpi/platform_profile_choices", "low-power balanced\n")
    write_sys("sys/firmware/acpi/platform_profile", "balanced\n")
    cooling.clear_cache()
    cli("--set", "plan=performance")
    t.eq(read_sys("sys/firmware/acpi/platform_profile"), "balanced", "unsupported Tier 1 performance not written")
    t.eq(read_sys("sys/class/hwmon/hwmon1/pwm1_enable"), "0", "verified Tier 2 fallback engages fan boost (0) on performance")
    cli("--set", "plan=balanced")
    t.eq(read_sys("sys/class/hwmon/hwmon1/pwm1_enable"), "2", "verified Tier 2 fallback restores auto (2) on balanced")

    # Restore full Tier 1 choices and verify --status readout
    write_sys("sys/firmware/acpi/platform_profile_choices", "low-power balanced performance\n")
    st = c.status()
    t.eq(st["cooling_profile"], "balanced", "--status exposes cooling_profile")
    t.eq(st["cooling"]["fan_boost"]["available"], True, "--status exposes verified fan_boost")
    t.eq(st["cooling"]["vendor_fan"]["modes"], {str(k): v for k, v in cooling.LG_FAN_MODES.items()},
         "--status exposes Tier 3 4-level map")

    # ---- M-190: Per-plan timeout defaults & upgrade override preservation
    if os.path.exists(power.CFG):
        os.unlink(power.CFG)
    t.eq(power.timeouts_for_plan("performance", {}),
         {"display_off": 0, "sleep_after": 0, "display_off_battery": 30, "sleep_after_battery": 60},
         "M-190 performance defaults: AC 0/0, Battery 30/60")
    t.eq(power.timeouts_for_plan("balanced", {}),
         {"display_off": 10, "sleep_after": 30, "display_off_battery": 5, "sleep_after_battery": 15},
         "M-190 balanced defaults: AC 10/30, Battery 5/15")
    t.eq(power.timeouts_for_plan("power-saver", {}),
         {"display_off": 5, "sleep_after": 15, "display_off_battery": 3, "sleep_after_battery": 10},
         "M-190 power-saver defaults: AC 5/15, Battery 3/10")

    # Legacy config.json with explicit 0/0 is preserved and untouched on upgrade
    legacy_cfg = {"display_off": 0, "sleep_after": 0, "button": "ask"}
    config.atomic_write(power.CFG, legacy_cfg)
    t.eq(power.timeouts_for_plan("balanced"),
         {"display_off": 0, "sleep_after": 0, "display_off_battery": 5, "sleep_after_battery": 15},
         "M-190 preserves explicit legacy 0/0 overrides in config.json")
    t.eq(json.load(open(power.CFG)), legacy_cfg, "M-190 does not overwrite existing config.json on read")
    os.unlink(power.CFG)

    # Daemon + CLI per-plan switching (laptop)
    up = c.upower("--laptop", "--percent", "85")
    d = c.daemon(env={"NFUA_POWER_MINUTE": "0.4"})
    st = c.status()
    t.eq((st["plan"], st["settings"]["display_off"], st["settings"]["sleep_after"],
          st["settings"]["display_off_battery"], st["settings"]["sleep_after_battery"]),
         ("balanced", 10, 30, 5, 15), "daemon starts on balanced with 10/30 AC and 5/15 battery")

    cli("--set", "plan=performance")
    t.ok(wait(lambda: c.status()["settings"]["display_off"] == 0 and c.status()["presentation_mode"] is True, 3),
         "M-190 switching to performance on AC applies 0/0 (presentation mode on)")
    t.eq((c.status()["settings"]["display_off_battery"], c.status()["settings"]["sleep_after_battery"]),
         (30, 60), "performance battery defaults are 30/60")

    up_set("manager", OnBattery=True)
    t.ok(wait(lambda: c.status()["power_source"] == "battery" and c.status()["presentation_mode"] is False, 3),
         "M-190 performance on battery uses 30/60 (presentation mode off)")

    cli("--set", "plan=power-saver")
    t.ok(wait(lambda: c.status()["settings"]["display_off_battery"] == 3 and c.status()["settings"]["sleep_after_battery"] == 10, 3),
         "M-190 power-saver on battery uses 3/10")
    up_set("manager", OnBattery=False)
    t.ok(wait(lambda: c.status()["power_source"] == "plugged in", 3), "back on AC")
    t.eq((c.status()["settings"]["display_off"], c.status()["settings"]["sleep_after"]),
         (5, 15), "M-190 power-saver on AC uses 5/15")

    # Per-plan CLI override does not alter other plans
    rc, out, err = cli("--set", "performance.display_off=12", "performance.sleep_after_battery=45")
    t.eq(rc, 0, "--set performance.<key> succeeds", err)
    t.eq(json.loads(cli("--get", "performance.display_off")[1]), 12, "--get performance.display_off == 12")
    t.eq(power.timeouts_for_plan("balanced")["display_off"], 10, "balanced display_off still 10")

    # ---- UI tests: Cooling controls & per-plan Edit Plan Settings
    import ui
    app = ui.make_app()
    f = ui.follow_theme(app)

    def pump(n=6):
        for _ in range(n):
            app.processEvents()
            time.sleep(0.01)

    def click(w):
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=QPoint(min(5, w.width() - 1), w.height() // 2))
        pump()

    cli("--set", "plan=balanced")
    win = ui.PowerOptions("plans", follow=f)
    win.resize(940, 640)
    win.show()
    QTest.qWaitForWindowExposed(win)
    pump()

    # Verified fan boost toggle is shown and works
    st_ui = win.state()
    t.eq((st_ui["fan_boost_shown"], st_ui["vendor_fan_shown"]), (True, True),
         "UI shows verified Tier 2 fan boost and Tier 3 vendor fan combo")
    win.fan_boost_check.setChecked(True)
    pump()
    t.ok(wait(lambda: read_sys("sys/class/hwmon/hwmon1/pwm1_enable") == "0", 3),
         "UI fan boost checkbox sets verified pwm1_enable=0")
    win.fan_boost_check.setChecked(False)
    pump()
    t.ok(wait(lambda: read_sys("sys/class/hwmon/hwmon1/pwm1_enable") == "2", 3),
         "UI fan boost unchecked restores pwm1_enable=2")

    # Unwritable / unverified pwm1_enable hides fan boost toggle (never shows fake toggle)
    os.chmod(pwm_rw, 0o444)
    cooling.clear_cache()
    win.refresh()
    pump()
    t.eq(win.state()["fan_boost_shown"], False, "UI hides fan boost when hwmon probe fails (PermissionError)")
    os.chmod(pwm_rw, 0o644)

    # Edit Plan Settings for performance shows 12 / 0 AC and 30 / 45 battery, Restore defaults resets to 0/0 & 30/60
    win.edit_plan("performance")
    pump()
    ed_st = win.state()
    t.eq((ed_st["editing_plan"], ed_st["display"], ed_st["sleep"], ed_st["display_battery"], ed_st["sleep_battery"]),
         ("performance", 12, 0, 30, 45), "UI edit performance shows custom 12/0 AC and 30/45 battery")
    win.restore_defaults()
    pump()
    ed_def = win.state()
    t.eq((ed_def["display"], ed_def["sleep"], ed_def["display_battery"], ed_def["sleep_battery"]),
         (0, 0, 30, 60), "UI Restore defaults on performance sets 0/0 AC and 30/60 battery")
    click(win.save_btn)
    t.eq(power.timeouts_for_plan("performance"),
         {"display_off": 0, "sleep_after": 0, "display_off_battery": 30, "sleep_after_battery": 60},
         "UI saved performance defaults cleanly")

    # Edit power-saver and verify balanced stays independent
    win.edit_plan("power-saver")
    pump()
    ed_ps = win.state()
    t.eq((ed_ps["display"], ed_ps["sleep"], ed_ps["display_battery"], ed_ps["sleep_battery"]),
         (5, 15, 3, 10), "UI edit power-saver shows 5/15 AC and 3/10 battery")
    win.display_combo.setCurrentIndex(win.display_combo.findData(2))
    click(win.save_btn)
    t.eq(power.timeouts_for_plan("power-saver")["display_off"], 2, "power-saver display_off saved as 2")
    t.eq(power.timeouts_for_plan("balanced")["display_off"], 10, "balanced display_off untouched at 10")

    # P2: navigating back to plans clears stale editing_plan so sidebar link edits active plan
    win.edit_plan("power-saver")
    pump()
    t.eq(win.state()["editing_plan"], "power-saver", "edit_plan sets editing_plan")
    win.navigate("plans")
    pump()
    win.navigate("edit")
    pump()
    t.eq(win.state()["editing_plan"], "balanced", "navigating to plans clears editing_plan -> edit opens active plan")
    win.navigate("plans")
    pump()

    # P2: explicit user uncheck of fan_boost_check overrides performance Tier 2 fallback cleanly
    write_sys("sys/firmware/acpi/platform_profile_choices", "low-power balanced\n")
    write_sys("sys/firmware/acpi/platform_profile", "balanced\n")
    cli("--set", "fan_boost=auto")
    cooling.clear_cache()
    cli("--set", "plan=performance")
    t.ok(wait(lambda: read_sys("sys/class/hwmon/hwmon1/pwm1_enable") == "0", 3),
         "performance without Tier 1 engages Tier 2 fallback (pwm1_enable=0)")
    win.refresh()
    pump()
    t.eq(win.state()["fan_boost_checked"], True, "fan_boost_check reflects active Tier 2 fallback")
    win.fan_boost_check.setChecked(False)
    pump()
    t.ok(wait(lambda: read_sys("sys/class/hwmon/hwmon1/pwm1_enable") == "2", 3),
         "explicit uncheck restores pwm1_enable=2 even while on performance")
    t.eq(win.state()["fan_boost_checked"], False, "fan_boost_check stays unchecked after refresh")
    cli("--set", "fan_boost=auto", "plan=balanced")

    # P2: platform_profile already at target (e.g. set by ppd as root) skips Tier 2 fallback even if read-only
    pp_ro = write_sys("sys/firmware/acpi/platform_profile_choices", "low-power balanced performance\n")
    write_sys("sys/firmware/acpi/platform_profile", "performance\n", mode=0o444)
    write_sys("sys/class/hwmon/hwmon1/pwm1_enable", "2\n", mode=0o644)
    cooling.clear_cache()
    sync_ro = cooling.sync_for_plan("performance", root=SYS, probe=True)
    t.eq((sync_ro["platform_profile"]["ok"], read_sys("sys/class/hwmon/hwmon1/pwm1_enable")),
         (True, "2"), "Tier 1 already matching target on read-only sysfs avoids Tier 2 fallback")
    os.chmod(os.path.join(SYS, "sys/firmware/acpi/platform_profile"), 0o644)

    # P1: power.set_plan() & daemon.apply_all() probe Tier 2 even with empty _PROBE_CACHE & no NFUA_POWER_SYSROOT env
    write_sys("sys/firmware/acpi/platform_profile_choices", "low-power balanced\n")
    write_sys("sys/firmware/acpi/platform_profile", "balanced\n")
    write_sys("sys/class/hwmon/hwmon1/pwm1_enable", "2\n", mode=0o644)
    cooling.clear_cache()
    saved_sysroot_env = os.environ.pop(cooling.SYSROOT_ENV, None)
    orig_sysroot = cooling.sysroot
    cooling.sysroot = lambda root=None: SYS if root is None else root
    try:
        ok_p, _ = power.set_plan("performance")
        t.ok(ok_p and read_sys("sys/class/hwmon/hwmon1/pwm1_enable") == "0",
             "P1: power.set_plan() probes & engages Tier 2 with empty _PROBE_CACHE and no SYSROOT env")
        ok_b, _ = power.set_plan("balanced")
        t.ok(ok_b and read_sys("sys/class/hwmon/hwmon1/pwm1_enable") == "2",
             "P1: power.set_plan('balanced') restores Tier 2 auto mode")
        # Also verify daemon.Handler.apply_all() directly with empty _PROBE_CACHE & no SYSROOT env
        import daemon as dmod
        cooling.clear_cache()
        fake_h = dmod.Handler()
        fake_h._last_cooling_key = None
        fake_h.live = True
        fake_h.xset_applied = ("off",)
        fake_h.set_presentation = lambda _on: None
        orig_active = power.active_plan
        power.active_plan = lambda: "performance"
        try:
            fake_h.apply_all()
        finally:
            power.active_plan = orig_active
        t.eq(read_sys("sys/class/hwmon/hwmon1/pwm1_enable"), "0",
             "P1: daemon.Handler.apply_all() probes & engages Tier 2 with empty _PROBE_CACHE and no SYSROOT env")
    finally:
        cooling.sysroot = orig_sysroot
        if saved_sysroot_env is not None:
            os.environ[cooling.SYSROOT_ENV] = saved_sysroot_env

    win.close()
finally:
    c.stop_all()
    shutil.rmtree(SYS, ignore_errors=True)

# Clean-env import order regression (dev checkout without PYTHONPATH / NFUA_COMMON)
clean_env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "NFUA_COMMON")}
repo_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
r_keys = subprocess.run([sys.executable, os.path.join(repo_dir, "run.py"), "--keys"],
                        env=clean_env, capture_output=True, text=True)
t.ok(r_keys.returncode == 0, f"run.py --keys succeeds without PYTHONPATH/NFUA_COMMON (rc={r_keys.returncode}, err={r_keys.stderr!r})")
r_daemon = subprocess.run(
    [sys.executable, "-c", f"import sys; sys.path.insert(0, {repo_dir!r}); import cooling, daemon, power; assert isinstance(power.HERE, str); power.packaged()"],
    env=clean_env, capture_output=True, text=True,
)
t.ok(r_daemon.returncode == 0, f"cooling+daemon+power.packaged import cleanly without PYTHONPATH/NFUA_COMMON (rc={r_daemon.returncode}, err={r_daemon.stderr!r})")

t.finish()
