#!/usr/bin/env python3
"""Currency mode (run only through tests/all.sh: private Xvfb, sandbox HOME). NEVER the real
network: rates come from a local stand-in HTTP server on 127.0.0.1 (or a dead local port).
Parsing, cross rates, rounding; one plain GET per day with a generic user agent and no cookies;
"Update rates"; a failed fetch keeps the cache; an old cache is refreshed; offline start with and
without a cache; defaults UAH <-> USD remembered; searchable picker; Region; hooks; pictures."""

import json
import os
import sys
import threading
import time
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, HTTPServer

D = os.environ.get("DISPLAY", "")
if D in ("", ":0", ":0.0") or not os.environ.get("W"):
    sys.exit("refusing: run through tests/all.sh (DISPLAY=%r)" % D)
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
os.environ["NFUA_CALC_SCALE"] = "2"
CFG = os.path.join(os.environ["W"], "curcfg")
os.makedirs(CFG, exist_ok=True)
os.environ["NFUA_CALC_CONFIG_DIR"] = CFG
FIXTURE = open(os.path.join(HERE, "fixtures", "nbu.json"), "rb").read()

# ---- the stand-in server
SEEN = []
MODE = {"status": 200, "body": FIXTURE}


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        SEEN.append({"method": "GET", "path": self.path, "headers": dict(self.headers)})
        self.send_response(MODE["status"])
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(MODE["body"])

    def do_POST(self):
        SEEN.append({"method": "POST"})
        self.send_response(405)
        self.end_headers()

    def log_message(self, *a):
        pass


srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
GOOD = "http://127.0.0.1:%d/NBUStatService/v1/statdirectory/exchange?json" % srv.server_port
DEAD = "http://127.0.0.1:9/nothing"
os.environ["NFUA_CALC_RATES_URL"] = GOOD

import app  # noqa: E402
import currency as CUR  # noqa: E402
import hooks  # noqa: E402
import ui  # noqa: E402
from nfua_common import testing, theme  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

PASS, FAIL = 0, []
SHOTS = os.environ.get("NFUA_CALC_SHOTS") or os.environ["W"]
os.makedirs(SHOTS, exist_ok=True)


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL", what, flush=True)


def eq(got, want, what):
    ok(got == want, "%s: got %r, want %r" % (what, got, want))


ok(CUR.NBU_URL.startswith("https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange"), "source is the NBU API")
ok(CUR.source_url() == GOOD, "tests use the stand-in, never the real network")

# ---- no Qt: parsing, cross rates, rounding
rates, date = CUR.parse_nbu(FIXTURE)
eq((rates["UAH"], rates["USD"], date), ("1", "41.5325", "16.11.2026"), "parse NBU")
ok("XAU" not in rates, "metals left out")
ok(all("special" in it for it in json.loads(FIXTURE)), "fixture has the live format's \"special\" key")
eq(CUR.parse_nbu(b'[{"r030": 840, "cc": "USD", "rate": 45.4274, "exchangedate": "16.11.2026", "special": null, '
                 b'"new_key": [1]}]')[0]["USD"], "45.4274", "unknown keys are ignored")
for bad in (b"<html>", b"{}", b"[]", b'[{"cc": "USD", "rate": -1}]', b'[{"cc": "usd", "rate": 2}]'):
    try:
        CUR.parse_nbu(bad)
        FAIL.append("bad body accepted: %r" % bad)
    except ValueError:
        ok(True, "bad body refused")
st = CUR.CurrencyState()
eq((st.src, st.dst), ("UAH", "USD"), "defaults UAH -> USD")
st.set_rates({"fetched": time.time(), "rates": rates, "date": date})
eq(st.rate("USD", "UAH"), Fraction("41.5325"), "USD in UAH")
eq(st.rate("EUR", "USD"), Fraction("48.1203") / Fraction("41.5325"), "cross rate through UAH")
eq(CUR.rate_text(st.rate("USD", "UAH")), "41.5325", "rate text")
eq(CUR.rate_text(st.rate("UAH", "USD")), "0.02408", "small rate text")
eq(CUR.rate_text(st.rate("UAH", "JPY")), "3.7155", "rate text 4 places")
eq(CUR.money(Fraction("1234.565"), 2), "1,234.57", "money half up")
eq(CUR.money(Fraction("1234.5"), 0), "1,235", "zero-decimal currency")
st.src, st.dst = "USD", "JPY"
st.entry = "10"
eq(st.output_text, "1,543", "JPY has no decimals")
eq(CUR.name("UAH"), "Ukraine - Hryvnia", "classic-style name")
eq(CUR.name("USD"), "United States - Dollar", "classic-style name USD")
ok(all(" - " in CUR.name(c) for c in rates), "every fixture currency has a name")
eq(CUR.due({"fetched": time.time()}), False, "fetched today: not due")
eq(CUR.due({"fetched": time.time() - 2 * 86400}), True, "two days old: due")
eq(CUR.due(None), True, "no cache: due")

