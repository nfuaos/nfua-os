"""Post-install app discovery, launching, Desktop shortcuts, and Steam first-launch feedback (M-91)."""

import json
import os
import shutil
import subprocess
import tempfile
import time

from nfua_common import paths

_FIELD_CODES = frozenset(("%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%i", "%c", "%k", "%v", "%m"))
_STEAM_PKGS = frozenset(("steam-installer", "steam"))
_DESKTOP_QUOTE_CHARS = set(" \t\n\"'\\><~|&;$*?#()`")
_DESKTOP_EXEC_ESC = str.maketrans({"\\": "\\\\", '"': '\\"', "$": "\\$", "`": "\\`"})


def _home(home=None):
    return home or os.path.expanduser("~")


def _root_prefix():
    return paths.test_env("NFUA_INSTALL_ROOT").rstrip("/")


def _sanitize_field(s):
    """Strip newlines and NULs so no Desktop Entry key injection is possible."""
    return "".join(ch for ch in str(s or "") if ch not in ("\r", "\n", "\x00")).strip()


def clean_title(title):
    """Strip newlines/NULs and any leading 'Install ' prefix from a desktop/display title (M-131)."""
    t = _sanitize_field(title)
    if t[:8].lower() == "install ":
        rest = t[8:].strip()
        if rest:
            return rest
    return t


def _clean_desktop_payload(raw_bytes):
    """Strip leading 'Install ' prefix from Name= / Name[...]= inside [Desktop Entry] when copying."""
    text = raw_bytes.decode("utf-8", errors="replace")
    out = []
    in_entry = False
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("["):
            in_entry = (stripped == "[Desktop Entry]")
        elif in_entry and "=" in line:
            k, v = line.split("=", 1)
            key = k.strip()
            if key == "Name" or (key.startswith("Name[") and key.endswith("]")):
                val = v.rstrip("\r\n")
                cleaned = clean_title(val)
                if cleaned != val.strip():
                    eol = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
                    line = "%s=%s%s" % (k, cleaned, eol)
        out.append(line)
    return "".join(out).encode("utf-8")


def _desktop_exec_arg(arg):
    """Escape one Exec= argument per the Freedesktop Desktop Entry Spec."""
    s = _sanitize_field(arg).replace("%", "%%")
    if not s or any(ch in _DESKTOP_QUOTE_CHARS for ch in s):
        s = '"' + s.translate(_DESKTOP_EXEC_ESC) + '"'
    return s.replace("\\", "\\\\")


def _desktop_dirs(home=None):
    h = _home(home)
    r = _root_prefix()
    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.join(h, ".local", "share")
    dirs = [
        os.path.join(xdg_data, "applications"),
        os.path.join(xdg_data, "flatpak", "exports", "share", "applications"),
    ]
    if r:
        dirs += [
            r + "/usr/local/share/applications",
            r + "/usr/share/applications",
            r + "/var/lib/flatpak/exports/share/applications",
        ]
    else:
        for base in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(os.pathsep):
            if base:
                dirs.append(os.path.join(base, "applications"))
        dirs.append("/var/lib/flatpak/exports/share/applications")
    out = []
    for d in dirs:
        if d and d not in out and os.path.isdir(d):
            out.append(d)
    return out


def _parse_desktop(path):
    """Read Type, Name, Exec, Icon, NoDisplay from [Desktop Entry]."""
    out = {}
    in_entry = False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("["):
                    in_entry = (line == "[Desktop Entry]")
                    continue
                if in_entry and "=" in line:
                    k, v = line.split("=", 1)
                    if k in ("Type", "Name", "Exec", "Icon", "NoDisplay"):
                        out[k] = v.strip()
    except OSError:
        return {}
    return out


