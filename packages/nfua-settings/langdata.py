"""Languages and regions of glibc, by name (no Qt, no locale needs to be generated).

    supported()      every UTF-8 locale glibc can generate (/usr/share/i18n/SUPPORTED), as Entry objects
    entry(name)      one Entry ("de_AT", "de_AT.UTF-8", "sr_RS@latin"), or None
    english(name)    'German (Austria)'      native(name)   'Deutsch (Österreich)'
    installed()      the generated UTF-8 locales (nfua_common.fmt.locales(): names without encoding)
    search(text)     Entries whose English name, native name or code contains every word

The names come from the locale source files (/usr/share/i18n/locales/<name>): LC_IDENTIFICATION
`language` / `territory` (English) and LC_ADDRESS `lang_name` / `country_name` (the language's own
words), following `copy "..."` lines; <Uxxxx> escapes are decoded. The English language name drops
a regional adjective when ISO 639 has the plain word ('Austrian German' -> 'German', so the list
reads naturally: German (Austria), German (Germany)). Results are cached in this process and in
~/.cache/nfua/settings/langdata.json (keyed by the SUPPORTED file's time and size).

Test override: $NFUA_SETTINGS_I18N = a folder with SUPPORTED and locales/ (a stand-in glibc).
"""
import json
import os
import re

I18N = "/usr/share/i18n"
ISO639 = "/usr/share/iso-codes/json/iso_639-3.json"
MODIFIERS = {"latin": "Latin", "cyrillic": "Cyrillic", "valencia": "Valencian", "abegede": "Abegede",
             "saaho": "Saho", "devanagari": "Devanagari", "euro": "Euro", "iqtelif": "Iqtelif",
             "hebrew": "Hebrew", "shaw": "Shavian"}
CACHE_VERSION = 2
_cache = {}


def i18n_dir():
    return os.environ.get("NFUA_SETTINGS_I18N") or I18N


class Entry:
    """One locale: name 'de_AT' (or 'sr_RS@latin'), lang 'de', territory 'AT', modifier 'latin' or '',
    codes {'de', 'deu', 'ger'} (ISO 639 codes, for keyboard layouts), english, native."""
    __slots__ = ("name", "lang", "territory", "modifier", "codes", "english", "native", "lang_english",
                 "lang_native", "country_english", "country_native")

    def __init__(self, d):
        for k in self.__slots__:
            setattr(self, k, d.get(k))
        self.codes = set(d.get("codes") or ())

    def as_dict(self):
        out = {k: getattr(self, k) for k in self.__slots__}
        out["codes"] = sorted(self.codes)
        return out

    @property
    def full(self):
        """'de_AT.UTF-8' / 'sr_RS.UTF-8@latin' (the form locale-gen and LANG use)."""
        return "%s_%s.UTF-8%s" % (self.lang, self.territory, ("@" + self.modifier) if self.modifier else "")

    def label(self):
        """'Deutsch (Österreich) — German (Austria)'; one name when both are the same."""
        if not self.native or self.native == self.english:
            return self.english
        return "%s — %s" % (self.native, self.english)


# ------------------------------------------------------------------ parsing the locale source files
_U = re.compile(r"<U([0-9A-Fa-f]{4,8})>")


def _decode(s):
    return _U.sub(lambda m: chr(int(m.group(1), 16)), s or "").strip()


def split_name(name):
    """'sr_RS.UTF-8@latin' -> ('sr', 'RS', 'latin'); 'C' -> ('C', '', '')."""
    name = (name or "").strip()
    mod = ""
    if "@" in name:
        name, mod = name.split("@", 1)
    name = name.split(".")[0]
    lang, _u, terr = name.partition("_")
    return lang, terr, mod


def base(name):
    """'de_AT.UTF-8' -> 'de_AT'; 'sr_RS.UTF-8@latin' -> 'sr_RS@latin'."""
    lang, terr, mod = split_name(name)
    return ("%s_%s" % (lang, terr) if terr else lang) + (("@" + mod) if mod else "")


