"""The user part (install.py --user): Chromium-based browsers decode video on the GPU (VA-API) where its
driver offers it, and on a hybrid laptop Chromium-based apps (browsers and Electron apps) render on the
integrated GPU, so they do not keep the discrete GPU awake. Home folder only, no root. A computer whose only
graphics processor is on NVIDIA's driver (or nouveau) and is not a hybrid laptop gets nothing.

Video decoding (M-16): one `--enable-features=` line with plan.VAAPI_FEATURES in each browser flags file
(~/.config/chromium-flags.conf and the own flags file of every sandboxed browser App Installer set up,
`install.py --user --browser APP-ID=NAME-flags.conf` -> ~/.var/app/APP-ID/config/NAME-flags.conf). A browser
keeps only the LAST --enable-features switch, so the user's own lines are merged into that one line, and a
feature the user turned off with --disable-features is left out. Nothing else (no blocklist or driver
workaround switches). Electron apps' flags file gets only the render-node line.

Why the hybrid levers (nothing patches an app):
  * ~/.config/environment.d/60-nfua-hwsetup-igpu.conf: DRI_PRIME=pci-<integrated GPU's PCI address>.
    The session imports environment.d at sign-in (systemd user manager + the shell's sign-in step), so
    every program inherits it: OpenGL / EGL / Vulkan through Mesa pick the integrated GPU by its address,
    whatever order the drivers loaded in. A game opts in to the discrete GPU with DRI_PRIME=1 in its
    launch options: a value set for one program replaces the session's.
  * --render-node-override=/dev/dri/renderD<N> in ~/.config/chromium-flags.conf and electron-flags.conf:
    Chromium's GPU process and video decoding open a render node of their own, by default the first one,
    which on a laptop whose discrete GPU registered first is the discrete GPU's (the audit's older hybrid
    laptop: card0 = the discrete GPU, the integrated one renderD129; an Electron app kept the discrete GPU
    awake). These files are read by the launchers that support a flags file; a launcher without one still
    gets the environment variable. Render node numbers follow the drivers' load order, so the files are
    rewritten at every sign-in when the number moved (autostart `install.py --user --refresh`).
Everything goes through nfua_common.installer (exact --undo: a flags file that was there before gets its
old text back; one changed since is left alone).
"""
import os
import re
import sys

from nfua_common import automation, installer
from nfua_hwsetup import APP, detect, plan

ENV_NAME = "60-nfua-hwsetup-igpu.conf"
BROWSER_FLAGS = "chromium-flags.conf"            # read by the launchers that support a flags file
ELECTRON_FLAGS = "electron-flags.conf"
FLAG_FILES = (BROWSER_FLAGS, ELECTRON_FLAGS)
AUTOSTART = "nfua-hwsetup-igpu-refresh"
MARK = "# nfua-hwsetup: render on the integrated GPU (install.py --user --undo removes it)"
MERGED = "# nfua-hwsetup: hardware video decoding; your own --enable-features are merged into this one line"
FLAG = "--render-node-override="
FEATURES = "--enable-features="
DISABLED = "--disable-features="
# a browser App Installer set up: `install.py --user --browser APP-ID=NAME-flags.conf` -> the flags file in
# that sandboxed app's own config folder (~/.var/app/APP-ID/config/NAME-flags.conf)
_APPID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+){2,}$")
_FLAGS_NAME = re.compile(r"^[a-z][a-z0-9-]{0,40}-flags\.conf$")


def env_path():
    return os.path.join(installer.config_home(), "environment.d", ENV_NAME)


def optout_path():
    return os.path.join(installer.config_home(), APP, "auto-optout")


def _set_optout(on):
    p = optout_path()
    if on:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write("disabled by user --undo\n")
    else:
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass


def flag_paths():
    return [os.path.join(installer.config_home(), n) for n in FLAG_FILES]


