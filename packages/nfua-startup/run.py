#!/usr/bin/env python3
"""NFUA Startup: switch the custom login items on and off.

    run.py              open the window
    run.py --check      login check: re-apply saved choices, then (after 30 s) record start costs
    run.py --status     print the inventory as text (strictly read-only)
    run.py --status --json   the same as JSON (strictly read-only)
    run.py --get ID     print on / off (read-only)
    run.py --set ID on|off [--now] [--yes]
                        switch one item like the window's Save (--now = Save and apply now);
                        anything the window would ask about first needs --yes
    run.py --keys [--json]   the keys --get / --set take (the item ids, each on / off) in the shell's
                        common form (nfua_common.cli); read-only, no window and no display
    run.py --profile list [--json]          the session profiles with a memory estimate (read-only)
    run.py --profile show NAME [--json]     what NAME changes here, item by item (read-only)
    run.py --profile status [--json]        current profile, the hardware recommendation, undo (read-only)
    run.py --profile apply NAME [--dry-run] [--yes] [--now]
                        back up the current choices, then switch to NAME (full, low-ram, headless);
                        essential / warned items need --yes, as with --set; --dry-run changes nothing
    run.py --profile undo [--dry-run] [--yes] [--now]
                        back to exactly the choices saved by the last apply
    run.py --help | -h  this text (no window)
    run.py --UNKNOWN    a usage error (exit 2), never the window
"""
import os
import sys
import threading
import time

T0 = time.monotonic()
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def status_json(e):
    st = e.status()
    rows = []
    for it in e.items:
        s = st[it["id"]]
        rows.append({
            "id": it["id"], "name": it["name"], "group": it["group"], "kind": it["kind"],
            "owner": it.get("owner", ""), "on": bool(s["on_disk"]),
            "saved_choice": e.cfg["choices"].get(it["id"]),
            "running": bool(s["pids"]), "pids": [p["pid"] for p in s["pids"]],
            "pss": sum(p.get("pss", p.get("rss", 0)) for p in s["pids"]),
            "next_run": s.get("next") or None, "only": s.get("only") or None,
            "essential": bool(it.get("essential")),
            "off_means": it.get("off_means", ""),
            "confirm": it.get("confirm", "") if isinstance(it.get("confirm"), str) else "",
            "warn": it.get("warn", ""), "warn_on": it.get("warn_on", ""),
            "user_catalog": bool(it.get("user")),
        })
    return {"items": rows, "hidden": [{"id": it["id"], "name": it["name"], "reason": "program removed"}
                                      for it in e.gone],
            "desktop": e.p.desktop or None,
            "profile": profile_fields(e),
            "user_catalog": {"file": e.catalog.user_file, "exists": os.path.exists(e.catalog.user_file),
                             "items": e.catalog.user_ids, "errors": e.catalog.errors},
            **theme_fields()}


def profile_fields(e):
    """The session profile in --status --json: current, last applied, the hardware recommendation
    (shown only), and what undo would go back to."""
    import profiles
    st = profiles.status(e)
    return {k: st[k] for k in ("current", "applied", "recommended", "reasons", "undo", "outdated")}


def theme_fields():
    from nfua_common import theme
    return theme.status_fields("apps", has_light=True)


def asks_first(it, on, live):
    """What the window's Save dialog would show before this change (engine.asks_first)."""
    import engine
    return engine.asks_first(it, on, live)


def cmd_set(args):
    import engine
    rest = [a for a in args[args.index("--set") + 1:] if not a.startswith("--")]
    if len(rest) != 2 or rest[1] not in ("on", "off"):
        print("usage: run.py --set ID on|off [--now] [--yes]", file=sys.stderr)
        return 2
    iid, on, live = rest[0], rest[1] == "on", "--now" in args
    e = engine.Engine()
    e.interactive = True             # the user's own command: a system unit may ask for the password
    try:
        it = e.item(iid)
    except KeyError as err:     # engine.NoSuchItem: unknown id, or a row hidden because its program is gone
        print(f"{iid}: {err}", file=sys.stderr)
        return 2
    ask = asks_first(it, on, live)
    if ask and "--yes" not in args:
        print(f"{iid}: not changed; the window asks first:\n  " + "\n  ".join(ask) +
              "\nRun again with --yes to go ahead.", file=sys.stderr)
        return 3
    report = e.apply({iid: on}, live=live)
    msgs = [m for _, m in report]
    print("; ".join(msgs) if msgs else f"{iid}: already {rest[1]}")
    return 1 if any(m.startswith("failed") for m in msgs) else 0


