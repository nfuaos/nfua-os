"""AppImages and the default opener, all in a throwaway HOME: reading (ELF header, update information,
the menu entry and the icon through a link; the file is never run), install into ~/Applications, install
again, remove (to the stand-in Recycle Bin), update sources (zsync, GitHub releases through a fake fetch),
update with the stand-in zsync, the default opener in mimeapps.list with its exact undo, --inspect /
--appimages on the command line."""
import json
import os
import shutil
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

t = Checks("appimage")
W = tempfile.mkdtemp(prefix="nfua-install-appimage-test-")
fx = fixture.build(W)
fx.apply_env()
from nfua_install import appimage, cli, opener      # noqa: E402

APP1 = fixture.appimage(fx, "Pixelpad", "1.0", update="zsync|https://updates.example.invalid/Pixelpad.AppImage.zsync")
APP2 = fixture.appimage(fx, "Pixelpad", "2.0", update="zsync|https://updates.example.invalid/Pixelpad.AppImage.zsync",
                        file_name="Pixelpad-2.0-new.AppImage")
RAN = os.path.join(W, "APPRUN-WAS-RUN")


def s_read():
    e = appimage.elf_info(APP1)
    t.eq(e["type"], 2, "type 2 AppImage mark")
    t.eq(e["update"], "zsync|https://updates.example.invalid/Pixelpad.AppImage.zsync", "update information")
    with open(APP1, "rb") as f:
        f.seek(e["offset"])
        t.eq(f.read(4), b"hsqs", "the squashfs starts where the ELF header says")
    i = appimage.inspect(APP1)
    t.eq(i["problems"], [], "read without problems")
    t.eq((i["name"], i["version"], i["comment"]), ("Pixelpad", "1.0", "a test app called Pixelpad"), "menu entry")
    t.ok(i["icon"] and appimage.icon_ext(i["icon"]) == ".png", "the icon behind .DirIcon -> usr/share/icons", i["icon"])
    t.ok(i["icon"].startswith(os.path.realpath(i["work"])), "extracted into the private work folder")
    appimage.cleanup(i)
    t.ok(not os.path.exists(i["work"]), "cleanup removes it")
    t.ok(not os.path.exists(RAN), "the AppImage was never run")
    plain = os.path.join(W, "plain-program")
    shutil.copy("/bin/true", plain)
    t.ok(appimage.inspect(plain)["problems"], "a normal program is not an AppImage")
    txt = os.path.join(W, "x.AppImage")
    open(txt, "w").write("hello")
    t.ok(appimage.inspect(txt)["problems"], "a text file named .AppImage")
    t.eq((cli.kind_of(APP1), cli.kind_of(fx.deb("tool", "1.0")), cli.kind_of(txt)), ("appimage", "deb", None),
         "the kind comes from the first bytes")


def s_install():
    i = appimage.inspect(APP1)
    row = appimage.install(i)
    appimage.cleanup(i)
    apps = os.path.join(fx.home, "Applications")
    t.eq(row["file"], os.path.join(apps, os.path.basename(APP1)), "copied into ~/Applications")
    t.eq(oct(os.stat(row["file"]).st_mode & 0o777), "0o755", "executable")
    t.ok(os.path.exists(APP1), "the original stays where it was")
    d = open(row["desktop"]).read()
    t.ok(row["desktop"].startswith(os.path.join(fx.home, ".local/share/applications/nfua-appimage-pixelpad")),
         "menu entry in the user's applications folder", row["desktop"])
    t.ok('Exec="%s" %%U' % row["file"] in d and "Name=Pixelpad" in d and "Categories=Utility;" in d, "menu entry text", d)
    t.ok("Icon=%s" % row["icon"] in d and os.path.isfile(row["icon"]), "icon copied and named")
    t.ok(row["icon"].startswith(os.path.join(fx.home, ".local/share/nfua/install")), "icon under the app's data folder")
    t.eq([r["id"] for r in appimage.installed()], ["pixelpad"], "manifest row")
    t.eq(appimage.find(row["file"]), "pixelpad", "found by its file")
    i = appimage.inspect(APP1)
    i["sha256"] = "0" * 64
    try:
        appimage.install(i)
        t.ok(False, "a file that changed after it was shown is refused")
    except appimage.Problem:
        t.ok(True, "a file that changed after it was shown is refused")
    appimage.cleanup(i)
    t.ok(not os.path.exists(RAN), "still never run")