def _unescape_desktop_string(s):
    """Unescape Freedesktop Desktop Entry string escapes (\\s, \\n, \\t, \\r, \\\\)."""
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            out.append({"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}.get(nxt, "\\" + nxt))
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def _split_desktop_exec(text):
    """Split an unescaped Desktop Entry Exec= string per the Freedesktop Desktop Entry Spec."""
    args, cur, in_quote, have_tok, i = [], [], False, False, 0
    while i < len(text):
        ch = text[i]
        if in_quote:
            if ch == "\\" and i + 1 < len(text) and text[i + 1] in ('"', "`", "$", "\\"):
                cur.append(text[i + 1])
                i += 2
            elif ch == '"':
                in_quote = False
                i += 1
            else:
                cur.append(ch)
                i += 1
        elif ch in (" ", "\t"):
            if have_tok:
                args.append("".join(cur))
                cur.clear()
                have_tok = False
            i += 1
        elif ch == '"':
            in_quote = True
            have_tok = True
            i += 1
        else:
            cur.append(ch)
            have_tok = True
            i += 1
    if have_tok:
        args.append("".join(cur))
    return args


def _clean_exec(raw_exec):
    if not raw_exec:
        return None
    text = _unescape_desktop_string(raw_exec)
    parts = _split_desktop_exec(text)
    cleaned = [p.replace("%%", "%") for p in parts if p not in _FIELD_CODES]
    return cleaned or None


def _friendly_title(packages, flatpak_id=None):
    try:
        from nfua_install import catalog, programs
        data = programs.load()
        for p in data.get("programs", []):
            r = p.get("route") or {}
            if flatpak_id and r.get("via") == "flathub" and r.get("id") == flatpak_id:
                return p["title"]
            if packages and r.get("package") in packages:
                return p["title"]
        meta_path = paths.test_env("NFUA_INSTALL_FEATURED") or catalog.FILE
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f).get("meta") or {}
        for pkg in packages:
            if pkg in meta and meta[pkg].get("title"):
                return meta[pkg]["title"]
    except Exception:
        pass
    return None


def _dpkg_desktop_files(pkg):
    """Find .desktop files owned by real dpkg package PKG (skipped when NFUA_INSTALL_ROOT is set)."""
    if _root_prefix() or not pkg:
        return []
    try:
        r = subprocess.run(["dpkg-query", "-L", pkg], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True, timeout=5)
        if r.returncode != 0:
            return []
        return [l.strip() for l in r.stdout.splitlines()
                if l.strip().endswith(".desktop") and "/applications/" in l and os.path.isfile(l.strip())]
    except (OSError, subprocess.SubprocessError):
        return []


def _find_desktop(candidates, packages, home=None):
    wanted = [c.lower() for c in candidates if c]
    dirs = _desktop_dirs(home)
    for d in dirs:
        for cand in wanted:
            for stem in (cand, cand.replace("-", "_")):
                p = os.path.join(d, stem + ".desktop")
                if os.path.isfile(p):
                    return p
    for pkg in packages:
        for p in _dpkg_desktop_files(pkg):
            meta = _parse_desktop(p)
            if meta.get("NoDisplay", "").lower() != "true":
                return p
    for d in dirs:
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            continue
        for fname in entries:
            if not fname.endswith(".desktop"):
                continue
            low = fname[:-8].lower()
            if any(low == w or low.endswith("." + w) for w in wanted):
                p = os.path.join(d, fname)
                meta = _parse_desktop(p)
                if meta.get("NoDisplay", "").lower() != "true":
                    return p
    return None


def resolve_app(packages=(), flatpak_id=None, title=None, deb_path=None, home=None):
    """Resolve launch & shortcut metadata for a freshly installed package/Flatpak/deb, or None if not an app."""
    pkgs = [p.split(":", 1)[0] for p in (packages or ()) if p]
    if deb_path and not pkgs:
        try:
            from nfua_install import debfile
            pn = (debfile.inspect(deb_path).get("fields") or {}).get("Package", "")
            if pn:
                pkgs = [pn]
        except Exception:
            pass
    cands = []
    for x in ([flatpak_id] if flatpak_id else []) + pkgs:
        if x and x not in cands:
            cands.append(x)
        if x and x.endswith("-installer"):
            stem = x[:-len("-installer")]
            if stem and stem not in cands:
                cands.append(stem)
    if not cands:
        return None
    desk = _find_desktop(cands, pkgs, home=home)
    meta = _parse_desktop(desk) if desk else {}
    exec_argv = ["flatpak", "run", flatpak_id] if flatpak_id else _clean_exec(meta.get("Exec"))
    if not exec_argv:
        for c in cands:
            found = shutil.which(c)
            if found:
                exec_argv = [found]
                break
    if not desk and not exec_argv:
        return None
    raw_title = (title or _friendly_title(pkgs, flatpak_id) or meta.get("Name")
                 or (flatpak_id.rsplit(".", 1)[-1] if flatpak_id else pkgs[0]))
    resolved_title = clean_title(raw_title) or _sanitize_field(raw_title)
    primary = pkgs[0] if pkgs else None
    desk_base = os.path.basename(desk).lower() if desk else ""
    exec_base = os.path.basename(exec_argv[0]).lower() if exec_argv else ""
    is_steam = (
        any(p in _STEAM_PKGS for p in pkgs)
        or flatpak_id == "com.valvesoftware.Steam"
        or desk_base in ("steam.desktop", "com.valvesoftware.steam.desktop")
        or exec_base == "steam"
    )
    return {
        "title": resolved_title,
        "desktop": desk,
        "exec": exec_argv,
        "icon": meta.get("Icon") or (cands[0] if cands else "application-x-executable"),
        "pkg": primary,
        "flatpak_id": flatpak_id,
        "is_steam": is_steam,
    }


def desktop_dir(home=None):
    """User's Desktop folder (respecting user-dirs.dirs when it stays inside HOME)."""
    h = _home(home)
    cfg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(h, ".config"), "user-dirs.dirs")
    try:
        with open(cfg, encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if s.startswith("XDG_DESKTOP_DIR="):
                    val = s.split("=", 1)[1].strip().strip('"').replace("$HOME", h)
                    if val and os.path.abspath(val).startswith(os.path.abspath(h) + os.sep):
                        return val
    except OSError:
        pass
    return os.path.join(h, "Desktop")


def shortcut_name(app_info):
    if app_info.get("desktop"):
        return os.path.basename(app_info["desktop"])
    raw = app_info.get("flatpak_id") or app_info.get("pkg") or app_info.get("title") or "app"
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in raw).strip(".-") or "app"
    return safe + ".desktop"


