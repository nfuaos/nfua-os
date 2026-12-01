#!/usr/bin/env python3
"""Fast launcher for the explorer.

When an explorer is already running, the request goes to it over its local socket and
this process ends after a few milliseconds, without loading Qt or the explorer.  Only
when none answers is the explorer itself started (from its cached, compiled modules).

    run.py [folder | file:// URL | "This PC" | network address] [--select] [--quit] [--background]
        network address: smb://host[/share/path], \\\\host\\share\\path, sftp:// or ssh://[user@]host[:port]/path
        (mounted by the Explorer: guest cifs / sshfs with key login; ftp:// gets a message)

Outside hooks (hooks.py; README "Outside hooks"), none of them opens a window; the hook word
is the first argument; exit 0 done, 1 refused, 2 the command line is wrong:
    run.py --status                 JSON: pid, windows, file jobs, settings (reads only)
    run.py --get KEY                one setting as JSON
    run.py --set KEY VALUE | KEY=VALUE [KEY=VALUE ...]      prints the value(s) now in force
    run.py --keys [--json]          the table of those keys (README form; --json for editors):
                                    needs no running Explorer and no screen, asks nothing
    run.py --copy PATH... | --cut PATH... | --paste FOLDER      (needs a running Explorer)
    run.py --extract ARCHIVE [DEST] | --compress OUT.zip PATH...   (file jobs in the running Explorer)
    run.py --letters [--json]       the drives and their letters as JSON (README "Drive letters")
    run.py --set-letter TARGET LETTER|none    TARGET = mount point, /dev/..., label, //host/share or "D:"
    run.py --options [general|view|search]     Folder Options on that tab (README "Folder Options"):
                                    the running Explorer shows it, else this process shows only
                                    the dialog and ends when it closes (exit 0 then)
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import exwire as wire                               # noqa: E402  (finds the library; no Qt)

HOOKS = ("--status", "--get", "--set", "--keys")
ACTIONS = ("--copy", "--cut", "--paste", "--extract", "--compress")
OLD_COPY = "the running Explorer is from before this command existed: restart it (README \"Restart after code edits\")"


def server_path():
    """The socket of the running Explorer (the Desktop's bridge asks here too)."""
    return wire.server_path()


def hand_over(message):
    """True when a running explorer took the request (the Desktop's bridge calls this)."""
    r = wire.deliver(message)
    return bool(r) and not r.startswith("ERR")


def fail(text, code=1):
    sys.stderr.write("nfua-explorer: " + text + "\n")
    return code


def hook_main(args):
    """--status / --get / --set / --keys (nfua_common.cli).  Returns the exit code."""
    import json
    import hooks
    from nfua_common import cli
    if args[0] == "--keys":                # the key table only: no socket, no settings file
        return cli.run_hooks(args, hooks.APP, hooks.KEYS, None, None, strict=True)
    sock = wire.server_path()
    if wire.old_copy():                    # only until the Explorer of before 2026-11-15 is restarted
        if args[0] == "--set":
            return fail(OLD_COPY)
        st = cli.status(hooks.KEYS, None, hooks.config_path(), stopped=hooks.stopped_state)
        st.update(running=True, note=OLD_COPY)
        if args[0] == "--get":
            if len(args) != 2:
                return fail("usage: nfua-explorer --get KEY", 2)
            if args[1] not in hooks.KEYS:
                return fail("unknown key %r (known: %s)" % (args[1], ", ".join(hooks.KEYS)))
            print(json.dumps(st["settings"][args[1]], ensure_ascii=False))
        else:
            print(json.dumps(st, indent=1, ensure_ascii=False))
        return 0
    return cli.run_hooks(args, hooks.APP, hooks.KEYS, sock, hooks.config_path(),
                         stopped=hooks.stopped_state, strict=True)


def action_main(args):
    """--copy / --cut / --paste / --extract / --compress: done by the running Explorer."""
    cmd, rest = args[0], args[1:]
    paths = [os.path.abspath(os.path.expanduser(p)) for p in rest]
    if cmd == "--extract" and len(paths) not in (1, 2):
        return fail("--extract needs ARCHIVE [DEST]", 2)
    if cmd == "--compress" and len(paths) < 2:
        return fail("--compress needs OUT.zip PATH...", 2)
    if not paths or (cmd == "--paste" and len(paths) != 1):
        return fail(cmd + (" needs one folder" if cmd == "--paste" else " needs paths"), 2)
    if wire.old_copy():
        return fail(OLD_COPY)
    answer = wire.ask("PROPS:" + cmd[2:].upper() + "\t" + "\x1f".join(paths))
    if answer is None:
        return fail("the Explorer is not running")
    if answer.startswith("OK " + cmd[2:].upper()):
        return 0
    return fail(answer[4:] if answer.startswith("ERR ") else "the running Explorer did not answer the request")


OPTION_TABS = ("general", "view", "search")


def options_main(args):
    """--options [TAB]: the Folder Options dialog.  Exit 0 shown (or shown and closed, when this
    process had to show it), 1 the running Explorer refused or did not answer, 2 usage."""
    if len(args) > 2:
        return fail("usage: nfua-explorer --options [general|view|search]", 2)
    tab = (args[1] if len(args) == 2 else "general").strip().lower()
    if tab not in OPTION_TABS:
        return fail("unknown tab %r (general, view, search)" % args[1], 2)
    if wire.old_copy():
        return fail(OLD_COPY)
    r = wire.deliver("PROPS:OPTIONS\t" + tab)
    if r is None:                           # no Explorer: this process becomes it, for the dialog only
        sys.argv[1:] = []
        import explorer
        explorer.main(handed_over=True, options=tab)
        return 0
    if r.startswith("OK OPTIONS"):
        return 0
    if r.startswith("ERR "):
        return fail(r[4:])
    return fail("the running Explorer did not take the request (one from before --options existed "
                "needs a restart: README \"Restart after code edits\")")


def letters_main(args):
    """--letters [--json] / --set-letter TARGET LETTER: the running Explorer answers (its windows
    follow at once); with none running, the same check against the live drive list and a save of
    the letters key only.  Exit 0 done, 1 refused, 2 usage."""
    import json
    if args[0] == "--letters":
        if len(args) > 2 or (len(args) == 2 and args[1] != "--json"):
            return fail("usage: nfua-explorer --letters [--json]", 2)
        msg = "PROPS:LETTERS"
    else:
        if len(args) != 3:
            return fail("usage: nfua-explorer --set-letter TARGET LETTER|none", 2)
        letter = args[2].strip()
        if not (letter.lower() == "none" or (len(letter.rstrip(":")) == 1 and letter.rstrip(":").isalpha()
                                             and letter.rstrip(":").isascii())):
            return fail("a drive letter is A to Z (or none), not %r" % args[2], 2)
        if "\t" in args[1] or "\n" in args[1]:
            return fail("the target has a tab or a line break", 2)
        msg = "PROPS:LETTER\t" + args[1] + "\t" + letter
    if wire.old_copy():
        return fail(OLD_COPY)
    answer = wire.ask(msg, timeout=15)
    if answer is None:                      # no Explorer: the same code, on the settings file
        import core
        cfg = core.load_config()
        if args[0] == "--letters":
            print(json.dumps(core.letter_table(cfg), ensure_ascii=False))
            return 0
        entry, err = core.set_drive_letter(cfg, args[1], core.parse_letter(letter))
        if err:
            return fail(err)
        core.save_config(cfg)
        print(json.dumps(entry, ensure_ascii=False))
        return 0
    for ok in ("OK LETTERS ", "OK LETTER "):
        if answer.startswith(ok):
            print(answer[len(ok):])
            return 0
    if answer.startswith("ERR "):
        return fail(answer[4:])
    return fail("the running Explorer did not take the request (one from before --letters existed "
                "needs a restart: README \"Restart after code edits\")")


def is_net(arg):
    """smb://, sftp://, ssh://, ftp:// or \\\\server\\share: given to the Explorer as it is (it mounts it)."""
    import re
    return arg.startswith("\\\\") or re.match(r"(smb|sftp|ssh|ftp)://", arg, re.I) is not None


def is_place(arg):
    """trash: (the Recycle Bin) or a phone / camera folder (mtp://, afc://, gphoto2://): not a
    path, given to the Explorer as it is (the Desktop starts run.py with these when no Explorer
    runs; made absolute they were a missing folder and the window opened at This PC)."""
    import re
    return arg.startswith("trash:") or re.match(r"(mtp|afc|gphoto2)://", arg, re.I) is not None


def open_arg(arg, select=False):
    """The OPEN request's argument for a command-line argument: a path is made absolute (the
    running Explorer has another working folder); This PC, file://, network addresses, trash: and
    phone / camera addresses go as they are."""
    if arg and not arg.startswith("file://") and arg.lower() not in ("this pc", "pc") \
            and not is_net(arg) and not is_place(arg):
        arg = os.path.abspath(os.path.expanduser(arg))
    if arg and select:
        arg = "select:" + arg
    return arg


UNIT, UNIT_DESCRIPTION = "nfua-explorer", "File Explorer (background)"     # notes/briefs/fixed-unit-names.md


def to_unit(args):
    """--background started from the session's autostart or a terminal: become the fixed user unit
    nfua-explorer ("File Explorer (background)") through the library's restart helper, never a
    numbered copy.  True = handed over (this process ends).  Not when this already runs inside a
    unit (systemd sets INVOCATION_ID; the shell's --restart explorer starts it that way: a fixed-name
    start would stop its own unit), nor when an Explorer runs already (it is never stopped for
    this), nor inside a test sandbox without the library's restart test mode."""
    if "--in-unit" in args or os.environ.get("INVOCATION_ID"):
        return False
    if wire.ask("PING", timeout=1.0) is not None:
        return True                                   # an Explorer runs (or is busy): never stop it
    if wire.instance.lock_pid(path=wire.lock_path()) is not None:
        return True                                   # lifetime lock held: never stop the holder
    if wire.active_jobs() > 0:
        return True                                   # active file copy/move job: never restart over it
    try:
        from nfua_common import restart
    except ImportError:
        return False
    import pwd
    sandbox = os.path.realpath(os.path.expanduser("~")) != os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    if sandbox and not (wire.env("UNIT_TEST") and os.environ.get(restart.TEST)):
        return False                                  # tests start --background in place (they watch its pid)
    argv = [sys.executable, os.path.abspath(__file__), "--background", "--in-unit"]
    ok, _detail = restart.start_unit(argv, UNIT, description=UNIT_DESCRIPTION)
    return ok


def main():
    args = sys.argv[1:]
    if "--background" in args and to_unit(args):
        return
    if args and args[0] == "--options":
        sys.exit(options_main(args))
    if args and args[0] in ("--letters", "--set-letter"):
        sys.exit(letters_main(args))
    if args and args[0] in HOOKS:
        sys.exit(hook_main(args))
    if args and args[0] in ACTIONS:
        sys.exit(action_main(args))
    plain = [a for a in args if not a.startswith("--")]
    silent = False
    if "--background" not in args and "--native-frame" not in args:
        if "--quit" in args:
            force = "--force" in args
            njobs = 0 if force else wire.active_jobs()
            if njobs > 0:
                sys.exit(fail("refusing to quit while %d file job(s) are running (pass --force to stop anyway)" % njobs))
            r = wire.ask("QUIT\tforce" if force else "QUIT")
            if r == "":
                sys.exit(fail(wire.instance.hung_text("nfua-explorer", 2.5) + " (--quit)"))
            if r and r.startswith("ERR "):
                sys.exit(fail(r[4:]))
            return
        arg = open_arg(plain[0] if plain else "", "--select" in args)
        r = wire.deliver("OPEN\t" + arg)
        if r and not r.startswith("ERR"):
            return
        silent = r == ""                    # a running Explorer took the request and stays silent
        handed = True
    else:
        handed = False
    import explorer
    explorer.main(handed_over=handed, silent=silent)


if __name__ == "__main__":
    main()
