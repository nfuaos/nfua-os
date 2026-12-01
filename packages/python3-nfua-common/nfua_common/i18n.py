"""Translations (0.2.9): one gettext domain per app, the user's language from the session.

    from nfua_common import i18n
    tr = i18n.domain("nfua-clock", base=APP_DIR)        # APP_DIR/locale/<lang>/LC_MESSAGES/nfua-clock.mo
    _, ngettext, pgettext = tr.gettext, tr.ngettext, tr.pgettext
    label.setText(_("Alarms"))
    status.setText(ngettext("%d alarm", "%d alarms", n) % n)
    menu.addAction(pgettext("menu", "Open"))            # the same English word, another meaning elsewhere
    ITEMS = [i18n.N_("Daily"), i18n.N_("Weekdays")]       # marked for extraction, translated where shown: _(x)

The language: `$NFUA_LANGUAGE` (a pin: "uk" or "uk:en"; the test harnesses set "en"), else
gettext's own order: LANGUAGE, LC_ALL, LC_MESSAGES, LANG ("C" / "POSIX" = English). It is
read when the domain is made: a change applies at the next start (no live reload). A missing
catalog = the English source texts, never an error.

Catalogs: `<base>/locale` (an app's own compiled files), `$XDG_DATA_HOME/locale`,
`/usr/local/share/locale`, `/usr/share/locale` (`$NFUA_LOCALEDIR` first, for tests).

Qt: `nfua_common.qt.i18n.install(app, tr)` puts the same catalog behind `tr()` / Qt's own
strings and loads Qt's own `qtbase_<lang>.qm`.

Tools (`python3 -m nfua_common.i18n ...`):
    extract APPDIR --domain NAME [--out APPDIR/po/NAME.pot]     strings in _() / ngettext / pgettext / npgettext / N_
    compile APPDIR --domain NAME                                po/<lang>.po -> locale/<lang>/LC_MESSAGES/NAME.mo
    check APPDIR                                                visible texts not wrapped in _() (exit 1 with hits)
Install: `compile` at install time (installer step); the .mo files are build output, not in git.

Right-to-left (Arabic, Hebrew, Persian, Urdu ...): `direction()` says "rtl"; apps are not
mirrored yet (noted for later: qt.i18n.install sets the layout direction when asked).
"""
import ast
import gettext as _gettext
import io
import os
import re
import struct
import sys
import time

ENV_PIN = "NFUA_LANGUAGE"
ENV_DIR = "NFUA_LOCALEDIR"
RTL = {"ar", "fa", "he", "iw", "ur", "ps", "yi", "dv", "ug", "ckb", "sd"}


def N_(text):
    """Mark TEXT for extraction without translating it here (translate where it is shown)."""
    return text


def languages(environ=None):
    """The user's languages, best first, as gettext tries them: ["uk_UA", "uk"] ... ;
    [] = English (the source texts)."""
    env = os.environ if environ is None else environ
    raw = env.get(ENV_PIN)
    if not raw:
        for k in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
            if env.get(k):
                raw = env[k]
                break
    out = []
    for part in (raw or "").split(":"):
        name = part.split(".")[0].split("@")[0].strip()
        if not name or name in ("C", "POSIX"):
            continue
        for cand in (name, name.split("_")[0]):
            if cand not in out:
                out.append(cand)
    if out and out[0] in ("en", "en_US"):
        return []
    return out


def language(environ=None):
    """The first language ("uk", "de_DE" ...), "en" for the source texts."""
    langs = languages(environ)
    return langs[0] if langs else "en"


def direction(environ=None):
    """"rtl" for a right-to-left language, else "ltr" (apps are not mirrored yet)."""
    return "rtl" if language(environ).split("_")[0] in RTL else "ltr"


def locale_dirs(base=None):
    out = []
    if os.environ.get(ENV_DIR):
        out.append(os.environ[ENV_DIR])
    if base:
        out.append(os.path.join(base, "locale"))
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    out += [os.path.join(data, "locale"), "/usr/local/share/locale", "/usr/share/locale"]
    return out


