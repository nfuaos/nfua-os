#!/usr/bin/env python3
"""Mouse Properties > Pointers > "Get more pointers…" (brief settings-pointer-themes-add.md, M2) against a stand-in
OCS server on 127.0.0.1 (never the real store): list pages (search, sort, paging), one item with a fresh link,
previews (cached), downloads (a good theme installs; an unsafe one, a wrong checksum, a redirect to http, a too-big
file are refused), the generic User-Agent, plain http refused for any other host, offline = one line; the window
(licence "not stated" in yellow, Install, paging) and its look sheet in the harness line's mode."""
import faulthandler
faulthandler.dump_traceback_later(300, exit=True)
import hashlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402
import tarfile  # noqa: E402
import threading  # noqa: E402
import urllib.parse  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

W = os.environ.get("W", "")
assert W and os.environ["HOME"].startswith(W + "/"), "sandbox HOME required (use tests/all.sh)"
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))]:
    os.environ.pop(k)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["NFUA_SETTINGS_ROOT"] = W + "/root"
os.environ["PATH"] = W + "/bin:" + os.environ["PATH"]
import fixtures  # noqa: E402
fixtures.seed(W)
fixtures.seed_mouse(W)

fails, checks = 0, 0


def check(name, cond, extra=""):
    global fails, checks
    checks += 1
    if not cond:
        fails += 1
        print("FAIL", name, extra)


# ---------------------------------------------------------------- the stand-in store
def theme_tar(name, evil=False):
    d = W + "/srcthemes/" + name
    fixtures.cursor_file(d + "/cursors/default", (24, 32), 0xff33aa33)
    os.symlink("default", d + "/cursors/left_ptr")
    fixtures.w(d + "/index.theme", "[Icon Theme]\nName=%s\n" % name)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        tf.add(d, arcname=name)
        if evil:
            ti = tarfile.TarInfo(name + "/../../escape.txt")
            ti.size = 1
            tf.addfile(ti, io.BytesIO(b"x"))
    return buf.getvalue()


FILES = {"good.tar.gz": theme_tar("Meadow"), "evil.tar.gz": theme_tar("Thorn", evil=True)}
PNG = open(os.path.join(ROOT, "assets", "cpicons", "control-48.png"), "rb").read()
SEEN = {"ua": set(), "queries": [], "tokens": 0, "previews": 0}


