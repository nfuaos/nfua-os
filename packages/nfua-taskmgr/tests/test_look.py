#!/usr/bin/env python3
"""Looks: number format, access-key underlines, the search box, the menus, the network rows.
Saves pictures of the menus (both modes), the search box and the network row into shots/."""
import json
import os
import re
import subprocess
import sys
import time

from harness import APPS_DIR, BIN, ROOT, Session, check, summary, wait_for

SHOTS = os.path.join(ROOT, "shots")
TABS = ["processes", "performance", "history", "startup", "users", "details", "services"]
MENUS = ["File", "Options", "Options/Font", "Options/Text size", "Options/Network units", "Options/Set default tab", "Options/Theme",
         "View", "View/Update speed", "View/Graph time span", "tray"]
# a decimal comma ("4,00", "0,1"), or a space of any kind between digit groups ("1 053")
DECIMAL_COMMA = re.compile(r"\d,\d{1,2}(?!\d)|\d,\d{4,}")
# a plain figure with a unit: one of the app's own numbers (not a name, path or date)
OURS = re.compile(r"^(S: |R: )?\d[\d.,\u00a0\u202f ]*\s?(%|GHz|GB|MB|KB|K|B|W|MB/s|KB/s|Kbps|Mbps|Gbps)$")
SPACE_GROUP = re.compile(r"\d[    ]\d{3}(?!\d)")


def xdo(s, *args):
    """Mouse and window calls only (never keys: those go through nfua_common.testing.keys)."""
    assert args[0] in ("mousemove", "windowactivate", "windowfocus", "search")
    env = dict(s.env, XDOTOOL_REAL_INPUT="1")        # the private screen of this test, never :0
    assert env["DISPLAY"] != ":0"
    return subprocess.run(["xdotool"] + list(args), env=env, capture_output=True, text=True, timeout=10).stdout


