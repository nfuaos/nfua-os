"""Runtime 48x48 icon resolution, cache, procedural QPainter NFUA category glyph fallback,
and enriched catalog metadata tests (M-91). Pure offline using temp dirs and fake fixtures.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)

from nfua_common.testing import offscreen  # noqa: E402
offscreen.setup(app="nfua-install")
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common.testing.check import Checks  # noqa: E402

import fixture  # noqa: E402
from nfua_install import appicons, catalog  # noqa: E402
from nfua_install.ui import app as ui  # noqa: E402

t = Checks("appicons")
W = tempfile.mkdtemp(prefix="nfua-install-icons-")
fx = fixture.build(W)
fx.apply_env()
qapp = ui.build()

try:
    # 1. Local .desktop + hicolor theme resolution -> cached in ~/.cache/nfua/install/icons/
    desk_dir = os.path.join(W, "desktops")
    theme_dir = os.path.join(W, "hicolor")
    os.makedirs(desk_dir, exist_ok=True)
    os.makedirs(os.path.join(theme_dir, "48x48", "apps"), exist_ok=True)
    with open(os.path.join(desk_dir, "mytool.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=My Tool\nIcon=my-custom-glyph\n")
    icon_src = os.path.join(theme_dir, "48x48", "apps", "my-custom-glyph.png")
    with open(icon_src, "wb") as f:
        f.write(fixture.make_png(48, (0x10, 0x90, 0xe0)))

    resolved = appicons.resolve_path(
        pkg_name="mytool",
        desktop_dirs=[desk_dir],
        theme_dirs=[theme_dir],
        sw_dirs=[],
        flatpak_dirs=[],
    )
    t.ok(resolved and os.path.isfile(resolved) and resolved.startswith(appicons.cache_dir()),
         "local .desktop + hicolor icon cached under ~/.cache/nfua/install/icons", resolved)
    os.unlink(icon_src)
    cached_hit = appicons.resolve_path(pkg_name="mytool", desktop_dirs=[], theme_dirs=[], sw_dirs=[], flatpak_dirs=[])
    t.eq(cached_hit, resolved, "cache hit returned even after source removed")

    # 2. Ubuntu swcatalog & Flatpak AppStream icon cache resolution
    sw_dir = os.path.join(W, "swcatalog")
    os.makedirs(os.path.join(sw_dir, "ubuntu-main", "48x48"), exist_ok=True)
    with open(os.path.join(sw_dir, "ubuntu-main", "48x48", "gimp_gimp.png"), "wb") as f:
        f.write(fixture.make_png(64, (0xcc, 0x66, 0x22)))
    sw_hit = appicons.resolve_path(pkg_name="gimp", desktop_dirs=[], theme_dirs=[], sw_dirs=[sw_dir], flatpak_dirs=[])
    t.ok(sw_hit and os.path.isfile(sw_hit) and sw_hit.startswith(appicons.cache_dir()),
         "swcatalog icon resolved and normalized to 48x48 cache", sw_hit)
    pm_sw = appicons.pixmap(pkg_name="gimp", desktop_dirs=[], theme_dirs=[], sw_dirs=[sw_dir], flatpak_dirs=[])
    t.eq((pm_sw.width(), pm_sw.height()), (48, 48), "cached swcatalog pixmap is 48x48")

    fp_dir = os.path.join(W, "flatpak-as")
    os.makedirs(os.path.join(fp_dir, "flathub", "x86_64", "active", "icons", "64x64"), exist_ok=True)
    with open(os.path.join(fp_dir, "flathub", "x86_64", "active", "icons", "64x64", "org.example.App.png"), "wb") as f:
        f.write(fixture.make_png(64, (0x22, 0xaa, 0x55)))
    fp_hit = appicons.resolve_path(app_id="org.example.App", desktop_dirs=[], theme_dirs=[], sw_dirs=[], flatpak_dirs=[fp_dir])
    t.ok(fp_hit and os.path.isfile(fp_hit), "Flatpak AppStream cache icon resolved", fp_hit)

    # 3. Procedural QPainter NFUA category glyph fallback for CLI tools / offline apps
    for cat in ("games", "video", "graphics", "internet", "office", "tools"):
        for dark in (True, False):
            pm = appicons.pixmap(pkg_name="cli-tool-" + cat, category=cat, dark=dark,
                                 desktop_dirs=[], theme_dirs=[], sw_dirs=[], flatpak_dirs=[], use_cache=False)
            t.ok(not pm.isNull() and pm.width() == 48 and pm.height() == 48,
                 "procedural fallback 48x48 glyph for %s (dark=%s)" % (cat, dark))

    # 4. Real catalog/featured.json metadata enrichment (human titles, 2-line descriptions, Archive source)
    raw = catalog.raw(catalog.FILE)
    t.ok(raw.get("meta") and raw["meta"]["steam-installer"]["title"] == "Steam",
         "featured.json has human-readable Steam title")
    t.ok(raw["meta"]["obs-studio"]["title"] == "OBS Studio" and raw["meta"]["gimp"]["title"] == "GIMP",
         "featured.json has OBS Studio and GIMP metadata")

    # 4b. Queue #9 & #11 Flathub icon ID mapping + AppStream cache resolution
    t.eq(appicons.flathub_id_for(pkg_name="sunshine"), "dev.lizardbyte.app.Sunshine",
         "sunshine maps to dev.lizardbyte.app.Sunshine")
    t.eq(appicons.flathub_id_for(pkg_name="moonlight"), "com.moonlight_stream.Moonlight",
         "moonlight maps to com.moonlight_stream.Moonlight")
    t.eq(appicons.flathub_id_for(pkg_name="ungoogled-chromium"), "io.github.ungoogled_software.ungoogled_chromium",
         "ungoogled-chromium maps to io.github.ungoogled_software.ungoogled_chromium")
    for appid in ("dev.lizardbyte.app.Sunshine", "com.moonlight_stream.Moonlight",
                  "io.github.ungoogled_software.ungoogled_chromium"):
        with open(os.path.join(fp_dir, "flathub", "x86_64", "active", "icons", "64x64", appid + ".png"), "wb") as f:
            f.write(fixture.make_png(64, (0x44, 0x77, 0xbb)))
        hit_fp = appicons.resolve_path(app_id=appid, desktop_dirs=[], theme_dirs=[], sw_dirs=[], flatpak_dirs=[fp_dir])
        t.ok(hit_fp and os.path.isfile(hit_fp), "Flatpak AppStream icon resolved for %s" % appid, hit_fp)

    # 5. Fixture catalog.load() merges AppStream/Programs titles cleanly
    cats = catalog.load(with_details=True)
    vid = next(c for c in cats if c["id"] == "video")
    st_app = next(a for a in vid["apps"] if a["name"] == "streamstudio")
    t.eq((st_app["title"], st_app["source"]), ("Stream Studio", "Archive"), "catalog.load enriches title & source")

    # 6. Safety gate: NEVER run network fetches in tests, offscreen, offline, or automation sessions
    from nfua_common import automation
    marker_var = automation.prefixes()[0] + "UNIT_TEST"
    clean_env = {"PATH": os.environ.get("PATH", "/usr/bin"), "HOME": W}
    t.ok(appicons.online_fetch_allowed(clean_env), "clean interactive env allows online fetch")
    for label, extra in (
        ("NFUA_HARNESS", {"NFUA_HARNESS": "1"}),
        ("TEST_HARNESS", {"TEST_HARNESS": "1"}),
        ("PYTEST_CURRENT_TEST", {"PYTEST_CURRENT_TEST": "x::y"}),
        ("NFUA_SHELL_INSIDE_TEST", {"NFUA_SHELL_INSIDE_TEST": "1"}),
        ("offscreen", {"QT_QPA_PLATFORM": "offscreen"}),
        ("offline", {"NFUA_INSTALL_OFFLINE": "1"}),
        ("automation", {marker_var: "1"}),
    ):
        env = dict(clean_env, **extra)
        t.ok(not appicons.online_fetch_allowed(env), "safety gate blocks online fetch under %s" % label)

    net_calls = []

    def fail_if_called(*_a, **_kw):
        net_calls.append(True)
        raise AssertionError("network opener called despite safety gate!")

    t.eq(appicons.fetch_flathub_icon("org.videolan.VLC", opener_factory=fail_if_called, check_gate=True),
         None, "fetch_flathub_icon refuses to touch network inside test harness")
    t.eq(net_calls, [], "zero network calls made under safety gate")

    # 7. Mocked HTTP allowlist, redirect rejection, >256 KiB rejection, non-PNG magic-byte rejection, cache hit
    import email.message
    import io
    import json
    import urllib.error
    import urllib.request
    import urllib.response

    valid_png = fixture.make_png(64, (0x33, 0x88, 0xcc))

    def make_resp(url, status, body, headers=None):
        msg = email.message.Message()
        for k, v in (headers or {}).items():
            msg[k] = str(v)
        r = urllib.response.addinfourl(io.BytesIO(body), msg, url, code=status)
        r.msg = "OK"
        return r

    def make_opener_factory(routes):
        def factory(allowed_prefix, expected_host):
            class _FakeHTTPS(urllib.request.HTTPSHandler):
                def https_open(self, req):
                    u = req.full_url
                    item = routes.get(u)
                    if item is None:
                        raise urllib.error.HTTPError(u, 404, "Not Found", email.message.Message(), io.BytesIO(b""))
                    status, body, hdrs = item
                    if status in (301, 302, 303, 307, 308):
                        msg = email.message.Message()
                        for k, v in (hdrs or {}).items():
                            msg[k] = str(v)
                        return self.parent.error("https", req, io.BytesIO(b""), status, "Found", msg)
                    return make_resp(u, status, body, hdrs)
            return urllib.request.build_opener(
                _FakeHTTPS(),
                appicons._StrictPrefixRedirectHandler(allowed_prefix, expected_host),
            )
        return factory

    # 7a. Happy path: API -> https://dl.flathub.org/... PNG -> atomic cache + resolve_path + AppCard refresh
    appicons.clear_negative_cache()
    routes_ok = {
        "https://flathub.org/api/v2/appstream/com.valvesoftware.Steam": (
            200,
            json.dumps({"icon": "https://dl.flathub.org/repo/appstream/x86_64/icons/128x128/com.valvesoftware.Steam.png"}).encode(),
            {"Content-Type": "application/json"},
        ),
        "https://dl.flathub.org/repo/appstream/x86_64/icons/128x128/com.valvesoftware.Steam.png": (
            200,
            valid_png,
            {"Content-Type": "image/png", "Content-Length": str(len(valid_png))},
        ),
    }
    got = appicons.fetch_flathub_icon(
        "com.valvesoftware.Steam",
        opener_factory=make_opener_factory(routes_ok),
        check_gate=False,
    )
    want_cache = os.path.join(appicons.cache_dir(), "com.valvesoftware.Steam.png")
    t.eq(got, want_cache, "Flathub icon fetched and cached atomically as <safe_id>.png")
    t.ok(os.path.isfile(want_cache), "cached PNG exists on disk")
    hit = appicons.resolve_path(pkg_name="steam-installer", desktop_dirs=[], theme_dirs=[], sw_dirs=[], flatpak_dirs=[])
    t.eq(hit, want_cache, "Archive package steam-installer resolves cached Flathub icon")

    # AppCard updates icon on _on_icon_ready signal
    card = ui.AppCard("steam-installer", "Steam", "steam-installer", "Game store", "Archive",
                      {"pkg": "steam-installer", "flathub_id": "com.valvesoftware.Steam", "category": "games"})
    pm_card = card.icon_lbl.pixmap()
    t.ok(pm_card is not None and not pm_card.isNull() and pm_card.width() >= 48, "AppCard loads fetched Flathub icon")

    # 7b. Off-allowlist redirect rejection on API and CDN + negative cache
    appicons.clear_negative_cache()
    routes_bad_redir_api = {
        "https://flathub.org/api/v2/appstream/org.videolan.VLC": (
            302, b"", {"Location": "https://evil.example/vlc.json"},
        ),
    }
    t.eq(appicons.fetch_flathub_icon("org.videolan.VLC", opener_factory=make_opener_factory(routes_bad_redir_api),
                                     check_gate=False),
         None, "API redirect off https://flathub.org/ is rejected")
    t.ok(appicons.is_negative_cached("org.videolan.VLC"), "failed ID recorded in negative cache")

    appicons.clear_negative_cache()
    routes_bad_redir_cdn = {
        "https://flathub.org/api/v2/appstream/org.videolan.VLC": (
            200,
            json.dumps({"icon": "https://dl.flathub.org/icons/vlc.png"}).encode(),
            {},
        ),
        "https://dl.flathub.org/icons/vlc.png": (
            302, b"", {"Location": "https://cdn.other.example/vlc.png"},
        ),
    }
    t.eq(appicons.fetch_flathub_icon("org.videolan.VLC", opener_factory=make_opener_factory(routes_bad_redir_cdn),
                                     check_gate=False),
         None, "CDN redirect off https://dl.flathub.org/ is rejected")

    # 7c. Non-dl.flathub.org icon URL in API JSON rejected
    appicons.clear_negative_cache()
    routes_bad_json_url = {
        "https://flathub.org/api/v2/appstream/org.gimp.GIMP": (
            200,
            json.dumps({"icon": "https://flathub.org/other/gimp.png"}).encode(),
            {},
        ),
    }
    t.eq(appicons.fetch_flathub_icon("org.gimp.GIMP", opener_factory=make_opener_factory(routes_bad_json_url),
                                     check_gate=False),
         None, "API icon URL not starting with https://dl.flathub.org/ is rejected")

    # 7d. >256 KiB rejection (both streaming & Content-Length)
    appicons.clear_negative_cache()
    oversized = valid_png + b"\x00" * (262145 - len(valid_png))
    routes_big = {
        "https://flathub.org/api/v2/appstream/org.kde.krita": (
            200,
            json.dumps({"icon": "https://dl.flathub.org/icons/krita.png"}).encode(),
            {},
        ),
        "https://dl.flathub.org/icons/krita.png": (200, oversized, {}),
    }
    t.eq(appicons.fetch_flathub_icon("org.kde.krita", opener_factory=make_opener_factory(routes_big),
                                     check_gate=False),
         None, "icon exceeding 256 KiB cap is rejected")

    # 7e. Non-PNG magic-byte rejection + corrupt PNG rejection
    appicons.clear_negative_cache()
    routes_svg = {
        "https://flathub.org/api/v2/appstream/org.blender.Blender": (
            200,
            json.dumps({"icon": "https://dl.flathub.org/icons/blender.png"}).encode(),
            {},
        ),
        "https://dl.flathub.org/icons/blender.png": (200, b"<svg>not png</svg>", {}),
    }
    t.eq(appicons.fetch_flathub_icon("org.blender.Blender", opener_factory=make_opener_factory(routes_svg),
                                     check_gate=False),
         None, "non-PNG magic bytes rejected")

    appicons.clear_negative_cache()
    routes_corrupt = {
        "https://flathub.org/api/v2/appstream/org.blender.Blender": (
            200,
            json.dumps({"icon": "https://dl.flathub.org/icons/blender.png"}).encode(),
            {},
        ),
        "https://dl.flathub.org/icons/blender.png": (200, b"\x89PNG\r\n\x1a\nCORRUPT", {}),
    }
    t.eq(appicons.fetch_flathub_icon("org.blender.Blender", opener_factory=make_opener_factory(routes_corrupt),
                                     check_gate=False),
         None, "corrupt PNG bytes rejected by QImageReader")

    # 7f. Negative cache prevents retry loops without hitting opener
    t.eq(appicons.fetch_flathub_icon("org.blender.Blender", opener_factory=fail_if_called, check_gate=False),
         None, "negative cache skips subsequent fetch attempts")
    appicons.clear_negative_cache()

    # 8. R37 P1-2: Flatpak active symlink creation/retargeting invalidates cache after initial miss
    fp_dyn = os.path.join(W, "flatpak-dyn")
    arch_dir = os.path.join(fp_dyn, "flathub", "x86_64")
    os.makedirs(arch_dir, exist_ok=True)
    t.eq(appicons.resolve_path(app_id="org.example.LateApp", desktop_dirs=[], theme_dirs=[],
                               sw_dirs=[], flatpak_dirs=[fp_dyn], use_cache=False),
         None, "R37 P1-2: initial miss before Flatpak active symlink exists")
    rev1_icons = os.path.join(arch_dir, "rev1", "icons", "64x64")
    os.makedirs(rev1_icons, exist_ok=True)
    late_png = os.path.join(rev1_icons, "org.example.LateApp.png")
    with open(late_png, "wb") as f:
        f.write(fixture.make_png(64, (0x12, 0x34, 0x56)))
    os.symlink(os.path.join(arch_dir, "rev1"), os.path.join(arch_dir, "active"))
    got_late = appicons.resolve_path(app_id="org.example.LateApp", desktop_dirs=[], theme_dirs=[],
                                     sw_dirs=[], flatpak_dirs=[fp_dyn], use_cache=False)
    t.ok(got_late and os.path.realpath(got_late) == os.path.realpath(late_png),
         "R37 P1-2: newly created Flatpak active symlink immediately resolves icon", got_late)

    # 8b. R37 P1-2: Source mtime update and explicit appstream_icon refresh disk cache (never stale)
    import time as _time
    from PyQt6.QtGui import QImage as _QImage
    fresh_dir = os.path.join(W, "fresh-hicolor")
    fresh_apps = os.path.join(fresh_dir, "48x48", "apps")
    os.makedirs(fresh_apps, exist_ok=True)
    fresh_src = os.path.join(fresh_apps, "freshpkg.png")
    with open(fresh_src, "wb") as f:
        f.write(fixture.make_png(48, (0xee, 0x10, 0x10)))
    c1 = appicons.resolve_path(pkg_name="freshpkg", desktop_dirs=[], theme_dirs=[fresh_dir],
                               sw_dirs=[], flatpak_dirs=[], use_cache=True)
    img1 = _QImage(c1)
    t.ok(c1 and img1.pixelColor(24, 24).red() > 200 and img1.pixelColor(24, 24).green() < 40,
         "R37 P1-2: initial cached icon reflects red source")
    with open(fresh_src, "wb") as f:
        f.write(fixture.make_png(48, (0x10, 0xee, 0x10)))
    future_t = _time.time() + 10
    os.utime(fresh_src, (future_t, future_t))
    c2 = appicons.resolve_path(pkg_name="freshpkg", desktop_dirs=[], theme_dirs=[fresh_dir],
                               sw_dirs=[], flatpak_dirs=[], use_cache=True)
    img2 = _QImage(c2)
    t.ok(c2 and img2.pixelColor(24, 24).green() > 200 and img2.pixelColor(24, 24).red() < 40,
         "R37 P1-2: newer source mtime refreshes cached icon to green")
    as_png = os.path.join(W, "freshpkg_as.png")
    with open(as_png, "wb") as f:
        f.write(fixture.make_png(48, (0x10, 0x10, 0xee)))
    future_t2 = future_t + 10
    os.utime(as_png, (future_t2, future_t2))
    c3 = appicons.resolve_path(pkg_name="freshpkg", appstream_icon=as_png, use_cache=True)
    img3 = _QImage(c3)
    t.ok(c3 and img3.pixelColor(24, 24).blue() > 200 and img3.pixelColor(24, 24).green() < 40,
         "R37 P1-2: explicit newer appstream_icon refreshes cached icon to blue (not short-circuited)")
finally:
    fixture.remove(W)

from nfua_common import testing  # noqa: E402
testing.qt_exit(t, threads=[])
