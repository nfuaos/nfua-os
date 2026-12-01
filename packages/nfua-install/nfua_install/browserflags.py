"""After a Chromium-based browser is installed from Flathub (M-16): Hardware setup's user part writes that
browser's own flags file, so it decodes video on the GPU where the driver offers it (VA-API features) and, on a
hybrid laptop, renders on the integrated GPU (--render-node-override = the integrated GPU's render node), so it
never wakes a sleeping discrete GPU. A computer with neither (one card on NVIDIA's driver) changes nothing.

Which browsers: the catalog's flathub entries with a "browser_flags" name (programs.browser_flags). What runs:
`python3 -I -B <hardware setup>/install.py --user --browser APP-ID=NAME-flags.conf`, as the user, after the
install finished; its lines go to the job window. It never fails the install: a missing Hardware setup or a
refusal is one line. The Hardware setup folder: $NFUA_INSTALL_HWSETUP (tests), the shell's app folder
(nfua_common.apps.folder), else the system copy /usr/lib/nfua/nfua-hwsetup.
"""
import os
import subprocess
import sys

from nfua_common import paths

SYSTEM_DIR = "/usr/lib/nfua/nfua-hwsetup"
TIMEOUT = 60


def hwsetup_dir():
    d = paths.test_env("NFUA_INSTALL_HWSETUP")
    cands = [d] if d else []
    if not d:
        try:
            from nfua_common import apps
            cands.append(apps.folder("nfua-hwsetup"))
        except Exception:
            pass
        cands.append(SYSTEM_DIR)
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "install.py")):
            return c
    return None


def _env():
    from nfua_common import automation
    e = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    e.pop("PYTHONPATH", None)
    return e


def setup(appid, on_line=None, flags=None):
    """Run Hardware setup for APPID when it is a Chromium-based browser of the catalog. Returns
    {"ran": bool, "ok": bool, "lines": [...]}; never raises."""
    say = on_line or (lambda _l: None)
    if flags is None:
        from nfua_install import programs
        flags = programs.browser_flags(appid)
    if not flags:
        return {"ran": False, "ok": True, "lines": []}
    d = hwsetup_dir()
    if d is None:
        line = "Browser video settings: Hardware setup is not installed here, nothing changed."
        say(line)
        return {"ran": False, "ok": True, "lines": [line]}
    argv = [sys.executable, "-I", "-B", os.path.join(d, "install.py"), "--user", "--browser", "%s=%s" % (appid, flags)]
    say("Browser video settings (Hardware setup): %s" % appid)
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT,
                           env=_env(), cwd=d)
        lines = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
        rc = r.returncode
    except (OSError, subprocess.SubprocessError) as e:
        lines, rc = ["Hardware setup did not run: %s" % e], None
    for l in lines:
        say(l)
    if rc not in (0,):
        say("Browser video settings were not changed (the browser itself is installed).")
    return {"ran": True, "ok": rc == 0, "rc": rc, "lines": lines}


def after_flatpak_install(appid, res, on_line=None):
    """RES of flatpak.install with the Hardware setup step added when the install went fine."""
    if isinstance(res, dict) and res.get("ok"):
        res = dict(res, browser=setup(appid, on_line))
    return res
