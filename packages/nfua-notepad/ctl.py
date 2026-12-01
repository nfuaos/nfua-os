"""Outside control of Notepad: ``notepad --status | --get KEY | --set KEY=VALUE | --keys [--json]``
(no window, no display needed).

--keys prints the key table in the shell's common form (nfua_common.cli: the README table, or with
--json the editor description Settings builds its page from); it reads and writes no file.

--set writes the settings file (merged with what is there, atomic) and tells every running Notepad
(SIGUSR1; only processes that registered themselves, with a matching start time) to follow it at once.
Running windows never write an old value back: Settings.save() merges only what the process changed.
"""

import json
import os
import signal
import sys

import wire  # noqa: F401
import session as SS
from nfua_common import paths as NPATHS
from nfua_common import cli as CK
from nfua_common import theme as THEME

EOLS = {"lf": "\n", "unix": "\n", "crlf": "\r\n", "cr": "\r", "mac": "\r", "macintosh": "\r"}
EOL_OUT = {"\n": "lf", "\r\n": "crlf", "\r": "cr"}


def _eol(v):
    if str(v).lower() in EOLS:
        return EOLS[str(v).lower()]
    if v in EOL_OUT:                      # the stored form
        return v
    raise ValueError("must be lf, crlf or cr")


def _family(v):
    if v is None or str(v).lower() in ("", "default", "null"):
        return None
    return CK.Text(None, max=200).parse(v)


# key -> nfua_common.cli kind (parsing, ranges, help)
KEYS = {
    "wrap": CK.Bool(False, "Format > Word Wrap"),
    "statusbar": CK.Bool(True, "View > Status Bar"),
    "zoom": CK.Int(100, 10, 500, "zoom percent"),
    "theme": CK.Word("follow", ("follow", "dark", "light"), "View > Theme: follow the shell, or pin Dark / Light"),
    "dark": CK.Bool(False, "old View > Dark Theme: true = theme dark, false = follow the shell"),
    "super": CK.Bool(False, "View > Super User Mode"),
    "restore_unsaved": CK.Bool(True, "View > Restore Unsaved Text on Start"),
    "keep_on_close": CK.Bool(False, "View > Keep Unsaved Text When Closing"),
    "font_family": CK.Custom(None, _family, "font family; default = the shell's ui font role", takes="name or default"),
    "font_style": CK.Text("", "font style name, e.g. Regular, Bold", max=100),
    "font_pt": CK.Num(11.0, 1, 200, "font size in points"),
    # default in the form --get / --status show ("lf"); the file stores the characters themselves
    "new_eol": CK.Custom("lf", _eol, "line ending of new files", takes="lf, crlf, cr"),
}


# ---- registry of running Notepad processes ------------------------------------------------------

def rundir():
    d = os.environ.get("NFUA_NOTEPAD_RUNDIR")
    if d:
        return d
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base and os.path.isdir(base):
        return NPATHS.runtime_dir("notepad")
    return f"/tmp/nfua-notepad-{os.getuid()}"


def register():
    try:
        d = rundir()
        os.makedirs(d, mode=0o700, exist_ok=True)
        with open(os.path.join(d, str(os.getpid())), "w") as f:
            f.write(str(SS._start_time(os.getpid())))
    except OSError:
        pass


def unregister():
    try:
        os.unlink(os.path.join(rundir(), str(os.getpid())))
    except OSError:
        pass


def running():
    """pids of live registered Notepads (stale entries are removed)."""
    out = []
    d = rundir()
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        if not n.isdigit():
            continue
        p = os.path.join(d, n)
        try:
            with open(p) as f:
                start = f.read().strip()
        except OSError:
            continue
        cur = SS._start_time(int(n))
        if cur is not None and str(cur) == start:
            out.append(int(n))
        else:
            try:
                os.unlink(p)
            except OSError:
                pass
    return sorted(out)


# ---- front end ----------------------------------------------------------------------------------

def _module():
    m = sys.modules.get("notepad")
    if m is not None and hasattr(m, "Settings"):
        return m
    main = sys.modules.get("__main__")
    if main is not None and hasattr(main, "Settings"):
        return main
    import notepad
    return notepad


def _view(data):
    d = {k: data[k] for k in KEYS if k != "dark"}
    d["dark"] = data["theme"] == "dark"
    d["new_eol"] = EOL_OUT.get(d["new_eol"], "lf")
    return d


def keys(args):
    """``--keys [--json]``: the settable keys (key, values, default, what it does). Pure: no settings
    file, no registry, no window."""
    if args not in ([], ["--json"]):
        return _err("usage: notepad --keys [--json]")
    print(json.dumps(CK.keys_json(KEYS), indent=1, ensure_ascii=False) if args else CK.markdown_table(KEYS))
    return 0


def cli(args):
    cmd = args[0]
    if cmd == "--keys":
        return keys(args[1:])
    N = _module()
    st = N.Settings()                       # read-only unless --set
    if cmd == "--status":
        pids = running()
        out = {"app": "nfua-notepad", "version": N.VERSION, "running": bool(pids), "pids": pids,
               "settings_file": N.SETTINGS_PATH, "settings": _view(st.data),
               "keys": {k: v.help for k, v in KEYS.items()}}
        out.update(THEME.status_fields("apps", has_light=True, setting=st.data["theme"]))
        print(json.dumps(out, indent=1))
        return 0
    if cmd == "--get":
        if len(args) != 2:
            return _err("usage: notepad --get KEY")
        if args[1] not in KEYS:
            return _err(f"unknown key {args[1]!r} (known: {', '.join(KEYS)})")
        print(json.dumps(_view(st.data)[args[1]]))
        return 0
    # --set KEY=VALUE  or  --set KEY VALUE
    rest = args[1:]
    if len(rest) == 1 and "=" in rest[0]:
        key, val = rest[0].split("=", 1)
    elif len(rest) == 2:
        key, val = rest
    else:
        return _err("usage: notepad --set KEY=VALUE")
    try:
        new = CK.parse(KEYS, key, val)
    except CK.Bad as e:
        return _err(f"bad value: {e}")
    if key == "dark":                       # the old key: on = pin dark, off = back to following the shell
        key, new = "theme", ("dark" if new else "follow")
    st[key] = new
    st.save()
    for pid in running():
        try:
            os.kill(pid, signal.SIGUSR1)
        except OSError:
            pass
    return 0


def _err(msg):
    sys.stderr.write(msg + "\n")
    return 2
