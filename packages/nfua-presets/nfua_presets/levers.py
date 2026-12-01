"""The five things a preset may set, each with: what it is now, what a value would do (plan, in
plain words, and WHEN it takes effect), and doing it.

    gamemode    True / False       Game Mode's own command (--on / --off)                   now
    fps_cap     0 (no cap) / N / "auto" (refresh rate - 3)
                                   Proton / DXVK / VKD3D: GE-Proton user_settings.py        games started from now on
                                   MangoHud.conf fps_limit (MangoHud re-reads its file)     now, in games that read it
    vsync       True / False       DXVK_CONFIG (dxgi.syncInterval, d3d9.presentInterval) in
                                   user_settings.py; MangoHud vsync / gl_vsync;
                                   OpenGL per-game in launch wrapper environment (gpu.py):
                                   NVIDIA __GL_SYNC_TO_VBLANK 1/0, Mesa vblank_mode 3/0,
                                   both on a hybrid PC (never written to environment.d)  games started from now on
    gpu_watts   N                  the Settings app's root helper io.github.nfuaos.Gpu1     now (password)
                                   only with an NVIDIA card on NVIDIA's driver, else "not on this GPU"
    power_plan  name               Power Options' command (--plan NAME)                     now
    compositor  True / False       xfwm4's compositor key through xfwm.py (xfconf)         now
    window_effects                 beauty.py (Max beauty prototype; a separate, removable part)

environment.d never gets DXVK_FRAME_RATE / VKD3D_FRAME_RATE / DXVK_CONFIG (ENVD_NEVER): it is read
once at sign-in, the whole session (Steam included) inherits the value, and Proton keeps an
inherited variable over user_settings.py, so every later preset would be ignored until the next
sign-in. A preset removes those lines from proton-fps-limit.conf and Normal never puts them back.
Only the OpenGL sync variable stays there (no per-game file for OpenGL). A cap or DXVK_CONFIG that
Steam or the desktop session already carries (inherited_env) is named in the plan and the result.

Never touched by any preset: G-SYNC / VRR. The compositor is switched only by applying a preset
(the user's own click or command), never by an automation session (fence.gate) or a test (stand-in).
"""
import glob
import json
import os
import re
import subprocess

from nfua_common import automation, paths
from nfua_presets import fence, gpu, kvfile, xfwm

try:
    from nfua_presets import beauty
except ImportError:                       # Max beauty dropped: no window_effects setting
    beauty = None

SETTINGS = ("compositor",) + ((beauty.SETTING,) if beauty else ()) + \
    ("gamemode_cpu", "gamemode", "fps_cap", "vsync", "gpu_watts", "power_plan")
# settings that a preset leaving them "as is" puts back to Normal's value when the preset in
# force before had set them (leaving Max beauty restores the window look)
LEAVE_RESTORES = ("compositor",) + ((beauty.SETTING,) if beauty else ())
CPU_MODES = ("auto", "manual", "off")
CPU_TITLES = {"auto": "automatic split", "manual": "your CPU map", "off": "no split"}
TITLES = {"compositor": "Compositor", "gamemode_cpu": "Game Mode CPUs", "gamemode": "Game Mode", "fps_cap": "Frame cap", "vsync": "V-Sync",
          "gpu_watts": "GPU power limit", "power_plan": "Power plan"}
if beauty:
    TITLES[beauty.SETTING] = beauty.TITLE
PLAN_TITLES = {"balanced": "Balanced", "power-saver": "Power saver", "performance": "High performance"}

WHEN_NOW = "now"
WHEN_GAMES = "games started from now on"
WHEN_LIVE_MH = "now, in games running with MangoHud that read its config file"
WHEN_SIGNIN = "programs started after the next sign-in"
NOT_YET = "not available yet"
NOT_GPU = "not on this GPU"
GL_NVIDIA = "__GL_SYNC_TO_VBLANK"
GL_MESA = "vblank_mode"
WHEN_GM_ON = "the next time Game Mode turns on"

ENVD_NAME = "proton-fps-limit.conf"
ENVD_NEVER = ("DXVK_FRAME_RATE", "VKD3D_FRAME_RATE", "DXVK_CONFIG")   # never in environment.d (see above)
ENVD_RETIRE = ENVD_NEVER + (GL_NVIDIA, GL_MESA)                      # P1-28: OpenGL V-Sync is per-game, never session-wide
INHERIT_FROM = {"steam": "Steam", "xfce4-session": "the desktop"}     # /proc comm -> who carries it
STEAM_ROOTS = (".steam/root", ".steam/steam", ".local/share/Steam",
               ".var/app/com.valvesoftware.Steam/data/Steam")


