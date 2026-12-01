"""A curated entry like "Classic web fonts" at the helper: the archive component turned on in the same install
(copy of the sources kept, PPAs untouched), the package's licence (accept; decline with exit 0 like the real
installer = rolled back), the files it must leave behind (a download that times out with "Still working"
heartbeats, one that half-finishes, then a Retry = reinstall that succeeds), refusals. Stand-ins only.
"""
import glob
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

os.environ["NFUA_TEST_HEARTBEAT"] = "1"
import busfix                                      # noqa: E402
import fixture                                     # noqa: E402
from nfua_install import aptread, client           # noqa: E402

t = Checks("curated")
W = tempfile.mkdtemp(prefix="nfua-install-cur-")
fx = fixture.build(W)
fx.apply_env()
bus = busfix.start(fx)
R = fx.root
PKG, DEP, Q = "fonts-core-installer", "fetch-tool", "fonts-core/accepted-eula"
FOLDER = "/usr/share/fonts/truetype/corefonts-test"
EXPECT = {"folder": FOLDER, "glob": "*.ttf", "min": 10}
UBUNTU = ("Types: deb\nURIs: http://archive.ubuntu.com/ubuntu\nSuites: resolute resolute-updates\n"
          "Components: main universe restricted\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n")
PPA = "Types: deb\nURIs: http://ppa.launchpad.net/someone/thing/ubuntu\nSuites: resolute\nComponents: main\n"


def setup(component_on=False, results=("ok",), seconds=3):
    fx.reset()
    sd = os.path.join(R, "etc/apt/sources.list.d")
    os.makedirs(sd, exist_ok=True)
    open(os.path.join(sd, "ubuntu.sources"), "w").write(UBUNTU.replace("restricted", "restricted multiverse")
                                                         if component_on else UBUNTU)
    open(os.path.join(sd, "someone-thing.sources"), "w").write(PPA)
    for f in glob.glob(os.path.join(R + FOLDER, "*")):
        os.unlink(f)
    w = fx.world()
    pkg = fixture.pkg(None, "3.8-1", "Installer for core fonts", depends=[DEP], needs_true=Q, decline_exit=0,
                      debconf=[{"name": Q, "type": "boolean", "description": "Do you accept the licence terms?",
                                "default": "false"}],
                      data_download={"folder": FOLDER, "count": 12, "results": list(results), "seconds": seconds})
    w["components"] = {"multiverse": {PKG: pkg}}
    if component_on:
        w["packages"][PKG] = pkg
    w["packages"][DEP] = fixture.pkg(None, "1.0-1", "downloads files", auto=True)
    fx._write(w)


def run(req, answer="true"):
    prog = []
    r = dict(req)
    r.setdefault("accept", {"remove": [], "downgrade": []})
    try:
        res = client.Client(bus.address).run(r, on_progress=lambda *a: prog.append(a),
                                             on_question=(lambda qs: {Q: answer}) if answer is not None else None)
        return res, prog, None
    except client.ServiceError as e:
        return None, prog, e


def fonts():
    return len(glob.glob(os.path.join(R + FOLDER, "*.ttf")))


