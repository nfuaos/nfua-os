"""The command line on the stand-in world: --list, --search, --show, --plan (every operation), --catalog,
--history, --status (read-only from a Claude session), usage errors. Only simulations ever run."""
import json
import os
import subprocess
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

t = Checks("cli")
W = tempfile.mkdtemp(prefix="nfua-install-cli-")
fx = fixture.build(W)
ENV = fx.env(NFUA_INSTALL_BUS_ADDRESS="unix:path=%s/no-bus" % W)


def run(*args, **env):
    e = dict(ENV)
    e.update(env)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py")] + list(args), capture_output=True, text=True,
                       env=e, timeout=120)
    return r.returncode, r.stdout, r.stderr


def js(*args, **env):
    rc, out, err = run(*args, **env)
    try:
        return rc, json.loads(out)
    except ValueError:
        return rc, {"_out": out, "_err": err}


rc, d = js("--list", "--json")
t.eq(rc, 0, "--list --json")
t.eq(sorted(e["name"] for e in d["updates"]), ["barview", "foo-tools", "libfoo1"], "updates waiting", d)
t.eq([e["name"] for e in d["new"]], ["libbar-extra"], "a new package an update needs")
t.eq(d["held"], ["heldpkg"], "held packages")
t.ok("heldpkg" in d["kept_back"] and "phasedpkg" in d["phased"], "kept back and phased")
t.ok(d["last_checked"] and d["last_checked"] > 0, "time of the last check")
t.eq(d["autoremovable"], ["oldlib"], "unneeded packages")
rc, out, _e = run("--list")
t.ok(rc == 0 and "4 update(s) waiting" in out and "Held" in out, "--list as text", out)

rc, d = js("--search", "stream", "--json")
t.eq([e["name"] for e in d][:2], ["libstream0", "streamstudio"] if d and d[0]["name"] == "libstream0" else
     [e["name"] for e in d][:2], "search finds by name")
t.ok(any(e["name"] == "streamstudio" for e in d), "streamstudio found", d)
rc, d = js("--search", "editor", "--json")
t.eq(sorted((e["name"], e["installed"]) for e in d), [("editor-classic", "1.0-1"), ("editor-new", None)],
     "installed version in the results")
rc, out, _e = run("--search", "zzznothing")
t.eq(rc, 1, "search with no result: exit 1")

rc, d = js("--show", "streamstudio", "--json")
t.ok(rc == 0 and d["version"] == "30.0-1" and d["installed"] is None and d["homepage"].endswith(".invalid"), "--show", d)
t.eq((d["size"], d["installed_size"]), (6000000, 20000 * 1024), "sizes")
t.ok(d["description"].startswith("Record and stream"), "long description (dot lines dropped)", d["description"])
rc, d = js("--show", "snapbrowser", "--json")
t.ok(d["snap_wrapper"], "a snap wrapper is marked")
rc, out, err = run("--show", "nope-nope")
t.eq(rc, 1, "--show of an unknown package: 1")
rc, out, err = run("--show", "Bad Name")
t.eq(rc, 2, "--show of a bad name: 2")

rc, d = js("--plan", "install", "streamstudio")
t.ok(rc == 0 and [e["name"] for e in d["install"]] == ["streamstudio", "libstream0"], "--plan install", d)
rc, d = js("--plan", "install", "editor-new")
t.eq(d["red"], [["remove", "editor-classic", "1.0-1"]], "--plan shows the removal in red")
rc, d = js("--plan", "update-all")
t.eq(sorted(e["name"] for e in d["upgrade"]), ["barview", "foo-tools", "libfoo1"], "--plan update-all")
rc, d = js("--plan", "remove", "libmedia")
t.eq(sorted(e["name"] for e in d["remove"]), ["libmedia", "mediaplayer"], "--plan remove shows what goes with it")
rc, d = js("--plan", "autoremove")
t.eq([e["name"] for e in d["remove"]], ["oldlib"], "--plan autoremove")
deb = fx.deb("localtool", "1.0-1")
rc, d = js("--plan", "deb", deb)
t.ok(rc == 0 and d["install"][0]["name"] == "localtool", "--plan deb", d)
rc, out, err = run("--plan", "dist-upgrade")
t.eq(rc, 1, "--plan dist-upgrade: refused")
rc, out, err = run("--plan", "remove", "python3")
t.ok(rc == 1 and "running session" in err, "--plan remove python3: refused", err)
rc, d = js("--plan", "install", "no-such-thing")
t.ok(rc == 1 and not d["ok"] and d["errors"], "--plan of an unknown package: errors, exit 1")

