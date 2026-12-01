#!/usr/bin/env python3
"""NFUA Performance Index (`nfua-bench`, NFUA-IDX v3.0).

    nfua-bench                               open the window
    nfua-bench --run --json [--quick] [--mount PATH] [--no-save]
                                             run all 6 benchmarks headlessly and print JSON
    nfua-bench --compare [--json]            compare latest run vs previous run in history
    nfua-bench --export-card OUT.png [--run-id ID]
                                             export privacy-safe 1200x675 PNG Flex Card
    nfua-bench --export-json OUT.json [--run-id ID]
                                             export sanitized leaderboard JSON (zero network)
    nfua-bench --status | --get KEY | --set KEY=VALUE | --keys [--json]
    nfua-bench --quit | --version | --help
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_bench import wire  # noqa: E402,F401
from nfua_bench import APP, INDEX_VERSION, SEASON, VERSION  # noqa: E402
from nfua_common import cli, instance, theme  # noqa: E402

SOCK = instance.socket_path(APP)


def fail(text, rc=2, as_json=False):
    if as_json:
        dump({"error": text, "ok": False})
    else:
        print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def opt(args, name, default=None, as_json=False):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args) or args[i + 1].startswith("-"):
            raise SystemExit(fail("%s needs a value" % name, 2, as_json=as_json))
        return args[i + 1]
    return default


def dump(d):
    print(json.dumps(d, indent=1, ensure_ascii=False, default=str))


def stopped_state():
    from nfua_bench import history, settings
    latest = history.latest()
    score = None
    if latest:
        score = latest.get("total_elo") if latest.get("total_elo") is not None else latest.get("total_points")
    st = {
        "visible": False,
        "index_version": INDEX_VERSION,
        "season": SEASON,
        "history_count": len(history.load()),
        "latest_score": score,
        "latest_tier": latest.get("tier") if latest else None,
        "world_percentile": latest.get("world_percentile") if latest else None,
    }
    st.update(theme.status_fields("apps", has_light=True, setting=settings.load().get("theme", "follow")))
    return st


def write_many(vals):
    from nfua_bench import safety, settings
    why = safety.gate()
    if why:
        raise ValueError(why)
    settings.save(vals)


def _unknown_flags(args, allowed_flags=(), allowed_opts=()):
    skip = set()
    for i, a in enumerate(args):
        if i in skip:
            continue
        if a in allowed_opts:
            skip.add(i + 1)
            continue
        if a in allowed_flags:
            continue
        if a.startswith("-"):
            return a
        return a
    return None


def main():
    args = sys.argv[1:]
    as_json = "--json" in args
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s (%s)" % (APP, VERSION, INDEX_VERSION))
        return 0

    from nfua_bench import settings
    if args[:1] and args[0] in cli.HOOKS:
        from nfua_bench import safety
        why = safety.gate()
        if why and args[0] in ("--set", "--do"):
            dump({"done": False, "why": why})
            return cli.REFUSED
        return cli.run_hooks(
            args, APP, settings.KEYS, SOCK, settings.path(),
            stopped=stopped_state, strict=True, write_many=write_many,
            write=lambda k, v: write_many({k: v}),
        )

    if "--run" in args:
        if not as_json:
            return fail("--run requires --json")
        bad = _unknown_flags(args, ("--run", "--json", "--quick", "--no-save"), ("--mount",))
        if bad:
            return fail("unknown argument %s" % bad, 2, as_json=True)
        quick = "--quick" in args
        no_save = "--no-save" in args
        mount_path = opt(args, "--mount", as_json=True)
        from nfua_bench import benchmarks, history, safety
        try:
            res = benchmarks.run_all(quick=quick, mount_path=mount_path)
            if not no_save and safety.can_save_history(history.path()):
                res = history.save_run(res)
        except (ValueError, RuntimeError, OSError) as e:
            return fail(str(e), 1, as_json=True)
        dump(res)
        return 0

    if "--compare" in args:
        bad = _unknown_flags(args, ("--compare", "--json"))
        if bad:
            return fail("unknown argument %s" % bad, 2, as_json=as_json)
        from nfua_bench import history
        delta = history.compare_latest()
        if delta is None:
            runs = history.load()
            reason = "no_compatible_baseline" if len(runs) >= 2 else "insufficient_runs"
            if as_json:
                dump({"comparable": False, "runs": len(runs), "reason": reason})
            else:
                if len(runs) >= 2:
                    print("Need at least 2 compatible runs in history (Quick vs Full cannot be compared).")
                else:
                    print("Need at least 2 runs in history to compare.")
            return 1
        if as_json:
            dump(delta)
        else:
            note = (" [%s]" % "; ".join(delta["notes"])) if delta.get("notes") else ""
            print("Compare vs %s: %s%s" % (delta["baseline_time"], delta["delta_text"], note))
        return 0

    if "--export-card" in args:
        bad = _unknown_flags(args, (), ("--export-card", "--run-id"))
        if bad:
            return fail("unknown argument %s" % bad, 2)
        out_path = opt(args, "--export-card")
        if not out_path:
            return fail("--export-card needs an output path")
        run_id = opt(args, "--run-id")
        from nfua_bench import card, history
        run = history.find_run(run_id) if run_id else history.latest()
        if run is None:
            return fail("no benchmark run available to export (run --run --json first)", 1)
        delta = history.compare_latest(run_id=run_id)
        try:
            card.save_png(run, out_path, delta=delta)
        except OSError as e:
            return fail(str(e), 1)
        print(out_path)
        return 0

    if "--export-json" in args:
        bad = _unknown_flags(args, (), ("--export-json", "--run-id"))
        if bad:
            return fail("unknown argument %s" % bad, 2)
        out_path = opt(args, "--export-json")
        if not out_path:
            return fail("--export-json needs an output path")
        run_id = opt(args, "--run-id")
        from nfua_bench import history, privacy
        run = history.find_run(run_id) if run_id else history.latest()
        if run is None:
            return fail("no benchmark run available to export (run --run --json first)", 1)
        try:
            saved = privacy.save_export_json(run, out_path)
        except OSError as e:
            return fail(str(e), 1)
        print(saved)
        return 0

    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0

    quick_ui = "--quick" in args
    bad = _unknown_flags(args, ("--quick",))
    if bad:
        return fail("unknown argument %s (see --help)" % bad, 2, as_json=as_json)

    reply = instance.ask(SOCK, "SHOW", timeout=5)
    if reply:
        return 0
    if reply == "":
        return fail("the open %s window does not answer" % APP, 1)

    from nfua_common import scale
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    from nfua_bench.ui import app
    return app.main(quick_mode=quick_ui)


if __name__ == "__main__":
    sys.exit(main())
