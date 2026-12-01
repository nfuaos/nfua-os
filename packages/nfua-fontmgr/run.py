#!/usr/bin/env python3
"""The Fonts folder and the Font Viewer.

    nfua-fontmgr                     open the Fonts folder (or bring it to the front)
    nfua-fontmgr --view FILE         the Font Viewer for a font file (.ttf .otf .ttc .woff2 .woff)
    nfua-fontmgr FILE                the same (how the file manager opens a font file)
    nfua-fontmgr --install FILE...   install font files / folders into ~/.local/share/fonts/<family>/
                                     without a window; a font that is installed already is
                                     skipped unless --replace (your copy is replaced; a system
                                     font is never replaced, your copy is added beside it)
    nfua-fontmgr --list [--json]     the families: name, styles, where (yours / system), hidden
    nfua-fontmgr --status            JSON: running, pid, font counts, hidden list, view, theme,
                                     font smoothing (read-only, also when not running)
    nfua-fontmgr --get KEY / --set KEY=VALUE / --keys   its own options (view: icons | details)
    nfua-fontmgr --do refresh        read the fonts again in the open window
    nfua-fontmgr --quit              close every window of it

Exit codes: 0 done, 1 refused (a file that is not a font, an unknown key, a skipped duplicate),
2 the command line is wrong. Not resident: it ends with its last window. It never changes
system fonts: deleting, hiding and installing touch only your own font folder and your own
fontconfig folder (see README.md).
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                                                           # noqa: E402,F401  (finds the library)
from nfua_common import cli, instance, scale, theme                  # no Qt here  # noqa: E402
from appconf import options_file                                     # noqa: E402

APP = "nfua-fontmgr"   # == appconf.APP
SOCK = instance.socket_path(APP)
KEYS = {"view": cli.Word("icons", ("icons", "details"), "the Fonts folder's view: Large icons or Details"),
        "refresh": cli.Action("read the installed fonts again (F5)")}


def stopped_state():
    import fontdb
    import smooth
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True))
    st.update(smooth.status_fields())
    try:
        st.update(fontdb.summary())
    except Exception as e:                 # a status must answer
        st["error"] = repr(e)
    return st


def cmd_install(args):
    import fontdb
    replace = "--replace" in args
    paths = [a for a in args if a != "--replace"]
    if not paths:
        print("nfua-fontmgr: --install needs font files or folders", file=sys.stderr)
        return 2
    missing = [p for p in paths if not os.path.exists(p)]
    if missing:
        print("nfua-fontmgr: no such file: %s" % missing[0], file=sys.stderr)
        return 1
    plans = fontdb.plan_install(paths)
    if not plans:
        print("nfua-fontmgr: no font files there", file=sys.stderr)
        return 1
    for pl in plans:
        if pl.conflict == "user":
            pl.decision = "replace" if replace else "skip"
        elif pl.conflict == "system":
            pl.decision = "install" if replace else "skip"
    try:
        fontdb.install(plans)
    except fontdb.Refused as e:
        print("nfua-fontmgr: %s" % e, file=sys.stderr)
        return 1
    rc = 0
    for pl in plans:
        line = {"file": pl.src, "result": pl.result, "family": pl.family, "to": pl.dest}
        if pl.result == "skipped" and pl.conflict:
            line["why"] = "already installed (%s)%s" % (
                {"user": "your fonts", "system": "system font", "self": "this file is installed"}[pl.conflict],
                "" if pl.conflict == "self" else "; --replace to %s" % ("replace it" if pl.conflict == "user" else "add your copy"))
            rc = 1
        if pl.error:
            line["error"] = pl.error
            rc = 1
        print(json.dumps(line, ensure_ascii=False))
    instance.ask(SOCK, "REFRESH", timeout=3)       # an open window reads the list again
    return rc


def cmd_list(args):
    import fontdb
    fams = fontdb.sorted_families(fontdb.families())
    if "--json" in args:
        print(json.dumps([{"family": f.name, "styles": f.styles(), "user": f.user, "system": f.system,
                           "hidden": f.hidden, "files": f.files} for f in fams], indent=1, ensure_ascii=False))
        return 0
    for f in fams:
        where = "yours" if f.user and not f.system else "system" if not f.user else "system + yours"
        print("%s%s  [%s; %s]" % (f.name, "  (hidden)" if f.hidden else "", "; ".join(f.styles()), where))
    return 0


def main():
    import appconf
    appconf.migrate()
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    if args[:1] == ["--keys"]:
        print(cli.markdown_table(KEYS) if hasattr(cli, "markdown_table") else "\n".join(KEYS))
        return 0
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, options_file(), stopped=stopped_state, strict=True)
    if args[:1] == ["--install"]:
        return cmd_install(args[1:])
    if args[:1] == ["--list"]:
        return cmd_list(args[1:])
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    view = None
    if args[:1] == ["--view"]:
        if len(args) != 2:
            print("nfua-fontmgr: --view needs one font file", file=sys.stderr)
            return 2
        view = args[1]
    elif len(args) == 1 and not args[0].startswith("-"):
        view = args[0]
    elif args:
        print("nfua-fontmgr: unknown argument %s (see --help)" % args[0], file=sys.stderr)
        return 2
    if view is not None:
        if view.startswith("file://"):
            from urllib.parse import unquote, urlparse
            view = unquote(urlparse(view).path)
        view = os.path.abspath(view)
        if not os.path.isfile(view):
            print("nfua-fontmgr: no such file: %s" % view, file=sys.stderr)
            return 1
    reply = instance.ask(SOCK, ("VIEW\t" + view) if view else "SHOW", timeout=5)
    if reply:
        if reply.startswith("ERR"):
            print("nfua-fontmgr: %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print("nfua-fontmgr: the open Fonts window does not answer", file=sys.stderr)
        return 1
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(view)


if __name__ == "__main__":
    sys.exit(main())
