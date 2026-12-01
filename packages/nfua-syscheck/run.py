#!/usr/bin/env python3
"""System Check (`nfua-syscheck`, M-55): on-demand OS health diagnostics, hardware latency audit, and safe watchdog.

    nfua-syscheck                          open the GUI window
    nfua-syscheck --tab N                  open directly to tab 0..4
    nfua-syscheck --preflight --json       fast (<=0.25s) critical health check for Game Mode
    nfua-syscheck --display-link-json      live display link, DSC & HDMI/DP cable telemetry JSON
    nfua-syscheck --scan [--json]          run read-only diagnostics across tabs
    nfua-syscheck --watchdog [--dry-run]   run periodic background check (skips fullscreen games)
    nfua-syscheck --status | --get KEY | --set KEY=VALUE | --keys [--json]
    nfua-syscheck --quit | --version | --help
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_syscheck import wire  # noqa: E402,F401
from nfua_syscheck import APP, VERSION  # noqa: E402
from nfua_common import cli, instance, theme  # noqa: E402

SOCK = instance.socket_path(APP)


def dump(d):
    print(json.dumps(d, indent=1, ensure_ascii=False, default=str))


def stopped_state():
    from nfua_syscheck import settings, watchdog
    cfg = settings.load()
    st = {
        "visible": False,
        "watchdog_enabled": bool(cfg.get("watchdog_enabled")),
        "watchdog_mode": cfg.get("watchdog_mode", "notify"),
        "timer": watchdog.timer_status(),
    }
    st.update(theme.status_fields("apps", has_light=True, setting=cfg.get("theme", "follow")))
    return st


def write_many(vals):
    from nfua_syscheck import safety, settings
    why = safety.gate()
    if why:
        raise ValueError(why)
    settings.save(vals)


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0

    if "--preflight" in args:
        from nfua_syscheck import watchdog
        res = watchdog.preflight()
        if "--json" in args:
            dump(res)
        else:
            print(res["summary"])
        return 0

    if "--display-link-json" in args:
        from nfua_syscheck import gpu_display
        dump(gpu_display.display_links())
        return 0

    if "--scan" in args:
        from nfua_syscheck import audio_net, gpu_display, hw_audit, processes, storage_mem
        out = {
            "processes": processes.scan(),
            "hw_audit": hw_audit.scan(),
            "gpu_display": gpu_display.scan(include_display_links=True),
            "audio_net": audio_net.scan(probe_internet=False),
            "storage_mem": storage_mem.scan(run_smart=False),
        }
        dump(out)
        return 0

    if "--watchdog" in args:
        from nfua_syscheck import watchdog
        res = watchdog.run_watchdog(dry_run=("--dry-run" in args))
        dump(res)
        return 0

    if args[:1] == ["--quit"]:
        return 0 if instance.ask(SOCK, "QUIT") else 0

    from nfua_syscheck import settings
    if args[:1] and args[0] in cli.HOOKS:
        from nfua_syscheck import safety
        why = safety.gate()
        if why and args[0] in ("--set", "--do"):
            dump({"done": False, "why": why})
            return cli.REFUSED
        return cli.run_hooks(
            args, APP, settings.KEYS, SOCK, settings.path(),
            stopped=stopped_state, strict=True, write_many=write_many,
            write=lambda k, v: write_many({k: v}),
        )

    tab = 0
    if "--tab" in args:
        i = args.index("--tab")
        if i + 1 < len(args) and args[i + 1].isdigit():
            tab = int(args[i + 1])

    from nfua_syscheck.ui import app as ui_app
    return ui_app.main(initial_tab=tab)


if __name__ == "__main__":
    sys.exit(main())
