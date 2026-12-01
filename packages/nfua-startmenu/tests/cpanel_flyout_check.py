#!/usr/bin/env python3
"""Regression test (M-83): Control Panel flyout populates from nfua_common.cpanel + curated NFUA
admin applets, filtering out redundant stock Xfce Settings duplicates while keeping useful
non-duplicated hardware / accessibility / printer tools.

Screenless, fake HOME / PATH / system applications directory only.
    python3 tests/cpanel_flyout_check.py [MENU.py]
"""
import importlib.util
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MENU = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "nfua-startmenu.py")
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("startmenu cpanel flyout")
work = tempfile.mkdtemp(prefix="nfua-startmenu-cpanel-")
try:
    fake_home = os.path.join(work, "home")
    fake_bin = os.path.join(fake_home, ".local", "bin")
    fake_user_apps = os.path.join(fake_home, ".local", "share", "applications")
    fake_sys_apps = os.path.join(work, "sys-applications")
    fake_common = os.path.dirname(os.path.dirname(os.path.realpath(MENU)))
    os.makedirs(fake_bin)
    os.makedirs(fake_user_apps)
    os.makedirs(fake_sys_apps)

    cmds = [
        "nfua-settings", "nfua-programs", "nfua-sound", "nfua-power", "nfua-devmgr",
        "nfua-diskmgmt", "nfua-firewall", "nfua-accounts", "nfua-sysprop", "nfua-fontmgr",
        "nfua-services", "nfua-tasksched", "nfua-eventviewer", "nfua-restore",
        "nfua-network", "nfua-sharing", "nfua-devices", "nfua-cleanup", "nfua-security",
        "nfua-tray", "nfua-keybinder", "nfua-studio",
        "xfce4-accessibility-settings", "system-config-printer",
        "xfce4-appearance-settings", "xfce4-display-settings", "xfce4-keyboard-settings",
        "xfce4-mouse-settings", "xfce4-session-settings", "xfce4-settings-editor",
        "xfwm4-settings", "xfwm4-tweaks-settings", "xfwm4-workspace-settings",
        "xfce4-terminal", "xfce4-color-settings", "xfce4-power-manager-settings",
        "xfce4-mime-settings", "xfce4-screensaver-preferences", "xfdesktop-settings",
        "xfce4-panel", "xfce4-settings-manager",
    ]
    for c in cmds:
        p = os.path.join(fake_bin, c)
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(p, 0o755)

    def write_desktop(folder, fid, name, exe, icon, cats=""):
        with open(os.path.join(folder, fid), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nIcon=%s\n" % (name, exe, icon))
            if cats:
                f.write("Categories=%s\n" % cats)

    user_entries = [
        ("nfua-programs.desktop", "Uninstall a program", os.path.join(fake_bin, "nfua-programs"), "nfua-programs"),
        ("nfua-settings-mouse.desktop", "Mouse", os.path.join(fake_bin, "nfua-settings") + " --mouse", "nfua-settings-mouse"),
        ("nfua-sound.desktop", "Sound", os.path.join(fake_bin, "nfua-sound"), "nfua-sound"),
        ("nfua-power.desktop", "Power Options", os.path.join(fake_bin, "nfua-power"), "nfua-power"),
        ("nfua-devmgr.desktop", "Device Manager", os.path.join(fake_bin, "nfua-devmgr"), "nfua-devmgr"),
        ("nfua-diskmgmt.desktop", "Disk Management", os.path.join(fake_bin, "nfua-diskmgmt"), "nfua-diskmgmt"),
        ("nfua-firewall.desktop", "NFUA Firewall", os.path.join(fake_bin, "nfua-firewall"), "nfua-firewall"),
        ("nfua-accounts.desktop", "User Accounts", os.path.join(fake_bin, "nfua-accounts"), "nfua-accounts"),
        ("nfua-sysprop.desktop", "System Properties", os.path.join(fake_bin, "nfua-sysprop"), "nfua-sysprop"),
        ("nfua-fontmgr.desktop", "Fonts", os.path.join(fake_bin, "nfua-fontmgr"), "nfua-fontmgr"),
        ("nfua-services.desktop", "Services", os.path.join(fake_bin, "nfua-services"), "nfua-services"),
        ("nfua-tasksched.desktop", "Task Scheduler", os.path.join(fake_bin, "nfua-tasksched"), "nfua-tasksched"),
        ("nfua-eventviewer.desktop", "Event Viewer", os.path.join(fake_bin, "nfua-eventviewer"), "nfua-eventviewer"),
        ("nfua-restore.desktop", "System Restore", os.path.join(fake_bin, "nfua-restore") + " --wizard", "nfua-restore"),
        ("nfua-network.desktop", "Network Settings", os.path.join(fake_bin, "nfua-network"), "nfua-network"),
        ("nfua-sharing.desktop", "Advanced sharing settings", os.path.join(fake_bin, "nfua-sharing"), "nfua-sharing"),
        ("nfua-devices.desktop", "Devices and Printers", os.path.join(fake_bin, "nfua-devices"), "nfua-devices"),
        ("nfua-cleanup.desktop", "Disk Cleanup", os.path.join(fake_bin, "nfua-cleanup"), "nfua-cleanup"),
        ("nfua-security.desktop", "NFUA Security", os.path.join(fake_bin, "nfua-security"), "nfua-security"),
        ("nfua-tray.desktop", "Notification Area Icons", os.path.join(fake_bin, "nfua-tray"), "preferences-desktop-notification"),
    ]
    for fid, name, exe, icon in user_entries:
        write_desktop(fake_user_apps, fid, name, exe, icon)

    xfce_dups = [
        ("xfce-ui-settings.desktop", "Appearance", "xfce4-appearance-settings"),
        ("xfce-display-settings.desktop", "Display", "xfce4-display-settings"),
        ("xfce-keyboard-settings.desktop", "Keyboard", "xfce4-keyboard-settings"),
        ("xfce-mouse-settings.desktop", "Mouse and Touchpad", "xfce4-mouse-settings"),
        ("xfce-session-settings.desktop", "Session and Startup", "xfce4-session-settings"),
        ("xfce4-settings-editor.desktop", "Settings Editor", "xfce4-settings-editor"),
        ("xfce-wm-settings.desktop", "Window Manager", "xfwm4-settings"),
        ("xfce-wmtweaks-settings.desktop", "Window Manager Tweaks", "xfwm4-tweaks-settings"),
        ("xfce-workspaces-settings.desktop", "Workspaces", "xfwm4-workspace-settings"),
        ("xfce4-terminal-settings.desktop", "Xfce Terminal Settings", "xfce4-terminal --preferences"),
        ("xfce4-color-settings.desktop", "Color Profiles", "xfce4-color-settings"),
        ("panel-preferences.desktop", "Panel", "xfce4-panel --preferences"),
        ("xfce-backdrop-settings.desktop", "Desktop", "xfdesktop-settings"),
        ("xfce4-power-manager-settings.desktop", "Power Manager", "xfce4-power-manager-settings"),
        ("xfce4-screensaver-preferences.desktop", "Xfce Screensaver", "xfce4-screensaver-preferences"),
        ("xfce4-mime-settings.desktop", "Default Applications", "xfce4-mime-settings"),
        ("xfce4-settings-manager.desktop", "Settings Manager", "xfce4-settings-manager"),
    ]
    for fid, name, exe in xfce_dups:
        write_desktop(fake_sys_apps, fid, name, exe, "preferences-system",
                      "XFCE;GTK;Settings;DesktopSettings;X-XFCE-SettingsDialog;")
    write_desktop(fake_sys_apps, "xfce4-accessibility-settings.desktop", "Accessibility",
                  "xfce4-accessibility-settings", "preferences-desktop-accessibility",
                  "XFCE;GTK;Settings;DesktopSettings;X-XFCE-SettingsDialog;")
    write_desktop(fake_sys_apps, "system-config-printer.desktop", "Printers",
                  "system-config-printer", "printer",
                  "Settings;HardwareSettings;Printing;")

    old_env = dict(os.environ)
    try:
        os.environ["HOME"] = fake_home
        os.environ["XDG_DATA_HOME"] = os.path.join(fake_home, ".local", "share")
        os.environ["XDG_CONFIG_HOME"] = os.path.join(fake_home, ".config")
        os.environ["PATH"] = fake_bin + ":" + os.environ.get("PATH", "")
        os.environ["NFUA_STARTMENU_CONFIG"] = os.path.join(fake_home, ".config", "nfua", "startmenu", "config.json")
        os.environ["NFUA_STARTMENU_SERVER"] = os.path.join(work, "test.sock")

        spec = importlib.util.spec_from_file_location("w7_cpanel_test", MENU)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.HOME = fake_home
        m.APP_DIRS = [fake_user_apps, fake_sys_apps]
        m.CP_SYSTEM_APP_DIR = fake_sys_apps

        cp = m.load_control_panel()
        by_name = {a["name"]: a for a in cp}

        expected_nfua = [
            "Sound", "Power Options", "Device Manager", "Disk Management",
            "NFUA Firewall", "User Accounts", "System Properties",
            "Uninstall a program", "Fonts", "Backup and Restore",
            "System Restore", "Services", "Task Scheduler", "Event Viewer",
            "Date and Time", "Network and Sharing Center", "Keyboard", "Mouse",
            "Region", "Default Programs", "Notification Area Icons",
            "Taskbar and Navigation", "Administrative Tools", "Ease of Access Center",
        ]
        for name in expected_nfua:
            t.ok(name in by_name, "NFUA Control Panel applet appears: %s" % name, sorted(by_name))

        t.ok(by_name.get("Keyboard", {}).get("exec", "").endswith("--page typing"),
             "Keyboard opens NFUA Settings typing page, not stock Xfce Keyboard", by_name.get("Keyboard"))
        t.ok(by_name.get("Mouse", {}).get("exec", "").endswith("--mouse"),
             "Mouse opens NFUA Mouse Properties", by_name.get("Mouse"))

        filtered_names = [
            "Appearance", "Display", "Mouse and Touchpad", "Session and Startup",
            "Settings Editor", "Window Manager", "Window Manager Tweaks", "Workspaces",
            "Xfce Terminal Settings", "Color Profiles", "Panel", "Desktop",
            "Power Manager", "Xfce Screensaver", "Default Applications", "Settings Manager",
        ]
        for name in filtered_names:
            t.ok(name not in by_name, "redundant Xfce duplicate filtered out: %s" % name, by_name.get(name))

        t.ok("Accessibility" not in by_name, "stock Accessibility does not duplicate Ease of Access Center")
        t.ok("Printers" in by_name, "useful non-duplicated printer tool is kept", sorted(by_name))
        t.eq(len(cp), len(by_name), "no duplicate Control Panel names")
    finally:
        os.environ.clear()
        os.environ.update(old_env)
finally:
    shutil.rmtree(work, ignore_errors=True)

sys.exit(t.finish())
