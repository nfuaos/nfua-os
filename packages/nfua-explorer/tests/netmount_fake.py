"""netmount_helper.run() against a fake GVfs mount operation (tests/mapdrive_test.py runs this
in its own process; no gvfs, no network, no share).  The fake file plays what gvfs' smb backend
does: it emits ask-password on the helper's real Gio.MountOperation (again after a refused
answer), or ask-question, and finishes like gvfs (FAILED_HANDLED "Password dialog cancelled"
after Cancel, ALREADY_MOUNTED, success).  Prints one JSON object: {scenario: result}.
    python3 tests/netmount_fake.py <explorer folder>"""
import json
import sys

sys.path.insert(0, sys.argv[1])
import gi                                                   # noqa: E402
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib                         # noqa: E402

FLAGS = Gio.AskPasswordFlags.NEED_USERNAME | Gio.AskPasswordFlags.NEED_DOMAIN | Gio.AskPasswordFlags.NEED_PASSWORD


class FakeShare:
    """`asks`: does gvfs need a password (no keyring item, not a guest share); `good`: the
    (user, domain, password) it takes; `question`: it asks a question instead; `already`."""

    def __init__(self, asks=True, good=None, question=False, already=False):
        self.asks, self.good, self.question, self.already = asks, good, question, already
        self.replies, self.error = [], None

    def mount_enclosing_volume(self, flags, op, cancellable, callback):
        GLib.idle_add(self._go, op, callback)

    def _go(self, op, callback):
        op.connect("reply", lambda o, r: self.replies.append({
            "result": r.value_nick, "user": o.get_username(), "domain": o.get_domain(),
            "password": o.get_password(), "save": o.get_password_save().value_nick,
            "anonymous": o.get_anonymous()}))
        if self.already:
            self.error = GLib.Error.new_literal(Gio.io_error_quark(), "Location is already mounted",
                                                int(Gio.IOErrorEnum.ALREADY_MOUNTED))
        elif self.question:
            op.emit("ask-question", "Trust this server?", ["Yes", "No"])
            if self.replies[-1]["result"] != "handled":
                self.error = GLib.Error.new_literal(Gio.io_error_quark(), "Operation was cancelled",
                                                    int(Gio.IOErrorEnum.FAILED_HANDLED))
        elif self.asks:
            for _ in range(5):                    # gvfs asks again after a refused answer
                op.emit("ask-password", "Authentication Required\nEnter user and password for share “Secret”"
                        " on “srv”:", "bob", "WORKGROUP", FLAGS)
                last = self.replies[-1]
                if last["result"] != "handled":
                    self.error = GLib.Error.new_literal(Gio.io_error_quark(), "Password dialog cancelled",
                                                        int(Gio.IOErrorEnum.FAILED_HANDLED))
                    break
                if (last["user"], last["domain"], last["password"]) == self.good:
                    break
        callback(self, None)
        return False

    def mount_enclosing_volume_finish(self, res):
        if self.error is not None:
            raise self.error
        return True


import netmount_helper as H                                 # noqa: E402

GOOD = ("bob", "WORKGROUP", sys.stdin.read().strip())        # the secret comes over stdin here too
out = {}


def case(name, share, creds):
    code, message = H.run("smb://srv/Secret/", creds, gfile=share, timeout=10)
    out[name] = {"code": code, "message": message,
                 "replies": [dict(r, password=bool(r["password"])) for r in share.replies],
                 "secret_seen": any(r["password"] == GOOD[2] for r in share.replies)}


case("probe_asks", FakeShare(good=GOOD), {})
case("probe_keyring", FakeShare(asks=False), {})
case("probe_already", FakeShare(already=True), {})
case("good", FakeShare(good=GOOD), {"user": "bob", "domain": "WORKGROUP", "password": GOOD[2], "remember": True})
case("good_once", FakeShare(good=GOOD), {"user": "bob", "domain": "", "password": GOOD[2]})
case("wrong", FakeShare(good=GOOD), {"user": "bob", "domain": "WORKGROUP", "password": "nope"})
case("question", FakeShare(question=True), {})
print(json.dumps(out))
