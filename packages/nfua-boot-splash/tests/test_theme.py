#!/usr/bin/env python3
"""The theme itself: the logo size rule (the script's own block, run here), the pictures (present, byte
copies of the user's art per artwork/SOURCE.sha256 and the spinner/prompt art per theme/spinner/SOURCE.sha256),
the Plymouth files and the script's calls. The theme is checked as install.py puts it together from its three
folders (theme/nfua, artwork, theme/spinner) into a private folder of this test.

No Plymouth script interpreter runs outside plymouthd, so the size rule block between the markers in
theme/nfua/nfua.script is translated line by line into Python (it uses only fun / if / return /
assignments / Math.Int) and evaluated; an independent Python model of the rule must agree with it."""
import atexit
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SOURCE = os.path.join(REPO, "artwork")
SPINNER = os.path.join(REPO, "theme", "spinner")
sys.path.insert(0, REPO)
import install  # noqa: E402

# the theme as install.py puts it together (the folder every check below reads)
_TMP = tempfile.mkdtemp(prefix="nfua-boot-splash-theme-test-")
atexit.register(shutil.rmtree, _TMP, True)
THEME = install.assemble(os.path.join(_TMP, "nfua"))
BASELINE = "f625d34"          # main before the theme was split into its three folders (2026-11-27)

SCRIPT_SO = "/usr/lib/x86_64-linux-gnu/plymouth/script.so"


def read(p, mode="r"):
    with open(p, mode) as f:
        return f.read()


def script():
    return read(os.path.join(THEME, "nfua.script"))


def rule_block(text, name="size"):
    m = re.search(r"^# ---- %s rule begin.*?\n(.*?)^# ---- %s rule end ----$" % (name, name), text, re.S | re.M)
    if not m:
        raise AssertionError("the %s rule block (# ---- %s rule begin / end ----) is missing" % (name, name))
    return m.group(1)


ALLOWED = re.compile(r"^(fun [a-z_]+ \([a-z_, ]*\)|\{|\}|if \(.*\)|else|return .*;|[a-z_]+ = .*;|)$")


def to_python(block):
    """The block as Python source: one statement per line, braces on their own lines."""
    out, depth = [], 0
    for raw in block.splitlines():
        line = raw.strip()
        if not ALLOWED.match(line):
            raise AssertionError("the size rule block has a line the test cannot run: %r" % line)
        if line in ("", "{"):
            continue
        if line == "}":
            depth -= 1
            continue
        expr = line.rstrip(";").replace("Math.Int(", "_int(").replace("Math.Min(", "min(").replace("Math.Max(", "max(")
        if re.search(r"[A-Z]\w*\.", expr):
            raise AssertionError("the size rule uses a call the test does not know: %r" % line)
        m = re.match(r"fun (\w+) \((.*)\)$", line)
        if m:
            out.append("    " * depth + "def %s(%s):" % (m.group(1), m.group(2)))
        elif line.startswith("if ("):
            out.append("    " * depth + "if %s:" % expr[3:])
        elif line == "else":
            out.append("    " * depth + "else:")
        else:
            out.append("    " * depth + expr)
            continue
        depth += 1
    return "\n".join(out) + "\n"


def script_rule():
    ns = {"_int": lambda x: int(x)}                 # Math.Int truncates (all values here are positive)
    exec(compile(to_python(rule_block(script())), "nfua.script size rule", "exec"), ns)
    return ns["nfua_logo_size"], ns["nfua_logo_source"]


def text_rule(text=None):
    ns = {"_int": lambda x: int(x)}
    exec(compile(to_python(rule_block(text or script(), "text")), "nfua.script text rule", "exec"), ns)
    return ns


# the independent model (the brief: ~10-13 % of the height, 100 / 140-160 / 220-260 px)
def model_size(h):
    return max(64, min(260, int(h * 0.13 + 0.5)))


def model_source(size):
    return 200 if size <= 200 else 270