def _mb(b):
    return "-" if b is None else f"{round(b / 1048576)} MB"


def cmd_profile(args):
    """--profile list|show NAME|status|apply NAME|undo (profiles.py). Read-only except apply / undo
    without --dry-run; never the window."""
    import json
    import engine
    import profiles
    rest = args[args.index("--profile") + 1:]
    words = [a for a in rest if not a.startswith("--")]
    flags = [a for a in args if a.startswith("--") and a != "--profile"]
    allowed = {"list": {"--json"}, "show": {"--json"}, "status": {"--json"},
               "apply": {"--dry-run", "--yes", "--now", "--json"}, "undo": {"--dry-run", "--yes", "--now", "--json"}}
    nwords = {"list": 1, "show": 2, "status": 1, "apply": 2, "undo": 1}
    usage = "usage: nfua-startup --profile list|show NAME|status|apply NAME [--dry-run] [--yes] [--now]|undo [--dry-run] [--yes] [--now]"
    sub = words[0] if words else None
    if sub not in allowed or len(words) != nwords[sub] or any(f not in allowed[sub] for f in flags) or \
            [a for a in args[:args.index("--profile")] if not a.startswith("--")]:
        print(usage, file=sys.stderr)
        return 2
    want_json = "--json" in flags
    name = None
    if sub in ("show", "apply"):
        try:
            name = profiles.resolve(words[1])
        except profiles.ProfileError as err:
            print(f"nfua-startup: {err}", file=sys.stderr)
            return 2
    writes = sub in ("apply", "undo") and "--dry-run" not in flags
    e = engine.Engine(readonly=not writes)
    e.interactive = writes           # the user's own command: a system unit may ask for the password

    if sub == "list":
        fp = profiles.footprints(e)
        st = profiles.status(e, fp=fp)
        if want_json:
            print(json.dumps({"profiles": [{"id": n, "title": profiles.title(n), "desc": profiles.PROFILES[n]["desc"],
                                            "estimate": st["estimates"][n]} for n in profiles.ORDER],
                              "current": st["current"], "recommended": st["recommended"]}, ensure_ascii=False))
            return 0
        for n in profiles.ORDER:
            est = st["estimates"][n]
            mark = ("*" if n == st["current"] else " ") + ("R" if n == st["recommended"] else " ")
            tgt = f" (target under {est['target_mb']} MB)" if est["target_mb"] else ""
            print(f"{mark} {n:9} {profiles.title(n):16} ~{est['mb']} MB idle shell{tgt}")
        print("* = current, R = recommended for this computer. Estimates: the shell's own items as measured "
              "now on this computer (nfua-startup --profile show NAME for each item).")
        return 0

    if sub == "status":
        st = profiles.status(e)
        if want_json:
            print(json.dumps(st, ensure_ascii=False))
            return 0
        print(f"current profile: {profiles.title(st['current'])}" +
              (f" (last applied: {profiles.title(st['applied'])})" if st["applied"] and st["applied"] != st["current"] else ""))
        print(f"recommended here: {profiles.title(st['recommended'])} ({'; '.join(st['reasons']) or 'no hints'}); "
              "shown only, never applied by itself")
        od = st.get("outdated")
        if od:
            print(f"{profiles.title(od['profile'])} changed since it was applied here: apply it again "
                  f"(nfua-startup --profile apply {od['profile']}) to turn back on: "
                  + ", ".join(e.name_of(i) for i in od["items"]))
        u = st["undo"]
        print("undo: " + (f"back to {profiles.title(u['to'])} (before {profiles.title(u['profile'])} on {u['time']}; "
                          f"{st['backups']} backup(s))" if u else "nothing to undo"))
        return 0

    if sub == "show":
        d = profiles.describe(e, name)
        if want_json:
            print(json.dumps(d, ensure_ascii=False))
            return 0
        print(f"{d['title']} ({d['id']}): {d['desc']}")
        for r in d["items"]:
            ch = "" if r["now"] == r["profile"] else "  <- changes"
            ess = "  [asks first]" if r["asks"] else ""
            print(f"  {'on ' if r['profile'] else 'off'} {r['id']:18} now {'on ' if r['now'] else 'off'}  "
                  f"{_mb(r['mem']):>7} ({r['how']})  {r['name']}{ch}{ess}")
        listed = {r["id"] for r in d["items"]}
        for k in d["keep"]:
            if k["id"] not in listed:
                print(f"  kept {k['id']:17} {k['name']}")
        for i in d["not_here"]:
            print(f"  --  {i:18} not installed here")
        est = d["estimate"]
        print(f"estimate: ~{est['mb']} MB idle shell (now ~{est['now_mb']} MB" +
              (f"; target under {est['target_mb']} MB: {'met' if est['mb'] < est['target_mb'] else 'NOT met'}" if est["target_mb"] else "") +
              ")" + (f"; not measured (off now): {', '.join(est['unmeasured'])}" if est["unmeasured"] else ""))
        for n in d["notes"]:
            print("note:", n)
        print(f"{len(d['changes'])} change(s) here" + ("" if not d["changes"] else
              f"; apply: nfua-startup --profile apply {name} (takes effect at the next login)"))
        return 0

    # ---- apply / undo
    live = "--now" in flags
    try:
        if sub == "apply":
            ch = profiles.changes_for(e, name)
            what = f"profile {profiles.title(name)}"
        else:
            last, ch = profiles.plan_undo(e)
            what = f"undo of {profiles.title(last.get('profile'))} (back to {profiles.title(last.get('from'))})"
    except profiles.ProfileError as err:
        print(f"nfua-startup: {err}", file=sys.stderr)
        return 1
    ask = profiles.asks(e, ch)
    lines = [f"{'on ' if on else 'off'} {iid}  {e.name_of(iid)}" for iid, on in ch.items()]
    if "--dry-run" in flags:
        print(f"dry run, nothing changed: {what}: {len(ch)} change(s)" + (":" if ch else ""))
        for ln in lines:
            print("  " + ln)
        for iid, ls in ask:
            print(f"  asks first ({iid}): " + " ".join(ls))
        return 0
    if live:
        ask.append(("--now", ["Applies now (starts or stops them)."]))
    if ask and "--yes" not in flags:
        print(f"not changed: {what}; the window asks first:\n  " +
              "\n  ".join(f"{iid}: {' '.join(ls)}" for iid, ls in ask) + "\nRun again with --yes to go ahead.",
              file=sys.stderr)
        return 3
    if sub == "apply":
        report, ch = profiles.apply(e, name, live=live)
        if not ch:
            print(f"{what}: already in place, nothing changed")
            return 0
    else:
        report, ch, _last = profiles.undo(e, live=live)
    msgs = [f"{i}: {m}" for i, m in report]
    print(f"{what}: " + ("; ".join(msgs) if msgs else "nothing to switch") +
          ("" if live else " (takes effect at the next login)"))
    return 1 if any(m.startswith("failed") for _i, m in report) else 0


