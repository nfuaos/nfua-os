#!/usr/bin/env python3
"""The shell-wide dark / light switch (shell notes theme-mode.md): the Task Manager follows
key "apps" of the shell folder's theme.json (nfua/shell, or win10shell until that exists), live, unless Options > Theme pins a look.
Only a theme file inside the test's own config folder is written; the real one is never touched."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *  # noqa: E402,F403
from PIL import Image  # noqa: E402

SHOTS = os.path.join(ROOT, "shots")
REAL_FILE = next((os.path.join(REAL_HOME, ".config", d, "theme.json") for d in ("nfua/shell", "win10shell")
                  if os.path.isdir(os.path.join(REAL_HOME, ".config", d))), os.path.join(REAL_HOME, ".config", "nfua", "shell", "theme.json"))
TABS = ("processes", "performance", "history", "startup", "users", "details", "services")


def real_state():
    try:
        st = os.stat(REAL_FILE)
        return (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return None


def pixel(path, x, y):
    with Image.open(path) as im:
        return "%02x%02x%02x" % im.convert("RGB").getpixel((x, y))


def lum(c):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])


def contrast(a, b):
    hi, lo = max(lum(a), lum(b)), min(lum(a), lum(b))
    return (hi + 0.05) / (lo + 0.05)


def look(path):
    """(background colour, number of colours, best contrast of a text-like colour with the background)"""
    with Image.open(path) as im:
        cols = sorted(im.convert("RGB").getcolors(1 << 24), reverse=True)
    bg = cols[0][1]
    best = max(contrast(c, bg) for n, c in cols if n >= 40)
    return "%02x%02x%02x" % bg, len(cols), best


def config_file(s):
    return os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "taskmgr", "config.ini")


def config_text(s):
    try:
        return open(config_file(s)).read()
    except OSError:
        return ""


def status(s):
    return json.loads(s.client("--status")[1])


def checked(s, name):
    r = s.tm("checked", name) or {}
    return r.get("checked") if r.get("ok") else None


def shot_of(s, name="t.png"):
    p = os.path.join(s.tmp, name)
    s.tm("shot", p)
    return p


FRAME, BACK = (0x9a, 0xa8, 0x9a), (0x10, 0x18, 0x10)


def tray_meter(tmp):
    """The tray meter (--tray-render): at every size the frame is the outer pixel ring, a 1 px
    margin of background on all four sides, and the bars fill the inner width up to x = s - 3
    (newest bar on the right). Look sheet: shots/tray-meter.png, dark and light tray, 0 / 50 / 100 %."""
    hist = {"0": [0] * 30, "50": [50] * 30, "100": [100] * 30, "ramp": [i * 100 / 29 for i in range(30)]}
    pics = {}
    for s in (16, 24, 32, 48):
        for name, h in hist.items():
            out = os.path.join(tmp, f"tray-{s}-{name}.png")
            rc = subprocess.run([BIN, "--tray-render", out, ",".join("%g" % v for v in h), str(s)],
                                capture_output=True, timeout=30).returncode
            ok = rc == 0 and os.path.exists(out)
            if not ok:
                check(f"tray meter {s} px {name} %: rendered", False, rc)
                continue
            im = Image.open(out).convert("RGB")
            pics[(s, name)] = im
            px = im.load()
            check(f"tray meter {s} px {name} %: size {s} x {s}", im.size == (s, s), im.size)
            ring = [(x, y) for x in range(s) for y in range(s) if x in (0, s - 1) or y in (0, s - 1)]
            check(f"tray meter {s} px {name} %: frame on the outer ring", all(px[q] == FRAME for q in ring))
            margin = [(x, y) for x in range(1, s - 1) for y in range(1, s - 1) if x in (1, s - 2) or y in (1, s - 2)]
            check(f"tray meter {s} px {name} %: even 1 px margin", all(px[q] == BACK for q in margin),
                  [q for q in margin if px[q] != BACK][:4])
            # every inner column has a bar touching the bottom inner row; the rightmost at s - 3
            cols = [x for x in range(2, s - 2) if px[x, s - 3] != BACK]
            check(f"tray meter {s} px {name} %: bars fill x 2..{s - 3}", cols == list(range(2, s - 2)), cols)
            height = lambda x: sum(px[x, y] != BACK for y in range(2, s - 2))
            want = {"0": 1, "50": round((s - 4) / 2 + 1e-9), "100": s - 4}.get(name)
            if want is not None:
                check(f"tray meter {s} px {name} %: height {want}", all(height(x) == want for x in range(2, s - 2)),
                      sorted({height(x) for x in range(2, s - 2)}))
            else:
                check(f"tray meter {s} px ramp: newest (rightmost) bar is the highest",
                      height(s - 3) == s - 4 and height(s - 3) > height(2), (height(2), height(s - 3)))
    # look sheet: each size at 1:1 and the 32 px also x4, on a dark and a light tray strip
    if len(pics) == 16:
        names = list(hist)
        sheet = Image.new("RGB", (40 + len(names) * (48 + 16 + 128 + 16) , 2 * 160), (0, 0, 0))
        for row, bg in enumerate(((0x10, 0x10, 0x10), (0xe6, 0xe6, 0xe6))):
            sheet.paste(bg, (0, row * 160, sheet.width, (row + 1) * 160))
            x = 20
            for name in names:
                y = row * 160 + 16
                for s in (16, 24, 32, 48):
                    sheet.paste(pics[(s, name)], (x, y))
                    y += s + 4 if s < 48 else 0
                src, big = pics[(32, name)].load(), Image.new("RGB", (128, 128))
                for by in range(32):                   # x4 by hand (this PIL build's resize() fails)
                    for bx in range(32):
                        big.paste(src[bx, by], (bx * 4, by * 4, bx * 4 + 4, by * 4 + 4))
                sheet.paste(big, (x + 64, row * 160 + 16))
                x += 48 + 16 + 128 + 16
        sheet.save(os.path.join(SHOTS, "tray-meter.png"))


def main():
    os.makedirs(SHOTS, exist_ok=True)
    real_before = real_state()
    tmp = tempfile.mkdtemp(prefix="tm-tray-")
    try:
        tray_meter(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ------------------------------------------------------------ no theme asked for: dark, as before
    s = Session()
    try:
        s.start()
        d, st = s.dump(), status(s)
        check("no theme set: dark, following the shell", d["whiteMode"] is False and d["themeMode"] == "follow", (d["whiteMode"], d["themeMode"]))
        check("--status: theme fields of the contract",
              st.get("theme") == "dark" and st.get("theme_which") == "apps" and st.get("has_light") is True and st.get("theme_pinned") is False and st.get("themeMode") == "follow",
              {k: st.get(k) for k in ("theme", "theme_which", "has_light", "theme_pinned", "themeMode")})
        check("menu: Follow the shell is the marked entry", [checked(s, "themeMode:" + m) for m in ("follow", "dark", "light")] == [True, False, False],
              [checked(s, "themeMode:" + m) for m in ("follow", "dark", "light")])
    finally:
        s.close()

    # ------------------------------------------------------------ the shell says light (pinned by the variable)
    s = Session(extra_env={"NFUA_SHELL_THEME": "light:dark"})
    try:
        s.start()
        d, st = s.dump(), status(s)
        check("shell light: the window starts white", d["whiteMode"] is True and d["themeMode"] == "follow" and st["theme"] == "light" and st["theme_pinned"] is False, (d["whiteMode"], st.get("theme")))
        for name in TABS:
            s.tab(name)
            s.refresh()
            p = shot_of(s)
            bg, ncol, best = look(p)
            w, h = s.dump()["size"]
            check(f"shell light: {name} is white, not one flat colour, text readable",
                  bg == "ffffff" and pixel(p, 300, 12) == "ffffff" and pixel(p, w // 2, h - 6) == "ffffff" and ncol > 8 and best >= 4.5, (bg, ncol, round(best, 1)))
        check("shell light: nothing written to the app's settings about it", "whiteMode=true" not in config_text(s) and "themeMode=light" not in config_text(s), config_text(s)[:200])
        s.client("--set", "themeMode", "dark")
        check("pinned Dark wins over a light shell", wait_for(lambda: s.dump()["whiteMode"] is False, 3) and status(s)["theme"] == "dark" and status(s)["theme_pinned"] is True, status(s))
        check("menu: Dark is the marked entry", [checked(s, "themeMode:" + m) for m in ("follow", "dark", "light")] == [False, True, False])
        s.client("--set", "themeMode", "follow")
        check("back to following: white again", wait_for(lambda: s.dump()["whiteMode"] is True, 3))
    finally:
        s.close()

    # ------------------------------------------------------------ the file, changed while the window is open
    s = Session(extra_env={"NFUA_SHELL_THEME": ""})
    try:
        theme = os.path.join(s.env["XDG_CONFIG_HOME"], "nfua", "shell", "theme.json")
        check("the test's theme file is not the real one", os.path.realpath(theme) != os.path.realpath(REAL_FILE) and theme.startswith(s.tmp), theme)

        def write(text):                            # as the Settings app does: temp file + rename
            os.makedirs(os.path.dirname(theme), exist_ok=True)
            with open(theme + ".tmp", "w") as f:
                f.write(text if isinstance(text, str) else json.dumps(text))
            os.replace(theme + ".tmp", theme)

        def becomes(white, timeout=4):
            return bool(wait_for(lambda: s.dump()["whiteMode"] is white, timeout))

        cfg_path = config_file(s)
        check("empty config dir: --get themeMode defaults to follow",
              not os.path.exists(cfg_path)
              and subprocess.run([BIN, "--get", "themeMode"], env=s.env, capture_output=True, text=True, timeout=15).stdout.strip() == "follow")
        s.start()
        d, st = s.dump(), status(s)
        check("no file (folder missing too): dark, themeMode follow",
              d["whiteMode"] is False and d["themeMode"] == "follow" and st.get("theme") == "dark"
              and st.get("themeMode") == "follow" and st.get("theme_pinned") is False
              and d["shellTheme"]["file"] == theme and not d["shellTheme"]["envPinned"], (d.get("themeMode"), d.get("shellTheme")))
        s.tab("details")
        s.tm("filter", "tm")
        pid = s.app.pid
        before = s.dump()
        t = time.monotonic()
        write({"apps": "light", "shell": "dark"})
        ok = becomes(True)
        took = time.monotonic() - t
        check("file says light: the open window turns white at once", ok and took < 2, took)
        after = s.dump()
        check("same process, same tab, same search text, same size", s.app.pid == pid and s.app.poll() is None and all(after[k] == before[k] for k in ("tab", "search", "size", "visible")),
              [(k, before[k], after[k]) for k in ("tab", "search", "size")])
        s.tm("filter", "")
        s.tab("processes")
        s.refresh()
        s.tm("shot", os.path.join(SHOTS, "theme-file-light.png"))
        bg, ncol, best = look(os.path.join(SHOTS, "theme-file-light.png"))
        check("light picture: white, not flat, readable text", bg == "ffffff" and ncol > 8 and best >= 4.5, (bg, ncol, best))
        write({"apps": "dark", "shell": "light"})
        check("file says dark (shell key light): dark again", becomes(False))
        s.refresh()
        s.tm("shot", os.path.join(SHOTS, "theme-file-dark.png"))
        bg, ncol, best = look(os.path.join(SHOTS, "theme-file-dark.png"))
        check("dark picture: dark, not flat, readable text", bg == "202020" and ncol > 8 and best >= 4.5, (bg, ncol, best))
        write({"apps": "light"})
        check("light once more (file watched after every replace)", becomes(True))
        for label, text in (("broken JSON", "{not json"), ("another value", {"apps": "LIGHT"}), ("a number", {"apps": 1}), ("no apps key", {"shell": "light"}), ("a list", "[1, 2]")):
            write({"apps": "light"})
            becomes(True)
            write(text)
            check(f"{label}: dark", becomes(False), open(theme).read())
        write({"apps": "light", "accent": "#ff0000"})
        check("unknown keys do not matter", becomes(True))
        check("shellTheme accent is picked up live", s.dump()["shellTheme"]["accent"] == "#ff0000", s.dump()["shellTheme"])
        # M-111: QProxyStyle + QMessageBox styling parity
        dummy = subprocess.Popen(["sleep", "30"], env=s.env)
        try:
            s.tab("processes")
            s.tm("filter", str(dummy.pid))
            hit = wait_for(lambda: (s.refresh(), (lambda rs: rs[0] if rs else None)(find_rows(s.dump(), lambda r: r.get("pid") == dummy.pid)))[1], 6)
            if hit:
                s.tm("tabcmd", "end", hit["key"])
            mb = wait_for(lambda: next((d for d in s.dialogs() if d.get("name") == "confirmEnd"), None), 5)
            check("M-111 QMessageBox style: 36px scaled icon, no button icons, padded margins, uncentered buttons",
                  mb is not None and mb.get("iconSize", 0) >= 36 and mb.get("buttonsHaveIcons") == 0
                  and len(mb.get("margins", [])) == 4 and mb["margins"][0] > 0 and mb.get("centerButtons") is False, mb)
            if mb:
                s.tm("answer", "confirmEnd", "no")
                wait_for(lambda: not s.dialogs(), 3)
            s.tm("filter", "")
        finally:
            dummy.terminate()
            dummy.wait(3)
        os.remove(theme)
        check("file removed: dark", becomes(False))
        write({"apps": "light"})
        check("file created again: white", becomes(True))
        check("the app never writes the theme file", json.load(open(theme)) == {"apps": "light"} and sorted(os.listdir(os.path.dirname(theme))) == ["theme.json"], os.listdir(os.path.dirname(theme)))

        # pinned looks do not move with the file
        s.tm("option", "whiteMode", 0)              # the old switch, off = Dark
        check("old whiteMode off = pinned Dark, although the file says light", becomes(False) and s.dump()["themeMode"] == "dark" and status(s)["theme_pinned"] is True, s.dump()["themeMode"])
        write({"apps": "dark"})
        write({"apps": "light"})
        time.sleep(0.6)
        check("pinned Dark stays through file changes", s.dump()["whiteMode"] is False)
        write({"apps": "dark"})
        s.client("--set", "whiteMode", "true")
        check("old whiteMode on = pinned Light, although the file says dark", becomes(True) and s.dump()["themeMode"] == "light" and "themeMode=light" in config_text(s), s.dump()["themeMode"])
        rc, out, _ = s.client("--set", "themeMode", "blue")
        check("themeMode refuses other words", rc != 0 and s.dump()["themeMode"] == "light", (rc, out))
        check("--get themeMode", s.client("--get", "themeMode")[1] == "light")
        s.client("--set", "themeMode", "dark")
        becomes(False)
        rc, out, _ = s.client("--set", "themeMode", "white")
        check("old 'white' alias is silently accepted as 'light'", rc == 0 and out == "light" and s.dump()["themeMode"] == "light" and becomes(True), (rc, out, s.dump()["themeMode"]))
        s.client("--set", "themeMode", "follow")
        check("follow again: dark as the file says", becomes(False) and "themeMode=follow" in config_text(s) and "whiteMode=false" in config_text(s), config_text(s)[:200])

        # ---- settings written before the switch existed (only whiteMode)
        s.client("--quit")
        s.app.wait(6)
        open(config_file(s), "w").write("[General]\nwhiteMode=true\n")
        st = status(s)
        check("old settings, not running: whiteMode=true is read as light", st["running"] is False and st["themeMode"] == "light", st.get("themeMode"))
        s.start()
        check("old whiteMode=true is carried over as pinned Light", s.dump()["whiteMode"] is True and s.dump()["themeMode"] == "light" and wait_for(lambda: "themeMode=light" in config_text(s), 5), config_text(s)[:200])
        s.client("--quit")
        s.app.wait(6)
        open(config_file(s), "w").write("[General]\nwhiteMode=false\n")
        write({"apps": "light"})
        s.start()
        check("old whiteMode=false is carried over as Follow the shell (here: light)", s.dump()["whiteMode"] is True and s.dump()["themeMode"] == "follow", (s.dump()["whiteMode"], s.dump()["themeMode"]))
        s.client("--quit")
        s.app.wait(6)
        rc, out, _ = s.client("--set", "themeMode", "dark")
        check("not running: --set themeMode writes both forms", rc == 0 and out == "dark" and "themeMode=dark" in config_text(s) and "whiteMode=false" in config_text(s), config_text(s)[:200])
        rc, out, _ = s.client("--set", "whiteMode", "true")
        check("not running: --set whiteMode true = light", rc == 0 and s.client("--get", "themeMode")[1] == "light", config_text(s)[:200])
        rc, out, _ = s.client("--set", "themeMode", "white")
        check("not running: --set themeMode white = light alias", rc == 0 and out == "light" and s.client("--get", "themeMode")[1] == "light", (rc, out))
        check("the app still never wrote the theme file", json.load(open(theme)) == {"apps": "light"})

        # explicit saved themeMode is preserved (never overwritten by default)
        open(config_file(s), "w").write("[General]\nthemeMode=dark\n")
        write({"apps": "light", "shell": "light"})
        s.start()
        check("explicit themeMode=dark preserved on light shell", s.dump()["themeMode"] == "dark" and s.dump()["whiteMode"] is False,
              (s.dump()["themeMode"], s.dump()["whiteMode"]))
        s.client("--quit")
        s.app.wait(6)
        open(config_file(s), "w").write("[General]\nthemeMode=white\n")
        write({"apps": "dark", "shell": "dark"})
        s.start()
        check("explicit themeMode=white (legacy alias) preserved as light on dark shell", s.dump()["themeMode"] == "light" and s.dump()["whiteMode"] is True,
              (s.dump()["themeMode"], s.dump()["whiteMode"]))
        s.client("--quit")
        s.app.wait(6)
        os.remove(config_file(s))
        s.start()
        check("fresh config on dark shell: defaults to follow + dark", s.dump()["themeMode"] == "follow" and s.dump()["whiteMode"] is False,
              (s.dump()["themeMode"], s.dump()["whiteMode"]))
    finally:
        s.close()

    check("the real theme.json was not touched", real_state() == real_before, (real_before, real_state()))
    return summary("theme")


if __name__ == "__main__":
    sys.exit(main())