def app_flags_root():
    """Where sandboxed apps keep their own config folders (~/.var/app/<app id>/config)."""
    return os.path.join(os.path.expanduser("~"), ".var", "app")


def parse_browser(spec):
    """"APP-ID=NAME-flags.conf" -> the path of that app's flags file, or (None, why)."""
    appid, eq, name = (spec or "").partition("=")
    if not eq or not _APPID.match(appid) or len(appid) > 255 or not _FLAGS_NAME.match(name) or name == ELECTRON_FLAGS:
        return None, ("install.py --user --browser takes APP-ID=NAME-flags.conf (an application id like "
                      "org.example.Browser and the name of its flags file): %r" % spec)
    return os.path.join(app_flags_root(), appid, "config", name), ""


def browser_paths(here=None, extra=()):
    """Every browser flags file this user part keeps: the generic one, the apps' own ones it wrote before
    (from the installer's state) and EXTRA."""
    out = [os.path.join(installer.config_home(), BROWSER_FLAGS)]
    root = app_flags_root() + os.sep
    for f in sorted(installer.Installer(APP, here=here, quiet=True).state["files"]):
        if f.startswith(root) and _FLAGS_NAME.match(os.path.basename(f)) and f not in out:
            out.append(f)
    for f in extra:
        if f not in out:
            out.append(f)
    return out


def env_text(p):
    return ("# nfua-hwsetup: OpenGL / Vulkan programs render on the integrated GPU (%s) unless they set\n"
            "# DRI_PRIME=1 themselves (games: in their launch options). Remove: install.py --user --undo\n"
            "DRI_PRIME=%s\n" % (p["igpu"]["slot"], p["igpu"]["tag"]))


def read_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def _names(value):
    return [v.strip() for v in value.strip().strip("\"'").split(",") if v.strip()]


def flags_text(existing, node=None, features=()):
    """EXISTING (None = no file) with this part's block at the end: the render-node override NODE (any older
    render-node line is replaced by it) and, when FEATURES are given, ONE --enable-features line (the browser
    keeps only the last such switch): the user's own features (their lines are merged into it) + FEATURES not
    already there and not in the user's own --disable-features (the user's choice wins). Features this part
    wrote before are taken out of the user's share first, so a rewrite never piles them up. The user's other
    lines stay where they are."""
    keep, own, disabled, block = [], [], set(), False
    for line in (existing or "").splitlines():
        s = line.strip()
        if s in (MARK, MERGED):
            block = True
            continue
        if s.startswith(FLAG):
            continue
        if s.startswith(FEATURES):
            vals = _names(s[len(FEATURES):])
            if block:
                vals = [v for v in vals if v not in plan.VAAPI_FEATURES]
            if features:
                own += vals
            elif vals:
                keep.append(FEATURES + ",".join(vals))
            continue
        block = False
        if s.startswith(DISABLED):
            disabled.update(_names(s[len(DISABLED):]))
        keep.append(line)
    while keep and not keep[-1].strip():
        keep.pop()
    merged = []
    for v in [v for v in own if v not in features] + [f for f in features if f not in disabled]:
        if v not in merged:
            merged.append(v)
    ours = []
    if merged:
        ours.append(FEATURES + ",".join(merged))
    if node:
        ours.append(FLAG + node)
    if not ours:
        return "\n".join(keep) + "\n" if keep else ""
    head = [MARK] + ([MERGED] if features else [])
    return "\n".join(keep + ([""] if keep else []) + head + ours) + "\n"


def current_node(path):
    for l in (read_text(path) or "").splitlines():
        if l.strip().startswith(FLAG):
            return l.strip()[len(FLAG):]
    return None


def current_features(path):
    for l in reversed((read_text(path) or "").splitlines()):
        if l.strip().startswith(FEATURES):
            return _names(l.strip()[len(FEATURES):])
    return []


def library_dir():
    import nfua_common
    return os.environ.get("NFUA_COMMON") or os.path.dirname(os.path.dirname(os.path.abspath(nfua_common.__file__)))