def key_table(e):
    """The keys of --get / --set as a nfua_common.cli key table: every item id the engine lists
    (built-in, user catalog, unknown autostart files under "Other"), each on / off. The default is
    the item's entry in the first-run snapshot (`defaults`, what Restore defaults puts back), else
    its state on disk now."""
    import wire  # noqa: F401  (puts nfua_common on the path)
    from nfua_common import cli
    out = {}
    for it in e.items:
        default = e.cfg["defaults"].get(it["id"])
        if not isinstance(default, bool):
            default = bool(e.enabled_on_disk(it))
        out[it["id"]] = cli.Bool(default, f"{it['name']} ({it['group']})")
    return out


def cmd_keys(args):
    """--keys [--json]: the key table (README form, or JSON for editors). Read-only engine, no Qt."""
    rest = args[args.index("--keys") + 1:]
    if rest not in ([], ["--json"]) or len(args) != len(rest) + 1:
        print("usage: nfua-startup --keys [--json]", file=sys.stderr)
        return 2
    import json
    import engine
    from nfua_common import cli
    keys = key_table(engine.Engine(readonly=True))
    print(json.dumps(cli.keys_json(keys), indent=1, ensure_ascii=False) if rest else cli.markdown_table(keys))
    return 0


# every option main() reads (plus the window's own; anything else is a usage error, not the window)
KNOWN = {"--keys", "--json", "--check", "--no-live", "--no-wait", "--set", "--now", "--yes", "--get", "--status",
         "--profile", "--dry-run"}


