"""Smart search (catalog/alternatives.json): the real table is well-formed (https pages of the makers, never an
installer file, prices, alternatives that exist); matching (case, partial, typos, a key inside a longer text,
no false hit for a place name); no card for a name that is itself a package; rows (unknown packages left out,
Flathub only when Flatpak is on, the curated fonts entry); Open in browser through the stand-in xdg-open; Pin as
app writes the menu entry in the test HOME (an app window through the stand-in browser, else xdg-open); unpin;
the command line. Stand-ins only.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402
from nfua_install import alternatives as alt       # noqa: E402

t = Checks("alternatives")
W = tempfile.mkdtemp(prefix="nfua-install-alt-")
fx = fixture.build(W)
fx.apply_env()

try:
    real = alt.load(alt.FILE)
    t.eq(alt.problems(real), [], "the real table is well-formed")
    hosts = {}
    for k, it in real["items"].items():
        if it["kind"] in ("web", "maker"):
            hosts[k] = it["url"].split("/")[2]
    t.eq(hosts, {"photopea": "www.photopea.com", "photoshop-web": "photoshop.adobe.com",
                 "express": "express.adobe.com", "figma": "www.figma.com", "canva": "www.canva.com",
                 "resolve": "www.blackmagicdesign.com"}, "web and maker items point at the makers' own sites")
    titles = {r["title"] for r in real["names"]}
    t.ok({"Photoshop", "Illustrator", "Premiere", "After Effects", "Lightroom", "Paint.NET", "InDesign", "Audition",
          "3ds Max", "Maya", "Clip Studio Paint", "Canva", "Classic web fonts"} <= titles, "the names asked for")
    want = {"Photoshop": ["gimp", "krita", "photopea", "photoshop-web"], "Illustrator": ["inkscape", "figma"],
            "Premiere": ["kdenlive", "shotcut", "resolve"], "After Effects": ["natron", "blender"],
            "Lightroom": ["darktable", "rawtherapee"], "InDesign": ["scribus"], "Audition": ["audacity", "ardour"],
            "3ds Max": ["blender"], "Maya": ["blender"], "Clip Studio Paint": ["krita"]}
    by = {r["title"]: r["alternatives"] for r in real["names"]}
    t.eq({k: by.get(k) for k in want}, want, "their alternatives, in order")
    t.ok(not any(r["title"] in ("OBS", "OBS Studio") for r in real["names"]), "OBS has no card (it is packaged)")
    bad = alt.problems({"items": {"x": {"kind": "web", "title": "X", "about": "x", "price": "free",
                                        "url": "https://mirror.example.com/setup.exe"},
                                  "y": {"kind": "web", "title": "Y", "about": "y", "price": "free",
                                        "url": "http://plain.example.com/"},
                                  "z": {"kind": "maker", "title": "Z", "about": "z", "price": "cheap",
                                        "url": "https://z.example.com/"}},
                        "names": [{"title": "Q", "names": ["q"], "alternatives": ["nope"]}]})
    t.eq(len(bad), 5, "an installer file, http, a bad price, no how-to, an unknown alternative: all found", bad)

    # matching on the real table
    for q, title in (("photoshop", "Photoshop"), ("PHOTOSHOP", "Photoshop"), ("Photshop", "Photoshop"),
                     ("photosh", "Photoshop"), ("adobe photoshop 2024", "Photoshop"), ("premire pro", "Premiere"),
                     ("paint.net", "Paint.NET"), ("3ds max", "3ds Max"), ("ilustrator", "Illustrator"),
                     ("arial", "Classic web fonts"), ("times new roman", "Classic web fonts"),
                     ("fonts", "Classic web fonts"), ("davinci", "DaVinci Resolve")):
        r = alt.match(q, real)
        t.eq(r and r["title"], title, "%r -> %s" % (q, title))
    for q in ("georgia", "effects", "ph", "blender", "gimp", "kdenlive"):
        t.eq(alt.match(q, real), None, "%r: no card" % q)

    # the card on the test table (stand-in world)
    d = alt.load()
    c = alt.card("pixelshp", ["something"])
    t.ok(c and c["text"] == "Pixelshop isn't made for Linux. Similar:", "a typo of a known name: the card", c)
    ids = [i["id"] for i in c["items"]]
    t.eq(ids, ["studio", "webedit", "paidweb", "maker"], "an unknown package is left out; Flathub only when on")
    t.eq([i["badge"] for i in c["items"]], ["Free · installs here", "Web · Free", "Web · Paid plan",
                                            "Maker's site · Free"], "badges")
    c2 = alt.card("pixelshop", [], flatpak_on=lambda: True)
    t.ok([i["id"] for i in c2["items"]][1] == "flat" and c2["items"][1]["kind"] == "flatpak" and
         c2["items"][1]["badge"] == "Free · Flathub", "Flatpak on: the Flathub version where the archive lacks it")
    t.eq(alt.card("streamstudio", ["streamstudio", "libstream0"]), None, "a name that is a package: no card")
    cf = alt.card("core fonts", [])
    t.ok(cf and cf["items"][0]["title"] == "Core test fonts" and cf["text"] == "These fonts come as one package:",
         "the fonts entry, found by a search for fonts", cf)

    # open in browser, pin as app
    web = alt.item("webedit")
    u = alt.open_url(web)
    time.sleep(0.5)
    t.ok([c_["args"] for c_ in fx.calls("xdg-open")] == [["https://web.example.invalid/"]] and u == web["url"],
         "Open in browser: xdg-open with the item's own address", fx.calls("xdg-open"))
    for bad_it in ({"kind": "web", "url": "https://x.example.com/setup.exe"}, {"kind": "package", "url": "https://a.b/"},
                   {"kind": "web", "url": "file:///etc/passwd"}, {"kind": "web", "url": "https://a.example.com/ ; rm"}):
        try:
            alt.open_url(bad_it)
            ok = False
        except ValueError:
            ok = True
        t.ok(ok, "never opened: %s" % bad_it["url"])
    path = alt.pin(web)
    t.eq(path, os.path.join(fx.home, ".local/share/applications/nfua-webapp-webedit.desktop"),
         "Pin as app: a menu entry in the test HOME")
    text = open(path).read()
    t.ok("Name=Web Editor" in text and "Exec=%s --app=https://web.example.invalid/" %
         os.path.join(HERE, "standins", "chromium-standin") in text and "X-NFUA-WebApp=webedit" in text,
         "it opens the address in an app window (the stand-in browser)", text)
    t.ok(alt.pinned("webedit"), "pinned")
    os.environ["NFUA_INSTALL_APP_BROWSER"] = ""
    alt.pin(web)
    t.ok("Exec=xdg-open https://web.example.invalid/" in open(path).read(), "no app-window browser: xdg-open")
    os.environ["NFUA_INSTALL_APP_BROWSER"] = "chromium-standin"
    t.ok(alt.unpin("webedit") and not os.path.exists(path), "unpin removes it")
    try:
        alt.pin(alt.item("maker"))
        ok = False
    except ValueError:
        ok = True
    t.ok(ok, "a maker's page is not pinned (only web apps)")

    # the command line
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--alternatives", "pixel", "shop", "--json"],
                       capture_output=True, text=True, env=fx.env(), timeout=60)
    d = json.loads(r.stdout)
    t.ok(r.returncode == 0 and d["title"] == "Pixelshop" and len(d["items"]) == 4, "--alternatives --json", d)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--alternatives", "streamstudio"],
                       capture_output=True, text=True, env=fx.env(), timeout=60)
    t.eq((r.returncode, r.stdout), (1, ""), "--alternatives of a packaged name: nothing, exit 1")
finally:
    fixture.remove(W)
sys.exit(t.finish())
