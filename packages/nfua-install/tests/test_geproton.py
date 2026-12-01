"""GE-Proton installer & Updates tracker tests (M-03): local TLS mock GitHub API, SHA-512 verification
before extraction, fail-closed bad checksum/filename/path-traversal/redirect, preserving older builds,
saved state, Claude gate, and --ge-proton / --install-ge-proton CLI. No real network or Steam files touched.
"""
import hashlib
import http.server
import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

import fixture  # noqa: E402

t = Checks("geproton")
W = tempfile.mkdtemp(prefix="nfua-install-gep-")
fx = fixture.build(W)
fx.apply_env()
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    del os.environ[k]

from nfua_install import cli, geproton  # noqa: E402


def make_ge_tarball(tag_dir, extra_members=()):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, content, mode in (
            (tag_dir + "/proton", b"#!/bin/sh\necho proton\n", 0o755),
            (tag_dir + "/compatibilitytool.vdf",
             ('"compatibilitytools"\n{\n  "compat_tools"\n  {\n    "%s"\n    {\n      "display_name" "%s"\n    }\n  }\n}\n'
              % (tag_dir, tag_dir)).encode("utf-8"), 0o644),
        ):
            ti = tarfile.TarInfo(rel)
            ti.size = len(content)
            ti.mode = mode
            tf.addfile(ti, io.BytesIO(content))
        for ti, data in extra_members:
            tf.addfile(ti, io.BytesIO(data) if data is not None else None)
    return buf.getvalue()


GOOD_TAG = "GE-Proton12-1"
GOOD_TAR_NAME = GOOD_TAG + ".tar.gz"
GOOD_SHA_NAME = GOOD_TAG + ".sha512sum"
GOOD_TAR = make_ge_tarball(GOOD_TAG)
GOOD_SHA = hashlib.sha512(GOOD_TAR).hexdigest()

ti_trav = tarfile.TarInfo("../evil.txt")
ti_trav.size = 3
TRAV_TAR = make_ge_tarball("GE-Proton12-2", extra_members=[(ti_trav, b"bad")])
TRAV_SHA = hashlib.sha512(TRAV_TAR).hexdigest()

ti_sym = tarfile.TarInfo("GE-Proton12-3/escape")
ti_sym.type = tarfile.SYMTYPE
ti_sym.linkname = "../../outside"
SYM_TAR = make_ge_tarball("GE-Proton12-3", extra_members=[(ti_sym, None)])
SYM_SHA = hashlib.sha512(SYM_TAR).hexdigest()