SHORT_WHEN = {WHEN_NOW: "now", WHEN_GM_ON: "when Game Mode turns on", WHEN_GAMES + " (Proton)": "Proton games: next start",
              WHEN_LIVE_MH: "MangoHud: live", WHEN_GAMES + " (MangoHud)": "MangoHud: next start",
              WHEN_GAMES + " (launch wrapper)": "OpenGL games: per-game wrapper",
              WHEN_SIGNIN + " (environment.d)": "environment.d: after sign-in"}


def short_when(texts):
    """The when-texts of a plan in a few words each (editor, wheel)."""
    out = []
    for w in texts:
        out.append(SHORT_WHEN.get(w) or (w.split(" (")[0] if w.startswith(WHEN_NOW) else w))
    return " · ".join(out)


class Ctx:
    """Where things are, and how programs are run (tests point everything into their fence)."""

    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)
        self.home = self.env.get("HOME") or os.path.expanduser("~")
        self.config_home = self.env.get("XDG_CONFIG_HOME") or os.path.join(self.home, ".config")
        self._cache = {}
        self._cards = None

    # -- graphics cards (read once; forget() keeps them) -----------------------------------------
    def gpu_cards(self):
        if self._cards is None:
            self._cards = gpu.cards(self.env)
        return self._cards

    def gpu_kind(self):
        return gpu.kind(self.gpu_cards())

    def has_nvidia(self):
        return bool(gpu.nvidia(gpu.usable(self.gpu_cards())))

    def gl_sync_keys(self):
        """The OpenGL V-Sync variables environment.d gets: NVIDIA's for a card on NVIDIA's driver,
        Mesa's for any other usable card (or none at all: software / virtual = Mesa)."""
        u = gpu.usable(self.gpu_cards())
        keys = []
        if gpu.nvidia(u):
            keys.append(GL_NVIDIA)
        if not u or len(gpu.nvidia(u)) < len(u):
            keys.append(GL_MESA)
        return keys

    def render_card(self):
        """(card, why) of the card that renders games (a running game's own card first)."""
        pids = []
        if len(gpu.usable(self.gpu_cards())) > 1:
            st = gamemode_status(self) or {}
            pids = [p for p in (st.get("game_pids") or []) if str(p).isdigit()]
        return gpu.render_card(self.gpu_cards(), pids, self.env)

    # -- programs ------------------------------------------------------------------------------
    def command(self, app):
        from nfua_common import apps
        p = apps.command(app, environ=self.env)
        if p and fence.in_harness(self.env):
            try:
                fence.check_command(p, self.env)
            except fence.Refused:
                return None
        return p

    def run(self, argv, timeout=20):
        fence.check_command(argv[0], self.env)
        env = {k: v for k, v in self.env.items() if not automation.is_marker(k)}
        try:
            p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env,
                               stdin=subprocess.DEVNULL)
            return p.returncode, p.stdout, p.stderr
        except (OSError, subprocess.TimeoutExpired) as e:
            return 127, "", str(e)

    def run_json(self, argv, timeout=20):
        key = tuple(argv)
        if key in self._cache:
            return self._cache[key]
        rc, out, err = self.run(argv, timeout)
        try:
            val = json.loads(out) if rc == 0 else None
        except ValueError:
            val = None
        self._cache[key] = val
        return val

    def forget(self):
        self._cache.clear()

    # -- files ---------------------------------------------------------------------------------
    def envd_file(self):
        return os.path.join(self.config_home, "environment.d", ENVD_NAME)

    def mangohud_file(self):
        return os.path.join(self.config_home, "MangoHud", "MangoHud.conf")

    def proton_files(self):
        """Every compatibility tool's user_settings.py with a user_settings dict (one per real file)."""
        seen, out = set(), []
        for r in STEAM_ROOTS:
            for p in sorted(glob.glob(os.path.join(self.home, r, "compatibilitytools.d", "*", "user_settings.py"))):
                real = os.path.realpath(p)
                if real in seen:
                    continue
                seen.add(real)
                try:
                    with open(real, encoding="utf-8") as f:
                        if not any(re.match(r"^\s*user_settings\s*=\s*\{", l) for l in f):
                            continue
                except OSError:
                    continue
                out.append(real)
        return out

    def file_targets(self):
        """[(path, form, kind)] of the files the frame cap and V-Sync write."""
        t = [(self.envd_file(), "env", "envd")]
        t += [(p, "py", "proton") for p in self.proton_files()]
        t.append((self.mangohud_file(), "env", "mangohud"))
        return t

    # -- display -------------------------------------------------------------------------------
    def refresh(self):
        """Refresh rate of the main screen in Hz (int), or None."""
        if "refresh" in self._cache:
            return self._cache["refresh"]
        val = None
        given = self.env.get("NFUA_PRESETS_REFRESH")
        if given:
            try:
                val = int(round(float(given)))
            except ValueError:
                val = None
        elif self.env.get("DISPLAY"):
            try:
                out = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=5,
                                     env={k: v for k, v in self.env.items() if not automation.is_marker(k)}).stdout
                primary = None
                for block in re.split(r"\n(?=\S)", out):
                    m = re.search(r"(\d+\.\d+)\*", block)
                    if m and " connected" in block.split("\n")[0]:
                        if " primary " in block.split("\n")[0] or primary is None:
                            primary = float(m.group(1))
                val = int(round(primary)) if primary else None
            except (OSError, subprocess.TimeoutExpired):
                val = None
        self._cache["refresh"] = val
        return val

    def vrr_active(self):
        """True only when variable refresh (Adaptive Sync / FreeSync / G-SYNC) is active/supported
        on the primary display (read-only; never modifies display or driver settings)."""
        if "vrr" in self._cache:
            return self._cache["vrr"]
        val = False
        given = paths.test_env("NFUA_PRESETS_VRR", environ=self.env)
        if not given and fence.in_harness(self.env):
            given = self.env.get("NFUA_PRESETS_VRR") or ""
        if given:
            low = given.strip().lower()
            if low in ("1", "true", "on", "yes"):
                val = True
            elif low in ("0", "false", "off", "no"):
                val = False
            self._cache["vrr"] = val
            return val

        # 1. On NVIDIA X11: check read-only `gsync status` (G-SYNC: on vs off)
        if self.has_nvidia() and self.env.get("DISPLAY"):
            import shutil
            gs_cmd = self.command("gsync") or shutil.which("gsync")
            if gs_cmd and not fence.in_harness(self.env):
                rc, out, _e = self.run([gs_cmd, "status"], timeout=5)
                if rc == 0 and out:
                    if "G-SYNC: on" in out:
                        self._cache["vrr"] = True
                        return True
                    if "G-SYNC: off" in out:
                        self._cache["vrr"] = False
                        return False

        # 2. Check XRandR connected output vrr_capable property (Mesa / modesetting)
        if self.env.get("DISPLAY"):
            try:
                out = subprocess.run(["xrandr", "--current", "--prop"], capture_output=True, text=True, timeout=5,
                                     env={k: v for k, v in self.env.items() if not automation.is_marker(k)}).stdout
                for block in re.split(r"\n(?=\S)", out):
                    head = block.split("\n", 1)[0]
                    if " connected" in head and re.search(r"\bvrr_capable:\s*1\b", block):
                        val = True
                        break
            except (OSError, subprocess.TimeoutExpired):
                pass

        # 3. Sysfs fallback (DRM connector vrr_capable) under NFUA_GPU_ROOT / NFUA_SYSROOT / /
        if not val and not self.has_nvidia():
            sys_root = self.env.get("NFUA_GPU_ROOT") or self.env.get("NFUA_SYSROOT") or "/"
            drm_dir = os.path.join(sys_root, "sys", "class", "drm")
            for p in sorted(glob.glob(os.path.join(drm_dir, "card*-*", "vrr_capable"))):
                try:
                    if open(p, encoding="utf-8").read().strip() == "1":
                        val = True
                        break
                except OSError:
                    continue

        self._cache["vrr"] = val
        return val

    # -- Steam's own environment ---------------------------------------------------------------
    def inherited_env(self):
        """{who: {var: value}} of the frame-cap / sync variables (ENVD_NEVER) a running Steam or the
        desktop session carries (they win over user_settings.py for every game started from it).
        WHO = "Steam" / "the desktop"."""
        if "inherited" in self._cache:
            return self._cache["inherited"]
        proc = self.env.get("NFUA_PRESETS_PROC")
        if not proc:
            if fence.in_harness(self.env):
                self._cache["inherited"] = {}
                return {}
            proc = "/proc"
        found = {}
        uid = os.getuid()
        try:
            pids = [p for p in os.listdir(proc) if p.isdigit()]
        except OSError:
            self._cache["inherited"] = {}
            return {}
        for pid in sorted(pids, key=int):
            d = os.path.join(proc, pid)
            try:
                with open(os.path.join(d, "comm")) as f:
                    who = INHERIT_FROM.get(f.read().strip())
                if not who:
                    continue
                if os.stat(d).st_uid != uid:
                    continue
                with open(os.path.join(d, "environ"), "rb") as f:
                    raw = f.read().split(b"\0")
            except OSError:
                continue
            for item in raw:
                k, _, v = item.decode("utf-8", "replace").partition("=")
                if k in ENVD_NEVER:
                    found.setdefault(who, {})[k] = v
        self._cache["inherited"] = found
        return found