def shortcut_path(app_info, home=None):
    return os.path.join(desktop_dir(home), shortcut_name(app_info))


def add_desktop_shortcut(app_info, home=None):
    """Atomically write a trusted (+x) .desktop shortcut on the user's Desktop without following symlinks."""
    dest = shortcut_path(app_info, home=home)
    parent = os.path.dirname(dest)
    os.makedirs(parent, exist_ok=True)
    if app_info.get("desktop") and os.path.isfile(app_info["desktop"]):
        with open(app_info["desktop"], "rb") as src_f:
            payload = _clean_desktop_payload(src_f.read())
    else:
        argv = app_info.get("exec") or []
        if not argv:
            raise ValueError("no executable command for shortcut")
        cmd = " ".join(_desktop_exec_arg(a) for a in argv)
        title = clean_title(app_info.get("title") or "Application") or "Application"
        icon = _sanitize_field(app_info.get("icon") or "application-x-executable") or "application-x-executable"
        payload = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=%s\n"
            "Exec=%s\n"
            "Icon=%s\n"
            "Terminal=false\n"
            % (title, cmd, icon)
        ).encode("utf-8")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=parent, prefix="." + os.path.basename(dest) + ".",
                                         suffix=".tmp", delete=False) as tf:
            tmp = tf.name
            tf.write(payload)
            tf.flush()
            os.fchmod(tf.fileno(), 0o755)
        os.replace(tmp, dest)
        tmp = None
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return dest