class Domain:
    """The catalog of one app in the user's language. `.gettext`, `.ngettext`, `.pgettext`,
    `.npgettext`; `.language` (what was found, "en" = none), `.file` (the .mo or None)."""

    def __init__(self, name, base=None, languages_=None):
        self.name = name
        langs = list(languages_) if languages_ is not None else languages()
        self.trans, self.file, self.language = _gettext.NullTranslations(), None, "en"
        for lang in langs:
            for d in locale_dirs(base):
                mo = os.path.join(d, lang, "LC_MESSAGES", name + ".mo")
                if os.path.isfile(mo):
                    try:
                        with open(mo, "rb") as f:
                            self.trans = _gettext.GNUTranslations(f)
                        self.file, self.language = mo, lang
                    except (OSError, struct.error, ValueError, UnicodeDecodeError):
                        continue
                    break
            if self.file:
                break
        self.gettext = self.trans.gettext
        self.ngettext = self.trans.ngettext
        self.pgettext = self.trans.pgettext
        self.npgettext = self.trans.npgettext

    def lookup(self, context, text, plural=None, n=-1):
        """For Qt's translator: None when the catalog has no entry (Qt keeps its own text)."""
        if not self.file:
            return None
        cat = getattr(self.trans, "_catalog", {})
        keys = (["%s\x04%s" % (context, text)] if context else []) + [text]      # Qt's context = a class name: also the plain entry
        for key in keys:
            v = cat.get((key, self.trans.plural(n))) if n >= 0 else (cat.get(key) or cat.get((key, 0)))
            if v:
                return v
        return None


_domains = {}


def domain(name, base=None):
    """The Domain of app NAME (cached per name and base)."""
    key = (name, base, tuple(languages()))
    if key not in _domains:
        _domains[key] = Domain(name, base)
    return _domains[key]


# ------------------------------------------------------------------------------ extract
KEYWORDS = {"_": ("msgid",), "gettext": ("msgid",), "N_": ("msgid",), "ngettext": ("msgid", "plural"),
            "pgettext": ("ctx", "msgid"), "npgettext": ("ctx", "msgid", "plural")}


def _name(func):
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def extract_source(text, filename="<text>"):
    """[(ctx, msgid, plural, "file:line")] of the marked strings in Python TEXT."""
    try:
        tree = ast.parse(text, filename)
    except SyntaxError:
        return []
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        spec = KEYWORDS.get(_name(node.func))
        if not spec or len(node.args) < len(spec):
            continue
        vals = {}
        for role, arg in zip(spec, node.args):
            if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                vals = None
                break
            vals[role] = arg.value
        if vals:
            out.append((vals.get("ctx"), vals["msgid"], vals.get("plural"), "%s:%d" % (filename, node.lineno)))
    return out


def _py_files(root):
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in (".git", "__pycache__", "tests", "venv", ".venv", "node_modules", "locale", "po"))
        for f in sorted(files):
            if f.endswith(".py"):
                yield os.path.join(d, f)


def _po_str(s):
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t")
    if "\n" in s:
        parts = s.split("\n")
        lines = [p + "\\n" for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])
        return '""\n' + "\n".join('"%s"' % x for x in lines)
    return '"%s"' % s


def extract(root, domain_name, out=None):
    """Write the template APPDIR/po/<domain>.pot (or OUT) of every marked string in the app's
    Python files (tests left out). Returns (path, number of entries)."""
    entries = {}
    for p in _py_files(root):
        with open(p, encoding="utf-8", errors="replace") as f:
            src = f.read()
        for ctx, msgid, plural, where in extract_source(src, os.path.relpath(p, root)):
            e = entries.setdefault((ctx, msgid), {"plural": plural, "where": []})
            e["where"].append(where)
            e["plural"] = e["plural"] or plural
    out = out or os.path.join(root, "po", domain_name + ".pot")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    buf = io.StringIO()
    buf.write('# Template of %s. Copy to <lang>.po, translate, then compile.\nmsgid ""\nmsgstr ""\n'
              '"Project-Id-Version: %s\\n"\n"POT-Creation-Date: %s\\n"\n"MIME-Version: 1.0\\n"\n'
              '"Content-Type: text/plain; charset=UTF-8\\n"\n"Content-Transfer-Encoding: 8bit\\n"\n'
              '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n' % (domain_name, domain_name, time.strftime("%Y-%m-%d %H:%M%z")))
    for (ctx, msgid), e in sorted(entries.items(), key=lambda kv: (kv[1]["where"][0], kv[0][1])):
        buf.write("\n#: %s\n" % " ".join(e["where"]))
        if "%" in msgid:
            buf.write("#, python-format\n")
        if ctx is not None:
            buf.write("msgctxt %s\n" % _po_str(ctx))
        buf.write("msgid %s\n" % _po_str(msgid))
        if e["plural"]:
            buf.write("msgid_plural %s\nmsgstr[0] \"\"\nmsgstr[1] \"\"\n" % _po_str(e["plural"]))
        else:
            buf.write('msgstr ""\n')
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(buf.getvalue())
    os.replace(tmp, out)
    return out, len(entries)


