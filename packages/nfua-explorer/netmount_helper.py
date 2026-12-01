#!/usr/bin/env python3
"""Mount one network location through gvfs (Gio's MountOperation) for netmap.mount.

    netmount_helper.py <uri>      stdin: JSON, {} or {"user", "domain", "password", "remember"}

Every share mount goes through here, so "this share wants a user name and password" is gvfs'
own ask-password signal, not text read out of `gio mount`'s (translated) prompts:
  - stdin {} (no credentials): gvfs uses what it has (its keyring item, a guest share); when it
    asks for a password the helper answers Cancel and exits 3 (= show the credentials dialog);
  - credentials given: the first ask-password gets them; a second one (the answer was refused)
    is answered Cancel and the helper exits 3 with "Access denied".
The password comes only over stdin, never on a command line, in the environment or in a file, and
is never printed.  "remember": gvfs stores the credentials in the login keyring itself, as its own
new item (Gio.PasswordSave.PERMANENTLY); otherwise they are used for this mount only (NEVER).
Nothing else of the keyring is read or changed.  Questions (ask-question) are never answered
blindly: Cancel.

Exit 0 = mounted (or it was already); 1 = the error on stderr; 2 = bad use; 3 = needs credentials
(or they were refused); 4 = the Python GObject bindings are missing (netmap falls back to gio)."""
import json
import sys

OK, FAILED, USAGE, NEEDS_CREDENTIALS, NO_BINDINGS = 0, 1, 2, 3, 4


def run(uri, creds, gfile=None, timeout=80):
    """Mount `uri`; (exit code, message).  `gfile` = the Gio.File to mount (tests: a stand-in
    that plays gvfs' mount operation); else Gio.File.new_for_uri(uri)."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib

    loop = GLib.MainLoop()
    state = {"asked": 0, "error": None, "needs": False}
    op = Gio.MountOperation()

    def ask_password(op, message, default_user, default_domain, flags):
        state["asked"] += 1
        if not creds or state["asked"] > 1:  # nothing to answer with / the answer was refused
            state["needs"] = True
            op.reply(Gio.MountOperationResult.ABORTED)
            return
        if creds.get("user"):
            op.set_anonymous(False)
            op.set_username(creds["user"])
            op.set_domain(creds.get("domain") or default_domain or "")
            op.set_password(creds.get("password") or "")
        else:
            op.set_anonymous(True)
        op.set_password_save(Gio.PasswordSave.PERMANENTLY if creds.get("remember") else Gio.PasswordSave.NEVER)
        op.reply(Gio.MountOperationResult.HANDLED)

    def ask_question(op, message, choices):
        op.reply(Gio.MountOperationResult.ABORTED)       # never answer questions blindly

    op.connect("ask-password", ask_password)
    op.connect("ask-question", ask_question)

    def done(f, res):
        try:
            f.mount_enclosing_volume_finish(res)
        except GLib.Error as ex:
            if not ex.matches(Gio.io_error_quark(), Gio.IOErrorEnum.ALREADY_MOUNTED):
                state["error"] = ex.message or "Could not connect."
        loop.quit()

    def too_long():
        state["error"], state["late"] = "The network did not answer in time.", True
        loop.quit()
        return False

    f = gfile if gfile is not None else Gio.File.new_for_uri(uri)
    f.mount_enclosing_volume(Gio.MountMountFlags.NONE, op, None, done)
    tid = GLib.timeout_add_seconds(timeout, too_long)
    loop.run()
    if not state.get("late"):
        GLib.source_remove(tid)
    if state["needs"]:
        if state["asked"] > 1:
            return NEEDS_CREDENTIALS, "Access denied: the user name or password is incorrect."
        return NEEDS_CREDENTIALS, "The share asks for a user name and password."
    if state["error"]:
        return FAILED, state["error"]
    return OK, ""


def main():
    if len(sys.argv) != 2:
        print("usage: netmount_helper.py URI (credentials as JSON on stdin, {} for none)", file=sys.stderr)
        return USAGE
    uri = sys.argv[1]
    try:
        creds = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        print("bad credentials", file=sys.stderr)
        return USAGE
    if not isinstance(creds, dict):
        print("bad credentials", file=sys.stderr)
        return USAGE
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio  # noqa: F401
    except (ImportError, ValueError):
        print("The Python GObject bindings (python3-gi) are not installed.", file=sys.stderr)
        return NO_BINDINGS
    code, message = run(uri, creds)
    if message:
        print(message, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
