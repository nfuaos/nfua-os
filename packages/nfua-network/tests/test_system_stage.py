#!/usr/bin/env python3
"""The package's staged install (NFUA OS M3 wave 1, contract K1): `install.py --system --destdir DIR` into a fresh
folder with a fresh HOME (nfua_common.testing.stage): the layout lint, the wrapper, the menu entry with its action, the
password agent's entry in the NFUA session's autostart folder, the bundled multi-size PNG icons (the same bytes on
every build), no repo-only part; the user install's entry texts are the ones it always wrote."""
import os
import sys

TESTS = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(TESTS)
sys.path.insert(0, ROOT)
from nfua_network import wire  # noqa: E402,F401  (the library)
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

APP = "nfua-network"
LIB = "/usr/lib/nfua/" + APP
SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)
t = Checks("system stage")

runs = [stage.run(os.path.join(ROOT, "install.py")) for _ in range(2)]
run = runs[0]
must = ["/usr/bin/" + APP, "/usr/share/applications/%s.desktop" % APP, LIB + "/run.py", LIB + "/nfua_network/front.py",
        LIB + "/assets/slots.json"]
must += [LIB + "/assets/icons/nfua-network-center-%d.png" % z for z in SIZES]
must += ["/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP) for z in SIZES]
rep = stage.check(t, run, arch="all", must=must, autostart=[APP + "-agent"])
staged = set(run.staged)


def text(r, p, mode="r"):
    with open(r.dest + p, mode) as f:
        return f.read()


def keys(p, section="[Desktop Entry]"):
    out, inside = {}, False
    for line in text(run, p).splitlines():
        if line.startswith("["):
            inside = line.strip() == section
        elif inside and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


if run.rc == 0:
    t.eq(text(run, "/usr/bin/" + APP), '#!/bin/sh\nexec /usr/bin/python3 %s/run.py "$@"\n' % LIB,
         "the wrapper runs the installed run.py (no library path written in)")
    m = keys("/usr/share/applications/%s.desktop" % APP)
    t.eq((m.get("Exec"), m.get("Icon"), m.get("Categories"), m.get("Actions")),
         (APP, APP, "Settings;Network;Qt;", "adapters;"), "menu entry", m)
    a = keys("/usr/share/applications/%s.desktop" % APP, "[Desktop Action adapters]")
    t.eq(a.get("Exec"), APP + " --page adapters", "its Network Connections action", a)
    g = keys("/etc/xdg/xdg-nfua/autostart/%s-agent.desktop" % APP)
    t.eq((g.get("Exec"), g.get("OnlyShowIn"), g.get("NoDisplay")), ("/usr/bin/%s --agent" % APP, "XFCE;", "true"),
         "the password agent starts in the NFUA session only", g)
    pngs = [text(run, "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") for z in SIZES]
    t.ok(all(p[:8] == b"\x89PNG\r\n\x1a\n" for p in pngs), "every icon size is a PNG")
    src_pngs = [open(os.path.join(ROOT, "assets", "icons", "nfua-network-center-%d.png" % z), "rb").read() for z in SIZES]
    t.ok(pngs == src_pngs, "staged hicolor icons match bundled assets byte-for-byte")
    if runs[1].rc == 0:
        again = [text(runs[1], "/usr/share/icons/hicolor/%dx%d/apps/%s.png" % (z, z, APP), "rb") for z in SIZES]
        t.ok(again == pngs, "two builds stage identical icon bytes")
    repo_only = [p for p in staged if p.startswith(LIB + "/") and p[len(LIB) + 1:].split("/")[0] in
                 ("shots", "tests", "packaging", "install.py", ".git", "README.md")]
    t.eq(repo_only, [], "no repo-only part is staged (shots, tests, the installer, docs)")
    t.eq([p for p in staged if p.endswith("app-icon.json") or p.startswith("/etc/xdg/autostart/")], [],
         "no icon stamp, nothing in the plain autostart folder")
for r in runs:
    r.cleanup()

# the user install writes the texts it always wrote (the entry keys only take the command as an argument now)
import install  # noqa: E402
cmd = "/home/u/.local/bin/" + APP
actions, mk = install.menu_keys(cmd)
t.eq(actions, {"adapters": {"Name": install.ADAPTERS_NAME, "Exec": cmd + " --page adapters"}}, "user menu action")
t.eq(mk, dict(Name=install.NAME, GenericName="Network settings",
              Comment="Network status, adapters, IP and DNS settings, Wi-Fi and airplane mode",
              Exec=cmd, Icon=APP, Terminal=False, StartupWMClass=APP, Categories=["Settings", "Network", "Qt"],
              Keywords=["network", "ethernet", "wifi", "ip", "dns", "adapter", "airplane", "internet"]), "user menu keys")
t.eq(install.agent_keys(cmd), dict(Name="Network password agent", Exec=cmd + " --agent",
                                   Comment="Answers NetworkManager when a Wi-Fi, VPN or enterprise network needs a password",
                                   Icon=APP, Terminal=False), "user agent autostart keys")
sys.exit(t.finish())