CAP_DXVK_OPTIONS = ("dxgi.maxFrameRate", "d3d9.maxFrameRate")


def cap_vars(env):
    """[(name, value)] of every frame cap in ENV: DXVK_FRAME_RATE, VKD3D_FRAME_RATE and DXVK_CONFIG's
    dxgi.maxFrameRate / d3d9.maxFrameRate (named "DXVK_CONFIG dxgi.maxFrameRate")."""
    out = [(k, env[k].strip()) for k in ("DXVK_FRAME_RATE", "VKD3D_FRAME_RATE") if k in env]
    for item in (env.get("DXVK_CONFIG") or "").split(";"):
        k, sep, v = item.partition("=")
        if sep and k.strip() in CAP_DXVK_OPTIONS:
            out.append(("DXVK_CONFIG " + k.strip(), v.strip()))
    return out


def override_note(setting, value, ctx):
    """The plain warning when Steam or the desktop carries an inherited variable that beats the
    preset's SETTING=VALUE for Proton games, else None."""
    inh = ctx.inherited_env()
    if setting == "fps_cap":
        want = str(cap_value(value, ctx))
        bad, names, old = {}, [], None
        for who, e in inh.items():
            for name, v in cap_vars(e):
                if v != want:
                    bad[who] = e
                    old = old if old is not None else v
                    if name not in names:
                        names.append(name)
        if not bad:
            return None
        what = ("an old frame cap of %s" % old) if old not in ("", "0") else "an old 'no frame cap'"
        what += " (%s)" % ", ".join(names)
        thing = "cap"
    elif setting == "vsync":
        on = "1" if value else "0"
        bad = {who: e for who, e in inh.items() if "DXVK_CONFIG" in e and
               kvfile.merge_dxvk(e["DXVK_CONFIG"], {"dxgi.syncInterval": on, "d3d9.presentInterval": on})
               != e["DXVK_CONFIG"]}
        if not bad:
            return None
        what, thing = "an old DXVK_CONFIG (V-Sync)", "V-Sync"
    else:
        return None
    who = " and ".join(w for w in INHERIT_FROM.values() if w in bad)
    who = who[0].upper() + who[1:]
    if "the desktop" in bad:
        fix = "sign out and in once (restarting Steam alone does not help: it inherits it from the desktop)"
    else:
        fix = "restart Steam"
    return "%s still carr%s %s from the last sign-in: %s for the preset's %s to apply" % (
        who, "y" if len(bad) > 1 else "ies", what, fix, thing)