def s_update():
    t.eq(appimage.update_source("zsync|https://u.example.invalid/a.zsync"), "https://u.example.invalid/a.zsync", "zsync|URL")
    t.eq(appimage.update_source("zsync|http://plain.example.invalid/a.zsync"), "http://plain.example.invalid/a.zsync",
         "plain http is allowed (the window warns in red)")
    t.ok(appimage.plain_http("http://x/a") and not appimage.plain_http("https://x/a"), "plain http is recognised")
    for bad in ("", "zsync|ftp://plain.example.invalid/a.zsync", "bintray-zsync|a|b|c|d", "zsync|a|b"):
        try:
            appimage.update_source(bad)
            t.ok(False, "refused: %r" % bad)
        except appimage.Problem:
            t.ok(True, "refused: %r" % bad)
    asked = []

    def fetch(url):
        asked.append(url)
        return json.dumps({"assets": [{"name": "Tool-3.0-x86_64.AppImage", "browser_download_url": "https://x/t"},
                                      {"name": "Tool-3.0-x86_64.AppImage.zsync",
                                       "browser_download_url": "https://dl.example.invalid/Tool.zsync"}]}).encode()
    u = appimage.update_source("gh-releases-zsync|someone|tool|latest|Tool-*x86_64.AppImage.zsync", fetch=fetch)
    t.eq(u, "https://dl.example.invalid/Tool.zsync", "GitHub release: the matching .zsync asset")
    t.eq(asked, ["https://api.github.com/repos/someone/tool/releases/latest"], "asked the public releases API")
    try:
        appimage.update_source("gh-releases-zsync|some one|tool|latest|x", fetch=fetch)
        t.ok(False, "an odd owner name is refused")
    except appimage.Problem:
        t.ok(True, "an odd owner name is refused")
    url = "https://updates.example.invalid/Pixelpad.AppImage.zsync"
    import socket as _socket
    real_gai = _socket.getaddrinfo
    _socket.getaddrinfo = lambda h, p, *a, **kw: (
        [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("93.184.216.34", p or 443))]
        if str(h).endswith(".example.invalid") else real_gai(h, p, *a, **kw)
    )
    try:
        try:
            appimage.update("pixelpad", url)
            t.ok(False, "zsync without an answer: Problem")
        except appimage.Problem as e:
            t.ok("nothing was changed" in str(e), "zsync without an answer: nothing changed", e)
        t.eq(appimage.installed()[0]["version"], "1.0", "still 1.0")
        fixture.zsync_source(fx, url, APP2)
        before = fixture.trashed(fx)
        seen_popen = []
        real_popen = subprocess.Popen

        def spy_popen(argv, *a, **kw):
            seen_popen.append(list(argv))
            return real_popen(argv, *a, **kw)

        subprocess.Popen = spy_popen
        try:
            row = appimage.update("pixelpad", url)
        finally:
            subprocess.Popen = real_popen
        t.ok(seen_popen and "--" in seen_popen[0] and seen_popen[0][-1] == url,
             "zsync receives -- before url", seen_popen)
        t.eq(row["version"], "2.0", "updated to 2.0")
        t.eq(appimage.sha256_of(row["file"]), appimage.sha256_of(APP2), "the new file is in place, same name")
        t.eq(len(fixture.trashed(fx)), len(before) + 1, "the old version went to the Recycle Bin")
        t.eq([n for n in os.listdir(os.path.join(fx.home, "Applications")) if n.startswith(".nfua-update")], [],
             "no work folder left")
        t.ok(not os.path.exists(RAN), "the AppImage was never run")

        # _validate_https_url(url, resolve=True) runs BEFORE zsync is invoked
        zsync_invoked = []
        subprocess.Popen = lambda argv, *a, **kw: (zsync_invoked.append(argv), real_popen(argv, *a, **kw))[1]
        try:
            for bad_z_url in ("http://plain.example.invalid/a.zsync", "https://127.0.0.1/a.zsync",
                              "https://localhost/a.zsync"):
                try:
                    appimage.update("pixelpad", bad_z_url)
                    t.ok(False, "update rejects %s before zsync" % bad_z_url)
                except appimage.Problem:
                    t.ok(True, "update rejects %s before zsync" % bad_z_url)
            t.eq(zsync_invoked, [], "zsync was never invoked for blocked URLs")
        finally:
            subprocess.Popen = real_popen
    finally:
        _socket.getaddrinfo = real_gai