_STEAM_SHADER_VDF = (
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


def _is_within(path, root):
    rp = os.path.realpath(path)
    rr = os.path.realpath(root)
    return rp == rr or rp.startswith(rr.rstrip(os.sep) + os.sep)


def _atomic_write_bytes(dest, data_bytes, mode):
    parent = os.path.dirname(dest)
    os.makedirs(parent, mode=0o755, exist_ok=True)
    if os.path.islink(dest):
        raise OSError("refusing symlink destination: %s" % dest)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix="." + os.path.basename(dest) + ".", suffix=".tmp")
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as f:
            fd = -1
            f.write(data_bytes)
            f.flush()
            os.fsync(f.fileno())
        if os.path.islink(dest):
            raise OSError("refusing symlink destination: %s" % dest)
        os.replace(tmp, dest)
        tmp = None
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def preseed_steam_shader_cache(home=None, is_flatpak=False, environ=None):
    """One-time pre-seed of Steam's ShaderCacheManager OFF before first launch (never touches existing config.vdf)."""
    from nfua_common import automation, paths
    env = os.environ if environ is None else environ
    if (automation.in_environ(env) or automation.in_environ()) and home is None:
        return {"preseeded": False, "reason": "gated"}
    h = home or env.get("HOME") or os.path.expanduser("~")
    home_real = os.path.realpath(h)
    if home is None and paths.in_test(env) and not _is_within(home_real, tempfile.gettempdir()):
        return {"preseeded": False, "reason": "gated"}

    xdg_state = env.get("XDG_STATE_HOME")
    if xdg_state and (home is None or _is_within(xdg_state, home_real)):
        state_base = xdg_state
    else:
        state_base = os.path.join(h, ".local", "state")
    stamp = os.path.join(state_base, "nfua", "games", "steam-shader-default-applied")
    if os.path.exists(stamp):
        return {"preseeded": False, "reason": "already_applied"}

    steam_link = os.path.join(h, ".steam", "steam")
    root_link = os.path.join(h, ".steam", "root")
    candidates = []
    for link in (steam_link, root_link):
        if os.path.isdir(link):
            rp = os.path.realpath(link)
            if rp not in candidates:
                candidates.append(rp)
    for rel in (
        (".steam", "debian-installation"),
        (".local", "share", "Steam"),
        (".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"),
    ):
        cand = os.path.join(h, *rel)
        if cand not in candidates:
            candidates.append(cand)
    for cand in candidates:
        cfg = os.path.join(cand, "config", "config.vdf")
        if os.path.isfile(cfg) or os.path.islink(cfg):
            return {"preseeded": False, "reason": "config_exists"}

    if is_flatpak:
        target_root = os.path.join(h, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam")
    elif os.path.islink(steam_link) and os.path.isdir(steam_link):
        target_root = os.path.realpath(steam_link)
    elif os.path.islink(root_link) and os.path.isdir(root_link):
        target_root = os.path.realpath(root_link)
    else:
        target_root = os.path.join(h, ".steam", "debian-installation")

    h_norm = os.path.normpath(os.path.abspath(h))
    cfg_dir = os.path.join(target_root, "config")
    # Refuse hostile symlinks escaping home on target_root, cfg_dir, or their existing ancestors
    probe = os.path.normpath(cfg_dir)
    while True:
        if os.path.islink(probe) or os.path.exists(probe):
            if not _is_within(probe, home_real):
                return {"preseeded": False, "reason": "unsafe_path"}
        if probe == h_norm or os.path.realpath(probe) == home_real or os.path.dirname(probe) == probe:
            break
        probe = os.path.dirname(probe)
    if not _is_within(target_root, home_real):
        return {"preseeded": False, "reason": "unsafe_path"}

    cfg_path = os.path.join(cfg_dir, "config.vdf")
    if os.path.lexists(cfg_path):
        return {"preseeded": False, "reason": "config_exists"}

    os.makedirs(cfg_dir, mode=0o755, exist_ok=True)
    _atomic_write_bytes(cfg_path, _STEAM_SHADER_VDF.encode("utf-8"), 0o600)
    stamp_data = json.dumps(
        {
            "format": 1,
            "applied_at": int(time.time()),
            "source": "preseed",
            "disable_shader_cache": "1",
            "enable_background_processing": "0",
        },
        indent=2,
    ).encode("utf-8") + b"\n"
    _atomic_write_bytes(stamp, stamp_data, 0o644)
    return {"preseeded": True, "config_path": cfg_path, "stamp_path": stamp}


def is_steam_first_launch(home=None):
    """True when Steam has not finished its first-time client bootstrap yet."""
    h = _home(home)
    return not os.path.exists(os.path.join(h, ".steam", "debian-installation", "steamrt64"))


def _env_val(name, env=None, default=None):
    if env is not None and name in env:
        return env[name]
    return os.environ.get(name, default)


def _systemd_run_bin(env=None):
    path = _env_val("PATH", env=env)
    return shutil.which("systemd-run", path=path)


def _can_use_systemd_run(env=None):
    """True when systemd-run --user can safely launch detached apps into the real session or a test fake."""
    if paths.test_env("NFUA_INSTALL_NO_SYSTEMD_RUN") or (env and paths.test_env("NFUA_INSTALL_NO_SYSTEMD_RUN", environ=env)):
        return False
    sd_bin = _systemd_run_bin(env)
    if not sd_bin:
        return False
    if paths.test_env("NFUA_INSTALL_TEST_SYSTEMD_RUN", environ=env) == "1":
        real_sd = os.path.realpath(sd_bin)
        return not real_sd.startswith(("/usr/", "/bin/", "/sbin/"))
    markers = ("NFUA_INSTALL_ROOT", "NFUA_TEST", "PYTEST_CURRENT_TEST", "NFUA_COMMON_RESTART_TEST") + tuple(paths.MARKERS)
    for marker in markers:
        if os.environ.get(marker) or (env and env.get(marker)):
            return False
    runtime_dir = "/run/user/%d" % os.getuid()
    if os.environ.get("XDG_RUNTIME_DIR", runtime_dir) != runtime_dir:
        return False
    if env is not None and env.get("XDG_RUNTIME_DIR", runtime_dir) != runtime_dir:
        return False
    return os.path.exists(os.path.join(runtime_dir, "systemd", "private"))


def _double_fork_exec(argv, env=None):
    """Launch argv detached via sh + setsid and immediately reap the shell wrapper so zero zombies remain."""
    cmd_argv = [str(a) for a in argv]
    if not cmd_argv:
        return False
    try:
        r = subprocess.run(
            ["/bin/sh", "-c", '"$@" </dev/null >/dev/null 2>&1 &', "_"] + cmd_argv,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            timeout=5,
            check=False,
        )
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def spawn_detached(argv, env=None):
    """Start argv detached from this process via systemd-run --user (when safe), else a double-fork fallback."""
    cmd_argv = [str(a) for a in (argv or ())]
    if not cmd_argv:
        return False
    if _can_use_systemd_run(env):
        sd_bin = _systemd_run_bin(env)
        if sd_bin:
            sd_cmd = [sd_bin, "--user", "--quiet", "--collect"]
            if env is not None:
                for k, v in sorted(env.items()):
                    if not k or "=" in k or "\x00" in k or v is None:
                        continue
                    sv = str(v)
                    if "\x00" in sv or "\n" in sv:
                        continue
                    if os.environ.get(k) != sv:
                        sd_cmd.append("--setenv=%s=%s" % (k, sv))
            sd_cmd.append("--")
            sd_cmd.extend(cmd_argv)
            try:
                r = subprocess.run(
                    sd_cmd,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
                if r.returncode == 0:
                    return True
            except (OSError, subprocess.SubprocessError):
                pass
    return _double_fork_exec(cmd_argv, env=env)


def notify_steam_bootstrap():
    """Asynchronously show an Action Center toast explaining Steam's ~1 min first-launch client download."""
    env = _child_env()
    notify_bin = shutil.which("notify-send", path=env.get("PATH"))
    if not notify_bin:
        return False
    return spawn_detached(
        [
            notify_bin,
            "--app-name=App Installer",
            "--icon=nfua-install",
            "Starting Steam",
            "Starting Steam \u2014 downloading first-time client files (~1 min)...",
        ],
        env=env,
    )


def _child_env():
    try:
        from nfua_common import scale
        return scale.child_env()
    except Exception:
        from nfua_common import automation
        return {k: v for k, v in os.environ.items() if not automation.is_marker(k)}


def launch_app(app_info, home=None):
    """Launch an installed app with a clean session environment; returns {launched, steam_bootstrap}."""
    if not app_info:
        return {"launched": False, "steam_bootstrap": False}
    argv = list(app_info.get("exec") or [])
    if not argv:
        return {"launched": False, "steam_bootstrap": False}
    env = _child_env()
    cmd = argv[0]
    resolved = cmd if (os.path.isfile(cmd) and os.access(cmd, os.X_OK)) else shutil.which(cmd, path=env.get("PATH"))
    if not resolved or not os.access(resolved, os.X_OK):
        return {"launched": False, "steam_bootstrap": False}
    if app_info.get("is_steam"):
        is_flatpak = (
            app_info.get("flatpak_id") == "com.valvesoftware.Steam"
            or app_info.get("pkg") == "com.valvesoftware.Steam"
        )
        try:
            preseed_steam_shader_cache(
                home=home,
                is_flatpak=is_flatpak,
            )
        except OSError:
            pass
    if not spawn_detached([resolved] + argv[1:], env=env):
        return {"launched": False, "steam_bootstrap": False}
    boot = False
    if app_info.get("is_steam") and is_steam_first_launch(home):
        notify_steam_bootstrap()
        boot = True
    return {"launched": True, "steam_bootstrap": boot}