# ---------------------------------------------------------------------------------------------
def auto_cap_for_hz(hz, vrr=None):
    """Safe game FPS cap for refresh rate HZ: Hz - 3 when VRR is active/assumed, 0 when VRR is False."""
    if vrr is False:
        return 0
    if not hz or hz <= 0:
        return None
    return max(1, min(1000, int(round(hz)) - 3))


def cap_value(value, ctx):
    """The number a fps_cap value means (0 = no cap) or None when 'auto' has no refresh rate."""
    if value == "auto":
        if not ctx.vrr_active():
            return 0
        return auto_cap_for_hz(ctx.refresh(), vrr=True)
    return int(value)


def sync_fps_to_hz(hz=None, ctx=None, plan_only=False, force=False):
    """Update Proton/DXVK/VKD3D/MangoHud frame cap when auto_fps_sync is enabled or an auto-cap
    preset is active (M-58). Uses Hz - 3 only when VRR is active; 0 (no cap) on fixed refresh."""
    from nfua_common import config
    from nfua_presets import store
    ctx = ctx or Ctx()
    if hz is not None:
        try:
            hz_val = int(round(float(hz)))
        except (TypeError, ValueError):
            return {"ok": False, "synced": False, "reason": "invalid refresh rate %r" % (hz,)}
    else:
        hz_val = ctx.refresh()
    if not hz_val or hz_val <= 0:
        return {"ok": False, "synced": False, "reason": "display refresh rate is not known"}
    cfg = config.read(store.settings_path())
    st = store.read_state()
    auto_on = bool(isinstance(cfg, dict) and cfg.get("auto_fps_sync") is True)
    preset_auto = (st.get("active_settings") or {}).get("fps_cap") == "auto"
    if not (auto_on or preset_auto or force):
        return {"ok": True, "synced": False, "skipped": True,
                "reason": "auto FPS sync is disabled", "hz": hz_val}
    vrr = ctx.vrr_active()
    cap = auto_cap_for_hz(hz_val, vrr=vrr)
    targets = [(p, form, kind) for p, form, kind in ctx.file_targets()
               if (form != "py" or os.path.isfile(p)) and (kind != "envd" or os.path.isfile(p))]
    gate_why = fence.gate(ctx.env)
    if plan_only:
        return {"ok": True, "plan": True, "synced": False, "hz": hz_val, "vrr": vrr, "fps_cap": cap,
                "auto_fps_sync": auto_on, "preset_auto": preset_auto, "gate": gate_why,
                "targets": [p for p, _f, _k in targets]}
    if gate_why:
        return {"ok": False, "synced": False, "hz": hz_val, "vrr": vrr, "fps_cap": cap, "refused": gate_why}
    changed = []
    for path, form, kind in targets:
        cur = kvfile.read(path, form)
        keys = file_keys("fps_cap", cap, kind, cur, ctx)
        if keys and kvfile.update(path, form, keys):
            changed.append(path)
    return {"ok": True, "synced": True, "hz": hz_val, "vrr": vrr, "fps_cap": cap, "files": changed}