class SizeRule(unittest.TestCase):
    def test_the_heights_of_the_brief(self):
        size, source = script_rule()
        want = {768: 100, 1080: 140, 1200: 156, 2160: 260}
        for h, px in want.items():
            self.assertEqual(size(h), px, h)
        self.assertTrue(95 <= size(768) <= 105)
        self.assertTrue(140 <= size(1080) <= 160 and 140 <= size(1200) <= 160)
        self.assertTrue(220 <= size(2160) <= 260)
        for h in (768, 900, 1080, 1200, 1440, 1600):     # about 10-13 % of the height
            self.assertTrue(0.10 <= size(h) / h <= 0.131, (h, size(h)))
        self.assertTrue(0.10 <= size(2160) / 2160 <= 0.131)

    def test_the_script_and_the_model_agree(self):
        size, source = script_rule()
        for h in range(200, 8641):
            self.assertEqual(size(h), model_size(h), h)
            self.assertEqual(source(size(h)), model_source(size(h)), h)

    def test_only_scaled_down_never_up(self):
        size, source = script_rule()
        for h in range(200, 8641):
            s, src = size(h), source(size(h))
            self.assertGreaterEqual(src, s, h)                      # no upscaling blur
            self.assertLessEqual(src / s, 4.2, h)                   # 64 px from 270 at most
            self.assertTrue(os.path.isfile(os.path.join(THEME, "logo-%d.png" % src)), src)
        for h in (768, 1080, 1200, 1440, 2160):                     # the common screens: at most half size
            self.assertLessEqual(source(size(h)) / size(h), 2.0, h)
        self.assertEqual(sorted({source(size(h)) for h in range(200, 8641)}), [200, 270])

    def test_monotonic(self):
        size, _source = script_rule()
        last = 0
        for h in range(200, 8641):
            self.assertGreaterEqual(size(h), last, h)
            last = size(h)

    def test_the_layout_uses_the_rule_and_the_smallest_screen(self):
        s = script()
        self.assertIn("size = nfua_logo_size(global.screen_h);", s)
        self.assertIn("source = nfua_logo_source(size);", s)
        self.assertIn('image = Image("logo-" + source + ".png");', s)
        self.assertIn("image = image.Scale(size, size);", s)
        self.assertRegex(s, r"while \(Window\.GetHeight\(i\)\)\s*\{\s*if \(Window\.GetHeight\(i\) < h\)")
        self.assertIn("Plymouth.SetDisplayHotplugFunction(nfua_layout);", s)
        self.assertIn("Window.SetBackgroundTopColor(0, 0, 0);", s)
        self.assertIn("Window.SetBackgroundBottomColor(0, 0, 0);", s)

    def test_the_translator_catches_a_changed_rule(self):
        changed = script().replace("height * 13 / 100", "height * 30 / 100")
        ns = {"_int": int}
        exec(to_python(rule_block(changed)), ns)
        self.assertNotEqual(ns["nfua_logo_size"](768), model_size(768))
        with self.assertRaises(AssertionError):
            to_python(rule_block(script()).replace("return size;", "return Window.GetHeight(0);"))


SPINNER_H = 64                  # the stock frames (throbber-*.png are 64 x 64)
LINE_H = 24                     # one line of boot text at most (the default font draws about 19 px)
TEXT_HEIGHTS = (480, 600, 720, 768, 800, 900, 1024, 1080, 1200, 1440, 1600, 2160, 4320, 8640)


def boxes(h, message_h=LINE_H, progress_h=LINE_H, rule=None):
    """{name: (top, bottom)} of everything the script draws on a single screen of height H, as
    nfua_layout() / nfua_place_text() place it (Math.Int in nfua_center_sprite)."""
    size, _source = script_rule()
    t = rule or text_rule()
    cy = h / 2
    s = size(h)
    logo_top = int(cy - h * 5 / 100 - s / 2)
    below = int(cy + h * 25 / 100)
    spin_top = int(below - SPINNER_H / 2)
    msg = t["nfua_message_y"](below, SPINNER_H)
    prog = t["nfua_progress_y"](msg, message_h)
    title = t["nfua_title_y"](below, SPINNER_H, h)
    sub = t["nfua_subtitle_y"](title)
    out = {"logo": (logo_top, logo_top + s), "spinner": (spin_top, spin_top + SPINNER_H),
           "title": (int(title), int(title) + LINE_H), "subtitle": (int(sub), int(sub) + LINE_H),
           "progress": (int(prog), int(prog) + progress_h)}
    if message_h:
        out["message"] = (int(msg), int(msg) + message_h)
    return out


