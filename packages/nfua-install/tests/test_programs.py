"""Well-known programs (catalog/programs.json) and app-first search (the archive's AppStream data).

The real table is well-formed (routes, https on the makers' own hosts, update-source lines) and finds the names
a normal user types (Discord on top for "discord", typos, partial names); the DEP-11 reader on a stand-in file
(apps, add-ons, quoting, cached icons, the cache rebuilt when a list changes); grouping (apps first, libraries /
-dev / -doc / plugins / bindings under developer packages); entry states (archive, Flathub off / on, the maker's
.deb, the maker's update source already set up); the download from a stand-in HTTPS server on localhost only:
redirects kept to the entry's hosts, the maker's checksum checked, a wrong package refused, a half file removed,
the Claude gate; the command line. No real network, nothing installed.
"""
import gzip
import hashlib
import http.server
import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402

t = Checks("programs")
W = tempfile.mkdtemp(prefix="nfua-install-programs-")
fx = fixture.build(W)
fx.apply_env()
for k in [k for k in os.environ if k.startswith("CLAUDE")]:
    del os.environ[k]

from nfua_install import appstream, aptread, programs as P   # noqa: E402


# --------------------------------------------------------------------------- a stand-in HTTPS server (localhost)
CERT = os.path.join(W, "cert.pem")
KEY = os.path.join(W, "key.pem")
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", KEY, "-out", CERT, "-days",
                "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
os.environ["SSL_CERT_FILE"] = CERT                 # only this process trusts it; nothing else is touched
GOOD = fx.deb("chatter", "2.0-1", arch="all")
WRONG = fx.deb("notchatter", "1.0-1", arch="all")
with open(GOOD, "rb") as f:
    GOOD_BYTES = f.read()
with open(WRONG, "rb") as f:
    WRONG_BYTES = f.read()
hits = []


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", headers=()):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        hits.append((self.command, self.path))
        port = self.server.server_address[1]
        p = self.path
        if p == "/dl/chatter":
            return self._send(302, headers=[("Location", "https://localhost:%d/files/chatter.deb" % port)])
        if p == "/files/chatter.deb":
            return self._send(200, GOOD_BYTES)
        if p == "/files/wrong.deb":
            return self._send(200, WRONG_BYTES)
        if p == "/files/notadeb":
            return self._send(200, b"<html>hello</html>")
        if p == "/away":
            return self._send(302, headers=[("Location", "https://elsewhere.example.invalid/chatter.deb")])
        if p == "/plain":
            return self._send(302, headers=[("Location", "http://localhost:%d/files/chatter.deb" % port)])
        if p.startswith("/sig/"):
            name = os.path.basename(p)
            f_ = os.path.join(HERE, "samples", "sig", name)
            if name in os.listdir(os.path.join(HERE, "samples", "sig")):
                return self._send(200, open(f_, "rb").read())
            return self._send(404)
        if p == "/ver/chatter":
            return self._send(302, headers=[("Location", "/ver/step2")])
        if p == "/ver/step2":
            return self._send(302, headers=[("Location", "https://localhost:%d/distro/x64/2.1.0/Chatter.deb" % port)])
        if p == "/ver/away":
            return self._send(302, headers=[("Location", "https://elsewhere.example.invalid/x64/9.9/Chatter.deb")])
        if p == "/api/ver":
            return self._send(200, json.dumps({"url": "https://localhost:%d/files/chatter.deb" % port,
                                               "sha256hash": "0" * 64, "productVersion": "3.0.1"}).encode())
        if p == "/api/good":
            return self._send(200, json.dumps({"url": "https://localhost:%d/files/chatter.deb" % port,
                                               "sha256hash": hashlib.sha256(GOOD_BYTES).hexdigest()}).encode())
        if p == "/api/bad":
            return self._send(200, json.dumps({"url": "https://localhost:%d/files/chatter.deb" % port,
                                               "sha256hash": "0" * 64}).encode())
        if p == "/api/away":
            return self._send(200, json.dumps({"url": "https://elsewhere.example.invalid/x.deb",
                                               "sha256hash": "0" * 64}).encode())
        if p == "/gh/releases-digest":
            return self._send(200, json.dumps([
                {"tag_name": "v0.3.0-alpha.1", "draft": False, "prerelease": True, "assets": [
                    {"name": "chatter_0.3.0_arm64.deb", "size": 100,
                     "browser_download_url": "https://localhost:%d/files/wrong.deb" % port},
                    {"name": "chatter_0.3.0_amd64.deb", "size": len(GOOD_BYTES),
                     "digest": "sha256:" + hashlib.sha256(GOOD_BYTES).hexdigest(),
                     "browser_download_url": "https://localhost:%d/files/chatter.deb" % port},
                ]}
            ]).encode())
        if p == "/gh/releases-sums":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "browser_download_url": "https://localhost:%d/files/chatter.deb" % port},
                    {"name": "SHA256SUMS", "size": 120,
                     "browser_download_url": "https://localhost:%d/gh/sha256sums-good" % port},
                ]}
            ]).encode())
        if p == "/gh/releases-badsum":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "digest": "sha256:" + ("0" * 64),
                     "browser_download_url": "https://localhost:%d/files/chatter.deb" % port},
                ]}
            ]).encode())
        if p == "/gh/releases-conflict":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "digest": "sha256:" + ("a" * 64),
                     "browser_download_url": "https://localhost:%d/files/chatter.deb" % port},
                    {"name": "SHA256SUMS", "size": 120,
                     "browser_download_url": "https://localhost:%d/gh/sha256sums-good" % port},
                ]}
            ]).encode())
        if p == "/gh/sha256sums-good":
            body = ("%s  chatter_0.4.2_amd64.deb\n" % hashlib.sha256(GOOD_BYTES).hexdigest()).encode()
            return self._send(200, body)
        if p == "/gh/sha256sums-unmatched":
            body = ("%s  other_0.4.2_amd64.deb\n" % hashlib.sha256(GOOD_BYTES).hexdigest()).encode()
            return self._send(200, body)
        if p == "/gh/sha256-bare":
            body = (hashlib.sha256(GOOD_BYTES).hexdigest() + "\n").encode()
            return self._send(200, body)
        if p == "/gh/releases-nochecksum":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "browser_download_url": "https://localhost:%d/files/chatter.deb" % port},
                ]}
            ]).encode())
        if p == "/gh/releases-unmatched-sums":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "browser_download_url": "https://localhost:%d/files/chatter.deb" % port},
                    {"name": "SHA256SUMS", "size": 120,
                     "browser_download_url": "https://localhost:%d/gh/sha256sums-unmatched" % port},
                ]}
            ]).encode())
        if p == "/gh/releases-bare-in-sums":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "browser_download_url": "https://localhost:%d/files/chatter.deb" % port},
                    {"name": "SHA256SUMS", "size": 65,
                     "browser_download_url": "https://localhost:%d/gh/sha256-bare" % port},
                ]}
            ]).encode())
        if p == "/gh/releases-per-asset-bare":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "browser_download_url": "https://localhost:%d/files/chatter.deb" % port},
                    {"name": "chatter_0.4.2_amd64.deb.sha256", "size": 65,
                     "browser_download_url": "https://localhost:%d/gh/sha256-bare" % port},
                ]}
            ]).encode())
        if p == "/gh/releases-nonsha256":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "digest": "md5:d41d8cd98f00b204e9800998ecf8427e",
                     "browser_download_url": "https://localhost:%d/files/chatter.deb" % port},
                ]}
            ]).encode())
        if p == "/gh/releases-away":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "digest": "sha256:" + hashlib.sha256(GOOD_BYTES).hexdigest(),
                     "browser_download_url": "https://elsewhere.example.invalid/chatter.deb"},
                ]}
            ]).encode())
        if p == "/gh/releases-redir-away":
            return self._send(200, json.dumps([
                {"tag_name": "v0.4.2", "draft": False, "prerelease": False, "assets": [
                    {"name": "chatter_0.4.2_amd64.deb", "size": len(GOOD_BYTES),
                     "digest": "sha256:" + hashlib.sha256(GOOD_BYTES).hexdigest(),
                     "browser_download_url": "https://localhost:%d/away" % port},
                ]}
            ]).encode())
        return self._send(404)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(CERT, KEY)
srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()


def deb_entry(pid, path, digest=None, package="chatter"):
    r = {"via": "deb", "url": "https://localhost:%d%s" % (PORT, path), "hosts": ["localhost"], "package": package,
         "digest": None, "source": "It does not add an update source."}
    if digest:
        r["digest"] = {"kind": "json-sha256", "api": "https://localhost:%d%s" % (PORT, digest), "url_key": "url",
                       "sha_key": "sha256hash"}
    return {"id": pid, "title": pid.title(), "names": [pid], "publisher": "Chatter Inc.", "about": "chat",
            "route": r}


try:
    # ---------------------------------------------------------------- the real table
    real = P.load(P.FILE)
    t.eq(P.problems(real), [], "the real table is well-formed")
    ids = {p["id"]: p for p in real["programs"]}
    t.ok({"discord", "spotify", "chrome", "telegram", "zoom", "vscode", "steam", "obs"} <= set(ids),
         "the programs asked for are there", sorted(ids))
    for q, want in (("discord", "discord"), ("Discord", "discord"), ("discrod", "discord"), ("disc", "discord"),
                    ("spotify", "spotify"), ("spotfy", "spotify"), ("google chrome", "chrome"), ("chrome", "chrome"),
                    ("telegram", "telegram"), ("zoom", "zoom"), ("vs code", "vscode"), ("visual studio code", "vscode"),
                    ("steam", "steam"), ("obs", "obs"), ("epic games", "heroic"), ("minecraft", "prism"),
                    ("photocraft", "photocraft"), ("vectorcraft", "vectorcraft"), ("wordcraft", "wordcraft"),
                    ("gridcraft", "gridcraft"), ("artcraft", "artcraft-launcher"), ("winboat", "winboat")):
        m = P.match(q, real)
        t.eq(m and m[0]["id"], want, "%r -> %s first" % (q, want))
    for q in ("ab", "library", "gimp"):
        t.eq(P.match(q, real), [], "%r: no program" % q)
    routes = {p["id"]: p["route"]["via"] for p in real["programs"]}
    t.eq({k: routes[k] for k in ("discord", "chrome", "vscode", "zoom", "spotify", "telegram", "steam", "obs",
                                 "firefox")},
         {"discord": "deb", "chrome": "deb", "vscode": "deb", "zoom": "deb", "spotify": "flathub",
          "telegram": "flathub", "steam": "archive", "obs": "archive", "firefox": "flathub"}, "one route each")
    hosts = {p["id"]: p["route"]["url"].split("/")[2] for p in real["programs"] if p["route"]["via"] == "deb"}
    t.eq(hosts, {"discord": "discord.com", "chrome": "dl.google.com", "vscode": "update.code.visualstudio.com",
                 "zoom": "zoom.us", "parsec": "builds.parsec.app",
                 "photocraft": "github.com", "vectorcraft": "github.com", "wordcraft": "github.com",
                 "gridcraft": "github.com", "artcraft-launcher": "github.com", "winboat": "github.com"},
         "the makers' own download addresses")
    # R21: 5 curated Craft Early Alpha cards (skipping FilmCraft & PdfCraft explicitly)
    craft_ids = ("photocraft", "vectorcraft", "wordcraft", "gridcraft", "artcraft-launcher")
    for cid in craft_ids:
        t.ok(cid in ids, "R21: %s present in programs.json" % cid)
        t.eq(ids[cid].get("badge"), "Early Alpha", "R21: %s badged Early Alpha" % cid)
        t.eq(ids[cid]["route"]["digest"]["kind"], "github-release", "R21: %s uses github-release" % cid)
    for skip_id in ("filmcraft", "pdfcraft"):
        t.ok(skip_id not in ids, "R21: %s explicitly skipped" % skip_id)
    t.ok("winboat" in ids and ids["winboat"]["route"]["digest"]["kind"] == "github-release",
         "R7: WinBoat present in programs.json via GitHub Releases")
    t.ok(ids["vscode"]["route"]["digest"]["api"].startswith("https://update.code.visualstudio.com/api/"),
         "VS Code: the checksum from the maker's own update service")
    bad = P.problems({"programs": [
        {"id": "x", "title": "X", "names": ["x"], "publisher": "p", "about": "a",
         "route": {"via": "deb", "url": "http://a.example/x.deb", "hosts": ["a.example"], "package": "x", "source": "s"}},
        {"id": "y", "title": "Y", "names": ["y"], "publisher": "p", "about": "a",
         "route": {"via": "deb", "url": "https://b.example/x.deb", "hosts": ["a.example"], "package": "y", "source": "s"}},
        {"id": "z", "title": "Z", "names": ["z"], "publisher": "p", "about": "a", "route": {"via": "snap"}},
        {"id": "z", "title": "Z", "names": ["z"], "publisher": "", "about": "a",
         "route": {"via": "deb", "url": "https://a.example/", "hosts": ["a.example"], "package": "z"}}]})
    t.eq(len(bad), 6, "http, a foreign host, an unknown route, a repeated id, no publisher, no update-source line",
         bad)

    # ---------------------------------------------------------------- AppStream reader on the stand-in file
    ix = appstream.index()
    t.eq(sorted(ix), ["editor-new", "libbar-extra", "mediaplayer", "streamstudio"], "every component's package")
    s = ix["streamstudio"]
    t.eq((s["title"], s["summary"], s["type"]), ("Stream Studio", "Record and stream: scenes, sources and filters",
                                                  "desktop-application"), "name, quoted summary, type")
    t.ok(s["icon"] and s["icon"].endswith("64x64/streamstudio_org.example.streamstudio.png") and
         os.path.isfile(s["icon"]), "the cached icon in the fake root", s["icon"])
    t.eq(ix["mediaplayer"]["title"], "Media Player", "double-quoted name")
    t.eq(ix["mediaplayer"]["icon"], None, "no icon: none")
    cache = os.path.join(fx.home, ".cache", "nfua", "install", "appstream.json")
    t.ok(os.path.isfile(cache), "kept in the cache folder of the test HOME")
    with open(cache) as f:
        t.eq(json.load(f)["index"], ix, "the cache holds the index")
    dep = appstream.files()[0]
    st = os.stat(dep)
    with gzip.open(dep, "wt", encoding="utf-8") as f:
        f.write(fixture.DEP11.replace("Media Player", "Media Player Two"))
    os.utime(dep, (st.st_mtime + 5, st.st_mtime + 5))
    t.eq(appstream.index()["mediaplayer"]["title"], "Media Player Two", "a changed list: read again")
    for name, kind in (("streamstudio", "app"), ("editor-new", "app"), ("libbar-extra", "developer"),
                       ("libfoo1", "developer"), ("foo-tools", "other"), ("python3-discord", "developer"),
                       ("purple-discord", "developer"), ("libdiscord-rpc-dev", "developer"),
                       ("python-discord-doc", "developer"), ("gstreamer1.0-plugins-good", "developer"),
                       ("obs-plugin-thing", "developer"), ("ddate", "other"), ("ruby-discordrb", "developer"),
                       ("libdatetime-calendar-discordian-perl", "developer")):
        t.eq(appstream.classify(name, ix), kind, "%s: %s" % (name, kind))
    rows = [{"name": n, "summary": "s", "installed": None} for n in
            ("libfoo1", "mediaplayer", "foo-tools", "streamstudio", "python3-stream", "editor-new")]
    g = appstream.group(rows, "stream")
    t.eq([r["name"] for r in g["apps"]], ["streamstudio", "mediaplayer", "editor-new"],
         "apps: a name with the text first, then in search order")
    t.eq([r["name"] for r in g["other"]], ["foo-tools"], "other packages")
    t.eq([r["name"] for r in g["developer"]], ["libfoo1", "python3-stream"], "developer packages")
    t.ok(all(r["kind"] == "app" and r["title"] for r in g["apps"]), "apps carry kind and display name")
    t.eq(appstream.group(rows, "x", ix={})["apps"], [], "no AppStream data: no apps group, nothing lost")

    # ---------------------------------------------------------------- entry states
    fp_off = lambda: (False, False, set())                       # noqa: E731
    fp_on = lambda: (True, True, set())                          # noqa: E731
    fp_have = lambda: (True, True, {"org.example.Painter"})       # noqa: E731
    c = P.card("stream studio", flatpak_state_=fp_off)
    t.ok(len(c) == 1 and c[0]["via"] == "archive" and c[0]["available"] and not c[0]["installed"] and
         c[0]["package"] == "streamstudio", "archive route: the package", c)
    c = P.card("painter", flatpak_state_=fp_off)[0]
    t.ok(c["via"] == "flathub" and not c["available"] and "Turn on Flatpak" in c["how"], "Flathub, Flatpak off", c)
    c = P.card("painter", flatpak_state_=lambda: (True, False, set()))[0]
    t.ok(not c["available"] and "Add Flathub" in c["how"], "Flatpak on, no Flathub")
    t.ok(P.card("painter", flatpak_state_=fp_on)[0]["available"], "Flathub there: available")
    t.eq(P.card("painter", flatpak_state_=fp_have)[0]["installed"], "Flathub", "installed for the user")
    c = P.card("chatter", flatpak_state_=fp_off)[0]
    t.ok(c["via"] == "deb" and c["available"] and not c.get("via_apt") and "no checksum" in c["how"] and
         "localhost" in c["where"], "the maker's .deb, no checksum published: said", c)
    fx.set(packages=dict(fx.pkgs(), chatter=fixture.pkg(None, "2.0-1", "voice and text chat")))
    c = P.card("chatter", flatpak_state_=fp_off)[0]
    t.ok(c.get("via_apt") and "update source already set up" in c["where"], "the maker's repo is set up: apt", c)
    fx.reset()
    hits.clear()
    P.card("chatter", flatpak_state_=fp_off)
    t.eq(hits, [], "a search never reaches the network")

    # ---------------------------------------------------------------- download (stand-in server)
    def table(*entries):
        return {"format": 1, "programs": list(entries)}
    data = table(deb_entry("chatter", "/dl/chatter"))
    t.eq(P.problems(data), [], "the test table is valid")
    pr = P.probe("chatter", data)
    t.eq((pr["size"], pr["host"], pr["digest"]), (len(GOOD_BYTES), "localhost", False), "probe: size and host")
    t.ok(("HEAD", "/files/chatter.deb") in hits and not any(m == "GET" for m, _ in hits),
         "probe asks HEAD only, nothing downloaded", hits)
    folder = os.path.join(W, "dl")
    seen = []
    d = P.download("chatter", data, on_progress=lambda n, tot: seen.append((n, tot)), folder=folder)
    t.eq((d["checked"], d["sha256"], d["fields"]["Package"], d["version"]),
         ("none", hashlib.sha256(GOOD_BYTES).hexdigest(), "chatter", "2.0-1"), "downloaded and checked")
    t.ok(os.path.isfile(d["path"]) and d["path"].startswith(folder) and seen and seen[-1][0] == len(GOOD_BYTES),
         "the file and progress")
    t.eq(oct(os.stat(folder).st_mode & 0o777), "0o700", "the download folder is private")

    def refused(entry, words, ok_files=()):
        try:
            P.download(entry["id"], table(entry), folder=folder)
            return t.ok(False, "refused: %s" % words)
        except P.Problem as e:
            t.ok(words in str(e), "refused: %s" % words, str(e))
        left = sorted(os.listdir(folder))
        t.ok(not any(n.endswith(".part") for n in left) and not os.path.exists(os.path.join(folder, entry["id"] +
                                                                                            ".deb")),
             "nothing half or refused is kept", left)
    refused(deb_entry("away", "/away"), "not one of the maker's own addresses")
    refused(deb_entry("plain", "/plain"), "not one of the maker's own addresses")
    refused(deb_entry("wrong", "/files/wrong.deb"), "'notchatter', not 'chatter'")
    refused(deb_entry("notdeb", "/files/notadeb"), "not a package")
    refused(deb_entry("gone", "/files/missing"), "answered 404")
    refused(deb_entry("badsum", "/files/chatter.deb", digest="/api/bad"), "checksum does not match")
    refused(deb_entry("apiaway", "/files/chatter.deb", digest="/api/away"), "not one of the maker's own")
    d = P.download("sum", table(deb_entry("sum", "/files/chatter.deb", digest="/api/good")), folder=folder)
    t.eq(d["checked"], "digest", "the maker's checksum matches: checked")
    t.ok(P.probe("sum", table(deb_entry("sum", "/files/chatter.deb", digest="/api/good")))["digest"],
         "probe says a checksum is published")
    try:
        P.download("x", table(dict(deb_entry("x", "/files/chatter.deb"),
                                   route=dict(deb_entry("x", "/x")["route"], url="https://localhost.example.invalid/x"))),
                   folder=folder)
        t.ok(False, "a host not in the list")
    except P.Problem as e:
        t.ok("not one of the maker's own https addresses" in str(e), "an address off its hosts: never asked", str(e))
    n = len(hits)
    os.environ["CLAUDECODE"] = "1"
    for fn in (P.probe, P.download):
        try:
            fn("chatter", data)
            t.ok(False, "Claude gate")
        except P.Problem as e:
            t.ok("automation session" in str(e), "%s refused from an automation session" % fn.__name__)
    del os.environ["CLAUDECODE"]
    t.eq(len(hits), n, "... before anything reached the network")

    # ---------------------------------------------------------------- the makers' versions (Check for updates)
    VER = {"from": "redirect", "pattern": r"/x64/([0-9][0-9.]*)/Chatter\.deb$"}
    e = deb_entry("chatter", "/ver/chatter")
    e["route"]["version"] = VER
    t.eq(P.problems(table(e)), [], "a version rule is valid")
    hits.clear()
    t.eq(P.latest_version("chatter", table(e)), "2.1.0", "the version from the redirect path")
    t.ok(all(m == "HEAD" for m, _ in hits) and ("HEAD", "/ver/step2") in hits and
         not any(x[1].endswith(".deb") for x in hits), "HEAD only, the file itself never asked for", hits)
    e2 = deb_entry("chatter", "/ver/away")
    e2["route"]["version"] = VER
    try:
        P.latest_version("chatter", table(e2))
        t.ok(False, "a redirect off the hosts")
    except P.Problem as ex:
        t.ok("not one of the maker's own" in str(ex), "a redirect off the hosts is refused", str(ex))
    e3 = deb_entry("chatter", "/files/chatter.deb", digest="/api/ver")
    e3["route"]["version"] = {"from": "json", "key": "productVersion"}
    t.eq(P.latest_version("chatter", table(e3)), "3.0.1", "the version from the maker's update service")
    t.ok(P.problems(table(dict(e, route=dict(e["route"], version={"from": "redirect", "pattern": "x"})))),
         "a pattern without a group is refused")
    fx.set(packages=dict(fx.pkgs(), chatter=fixture.pkg("2.0-1", "2.0-1", "voice and text chat")))
    t.eq(P.saved_updates()["checked"], None, "nothing checked yet")
    d = P.check_updates(table(e))
    t.eq([(r["id"], r["installed"], r["new"]) for r in d["rows"]], [("chatter", "2.0-1", "2.1.0")],
         "installed 2.0-1, the maker has 2.1.0: an update")
    t.eq(P.saved_updates()["rows"], d["rows"], "kept for the Updates page (no network to show it again)")
    fx.set(packages=dict(fx.pkgs(), chatter=fixture.pkg("2.1.0", "2.1.0", "voice and text chat")))
    t.eq(P.saved_updates()["rows"], [], "installed meanwhile: gone from the list")
    fx.set(packages=dict(fx.pkgs(), chatter=fixture.pkg("2.0-1", "2.2-1", "voice and text chat")))
    t.eq(P.check_updates(table(e))["rows"], [], "apt knows a newer one (the maker's source is set up): left to apt")
    fx.reset()
    t.eq(P.check_updates(table(e))["rows"], [], "not installed: not asked")
    t.eq(P.check_updates(table(e), latest=lambda pid: (_ for _ in ()).throw(P.Problem("offline")))["rows"], [],
         "not installed: the maker is not even asked")
    fx.set(packages=dict(fx.pkgs(), chatter=fixture.pkg("2.0-1", "2.0-1", "voice and text chat")))
    d = P.check_updates(table(e), latest=lambda pid: (_ for _ in ()).throw(P.Problem("offline")))
    t.ok([(r["new"], r["why"]) for r in d["rows"]] == [(None, "offline")] and d["problems"] == ["Chatter: offline"],
         "a maker that cannot be asked: a can't-check row, never an update", d)
    d = P.check_updates(table(e), latest=lambda pid: None)
    t.ok([r["new"] for r in d["rows"]] == [None] and "did not show a version" in d["rows"][0]["why"],
         "an answer without a version (parse failure): can't check", d)
    t.eq([r["new"] for r in P.saved_updates()["rows"]], [None], "kept as can't check")
    e4 = deb_entry("chatter", "/files/chatter.deb")
    e4["route"]["version"] = VER
    t.eq(P.latest_version("chatter", table(e4)), None, "no version in the address: None (never a guess)")
    fx.reset()

    # ---------------------------------------------------------------- the maker's signature (dpkg-sig, Zoom)
    from nfua_install import sigcheck as SC
    SIG = os.path.join(HERE, "samples", "sig")
    KEY = open(os.path.join(SIG, "maker-key.asc"), "rb").read()
    FPR = open(os.path.join(SIG, "maker-key.fpr")).read().strip()
    t.ok(SC.verify(os.path.join(SIG, "signed-good.deb"), KEY, FPR), "signed by the pinned key: good")
    for name, key, words in (("signed-wrongkey.deb", KEY, "not signed by the maker's key"),
                             ("signed-tampered.deb", KEY, "was changed after it was signed"),
                             ("signed-partial.deb", KEY, "does not cover exactly"),
                             ("unsigned.deb", KEY, "carries no maker's signature"),
                             ("signed-good.deb", open(os.path.join(SIG, "other-key.asc"), "rb").read(),
                              "does not hold the maker's key")):
        try:
            SC.verify(os.path.join(SIG, name), key, FPR)
            t.ok(False, "refused: %s" % name)
        except SC.Bad as ex:
            t.ok(words in str(ex), "%s: refused (%s)" % (name, words), str(ex))
    t.ok(not [n for n in os.listdir(tempfile.gettempdir()) if n.startswith("nfua-install-gpg-")],
         "the throwaway GnuPG homes are removed")

    # G-1: duplicate ar members, unexpected ar members, and EXPKEYSIG / REVKEYSIG
    def make_ar(path, items):
        out = bytearray(b"!<arch>\n")
        for name, data in items:
            nm = (name + "/").encode() if len(name) < 16 else name.encode()[:16]
            hdr = nm.ljust(16, b" ") + b"0           0     0     100644  " + ("%d" % len(data)).ljust(10).encode() + b"`\n"
            out += hdr + data + (b"\n" if len(data) % 2 else b"")
        with open(path, "wb") as f:
            f.write(out)

    good_members = SC.ar_members(os.path.join(SIG, "signed-good.deb"))
    dup_deb = os.path.join(W, "dup-member.deb")
    make_ar(dup_deb, good_members + [("debian-binary", good_members[0][1])])
    try:
        SC.verify(dup_deb, KEY, FPR)
        t.ok(False, "G-1: duplicate ar member should be refused")
    except SC.Bad as ex:
        t.ok("duplicate members" in str(ex), "G-1: duplicate ar member rejected", str(ex))

    extra_deb = os.path.join(W, "extra-member.deb")
    make_ar(extra_deb, good_members + [("evil.bin", b"payload")])
    try:
        SC.verify(extra_deb, KEY, FPR)
        t.ok(False, "G-1: unexpected ar member should be refused")
    except SC.Bad as ex:
        t.ok("does not cover exactly" in str(ex), "G-1: unexpected ar member rejected", str(ex))

    import hashlib as _hl, shutil as _sh, subprocess as _sp
    g1_home = tempfile.mkdtemp(dir=W, prefix="g1-gpg-")
    os.chmod(g1_home, 0o700)
    try:
        def gpg_run(args, data=None, faked=None):
            cmd = ["gpg", "--homedir", g1_home, "--batch", "--no-tty", "--pinentry-mode", "loopback"]
            if faked:
                cmd += ["--faked-system-time", faked]
            return _sp.run(cmd + args, input=data, stdout=_sp.PIPE, stderr=_sp.PIPE, check=True)

        # Build an expired signing key (created 2020-01-01, expires 2d later -> expired at real time)
        gpg_run(["--passphrase", "", "--quick-generate-key", "Expired Maker <exp@example.invalid>", "ed25519", "sign", "2d"],
                faked="20200101T000000")
        exp_fpr = [l.split(":")[9] for l in gpg_run(["--with-colons", "--list-keys"]).stdout.decode().splitlines()
                   if l.startswith("fpr:")][0]
        exp_pub = gpg_run(["--armor", "--export", exp_fpr]).stdout
        others = [(n, d) for n, d in good_members if n != "_gpgbuilder"]
        manifest = ("Format: 1\nFiles:\n" + "".join(
            " %s %s %d %s\n" % (_hl.md5(d).hexdigest(), _hl.sha1(d).hexdigest(), len(d), n) for n, d in others)).encode()
        exp_clear = gpg_run(["--passphrase", "", "-u", exp_fpr, "--clearsign"], data=manifest,
                            faked="20200101T010000").stdout
        exp_deb = os.path.join(W, "expired-key.deb")
        make_ar(exp_deb, others + [("_gpgbuilder", exp_clear)])
        try:
            SC.verify(exp_deb, exp_pub, exp_fpr)
            t.ok(False, "G-1: EXPKEYSIG should be refused")
        except SC.Bad as ex:
            t.ok("expired or been revoked" in str(ex), "G-1: EXPKEYSIG rejected", str(ex))

        # Build a revoked signing key -> REVKEYSIG
        gpg_run(["--passphrase", "", "--quick-generate-key", "Revoked Maker <rev@example.invalid>", "ed25519", "sign", "never"])
        rev_fpr = [l.split(":")[9] for l in gpg_run(["--with-colons", "--list-keys", "Revoked Maker"]).stdout.decode().splitlines()
                   if l.startswith("fpr:")][0]
        rev_clear = gpg_run(["--passphrase", "", "-u", rev_fpr, "--clearsign"], data=manifest).stdout
        rev_cert = open(os.path.join(g1_home, "openpgp-revocs.d", rev_fpr + ".rev"), "rb").read().replace(
            b":-----BEGIN", b"-----BEGIN", 1)
        gpg_run(["--import"], data=rev_cert)
        rev_pub = gpg_run(["--armor", "--export", rev_fpr]).stdout
        rev_deb = os.path.join(W, "revoked-key.deb")
        make_ar(rev_deb, others + [("_gpgbuilder", rev_clear)])
        try:
            SC.verify(rev_deb, rev_pub, rev_fpr)
            t.ok(False, "G-1: REVKEYSIG should be refused")
        except SC.Bad as ex:
            t.ok("expired or been revoked" in str(ex), "G-1: REVKEYSIG rejected", str(ex))
    finally:
        _sp.run(["gpgconf", "--homedir", g1_home, "--kill", "all"], stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
        _sh.rmtree(g1_home, ignore_errors=True)

    def sig_entry(pid, deb):
        e_ = deb_entry(pid, "/sig/" + deb, package="zoomish")
        e_["route"]["signature"] = {"kind": "dpkg-sig", "key_url": "https://localhost:%d/sig/maker-key.asc" % PORT,
                                    "fingerprint": FPR}
        return e_
    t.eq(P.problems(table(sig_entry("z", "signed-good.deb"))), [], "a signature rule is valid")
    t.ok(P.problems(table(dict(sig_entry("z", "x"), route=dict(sig_entry("z", "x")["route"], signature={
        "kind": "dpkg-sig", "key_url": "https://elsewhere.example.invalid/k", "fingerprint": FPR})))),
        "a key off the entry's hosts is refused")
    d = P.download("z", table(sig_entry("z", "signed-good.deb")), folder=folder)
    t.eq((d["checked"], d["fields"]["Package"]), ("signature", "zoomish"), "download: the signature is checked")
    refused(sig_entry("zt", "signed-tampered.deb"), "changed after it was signed")
    refused(sig_entry("zw", "signed-wrongkey.deb"), "not signed by the maker's key")
    refused(sig_entry("zu", "unsigned.deb"), "carries no maker's signature")
    t.ok(P.probe("z", table(sig_entry("z", "signed-good.deb")))["signature"], "probe says the package is signed")
    zr = ids["zoom"]["route"]["signature"]
    t.eq((zr["key_url"], zr["fingerprint"]), ("https://zoom.us/linux/download/pubkey",
                                              "84C365D6CC9A4886CA926BCC4F2197399706AC24"),
         "Zoom: its key address and the fingerprint from its support page")
    t.ok("starter" in ids["discord"]["note"] and "94 MB" in ids["discord"]["note"],
         "Discord's card says its package is a starter that downloads the app")

    # ---------------------------------------------------------------- the user-side timer (automatic updates on)
    from nfua_install import makerauto as MA
    AUTO = {"enabled": True, "timer": {"enabled": True}, "schedule": "weekly", "day": 6, "time": "03:30"}
    ud = os.path.join(fx.home, ".config", "systemd", "user")
    sdj = os.path.join(fx.root, "standin", "systemd.json")

    def user_sd():
        try:
            return json.load(open(sdj)).get("user", {})
        except OSError:
            return {}
    t.eq(MA.sync({"enabled": False, "timer": {"enabled": False}}), {"on": False, "changed": False},
         "automatic updates off: no timer, nothing written")
    t.ok(not os.path.exists(ud), "... no unit folder")
    r = MA.sync(AUTO)
    t.eq(r, {"on": True, "changed": True}, "automatic updates on: the user timer is made")
    tim = open(os.path.join(ud, MA.TIMER)).read()
    svc = open(os.path.join(ud, MA.SERVICE)).read()
    t.ok("OnCalendar=Sun *-*-* 03:30:00" in tim or ("OnCalendar=" in tim and "03:30" in tim), "the same schedule", tim)
    t.ok("--maker-updates --check --notify" in svc and "download" not in svc.split("ExecStart")[1].split("\n")[0],
         "it only checks and notifies", svc)
    t.ok(MA.TIMER in user_sd().get("enabled", []) and MA.TIMER in user_sd().get("active", []),
         "enabled and started in the user's systemd (stand-in)", user_sd())
    t.eq(MA.sync(AUTO)["changed"], False, "the same settings: nothing rewritten")
    t.ok(MA.sync(dict(AUTO, time="05:00"))["changed"] and "05:00" in open(os.path.join(ud, MA.TIMER)).read(),
         "a new time: the timer follows")
    calls_before = len(fx.calls("notify-send"))
    t.ok(MA.notify([{"title": "Chatter", "installed": "2.0-1", "new": "2.1-1"}, {"title": "X", "installed": "1",
                                                                                  "new": None}]),
         "a newer version: one notification")
    nc = fx.calls("notify-send")
    t.ok(len(nc) == calls_before + 1 and "Chatter 2.1-1 is out (you have 2.0-1)" in " ".join(nc[-1]["args"]),
         "its text (stand-in notify-send)", nc[-1:])
    t.ok(not MA.notify([{"title": "X", "installed": "1", "new": None}]) and
         len(fx.calls("notify-send")) == calls_before + 1, "only can't-check rows: no notification")
    os.environ["CLAUDECODE"] = "1"
    t.ok(MA.sync({"enabled": False})["refused"] and os.path.exists(os.path.join(ud, MA.TIMER)),
         "from a Claude session: refused, nothing touched")
    del os.environ["CLAUDECODE"]
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--maker-updates", "--check", "--notify"],
                       capture_output=True, text=True, env=fx.env(), timeout=60)
    t.ok(r.returncode == 0 and "Automatic updates are off" in r.stdout and
         not os.path.exists(os.path.join(ud, MA.TIMER)) and MA.TIMER not in user_sd().get("enabled", []),
         "the timer's run with automatic updates off: removes itself, asks nobody", r.stdout + r.stderr)

    # ---------------------------------------------------------------- the Gaming tab's real list
    secs = P.gaming(P.GAMING)
    t.eq(P.gaming_problems(secs, real), [], "every Gaming entry exists and has its checked date")
    t.eq([s_["name"] for s_ in secs], ["Launchers & stores", "Recording & streaming", "Performance & monitoring",
                                       "Mice, keyboards & RGB", "Mods & tools", "Voice & remote play"], "sections")
    allg = {i for s_ in secs for i in s_["programs"]}
    t.ok({"steam", "heroic", "lutris", "obs", "gpu-screen-recorder", "discord", "teamspeak", "mumble", "parsec",
          "moonlight", "sunshine", "protonup-qt", "bottles", "protontricks", "mangohud", "openrgb", "curseforge",
          "prism", "lact", "piper", "goverlay", "gamescope"} <= allg, "the user's native list")
    t.ok(not allg & {"nexus-mods", "battlenet", "riot", "epic"}, "nothing that is not made for this system")
    t.eq(ids["teamspeak"]["route"].get("verified"), False, "TeamSpeak's Flathub build is said to be a community one")
    t.eq(ids["discord"]["route"]["version"]["from"], "redirect", "Discord: its version from the official address")

    # ---------------------------------------------------------------- M-150: curated program:<id> in featured.json
    from nfua_install import catalog
    old_prog_env = os.environ.get("NFUA_INSTALL_PROGRAMS")
    os.environ["NFUA_INSTALL_PROGRAMS"] = P.FILE
    try:
        real_cats = {c["id"]: c for c in catalog.load(with_details=False, path=catalog.FILE)}
    finally:
        if old_prog_env is None:
            os.environ.pop("NFUA_INSTALL_PROGRAMS", None)
        else:
            os.environ["NFUA_INSTALL_PROGRAMS"] = old_prog_env
    inet_ids = [a.get("program_id") for a in real_cats["internet"]["apps"][:7]]
    t.eq(inet_ids, ["chrome", "firefox", "brave", "chromium", "ungoogled-chromium", "discord", "telegram"],
         "M-150/Queue #11: Internet category starts with Chrome, Firefox, Brave, Chromium, Ungoogled Chromium, Discord, Telegram",
         inet_ids)
    t.ok("vscode" in [a.get("program_id") for a in real_cats["system"]["apps"]],
         "M-150: VS Code is in System tools (Tools pill)")
    t.ok("spotify" in [a.get("program_id") for a in real_cats["video"]["apps"]],
         "M-150: Spotify is in Video, audio and streaming")

    # ---------------------------------------------------------------- Queue #9 & #11: Sunshine, Moonlight, Ungoogled Chromium
    t.eq(ids["sunshine"]["route"], {"via": "flathub", "id": "dev.lizardbyte.app.Sunshine", "verified": True},
         "Queue #9: Sunshine uses verified Flathub dev.lizardbyte.app.Sunshine")
    t.eq(ids["moonlight"]["route"], {"via": "flathub", "id": "com.moonlight_stream.Moonlight", "verified": True},
         "Queue #9: Moonlight uses verified Flathub com.moonlight_stream.Moonlight")
    t.eq(ids["ungoogled-chromium"]["route"],
         {"via": "flathub", "id": "io.github.ungoogled_software.ungoogled_chromium",
          "browser_flags": "chromium-flags.conf", "verified": True},
         "Queue #11: Ungoogled Chromium uses verified Flathub + chromium-flags.conf")
    voice_sec = next(s_ for s_ in secs if s_["id"] == "voice")
    t.ok({"moonlight", "sunshine"} <= set(voice_sec["programs"]),
         "Queue #9: gaming.json includes moonlight and sunshine under voice & remote play")
    for q, want in (("sunshine", "sunshine"), ("moonlight", "moonlight"),
                    ("ungoogled chromium", "ungoogled-chromium"), ("ungoogled", "ungoogled-chromium")):
        m = P.match(q, real)
        t.eq(m and m[0]["id"], want, "Queue #9/#11 match %r -> %s" % (q, want))

    # ---------------------------------------------------------------- Fable X-4: packaged /usr refuses test env overrides
    from nfua_common import paths as _paths
    from nfua_install import alternatives as _alt, applaunch as _launch, browserflags as _bf, channel as _ch, client as _cl, extras as _ex
    old_argv0 = sys.argv[0]
    try:
        sys.argv[0] = "/usr/lib/nfua/nfua-install/run.py"
        t.eq(_paths.allow_test_switches(), False, "X-4: allow_test_switches() False for packaged /usr entry")
        t.eq(P.load()["programs"], real["programs"],
             "X-4: packaged /usr entry ignores NFUA_INSTALL_PROGRAMS and loads shipped programs.json")
        t.eq(P.gaming(), P.gaming(P.GAMING),
             "X-4: packaged /usr entry ignores NFUA_INSTALL_GAMING and loads shipped gaming.json")
        t.eq(catalog.raw()["categories"], catalog.raw(catalog.FILE)["categories"],
             "X-4: packaged /usr entry ignores NFUA_INSTALL_FEATURED")
        t.eq(_alt.load()["items"], _alt.load(_alt.FILE)["items"],
             "X-4: packaged /usr entry ignores NFUA_INSTALL_ALTERNATIVES")
        t.eq(_ex.load(packaged=False)["components"], _ex.load(_ex.FILE, packaged=False)["components"],
             "X-4: packaged /usr entry ignores NFUA_INSTALL_EXTRAS")
        t.eq(aptread.root(), "", "X-4: aptread.root() ignores NFUA_INSTALL_ROOT under /usr")
        t.eq(_ch.root(), "", "X-4: channel.root() ignores NFUA_INSTALL_ROOT under /usr")
        t.eq(_launch._root_prefix(), "", "X-4: applaunch._root_prefix() ignores NFUA_INSTALL_ROOT under /usr")
        t.eq(_bf.hwsetup_dir() != fx.hwsetup, True, "X-4: browserflags.hwsetup_dir() ignores NFUA_INSTALL_HWSETUP under /usr")
        t.eq(_paths.test_env("NFUA_INSTALL_BUS_ADDRESS"), "",
             "X-4: packaged /usr entry ignores NFUA_INSTALL_BUS_ADDRESS")
        os.environ["NFUA_INSTALL_PACKAGED"] = "0"
        t.eq(_ex.is_packaged(), False if os.path.isfile(os.path.join(_ex.REPO, "install.py")) else True,
             "X-4: packaged /usr entry ignores NFUA_INSTALL_PACKAGED")
    finally:
        sys.argv[0] = old_argv0
        os.environ.pop("NFUA_INSTALL_PACKAGED", None)
    feat_mix = os.path.join(W, "featured-prog.json")
    with open(feat_mix, "w") as f:
        json.dump({
            "format": 1,
            "curated": [],
            "categories": [
                {"id": "internet", "name": "Internet", "packages": [
                    "program:chatter", "program:painter", "program:streampro", "streamstudio", "program:missingprog"]},
            ],
        }, f)
    mix_cats = catalog.load(with_details=True, path=feat_mix)
    mix_apps = mix_cats[0]["apps"]
    t.eq([a.get("program_id") or a["name"] for a in mix_apps], ["chatter", "painter", "streampro", "streamstudio"],
         "M-150: catalog.load resolves program:<id> entries alongside archive packages")
    t.eq([a["source"] for a in mix_apps], ["Official", "Flathub", "Archive", "Archive"],
         "M-150: program:<id> entries carry Official/Flathub/Archive badges")
    t.eq([x["name"] for x in mix_cats[0]["left_out"]], ["program:missingprog"],
         "M-150: unknown program:<id> reported in left_out")

    # ---------------------------------------------------------------- the command line
    def cli(*args):
        return subprocess.run([sys.executable, os.path.join(REPO, "run.py")] + list(args), capture_output=True,
                              text=True, env=fx.env(), timeout=60)
    r = cli("--search", "stream")
    lines = r.stdout.splitlines()
    t.ok(r.returncode == 0 and lines[0] == "Programs:" and "Stream Studio" in lines[1], "--search: programs on top",
         r.stdout)
    t.ok("Apps:" in lines and "Stream Studio (streamstudio)" in r.stdout and
         r.stdout.index("Apps:") < r.stdout.index("Developer packages (1):"), "then apps, developer packages last",
         r.stdout)
    r = cli("--search", "stream", "--json")
    rows = json.loads(r.stdout)
    t.eq([(x["name"], x["kind"]) for x in rows], [("streamstudio", "app"), ("libstream0", "developer")],
         "--search --json: apps first, each row's kind")
    r = cli("--programs", "chatter", "--json")
    d = json.loads(r.stdout)
    t.ok(r.returncode == 0 and d[0]["id"] == "chatter" and d[0]["via"] == "deb", "--programs --json", d)
    t.eq(cli("--programs", "nothing-here").returncode, 1, "--programs with no match: exit 1")
    r = cli("--gaming", "--json")
    d = json.loads(r.stdout)
    t.ok(r.returncode == 0 and [s_["id"] for s_ in d] == ["launchers", "voice"] and
         d[1]["programs"][0]["id"] == "chatter", "--gaming --json (stand-in list)", d)
    r = cli("--maker-updates")
    t.ok(r.returncode == 0 and "No newer version found" in r.stdout and "not checked yet" not in r.stdout,
         "--maker-updates: the saved result of the last check (no network)", r.stdout)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--maker-updates", "--check"],
                       capture_output=True, text=True, env=fx.env(CLAUDECODE="1"), timeout=60)
    t.ok(r.returncode == 4 and "automation session" in r.stderr, "--maker-updates --check: refused from automation", r.stderr)

    # ---------------------------------------------------------------- R37: batched aptread.show / installed (<= 1 call)
    show_hits, inst_hits = [], []
    orig_show, orig_inst = aptread.show, aptread.installed
    try:
        def _count_show(names_, *a, **kw):
            show_hits.append(list(names_))
            return orig_show(names_, *a, **kw)

        def _count_inst(*a, **kw):
            inst_hits.append(True)
            return orig_inst(*a, **kw)

        aptread.show = _count_show
        aptread.installed = _count_inst

        inst_map = aptread.installed()
        feat_raw = catalog.raw()
        cur_raw = list(feat_raw.get("curated", []))
        pdata = P.load()
        all_pkgs = {e["package"] for e in cur_raw if e.get("package")}
        for c_ in feat_raw.get("categories", ()):
            for pk in c_.get("packages", ()):
                if not pk.startswith(catalog.PROG_PREFIX):
                    all_pkgs.add(pk)
        for pr in pdata.get("programs", ()):
            r_ = pr.get("route") or {}
            if r_.get("package"):
                all_pkgs.add(r_["package"])
        batch = aptread.show(sorted(all_pkgs), inst=inst_map)
        show_fn = lambda ps, _b=batch: {k: _b[k] for k in ps if k in _b}
        comps = aptread.components()
        cur_st = [catalog.entry_state(e, show=show_fn, installed=inst_map, components=comps) for e in cur_raw]
        cats_st = catalog.load(with_details=True, show=show_fn, installed=inst_map,
                               flatpak_state=lambda: (False, False, set()), programs_data=pdata)
        prog_sts = [P.state(pr, show=show_fn, installed=inst_map, flatpak_state=lambda: (False, False, set()))
                    for pr in pdata.get("programs", ())]
        t.ok(len(show_hits) <= 1, "R37: batched catalog/curated/programs invokes aptread.show at most once", len(show_hits))
        t.ok(len(inst_hits) <= 1, "R37: batched catalog/curated/programs invokes aptread.installed at most once", len(inst_hits))
        t.ok(cur_st and cats_st and prog_sts, "R37: batched load returns curated, categories, and programs")

        # P1 #1: catalog.load(with_details=False) still honors flatpak_state when APT lists are empty
        empty_cats_avail = catalog.load(
            with_details=False, path=feat_mix, installed={},
            flatpak_state=lambda: (True, True, set()), programs_data=pdata,
        )
        painter_avail = next(a for a in empty_cats_avail[0]["apps"] if a.get("program_id") == "painter")
        t.eq((painter_avail["program"]["flatpak_on"], painter_avail["program"]["flathub"],
              painter_avail["program"]["available"], painter_avail["installed"]),
             (True, True, True, None),
             "R37 P1-1: empty APT lists (with_details=False) still honors Flathub available state")
        empty_cats_inst = catalog.load(
            with_details=False, path=feat_mix, installed={},
            flatpak_state=lambda: (True, True, {"org.example.Painter"}), programs_data=pdata,
        )
        painter_inst = next(a for a in empty_cats_inst[0]["apps"] if a.get("program_id") == "painter")
        t.eq((painter_inst["installed"], painter_inst["program"]["available"]), ("Flathub", True),
             "R37 P1-1: empty APT lists (with_details=False) still detects Flathub installed state")

        # R37 + R21 + R7: verify single-batch invariant on REAL featured.json + programs.json with Craft & WinBoat
        show_hits.clear()
        inst_hits.clear()
        real_inst = aptread.installed()
        real_feat = catalog.raw(catalog.FILE)
        real_pkgs = {e["package"] for e in real_feat.get("curated", []) if e.get("package")}
        for c_ in real_feat.get("categories", ()):
            for pk in c_.get("packages", ()):
                if not pk.startswith(catalog.PROG_PREFIX):
                    real_pkgs.add(pk)
        for pr in real.get("programs", ()):
            r_ = pr.get("route") or {}
            if r_.get("package"):
                real_pkgs.add(r_["package"])
        real_batch = aptread.show(sorted(real_pkgs), inst=real_inst)
        real_show_fn = lambda ps, _b=real_batch: {k: _b[k] for k in ps if k in _b}
        real_cats_st = catalog.load(with_details=True, path=catalog.FILE, show=real_show_fn,
                                    installed=real_inst, flatpak_state=lambda: (False, False, set()),
                                    programs_data=real)
        real_prog_sts = [P.state(pr, show=real_show_fn, installed=real_inst,
                                 flatpak_state=lambda: (False, False, set()))
                         for pr in real.get("programs", ())]
        t.ok(len(show_hits) <= 1, "R37+R21+R7: real catalog invokes aptread.show at most once", len(show_hits))
        t.ok(len(inst_hits) <= 1, "R37+R21+R7: real catalog invokes aptread.installed at most once", len(inst_hits))
        cat_by_id = {c_["id"]: c_ for c_ in real_cats_st}
        t.ok({"photocraft", "vectorcraft", "artcraft-launcher"} <=
             {a.get("program_id") for a in cat_by_id["graphics"]["apps"]},
             "R21: PhotoCraft, VectorCraft, ArtCraft Launcher in Graphics")
        t.ok({"wordcraft", "gridcraft"} <= {a.get("program_id") for a in cat_by_id["office"]["apps"]},
             "R21: WordCraft and GridCraft in Office")
        t.ok("winboat" in {a.get("program_id") for a in cat_by_id["system"]["apps"]},
             "R7: WinBoat in System tools")
        t.ok(all(st["status_badge"] == "Early Alpha" for st in real_prog_sts if st["id"] in craft_ids),
             "R21: all 5 Craft states carry status_badge='Early Alpha'")
    finally:
        aptread.show, aptread.installed = orig_show, orig_inst

    # ---------------------------------------------------------------- R21 / R7: GitHub Releases .deb + SHA-256 checks
    def gh_entry(pid, api_path, allow_pre=True, aliases=None):
        r = {
            "via": "deb",
            "url": "https://localhost:%d%s" % (PORT, api_path),
            "hosts": ["localhost"],
            "package": "chatter",
            "digest": {"kind": "github-release", "api": "https://localhost:%d%s" % (PORT, api_path),
                       "asset_pattern": r"\.deb$", "allow_prerelease": allow_pre},
            "source": "Downloaded from GitHub Releases.",
            "version": {"from": "github-release"},
        }
        if aliases:
            r["package_aliases"] = list(aliases)
        return {"id": pid, "title": pid.title(), "badge": "Early Alpha", "names": [pid],
                "publisher": "Storytold", "about": "craft", "route": r}

    gh_dig = gh_entry("ghdig", "/gh/releases-digest", allow_pre=True)
    t.eq(P.problems(table(gh_dig)), [], "R21: github-release entry validates cleanly")
    pr_gh = P.probe("ghdig", table(gh_dig))
    t.eq((pr_gh["digest"], pr_gh["version"], pr_gh["size"]), (True, "0.3.0-alpha.1", len(GOOD_BYTES)),
         "R21: probe resolves prerelease amd64 .deb, version, size and asset digest", pr_gh)
    t.eq(P.latest_version("ghdig", table(gh_dig)), "0.3.0-alpha.1", "R21: latest_version reads GitHub tag")
    dl_gh = P.download("ghdig", table(gh_dig), folder=folder)
    t.eq((dl_gh["checked"], dl_gh["fields"]["Package"]), ("digest", "chatter"),
         "R21: download verifies GitHub asset sha256 digest and accepts valid .deb")

    gh_sums = gh_entry("ghsums", "/gh/releases-sums", allow_pre=False)
    dl_sums = P.download("ghsums", table(gh_sums), folder=folder)
    t.eq((dl_sums["checked"], dl_sums["fields"]["Package"]), ("digest", "chatter"),
         "R21: download verifies SHA256SUMS asset and accepts valid .deb")
    t.eq(P.latest_version("ghsums", table(gh_sums)), "0.4.2", "R21: latest_version strips v prefix")

    # Package alias accepted
    gh_alias = gh_entry("ghalias", "/gh/releases-sums", aliases=["chatter"])
    gh_alias["route"]["package"] = "craft-launcher"
    dl_alias = P.download("ghalias", table(gh_alias), folder=folder)
    t.eq(dl_alias["fields"]["Package"], "chatter", "R21: package_aliases accepts alternate dpkg package name")

    # Fail closed on checksum mismatch, disagreement, missing checksum, unmatched SHA256SUMS, non-sha256, foreign host
    refused(gh_entry("ghbad", "/gh/releases-badsum"), "checksum does not match")
    refused(gh_entry("ghconf", "/gh/releases-conflict"), "disagrees with the GitHub asset digest")
    refused(gh_entry("ghnosum", "/gh/releases-nochecksum"), "did not publish a SHA-256 checksum")
    refused(gh_entry("ghunmatch", "/gh/releases-unmatched-sums"), "did not contain a valid SHA-256")
    refused(gh_entry("ghbaresums", "/gh/releases-bare-in-sums"), "did not contain a valid SHA-256")
    refused(gh_entry("ghnonsha", "/gh/releases-nonsha256"), "unsupported asset digest format")
    refused(gh_entry("ghaway", "/gh/releases-away"), "not one of the maker's own https addresses")
    refused(gh_entry("ghredir", "/gh/releases-redir-away"), "not one of the maker's own addresses")

    # Per-asset <asset>.sha256 bare single-line hash IS accepted
    dl_per = P.download("ghper", table(gh_entry("ghper", "/gh/releases-per-asset-bare")), folder=folder)
    t.eq((dl_per["checked"], dl_per["fields"]["Package"]), ("digest", "chatter"),
         "P0-2: per-asset <asset>.sha256 bare 64-hex hash is verified and accepted")

    # P1 #5: package_aliases honored in state(), check_updates(), saved_updates(), and batched show
    fx.set(packages=dict(fx.pkgs(), **{"artcraft-launcher": fixture.pkg("0.2.0-1", "0.2.0-1", "Craft launcher")}))
    try:
        ac_entry = dict(ids["artcraft-launcher"],
                        route=dict(ids["artcraft-launcher"]["route"],
                                   url="https://localhost:%d/gh/releases-sums" % PORT,
                                   hosts=["localhost"],
                                   digest={"kind": "github-release",
                                           "api": "https://localhost:%d/gh/releases-sums" % PORT,
                                           "asset_pattern": r"\.deb$"}))
        ac_inst = aptread.installed()
        ac_st = P.state(ac_entry, show=aptread.show(P.route_packages(ac_entry["route"]), inst=ac_inst),
                        installed=ac_inst, flatpak_state=fp_off)
        t.eq((ac_st["installed"], ac_st["package"]), ("0.2.0-1", "artcraft-launcher"),
             "P1-5: state() detects installed state and dpkg package name via package_aliases", ac_st)
        upd_al = P.check_updates(table(ac_entry))
        t.eq([(r["id"], r["package"], r["installed"], r["new"]) for r in upd_al["rows"]],
             [("artcraft-launcher", "artcraft-launcher", "0.2.0-1", "0.4.2")],
             "P1-5: check_updates() finds updates when an alias package is installed", upd_al)
        saved_al = P.saved_updates(table(ac_entry))
        t.eq([(r["id"], r["package"], r["new"]) for r in saved_al["rows"]],
             [("artcraft-launcher", "artcraft-launcher", "0.4.2")],
             "P1-5: saved_updates() retains update row for installed alias package", saved_al)
    finally:
        fx.reset()
finally:
    srv.shutdown()
    fixture.remove(W)
sys.exit(t.finish())