def file_keys(setting, value, kind, current, ctx=None):
    """{key: new value} for one file; CURRENT = the file's keys now (for DXVK_CONFIG merging);
    CTX decides the OpenGL key(s) by card. environment.d never gets cap or V-Sync keys (P1-28)."""
    if setting == "fps_cap":
        n = str(value)
        if kind == "mangohud":
            return {"fps_limit": n}
        if kind == "envd":
            return {k: None for k in ENVD_RETIRE if k in current}
        return {"DXVK_FRAME_RATE": n, "VKD3D_FRAME_RATE": n}
    if setting == "vsync":
        on = "1" if value else "0"
        if kind == "mangohud":
            return {"vsync": "3" if value else "1", "gl_vsync": on}
        if kind == "envd":
            return {k: None for k in ENVD_RETIRE if k in current}
        keys = {"DXVK_CONFIG": kvfile.merge_dxvk(current.get("DXVK_CONFIG"),
                                                 {"dxgi.syncInterval": on, "d3d9.presentInterval": on})}
        return keys
    return {}


def game_env(ctx=None, state=None):
    """Per-game launch wrapper environment variables for the active preset (P1-28).
    Returns {var: value} for OpenGL V-Sync without polluting session-wide environment.d."""
    from nfua_presets import store
    ctx = ctx or Ctx()
    state = store.read_state() if state is None else state
    active = state.get("active_settings") or {}
    vs = active.get("vsync")
    if vs is None:
        return {}
    out = {}
    for k in ctx.gl_sync_keys():
        out[k] = ("1" if vs else "0") if k == GL_NVIDIA else ("3" if vs else "0")
    return out


WHEN_BY_KIND = {"envd": WHEN_SIGNIN, "proton": WHEN_GAMES, "mangohud": WHEN_LIVE_MH}