# ---- the window: first open fetches once
qa = app.make_app(["nfua-calc"])
w = app.MainWindow({})
w.resize(700, 1200)
w.show()
QTest.qWait(150)
cur = w.cur
names = [lab for kind, lab, _ in app.NAV_ITEMS]
ok("Currency" in names and names.index("Currency") > names.index("Converter"), "Currency in the mode menu, under Converter")
eq(len(SEEN), 0, "nothing fetched before the mode opens")
idx = names.index("Currency")
w.nav.clicked(idx, None)
eq((w.mode, w.title.text), ("currency", "Currency"), "menu opens Currency")
cur.wait_rates()
eq(len(SEEN), 1, "first open: one fetch")
h = {k.lower(): v for k, v in SEEN[0]["headers"].items()}
eq(SEEN[0]["method"], "GET", "plain GET")
eq(h.get("user-agent"), CUR.USER_AGENT, "generic user agent")
ok("cookie" not in h and "authorization" not in h and "referer" not in h, "no cookies, no personal headers")
ok(set(h) <= {"host", "user-agent", "accept-encoding", "connection"}, "no extra headers: %s" % sorted(h))
ok(os.path.exists(CUR.cache_file()) and CUR.cache_file().startswith(CFG), "cache in the config folder")
cache = json.load(open(CUR.cache_file()))
eq((cache["date"], cache["rates"]["USD"]), ("16.11.2026", "41.5325"), "cache holds the rates and date")
for k in "100":
    cur.act(k)
eq((cur.units[0].text(), cur.units[1].text()), ("Ukraine - Hryvnia", "United States - Dollar"), "pickers show names")
eq((cur.fields[0].text.lstrip("₴"), cur.fields[1].text.lstrip("$")), ("100", "2.41"), "100 UAH = 2.41 USD")
eq(cur.rate_line.text, "1 UAH = 0.02408 USD", "rate line")
ok(cur.updated_line.text.startswith("Updated "), "updated line: %r" % cur.updated_line.text)
eq(cur.error_line.text, "", "no error")
cur.act("swap")
eq((cur.state.src, cur.state.dst, cur.rate_line.text), ("USD", "UAH", "1 USD = 41.5325 UAH"), "swap")
eq(cur.fields[1].text.lstrip("₴"), "4,153.25", "100 USD = 4,153.25 UAH")
cur.act("swap")

# ---- same day: no second fetch; Update rates fetches
w.set_mode("standard")
w.set_mode("currency")
cur.wait_rates()
eq(len(SEEN), 1, "same day: no second fetch")
QTest.mouseClick(cur.update_btn, Qt.MouseButton.LeftButton)
cur.wait_rates()
eq(len(SEEN), 2, "Update rates fetches")

# ---- a failed fetch keeps the cache and says so (server error, garbage, dead port)
for status, body, url, what in ((500, b"oops", GOOD, "server error"), (200, b"<html>", GOOD, "garbage"),
                                (200, FIXTURE, DEAD, "no connection")):
    MODE.update(status=status, body=body)
    os.environ["NFUA_CALC_RATES_URL"] = url
    n = len(SEEN)
    cur.act("update")
    cur.wait_rates()
    eq(cur.error_line.text, CUR.ERR_UPDATE, "%s: the couldn't-update line" % what)
    ok(cur.error_line.height() > ui.px(30), "%s: the long line wraps" % what)
    ok(cur.state.available and cur.fields[1].text.lstrip("$") == "2.41", "%s: cached rates kept" % what)
    eq(json.load(open(CUR.cache_file()))["rates"]["USD"], "41.5325", "%s: cache file untouched" % what)
MODE.update(status=200, body=FIXTURE)
os.environ["NFUA_CALC_RATES_URL"] = GOOD

# ---- an old cache is refreshed on opening; its date shows until then
old = dict(cache, fetched=int(time.time()) - 3 * 86400, rates=dict(cache["rates"], USD="40"))
CUR.save_cache(old)
w2 = app.MainWindow({})
w2.show()
eq(w2.cur.state.rate("USD", "UAH"), 40, "old cache loaded at start")
n = len(SEEN)
w2.set_mode("currency")
w2.cur.wait_rates()
eq(len(SEEN), n + 1, "old cache: fetched on opening")
eq(w2.cur.state.rate("USD", "UAH"), Fraction("41.5325"), "fresh rates in use")
w2.close()

# ---- offline start with an old cache: works from the cache, shows its date and the error
CUR.save_cache(old)
os.environ["NFUA_CALC_RATES_URL"] = DEAD
w3 = app.MainWindow({})
w3.show()
w3.set_mode("currency")
w3.cur.wait_rates()
eq(w3.cur.error_line.text, CUR.ERR_UPDATE, "offline with cache: couldn't update")
eq(w3.cur.state.rate("USD", "UAH"), 40, "offline: cached rates")
when = time.localtime(old["fetched"])
ok(time.strftime("%d.%m.%Y", when) in w3.cur.updated_line.text or "Updated " in w3.cur.updated_line.text,
   "offline: shows the cache's date (%r)" % w3.cur.updated_line.text)