# ------------------------------------------------------------------------------ compile (msgfmt)
def _unquote(s):
    s = s.strip()
    if not (s.startswith('"') and s.endswith('"')):
        raise ValueError("not a quoted string: %r" % s)
    return ast.literal_eval(s)


def parse_po(text):
    """{(ctx, msgid): msgstr or [plural forms]} of a .po file (fuzzy and empty entries left out;
    the header kept under (None, ""))."""
    out, cur, key, fuzzy = {}, {}, None, False

    def flush():
        nonlocal cur, fuzzy
        if "msgid" in cur and not fuzzy:
            ctx, mid = cur.get("msgctxt"), cur["msgid"]
            if "msgid_plural" in cur:
                forms = [cur.get("msgstr[%d]" % i, "") for i in range(10) if "msgstr[%d]" % i in cur]
                if any(forms):
                    out[(ctx, mid)] = (cur["msgid_plural"], forms)
            elif cur.get("msgstr") or mid == "":
                out[(ctx, mid)] = cur.get("msgstr", "")
        cur, fuzzy = {}, False

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            if line.startswith("#,") and "fuzzy" in line:
                if "msgid" in cur:
                    flush()
                fuzzy = True
            continue
        m = re.match(r"(msgctxt|msgid_plural|msgid|msgstr(?:\[\d+\])?)\s+(.*)$", line)
        if m:
            if m.group(1) in ("msgctxt",) or (m.group(1) == "msgid" and "msgid" in cur):
                if "msgid" in cur:
                    keep = fuzzy
                    flush()
                    fuzzy = keep if m.group(1) == "msgctxt" else False
            key = m.group(1)
            cur[key] = _unquote(m.group(2))
        elif line.startswith('"') and key:
            cur[key] += _unquote(line)
    flush()
    return out


def write_mo(entries, path):
    """A GNU .mo file of ENTRIES (parse_po's form)."""
    pairs = []
    for (ctx, mid), val in entries.items():
        k = ("%s\x04%s" % (ctx, mid)) if ctx is not None else mid
        if isinstance(val, tuple):
            k = k + "\x00" + val[0]
            v = "\x00".join(val[1])
        else:
            v = val
        pairs.append((k.encode("utf-8"), v.encode("utf-8")))
    pairs.sort()
    n = len(pairs)
    ko, vo = 7 * 4, 7 * 4 + n * 8
    start = vo + n * 8
    kdata, vdata, kt, vt = b"", b"", [], []
    for k, v in pairs:
        kt.append((len(k), start + len(kdata)))
        kdata += k + b"\x00"
    vstart = start + len(kdata)
    for k, v in pairs:
        vt.append((len(v), vstart + len(vdata)))
        vdata += v + b"\x00"
    out = struct.pack("<7I", 0x950412de, 0, n, ko, vo, 0, 0)
    out += b"".join(struct.pack("<2I", *x) for x in kt) + b"".join(struct.pack("<2I", *x) for x in vt) + kdata + vdata
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(out)
    os.replace(tmp, path)
    return path


def compile_all(root, domain_name, dest=None):
    """po/<lang>.po -> <dest or root>/locale/<lang>/LC_MESSAGES/<domain>.mo for every
    translation of the app. Returns [(lang, path, entries)]. Run at install."""
    po = os.path.join(root, "po")
    out = []
    for f in sorted(os.listdir(po)) if os.path.isdir(po) else []:
        if not f.endswith(".po"):
            continue
        lang = f[:-3]
        with open(os.path.join(po, f), encoding="utf-8") as fh:
            entries = parse_po(fh.read())
        mo = os.path.join(dest or root, "locale", lang, "LC_MESSAGES", domain_name + ".mo")
        write_mo(entries, mo)
        out.append((lang, mo, len([k for k in entries if k[1]])))
    return out