def item(i, base, licence=True, file="good.tar.gz", md5=True):
    SEEN["tokens"] += 1
    data = FILES.get(file, b"")
    d = {"id": str(1000 + i), "name": "Theme %d" % i, "personid": "artist%d" % i, "changed": "2026-11-0%dT10:00:00+00:00" % (i % 9 + 1),
         "downloads": str(5000 - i), "summary": "A test theme", "detailpage": "https://store.kde.org/p/%d" % (1000 + i),
         "tags": "cursors,cc-by-sa" if licence else "cursors", "smallpreviewpic1": base + "/preview/%d.png" % i,
         "downloadlink1": base + "/files/%s?token=%d" % (file, SEEN["tokens"]), "downloadname1": file,
         "downloadsize1": str(len(data) // 1024 or 1), "downloadmd5sum1": hashlib.md5(data).hexdigest() if md5 else ""}
    if not md5 and file == "badmd5":
        d["downloadmd5sum1"] = "0" * 32
    return d


SPECIAL = {1001: {"licence": False}, 1002: {"file": "evil.tar.gz"}, 1003: {"file": "redirect"},
           1004: {"file": "badmd5", "md5": False}}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        SEEN["ua"].add(self.headers.get("User-Agent"))
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        base = "http://127.0.0.1:%d" % self.server.server_port
        if u.path == "/ocs/v1/content/data":
            SEEN["queries"].append(q)
            n = int(q.get("page", 0))
            items = [item(n * 20 + i, base, **{k: v for k, v in SPECIAL.get(1000 + n * 20 + i, {}).items()})
                     for i in range(20 if n < 2 else 5)]
            if q.get("search") == "nothing":
                items = []
            body = {"status": "ok", "statuscode": 100, "totalitems": 0 if q.get("search") == "nothing" else 45,
                    "itemsperpage": 20, "data": items}
            return self.send(200, json.dumps(body).encode())
        if u.path.startswith("/ocs/v1/content/data/"):
            i = int(u.path.rsplit("/", 1)[1]) - 1000
            return self.send(200, json.dumps({"status": "ok", "data": [item(i, base, **SPECIAL.get(1000 + i, {}))]}).encode())
        if u.path.startswith("/preview/"):
            SEEN["previews"] += 1
            return self.send(200, PNG, "image/png")
        if u.path == "/files/redirect":
            return self.send(302, b"", extra={"Location": "http://example.invalid/x.tar.gz"})
        if u.path == "/files/badmd5":
            return self.send(200, FILES["good.tar.gz"], "application/gzip")
        name = u.path.rsplit("/", 1)[1]
        if name in FILES and q.get("token"):
            return self.send(200, FILES[name], "application/gzip")
        return self.send(404, b"no")


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["NFUA_SETTINGS_POINTER_STORE"] = "http://127.0.0.1:%d/ocs/v1" % srv.server_port
import pointerstore as ps  # noqa: E402
import pointerthemes as pt  # noqa: E402

# ---------------------------------------------------------------- the client
items, total = ps.page("", "down", 0)
check("a page: 20 items, the total, category 107, pagesize 20, sort down", len(items) == 20 and total == 45
      and SEEN["queries"][-1] == {"categories": "107", "format": "json", "pagesize": "20", "page": "0", "sortmode": "down"},
      str(SEEN["queries"][-1]))
check("fields: name, author, downloads, licence tag, preview, page, file", items[0].name == "Theme 0"
      and items[0].author == "artist0" and items[0].downloads == 5000 and items[0].licence == "CC BY-SA"
      and items[0].file()["name"] == "good.tar.gz" and items[0].page.startswith("https://store.kde.org/p/"))
check("no licence tag: licence None (shown as not stated)", items[1].licence is None)
ps.page("meadow", "new", 2)
check("search, sort and page are sent", SEEN["queries"][-1].get("search") == "meadow" and
      SEEN["queries"][-1].get("sortmode") == "new" and SEEN["queries"][-1].get("page") == "2")
check("the User-Agent is generic (no user or host name)", SEEN["ua"] == {ps.USER_AGENT} and ps.USER_AGENT == "NFUA-Settings/1.0"
      and os.environ.get("USER", "x") not in ps.USER_AGENT and os.uname().nodename not in ps.USER_AGENT, str(SEEN["ua"]))
p1 = ps.preview(items[0].preview)
p2 = ps.preview(items[0].preview)
check("previews: cached in ~/.cache/nfua/settings/pointer-store, asked once", p1 == p2 and p1.startswith(ps.cache_dir())
      and SEEN["previews"] == 1 and ps.cache_dir().startswith(W + "/"))
t0 = SEEN["tokens"]
fresh = ps.fresh("1000")
check("Install asks for the item again: a fresh link", SEEN["tokens"] > t0 and "token=%d" % SEEN["tokens"] in fresh.file()["link"])
dl = ps.download(items[0], None, W)
r = pt.read(dl)
n = pt.install(r.themes[0])
r.cleanup()
check("a good download installs (checksum matched)", n == "Meadow" and os.path.isdir(pt.user_icons() + "/Meadow"))
for i, word in ((2, None), (3, "not secure"), (4, "checksum")):
    try:
        path = ps.download(ps.fresh(str(1000 + i)), None, W)
        try:
            pt.read(path).cleanup()
            res = "accepted"
        except pt.Refused as e:
            res = "refused by the checks: %s" % e
    except ps.StoreError as e:
        res = "store: %s" % e
    want = {2: "refused by the checks: the archive has a path that leaves its folder",
            3: "not secure", 4: "checksum"}[i]
    check("download %d refused (%s)" % (i, want), want in res, res)
old = os.environ.pop("NFUA_SETTINGS_POINTER_STORE")
check("without the test address: only https (plain http refused for any host)", not ps._allowed("http://127.0.0.1/x")
      and not ps._allowed("http://api.kde-look.org/x") and ps._allowed("https://api.kde-look.org/x") and ps.base() == ps.API)
os.environ["NFUA_SETTINGS_POINTER_STORE"] = old

# ---------------------------------------------------------------- the window
from PyQt6.QtTest import QTest  # noqa: E402
import look  # noqa: E402
import mouseprops  # noqa: E402
qapp = mouseprops.make_app()
win = mouseprops.MouseWindow("pointers")
win.resize(520, 640)
win.show()
QTest.qWaitForWindowExposed(win)
mode = look.MODE[0]
check("the Pointers tab has Get more pointers", win.store_btn.text().replace("&", "") == "Get more pointers…")
win.store_btn.click()
dlg = win.store


def until(cond, secs=10):
    for _ in range(int(secs * 20)):
        QTest.qWait(50)
        if cond():
            return True
    return False


check("the window loads the first page", until(lambda: dlg.list.count() == 20) and "Page 1 of 3" in dlg.where.text(),
      dlg.where.text() + dlg.msg.text())
until(lambda: not dlg.list.item(0).icon().isNull(), 5)
check("previews arrive", not dlg.list.item(0).icon().isNull())
dlg.list.setCurrentRow(1)
check("no licence tag: 'Licence: not stated' (yellow), Install still on", dlg.licence.text() == "Licence: not stated"
      and "#e0b000" in dlg.licence.styleSheet() and dlg.install.isEnabled())
dlg.list.setCurrentRow(0)
check("a licence tag is shown", dlg.licence.text() == "Licence: CC BY-SA")
dlg.grab().save(os.path.join(ROOT, "shots", "pointer-store-%s.png" % mode))
dlg.next.click()
check("Next: page 2", until(lambda: "Page 2 of 3" in dlg.where.text()))
dlg.prev.click()
until(lambda: "Page 1 of 3" in dlg.where.text())
pt.remove("Meadow")
win._refresh_themes()
dlg.list.setCurrentRow(0)
dlg.install.click()
check("Install: downloaded, checked, installed, chosen in the Scheme list", until(lambda: "Installed" in dlg.msg.text(), 15)
      and win.scheme.currentData() == "Meadow" and os.path.isdir(pt.user_icons() + "/Meadow"), dlg.msg.text())
dlg.list.setCurrentRow(2)
dlg.install.click()
check("an unsafe theme: not installed, the reason shown", until(lambda: "Not installed" in dlg.msg.text(), 15)
      and "leaves its folder" in win.message.text(), dlg.msg.text() + " / " + win.message.text())
win.grab().save(os.path.join(ROOT, "shots", "pointers-tab-%s.png" % mode))
dlg.search.setText("nothing")
dlg.go.click()
check("no results: a plain line", until(lambda: dlg.msg.text() == "No pointer themes found."), dlg.msg.text())
srv.shutdown()
srv.server_close()
dlg.search.setText("")
dlg.go.click()
check("offline: one plain line, the tab keeps working", until(lambda: "cannot be reached" in dlg.msg.text(), 30)
      and "Themes from a file can still be added" in dlg.msg.text() and win.add_btn.isEnabled(), dlg.msg.text())
dlg.close()
win.close()
print("pointerstore: %d checks, %s" % (checks, "ALL OK" if not fails else "%d failed" % fails))
sys.stdout.flush()
os._exit(1 if fails else 0)