def text_left(path, rows):
    """Leftmost text pixel of every row of a menu picture (right of the mark column)."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    out = []
    for r in rows:
        if r["sep"]:
            continue
        x0, y0, w, h = r["rect"]
        bg = im.getpixel((x0 + w // 2, y0 + 1))
        left = None
        for x in range(x0 + 44, x0 + w - 50):
            if any(sum(abs(a - b) for a, b in zip(im.getpixel((x, y)), bg)) > 90 for y in range(y0 + 6, y0 + h - 6, 2)):
                left = x
                break
        out.append(left)
    return out


def mark_columns(path, rows):
    """Horizontal centre of the mark (check / dot) of every marked row."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    out = []
    for r in rows:
        if r["sep"]:
            continue
        x0, y0, w, h = r["rect"]
        bg = im.getpixel((x0 + w // 2, y0 + 1))
        xs = [x for x in range(x0, x0 + 44)
              if any(sum(abs(a - b) for a, b in zip(im.getpixel((x, y)), bg)) > 90 for y in range(y0 + 6, y0 + h - 6))]
        if xs:
            out.append((min(xs) + max(xs)) / 2)
    return out


def main():
    os.makedirs(SHOTS, exist_ok=True)
    # A Ukrainian session: decimal comma and a space between digit groups, unless the app formats itself.
    s = Session(extra_env={"LC_ALL": "uk_UA.UTF-8", "LC_NUMERIC": "uk_UA.UTF-8", "LANG": "uk_UA.UTF-8", "NFUA_SHELL_REGION": ""})
    try:
        s.start()
        s.client("--show")
        wait_for(lambda: s.dump().get("visible"), 5)
        s.dummies(3, busy=True)
        time.sleep(2.5)

        # ---------------------------------------------------------------- numbers and dates: the regional format file
        # (private config folder of this test; the real region.json is never touched)
        region = os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "shell", "region.json")
        assert region.startswith(s.tmp + os.sep)
        check("region: the app reads the file of its own config folder", s.dump()["region"]["file"] == region, s.dump()["region"])

        def set_region(numbers=None, dates=None, raw=None):
            os.makedirs(os.path.dirname(region), exist_ok=True)
            with open(region + ".new", "w") as f:
                f.write(raw if raw is not None else json.dumps({"numbers": numbers, "dates": dates, "comment": "test"}))
            os.replace(region + ".new", region)

        def walk(units):
            out = []
            for unit in units:
                s.client("--set", "netUnit", str(unit))
                for tab in TABS:
                    s.tab(tab)
                    s.refresh()
                    time.sleep(0.4)
                    texts = s.tm("texts").get("texts", [])
                    if tab == "performance":
                        for dev in [i["id"] for i in s.dump()["data"]["devices"]]:
                            s.tm("tabcmd", "select", dev)
                            time.sleep(0.3)
                            texts += s.tm("texts").get("texts", [])
                    out += [(tab, t) for t in texts if re.search(r"\d", t)]
            return out

        def device_lines():
            s.tab("performance")
            s.refresh()
            d = s.dump()["data"]["devices"]
            return next(i for i in d if i["id"] == "cpu")["line1"], next(i for i in d if i["id"] == "mem")["line1"]

        def since_text():
            s.tab("history")
            return next((t for t in s.tm("texts").get("texts", []) if t.startswith("Resource usage since")), "")

        # 1. no file: the session's own format (Ukrainian here): decimal comma
        check("region: no file = system", s.dump()["region"]["numbers"] == "system" and s.dump()["region"]["dates"] == "system", s.dump()["region"])
        cpu, mem = device_lines()          # (the CPU line ends with the package temperature where a sensor exists)
        check("region system (uk_UA session): decimal comma", re.search(r"\d,\d\d GHz( \(\d+ °C\))?$", cpu) and re.match(r"\d+,\d/\d+,\d GB", mem), (cpu, mem))
        uk_since = since_text()
        check("region system (uk_UA session): day.month.four-digit year, 24-hour time", re.search(r"\d\d\.\d\d\.\d{4} \d\d:\d\d", uk_since), uk_since)

        # 2. the file appears while the app runs: en_US within one update
        set_region("en_US", "en_US")
        t0 = time.monotonic()
        ok = wait_for(lambda: s.dump()["region"]["numbers"] == "en_US", 3)
        cpu, mem = device_lines()
        took = time.monotonic() - t0
        check("region: a new file is picked up while running, numbers switch within one update", ok and re.search(r"\d\.\d\d GHz( \(\d+ °C\))?$", cpu) and re.match(r"\d+\.\d/\d+\.\d GB \(\d+%\)$", mem) and took < 3, (cpu, mem, took))
        us_since = since_text()
        check("region dates en_US: month/day/four-digit year, AM/PM", re.search(r"\d\d/\d\d/\d{4} \d+:\d\d [AP]M", us_since), us_since)
        found = walk((5, 4))
        seen = len(found)
        ours = [(tab, t) for tab, t in found if OURS.match(t)]
        bad = [(tab, t) for tab, t in found if len(t) < 60 and "--" not in t and not re.search(r"\d\d?[.:/]\d\d", t)
               and not re.search(r"\b\d+x\d+\b", t)
               and "/" not in t.replace("/s", "").replace(" / ", "") and (DECIMAL_COMMA.search(t) or SPACE_GROUP.search(t))]
        bad += [x for x in ours if DECIMAL_COMMA.search(x[1]) or SPACE_GROUP.search(x[1])]
        points = sum("." in t for _, t in ours)
        grouped = sum(bool(re.search(r"\d,\d{3}(?!\d)", t)) for _, t in ours)
        check("numbers en_US: decimal point, no decimal comma, no space between digit groups (every tab)", not bad and seen > 1000 and points > 20, (seen, len(ours), points, bad[:12]))
        check("numbers en_US: thousands are grouped with a comma", grouped > 0, grouped)
        print(f"   {seen} texts with digits read, {len(ours)} of them plain figures with a unit")

        # 3. changed again while running: uk_UA = decimal comma everywhere
        set_region("uk_UA", "system")
        ok = wait_for(lambda: s.dump()["region"]["numbers"] == "uk_UA", 3)
        cpu, mem = device_lines()
        check("region: a change of the file switches the running app to uk_UA", ok and re.search(r"\d,\d\d GHz( \(\d+ °C\))?$", cpu) and re.match(r"\d+,\d/\d+,\d GB", mem), (cpu, mem))
        check("region dates system again", re.search(r"\d\d\.\d\d\.\d\d", since_text()), since_text())
        found = walk((5,))
        ours = [(tab, t) for tab, t in found if OURS.match(t)]
        bad = [x for x in ours if "." in x[1]]
        commas = sum(bool(DECIMAL_COMMA.search(t)) for _, t in ours)
        check("numbers uk_UA: decimal comma everywhere, no decimal point (every tab)", not bad and commas > 20, (len(ours), commas, bad[:12]))

        # 4. unreadable file or unknown locale = system; then back to en_US for the rest
        set_region(raw="{ not json")
        ok = wait_for(lambda: s.dump()["region"]["numbers"] == "system", 3)
        check("region: an unreadable file means system", bool(ok), s.dump()["region"])
        set_region("xx_QQ", "en_GB")
        ok = wait_for(lambda: s.dump()["region"]["datesLocale"] == "en_GB", 3)
        check("region: a locale that is not installed means the session's, the other key still applies", ok and s.dump()["region"]["numbersLocale"] == "uk_UA", s.dump()["region"])
        gb = since_text()
        check("region dates en_GB: day/month/four-digit year, 24-hour time", re.search(r"\d\d/\d\d/\d{4} \d\d:\d\d", gb) and not re.search(r"[AP]M", gb), gb)
        set_region(raw=json.dumps({"numbers": 5, "dates": ""}))
        ok = wait_for(lambda: s.dump()["region"]["dates"] == "system", 3)
        check("region: values that are not names mean system", ok and s.dump()["region"]["numbers"] == "system", s.dump()["region"])

        # 5. the same text as the Python apps: compare with the library's samples
        lib = os.environ.get("NFUA_COMMON") or os.path.join(APPS_DIR, "nfua-common")
        env = {k: v for k, v in s.env.items() if not k.startswith("NFUA_SHELL_REGION")}
        for name in ("en_US", "en_GB", "uk_UA"):
            theirs = json.loads(subprocess.run([sys.executable, "-m", "nfua_common", "--region", name, "--fixed"], cwd=lib, env=env,
                                               capture_output=True, text=True, timeout=30).stdout or "{}")
            mine = json.loads(subprocess.run([BIN, "--region-sample", name, "1794665109"], env=env, capture_output=True, text=True, timeout=10).stdout or "{}")
            want = dict(theirs.get("samples", {}), decimal=theirs.get("decimal"), group=theirs.get("group"))
            want.pop("size", None)                  # (sizes keep Task Manager's own Windows wording: one decimal, as its columns)
            diff = {k: (mine.get(k), v) for k, v in want.items() if mine.get(k) != v}
            check(f"region {name}: same text as the library (numbers, percent, dates, times, marks)", len(want) >= 8 and not diff, diff or (mine, theirs.get("samples")))
        mine = json.loads(subprocess.run([BIN, "--region-sample", "uk_UA"], env=env, capture_output=True, text=True).stdout)
        check("uk_UA thousands mark is U+00A0", mine["group"] == "\u00a0" and "\u202f" not in mine["num"], mine)
        set_region("en_US", "system")
        wait_for(lambda: s.dump()["region"]["numbers"] == "en_US", 3)
        cpu, mem = device_lines()
        check("numbers: '4.00 GHz' and '22.6/62.7 GB' style in the device list",
              re.search(r"\d\.\d\d GHz( \(\d+ °C\))?$", cpu) and re.match(r"\d+\.\d/\d+\.\d GB \(\d+%\)$", mem), (cpu, mem))
        check("the process-wide locale is untouched", "uk_UA" in open(f"/proc/{s.app.pid}/environ", "rb").read().decode(errors="replace"))

        # ---------------------------------------------------------------- network rows: three lines
        s.tab("performance")
        bad = []
        for white in ("false", "true"):
            s.client("--set", "whiteMode", white)
            for unit in range(6):
                s.client("--set", "netUnit", str(unit))
                s.refresh()
                for i in s.dump()["data"]["devices"]:
                    if not i["id"].startswith("net:"):
                        continue
                    name = i["id"][4:]
                    ok = (i["graphs"] and re.match(r"S: [\d.,]+ \S+$", i["shown1"]) and re.match(r"R: [\d.,]+ \S+$", i["line2"])
                          and re.match(r"S: [\d.,]+ \S+$", i["busyShown1"]) and re.match(r"R: [\d.,]+ \S+$", i["busyLine2"])
                          and i["fits1"] and i["fits2"] and i["busyFits1"] and i["busyFits2"]
                          and name not in i["shown1"] + i["line2"]
                          and bool(re.fullmatch(r"(Ethernet|Wi-Fi|VPN|Bluetooth|Cellular|USB Ethernet|Virtual / Bridge)( \d+)?", i["title"])))
                    if not ok:
                        bad.append((white, unit, i))
                    if white == "false":
                        print(f"   unit {unit}: {i['shown1']!r} / {i['line2']!r}   busy link: {i['busyShown1']!r} / {i['busyLine2']!r}")
            net = next(i["id"] for i in s.dump()["data"]["devices"] if i["id"].startswith("net:"))
            s.tm("tabcmd", "select", net)
            time.sleep(0.5)
            s.tm("shot", os.path.join(SHOTS, f"network-tile-{'white' if white == 'true' else 'dark'}.png"))
        check("network rows: send on the 2nd line, receive on the 3rd, unit on both, nothing cut, no interface name", not bad, bad[:3])
        page = s.dump()["data"]["page"]
        check("network page still names the interface", net[4:] in json.dumps(page), page)
        s.client("--set", "netUnit", "0")
        s.client("--set", "whiteMode", "false")

        # ---------------------------------------------------------------- access-key underlines
        s.tab("processes")
        check("underlines: off to begin with", s.dump()["underlines"] is False)
        a, b = os.path.join(s.tmp, "bar0.png"), os.path.join(s.tmp, "bar1.png")
        s.tm("shot", a)
        s.tm("underline", "1")
        time.sleep(0.3)
        s.tm("shot", b)
        s.tm("underline", "0")
        from PIL import Image, ImageChops
        ia, ib = Image.open(a).convert("RGB").crop((0, 0, 600, 56)), Image.open(b).convert("RGB").crop((0, 0, 600, 56))
        box = ImageChops.difference(ia, ib).getbbox()
        bg = max(ia.getcolors(600 * 56), key=lambda c: c[0])[1]

        def ink(im, y):                               # text pixels of one row
            return [x for x in range(im.width) if sum(abs(p - q) for p, q in zip(im.getpixel((x, y)), bg)) > 90]

        def runs(xs):                                 # longest horizontal run of text pixels
            best = cur = 0
            for i, x in enumerate(xs):
                cur = cur + 1 if i and x == xs[i - 1] + 1 else 1
                best = max(best, cur)
            return best
        # the underline rows: a line in the shot with underlines where the plain shot has none
        band = [y for y in range(56) if runs(ink(ib, y)) >= 6 and runs(ink(ia, y)) < 6]
        text_rows = [y for y in range(56) if ink(ia, y)]
        # the letters stay the same (a glyph after an underlined one may move a pixel with the font's
        # kerning: the same text pixels per row, not the same places)
        same_text = all(len(ink(ia, y)) == len(ink(ib, y)) for y in range(56) if y not in band)
        check("underlines: the menu bar is drawn without them, and with them when on",
              box is not None and band and max(band) - min(band) < 8 and text_rows and min(band) > min(text_rows) and same_text,
              (box, band, same_text))
        # real key presses: the shared key sender, on the shared harness's hidden screen only
        from nfua_common.testing import keys
        wid = xdo(s, "search", "--onlyvisible", "--class", "nfua-taskmgr").split()
        check("the window is found on the hidden screen", bool(wid), wid)
        xdo(s, "windowactivate", "--sync", wid[-1])
        xdo(s, "windowfocus", "--sync", wid[-1])
        time.sleep(0.3)
        keys.target(int(wid[-1]))
        keys.hold("alt")
        try:
            on = wait_for(lambda: s.dump()["underlines"], 3)
            check("underlines: appear when Alt goes down", bool(on), s.dump()["underlines"])
            keys.press("f")
        finally:
            keys.release("alt")
        time.sleep(0.5)
        check("underlines: Alt+F still opens File, underlines stay while it is open", s.dump()["underlines"] is True and s.tm("popup").get("title") == "&File", s.tm("popup"))
        keys.press("Escape")
        keys.press("Escape")
        off = wait_for(lambda: s.dump()["underlines"] is False, 3)
        check("underlines: gone again when the menu is closed", bool(off) and not s.tm("popup").get("ok"), s.dump()["underlines"])
        keys.press("alt+o")
        time.sleep(0.4)
        check("underlines: Alt+O opens Options", s.tm("popup").get("title") == "&Options" and s.dump()["underlines"] is True, s.tm("popup"))
        keys.press("Escape")
        keys.press("Escape")
        wait_for(lambda: s.dump()["underlines"] is False, 3)
        keys.press("alt")
        time.sleep(0.3)
        check("underlines: gone after Alt alone is pressed and let go", wait_for(lambda: s.dump()["underlines"] is False, 3) is not None, s.dump()["underlines"])
        keys.press("Escape")
        keys.hold("alt")
        wait_for(lambda: s.dump()["underlines"], 3)
        xdo(s, "mousemove", "400", "600", "click", "1")
        keys.release("alt")
        keys.close()
        check("underlines: gone after a click", wait_for(lambda: s.dump()["underlines"] is False, 3) is not None, s.dump()["underlines"])

        # ---------------------------------------------------------------- search box
        bad = []
        for tab in ("processes", "details", "services"):
            s.tab(tab)
            for width in (2120, 1500, 1100, 900, 760, 300):
                for typed in ("", "abc"):
                    s.tm("resize", str(width), "1000")
                    s.tm("filter", typed)
                    time.sleep(0.25)
                    g = s.tm("searchgeo")
                    x, y, w, h = g["rect"]
                    inside = g["visible"] and x >= 0 and x + w <= g["window"][0] - 4 and w == 340 and all(
                        px >= x and px + pw <= x + w and py >= y and py + ph <= y + h for px, py, pw, ph in g["parts"])
                    clear_ok = (len(g["parts"]) >= 1) == bool(typed)
                    if not (inside and clear_ok and x >= g.get("tabBarRight", 0)):
                        bad.append((tab, width, typed, g))
                    if tab == "processes" and typed and width in (2120, 760):
                        s.tm("shot", os.path.join(SHOTS, f"search-box-{g['window'][0]}.png"))
            s.tm("filter", "")
        check("search box: whole box and its clear button inside the window at every width, on every tab that has it", not bad, bad[:2])
        s.client("--set", "whiteMode", "true")
        s.tab("details")
        s.tm("filter", "abc")
        time.sleep(0.3)
        s.tm("shot", os.path.join(SHOTS, "search-box-white.png"))
        s.tm("filter", "")
        s.tm("resize", "2120", "1400")

        # ---------------------------------------------------------------- menus
        s.client("--set", "trayIcon", "true")
        geo = {}
        heights, seps, lefts, marks, widths_bad, shots = set(), set(), [], [], [], []
        for white in ("false", "true"):
            mode = "white" if white == "true" else "dark"
            s.client("--set", "whiteMode", white)
            time.sleep(0.3)
            menus = []
            for m in MENUS:
                path = os.path.join(SHOTS, f"menu-{m.replace('/', '-').replace(' ', '_').lower()}-{mode}.png")
                r = s.tm("menushot", m, path)
                if r.get("ok") and r.get("saved"):
                    menus.append((m, path, r["menu"]))
            for tab in TABS:
                s.tab(tab)
                time.sleep(0.4)
                path = os.path.join(SHOTS, f"menu-context-{tab}-{mode}.png")
                if os.path.exists(path):
                    os.remove(path)
                s.tm("context", path)
                r = wait_for(lambda: (lambda x: x if x.get("ok") else None)(s.tm("contextresult")), 1.5)
                if r and r["menu"].get("saved"):
                    menus.append(("context " + tab, path, r["menu"]))
            for name, path, m in menus:
                shots.append(path)
                geo.setdefault(name, []).append([(r["sep"], r["rect"]) for r in m["rows"]])
                for r in m["rows"]:
                    (seps if r["sep"] else heights).add(r["rect"][3])
                    if r["rect"][0] != 2 or r["rect"][2] != m["width"] - 4:
                        widths_bad.append((name, r))
                lefts += [(name, x) for x in text_left(path, m["rows"])]
                marks += [(name, x) for x in mark_columns(path, m["rows"])]
        names = sorted(geo)
        print(f"   menus photographed: {len(shots)} ({', '.join(names)})")
        check("menus: every menu found (bar, submenus, tray, context menus)", all(m in geo for m in MENUS) and sum(n.startswith("context") for n in names) >= 4, names)
        check("menus: one row height everywhere", len(heights) == 1, heights)
        check("menus: one separator height everywhere", len(seps) == 1, seps)
        check("menus: every row spans its menu", not widths_bad, widths_bad[:3])
        xs = [x for _, x in lefts if x is not None]
        check("menus: text starts in one column in every menu", xs and max(xs) - min(xs) <= 5, sorted(set(lefts), key=lambda t: t[1] or 0)[:3] + sorted(set(lefts), key=lambda t: t[1] or 0)[-3:])
        ms = [x for _, x in marks]
        check("menus: check marks and dots share one column", len(ms) >= 8 and max(ms) - min(ms) <= 3, sorted(set(marks), key=lambda t: t[1])[:2] + sorted(set(marks), key=lambda t: t[1])[-2:])
        check("menus: same sizes in dark and white mode", all(len(v) == 2 and v[0] == v[1] for v in geo.values()), [k for k, v in geo.items() if len(v) != 2 or v[0] != v[1]])
    finally:
        s.close()
    return summary("looks")


if __name__ == "__main__":
    sys.exit(main())