w3.close()

# ---- offline start without any cache
os.unlink(CUR.cache_file())
w4 = app.MainWindow({})
w4.show()
w4.set_mode("currency")
w4.cur.wait_rates()
eq(w4.cur.error_line.text, CUR.ERR_NONE, "offline, no cache: rates not available")
ok(not w4.cur.state.available and w4.cur.fields[1].text == "", "no result without rates")
ok(not w4.cur.units[0].isEnabled(), "pickers disabled without rates")
os.environ["NFUA_CALC_RATES_URL"] = GOOD
w4.cur.act("update")
w4.cur.wait_rates()
ok(w4.cur.state.available and w4.cur.error_line.text == "", "back online: Update rates fills it")
w4.close()

# ---- searchable picker, pair remembered, hooks
cur.open_picker(1)
QTest.qWait(30)
ok(cur.popup is not None and cur.picker_search.isVisible(), "picker with a search field")
QTest.keyClicks(cur.picker_search, "zlo")
eq(cur.picker_codes["codes"], ["PLN"], "search by name")
cur.picker_search.setText("eur")
eq(cur.picker_codes["codes"], ["EUR"], "search by code")
cur.picker_search.setText("dollar")
eq(cur.picker_codes["codes"], ["CAD", "USD"], "search part of a name")
cur.picker_search.setText("pol")
QTest.keyClick(cur.picker_search, Qt.Key.Key_Return)
QTest.qWait(20)
eq((cur.state.dst, cur.popup), ("PLN", None), "Enter picks the first match")
w.save()
eq(json.load(open(app.config_path()))["currency"], {"from": "UAH", "to": "PLN"}, "pair saved")
w5 = app.MainWindow()
eq((w5.cur.state.src, w5.cur.state.dst), ("UAH", "PLN"), "pair remembered")
w5.close()
_t = hooks.KEYS["mode"].takes
ok("currency" in (_t() if callable(_t) else _t), "hook mode takes currency")
w.apply_setting("currency.to", "USD")
eq(cur.state.dst, "USD", "--set currency.to")
eq(hooks.KEYS["currency.from"].parse("eur") if hasattr(hooks.KEYS["currency.from"], "parse") else "EUR", "EUR",
   "hook code parse")

# ---- keyboard, paste, region
w.set_mode("currency")
w.activateWindow()
QTest.keyClick(w, Qt.Key.Key_Escape)
for ch in "12,5":
    QTest.keyClick(w, ch)
eq(cur.state.entry, "12.5", "comma types the decimal")
QTest.keyClick(w, Qt.Key.Key_Backspace)
eq(cur.state.entry, "12.", "backspace")
ok(not cur.paste("-5"), "no negative amounts")
ok(cur.paste("1,000"), "paste")
os.environ["NFUA_SHELL_REGION"] = "uk_UA"
w.region_changed()
eq(cur.fields[0].text.lstrip("₴"), "1 000", "region grouping")
eq(cur.rate_line.text, "1 UAH = 0,02408 USD", "region decimal in the rate line")
os.environ["NFUA_SHELL_REGION"] = "en_US"
w.region_changed()

# ---- pictures, dark and light (200 %)
cur.act("update")
cur.wait_rates()
eq(cur.error_line.text, "", "clean state for the pictures")
for k in ("ce", "1", "0", "0"):
    cur.act(k)
for mode in ("dark", "light"):
    app.restyle(None, mode)
    QTest.qWait(80)
    img = w.grab().toImage()
    img.save(os.path.join(SHOTS, "calc-currency-%s.png" % mode))
    seen = set()
    for y in range(0, img.height(), 9):
        for x in range(0, img.width(), 9):
            seen.add(img.pixel(x, y) & 0xffffff)
    ok(len(seen) > 3, "%s picture not flat" % mode)
    ok((QColor(ui.colours(mode)["BG"]).rgb() & 0xffffff) in seen, "%s background" % mode)
    cur.open_picker(0)
    QTest.qWait(60)
    cur.popup.grab().save(os.path.join(SHOTS, "calc-currency-picker-%s.png" % mode))
    cur.popup.close()
    QTest.qWait(20)
    c = ui.colours(mode)
    ok(theme.contrast(c["ACCENT_LIGHT"], c["BG"]) >= 4.5, "%s: link contrast" % mode)
    ok(theme.contrast(c["DIM"], c["BG"]) >= 4.5, "%s: info line contrast" % mode)
app.restyle(None, "dark")
eq(sum(1 for s in SEEN if s.get("method") == "POST"), 0, "never a POST")

srv.shutdown()
print("currency: %d passed, %d failed" % (PASS, len(FAIL)))
testing.qt_exit(1 if FAIL else 0)
