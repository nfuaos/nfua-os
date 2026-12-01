"""More Options > System Restore through the nfua-restore stand-in: reading (--status / --list), what is greyed
(missing, protection off, one point), "all but the newest" (pinned ones too), refusals passed on in its words,
and that Disk Cleanup only ever calls the command (never touches restore point files)."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402

t = Checks("restore")
W = tempfile.mkdtemp(prefix="nfua-cleanup-restore-")
fx = fixture.build(W)
for k, v in fx.env().items():
    os.environ[k] = v
from nfua_cleanup import restore                   # noqa: E402

SP = os.path.join(fx.root, "standin/restore.json")


def put(**kw):
    st = json.loads(json.dumps(fixture.RESTORE))
    st.update(kw)
    with open(SP, "w") as f:
        json.dump(st, f)


def calls():
    return [c["args"] for c in fx.calls() if c["cmd"] == "nfua-restore"]


def s_read():
    t.ok(restore.command() and restore.command().startswith(fixture.STANDINS), "the stand-in is the command found")
    st = restore.state()
    t.ok(st["installed"] and st["enabled"] and st["available"], "installed, protection on: available", st["reason"])
    t.eq(st["newest"]["id"], "20261120-090000", "the newest point is kept")
    t.eq(st["delete"], ["20261119-090000", "20261110-090000"], "every older point is offered, pinned too")
    t.eq([p["id"] for p in st["pinned"]], ["20261110-090000"], "the pinned one is named")
    t.eq(st["used_bytes"], 3 * 1024 ** 3, "used_bytes from --status --json")
    t.eq(calls()[-2:], [["--status", "--json"], ["--list", "--json"]], "read with --status --json and --list --json")


def s_greyed():
    put(enabled=False)
    st = restore.state()
    t.ok(not st["available"] and "turned off" in st["reason"], "protection off: greyed", st)
    put(points=fixture.RESTORE["points"][:1])
    st = restore.state()
    t.ok(not st["available"] and st["delete"] == [] and "no older" in st["reason"], "one point: greyed", st)
    put(points=[])
    st = restore.state()
    t.ok(not st["available"] and st["newest"] is None, "no point: greyed")
    os.environ["NFUA_CLEANUP_RESTORE"] = "nfua-restore-not-there"
    st = restore.state()
    t.ok(not st["installed"] and not st["available"] and "not installed" in st["reason"], "missing: greyed", st)
    ok, text = restore.delete_all_but_newest(["20261119-090000"])
    t.ok(not ok and "not installed" in text, "missing: delete says so", text)
    del os.environ["NFUA_CLEANUP_RESTORE"]
    put()


def s_refused():
    for how in ("NotAuthorized", "Dismissed", "Failed"):
        put(delete=how)
        n = len(calls())
        ok, text = restore.delete_all_but_newest(restore.state()["delete"])
        t.ok(not ok and ("refusal " + how) in text and "nfua-restore:" not in text,
             "%s: refused in its own words" % how, text)
        t.eq(len(json.load(open(SP))["points"]), 3, "%s: nothing deleted" % how)
        t.ok(calls()[n + 2][:1] == ["--delete"] and calls()[n + 2][-1] == "--yes", "through --delete ... --yes")
    put(enabled=False)
    ok, text = restore.delete_all_but_newest(["20261119-090000"])
    t.ok(not ok and "turned off" in text, "protection turned off meanwhile: its words", text)
    put()


def s_delete():
    before = sorted(os.listdir(fx.root))
    st = restore.state()
    ok, text = restore.delete_all_but_newest(st["delete"])
    t.ok(ok and text == "2 older restore points deleted.", "all but the newest deleted", text)
    t.eq([p["id"] for p in json.load(open(SP))["points"]], ["20261120-090000"], "only the newest is left")
    t.eq(calls()[-1], ["--delete", "20261119-090000", "20261110-090000", "--yes"], "the ids, then --yes")
    t.ok(not restore.state()["available"], "then greyed (no older point)")
    t.eq(sorted(os.listdir(fx.root)), before, "no file of its own touched outside the stand-in's state")
    put()
    ok, text = restore.delete_all_but_newest(["20261119-090000", "gone-id"])
    t.ok(not ok and "already gone" in text, "a point gone meanwhile is reported", text)
    src = open(os.path.join(REPO, "nfua_cleanup/restore.py")).read()
    t.ok("/var/lib/nfua-restore\n" not in src and "open(" not in src and "unlink" not in src and "rmtree" not in src,
         "restore.py never opens or removes files itself")
    put()


for fn in (s_read, s_greyed, s_refused, s_delete):
    t.section(fn, fn.__name__ + " ran to the end")
sys.exit(t.finish())