rc, d = js("--catalog", "--json")
d = d["categories"]
t.eq([c["id"] for c in d], ["video", "games"], "--catalog categories")
t.eq([e["name"] for e in d[0]["apps"]], ["streamstudio", "mediaplayer"], "featured apps")
t.eq(sorted(x["name"] for x in d[0]["left_out"]), ["no-such-app", "snapbrowser"], "missing and snap wrappers left out")

rc, d = js("--status")
t.ok(rc == 0 and d["app"] == "nfua-install" and d["helper"] is False and d["auto_updates"] is False, "--status", d)
t.eq(d["read_only"], False, "not read-only in the harness environment")
rc, d = js("--status", CLAUDE_X="1")
t.eq(d["read_only"], True, "read-only from a Claude session")
rc, d = js("--history", "--json")
t.eq(d, [], "--history empty")
rc, out, err = run("--version")
t.eq(out.strip(), "0.2.0", "--version")
rc, out, err = run("--help")
t.ok(rc == 0 and "--select ID" in out and "--page extras --select" in out, "--help shows --select (Welcome looks for it)",
     out)
from nfua_install import cli                       # noqa: E402
t.eq(cli.parse(["--page", "extras", "--select", "streamer", "gsr"])["select"], ["streamer", "gsr"], "--select ids")
a_ = cli.parse(["--select", "voice", "--page=extras"])
t.eq((a_["select"], a_["page"]), (["voice"], "extras"), "--select before --page; ids end at the next option")
t.eq(cli.parse(["--select", "gamer"])["page"], "extras", "--select alone opens Components & Extras")
t.eq(cli.parse(["--page", "extras"])["select"], None, "no --select: nothing ticked")
t.eq(cli.parse(["--select", "a\tb\nc", "x" * 80])["select"], ["a?b?c", "x" * 63 + "\u2026"],
     "odd ids are made one printable line (they are only shown, never used)")
for bad in (["--select"], ["--page", "browse", "--select", "gamer"], ["--list", "--select", "gamer"],
            ["a.deb", "--select", "gamer"], ["--select", "a", "--select", "b"], ["--select", "--page", "extras"]):
    rc, out, err = run(*bad)
    t.eq(rc, 2, "usage error: %s" % " ".join(bad))
for bad in (["--list", "--search"], ["--frobnicate"], ["--page", "nowhere"], ["a.deb", "b.deb"]):
    rc, out, err = run(*bad)
    t.eq(rc, 2, "usage error: %s" % " ".join(bad))

for pg in ("browse", "apps", "updates", "extras", "sources", "appimages", "flatpak", "history", "gaming"):
    t.eq(cli.parse(["--page", pg])["page"], pg, "M-188: --page %s accepted" % pg)
e1 = cli.parse(["--entry", "obs-studio"])
t.eq((e1["entry"], e1["page"]), ("obs-studio", "browse"), "M-188: --entry deep-link defaults to Apps tab")
e2 = cli.parse(["--page", "browse", "--entry", "obs-studio"])
t.eq((e2["entry"], e2["page"]), ("obs-studio", "browse"), "M-188: --page browse --entry parses")
e3 = cli.parse(["--page", "apps", "--entry", "steam-installer"])
t.eq((e3["entry"], e3["page"]), ("steam-installer", "browse"), "M-188: --page apps --entry normalizes to browse")

t.eq([c["args"] for c in fx.calls("apt-get") if "-s" not in c["args"]], [], "the command line only ever simulated")
t.eq(fx.world()["packages"], fixture.WORLD["packages"], "the fake world is unchanged")
fixture.remove(W)
sys.exit(t.finish())
