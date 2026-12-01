#!/usr/bin/env python3
"""Unit + offscreen UI tests for System Properties Remote tab (Sunshine + Moonlight + SSH/xrdp),
App Installer launch args, clean stripped env, Fable X-4 test_env gating, and agent-session safety."""

import json
import os
import pwd
import shutil
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("DISPLAY", None)

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]

import wire  # noqa: E402,F401
from nfua_common import paths, scale, testing  # noqa: E402
testing.require_harness()
scale.qt_scaling_off("nfua-sysprop")

from PyQt6 import sip  # noqa: E402
from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from nfua_common.testing import qt_exit  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

import app as appmod  # noqa: E402
import fixture  # noqa: E402
import props  # noqa: E402
import sysbus  # noqa: E402
import sysinfo  # noqa: E402

t = Checks("remote")
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
work = tempfile.mkdtemp(prefix="nfua-sp-remote-", dir=os.environ.get("W") or None)
home = os.path.join(work, "home")
os.makedirs(home, exist_ok=True)
tools_state = os.path.join(work, "tools-state")
os.makedirs(tools_state, exist_ok=True)

saved_env = dict(os.environ)
os.environ["HOME"] = home
os.environ["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
os.environ["XDG_DATA_HOME"] = os.path.join(home, ".local", "share")
os.environ["XDG_STATE_HOME"] = os.path.join(home, ".local", "state")
os.environ["NFUA_SP_TOOLS_STATE"] = tools_state
os.environ["NFUA_SYSPROP_TOOLS_DIR"] = os.path.join(HERE, "bin")

before = fixture.host_checks()
fx = fixture.start(os.path.join(work, "sp"))
os.environ.update(fx.env)


def spin(ms=40):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


def tool_calls(tool=None):
    try:
        with open(os.path.join(tools_state, "calls.jsonl")) as f:
            rows = [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []
    return [r for r in rows if tool is None or r["tool"] == tool]


def test_fable_x4():
    t.ok(paths.allow_test_switches(), "Fable X-4: test switches allowed inside harness")
    t.eq(sysbus.stand_in(), fx.address, "Fable X-4: sysbus.stand_in() returns test bus in harness")
    t.eq(sysbus.real_path("/etc/hostname"), os.path.join(fx.root, "etc/hostname"),
         "Fable X-4: real_path uses NFUA_SYSPROP_ROOT in harness")
    t.ok(sysinfo.tool("nfua-install") == os.path.join(HERE, "bin", "nfua-install"),
         "Fable X-4: sysinfo.tool() uses NFUA_SYSPROP_TOOLS_DIR in harness")
    t.ok(not paths.allow_test_switches(entry="/usr/bin/nfua-sysprop"),
         "Fable X-4: packaged /usr/ entry refuses test switches")
    t.eq(paths.test_env("NFUA_SYSPROP_BUS_ADDRESS", entry="/usr/bin/nfua-sysprop"), "",
         "Fable X-4: test_env returns empty for packaged /usr/ entry")
    saved_markers = {m: os.environ.pop(m) for m in paths.MARKERS if m in os.environ}
    try:
        t.ok(not paths.allow_test_switches(entry=os.path.join(ROOT, "run.py")),
             "Fable X-4: non-harness env refuses test switches")
        t.eq(paths.test_env("NFUA_SYSPROP_BUS_ADDRESS", entry=os.path.join(ROOT, "run.py")), "",
             "Fable X-4: test_env returns empty without harness markers")
    finally:
        os.environ.update(saved_markers)


def test_detection_unit():
    # 1. All missing by default
    st = sysinfo.remote()
    t.eq(st["sunshine"]["installed"], False, "unit: Sunshine missing by default")
    t.eq(st["moonlight"]["installed"], False, "unit: Moonlight missing by default")
    t.eq(st["ssh"]["state"], "not_installed", "unit: SSH missing by default")
    t.eq(st["xrdp"]["state"], "not_installed", "unit: xrdp missing by default")

    # 2. Flatpak Sunshine + Moonlight + desktop autostart
    fp_file = os.path.join(tools_state, "flatpak-apps.txt")
    with open(fp_file, "w") as f:
        f.write(sysinfo.SUNSHINE_FLATPAK + "\n" + sysinfo.MOONLIGHT_FLATPAK + "\n")
    try:
        st = sysinfo.remote()
        t.ok(st["sunshine"]["installed"] and st["sunshine"]["source"] == "flatpak",
             "unit: Flatpak Sunshine detected", st["sunshine"])
        t.eq(st["sunshine"]["autostart_mode"], "desktop", "unit: Flatpak Sunshine uses desktop autostart")
        t.ok(st["moonlight"]["installed"] and st["moonlight"]["source"] == "flatpak",
             "unit: Flatpak Moonlight detected", st["moonlight"])
        t.eq(st["moonlight"]["launch_argv"][-2:], ["run", sysinfo.MOONLIGHT_FLATPAK],
             "unit: Moonlight flatpak launch argv")
        sysinfo.set_sunshine_autostart_desktop(True, "flatpak run " + sysinfo.SUNSHINE_FLATPAK)
        st = sysinfo.remote()
        t.ok(st["sunshine"]["autostart"] is True, "unit: desktop autostart detected when file exists")
        sysinfo.set_sunshine_autostart_desktop(False, "")
        st = sysinfo.remote()
        t.ok(st["sunshine"]["autostart"] is False, "unit: desktop autostart removed")
    finally:
        if os.path.exists(fp_file):
            os.unlink(fp_file)

    # 3. Native binaries in tools dir
    nat_tools = os.path.join(work, "native-tools")
    os.makedirs(nat_tools, exist_ok=True)
    for b in ("sunshine", "moonlight"):
        p = os.path.join(nat_tools, b)
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(p, 0o755)
    old_tools = os.environ["NFUA_SYSPROP_TOOLS_DIR"]
    os.environ["NFUA_SYSPROP_TOOLS_DIR"] = nat_tools
    try:
        st = sysinfo.remote()
        t.ok(st["sunshine"]["installed"] and st["sunshine"]["source"] == "native",
             "unit: native sunshine binary detected", st["sunshine"])
        t.ok(st["moonlight"]["installed"] and st["moonlight"]["source"] == "native",
             "unit: native moonlight binary detected", st["moonlight"])
        t.eq(st["moonlight"]["launch_argv"], [os.path.join(nat_tools, "moonlight")],
             "unit: native moonlight launch argv")
    finally:
        os.environ["NFUA_SYSPROP_TOOLS_DIR"] = old_tools

    # 4. Systemd units: sunshine.service, ssh.socket, xrdp.service
    units_path = os.path.join(fx.work, "units.json")
    orig = open(units_path).read()
    try:
        u = json.loads(orig)
        u["user"]["sunshine.service"] = {
            "Description": "Sunshine", "LoadState": "loaded",
            "ActiveState": "active", "SubState": "running", "UnitFileState": "enabled",
        }
        u["system"]["ssh.socket"] = {
            "Description": "OpenBSD Secure Shell server socket", "LoadState": "loaded",
            "ActiveState": "active", "SubState": "listening", "UnitFileState": "enabled",
        }
        u["system"]["xrdp.service"] = {
            "Description": "xrdp daemon", "LoadState": "loaded",
            "ActiveState": "inactive", "SubState": "dead", "UnitFileState": "disabled",
        }
        with open(units_path, "w") as f:
            json.dump(u, f, indent=1)
        st = sysinfo.remote()
        t.ok(st["sunshine"]["installed"] and st["sunshine"]["running"] and st["sunshine"]["autostart"],
             "unit: systemd sunshine.service running + enabled", st["sunshine"])
        t.eq(st["sunshine"]["autostart_mode"], "systemd", "unit: systemd autostart mode")
        t.eq(st["ssh"]["state"], "listening", "unit: ssh.socket listening state")
        t.eq(st["xrdp"]["state"], "stopped", "unit: xrdp.service stopped state")
    finally:
        with open(units_path, "w") as f:
            f.write(orig)


def test_offscreen_ui_and_gate():
    qa, A = appmod.build(scale_factor=1.0)
    P = A.open_props("remote")
    t.ok(until(lambda: P.remote_st is not None), "offscreen UI: Remote tab loaded")

    # Install buttons launch nfua-install with exact entry IDs and stripped env
    os.environ["CLAUDE_LEAK_TEST"] = "secret"
    try:
        n0 = len(tool_calls("nfua-install"))
        P.sunshine_install_btn.click()
        t.ok(until(lambda: len(tool_calls("nfua-install")) >= n0 + 1), "offscreen UI: Install Sunshine launches nfua-install")
        c1 = tool_calls("nfua-install")[-1]
        t.eq(c1["argv"], ["--page", "browse", "--entry", "sunshine"], "offscreen UI: Sunshine entry ID")
        t.ok(not c1["env_has_agent"] and not c1["env_has_sysprop"], "offscreen UI: agent & test env stripped", c1)

        P.moonlight_btn.click()
        t.ok(until(lambda: len(tool_calls("nfua-install")) >= n0 + 2), "offscreen UI: Install Moonlight launches nfua-install")
        c2 = tool_calls("nfua-install")[-1]
        t.eq(c2["argv"], ["--page", "browse", "--entry", "moonlight"], "offscreen UI: Moonlight entry ID")
        t.ok(not c2["env_has_agent"] and not c2["env_has_sysprop"], "offscreen UI: Moonlight launch env stripped", c2)
    finally:
        os.environ.pop("CLAUDE_LEAK_TEST", None)

    # Installed state + service toggle + autostart
    fp_file = os.path.join(tools_state, "flatpak-apps.txt")
    units_path = os.path.join(fx.work, "units.json")
    orig = open(units_path).read()
    with open(fp_file, "w") as f:
        f.write(sysinfo.SUNSHINE_FLATPAK + "\n" + sysinfo.MOONLIGHT_FLATPAK + "\n")
    u = json.loads(orig)
    u["user"]["sunshine.service"] = {
        "Description": "Sunshine", "LoadState": "loaded",
        "ActiveState": "inactive", "SubState": "dead", "UnitFileState": "disabled",
    }
    with open(units_path, "w") as f:
        json.dump(u, f, indent=1)
    P.refresh_remote()
    t.ok(until(lambda: P.sunshine_installed_box.isVisible()), "offscreen UI: installed controls shown")
    P.sunshine_toggle.click()
    t.ok(until(lambda: "Running" in P.sunshine_status.text()), "offscreen UI: Start Sunshine -> Running")
    P.sunshine_toggle.click()
    t.ok(until(lambda: "Stopped" in P.sunshine_status.text()), "offscreen UI: Stop Sunshine -> Stopped")

    # Agent-session safety: with stand-in bus popped and CLAUDE_TEST_GATE=1, gate disables mutations
    keep_bus = os.environ.pop("NFUA_SYSPROP_BUS_ADDRESS")
    os.environ["CLAUDE_TEST_GATE"] = "1"
    try:
        P_gated = props.SystemProperties(A.look, A)
        t.ok(P_gated.gate is not None, "gate: automation gate active when CLAUDE_TEST_GATE=1")
        P_gated.remote_st = {
            "sunshine": {
                "installed": True, "source": "flatpak", "flatpak": True, "binary": None,
                "unit": "sunshine.service", "unit_loaded": True, "active_state": "inactive",
                "unit_file_state": "disabled", "running": False, "autostart": False,
                "autostart_mode": "systemd", "launch_argv": ["flatpak", "run", sysinfo.SUNSHINE_FLATPAK],
                "webui_url": sysinfo.SUNSHINE_WEBUI_URL,
            },
            "moonlight": {
                "installed": True, "source": "flatpak", "flatpak": True, "binary": None,
                "launch_argv": ["flatpak", "run", sysinfo.MOONLIGHT_FLATPAK],
            },
            "ssh": {"installed": False, "state": "not_installed", "unit": "ssh.service"},
            "xrdp": {"installed": False, "state": "not_installed", "unit": "xrdp.service"},
            "tools": {"installer": True, "firewall": True, "services": True, "xdg_open": True},
        }
        P_gated.sync_remote()
        t.ok(not P_gated.sunshine_toggle.isEnabled(), "gate: Start/Stop Sunshine disabled in agent session")
        t.ok(not P_gated.sunshine_autostart.isEnabled(), "gate: Start at login disabled in agent session")
        t.ok(P_gated.sunshine_toggle.toolTip() == P_gated.gate, "gate: tooltip explains gate reason")
        saved_h = {k: os.environ.pop(k) for k in ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_NO_BUS", "NFUA_HIDDEN_DISPLAY") if k in os.environ}
        try:
            t.eq(sysbus.gate(), sysbus.AUTOMATION_GATE, "gate: CLAUDE_TEST_GATE returns AUTOMATION_GATE outside harness")
        finally:
            os.environ.update(saved_h)
        n_calls = len(fx.stand_in_calls())
        P_gated.toggle_sunshine_service()
        P_gated.toggle_sunshine_autostart(True)
        spin(100)
        t.eq(len(fx.stand_in_calls()), n_calls, "gate: direct calls make zero systemd mutations")
        P_gated.close()
        sip.delete(P_gated)
    finally:
        os.environ["NFUA_SYSPROP_BUS_ADDRESS"] = keep_bus
        os.environ.pop("CLAUDE_TEST_GATE", None)

    for w in QApplication.topLevelWidgets():
        if not sip.isdeleted(w):
            w.close()
    spin(100)
    if os.path.exists(fp_file):
        os.unlink(fp_file)
    with open(units_path, "w") as f:
        f.write(orig)


for fn in (test_fable_x4, test_detection_unit, test_offscreen_ui_and_gate):
    t.section(fn)

fx.stop()
t.eq(fixture.host_checks(), before, "real /etc, /boot, environment.d and real install unchanged")
shutil.rmtree(work, ignore_errors=True)
rc = t.finish()
qt_exit(rc)