def overlaps(b):
    names = sorted(b)
    return [(x, y) for i, x in enumerate(names) for y in names[i + 1:]
            if b[x][0] < b[y][1] and b[y][0] < b[x][1]]


class TextRule(unittest.TestCase):
    """The message, the progress and the update titles each get their own Y: no text overlaps another,
    the logo or the spinner at any screen height from 480 to 8640 lines."""

    def test_message_and_progress_never_overlap_at_any_height(self):
        rule = text_rule()
        for h in range(480, 8641):
            for mh in (0, 16, 19, LINE_H):
                b = boxes(h, mh, rule=rule)
                self.assertEqual(overlaps(b), [], (h, mh, b))
                self.assertGreaterEqual(min(t for t, _ in b.values()), 0, (h, b))
                self.assertLessEqual(max(e for _, e in b.values()), h, (h, mh, b))    # on the screen
                if mh:
                    self.assertGreaterEqual(b["progress"][0], b["message"][1] + 4, (h, b))

    def test_the_common_heights(self):
        rule = text_rule()
        for h in TEXT_HEIGHTS:
            b = boxes(h, rule=rule)
            self.assertEqual(overlaps(b), [], (h, b))
            self.assertGreater(b["message"][0], b["spinner"][1], h)                  # below the spinner
            self.assertGreater(b["progress"][0], b["message"][1], h)                 # below the message
            self.assertGreater(b["title"][0], b["logo"][1], h)                       # between logo and spinner
            self.assertLess(b["subtitle"][1], b["spinner"][0], h)
        # big screens keep the earlier places: message 48 px below the spinner's centre, title at 13 %
        for h in (768, 1080, 1200, 2160):
            b = boxes(h, rule=rule)
            below = int(h / 2 + h * 25 / 100)
            self.assertEqual(b["message"][0], below + 48, h)
            self.assertEqual(b["title"][0], int(below - h * 12 / 100), h)

    def test_a_message_of_several_lines_moves_the_progress_down(self):
        rule = text_rule()
        for h in range(480, 8641, 7):
            for mh in (40, 48, 72):
                b = boxes(h, mh, rule=rule)
                self.assertEqual(overlaps(b), [], (h, mh, b))
                if h >= 600:
                    self.assertLessEqual(max(e for _, e in b.values()), h, (h, mh, b))

    def test_place_text_uses_the_rule(self):
        s = script()
        m = re.search(r"fun nfua_place_text \(\)\s*\{(.*?)\n\}", s, re.S)
        body = m.group(1)
        self.assertIn("message_y = nfua_message_y(global.below_y, spinner_h);", body)
        self.assertIn("nfua_center_sprite(message_sprite, message_y);", body)
        self.assertIn("nfua_center_sprite(progress_sprite, nfua_progress_y(message_y, nfua_image_height(message_sprite)));",
                      body)
        self.assertIn("title_y = nfua_title_y(global.below_y, spinner_h, global.screen_h);", body)
        self.assertIn("nfua_center_sprite(title_sprite, title_y);", body)
        self.assertIn("nfua_center_sprite(subtitle_sprite, nfua_subtitle_y(title_y));", body)
        self.assertIn("spinner_h = throbber_image[0].GetHeight();", body)
        # every Y the body gives a sprite comes from the rule, none is a hand-made sum
        for call in re.findall(r"nfua_center_sprite\((\w+), (.*)\);", body):
            self.assertRegex(call[1], r"^(message_y|title_y|nfua_\w+\(.*\))$", call)
        self.assertEqual(len(re.findall(r"nfua_center_sprite\(", body)), 4)

    def test_the_spinner_frames_are_the_size_the_rule_assumes(self):
        for n in sorted(f for f in os.listdir(THEME) if f.startswith("throbber-")):
            data = read(os.path.join(THEME, n), "rb")
            self.assertEqual(int.from_bytes(data[20:24], "big"), SPINNER_H, n)

    def test_the_old_shared_y_is_caught(self):
        # the earlier script put the message and the progress both at below_y + 48: the check sees it
        shared = text_rule(script().replace("return message_y + line_h + 8;", "return message_y;"))
        self.assertIn(("message", "progress"), overlaps(boxes(1080, rule=shared)))
        unraised = text_rule(script().replace("        top = highest;\n", "        top = top;\n"))
        self.assertTrue(overlaps(boxes(480, rule=unraised)))