def s_hardening():
    # % escaping in Exec=, unsafe characters rejected in TryExec=/Icon=
    dt = appimage.desktop_text("pctapp", {"name": "Pct App", "keys": {}},
                               "/home/user/Applications/App%20Name.AppImage",
                               "/home/user/.local/share/icons/app.png")
    t.ok('Exec="/home/user/Applications/App%%20Name.AppImage" %U\n' in dt,
         "percent signs in file_path escaped to %% in Exec=", dt)
    t.ok("TryExec=/home/user/Applications/App%20Name.AppImage\n" in dt,
         "TryExec keeps literal %", dt)
    for bad_path in ("/tmp/a\nb.AppImage", "/tmp/a\rb.AppImage", "/tmp/a\x00b.AppImage"):
        try:
            appimage.desktop_text("bad", {"name": "Bad", "keys": {}}, bad_path, None)
            t.ok(False, "unsafe AppImage path rejected: %r" % bad_path)
        except appimage.Problem:
            t.ok(True, "unsafe AppImage path rejected: %r" % bad_path)
        try:
            appimage.desktop_text("bad", {"name": "Bad", "keys": {}}, "/tmp/ok.AppImage", bad_path)
            t.ok(False, "unsafe Icon path rejected: %r" % bad_path)
        except appimage.Problem:
            t.ok(True, "unsafe Icon path rejected: %r" % bad_path)

    # dash-prefixed AppImage path works cleanly with unsquashfs (abspath) and filename sanitized
    dash_src = fixture.appimage(fx, "DashPct", "1.0", file_name="-Dash%20App.AppImage")
    orig_cwd = os.getcwd()
    os.chdir(W)
    try:
        di = appimage.inspect("-Dash%20App.AppImage")
        t.eq(di["problems"], [], "inspect handles dash-prefixed relative path", di)
        appimage.cleanup(di)
    finally:
        os.chdir(orig_cwd)
    di2 = appimage.inspect(dash_src)
    drow = appimage.install(di2)
    appimage.cleanup(di2)
    t.ok('Exec="%s" %%U' % drow["file"].replace("%", "%%") in open(drow["desktop"]).read(),
         "installed dash/% AppImage escapes %% in .desktop Exec=")
    appimage.remove(drow["id"])


