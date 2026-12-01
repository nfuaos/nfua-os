#!/usr/bin/env python3
"""UI words (audit H-39): no text the taskbar shows (labels, tooltips, menu entries, option help, error
texts, the --keys table) names another vendor's product or font as if it were ours. Reads every string
literal of the program's own .py files (and design/'s mock-up tool) that is not a docstring; comments are
not read. A plain lowercase word for application windows is fine; the capitalised product name, a
product version name, the vendor's name or its UI font is not, except the technical values listed in
ALLOWED (with the reason). The older compat names (the old app-name prefixes) are rebrand phase 4
and do not match here (only a bare version word does). No display, no GTK; reads only the project's files."""
import ast
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)))


CASED = re.compile("W" "indows|W" "INDOWS")
ANY_CASE = re.compile(r"(?<![a-z0-9_.-])w" r"in ?(1[01]|7)(?![a-z0-9_])|micro" r"soft|se" r"goe", re.I)

# (file, exact string): technical values that stay, with the reason
ALLOWED = {}


def strings(path):
    """(line, text) of every string literal that is not a docstring."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    docs = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            b = n.body[0]
            if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) and isinstance(b.value.value, str):
                docs.add(id(b.value))
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            yield n.lineno, n.value


files = sorted(glob.glob(os.path.join(ROOT, "*.py")) + glob.glob(os.path.join(ROOT, "design", "*.py")))
check("the program's own files are found", len(files) > 30, len(files))
hits, used = [], set()
for p in files:
    rel = os.path.relpath(p, ROOT)
    for line, text in strings(p):
        if CASED.search(text) or ANY_CASE.search(text):
            if (rel, text) in ALLOWED:
                used.add((rel, text))
            else:
                hits.append("%s:%d %r" % (rel, line, text[:90]))
check("no UI text names another vendor's product or font", not hits, hits[:10])
check("every allowed technical value is still there (else drop it from ALLOWED)", used == set(ALLOWED),
      sorted(set(ALLOWED) - used))

# X2 (Wave B2): no text of THIS PC in the program (its network device, its home server, its display link):
# the whole source is read, comments and docstrings too (a shipped build is read by people)
PC = re.compile(r"\benp\d+s\d+\b|Home " r"Assistant|\bHDMI\b|\b160 ?Hz\b|/home/[a-z]")
pc = []
for p in files + sorted(glob.glob(os.path.join(ROOT, "*.css"))):
    for n, ln in enumerate(open(p, encoding="utf-8"), 1):
        if PC.search(ln):
            pc.append("%s:%d %s" % (os.path.relpath(p, ROOT), n, ln.strip()[:90]))
check("no text of one particular PC (its network device, home server, display link, home folder)", not pc, pc[:10])

# X2: no font named in the style sheets: the UI font comes by role from the shell (look.font_css)
named = []
for p in sorted(glob.glob(os.path.join(ROOT, "*.css"))):
    for n, ln in enumerate(open(p, encoding="utf-8"), 1):
        if "font-family" in ln:
            named.append("%s:%d %s" % (os.path.basename(p), n, ln.strip()[:80]))
check("the style sheets name no font family (the UI font by role)", not named, named)
sys.path.insert(0, ROOT)
import look  # noqa: E402
fam = look.ui_font()
check("the taskbar's text rule uses the shell's UI font role (%r)" % fam,
      (not fam and look.font_css() == "") or ('font-family: "%s"' % fam in look.font_css() and ".bar" in look.font_css()),
      look.font_css())

# the texts people read through the command line: the --keys table and the error texts
sys.path.insert(0, ROOT)
for k in ("DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS"):
    os.environ.pop(k, None)
import settings  # noqa: E402
bad = [(k, t) for k, t in [(k, settings.describe(k)) for k in settings.SPEC] + list(settings.DOC.items())
       if CASED.search(t) or ANY_CASE.search(t)]
check("--keys table and error texts: plain words only", not bad, bad[:5])
check("an auto size says what it follows", settings.describe("height").startswith("auto (follows the bar's height)"),
      settings.describe("height"))

print("%d passed, %d failed" % (count - fails, fails))
sys.exit(1 if fails else 0)