def describe(setting, value, ctx=None):
    """Short words for a value, as on a slice."""
    if value is None:
        return "left as is"
    if setting in ("gamemode", "compositor"):
        return "on" if value else "off"
    if beauty and setting == beauty.SETTING:
        return beauty.describe(value)
    if setting == "gamemode_cpu":
        return CPU_TITLES.get(value, value)
    if setting == "vsync":
        return "on" if value else "off"
    if setting == "fps_cap":
        if value == "auto":
            if ctx is not None and not ctx.vrr_active():
                return "no cap (VRR off)"
            n = cap_value(value, ctx) if ctx else None
            return "refresh rate - 3" + (" (%d)" % n if n else "")
        return "no cap" if int(value) == 0 else "%d FPS" % int(value)
    if setting == "gpu_watts":
        return "%d W" % int(value)
    if setting == "power_plan":
        return PLAN_TITLES.get(value, value)
    return str(value)


def _pid_alive(pid, proc_root):
    try:
        p = int(pid)
    except (TypeError, ValueError):
        return False
    if p <= 0:
        return False
    return os.path.isdir(os.path.join(proc_root, str(p)))


def game_running(ctx, state=None):
    """True when any game process is currently running (independent of Game Mode on/off, P0-7)."""
    gs = gamemode_status(ctx)
    if gs and (gs.get("game_running") or gs.get("game_pids")):
        return True
    proc_root = ctx.env.get("NFUA_PRESETS_PROC") or "/proc"
    if state is None:
        from nfua_presets import store
        state = store.read_state()
    sessions = state.get("active_sessions") or {}
    if proc_root:
        for s in sessions.values():
            if isinstance(s, dict) and _pid_alive(s.get("pid"), proc_root):
                return True
        if not fence.in_harness(ctx.env):
            from nfua_common import paths as _paths
            try:
                run_file = _paths.state_dir("games", "running.json", environ=ctx.env)
                if os.path.isfile(run_file):
                    data = json.load(open(run_file, encoding="utf-8"))
                    if isinstance(data, dict):
                        for entry in data.values():
                            if isinstance(entry, dict) and _pid_alive(entry.get("pid"), proc_root):
                                return True
            except (OSError, ValueError):
                pass
    elif sessions:
        return True
    return False


# ---- Game Mode -------------------------------------------------------------------------------
def gamemode_status(ctx):
    """Game Mode's --status (dict: on, since, game_running, ...) or None."""
    cmd = ctx.command("nfua-gamemode")
    if not cmd:
        return None
    st = ctx.run_json([cmd, "--status"])
    return st if isinstance(st, dict) else None


def gamemode_now(ctx):
    st = gamemode_status(ctx)
    return bool(st.get("on")) if st is not None else None


def gamemode_set(ctx, on):
    cmd = ctx.command("nfua-gamemode")
    if not cmd:
        return False, "Game Mode is not installed"
    rc, out, err = ctx.run([cmd, "--on" if on else "--off"], timeout=30)
    ctx.forget()
    return rc == 0, (err or out).strip()[-300:] or ("Game Mode %s" % ("on" if on else "off"))


def gamemode_cpu_now(ctx):
    cmd = ctx.command("nfua-gamemode")
    if not cmd:
        return None
    v = ctx.run_json([cmd, "--get", "cpu_mode"])
    return v if v in CPU_MODES else None


def gamemode_cpu_set(ctx, mode):
    cmd = ctx.command("nfua-gamemode")
    if not cmd:
        return False, "Game Mode is not installed"
    rc, out, err = ctx.run([cmd, "--set", "cpu_mode=%s" % mode], timeout=30)
    ctx.forget()
    if rc != 0:
        return False, (err or out).strip()[-200:] or "Game Mode refused the CPU choice"
    try:
        note = json.loads(out).get("note") or ""
    except ValueError:
        note = ""
    return True, "Game Mode CPUs: %s%s" % (CPU_TITLES.get(mode, mode), " (%s)" % note if note else "")


# ---- power plan ------------------------------------------------------------------------------
def power_info(ctx):
    cmd = ctx.command("nfua-power")
    if not cmd:
        return None
    st = ctx.run_json([cmd, "--plan"])
    return st if isinstance(st, dict) else None


def power_now(ctx):
    st = power_info(ctx)
    return st.get("active") if st else None