class Files(unittest.TestCase):
    def sums(self):
        out = {}
        for line in read(os.path.join(SOURCE, "SOURCE.sha256")).splitlines():
            h, name = line.split()
            out[name] = h
        return out

    def test_source_art_matches_its_checksums(self):
        sums = self.sums()
        self.assertEqual(sorted(sums), ["boot-logo_200.png", "boot-logo_270.png", "boot-logo_400.png"])
        for name, h in sums.items():
            self.assertEqual(hashlib.sha256(read(os.path.join(SOURCE, name), "rb")).hexdigest(), h, name)

    def test_theme_logos_are_byte_copies_of_the_source(self):
        sums = self.sums()
        logos = sorted(n for n in os.listdir(THEME) if n.startswith("logo-"))
        self.assertEqual(logos, ["logo-200.png", "logo-270.png"])
        for n in logos:
            px = n[5:-4]
            self.assertEqual(hashlib.sha256(read(os.path.join(THEME, n), "rb")).hexdigest(),
                             sums["boot-logo_%s.png" % px], n)
            data = read(os.path.join(THEME, n), "rb")
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
            self.assertEqual((w, h), (int(px), int(px)), n)

    def test_the_theme_folder_is_sound(self):
        self.assertEqual(install.check_theme(), [])

    def test_spinner_pictures_match_their_checksums(self):
        sums = {}
        for line in read(os.path.join(SPINNER, "SOURCE.sha256")).splitlines():
            h, name = line.split()
            sums[name] = h
        pngs = sorted(n for n in os.listdir(SPINNER) if n.endswith(".png"))
        self.assertEqual(sorted(sums), pngs)
        self.assertEqual(len(pngs), 63)
        for name, h in sums.items():
            self.assertEqual(hashlib.sha256(read(os.path.join(SPINNER, name), "rb")).hexdigest(), h, name)
        self.assertEqual(sorted(os.listdir(SPINNER)), sorted(pngs + ["SOURCE.sha256", "SOURCE.txt"]))

    def test_spinner_licence_note_is_one_the_release_check_reads(self):
        # nfua-shell licences.py: a folder with a SOURCE.txt that has a "Licence:" line records its
        # licence from that line; the first line becomes the copyright holder / comment
        text = read(os.path.join(SPINNER, "SOURCE.txt"))
        self.assertRegex(text, r"(?m)^Licence: CC0-1\.0$")
        self.assertTrue(text.splitlines()[0].startswith("Copyright 2026 NoobFromUA OS:"))
        self.assertNotRegex(read(os.path.join(SOURCE, "SOURCE.txt")), r"(?mi)^\s*licen[cs]e\s*:")  # NFUA art, not third-party

    def test_the_parts_hold_only_their_own_files(self):
        self.assertEqual(sorted(os.listdir(os.path.join(REPO, "theme", "nfua"))), ["nfua.plymouth", "nfua.script"])
        self.assertEqual(sorted(os.listdir(os.path.join(REPO, "theme"))), ["nfua", "spinner"])
        self.assertFalse([n for n in os.listdir(SOURCE) if n.endswith(".png") and not n.startswith("boot-logo_")])

    def test_the_put_together_theme_matches_its_parts_and_keeps_logo_and_code(self):
        """The assembled theme has all 67 files matching theme/nfua, artwork, and theme/spinner; the
        code and boot logos remain byte for byte identical to BASELINE (needs git)."""
        got = {n: read(os.path.join(THEME, n), "rb") for n in os.listdir(THEME)}
        self.assertEqual(len(got), 67)
        for n in ("nfua.plymouth", "nfua.script"):
            self.assertEqual(got[n], read(os.path.join(REPO, "theme", "nfua", n), "rb"), n)
        for px in ("200", "270"):
            self.assertEqual(got["logo-%s.png" % px], read(os.path.join(SOURCE, "boot-logo_%s.png" % px), "rb"), px)
        for n in sorted(f for f in os.listdir(SPINNER) if f.endswith(".png")):
            self.assertEqual(got[n], read(os.path.join(SPINNER, n), "rb"), n)
        try:
            r = subprocess.run(["git", "-C", REPO, "archive", "--format=tar", BASELINE, "theme/nfua"],
                               capture_output=True)
        except OSError:
            r = None
        if r is None or r.returncode != 0:
            self.skipTest("NOT TESTED: no git history of %s here" % BASELINE)
        want = {}
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tf:
            for m in tf.getmembers():
                if m.isfile():
                    want[os.path.basename(m.name)] = tf.extractfile(m).read()
        for n in ("nfua.plymouth", "nfua.script", "logo-200.png", "logo-270.png"):
            self.assertEqual(got[n], want[n], n)

    def test_the_old_two_step_files_are_gone(self):
        names = set(os.listdir(THEME))
        for gone in ("watermark.png", "keymap-render.png", "keyboard.png", "capslock.png"):
            self.assertNotIn(gone, names)
        self.assertFalse([n for n in names if n.startswith("animation-")])

    def test_plymouth_file(self):
        text = read(os.path.join(THEME, "nfua.plymouth"))
        self.assertIn("ModuleName=script", text.splitlines())
        self.assertIn("ImageDir=/usr/share/plymouth/themes/nfua", text.splitlines())
        self.assertIn("ScriptFile=/usr/share/plymouth/themes/nfua/nfua.script", text.splitlines())
        self.assertNotIn("two-step", text)

    def test_spinner_frames(self):
        n = int(re.search(r"^THROBBER_FRAMES = (\d+);", script(), re.M).group(1))
        frames = sorted(f for f in os.listdir(THEME) if f.startswith("throbber-"))
        self.assertEqual(frames, ["throbber-%04d.png" % i for i in range(1, n + 1)])

    def test_check_finds_problems(self):
        import shutil
        import tempfile
        d = tempfile.mkdtemp(prefix="nfua-boot-splash-check-")
        try:
            t = os.path.join(d, "nfua")
            shutil.copytree(THEME, t)
            self.assertEqual(install.check_theme(t), [])
            os.remove(os.path.join(t, "logo-270.png"))
            with open(os.path.join(t, "extra.png"), "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n")
            with open(os.path.join(t, "notes.txt"), "w") as f:
                f.write("x")
            os.symlink("/etc/passwd", os.path.join(t, "lock2.png"))
            with open(os.path.join(t, "bullet.png"), "wb") as f:
                f.write(b"GIF89a")
            bad = "\n".join(install.check_theme(t))
            for want in ("logo-270.png, which is not in the theme", "extra.png is in the theme but",
                         "notes.txt: unexpected file", "lock2.png: not a regular file", "bullet.png: not a PNG"):
                self.assertIn(want, bad)
        finally:
            shutil.rmtree(d)