# ------------------------------------------------------------------------------ check
# calls whose text argument(s) reach the screen: name -> positions of the visible arguments
VISIBLE = {
    "setText": (0,), "setWindowTitle": (0,), "setToolTip": (0,), "setPlaceholderText": (0,), "setStatusTip": (0,),
    "setWhatsThis": (0,), "setTitle": (0,), "setLabelText": (0,), "setInformativeText": (0,), "setDetailedText": (0,),
    "setPrefix": (0,), "setSuffix": (0,), "setSpecialValueText": (0,), "showMessage": (0,), "setTabText": (1,),
    "setTabToolTip": (1,), "setItemText": (1,), "addTab": (1,), "insertTab": (2,), "addItem": (0,), "addAction": (0,),
    "addMenu": (0,), "setHeaderLabels": (0,), "setHorizontalHeaderLabels": (0,),
    "QLabel": (0,), "QPushButton": (0,), "QCheckBox": (0,), "QRadioButton": (0,), "QGroupBox": (0,), "QAction": (0,),
    "QMenu": (0,), "QToolButton": (), "QCommandLinkButton": (0, 1),
    "information": (1, 2), "warning": (1, 2), "critical": (1, 2), "question": (1, 2), "about": (1, 2),
    "set_label": (0,), "set_title": (0,), "set_tooltip_text": (0,), "set_markup": (0,), "set_placeholder_text": (0,),
}
WRAPPERS = set(KEYWORDS) | {"tr", "translate"}
OK_MARK = "i18n: ok"


def _visible_text(s):
    return bool(re.search(r"[^\W\d_]{2,}", s)) and not re.fullmatch(r"[\w.+-]+\.(png|svg|ico|qss|css|json)|#[0-9a-fA-F]{3,8}|[a-z0-9_.-]+", s)


def unwrapped_source(text, filename="<text>"):
    """[(file, line, call, text)] of plain string literals handed to a visible-text call (Qt or
    GTK) without _() around them. A line with `i18n: ok` is left out."""
    try:
        tree = ast.parse(text, filename)
    except SyntaxError:
        return []
    lines = text.splitlines()
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _name(node.func)
        pos = VISIBLE.get(name)
        if pos is None:
            continue
        args = [node.args[i] for i in pos if i < len(node.args)]
        args += [k.value for k in node.keywords if k.arg in ("text", "label", "title", "tooltip")]
        for a in args:
            lits = []
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                lits = [a]
            elif isinstance(a, (ast.List, ast.Tuple)):
                lits = [x for x in a.elts if isinstance(x, ast.Constant) and isinstance(x.value, str)]
            elif isinstance(a, ast.JoinedStr):
                lits = [a]
            for lit in lits:
                s = lit.value if isinstance(lit, ast.Constant) else "".join(
                    v.value for v in lit.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
                ln = getattr(lit, "lineno", node.lineno)
                if not _visible_text(s) or OK_MARK in (lines[ln - 1] if ln - 1 < len(lines) else ""):
                    continue
                out.append((filename, ln, name, s[:80]))
    return out


def unwrapped(root):
    """unwrapped_source over every Python file of an app (tests left out)."""
    out = []
    for p in _py_files(root):
        with open(p, encoding="utf-8", errors="replace") as f:
            out += unwrapped_source(f.read(), os.path.relpath(p, root))
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python3 -m nfua_common.i18n")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("appdir")
    e.add_argument("--domain", required=True)
    e.add_argument("--out")
    c = sub.add_parser("compile")
    c.add_argument("appdir")
    c.add_argument("--domain", required=True)
    c.add_argument("--dest")
    k = sub.add_parser("check")
    k.add_argument("appdir")
    sub.add_parser("language")
    a = ap.parse_args(argv)
    if a.cmd == "extract":
        p, n = extract(a.appdir, a.domain, a.out)
        print("%s: %d string(s)" % (p, n))
    elif a.cmd == "compile":
        for lang, p, n in compile_all(a.appdir, a.domain, a.dest):
            print("%s: %s (%d)" % (lang, p, n))
    elif a.cmd == "check":
        hits = unwrapped(a.appdir)
        for f, ln, call, s in hits:
            print("%s:%d  %s(%r)" % (f, ln, call, s))
        print("%d visible text(s) not in _()" % len(hits))
        return 1 if hits else 0
    else:
        print("%s %s %s" % (language(), ":".join(languages()) or "-", direction()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
