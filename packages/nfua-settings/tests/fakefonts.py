#!/usr/bin/env python3
"""Stand-in for the library's nfua-fonts in the test sandbox: never the real one, never the real
fontconfig, xsettings or X resources. State: $W/fonts-state.json {"smoothing", "written", "mixed"};
every call is logged to $NFUA_SETTINGS_CALLS as "nfua-fonts args". $W/fonts.fail makes a change fail
(exit 3, as the library's refusal). Output as nfua-fonts 0.1.22 prints it."""
import json
import os
import sys

STATE = lambda: os.path.join(os.environ["W"], "fonts-state.json")   # noqa: E731


def seed(W, smoothing="off", mixed=False):
    with open(os.path.join(W, "fonts-state.json"), "w") as f:
        json.dump({"smoothing": smoothing, "written": None, "mixed": mixed, "history": []}, f)


def status(st):
    on = st["smoothing"] == "on"
    fc = {"antialias": "true" if on else "false", "hinting": "true", "hintstyle": "hintslight", "rgba": "none"}
    xs = {"Antialias": "1" if on else "0", "Hinting": "1", "HintStyle": "hintslight" if on else "hintfull", "RGBA": "none"}
    xr = {"Xft.antialias": "1" if on else "0", "Xft.hinting": "1", "Xft.hintstyle": xs["HintStyle"], "Xft.rgba": "none"}
    if st.get("mixed"):
        xr["Xft.antialias"] = "0" if on else "1"
    return {"setting": {"smoothing": st["smoothing"], "written": st["written"], "file": "fonts.json", "pinned": False},
            "fontconfig": {"file": "fonts.conf", "exists": True, "values": fc, "agree": True},
            "xsettings": {"values": xs, "xfsettingsd": True, "agree": True},
            "xresources": {"values": xr, "agree": not st.get("mixed")},
            "agree": not st.get("mixed")}


def main(args):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("nfua-fonts %s\n" % " ".join(args))
    with open(STATE()) as f:
        st = json.load(f)
    if args == ["--status"]:
        print(json.dumps(status(st), indent=1))
        return 0
    if os.path.exists(os.path.join(os.environ["W"], "fonts.fail")) and args[:1] in (["--smoothing"], ["--undo"]):
        print("nfua-fonts: refused: a test against the real session", file=sys.stderr)
        return 3
    if len(args) == 2 and args[0] == "--smoothing" and args[1] in ("on", "off"):
        st["history"].append(st["smoothing"])
        st.update(smoothing=args[1], written="2026-11-16 12:00:00", mixed=False)
    elif args == ["--undo"]:
        if not st["history"]:
            print("nfua-fonts: nothing to undo")
            return 0
        st["smoothing"] = st["history"].pop()
    else:
        print("usage: nfua-fonts --status | --smoothing on|off | --undo", file=sys.stderr)
        return 2
    with open(STATE(), "w") as f:
        json.dump(st, f)
    print("font smoothing %s: fontconfig, xsettings (live), Xft X resources, setting" % st["smoothing"])
    print("backup: ~/.local/state/nfua/shell/fonts-backup/20261116-120000/")
    print("change only after a restart: Notepad (pid 4242), Twin Commander (pid 4343)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
