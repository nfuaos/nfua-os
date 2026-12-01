#!/usr/bin/env python3
"""install.py's files in a throwaway HOME (never the real one): the new names, the old command kept,
the old start-menu entry gone, the settings folder moved (copied once, the old one renamed),
--undo-rename, --remove-files."""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
INSTALL = os.path.join(HERE, "..", "install.py")
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, ("   [%s]" % (detail,)) if detail and not ok else ""), flush=True)


home = tempfile.mkdtemp(prefix="traytest-")
assert home != os.path.expanduser("~")
env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"))
apps, bin_ = os.path.join(home, ".local/share/applications"), os.path.join(home, ".local/bin")
os.makedirs(apps)
with open(os.path.join(apps, "win10tray.desktop"), "w") as f:     # an install of before the rename
    f.write("[Desktop Entry]\nType=Application\nName=Notification Area Icons\nExec=python3 /x/run.py\n")


import glob  # noqa: E402
OLDC, NEWC = os.path.join(home, ".config", "win10tray"), os.path.join(home, ".config", "nfua", "tray")
os.makedirs(os.path.join(OLDC, "icons"))
SETTINGS = b'{"apps": {"alpha": {"title": "Alpha \xc3\xa9"}}, "x": [1, 2]}\n'
with open(os.path.join(OLDC, "config.json"), "wb") as f:              # the settings of before the rename
    f.write(SETTINGS)


def read(p):
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        return None


def run(*a, custom_env=None):
    return subprocess.run([sys.executable, INSTALL, *a], env=custom_env or env, capture_output=True, text=True, timeout=60)


r = run("--files")
d = os.path.join(apps, "nfua-tray.desktop")
hicolor = os.path.join(home, ".local/share/icons/hicolor")
check("--files: ~/.local/bin/nfua-tray starts run.py; the old name win10tray is not made",
      r.returncode == 0 and os.path.realpath(os.path.join(bin_, "nfua-tray")).endswith("/run.py")
      and not os.path.lexists(os.path.join(bin_, "win10tray")), r.stderr)
check("... nfua-tray.desktop runs the nfua-tray command and sets Icon=nfua-tray; the old entry is gone",
      os.path.exists(d) and "Exec=%s/nfua-tray" % bin_ in open(d).read()
      and "Icon=nfua-tray\n" in open(d).read()
      and not os.path.exists(os.path.join(apps, "win10tray.desktop")))
check("... hicolor PNG sizes and scalable SVG installed for nfua-tray",
      all(os.path.getsize(os.path.join(hicolor, "%dx%d" % (z, z), "apps", "nfua-tray.png")) > 0
          for z in (16, 22, 24, 32, 48, 64, 128, 256, 512))
      and os.path.getsize(os.path.join(hicolor, "scalable", "apps", "nfua-tray.svg")) > 0)
moved = glob.glob(OLDC + ".migrated-*")
check("--files: the settings folder is copied to ~/.config/nfua/tray byte for byte, the old one renamed "
      "win10tray.migrated-<date> (one, no link under the old name)",
      read(os.path.join(NEWC, "config.json")) == SETTINGS and os.path.isdir(os.path.join(NEWC, "icons"))
      and len(moved) == 1 and read(os.path.join(moved[0], "config.json")) == SETTINGS and not os.path.lexists(OLDC), (moved, r.stdout))
with open(os.path.join(NEWC, "config.json"), "wb") as f:              # a change made after the move
    f.write(SETTINGS + b" ")
r = run("--undo-rename")
check("--undo-rename: the old settings folder is back under its name, with today's settings in it",
      read(os.path.join(OLDC, "config.json")) == SETTINGS + b" " and not glob.glob(OLDC + ".migrated-*"), r.stdout)
check("--undo-rename: win10tray.desktop and the win10tray command back, the nfua-tray ones gone",
      r.returncode == 0 and os.path.exists(os.path.join(apps, "win10tray.desktop")) and os.path.islink(os.path.join(bin_, "win10tray"))
      and not os.path.exists(d) and not os.path.lexists(os.path.join(bin_, "nfua-tray")), r.stdout)
run("--files")
check("--files over --undo-rename: the old command link it made is left alone (its removal is not ours)",
      os.path.islink(os.path.join(bin_, "win10tray")) and os.path.realpath(os.path.join(bin_, "nfua-tray")).endswith("/run.py"))
check("--files again: copied once only (today's settings stay), the old folder renamed again",
      read(os.path.join(NEWC, "config.json")) == SETTINGS + b" " and len(glob.glob(OLDC + ".migrated-*")) == 1)
r = run("--remove-files")
check("--remove-files: the old settings folder is back too", read(os.path.join(OLDC, "config.json")) == SETTINGS + b" ")
check("--remove-files: all of them gone", not any(os.path.lexists(p) for p in (
    d, os.path.join(apps, "win10tray.desktop"), os.path.join(bin_, "nfua-tray"), os.path.join(bin_, "win10tray"),
    os.path.join(hicolor, "48x48", "apps", "nfua-tray.png"),
    os.path.join(hicolor, "scalable", "apps", "nfua-tray.svg"))))
import shutil
shutil.rmtree(home)
# M-110: agent session gate refuses --files on real HOME for CLAUDE*, ANTIGRAVITY_*, AGY_*
import pwd  # noqa: E402
real_home = pwd.getpwuid(os.getuid()).pw_dir
for var, val in (("CLAUDECODE", "1"), ("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "work")):
    gate_env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))}
    gate_env["HOME"] = real_home
    gate_env[var] = val
    gr = run("--files", custom_env=gate_env)
    check("M-110: install.py --files refuses real HOME with %s=%s (rc %d)" % (var, val, gr.returncode),
          gr.returncode == 3, (gr.returncode, gr.stderr))
# NFUA OS M3: the package's staged install (install.py --system --destdir), its package.toml and the user
# install of before the packaging work (tests/test_system_stage.py; its own result line is counted beside ours)
stage_run = subprocess.run([sys.executable, os.path.join(HERE, "test_system_stage.py")], capture_output=True, text=True,
                           timeout=300, env={k: v for k, v in os.environ.items() if k not in ("DISPLAY", "DBUS_SESSION_BUS_ADDRESS")})
print(stage_run.stdout.rstrip("\n"), flush=True)
if stage_run.returncode and stage_run.stderr:
    print(stage_run.stderr[-2000:], flush=True)
print("\n%d checks, %d failed" % (len(results), results.count(False)))
sys.exit(1 if False in results or stage_run.returncode else 0)
