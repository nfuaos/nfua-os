#!/usr/bin/env python3
"""Stand-in for nfua-scroll (the wheel's lines per notch) in the test sandbox: never the real one.

State: $W/scroll-state.json {"settings": {"enabled", "lines", "modifier_once", "rules"}, "driver",
"running", "last_error"}; every call is logged to $NFUA_SETTINGS_CALLS as "nfua-scroll args".
$W/scroll.fail makes every change fail (exit 1, a message on stderr), as the real tool does on a
bad value. The command line and outputs follow `nfua-scroll --keys` / README (2026-11-16).
"""
import json
import os
import re
import sys

DEFAULT_RULES = ["^nfua-explorer$=2", "cs2|steam_app=leave", "mpv=leave"]
STATE = lambda: os.path.join(os.environ["W"], "scroll-state.json")   # noqa: E731


def seed(W, **over):
    st = {"settings": {"enabled": True, "lines": 3, "modifier_once": True, "rules": list(DEFAULT_RULES)},
          "driver": "patched", "running": True, "last_error": ""}
    st.update(over)
    with open(os.path.join(W, "scroll-state.json"), "w") as f:
        json.dump(st, f, indent=1)


def load():
    with open(STATE()) as f:
        return json.load(f)


def save(st):
    tmp = STATE() + ".%d.tmp" % os.getpid()
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE())


class Bad(Exception):
    pass


def split_rule(text):
    if "=" not in text:
        raise Bad("a rule is EXPRESSION=LINES or EXPRESSION=leave: %r" % text)
    expr, _, lines = text.rpartition("=")
    if not expr:
        raise Bad("empty expression in %r" % text)
    try:
        re.compile(expr)
    except re.error as e:
        raise Bad("%r is not a valid expression: %s" % (expr, e))
    if lines != "leave":
        if not lines.isdigit() or not 1 <= int(lines) <= 10:
            raise Bad("lines must be 1 to 10 or \"leave\": %r" % text)
        lines = int(lines)
    return expr, lines


def parse(key, value):
    if key in ("enabled", "modifier_once"):
        if value.lower() in ("true", "on", "1", "yes"):
            return True
        if value.lower() in ("false", "off", "0", "no"):
            return False
        raise Bad("%s: on or off, not %r" % (key, value))
    if key == "lines":
        if not value.isdigit() or not 1 <= int(value) <= 10:
            raise Bad("lines: a whole number 1 to 10, not %r" % value)
        return int(value)
    if key == "rules":
        items = json.loads(value) if value.strip().startswith("[") else [x for x in value.split(",") if x.strip()]
        if len(items) > 32:
            raise Bad("at most 32 rules")
        for it in items:
            split_rule(it)
        return items
    raise Bad("unknown key %r" % key)


def rules_json(rules):
    return json.dumps([{"match": e, "lines": l} for e, l in map(split_rule, rules)], indent=1)


def main(args):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("nfua-scroll %s\n" % " ".join(args))
    st = load()
    s = st["settings"]
    fail = os.path.exists(os.path.join(os.environ["W"], "scroll.fail"))
    try:
        if args == ["--status"]:
            print(json.dumps({"running": st["running"], "driver": st["driver"] if st["running"] else None,
                              "last_error": st["last_error"], "settings": s, "factor": s["lines"],
                              "system": {"driver_file": st["driver"], "switched": True}}, indent=1))
            return 0
        if args[:1] == ["--get"] and len(args) == 2:
            if args[1] not in s:
                raise Bad("unknown key %r" % args[1])
            v = s[args[1]]
            print(json.dumps(v) if isinstance(v, (bool, list)) else v)
            return 0
        if args == ["--rules"]:
            print(rules_json(s["rules"]))
            return 0
        if fail:
            raise Bad("cannot write ~/.config/nfua/scroll/config.json: Read-only file system")
        if args[:1] == ["--set"] and len(args) >= 2:
            new = {}
            for kv in args[1:]:
                k, sep, v = kv.partition("=")
                if not sep:
                    raise Bad("KEY=VALUE, not %r" % kv)
                new[k] = parse(k, v)
            s.update(new)
            save(st)
            return 0
        if args in (["--enable"], ["--disable"]):
            s["enabled"] = args == ["--enable"]
            save(st)
            print("nfua-scroll: %s" % ("on" if s["enabled"] else "off: plain wheel"))
            return 0
        print("nfua-scroll: usage", file=sys.stderr)
        return 2
    except (Bad, ValueError) as e:
        print("nfua-scroll: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
