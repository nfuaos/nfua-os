#!/usr/bin/env python3
"""Regression test (M-172): hide xfce4-mail-reader.desktop when no mail client is installed.

Screenless, fake HOME / PATH / XDG directories only.
    python3 tests/mail_reader_check.py [MENU.py]
"""
import importlib.util
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MENU = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "nfua-startmenu.py")
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("startmenu mail reader visibility")
work = tempfile.mkdtemp(prefix="nfua-startmenu-mail-")
try:
    fake_home = os.path.join(work, "home")
    fake_bin = os.path.join(work, "bin")
    fake_cfg = os.path.join(fake_home, ".config")
    fake_sys_cfg = os.path.join(work, "etc-xdg")
    fake_data = os.path.join(fake_home, ".local", "share")
    fake_sys_data = os.path.join(work, "usr-share")
    fake_apps = os.path.join(fake_sys_data, "applications")
    fake_helpers = os.path.join(fake_sys_data, "xfce4", "helpers")
    fake_user_helpers = os.path.join(fake_data, "xfce4", "helpers")

    for d in (fake_bin, os.path.join(fake_cfg, "xfce4"), os.path.join(fake_sys_cfg, "xfce4"),
              fake_apps, fake_helpers, fake_user_helpers):
        os.makedirs(d)

    def make_exe(name):
        p = os.path.join(fake_bin, name)
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(p, 0o755)
        return p

    make_exe("exo-open")

    with open(os.path.join(fake_sys_cfg, "xfce4", "helpers.rc"), "w") as f:
        f.write("MailReader=thunderbird\n")
    with open(os.path.join(fake_helpers, "thunderbird.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=X-XFCE-Helper\nName=Thunderbird\n"
                "X-XFCE-Category=MailReader\nX-XFCE-Binaries=thunderbird;\nX-XFCE-Commands=%B;\n")

    mail_desktop = os.path.join(fake_apps, "xfce4-mail-reader.desktop")
    with open(mail_desktop, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Mail Reader\n"
                "Exec=exo-open --launch MailReader %u\nIcon=org.xfce.mailreader\n"
                "Categories=Network;X-XFCE;X-Xfce-Toplevel;\nOnlyShowIn=XFCE;\n")

    browser_desktop = os.path.join(fake_apps, "xfce4-web-browser.desktop")
    with open(browser_desktop, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Web Browser\n"
                "Exec=exo-open --launch WebBrowser %u\nIcon=web-browser\n"
                "Categories=Network;X-XFCE;X-Xfce-Toplevel;\nOnlyShowIn=XFCE;\n")

    old_env = dict(os.environ)
    try:
        os.environ["HOME"] = fake_home
        os.environ["XDG_CONFIG_HOME"] = fake_cfg
        os.environ["XDG_CONFIG_DIRS"] = fake_sys_cfg
        os.environ["XDG_DATA_HOME"] = fake_data
        os.environ["XDG_DATA_DIRS"] = fake_sys_data
        os.environ["XDG_CURRENT_DESKTOP"] = "NFUA:XFCE"
        os.environ["PATH"] = fake_bin
        os.environ["NFUA_STARTMENU_CONFIG"] = os.path.join(fake_cfg, "nfua", "startmenu", "config.json")
        os.environ["NFUA_STARTMENU_SERVER"] = os.path.join(work, "test.sock")

        spec = importlib.util.spec_from_file_location("w7_mail_test", MENU)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.HOME = fake_home
        m.APP_DIRS = [fake_apps]
        m.DESKTOPS = ["NFUA", "XFCE"]

        # 1. No mail client installed (even with distro default helpers.rc pointing at thunderbird)
        t.ok(not m.mail_reader_available(), "mail_reader_available() is False when no mail client exists")
        t.ok(not m.program_exists("exo-open --launch MailReader %u"),
             "program_exists() rejects MailReader when no mail client exists")
        t.ok(m.program_exists("exo-open --launch WebBrowser %u"),
             "program_exists() still accepts non-MailReader exo-open launchers")
        t.eq(m.parse_desktop(mail_desktop), None,
             "parse_desktop() hides xfce4-mail-reader.desktop when no mail client exists")
        apps = m.load_apps()
        t.ok("xfce4-mail-reader.desktop" not in apps,
             "load_apps() excludes xfce4-mail-reader.desktop when no mail client exists", sorted(apps))
        t.ok("xfce4-web-browser.desktop" in apps,
             "other exo-open launchers remain visible", sorted(apps))

        # 2. A mail client binary installed on PATH (e.g. claws-mail)
        claws = make_exe("claws-mail")
        t.ok(m.mail_reader_available(), "mail_reader_available() is True when a mail client binary exists")
        t.ok(m.program_exists("exo-open --launch MailReader %u"),
             "program_exists() accepts MailReader when a mail client exists")
        t.ok(m.parse_desktop(mail_desktop) is not None,
             "parse_desktop() keeps xfce4-mail-reader.desktop when a mail client exists")
        t.ok("xfce4-mail-reader.desktop" in m.load_apps(),
             "load_apps() includes xfce4-mail-reader.desktop when a mail client exists")
        os.remove(claws)

        # 3. Custom helper in ~/.config/xfce4/helpers.rc
        with open(os.path.join(fake_cfg, "xfce4", "helpers.rc"), "w") as f:
            f.write("MailReader=custom-mail\n")
        with open(os.path.join(fake_user_helpers, "custom-mail.desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=X-XFCE-Helper\nName=Custom Mail\n"
                    "X-XFCE-Category=MailReader\nX-XFCE-Commands=custom-mailer %s;\n")
        t.ok(not m.mail_reader_available(),
             "custom MailReader helper with missing command stays hidden")
        make_exe("custom-mailer")
        t.ok(m.mail_reader_available(),
             "custom MailReader helper with installed command shows Mail Reader")
    finally:
        os.environ.clear()
        os.environ.update(old_env)
finally:
    shutil.rmtree(work, ignore_errors=True)

sys.exit(t.finish())