class ScriptShape(unittest.TestCase):
    """What can be checked without plymouthd: balanced brackets, statement ends, and that every API name
    the script calls is one the installed script module knows."""

    def code(self):
        return "\n".join(l.split("#", 1)[0] if not l.lstrip().startswith("#") else "" for l in script().splitlines())

    def test_brackets_balance(self):
        c = re.sub(r'"[^"]*"', '""', self.code())
        for o, cl in ("()", "{}", "[]"):
            depth = 0
            for ch in c:
                depth += (ch == o) - (ch == cl)
                self.assertGreaterEqual(depth, 0, o + cl)
            self.assertEqual(depth, 0, o + cl)

    def test_statements_end(self):
        open_call = False
        for line in self.code().splitlines():
            s = line.strip()
            if not s or s in ("{", "}", "else") or re.match(r"^(fun|if|while) ", s):
                continue
            if open_call or s.count("(") > s.count(")"):
                open_call = s.count("(") > s.count(")") or (open_call and not s.endswith(";"))
                continue
            self.assertTrue(s.endswith(";"), s)

    def test_no_constructs_left_out_for_safety(self):
        c = self.code()
        self.assertNotIn("for (", c)          # while loops only
        self.assertNotIn("++", c)

    def test_api_names_exist_in_the_installed_module(self):
        if not os.path.exists(SCRIPT_SO):
            self.skipTest("no Plymouth script module on this computer")
        data = read(SCRIPT_SO, "rb")
        c = self.code()
        names = set(re.findall(r"\b(?:Plymouth|Window|Math|Image)\.([A-Z]\w+)", c))
        names |= set(re.findall(r"\.(Set\w+|Get\w+|Scale)\(", c))
        self.assertTrue(names)
        for n in sorted(names):
            self.assertIn(n.encode(), data, n)


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import runner
    sys.exit(runner.run())