def _remove_managed_env(ins):
    """If 60-nfua-hwsetup-igpu.conf is managed by this installer and unchanged since write, restore its prior state."""
    ep = env_path()
    rec = ins.state["files"].get(ep)
    if rec is None:
        return False
    ins._guard(ep)
    if os.path.lexists(ep) and not ins._is_ours(ep, rec):
        ins.say("%s was changed since the install: left as it is" % ep)
        return False
    before = rec["before"]
    if os.path.lexists(ep):
        os.unlink(ep)
    if before["kind"] == "link":
        os.symlink(before["target"], ep)
        ins.say("restored", ep, "->", before["target"])
    elif before["kind"] in ("text", "binary"):
        data = before["text"].encode("utf-8") if before["kind"] == "text" else bytes.fromhex(before["hex"])
        with open(ep, "wb") as f:
            f.write(data)
        os.chmod(ep, before.get("mode", 0o644))
        ins.say("restored", ep)
    else:
        ins.say("removed", ep)
    del ins.state["files"][ep]
    return True


def _stale_managed_env(ins):
    """True when env_path() is tracked in INS state and still matches what this installer wrote."""
    ep = env_path()
    rec = ins.state["files"].get(ep)
    return rec is not None and (not os.path.lexists(ep) or ins._is_ours(ep, rec))


def _write_all(ins, p, here, browsers=(), write_env=True):
    node = p["igpu"]["render"] if p["igpu"] else None
    feats = p["video"]["features"] if p["video"] else ()
    if p["igpu"] and write_env:
        ins.write(env_path(), env_text(p))
    else:
        _remove_managed_env(ins)
    if p["igpu"]:
        electron = os.path.join(installer.config_home(), ELECTRON_FLAGS)
        ins.write(electron, flags_text(read_text(electron), node))
    for f in browser_paths(here, browsers):
        ins.write(f, flags_text(read_text(f), node, feats))
    if p["igpu"]:
        ins.autostart(AUTOSTART, Name="Hardware setup: integrated GPU render node",
                      Comment="Keeps Chromium-based apps on the integrated GPU (nfua-hwsetup)",
                      Exec="/usr/bin/env NFUA_COMMON=%s /usr/bin/python3 %s --user --refresh"
                      % (library_dir(), os.path.join(here, "install.py")))
    ins.finish()


def _files(p, here, browsers=(), write_env=True):
    out = [env_path()] if (p["igpu"] and write_env) else []
    if p["igpu"]:
        out.append(os.path.join(installer.config_home(), ELECTRON_FLAGS))
    out += browser_paths(here, browsers)
    if p["igpu"]:
        out.append("autostart %s.desktop" % AUTOSTART)
    return out


def install(here, dry=False, out=print, env=None, browser=None):
    browsers = []
    if browser is not None:
        path, why = parse_browser(browser)
        if path is None:
            out(why)
            return 2
        browsers.append(path)
    h = detect.hybrid(env)
    p = plan.user_plan(h)
    write_env = bool(p["igpu"]) and not detect.is_nvidia_hybrid(h)
    out("Graphics: " + h["reason"])
    from nfua_hwsetup.system import show_part
    show_part(p, out)
    if not p["install"]:
        out("Nothing to do on this computer. Nothing was changed.")
        return 0
    if dry:
        msg = "Would write: %s" % ", ".join(_files(p, here, browsers, write_env=write_env))
        if not write_env and _stale_managed_env(installer.Installer(APP, here=here, quiet=True)):
            msg += "; would remove stale: %s" % env_path()
        out("%s (dry run: nothing changed)" % msg)
        return 0
    automation.refuse("install.py --user")
    _set_optout(False)
    _write_all(installer.Installer(APP, here=here), p, here, browsers, write_env=write_env)
    out("Done. Takes effect at the next sign-in%s. Undo: python3 install.py --user --undo"
        % (" (a browser: at its next start)" if browsers and not p["igpu"] else ""))
    return 0


