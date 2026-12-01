"""Shared helpers for the Notepad tests: a fenced sandbox and the test corpus.

Every file the tests write lives under SANDBOX (~/.cache/nfua-notepad-tests) or inside one
temporary folder on an NTFS drive; ``fenced()`` refuses any other path."""

import os
import random
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# HOME is the throwaway one set by run_all.sh; refuse to run on the real HOME.
if not os.environ.get("NFUA_NOTEPAD_REAL_HOME_OK") and os.path.realpath(os.path.expanduser("~")) == os.path.realpath(__import__("pwd").getpwuid(os.getuid()).pw_dir):
    sys.exit("tests must run through tests/run_all.sh (throwaway HOME), not on the real HOME")
SANDBOX = os.path.join(os.path.expanduser("~/.cache"), "nfua-notepad-tests")
# never touch the real session store (~/.local/share/nfua/notepad/sessions) from tests
os.environ["NFUA_NOTEPAD_SESSIONS"] = os.path.join(SANDBOX, "sessions")
_EXTRA_ROOTS = []


def fenced(path):
    p = os.path.realpath(path)
    for root in [SANDBOX] + _EXTRA_ROOTS:
        r = os.path.realpath(root)
        if p == r or p.startswith(r + os.sep):
            return path
    raise RuntimeError(f"test tried to touch a path outside the sandbox: {path}")


def add_root(path):
    _EXTRA_ROOTS.append(path)


def fresh_dir(name):
    d = fenced(os.path.join(SANDBOX, name))
    if os.path.isdir(d):
        for dirpath, dirnames, filenames in os.walk(d):
            for n in dirnames:
                os.chmod(os.path.join(dirpath, n), 0o755)
            for n in filenames:
                try:
                    os.chmod(os.path.join(dirpath, n), 0o644)
                except OSError:
                    pass
        shutil.rmtree(d)
    os.makedirs(d)
    return d


def write(path, data):
    fenced(path)
    with open(path, "wb") as f:
        f.write(data)
    return path


UK = ("Я йшов вулицею і думав про те, що завтра буде новий день. Сонце світило яскраво, "
      "а діти гралися біля школи. Їжак сховався під ґанком, бо боявся собаки.")
RU = "Съешь же ещё этих мягких французских булок, да выпей чаю. Широкая электрификация южных губерний."
EN = "The quick brown fox jumps over the lazy dog. 0123456789 {}[]() <tab>\there."
DE = "Grüße aus München! Die Straße ist schön, aber der Bär läuft über die Brücke."
EMOJI = "Emoji 😀👍🏽 and CJK 漢字 and combining é (é)"

EOLS = {"crlf": b"\r\n", "lf": b"\n", "cr": b"\r"}


