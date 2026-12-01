#!/usr/bin/env python3
"""Performance Presets (NFUA OS): a round wheel on the desktop's middle click with game presets.

    nfua-presets                      "Start button & wheel": edit the wheel (or bring the open window up)
    nfua-presets --configure [wheel|start]
                                      the same window on its Wheel or Start button tab
    nfua-presets --wheel              show the wheel at the pointer (the desktop's middle click)
    nfua-presets --list [--json]      the presets, what each would do and when (read only)
    nfua-presets --apply NAME [--plan] [--quiet]
                                      apply a preset by name, id or number now; --plan only says
                                      what it would do (JSON); --quiet: no on-screen confirmation
    nfua-presets --restore            apply the preset that puts back the saved settings (Normal)
    nfua-presets --daemon             the resident wheel (sign-in): opens in a few milliseconds; started
                                      outside its unit (autostart) it moves itself into the user unit
                                      nfua-presets-wheel "Performance presets (wheel)"
    nfua-presets --restart            quit the resident wheel and start it again in that unit
    nfua-presets --status | --get KEY | --set KEY=VALUE | --keys
    nfua-presets --quit | --version

An automation session (agent-session markers) only lists and plans: --apply is refused there.
Exit codes: 0 done, 1 refused / failed, 2 usage.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_presets import wire  # noqa: E402,F401  (finds the library)
from nfua_presets import APP, ID, VERSION  # noqa: E402
from nfua_common import automation, cli, config, instance, paths, theme  # noqa: E402

SOCK = instance.socket_path(APP)
KEYS = {
    "osd": cli.Bool(True, "show a short confirmation on screen after a preset is applied"),
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look of the editor: follow the apps setting, or light / dark"),
    "auto_fps_sync": cli.Bool(False, "automatically sync Proton/DXVK/VKD3D/MangoHud FPS cap to display refresh rate (fps_cap=auto)"),
}


UNIT = "nfua-presets-wheel"
UNIT_DESCRIPTION = "Performance presets (wheel)"
IN_UNIT = "NFUA_PRESETS_IN_UNIT"          # set in the unit's environment by our own hand-off


def in_unit(cgroup="/proc/self/cgroup", env=None):
    """True inside the wheel's own unit (any start: ours, the shell's restart command)."""
    env = os.environ if env is None else env
    if env.get(IN_UNIT) == "1":
        return True
    try:
        with open(cgroup) as f:
            last = f.read().strip().rsplit("/", 1)[-1]
    except OSError:
        return False
    return last == UNIT + ".service" or last.startswith(UNIT + "-")


def unit_argv():
    """The command the unit runs: the installed launcher (as the shell's unit table), or this
    file (tests, a copy run from its folder)."""
    import shutil
    from nfua_common import restart
    launcher = None if restart.test_file() else shutil.which(APP)
    return ([launcher] if launcher else [sys.executable, os.path.realpath(__file__)]) + ["--daemon"]


def unit_env():
    from nfua_common import restart
    env, _donor = restart.session_env()
    if env is not None:
        env[IN_UNIT] = "1"
    return env


def alive():
    return instance.ask(SOCK, "PING") is not None


def daemon_handoff():
    """Autostart (outside the unit): start the wheel as its fixed unit with the plain description.
    True when the unit's copy answers; False = run here instead (no user manager, no session)."""
    from nfua_common import restart
    if automation.in_environ(os.environ) and not restart.test_file():
        return False                       # an automation shell never starts the live unit
    env = unit_env()
    if env is None:
        return False
    ok, _detail = restart.start_unit(unit_argv(), UNIT, env, restart_on_failure=True,
                                     description=UNIT_DESCRIPTION, fallback=False)
    return ok and restart.wait_until(alive, 10.0)


def restart_wheel():
    from nfua_common import restart
    if automation.in_environ(os.environ) and not restart.test_file():
        return fail("an %s does not restart the live wheel" % automation.label(), 1)
    env = unit_env()
    if env is None:
        return fail("no desktop session found to take the environment from", 1)
    ok, detail = restart.restart(unit_argv(), UNIT, quit=lambda: instance.ask(SOCK, "QUIT"), alive=alive,
                                 env=env, restart_on_failure=True, description=UNIT_DESCRIPTION)
    print(detail)
    return 0 if ok else 1


def _colour(v):
    v = str(v).strip().lower()
    if v == "":
        return ""
    if len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdef" for c in v[1:]):
        return v
    raise ValueError("a colour #rrggbb, or empty for the default")


def _colour_keys():
    from nfua_presets import store
    names = {"max-fps": "Max FPS (top-left)", "smooth": "Max smoothness (top-right)", "normal": "Normal (bottom)",
             "beauty": "Max beauty (left)"}
    defaults = {p["id"]: p["colour"] for p in store.DEFAULTS}
    for key, pid in store.COLOUR_KEYS.items():
        KEYS[key] = cli.Custom("", _colour, "colour of %s on the wheel and of the Start logo glow; empty = %s"
                               % (names[pid], defaults.get(pid, "#38bdf8")), takes="#rrggbb or empty")


_colour_keys()


def cfg_path():
    return paths.config_dir(ID, "settings.json")


def fail(text, rc=2):
    print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def stopped_state():
    from nfua_presets import store
    st = {"visible": False, "wheel": False}
    s = store.read_state()
    st.update(active=s.get("active"), snapshot=bool(s.get("snapshot")))
    st.update(theme.status_fields("apps", has_light=True, setting=config.read(cfg_path()).get("theme", "follow")))
    return st


def listing(as_json):
    from nfua_presets import engine, levers, store
    items, err = store.load()
    ctx = levers.Ctx()
    state = store.read_state()
    out = {"presets": [], "active": state.get("active"), "error": err,
           "may_apply": bool(ctx.env and not automation.in_environ(ctx.env)),
           "snapshot": None, "now": {}}
    snap = state.get("snapshot")
    if snap:
        out["snapshot"] = {"taken_at": snap.get("taken_at"), "files": sorted(snap.get("files") or {}),
                           "commands": snap.get("commands") or {}}
    for k in ("gamemode", "power_plan", "gpu_watts", "compositor"):
        out["now"][k] = levers.now(k, ctx)
    for i, p in enumerate(items):
        pl = engine.plan(p, ctx, state)
        out["presets"].append(dict(p, number=i + 1, plan=pl["steps"], refused=pl.get("refused")))
    if as_json:
        print(json.dumps(out, indent=1, default=str))
        return 0
    for p in out["presets"]:
        mark = "*" if p["id"] == out["active"] else " "
        print("%s %d  %s%s" % (mark, p["number"], p["name"], "  (puts back the saved settings)" if p["restore"] else ""))
        for s in p["plan"]:
            when = ("; " + ", ".join(s["when"])) if s.get("when") else ""
            notes = (" [" + "; ".join(s["notes"]) + "]") if s.get("notes") else ""
            print("      %s: %s%s%s" % (s["title"], s["text"], when, notes))
    if err:
        print("settings file: %s (the defaults are shown)" % err)
    return 0


def apply(name, plan_only, quiet, force=False):
    from nfua_presets import engine, feedback, fence, levers, store
    items, err = store.load()
    p = store.find(items, name)
    if p is None:
        return fail("no preset %r (one of: %s)" % (name, ", ".join(x["name"] for x in items)))
    ctx = levers.Ctx()
    if plan_only:
        print(json.dumps(engine.plan(p, ctx), indent=1, default=str))
        return 0
    why = fence.gate(ctx.env)
    if why:
        return fail(why, 1)
    res = engine.apply(p, ctx, items, force=force)
    title, line = engine.summary(res)
    shown = "none"
    if not quiet and config.read(cfg_path()).get("osd", True) is not False:
        shown = feedback.show(ctx, title, line)
    res["shown"] = shown
    print(json.dumps(res, indent=1, default=str))
    return 0 if res["ok"] else 1


def main(argv):
    if not argv:
        r = instance.ask(SOCK, "EDIT")
        if r:
            return 0
        if r == "":
            return fail(instance.hung_text(APP), 1)
        from nfua_presets.ui import app
        return app.main("editor")
    a0 = argv[0]
    if a0 in ("--version", "-V"):
        print(VERSION)
        return 0
    if a0 in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if a0 == "--set":
        from nfua_presets import fence
        why = fence.gate()
        if why:
            return fail(why, 1)
    rc = cli.run_hooks(argv, APP, KEYS, SOCK, cfg_path(), stopped=stopped_state, strict=True)
    if rc is not None:
        return rc
    if a0 == "--sync-fps":
        from nfua_presets import levers
        plan_only = "--plan" in argv[1:]
        force = "--force" in argv[1:]
        rest = [x for x in argv[1:] if not x.startswith("--")]
        if len(rest) > 1:
            return fail("--sync-fps takes at most one refresh rate in Hz")
        res = levers.sync_fps_to_hz(hz=rest[0] if rest else None, ctx=levers.Ctx(),
                                    plan_only=plan_only, force=force)
        print(json.dumps(res, indent=1, default=str))
        return 0 if res.get("ok") else 1
    if a0 == "--list":
        return listing("--json" in argv[1:])
    if a0 == "--game-env":
        from nfua_presets import levers
        env_map = levers.game_env(levers.Ctx())
        if "--json" in argv[1:]:
            print(json.dumps(env_map, indent=1, sort_keys=True))
        else:
            for k, v in sorted(env_map.items()):
                print("%s=%s" % (k, v))
        return 0
    if a0 == "--acquire-session":
        from nfua_presets import fence, store
        rest = [x for x in argv[1:] if not x.startswith("--")]
        if len(rest) not in (2, 3):
            return fail("--acquire-session needs SESSION_ID PID [PRESET]")
        try:
            pid = int(rest[1])
        except ValueError:
            return fail("--acquire-session PID must be an integer")
        why = fence.gate()
        if why:
            return fail(why, 1)
        preset_id = rest[2] if len(rest) == 3 else None
        proc_root = os.environ.get("NFUA_PRESETS_PROC") or "/proc"
        sessions = store.acquire_session(rest[0], pid, preset_id, proc_root=proc_root)
        print(json.dumps({"ok": True, "active_sessions": sessions}, indent=1))
        return 0
    if a0 == "--release-session":
        from nfua_presets import fence, store
        rest = [x for x in argv[1:] if not x.startswith("--")]
        if len(rest) != 1:
            return fail("--release-session needs SESSION_ID")
        why = fence.gate()
        if why:
            return fail(why, 1)
        proc_root = os.environ.get("NFUA_PRESETS_PROC") or "/proc"
        sessions = store.release_session(rest[0], proc_root=proc_root)
        print(json.dumps({"ok": True, "remaining": len(sessions),
                          "active_sessions": sessions}, indent=1))
        return 0
    if a0 == "--recover":
        from nfua_presets import engine, fence, levers, store
        ctx = levers.Ctx()
        why = fence.gate(ctx.env)
        if why:
            return fail(why, 1)
        items, _e = store.load()
        res = engine.recover(ctx, items)
        print(json.dumps(res, indent=1, default=str))
        return 0 if res.get("ok") else 1
    if a0 == "--apply":
        rest = [x for x in argv[1:] if not x.startswith("--")]
        if len(rest) != 1:
            return fail("--apply needs one preset name")
        return apply(rest[0], "--plan" in argv, "--quiet" in argv, force="--force" in argv)
    if a0 == "--restore":
        from nfua_presets import store
        items, _e = store.load()
        p = next((x for x in items if x["restore"]), None)
        if p is None:
            return fail("no preset puts back the saved settings", 1)
        return apply(p["id"], "--plan" in argv, "--quiet" in argv, force="--force" in argv)
    if a0 == "--configure":
        tab = argv[1] if len(argv) > 1 else "wheel"
        if tab not in ("wheel", "start"):
            return fail("--configure wheel or --configure start")
        r = instance.ask(SOCK, "EDIT " + tab)
        if r:
            return 0
        if r == "":
            return fail(instance.hung_text(APP), 1)
        from nfua_presets.ui import app
        return app.main("editor:" + tab)
    if a0 == "--wheel":
        r = instance.ask(SOCK, "WHEEL")
        if r:
            return 0
        if r == "":
            return fail("the running copy does not answer", 1)
        from nfua_presets.ui import app
        return app.main("wheel")
    if a0 == "--restart":
        return restart_wheel()
    if a0 == "--daemon":
        if instance.ask(SOCK, "PING") is not None:
            return 0
        if not in_unit() and daemon_handoff():
            return 0
        from nfua_presets.ui import app
        return app.main(None)
    if a0 == "--quit":
        r = instance.ask(SOCK, "QUIT")
        return 0 if r is not None else 1
    return fail("unknown option %s (see --help)" % a0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
