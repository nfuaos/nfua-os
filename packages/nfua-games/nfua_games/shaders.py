"""One-time Steam Shader Pre-Caching opt-out and Gaming Settings toggle (M-199).

Modern Mesa (RADV / Iris Xe) and NVIDIA 595 support `VK_EXT_graphics_pipeline_library`, making
Steam's slow "Processing Vulkan Shaders" screen unnecessary.

Reads and edits Steam's `config/config.vdf` under:
  "InstallConfigStore" -> "Software" -> "Valve" -> "Steam" -> "ShaderCacheManager"
    "DisableShaderCache"              "1" (off) / "0" (on)
    "EnableShaderBackgroundProcessing" "0" (off) / "1" (on)

One-time default stamp:
  $XDG_STATE_HOME/nfua/games/steam-shader-default-applied

Rules:
- The automatic opt-out runs ONLY ONCE when: the stamp does NOT exist, `config.vdf` exists and has
  completed initial setup (`InstallConfigStore/Software/Valve/Steam`), AND Steam is NOT running.
- Once the stamp exists (or after the user toggles the setting explicitly), `apply_default_once()`
  NEVER overrides the user's choice.
- Never modifies `config.vdf` while Steam is running, in an automation / read-only session, or in a
  test harness outside `$NFUA_GAMES_FENCE`.
"""
import os
import tempfile
import time

from nfua_common import config, paths

from . import SHORT, launch, steam, vdf, vdfedit

STEAM_PATH = ("InstallConfigStore", "Software", "Valve", "Steam")
MANAGER_KEY = "ShaderCacheManager"
STAMP_NAME = "steam-shader-default-applied"


def stamp_path(environ=None):
    """Path to the one-time opt-out stamp under `$XDG_STATE_HOME/nfua/games/`."""
    return paths.app_dir("state", SHORT, STAMP_NAME, environ=environ)


def config_path(environ=None):
    """Path to Steam's `config/config.vdf`, or None when no Steam root exists."""
    env = os.environ if environ is None else environ
    sroot = steam.root(env)
    if sroot:
        cfg = os.path.join(sroot, "config", "config.vdf")
        if os.path.isfile(cfg) or env.get("NFUA_GAMES_STEAM_ROOT") is not None:
            return cfg
    if env.get("NFUA_GAMES_STEAM_ROOT") is None:
        home = env.get("HOME") or os.path.expanduser("~")
        for rel in steam.STEAM_ROOTS:
            d = os.path.join(home, rel)
            if os.path.isfile(os.path.join(d, "config", "config.vdf")):
                return os.path.join(os.path.realpath(d), "config", "config.vdf")
    return os.path.join(sroot, "config", "config.vdf") if sroot else None


def _gate_write(path, environ=None):
    why = launch.gate(environ)
    if why:
        raise launch.Refused(why)
    if paths.in_test(environ):
        env = os.environ if environ is None else environ
        fence = env.get("NFUA_GAMES_FENCE")
        if not fence or not (os.path.realpath(path) + os.sep).startswith(os.path.realpath(fence) + os.sep):
            raise launch.Refused("test harness: %s is outside $NFUA_GAMES_FENCE, never written" % path)


def read_config(environ=None):
    """Read-only snapshot of Steam shader pre-caching state from `config.vdf`."""
    cfg = config_path(environ)
    stamp = stamp_path(environ)
    available = False
    enabled = None
    dsc = None
    ebp = None
    if cfg and os.path.isfile(cfg):
        data = vdf.load(cfg)
        steam_blk = vdf.get(data, *STEAM_PATH)
        if isinstance(steam_blk, dict):
            available = True
            mgr = vdf.get(steam_blk, MANAGER_KEY, default={})
            if isinstance(mgr, dict):
                raw_dsc = vdf.get(mgr, "DisableShaderCache")
                raw_ebp = vdf.get(mgr, "EnableShaderBackgroundProcessing")
                dsc = None if raw_dsc is None else str(raw_dsc)
                ebp = None if raw_ebp is None else str(raw_ebp)
            enabled = (dsc or "").strip() != "1"
    return {
        "available": available,
        "config_path": cfg or "",
        "enabled": enabled,
        "disable_shader_cache": dsc,
        "enable_background_processing": ebp,
        "stamp_applied": os.path.isfile(stamp),
        "stamp_path": stamp,
        "steam_running": steam.steam_running(),
    }


def is_enabled(environ=None):
    """True when Shader Pre-Caching is on, False when off, None when `config.vdf` is unavailable."""
    return read_config(environ)["enabled"]


def _write_temp(directory, prefix, data, mode):
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=prefix)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as f:
            fd = -1
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
        raise
    return tmp


def _ensure_backup(cfg, orig_raw):
    bak = cfg + ".nfua-games.bak"
    if os.path.exists(bak):
        return bak
    tmp = _write_temp(os.path.dirname(cfg), ".config.vdf.nfua-bak-", orig_raw, 0o600)
    try:
        if not os.path.exists(bak):
            os.replace(tmp, bak)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
    return bak


