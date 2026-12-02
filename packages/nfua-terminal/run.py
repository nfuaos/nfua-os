#!/usr/bin/env python3
"""NFUA Terminal (`nfua-terminal`): GTK3 + VTE terminal emulator.

    nfua-terminal                                   open a terminal window
    nfua-terminal --cwd DIR                         start in working directory DIR
    nfua-terminal --working-directory=DIR           same as --cwd
    nfua-terminal -T TITLE | --title TITLE          set initial window title
    nfua-terminal --mode standard|easy              launch with input mode override
    nfua-terminal -e CMD... | -- CMD...             execute command in terminal
    nfua-terminal --status | --get KEY | --set KEY VALUE | --keys [--json]
    nfua-terminal --quit | --version | --help
"""
import json
import os
import shlex
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from nfua_terminal import wire  # noqa: E402,F401
from nfua_terminal import APP, VERSION  # noqa: E402
from nfua_common import cli, fonts, instance, theme  # noqa: E402

SOCK = instance.socket_path(APP)


def fail(text, rc=2):
    print("%s: %s" % (APP, text), file=sys.stderr)
    return rc


def stopped_state():
    from nfua_terminal import settings
    cfg = settings.load()
    st = {
        "visible": False,
        "mode": cfg.get("mode", "easy"),
        "helper_bar": bool(cfg.get("helper_bar", False)),
        "suggestions": bool(cfg.get("suggestions", True)),
        "font_family": cfg.get("font_family", "default"),
        "font_size": cfg.get("font_size", 11),
        "font_smoothing": fonts.smoothing(),
    }
    st.update(theme.status_fields("apps", has_light=True, setting=cfg.get("theme", "follow")))
    return st


def write_many(vals):
    from nfua_terminal import safety, settings
    why = safety.gate(settings.path())
    if why:
        raise ValueError(why)
    settings.save(vals)


def _parse_launch(args):
    """Parse CLI launch flags: returns `(cwd, cmd_argv, mode_override, title_override, error_msg)`."""
    cwd = None
    cmd = None
    mode_override = None
    title_override = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--cwd", "--working-directory"):
            if i + 1 >= len(args):
                return None, None, None, None, "%s needs a directory path" % a
            cwd = args[i + 1]
            i += 2
            continue
        if a.startswith("--cwd=") or a.startswith("--working-directory="):
            cwd = a.split("=", 1)[1]
            i += 1
            continue
        if a in ("-T", "-title", "--title"):
            if i + 1 >= len(args):
                return None, None, None, None, "%s needs a title" % a
            title_override = args[i + 1]
            i += 2
            continue
        if a.startswith("--title="):
            title_override = a.split("=", 1)[1]
            i += 1
            continue
        if a == "--mode":
            if i + 1 >= len(args) or args[i + 1] not in ("standard", "easy"):
                return None, None, None, None, "--mode must be 'standard' or 'easy'"
            mode_override = args[i + 1]
            i += 2
            continue
        if a.startswith("--mode="):
            val = a.split("=", 1)[1]
            if val not in ("standard", "easy"):
                return None, None, None, None, "--mode must be 'standard' or 'easy'"
            mode_override = val
            i += 1
            continue
        if a in ("-e", "-x", "--"):
            rest = args[i + 1:]
            if not rest:
                return None, None, None, None, "%s needs a command" % a
            if a == "-e" and len(rest) == 1:
                raw_cmd = rest[0]
                if not raw_cmd.strip():
                    return None, None, None, None, "-e needs a non-empty command"
                if " " in raw_cmd and not (os.path.exists(raw_cmd) or shutil.which(raw_cmd)):
                    try:
                        cmd = shlex.split(raw_cmd)
                    except ValueError as exc:
                        return None, None, None, None, "invalid -e command: %s" % exc
                else:
                    cmd = [raw_cmd]
            else:
                cmd = list(rest)
            if not cmd or not any(part.strip() for part in cmd):
                return None, None, None, None, "%s needs a non-empty command" % a
            break
        if a in ("--new-window", "--tab"):
            i += 1
            continue
        return None, None, None, None, "unknown argument %s (see --help)" % a
    return cwd, cmd, mode_override, title_override, None


def parse_launch_args(args):
    """Parse CLI launch flags: returns `(cwd, cmd_argv, mode_override, error_msg)`."""
    cwd, cmd, mode_override, _title, err = _parse_launch(args)
    return cwd, cmd, mode_override, err


def main():
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (APP, VERSION))
        return 0

    from nfua_terminal import settings
    if args[:1] and args[0] in cli.HOOKS:
        from nfua_terminal import safety
        why = safety.gate(settings.path())
        if why and args[0] in ("--set", "--do"):
            print(json.dumps({"done": False, "why": why}))
            return cli.REFUSED
        return cli.run_hooks(
            args, APP, settings.KEYS, SOCK, settings.path(),
            stopped=stopped_state, strict=True, write_many=write_many,
            write=lambda k, v: write_many({k: v}),
        )

    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0

    cwd, cmd, mode_override, title_override, err = _parse_launch(args)
    if err:
        return fail(err, 2)

    from nfua_terminal.gi_setup import ensure_vte_typelib
    ensure_vte_typelib()
    sys.argv[0] = APP
    from nfua_terminal.ui import window
    return window.run_gui(cwd=cwd, cmd=cmd, mode_override=mode_override, title=title_override)


if __name__ == "__main__":
    sys.exit(main())