def s_missing_zsync():
    import hashlib
    url = "https://updates.example.invalid/ZsyncFallback.AppImage.zsync"
    app_v1 = fixture.appimage(fx, "ZsyncFallback", "1.0", update="zsync|" + url)
    app_v2 = fixture.appimage(fx, "ZsyncFallback", "2.0", update="zsync|" + url,
                              file_name="ZsyncFallback-2.0.AppImage")
    info = appimage.inspect(app_v1)
    appimage.install(info)
    appimage.cleanup(info)
    data_v2 = open(app_v2, "rb").read()
    sha1_v2 = hashlib.sha1(data_v2).hexdigest()
    sha256_v2 = hashlib.sha256(data_v2).hexdigest()
    real_which = shutil.which
    shutil.which = lambda cmd, *a, **kw: None if cmd == "zsync" else real_which(cmd, *a, **kw)
    import socket as _socket_outer
    real_gai_outer = _socket_outer.getaddrinfo
    _socket_outer.getaddrinfo = lambda h, p, *a, **kw: (
        [(_socket_outer.AF_INET, _socket_outer.SOCK_STREAM, 6, "", ("93.184.216.34", p or 443))]
        if str(h).endswith(".example.invalid") else real_gai_outer(h, p, *a, **kw)
    )
    try:
        t.ok(not appimage.has_zsync(), "mocked missing zsync is detected")
        try:
            appimage.update("zsyncfallback", "http://plain.example.invalid/a.zsync")
            t.ok(False, "plain http without zsync raises Problem")
        except appimage.Problem as e:
            t.ok("HTTPS" in str(e),
                 "plain http without zsync gives clear HTTPS-only message", e)

        try:
            appimage.update("zsyncfallback", url, fetch=lambda _u, _lim=0: b"zsync: 0.6.2\nLength: 10\n\n")
            t.ok(False, "zsync file without URL/checksum raises Problem")
        except appimage.Problem as e:
            t.ok("zsync is not installed" in str(e), "missing fallback URL gives clear message", e)

        bad_zsync = ("zsync: 0.6.2\nURL: ZsyncFallback-2.0.AppImage\nLength: %d\nSHA-1: %s\n\n" % (
            len(data_v2), "0" * 40)).encode()

        def fake_dl(dl_url, dest, expected_len=None, on_line=None):
            with open(dest, "wb") as fh:
                fh.write(data_v2)
            return len(data_v2), sha256_v2, sha1_v2

        try:
            appimage.update("zsyncfallback", url, fetch=lambda _u, _lim=0: bad_zsync, download=fake_dl)
            t.ok(False, "checksum mismatch raises Problem")
        except appimage.Problem as e:
            t.ok("checksum" in str(e) and "nothing was changed" in str(e), "checksum mismatch refused", e)

        good_zsync = ("zsync: 0.6.2\nURL: ZsyncFallback-2.0.AppImage\nLength: %d\nSHA-1: %s\nSHA-256: %s\n\n" % (
            len(data_v2), sha1_v2, sha256_v2)).encode()
        seen_urls = []

        def fake_fetch(u, _lim=0):
            seen_urls.append(("fetch", u))
            return good_zsync

        def fake_download(dl_url, dest, expected_len=None, on_line=None):
            seen_urls.append(("download", dl_url))
            return fake_dl(dl_url, dest, expected_len, on_line)

        row = appimage.update("zsyncfallback", url, fetch=fake_fetch, download=fake_download)
        t.eq(row["version"], "2.0", "HTTPS fallback without zsync updates to 2.0")
        t.eq(appimage.sha256_of(row["file"]), sha256_v2, "HTTPS fallback installed verified file")
        t.eq(seen_urls, [("fetch", url), ("download", "https://updates.example.invalid/ZsyncFallback-2.0.AppImage")],
             "HTTPS fallback resolved .zsync URL cleanly")

        # SSRF / redirect / header-split / negative-length regression tests
        for ssrf_url in ("https://127.0.0.1/a.zsync", "https://10.0.0.1/a.zsync",
                         "https://169.254.169.254/a.zsync", "https://[::1]/a.zsync",
                         "https://localhost/a.zsync"):
            try:
                appimage.update("zsyncfallback", ssrf_url)
                t.ok(False, "SSRF URL rejected: %s" % ssrf_url)
            except appimage.Problem as e:
                t.ok("non-public" in str(e), "SSRF URL rejected cleanly: %s" % ssrf_url, e)
            try:
                appimage._parse_zsync(b"zsync: 0.6.2\nURL: " + ssrf_url.encode() +
                                      b"\nSHA-1: " + b"a" * 40 + b"\n\n", url)
                t.ok(False, "SSRF .zsync target rejected: %s" % ssrf_url)
            except appimage.Problem as e:
                t.ok("non-public" in str(e), "SSRF .zsync target rejected cleanly: %s" % ssrf_url, e)

        import socket as _socket
        real_getaddrinfo = _socket.getaddrinfo
        _socket.getaddrinfo = lambda h, p, *a, **kw: [
            (_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))
        ]
        try:
            for fn in (lambda: appimage._fetch("https://rebind.example.invalid/a.zsync"),
                       lambda: appimage._download_https("https://rebind.example.invalid/a.AppImage",
                                                        os.path.join(W, "unused.tmp"))):
                try:
                    fn()
                    t.ok(False, "DNS resolving to link-local rejected")
                except appimage.Problem as e:
                    t.ok("non-public" in str(e), "DNS resolving to link-local rejected", e)
        finally:
            _socket.getaddrinfo = real_getaddrinfo

        # _NoHTTP / _NoFTP / _NoFile / _NoData replace default handlers without opening any socket
        import urllib.request as _ur
        sock_calls = []
        real_sock_cls = _socket.socket
        _socket.socket = lambda *a, **kw: (sock_calls.append(a), real_sock_cls(*a, **kw))[1]
        try:
            for bad_scheme in ("http://127.0.0.1:1/test", "ftp://example.invalid/a",
                               "file:///etc/passwd", "data:text/plain,hello"):
                try:
                    appimage._https_opener().open(_ur.Request(bad_scheme), timeout=1)
                    t.ok(False, "non-HTTPS blocked by opener: %s" % bad_scheme)
                except appimage.Problem:
                    t.ok(True, "non-HTTPS blocked by opener: %s" % bad_scheme)
            t.eq(sock_calls, [], "no socket opened when non-HTTPS scheme blocked")
        finally:
            _socket.socket = real_sock_cls

        # DNS-rebinding TOCTOU: single getaddrinfo resolution used directly to connect
        gai_seq = [
            [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
            [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
        ]
        gai_calls = []
        connect_addrs = []
        made_socks = []

        class _FakeSock:
            def __init__(self):
                self.peer = None
                self.closed = False
                made_socks.append(self)

            def settimeout(self, _t):
                pass

            def bind(self, _a):
                pass

            def connect(self, addr):
                connect_addrs.append(addr)
                self.peer = addr

            def getpeername(self):
                return self.peer

            def close(self):
                self.closed = True

        import ssl as _ssl
        real_create_ctx = _ssl.create_default_context

        class _FakeCtx:
            def wrap_socket(self, sock, server_hostname=None):
                raise _ssl.SSLError("sentinel-after-validated-connect")

        def rebind_gai(h, p, *a, **kw):
            idx = len(gai_calls)
            gai_calls.append((h, p))
            return gai_seq[min(idx, len(gai_seq) - 1)]

        _socket.getaddrinfo = rebind_gai
        _socket.socket = lambda *a, **kw: _FakeSock()
        _ssl.create_default_context = lambda *a, **kw: _FakeCtx()
        try:
            try:
                appimage._fetch("https://rebind.example.invalid/a.zsync")
                t.ok(False, "sentinel expected")
            except Exception as e:
                t.ok("sentinel-after-validated-connect" in str(e),
                     "connected through single validated resolution", e)
            t.eq(len(gai_calls), 1, "DNS resolved exactly once (no second lookup for rebind)")
            t.eq(connect_addrs, [("93.184.216.34", 443)],
                 "connected only to first validated public IP, never rebound 127.0.0.1")
            t.ok(made_socks and all(s.closed for s in made_socks),
                 "connected TCP socket is closed when TLS wrap_socket fails")
        finally:
            _socket.getaddrinfo = real_getaddrinfo
            _socket.socket = real_sock_cls
            _ssl.create_default_context = real_create_ctx

        # redirect handler rejects HTTP downgrade and private IPs, allows public HTTPS
        opener = appimage._https_opener()
        redir_handler = next(h for h in opener.handlers if isinstance(h, _ur.HTTPRedirectHandler))
        req = _ur.Request("https://updates.example.invalid/App.zsync")
        for bad_redir in ("http://updates.example.invalid/App.zsync",
                          "https://127.0.0.1/App.zsync",
                          "https://169.254.169.254/latest"):
            try:
                redir_handler.redirect_request(req, None, 302, "Found", {}, bad_redir)
                t.ok(False, "bad redirect rejected: %s" % bad_redir)
            except appimage.Problem:
                t.ok(True, "bad redirect rejected: %s" % bad_redir)

        _socket.getaddrinfo = lambda h, p, *a, **kw: [
            (_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ]
        try:
            rreq = redir_handler.redirect_request(req, None, 308, "Permanent Redirect", {},
                                                  "https://cdn.example.invalid/v2/App.zsync")
            t.eq(rreq.full_url, "https://cdn.example.invalid/v2/App.zsync", "public HTTPS redirect allowed")
        finally:
            _socket.getaddrinfo = real_getaddrinfo

        # redirected final URL used to resolve relative URL inside .zsync
        dl_seen = []
        rel_zsync = ("zsync: 0.6.2\nURL: ZsyncFallback-2.0.AppImage\nLength: %d\nSHA-1: %s\n\n" % (
            len(data_v2), sha1_v2)).encode()
        appimage.update("zsyncfallback", url,
                        fetch=lambda _u, _lim=0: (rel_zsync, "https://cdn.example.invalid/rel/App.zsync"),
                        download=lambda dl, dst, expected_len=None, on_line=None: (
                            dl_seen.append(dl), fake_dl(dl, dst, expected_len, on_line))[1])
        t.eq(dl_seen, ["https://cdn.example.invalid/rel/ZsyncFallback-2.0.AppImage"],
             "relative URL in .zsync resolved against post-redirect final URL")

        # earliest separator (\n\n before \r\n\r\n inside binary body)
        tricky = (b"zsync: 0.6.2\nURL: Good-2.0.AppImage\nSHA-1: " + b"a" * 40 +
                  b"\n\nBINARYDATA\r\n\r\nURL: http://evil.example.invalid/bad\n")
        parsed = appimage._parse_zsync(tricky, url)
        t.eq(parsed["url"], "https://updates.example.invalid/Good-2.0.AppImage",
             "earliest header separator wins over later \\r\\n\\r\\n in binary body")

        # negative Length rejected
        try:
            appimage._parse_zsync(b"zsync: 0.6.2\nURL: Good.AppImage\nLength: -1\nSHA-1: " + b"a" * 40 + b"\n\n", url)
            t.ok(False, "negative Length rejected")
        except appimage.Problem as e:
            t.ok("invalid length" in str(e), "negative Length rejected", e)
    finally:
        _socket_outer.getaddrinfo = real_gai_outer
        shutil.which = real_which
        appimage.remove("zsyncfallback")


def s_remove():
    row = appimage.installed()[0]
    appimage.remove("pixelpad")
    t.ok(not os.path.exists(row["file"]) and os.path.basename(row["file"]) in fixture.trashed(fx),
         "the AppImage went to the Recycle Bin")
    t.ok(not os.path.exists(row["desktop"]) and not os.path.exists(row["icon"]), "menu entry and icon deleted")
    t.eq(appimage.installed(), [], "manifest empty")
    try:
        appimage.remove("pixelpad")
        t.ok(False, "removing it twice: Problem")
    except appimage.Problem:
        t.ok(True, "removing it twice: Problem")
    rows = {"evil": {"name": "x", "file": "/etc/hostname", "desktop": "/etc/passwd", "icon": "/etc/group"}}
    appimage._save(rows)
    try:
        appimage.remove("evil")
    except appimage.Problem:
        pass
    t.ok(os.path.exists("/etc/passwd") and os.path.exists("/etc/group") and os.path.exists("/etc/hostname"),
         "files outside its folders are never deleted or trashed")
    t.eq(len([c for c in fx.calls("gio") if "/etc/hostname" in c["args"]]), 0, "not even offered to the Recycle Bin")
    t.eq(appimage.installed(), [], "the bad row is gone")


def s_opener():
    p = opener.path()
    t.ok(p.startswith(fx.home), "mimeapps.list in the throwaway HOME", p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write("[Added Associations]\ntext/plain=editor.desktop;\n\n[Default Applications]\n"
                "application/vnd.appimage=other-runner.desktop\ntext/plain=editor.desktop\n")
    before = opener.make_default()
    t.eq(before["application/vnd.appimage"], "other-runner.desktop", "the earlier choice is returned")
    t.ok(opener.is_default(), "App Installer opens every type now")
    text = open(p).read()
    t.ok("[Added Associations]\ntext/plain=editor.desktop;" in text and "text/plain=editor.desktop\n" in text,
         "other lines are left alone", text)
    t.eq(text.count("application/vnd.appimage="), 1, "one line per type")
    opener._set({"application/x-deb": "someone-else.desktop"})
    back = opener.restore(before)
    t.ok("application/x-deb" not in back, "a type the user changed since is left alone")
    now = opener.current()
    t.eq((now["application/vnd.appimage"], now["application/x-deb"], now["application/vnd.debian.binary-package"]),
         ("other-runner.desktop", "someone-else.desktop", None), "earlier values back, ours removed")
    os.unlink(p)
    opener.make_default()
    t.ok(opener.is_default() and "[Default Applications]" in open(p).read(), "works without a file too")
    os.unlink(p)


def s_cli():
    env = fx.env()
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--inspect", APP2, "--json"], capture_output=True,
                       text=True, env=env, timeout=60)
    d = json.loads(r.stdout)
    t.ok(r.returncode == 0 and d["kind"] == "appimage" and d["name"] == "Pixelpad" and d["icon"] is True,
         "--inspect of an AppImage", d)
    r = subprocess.run([sys.executable, os.path.join(REPO, "run.py"), "--appimages", "--json"], capture_output=True,
                       text=True, env=env, timeout=60)
    t.eq(json.loads(r.stdout), [], "--appimages")
    t.eq([n for n in os.listdir(tempfile.gettempdir()) if n.startswith("nfua-install-appimage-") and
          not n.startswith("nfua-install-appimage-test-") and
          os.stat(os.path.join(tempfile.gettempdir(), n)).st_uid == os.getuid() and
          os.path.getmtime(os.path.join(tempfile.gettempdir(), n)) > os.path.getmtime(APP1)], [],
         "--inspect leaves no temporary folder")


for name, fn in list(globals().items()):
    if name.startswith("s_"):
        t.section(fn, name)
t.ok(not os.path.exists(RAN), "no AppImage was ever run")
fixture.remove(W)
sys.exit(t.finish())