CERT = os.path.join(W, "cert.pem")
KEY = os.path.join(W, "key.pem")
subprocess.run(
    ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", KEY, "-out", CERT,
     "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
os.environ["SSL_CERT_FILE"] = CERT
hits = []


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", headers=()):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        hits.append(self.path)
        port = self.server.server_address[1]
        base = "https://localhost:%d" % port
        if self.path == "/releases/latest":
            rel = {
                "tag_name": GOOD_TAG,
                "name": GOOD_TAG,
                "published_at": "2026-11-28T00:00:00Z",
                "html_url": base + "/tag/" + GOOD_TAG,
                "assets": [
                    {"name": GOOD_TAR_NAME, "size": len(GOOD_TAR), "browser_download_url": base + "/dl/" + GOOD_TAR_NAME},
                    {"name": GOOD_SHA_NAME, "size": 160, "browser_download_url": base + "/dl/" + GOOD_SHA_NAME},
                ],
            }
            return self._send(200, json.dumps(rel).encode("utf-8"))
        if self.path == "/dl/" + GOOD_TAR_NAME:
            return self._send(200, GOOD_TAR)
        if self.path == "/dl/" + GOOD_SHA_NAME:
            return self._send(200, ("%s  %s\n" % (GOOD_SHA, GOOD_TAR_NAME)).encode("utf-8"))
        if self.path == "/dl/bad.sha512sum":
            return self._send(200, ("%s  %s\n" % ("0" * 128, GOOD_TAR_NAME)).encode("utf-8"))
        if self.path == "/dl/wrongname.sha512sum":
            return self._send(200, ("%s  other.tar.gz\n" % GOOD_SHA).encode("utf-8"))
        if self.path == "/dl/trav.tar.gz":
            return self._send(200, TRAV_TAR)
        if self.path == "/dl/trav.sha512sum":
            return self._send(200, ("%s  trav.tar.gz\n" % TRAV_SHA).encode("utf-8"))
        if self.path == "/dl/sym.tar.gz":
            return self._send(200, SYM_TAR)
        if self.path == "/dl/sym.sha512sum":
            return self._send(200, ("%s  sym.tar.gz\n" % SYM_SHA).encode("utf-8"))
        if self.path == "/dl/away":
            return self._send(302, headers=[("Location", "https://elsewhere.example.invalid/evil.tar.gz")])
        return self._send(404)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(CERT, KEY)
srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
API = "https://localhost:%d/releases/latest" % PORT
os.environ["NFUA_INSTALL_GEPROTON_API"] = API

try:
    # 1. Version parsing and compat_dirs detection
    t.eq(geproton.parse_version("GE-Proton11-12-x86_64"), (11, 12), "parses version with -x86_64 suffix")
    t.eq(geproton.parse_version("GE-Proton9-27"), (9, 27), "parses version")
    t.ok(geproton.newer((11, 12), (12, 1)), "12-1 > 11-12")
    t.ok(not geproton.newer((12, 1), (12, 1)), "equal versions not newer")

    compat = os.path.join(fx.home, ".steam", "root", "compatibilitytools.d")
    old_dir = os.path.join(compat, "GE-Proton10-5-x86_64")
    os.makedirs(old_dir, exist_ok=True)
    with open(os.path.join(old_dir, "proton"), "w") as f:
        f.write("#!/bin/sh\n")
    t.eq(geproton.target_compat_dir(), compat, "detects ~/.steam/root/compatibilitytools.d")
    inst0 = geproton.installed()
    t.eq([b["tag"] for b in inst0], ["GE-Proton10-5"], "finds existing GE-Proton build")

    # 2. Local status before check (no network)
    hits.clear()
    st0 = geproton.status()
    t.eq(hits, [], "status() never hits network")
    t.eq(st0["latest_available"], None, "not checked yet")
    t.eq(st0["update_available"], False, "no update known without check")

    # 3. Check updates against mock GitHub server
    st1 = geproton.check_updates()
    t.ok("/releases/latest" in hits, "check_updates queries API")
    t.eq(st1["latest_available"]["tag"], GOOD_TAG, "latest tag parsed")
    t.eq(st1["update_available"], True, "12-1 > 10-5 -> update available")
    st_saved = geproton.status()
    t.eq(st_saved["latest_available"]["tag"], GOOD_TAG, "saved state persisted locally")

    # 4. Fail-closed bad SHA-512 checksum BEFORE extraction
    bad_rel = dict(st1["latest_available"], sha512_url="https://localhost:%d/dl/bad.sha512sum" % PORT)
    try:
        geproton.install(release=bad_rel)
        t.ok(False, "bad sha512 must fail closed")
    except geproton.Problem as e:
        t.ok("checksum mismatch" in str(e).lower(), "bad sha512 rejected before extraction", str(e))
    t.ok(not os.path.exists(os.path.join(compat, GOOD_TAG)), "bad checksum extracted nothing")
    t.eq(os.listdir(geproton._downloads_dir()), [], "part file cleaned up after bad checksum")

    # 5. Fail-closed mismatched filename in .sha512sum
    wrong_name_rel = dict(st1["latest_available"], sha512_url="https://localhost:%d/dl/wrongname.sha512sum" % PORT)
    try:
        geproton.install(release=wrong_name_rel)
        t.ok(False, "wrong filename in sha512sum must fail closed")
    except geproton.Problem as e:
        t.ok("instead of" in str(e), "mismatched filename in sha512sum rejected", str(e))

    # 6. Fail-closed untrusted redirect & path traversal / escaping symlink
    away_rel = dict(st1["latest_available"], tarball_url="https://localhost:%d/dl/away" % PORT)
    try:
        geproton.install(release=away_rel)
        t.ok(False, "untrusted redirect must fail closed")
    except geproton.Problem as e:
        t.ok("untrusted" in str(e).lower() or "redirect" in str(e).lower(), "untrusted redirect rejected", str(e))

    trav_rel = {
        "tag": "GE-Proton12-2", "version": [12, 2], "name": "GE-Proton12-2",
        "tarball_url": "https://localhost:%d/dl/trav.tar.gz" % PORT, "tarball_name": "trav.tar.gz", "tarball_size": len(TRAV_TAR),
        "sha512_url": "https://localhost:%d/dl/trav.sha512sum" % PORT, "sha512_name": "trav.sha512sum",
    }
    try:
        geproton.install(release=trav_rel)
        t.ok(False, "path traversal tarball must fail closed")
    except geproton.Problem as e:
        t.ok("unsafe archive path" in str(e), "path traversal rejected", str(e))
    t.ok(not os.path.exists(os.path.join(compat, "evil.txt")), "traversal wrote nothing")

    sym_rel = {
        "tag": "GE-Proton12-3", "version": [12, 3], "name": "GE-Proton12-3",
        "tarball_url": "https://localhost:%d/dl/sym.tar.gz" % PORT, "tarball_name": "sym.tar.gz", "tarball_size": len(SYM_TAR),
        "sha512_url": "https://localhost:%d/dl/sym.sha512sum" % PORT, "sha512_name": "sym.sha512sum",
    }
    try:
        geproton.install(release=sym_rel)
        t.ok(False, "escaping symlink tarball must fail closed")
    except geproton.Problem as e:
        t.ok("unsafe archive link" in str(e), "escaping symlink rejected", str(e))

    # 7. Happy path: verified SHA-512 install keeps older GE-Proton10-5-x86_64 intact!
    msgs = []
    res = geproton.install(on_progress=msgs.append)
    t.ok(res["ok"] and res["sha512"] == GOOD_SHA, "verified SHA-512 install succeeded", res)
    t.ok(os.path.isfile(os.path.join(compat, GOOD_TAG, "proton")), "new GE-Proton proton script extracted")
    t.ok(os.path.isfile(os.path.join(old_dir, "proton")), "older GE-Proton build preserved intact")
    t.eq(res["kept_older"], ["GE-Proton10-5-x86_64"], "older build listed in kept_older")
    t.ok(any("SHA-512 verified" in m for m in msgs), "progress reported SHA-512 verification")
    st2 = geproton.status()
    t.eq(st2["update_available"], False, "now up to date")
    t.eq([b["tag"] for b in st2["installed"]], ["GE-Proton12-1", "GE-Proton10-5"], "both builds listed newest first")

    # 8. Claude gate refuses network calls
    hits_before = len(hits)
    os.environ["CLAUDECODE"] = "1"
    for fn in (geproton.latest_release, geproton.check_updates, geproton.install):
        try:
            fn()
            t.ok(False, "Claude gate on %s" % fn.__name__)
        except geproton.Problem as e:
            t.ok("automation session" in str(e), "automation gate refused %s" % fn.__name__)
    del os.environ["CLAUDECODE"]
    t.eq(len(hits), hits_before, "Claude gate hit zero network endpoints")

    # 9. CLI flags (--ge-proton, --install-ge-proton)
    a = cli.parse(["--install-ge-proton"])
    t.eq((a["install_ge_proton"], a["page"]), (True, "gaming"), "--install-ge-proton parses")
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--ge-proton", "--json"],
                       capture_output=True, text=True, env=fx.env(), timeout=60)
    t.eq(r.returncode, 0, "--ge-proton --json exits 0", r.stderr)
    d = json.loads(r.stdout)
    t.eq([b["tag"] for b in d["installed"]], ["GE-Proton12-1", "GE-Proton10-5"], "--ge-proton --json reports builds")
    r2 = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--ge-proton", "--check"],
                        capture_output=True, text=True, env=fx.env(CLAUDECODE="1"), timeout=60)
    t.eq(r2.returncode, 4, "--ge-proton --check refused from Claude session with exit 4", r2.stderr)

    # 10. Fable X-4: packaged /usr refuses test env overrides and localhost API host
    old_argv0 = sys.argv[0]
    try:
        sys.argv[0] = "/usr/lib/nfua/nfua-install/run.py"
        t.ok("localhost" not in geproton._effective_hosts("https://localhost:%d/releases/latest" % PORT, None),
             "X-4: packaged /usr entry never allows localhost in _effective_hosts")
        t.eq(geproton.compat_dirs(home=W, env={"NFUA_INSTALL_COMPAT_DIR": compat}), [],
             "X-4: packaged /usr entry ignores NFUA_INSTALL_COMPAT_DIR")
        t.eq(geproton.target_compat_dir(home=W, env={"NFUA_INSTALL_COMPAT_DIR": compat}),
             os.path.join(W, ".steam", "root", "compatibilitytools.d"),
             "X-4: packaged /usr target_compat_dir ignores NFUA_INSTALL_COMPAT_DIR")
    finally:
        sys.argv[0] = old_argv0
finally:
    srv.shutdown()
    fixture.remove(W)

sys.exit(t.finish())
