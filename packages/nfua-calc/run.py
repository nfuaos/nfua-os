#!/usr/bin/env python3
"""Calculator (single instance).

    nfua-calc                     open the calculator, or raise the running one
    nfua-calc --mode NAME         open in a mode: standard, programmer, or a converter
                                  category (length, volume, weight, temperature, energy, area,
                                  speed, time, power, data, pressure, angle)
    nfua-calc --quit              close the running calculator
    nfua-calc --status            JSON: running, pid, every setting (read only, also when closed)
    nfua-calc --get KEY           one setting as JSON
    nfua-calc --set KEY VALUE     change a setting (KEY=VALUE too); the running calculator
                                  applies it at once, else the settings file is changed
    nfua-calc --eval "EXPR"       JSON {"ok": true, "value": 12.0, "exact": "12"} exit 0, or
                                  {"ok": false} exit 1; no window, no Qt (README "Eval");
                                  add --angle deg|rad|grad (default deg) for sin, asin ...
    nfua-calc --expr "EXPR"       open (or raise) the calculator in Standard showing EXPR = result
    nfua-calc --value N           open (or raise) the calculator in Standard with the number N

A second start hands its request to the running window over a local socket and ends
without loading Qt.
"""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: F401  (finds the shared library)
from nfua_common import cli, instance, scale          # standard library only: no Qt here

SOCK = instance.socket_path("nfua-calc")   # $XDG_RUNTIME_DIR/nfua-calc-UID.sock, or $NFUA_CALC_SERVER


def main():
    args = sys.argv[1:]
    if "--help" in args or "-h" in args:
        print(__doc__.strip())
        return 0
    if args[:1] in (["--eval"], ["--expr"], ["--value"]):
        angle = "DEG"
        if len(args) == 4 and args[2] == "--angle" and args[3].upper() in ("DEG", "RAD", "GRAD"):
            angle = args[3].upper()
            args = args[:2]
        if len(args) != 2:
            print("nfua-calc: %s needs one argument" % args[0], file=sys.stderr)
            return 2
        import engine
        try:
            if args[0] == "--value":
                v = engine.parse_number(args[1])
                if v is None:
                    raise ValueError("not a number")
            else:
                v = engine.evaluate(args[1], angle)
        except (engine.CalcError, ValueError, ArithmeticError, RecursionError) as e:
            if args[0] == "--eval":
                print('{"ok": false}')
            else:
                print("nfua-calc: %s" % e, file=sys.stderr)
            return 1
        if args[0] == "--eval":
            import json
            try:
                f = float(v)
            except OverflowError:
                f = float("inf") if v > 0 else float("-inf")
            fv = f if f == f and abs(f) != float("inf") else ("nan" if f != f else ("inf" if f > 0 else "-inf"))
            print(json.dumps({"ok": True, "value": fv, "exact": engine.fmt_number(v, group=False)}))
            return 0
        expr = " ".join(args[1].split()).rstrip("= ") + " =" if args[0] == "--expr" else ""
        return show("standard", "%s\t%s" % (v, expr))
    import hooks
    hooks.migrate()                    # once: the old settings folder -> ~/.config/nfua/calc
    if cli.wants_hook(args):
        from nfua_common import theme
        return cli.run_hooks(args, "nfua-calc", hooks.KEYS, SOCK, hooks.config_file(),
                             stopped=lambda: theme.status_fields("apps", has_light=True))
    if "--quit" in args:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    mode = ""
    if "--mode" in args:
        i = args.index("--mode")
        if i + 1 >= len(args):
            print("nfua-calc: --mode needs a name", file=sys.stderr)
            return 2
        mode = args[i + 1]
    return show(mode)


def show(mode, value=""):
    """Raise the running calculator (or start one) in `mode`; `value` = "<fraction>\t<expr>"."""
    reply = instance.ask(SOCK, "SHOW\t%s" % (mode + ("\t" + value if value else "")), timeout=3)
    if reply:
        return 0
    if reply == "":                    # a calculator holds the socket but does not answer
        print("nfua-calc: the running calculator does not answer", file=sys.stderr)
        return 1
    # Qt's own 2x scaling is turned off so text is drawn 1:1 in device pixels (hard pixels);
    # the app scales its own metrics by the factor the session asked Qt for (NFUA_CALC_SCALE).
    scale.qt_scaling_off("nfua-calc")
    sys.argv[0] = "nfua-calc"
    import app
    return app.main(mode or None, value or None)


if __name__ == "__main__":
    sys.exit(main())
