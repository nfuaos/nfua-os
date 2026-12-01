#!/usr/bin/python3
"""0.2.9: nfua_common.i18n on a fake app: extract -> po -> compile -> load in Ukrainian; plurals,
context, the language pin, the check for texts not in _(). No display."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import gettext
import os
import shutil
import subprocess
import sys
import tempfile

from nfua_common import i18n  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("i18n")
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
BASE = os.path.join(os.environ.get("XDG_CACHE_HOME") or "/nonexistent", "i18n-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="i18n-", dir=BASE)
APP = os.path.join(TMP, "nfua-demo")

CODE = '''from nfua_common import i18n
tr = i18n.domain("nfua-demo", base=APP_DIR)
_, ngettext, pgettext, npgettext = tr.gettext, tr.ngettext, tr.pgettext, tr.npgettext
KINDS = [i18n.N_("Daily"), i18n.N_("Weekdays")]
label.setText(_("Alarms"))
status.setText(ngettext("%d alarm", "%d alarms", n) % n)
menu.addAction(pgettext("menu", "Open"))
files.setText(npgettext("files", "%d file", "%d files", n) % n)
note.setText(_("Line one\\nLine \\"two\\""))
'''
BAD = '''label.setText("Not wrapped")
win.setWindowTitle(_("Wrapped"))
box = QPushButton("Click me")
box.setToolTip(f"Hello {name}")
icon.setText("ok.png")
w.setStyleSheet("QLabel { color:#fff; }")
x.setText("Raw on purpose")   # i18n: ok (a test fixture)
QMessageBox.warning(self, "Title here", _("Body"))
tabs.addTab(page, "Settings")
combo.addItem("12")
'''

UK = r'''msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\n"
"Plural-Forms: nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);\n"

msgid "Alarms"
msgstr "Будильники"

msgid "%d alarm"
msgid_plural "%d alarms"
msgstr[0] "%d будильник"
msgstr[1] "%d будильники"
msgstr[2] "%d будильників"

msgctxt "menu"
msgid "Open"
msgstr "Відкрити"

msgid "Open"
msgstr "Відкриття"

msgid "Daily"
msgstr "Щодня"

#, fuzzy
msgid "Weekdays"
msgstr "Будні (не перевірено)"

msgid "Line one\nLine \"two\""
msgstr "Рядок один\n"
"Рядок \"два\""
'''


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def test_languages():
    L = i18n.languages
    t.eq(L({"LANGUAGE": "uk_UA:en", "LANG": "en_US.UTF-8"}), ["uk_UA", "uk", "en"], "LANGUAGE first: uk_UA, uk, then en")
    t.eq(L({"LANG": "uk_UA.UTF-8"}), ["uk_UA", "uk"], "LANG when nothing else")
    t.eq(L({"LC_MESSAGES": "de_DE.UTF-8", "LANG": "uk_UA.UTF-8"}), ["de_DE", "de"], "LC_MESSAGES over LANG")
    t.eq(L({"LANG": "en_US.UTF-8"}), [], "English: the source texts")
    t.eq(L({"LANG": "C.UTF-8"}), [], "C: the source texts")
    t.eq(L({"NFUA_LANGUAGE": "uk", "LANGUAGE": "de"}), ["uk"], "$NFUA_LANGUAGE pins it")
    t.eq(L({"LANGUAGE": "sr@latin:uk"}), ["sr", "uk"], "a @modifier is dropped")
    t.eq((i18n.language({"LANG": "uk_UA.UTF-8"}), i18n.language({})), ("uk_UA", "en"), "language()")
    t.eq((i18n.direction({"LANG": "ar_EG.UTF-8"}), i18n.direction({"LANG": "he_IL"}), i18n.direction({"LANG": "uk_UA"})),
         ("rtl", "rtl", "ltr"), "direction(): Arabic and Hebrew right to left")
    t.eq(os.environ.get("NFUA_LANGUAGE"), "en", "the harness pins NFUA_LANGUAGE=en (suites see English)")


def test_extract_compile():
    w(os.path.join(APP, "nfua_demo", "ui.py"), CODE)
    w(os.path.join(APP, "tests", "test_x.py"), 'label.setText(_("Only in a test"))\n')
    pot, n = i18n.extract(APP, "nfua-demo")
    t.eq((pot, n), (os.path.join(APP, "po", "nfua-demo.pot"), 7), "extract: po/<domain>.pot, every marked string once (tests left out)")
    text = open(pot, encoding="utf-8").read()
    for part in ('msgid "Alarms"', 'msgid_plural "%d alarms"', 'msgctxt "menu"', "#: nfua_demo/ui.py:5", '"Line one\\n"\n"Line \\"two\\""',
                 "#, python-format", 'msgid "Daily"'):
        t.ok(part in text, "...the template holds %s" % part.split("\n")[0])
    t.ok("Only in a test" not in text, "...nothing from tests/")
    entries = i18n.parse_po(text)
    t.eq(entries.get((None, "")) is not None and len(entries), 1, "the empty template parses (header only: nothing translated)")
    w(os.path.join(APP, "po", "uk.po"), UK)
    got = i18n.compile_all(APP, "nfua-demo")
    mo = os.path.join(APP, "locale", "uk", "LC_MESSAGES", "nfua-demo.mo")
    t.eq([(lang, p) for lang, p, _n in got], [("uk", mo)], "compile: po/uk.po -> locale/uk/LC_MESSAGES/nfua-demo.mo")
    with open(mo, "rb") as f:
        g = gettext.GNUTranslations(f)
    t.eq(g.gettext("Alarms"), "Будильники", "Python's own gettext reads the file")
    msgfmt = shutil.which("msgfmt")
    if msgfmt:
        ref = os.path.join(TMP, "ref.mo")
        subprocess.run([msgfmt, "-o", ref, os.path.join(APP, "po", "uk.po")], check=True)
        with open(ref, "rb") as f:
            r = gettext.GNUTranslations(f)
        same = all(getattr(g, m)(*a) == getattr(r, m)(*a) for m, a in (
            ("gettext", ("Alarms",)), ("ngettext", ("%d alarm", "%d alarms", 5)), ("pgettext", ("menu", "Open")),
            ("gettext", ("Weekdays",)), ("gettext", ("Line one\nLine \"two\"",))))
        t.ok(same, "...and answers like GNU msgfmt's file")


def test_domain():
    d = i18n.Domain("nfua-demo", base=APP, languages_=["uk_UA", "uk"])
    t.eq((d.language, d.file), ("uk", os.path.join(APP, "locale", "uk", "LC_MESSAGES", "nfua-demo.mo")), "Domain: uk_UA falls back to uk")
    t.eq(d.gettext("Alarms"), "Будильники", "_()")
    t.eq([d.ngettext("%d alarm", "%d alarms", n) % n for n in (1, 3, 5, 21)],
         ["1 будильник", "3 будильники", "5 будильників", "21 будильник"], "ngettext with Ukrainian's three plural forms")
    t.eq((d.pgettext("menu", "Open"), d.gettext("Open")), ("Відкрити", "Відкриття"), "pgettext: the context picks the entry")
    t.eq(d.gettext("Weekdays"), "Weekdays", "a fuzzy entry is not used")
    t.eq(d.gettext("Line one\nLine \"two\""), "Рядок один\nРядок \"два\"", "multi-line and quotes")
    t.eq(d.gettext("Not in the catalog"), "Not in the catalog", "missing entry: the English text")
    t.eq(d.npgettext("files", "%d file", "%d files", 2) % 2, "2 files", "npgettext without an entry: English plural")
    t.eq((d.lookup("QPushButton", "Alarms"), d.lookup("menu", "Open"), d.lookup(None, "nope"), d.lookup(None, "%d alarm", n=5)),
         ("Будильники", "Відкрити", None, "%d будильників"), "lookup() for Qt: context, then the plain entry; None when absent")
    e = i18n.Domain("nfua-demo", base=APP, languages_=["de"])
    t.eq((e.language, e.file, e.gettext("Alarms")), ("en", None, "Alarms"), "a language without a catalog: English, no error")
    os.environ["NFUA_LANGUAGE"] = "uk"
    try:
        t.eq(i18n.domain("nfua-demo", base=APP).gettext("Alarms"), "Будильники", "domain() follows the pin")
    finally:
        os.environ["NFUA_LANGUAGE"] = "en"
    t.eq(i18n.domain("nfua-demo", base=APP).gettext("Alarms"), "Alarms", "...and English under the harness's pin")
    t.eq(i18n.N_("x"), "x", "N_ marks only")
    w(os.path.join(TMP, "broken", "locale", "uk", "LC_MESSAGES", "x.mo"), "not a catalog")
    t.eq(i18n.Domain("x", base=os.path.join(TMP, "broken"), languages_=["uk"]).gettext("A"), "A", "a broken .mo: English, no crash")


def test_check():
    hits = i18n.unwrapped_source(BAD, "bad.py")
    t.eq([(ln, call, s) for _f, ln, call, s in hits],
         [(1, "setText", "Not wrapped"), (3, "QPushButton", "Click me"), (4, "setToolTip", "Hello "),
          (8, "warning", "Title here"), (9, "addTab", "Settings")],
         "check: plain texts handed to visible-text calls; not file names, style sheets, numbers, _() or 'i18n: ok' lines",
         hits)
    w(os.path.join(APP, "nfua_demo", "bad.py"), BAD)
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "nfua_common.i18n", "check", APP], capture_output=True, text=True, env=env, timeout=30)
    t.ok(r.returncode == 1 and "5 visible text(s) not in _()" in r.stdout, "python3 -m nfua_common.i18n check: exit 1 and the list", r.stdout[-300:])
    os.remove(os.path.join(APP, "nfua_demo", "bad.py"))
    r = subprocess.run([sys.executable, "-m", "nfua_common.i18n", "check", APP], capture_output=True, text=True, env=env, timeout=30)
    t.eq(r.returncode, 0, "...exit 0 when every text is wrapped")
    from nfua_common import brand
    rep = brand.scan_paths(ROOT, ["nfua_common/i18n.py", "nfua_common/qt/i18n.py"])
    t.eq([(h["file"], h["line"], h["term"]) for h in rep["hits"]], [], "no brand words")


for fn in (test_languages, test_extract_compile, test_domain, test_check):
    t.section(fn)
rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
sys.exit(rc)