def power_set(ctx, name):
    cmd = ctx.command("nfua-power")
    if not cmd:
        return False, "Power Options is not installed"
    st = power_info(ctx) or {}
    if name not in (st.get("offered") or []):
        return False, "%s is not offered on this PC" % PLAN_TITLES.get(name, name)
    rc, out, err = ctx.run([cmd, "--plan", name], timeout=30)
    ctx.forget()
    return rc == 0, (err or out).strip()[-300:] or PLAN_TITLES.get(name, name)


# ---- GPU power limit -------------------------------------------------------------------------
GPU_NAME = "io.github.nfuaos.Gpu1"
GPU_PATH = "/io/github/nfuaos/Gpu1"


def _gpu_conn(ctx):
    from gi.repository import Gio
    addr = ctx.env.get("NFUA_PRESETS_GPU_BUS")
    if addr:
        return Gio.DBusConnection.new_for_address_sync(
            addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)
    if fence.in_harness(ctx.env):
        return None                     # tests never ask the real system bus
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def gpu_info(ctx):
    """The helper's GetInfo answer (dict) or None when the helper is not there (or the PC has no
    NVIDIA card on NVIDIA's driver: the helper is never asked then)."""
    if "gpu" in ctx._cache:
        return ctx._cache["gpu"]
    info = None
    if not ctx.has_nvidia():
        ctx._cache["gpu"] = None
        return None
    try:
        from gi.repository import GLib
        c = _gpu_conn(ctx)
        if c is not None:
            names = c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "ListActivatableNames", None, None, 0, 3000, None).unpack()[0]
            owned = c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "NameHasOwner", GLib.Variant("(s)", (GPU_NAME,)), None, 0, 3000, None).unpack()[0]
            if GPU_NAME in names or owned:
                r = c.call_sync(GPU_NAME, GPU_PATH, GPU_NAME, "GetInfo", None, None, 0, 10000, None)
                info = json.loads(r.unpack()[0])
    except Exception:
        info = None
    ctx._cache["gpu"] = info
    return info


def gpu_now(ctx):
    info = gpu_info(ctx)
    try:
        return int(round(float(info["limits"]["current"])))
    except (TypeError, KeyError, ValueError):
        return None


def gpu_set(ctx, watts):
    if not ctx.has_nvidia():
        return False, "GPU power limit: " + NOT_GPU
    info = gpu_info(ctx)
    if info is None:
        return False, "GPU power limit: " + NOT_YET
    try:
        from gi.repository import GLib
        c = _gpu_conn(ctx)
        r = c.call_sync(GPU_NAME, GPU_PATH, GPU_NAME, "SetPowerLimit", GLib.Variant("(u)", (int(watts),)),
                        None, 0, 180000, None)
        res = json.loads(r.unpack()[0])
        ctx.forget()
        return True, "GPU power limit %s W (was %s W)" % (res.get("applied"), res.get("previous"))
    except Exception as e:
        msg = str(e)
        if "Dismissed" in msg:
            return False, "GPU power limit: the password prompt was closed"
        return False, "GPU power limit: " + msg.split(":")[-1].strip()[:200]