def corpus(dirpath, big=True):
    """Write the corpus; returns [(path, expected_encoding_key or None, expected_eol or None)]."""
    out = []

    def add(name, data, enc=None, eol=None):
        out.append((write(os.path.join(dirpath, name), data), enc, eol))

    texts = {"uk": UK, "ru": RU, "en": EN, "de": DE, "emoji": EMOJI}
    unicode_encs = [("utf-8", "utf-8", b""), ("utf-8-bom", "utf-8", b"\xef\xbb\xbf"),
                    ("utf-16-le", "utf-16-le", b"\xff\xfe"), ("utf-16-be", "utf-16-be", b"\xfe\xff"),
                    ("utf-32-le", "utf-32-le", b"\xff\xfe\x00\x00"), ("utf-32-be", "utf-32-be", b"\x00\x00\xfe\xff")]
    for key, codec, bom in unicode_encs:
        for tname in ("uk", "emoji", "en"):
            for ename, eol in EOLS.items():
                lines = [texts[tname], texts["en"], "", texts[tname][::-1]]
                body = eol.decode().join(lines).encode(codec)
                add(f"{key}_{tname}_{ename}.txt", bom + body, key, eol.decode())
                add(f"{key}_{tname}_{ename}_trailing.txt", bom + body + eol.decode().encode(codec), key, eol.decode())
    # UTF-16 without BOM (ASCII text)
    add("utf-16-le-nobom.txt", ("plain ascii text\r\n" * 20).encode("utf-16-le"), "utf-16-le-nobom", "\r\n")
    add("utf-16-be-nobom.txt", ("plain ascii text\n" * 20).encode("utf-16-be"), "utf-16-be-nobom", "\n")
    # legacy encodings
    for key, codec, tname in [("cp1251", "cp1251", "uk"), ("cp1251", "cp1251", "ru"), ("koi8-u", "koi8_u", "uk"),
                              ("koi8-u", "koi8_u", "ru"), ("cp866", "cp866", "ru"), ("cp1125", "cp1125", "uk"),
                              ("cp1252", "cp1252", "de")]:
        for ename, eol in EOLS.items():
            body = eol.decode().join([texts[tname], "Line two: " + texts[tname][:40], ""]).encode(codec)
            add(f"{key}_{tname}_{ename}.txt", body, key, eol.decode())
    # odd shapes
    add("empty.txt", b"", "utf-8", None)
    add("bom_only.txt", b"\xef\xbb\xbf", "utf-8-bom", None)
    add("utf16_bom_only.txt", b"\xff\xfe", "utf-16-le", None)
    add("newline_only.txt", b"\n", "utf-8", "\n")
    add("crlf_only.txt", b"\r\n", "utf-8", "\r\n")
    add("cr_only.txt", b"\r\r\r", "utf-8", "\r")
    add("mixed_eols.txt", b"one\r\ntwo\nthree\rfour\r\n\n\r\rfive", "utf-8", None)
    add("cr_before_lf_split.txt", b"a\r" + b"\n" * 3 + b"b\r\r\n", "utf-8", None)
    add("tabs_and_controls.txt", b"a\tb\x0cc\x0bd\x1be[0m\x07bell\n", "utf-8", "\n")
    add("unicode_separators.txt", "line sep para\x85nel\n".encode("utf-8"), "utf-8", "\n")
    add("invalid_utf8_mostly.txt", (UK * 30).encode() + b"\xff\xfe\xc3" + (UK * 30).encode() + b"\xe2\x82",
        "utf-8", None)
    add("utf16_odd_length.txt", b"\xff\xfe" + "abc".encode("utf-16-le") + b"\x00", "utf-16-le", None)
    add("utf16_lone_surrogate.txt", b"\xff\xfe" + "ab".encode("utf-16-le") + b"\x00\xd8" + "cd".encode("utf-16-le"),
        "utf-16-le", None)
    add("cp1251_undefined_byte.txt", "Привіт ".encode("cp1251") + b"\x98" + " світ".encode("cp1251"), "cp1251", None)
    add("no_final_newline.txt", b"last line without newline", "utf-8", None)
    add("dot_log.txt", b".LOG\r\nentry one\r\n", "utf-8", "\r\n")
    # binary
    rnd = random.Random(7)
    add("binary_random.bin", bytes(rnd.randrange(256) for _ in range(70000)), None, None)
    add("binary_elf.bin", b"\x7fELF\x02\x01\x01\x00" + bytes(rnd.randrange(256) for _ in range(5000)), None, None)
    add("binary_png.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(256)) * 20, None, None)
    add("text_with_nul.txt", b"hello\x00world\n" * 100, None, None)
    # long lines
    long_line = ("lorem ipsum, dolor; sit amet " * 40000).encode()          # ~1.1 MB, one line
    add("long_line_1mb.txt", long_line, "utf-8", None)
    add("long_line_nospace.txt", b"x" * 300000 + b"\n" + b"y" * 9000, "utf-8", "\n")
    if big:
        rnd2 = random.Random(11)
        words = "lorem ipsum dolor sit amet привіт світ тест файл consectetur".split()
        parts = []
        n = 0
        while n < 105 * 1024 * 1024:
            line = " ".join(rnd2.choice(words) for _ in range(rnd2.randint(3, 14))) + "\r\n"
            b = line.encode()
            parts.append(b)
            n += len(b)
        add("huge_105mb.txt", b"".join(parts), "utf-8", "\r\n")
        add("long_line_20mb.txt", (UK + " ").encode() * (20 * 1024 * 1024 // len((UK + " ").encode())), "utf-8", None)
    return out


def display():
    """The private hidden screen the harness (nfua_common ``nfua_hidden``) gives this run.  Refuses
    to run without one and never accepts the real desktop."""
    d = os.environ.get("DISPLAY", "")
    if d in ("", ":0", ":0.0", ":"):
        raise SystemExit("this test needs a private hidden screen: run it through tests/run_all.sh "
                         "(nfua_hidden), not directly (DISPLAY=%r)" % d)
    return d