def _sections(path, seen=None):
    """{SECTION: text} of one source file (comments dropped, continuation lines joined)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            raw = f.read()
    except OSError:
        return {}
    comment, escape = "%", "/"
    m = re.search(r"^comment_char\s+(\S)", raw, re.M)
    if m:
        comment = m.group(1)
    m = re.search(r"^escape_char\s+(\S)", raw, re.M)
    if m:
        escape = m.group(1)
    lines, buf = [], ""
    for line in raw.splitlines():
        if line.lstrip().startswith(comment):
            continue
        if line.endswith(escape) and not line.endswith(escape * 2):
            buf += line[:-1]
            continue
        lines.append(buf + line)
        buf = ""
    out, sect, body = {}, None, []
    for line in lines:
        s = line.strip()
        if re.match(r"^LC_[A-Z]+$", s):
            sect, body = s, []
            continue
        if sect and s == "END " + sect:
            out[sect] = "\n".join(body)
            sect = None
            continue
        if sect:
            body.append(line)
    return out


def _field(name, section, key, depth=0):
    """A string field of a section, following `copy "other"`."""
    if depth > 6:
        return None
    path = os.path.join(i18n_dir(), "locales", name)
    text = _sections(path).get(section)
    if text is None:
        return None
    m = re.search(r'^\s*%s\s+"([^"]*)"' % re.escape(key), text, re.M)
    if m:
        return _decode(m.group(1))
    m = re.search(r'^\s*copy\s+"([^"]+)"', text, re.M)
    if m:
        return _field(m.group(1), section, key, depth + 1)
    return None


def _iso639():
    if "iso" in _cache:
        return _cache["iso"]
    names = {}
    try:
        with open(ISO639, encoding="utf-8") as f:
            for e in json.load(f).get("639-3", []):
                n = re.sub(r"\s*\(.*\)$", "", e.get("name", "")).strip()
                for k in ("alpha_3", "alpha_2"):
                    if e.get(k):
                        names[e[k]] = n
    except (OSError, ValueError):
        pass
    _cache["iso"] = names
    return names


def _lang_english(name, lang):
    g = _field(name, "LC_IDENTIFICATION", "language") or ""
    iso = _iso639().get(lang, "")
    if iso and g and g != iso and g.endswith(" " + iso):
        return iso                                   # 'Austrian German' -> 'German'
    return g or iso or lang


def _make(name):
    lang, terr, mod = split_name(name)
    lab = _field(name, "LC_ADDRESS", "lang_ab") or ""
    term = _field(name, "LC_ADDRESS", "lang_term") or ""
    lib = _field(name, "LC_ADDRESS", "lang_lib") or ""
    ln = _field(name, "LC_ADDRESS", "lang_name") or ""
    cn = _field(name, "LC_ADDRESS", "country_name") or ""
    if lang not in (lab, term, lib) and (lab or term or lib):
        lab = term = lib = ln = cn = ""          # an address block copied from another language (eu_FR)
    codes = sorted({c for c in (lang, lab, term, lib) if c})
    le = _lang_english(name, lang)
    ce = _field(name, "LC_IDENTIFICATION", "territory") or terr
    extra = MODIFIERS.get(mod, mod.capitalize()) if mod else ""
    english = "%s (%s%s)" % (le, ce, (", " + extra) if extra else "") if ce else le
    native = ("%s (%s%s)" % (ln, cn or ce, (", " + extra) if extra else "")) if ln else ""
    return {"name": base(name), "lang": lang, "territory": terr, "modifier": mod, "codes": codes,
            "english": english, "native": native, "lang_english": le, "lang_native": ln,
            "country_english": ce, "country_native": cn}


def _supported_names():
    out = []
    try:
        with open(os.path.join(i18n_dir(), "SUPPORTED"), encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.split()
                if len(p) == 2 and p[1] == "UTF-8" and not p[0].startswith("#"):
                    out.append(base(p[0]))
    except OSError:
        pass
    seen, uniq = set(), []
    for n in out:
        if n not in seen and n not in ("C", "POSIX"):
            seen.add(n)
            uniq.append(n)
    return uniq


def _cache_file():
    home = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(home, "nfua", "settings", "langdata.json")


def _signature():
    try:
        st = os.stat(os.path.join(i18n_dir(), "SUPPORTED"))
        return [CACHE_VERSION, i18n_dir(), st.st_mtime_ns, st.st_size]
    except OSError:
        return None


def supported():
    """[Entry] of every UTF-8 locale glibc supports, sorted by English name."""
    sig = _signature()
    if _cache.get("sig") == sig and "entries" in _cache:
        return _cache["entries"]
    data = None
    try:
        with open(_cache_file(), encoding="utf-8") as f:
            c = json.load(f)
        if c.get("sig") == sig:
            data = c["entries"]
    except (OSError, ValueError, KeyError):
        pass
    if data is None:
        data = [_make(n) for n in _supported_names()]
        own = {}
        for d in data:
            if d["lang_native"]:
                own.setdefault(d["lang"], d["lang_native"])
        for d in data:                           # no own words: the language's name from a sibling locale
            if not d["native"] and own.get(d["lang"]):
                d["lang_native"] = own[d["lang"]]
                d["native"] = d["english"].replace(d["lang_english"], own[d["lang"]], 1)
        try:
            os.makedirs(os.path.dirname(_cache_file()), exist_ok=True)
            tmp = _cache_file() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"sig": sig, "entries": data}, f, ensure_ascii=False)
            os.replace(tmp, _cache_file())
        except OSError:
            pass
    entries = sorted((Entry(d) for d in data), key=lambda e: e.english.lower())
    _cache.update(sig=sig, entries=entries, by={e.name: e for e in entries})
    return entries


def entry(name):
    supported()
    return _cache["by"].get(base(name))


def english(name):
    """'German (Austria)'; for a name glibc does not list: built from the codes, or the name itself."""
    n = base(name)
    if n in ("C", "POSIX", ""):
        return "the plain C format"
    e = entry(n)
    if e:
        return e.english
    lang, terr, _m = split_name(n)
    iso = _iso639().get(lang)
    return "%s (%s)" % (iso, terr) if iso and terr else n


def native(name):
    e = entry(name)
    return (e.native or e.english) if e else english(name)


def language_english(name):
    """'German' for de_AT."""
    e = entry(name)
    if e:
        return e.lang_english
    return english(name).split(" (")[0]


def installed():
    """Generated UTF-8 locales, names without encoding ('en_US', 'uk_UA')."""
    import wire  # noqa: F401  (finds the library)
    from nfua_common import fmt
    return list(fmt.locales())


def forget_installed():
    """After App Installer added or removed a locale: read `locale -a` again (the library caches it)."""
    import wire  # noqa: F401
    from nfua_common import fmt
    try:
        fmt._cache["installed"] = None          # no public rescan in nfua_common.fmt yet (follow-up for the library)
    except (AttributeError, TypeError):
        pass


def search(text, entries=None):
    words = [w for w in (text or "").lower().split() if w]
    out = []
    for e in entries if entries is not None else supported():
        hay = " ".join((e.english, e.native or "", e.name, e.full, " ".join(e.codes))).lower()
        if all(w in hay for w in words):
            out.append(e)
    return out


def language_list(locales):
    """The LANGUAGE value for an ordered list of locales: 'de_AT:de:en_US:en' (each language once
    as a plain fallback, after its last regional entry)."""
    out = []
    names = [base(x) for x in locales if base(x) not in ("C", "POSIX", "")]
    for i, n in enumerate(names):
        lang = split_name(n)[0]
        plain = n.split("@")[0]
        if plain not in out:
            out.append(plain)
        later = [m for m in names[i + 1:] if split_name(m)[0] == lang]
        if not later and lang not in out:
            out.append(lang)
    return ":".join(out)


if __name__ == "__main__":
    import sys
    import time
    t = time.time()
    es = supported()
    print("%d entries in %.2fs" % (len(es), time.time() - t))
    for e in search(" ".join(sys.argv[1:]))[:40] if sys.argv[1:] else es[:10]:
        print(e.name, "|", e.english, "|", e.native, "|", sorted(e.codes))