def _atomic_write_vdf(path, raw, before_stat, steam_check=None, orig_raw=None):
    path = os.path.realpath(path)
    st = os.stat(path)
    if (st.st_size, st.st_mtime_ns) != before_stat:
        raise launch.Refused("%s changed while it was being edited (Steam running?): nothing written" % path)
    tmp = _write_temp(os.path.dirname(path), ".config.vdf.nfua-", raw, st.st_mode & 0o7777)
    try:
        check = steam.steam_running if steam_check is None else steam_check
        if check():
            raise launch.Refused("Steam started while %s was being written: nothing written" % path)
        st_now = os.stat(path)
        if (st_now.st_size, st_now.st_mtime_ns) != before_stat:
            raise launch.Refused("%s changed while it was being edited (Steam running?): nothing written" % path)
        if orig_raw is not None:
            _ensure_backup(path, orig_raw)
        os.replace(tmp, path)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_config(cfg, enabled, environ=None, steam_check=None):
    cfg = os.path.realpath(cfg)
    _gate_write(cfg, environ)
    with open(cfg, "rb") as fh:
        raw = fh.read()
    st = os.stat(cfg)
    doc = vdfedit.Doc(raw)
    steam_blk = doc.find(*STEAM_PATH)
    if steam_blk is None:
        raise launch.Refused("Steam config.vdf has not completed initial setup.")
    mgr = steam_blk.block(MANAGER_KEY)
    if mgr is None:
        mgr = doc.add_block(steam_blk, MANAGER_KEY)
    dsc, ebp = ("0", "1") if enabled else ("1", "0")
    doc.set_value(mgr, "DisableShaderCache", dsc)
    doc.set_value(mgr, "EnableShaderBackgroundProcessing", ebp)
    new = doc.result()
    if new != raw:
        _atomic_write_vdf(cfg, new, (st.st_size, st.st_mtime_ns), steam_check=steam_check, orig_raw=raw)
        return True
    return False


def _write_stamp(stamp, payload):
    config.atomic_write(stamp, payload)


def apply_default_once(environ=None):
    """Apply the one-time Shader Pre-Caching opt-out when safe; returns a status dict."""
    why = launch.gate(environ)
    if why:
        return {"applied": False, "reason": "gated", "detail": why}
    stamp = stamp_path(environ)
    if os.path.isfile(stamp):
        return {"applied": False, "reason": "already_applied", "stamp_path": stamp}
    cfg = config_path(environ)
    if not cfg or not os.path.isfile(cfg):
        return {"applied": False, "reason": "no_config"}
    if steam.steam_running():
        return {"applied": False, "reason": "steam_running"}
    try:
        with open(cfg, "rb") as fh:
            raw = fh.read(vdf.MAX_BYTES + 1)
    except OSError as e:
        return {"applied": False, "reason": "unreadable", "detail": str(e)}
    if len(raw) > vdf.MAX_BYTES or vdfedit.Doc(raw).find(*STEAM_PATH) is None:
        return {"applied": False, "reason": "incomplete_config"}
    changed = _write_config(cfg, False, environ=environ)
    _write_stamp(stamp, {
        "format": 1,
        "applied_at": int(time.time()),
        "disable_shader_cache": "1",
        "enable_background_processing": "0",
    })
    return {"applied": True, "changed": changed, "config_path": cfg, "stamp_path": stamp}


def set_enabled(enabled, environ=None, close=False, reopen=False):
    """Explicitly enable or disable Steam Shader Pre-Caching (used by Settings / CLI)."""
    from . import steamopts
    why = launch.gate(environ)
    if why:
        raise launch.Refused(why)
    cfg = config_path(environ)
    if not cfg or not os.path.isfile(cfg):
        raise launch.Refused("Steam config.vdf was not found.")
    closed = False
    if steam.steam_running():
        if not close:
            raise launch.Refused("Steam is running: close Steam before changing shader pre-caching.")
        if steam.running_appids():
            raise steamopts.GameRunning("A Steam game is running, so Steam is not closed now.")
        if not steamopts.close_steam():
            raise launch.Refused("Steam did not close in time: nothing written.")
        closed = True
    changed = _write_config(cfg, bool(enabled), environ=environ)
    stamp = stamp_path(environ)
    if not os.path.isfile(stamp):
        _write_stamp(stamp, {"format": 1, "applied_at": int(time.time()), "source": "user"})
    reopened = False
    if closed and reopen:
        argv = [launch.steam_cmd(), "-silent"]
        if not launch.fenced(argv, environ):
            from nfua_common import restart, scale
            env = dict(os.environ if environ is None else environ) if paths.in_test(environ) else scale.child_env()
            restart.start_detached(argv, env)
            reopened = True
    out = read_config(environ)
    out["changed"] = changed
    out["steam_closed"] = closed
    out["steam_reopened"] = reopened
    return out