# ---- plans ------------------------------------------------------------------------------------
def plan(setting, value, ctx):
    """{setting, value, text, when: [...], available, notes: [...]}"""
    p = {"setting": setting, "value": value, "title": TITLES[setting], "text": describe(setting, value, ctx),
         "when": [], "available": True, "notes": []}
    if setting == "compositor":
        if not xfwm.command(ctx):
            p.update(available=False)
            p["notes"].append("xfconf-query is not installed")
        else:
            p["when"].append(WHEN_NOW)
            if value:
                p["notes"].append("costs frames in games")
    elif beauty and setting == beauty.SETTING:
        ok, notes, when = beauty.plan_notes(ctx)
        p.update(available=ok)
        p["notes"] += notes
        p["when"] += when
    elif setting == "gamemode":
        if not ctx.command("nfua-gamemode"):
            p.update(available=False)
            p["notes"].append("Game Mode is not installed")
        else:
            p["when"].append(WHEN_NOW)
    elif setting == "gamemode_cpu":
        cmd = ctx.command("nfua-gamemode")
        if not cmd:
            p.update(available=False)
            p["notes"].append("Game Mode is not installed")
        elif gamemode_cpu_now(ctx) is None:
            p.update(available=False)
            p["notes"].append("this Game Mode has no --set cpu_mode yet")
        else:
            p["when"].append(WHEN_GM_ON)
    elif setting in ("fps_cap", "vsync"):
        if setting == "fps_cap" and cap_value(value, ctx) is None:
            p.update(available=False)
            p["notes"].append("the refresh rate is not known: left as is")
            return p
        kinds = [k for _p, _f, k in ctx.file_targets()]
        if "proton" in kinds:
            p["when"].append(WHEN_GAMES + " (Proton)")
        else:
            p["notes"].append("no Proton user_settings.py found: Proton games keep their cap")
        if setting == "fps_cap":
            p["when"].append(WHEN_LIVE_MH)
            if value == "auto" and not ctx.vrr_active():
                p["notes"].append("refresh - 3 applies only when VRR / FreeSync / G-SYNC is active; left uncapped on fixed refresh")
        else:
            p["when"].append(WHEN_GAMES + " (MangoHud)")
            p["when"].append(WHEN_GAMES + " (launch wrapper)")
        note = override_note(setting, value, ctx)
        if note:
            p["notes"].append(note)
            p["override"] = note
        if setting == "vsync":
            p["notes"] += _gl_notes(ctx)
    elif setting == "gpu_watts":
        info = gpu_info(ctx)
        if not ctx.has_nvidia():
            p.update(available=False)
            p["notes"].append(NOT_GPU + " (the power limit needs an NVIDIA card on NVIDIA's driver)")
        elif info is None:
            p.update(available=False)
            p["notes"].append(NOT_YET + " (the Settings app's GPU helper is not installed)")
        else:
            lim = info.get("limits") or {}
            lo, hi = lim.get("min"), lim.get("max")
            if lo is not None and hi is not None and not lo <= int(value) <= hi:
                p.update(available=False)
                p["notes"].append("outside the card's range %d to %d W" % (lo, hi))
            else:
                p["when"].append(WHEN_NOW + " (asks for the password; also kept for the next start)")
                if ctx.gpu_kind() == "hybrid":
                    nv = gpu.nvidia(gpu.usable(ctx.gpu_cards()))[0]
                    card, why = ctx.render_card()
                    if card is nv:
                        p["notes"].append("on %s, the card that renders games (%s)" % (nv["name"], why))
                    else:
                        p["notes"].append("on %s; games render on %s now (%s): the limit does not change that card"
                                          % (nv["name"], card["name"], why))
    elif setting == "power_plan":
        st = power_info(ctx)
        if st is None:
            p.update(available=False)
            p["notes"].append("Power Options is not installed")
        elif value not in (st.get("offered") or []):
            p.update(available=False)
            p["notes"].append("not offered on this PC")
        else:
            p["when"].append(WHEN_NOW)
    return p


def _gl_notes(ctx):
    """Which OpenGL V-Sync variable goes to which card; nothing on a PC with only NVIDIA cards
    (its plan stays as it always was)."""
    k = ctx.gpu_kind()
    if k == "nvidia":
        return []
    u = gpu.usable(ctx.gpu_cards())
    if k == "none":
        return ["no graphics card found: OpenGL through Mesa's vblank_mode"]
    mesa_names = ", ".join(sorted({c["name"] for c in u if c["driver"] != "nvidia"}))
    if k == "mesa":
        out = ["OpenGL: Mesa's vblank_mode (%s)" % mesa_names]
    else:
        nv_names = ", ".join(sorted({c["name"] for c in gpu.nvidia(u)}))
        out = ["OpenGL: __GL_SYNC_TO_VBLANK for %s, Mesa's vblank_mode for %s" % (nv_names, mesa_names)]
    if len(u) > 1:
        card, why = ctx.render_card()
        out.append("games render on %s (%s)" % (card["name"], why))
    return out


def now(setting, ctx):
    """The current value of a command-backed setting (None = unknown)."""
    return _COMMANDS[setting][0](ctx)


def set_command(setting, value, ctx):
    return _COMMANDS[setting][1](ctx, value)


_COMMANDS = {"gamemode": (gamemode_now, gamemode_set), "gamemode_cpu": (gamemode_cpu_now, gamemode_cpu_set),
             "power_plan": (power_now, power_set), "gpu_watts": (gpu_now, gpu_set),
             "compositor": (xfwm.compositor_now, xfwm.compositor_set)}
if beauty:
    _COMMANDS[beauty.SETTING] = (beauty.now, beauty.set_)