def installed(here=None):
    """The user part is installed by this account's install.py --user (the installer's state names a file of
    it: the environment entry of a hybrid laptop, electron-flags.conf or a browser flags file)."""
    files = installer.Installer(APP, here=here, quiet=True).state["files"]
    electron = os.path.join(installer.config_home(), ELECTRON_FLAGS)
    return env_path() in files or electron in files or any(f in files for f in browser_paths(here))


def refresh(here, out=print, env=None):
    """At sign-in: when the integrated GPU's render node number moved, rewrite the flags files. Changes
    nothing when the user part is not installed, when the computer is no longer a hybrid laptop (it says
    so) or when the number is the same."""
    if not installed(here):
        return 0
    h = detect.hybrid(env)
    p = plan.user_plan(h)
    if not p["igpu"]:
        out("install.py --user --refresh: %s; the files are left as they are" % p["why"])
        return 0
    write_env = not detect.is_nvidia_hybrid(h)
    ins = installer.Installer(APP, here=here, quiet=True)
    ep = env_path()
    env_ok = (env_text(p) == read_text(ep)) if write_env else not _stale_managed_env(ins)
    node = p["igpu"]["render"]
    paths = [os.path.join(installer.config_home(), ELECTRON_FLAGS)] + browser_paths(here)
    nodes_ok = all(current_node(f) == node for f in paths)
    if nodes_ok and env_ok:
        return 0
    automation.refuse("install.py --user --refresh")
    _write_all(ins, p, here, write_env=write_env)
    if not nodes_ok:
        out("install.py --user --refresh: the integrated GPU's render node is %s now" % node)
    else:
        out("install.py --user --refresh: updated integrated GPU environment configuration")
    return 0


def auto(here, dry=False, out=print, env=None):
    """Sign-in autostart entry (/etc/xdg/xdg-nfua/autostart/nfua-hwsetup-user.desktop): applies VA-API
    and hybrid GPU user defaults automatically unless the user previously ran --user --undo, or refreshes
    existing configuration when already installed. Quiet no-op when hardware needs nothing."""
    if os.path.exists(optout_path()):
        return 0
    if installed(here):
        if dry:
            return 0
        return refresh(here, out=out, env=env)
    h = detect.hybrid(env)
    p = plan.user_plan(h)
    if not p["install"]:
        return 0
    write_env = bool(p["igpu"]) and not detect.is_nvidia_hybrid(h)
    if dry:
        out("Would write: %s (dry run: nothing changed)" % ", ".join(_files(p, here, write_env=write_env)))
        return 0
    automation.refuse("install.py --user --auto")
    _write_all(installer.Installer(APP, here=here), p, here, write_env=write_env)
    return 0


def undo(here, dry=False, out=print):
    if dry:
        out("install.py --user --undo would remove %s, the lines this part added to %s and the autostart entry "
            "(dry run: nothing changed)" % (env_path(), ", ".join([os.path.join(installer.config_home(),
                                                                                 ELECTRON_FLAGS)] + browser_paths(here))))
        return 0
    automation.refuse("install.py --user --undo")
    was = installed(here)
    ok = installer.Installer(APP, here=here).undo()
    if was and ok is not False:
        _set_optout(True)
    return ok


def status(here, env=None):
    p = plan.user_plan(detect.hybrid(env))
    ins = installer.Installer(APP, here=here)
    paths = [os.path.join(installer.config_home(), ELECTRON_FLAGS)] + browser_paths(here)
    return {"plan": "install" if p["install"] else "nothing to do", "why": p["why"],
            "files": dict(ins.status()), "render_node": {f: current_node(f) for f in paths},
            "features": {f: current_features(f) for f in paths if f != paths[0]},
            "environment": read_text(env_path())}


if __name__ == "__main__":
    sys.exit(2)