def main():
    args = sys.argv[1:]
    if "--keys" in args:                 # first: never the window, whatever else is on the line
        return cmd_keys(args)
    if "--help" in args or "-h" in args:
        print(__doc__.strip())
        return 0
    unknown = [a for a in args if a.startswith("-") and a not in KNOWN]
    if unknown:                          # a typo or an option of another app: say so, never the window
        print("nfua-startup: unknown option %s (see nfua-startup --help)" % unknown[0], file=sys.stderr)
        return 2
    if "--profile" in args:              # never the window
        return cmd_profile(args)
    if "--dry-run" in args:              # only --profile takes it: a usage error, never the window
        print("nfua-startup: --dry-run goes with --profile apply / undo (see nfua-startup --help)", file=sys.stderr)
        return 2
    if "--check" in args:
        import engine
        e = engine.Engine()
        fixed = e.check(live="--no-live" not in args)
        print("login check: " + (f"re-applied {', '.join(fixed)}" if fixed else "all saved choices held"), flush=True)
        if "--no-wait" not in args:
            time.sleep(float(os.environ.get("NFUA_STARTUP_COST_DELAY", "30")))
            e.snapshot_costs()
        return 0
    if "--set" in args:
        return cmd_set(args)
    if "--get" in args:
        import engine
        rest = [a for a in args[args.index("--get") + 1:] if not a.startswith("--")]
        e = engine.Engine(readonly=True)
        try:
            it = e.item(rest[0])
        except (IndexError, KeyError):
            print("usage: run.py --get ID (unknown item id)", file=sys.stderr)
            return 2
        print("on" if e.enabled_on_disk(it) else "off")
        return 0
    if "--status" in args and "--json" in args:
        import json
        import engine
        e = engine.Engine(readonly=True)
        print(json.dumps(status_json(e), ensure_ascii=False))
        return 0
    if "--status" in args:
        import engine
        e = engine.Engine(readonly=True)
        st = e.status()
        for it in e.items:
            s = st[it["id"]]
            run = ",".join(str(p["pid"]) for p in s["pids"]) or "-"
            extra = f"  (next {s['next']})" if s.get("next") else ""
            if s.get("only"):
                extra += f"  [{s['only']} only]"
            print(f"{'on ' if s['on_disk'] else 'off'} {it['id']:18} {it['group']:20} pids={run:12} {it['name']}{extra}")
        for it in e.gone:
            print(f"--  {it['id']:18} {it['group']:20} hidden: program removed ({it['name']})")
        print("user catalog:", e.catalog.user_file,
              f"({len(e.catalog.user_ids)} items)" if os.path.exists(e.catalog.user_file) else "(none)")
        for err in e.catalog.errors:
            print("user catalog error:", err)
        print("desktop:", e.p.desktop or "(not set)")
        print("theme:", theme_fields()["theme"], "(follows the shell's app mode)")
        return 0
    # ---- window (platform theme / GL: app.main, through nfua_common.qt.widgets)
    box = {}
    done = threading.Event()

    def load():                 # reads the state while Qt is being imported
        try:
            import engine
            e = engine.Engine()
            e.interactive = True     # the user's clicks: a system unit asks for the administrator password
            box["r"] = (e, e.status())
        except Exception as ex:      # noqa: BLE001
            box["r"] = ex
        done.set()
    threading.Thread(target=load, daemon=True).start()

    def future():
        done.wait()
        return box["r"]
    import app
    return app.main(sys.argv, future, T0)


if __name__ == "__main__":
    sys.exit(main())