try:
    # multiverse off: turned on in the same install, licence accepted, fonts arrive
    setup(component_on=False)
    t.eq(aptread.components(R), {"main", "universe", "restricted"}, "the fake archive has no multiverse")
    res, prog, e = run({"op": "install", "packages": [PKG], "components": ["multiverse"], "expect": EXPECT})
    t.ok(e is None and res["ok"], "install with the component turned on first", e and e.message or res)
    src = open(os.path.join(R, "etc/apt/sources.list.d/ubuntu.sources")).read()
    t.ok("Components: main universe restricted multiverse" in src, "multiverse added to the archive entry", src)
    t.eq(open(os.path.join(R, "etc/apt/sources.list.d/someone-thing.sources")).read(), PPA, "a PPA is not touched")
    t.ok(glob.glob(os.path.join(R, "var/lib/nfua-install/sources-backup/ubuntu.sources.*")),
         "a copy of the old sources file is kept")
    upd = [c["args"] for c in fx.calls("apt-get") if "update" in c["args"] and "-s" not in c["args"]]
    t.ok(upd, "the package lists were read again in the same job")
    t.eq((fx.pkgs()[PKG]["installed"], fx.pkgs()[DEP]["installed"], fonts()), ("3.8-1", "1.0-1", 12),
         "installed, its dependency too, the fonts arrived")
    t.eq(res.get("expect"), {"folder": FOLDER, "found": 12, "min": 10}, "the result says what was checked")
    t.eq(len([c for c in bus.polkit_calls() if c["action"].endswith("change")]), 1, "one password for it all")

    # the download times out: "Still working" heartbeats, a failed install; Retry (reinstall) succeeds
    setup(component_on=True, results=("timeout", "ok"), seconds=4)
    res, prog, e = run({"op": "install", "packages": [PKG], "expect": EXPECT})
    t.ok(e is None and not res["ok"] and res.get("expect_failed") and fonts() == 0,
         "a download that timed out: the install counts as failed", res)
    t.ok(any("Still working" in p[2] for p in prog), "heartbeats while nothing was said (never a silent wait)",
         [p for p in prog if p[0] == "install"][-3:])
    t.ok("did not arrive" in res.get("note", ""), "the note says the files did not arrive", res.get("note"))
    t.ok("expected files missing" in bus.log(), "the helper's log records the failure")
    res, prog, e = run({"op": "reinstall", "packages": [PKG], "expect": EXPECT})
    t.ok(e is None and res["ok"] and fonts() == 12, "Retry: reinstall runs the download again; the fonts arrive", res)
    real = [c["args"] for c in fx.calls("apt-get") if "-s" not in c["args"]][-1]
    t.ok("--reinstall" in real, "Retry is apt-get install --reinstall", real)

    # half the files: still a failed install
    setup(component_on=True, results=("half",))
    res, prog, e = run({"op": "install", "packages": [PKG], "expect": EXPECT})
    t.ok(e is None and not res["ok"] and res.get("expect", {}).get("found") == 6, "half the fonts: failed (6 of 10)",
         res.get("expect"))

    # declined, the way the real installer does it (exit 0, no fonts): rolled back
    setup(component_on=True)
    res, prog, e = run({"op": "install", "packages": [PKG], "expect": EXPECT}, answer="false")
    t.ok(e is None and not res["ok"] and res.get("declined") == [Q], "declined: not a finished install", res)
    t.eq(sorted(res.get("cleaned", [])), sorted([PKG, DEP]), "what it added was removed again")
    t.eq((fx.pkgs()[PKG]["installed"], fx.pkgs()[DEP]["installed"], fonts()), (None, None, 0), "nothing left")

    # the package lists cannot be read again after the component was turned on: the sources are put back
    setup(component_on=False)
    fx.set(update_fail=True)
    sd = os.path.join(R, "etc/apt/sources.list.d")
    res, prog, e = run({"op": "install", "packages": [PKG], "components": ["multiverse"], "expect": EXPECT})
    t.ok(e is not None and e.kind == "Failed" and "put back" in e.message, "apt-get update failed: the install fails "
         "and says the sources were put back", e and (e.kind, e.message))
    t.eq(open(os.path.join(sd, "ubuntu.sources")).read(), UBUNTU, "the archive entry is exactly as before (no "
         "multiverse left switched on)")
    t.eq(open(os.path.join(sd, "someone-thing.sources")).read(), PPA, "the PPA is untouched")
    t.eq(sorted(os.listdir(sd)), ["someone-thing.sources", "ubuntu.sources"], "no temporary file left in sources.list.d")
    t.eq(fx.pkgs().get(PKG, {}).get("installed"), None, "nothing installed")
    t.ok("sources put back: /etc/apt/sources.list.d/ubuntu.sources" in bus.log(), "the helper's log says so")
    fx.set(update_fail=False)

    # refusals before any password
    n = len(bus.polkit_calls())
    for bad, what in (({"op": "update", "packages": [PKG], "components": ["multiverse"]}, "components with an update"),
                      ({"op": "install", "packages": [PKG], "components": ["main"]}, "a component not on the list"),
                      ({"op": "install", "packages": [PKG], "components": ["multiverse", "multiverse"]}, "twice"),
                      ({"op": "install", "packages": [PKG], "expect": {"folder": "/etc", "min": 1}}, "expect /etc"),
                      ({"op": "install", "packages": [PKG], "expect": {"folder": "/usr/share/../etc", "min": 1}},
                       "expect with .."),
                      ({"op": "install", "packages": [PKG], "expect": {"folder": FOLDER, "glob": "*;rm", "min": 1}},
                       "a pattern that is not simple"),
                      ({"op": "remove", "packages": [PKG], "expect": EXPECT}, "expect with a removal")):
        res, prog, e = run(bad, answer=None)
        t.eq(e and e.kind, "Invalid", "refused: %s" % what, e and e.message)
    t.eq(len(bus.polkit_calls()), n, "no password prompt for those")
    # one-line sources.list: comments kept
    txt, ch = aptread.add_component("deb http://archive.ubuntu.com/ubuntu resolute main universe # mine\n"
                                    "deb http://ppa.launchpad.net/a/b/ubuntu resolute main\n", "multiverse", False)
    t.ok(ch and txt.startswith("deb http://archive.ubuntu.com/ubuntu resolute main universe multiverse # mine") and
         txt.endswith("ubuntu resolute main\n"), "sources.list: the archive line gets it (comment kept), the PPA not",
         txt)
finally:
    bus.stop()
    fixture.remove(W)
sys.exit(t.finish())
