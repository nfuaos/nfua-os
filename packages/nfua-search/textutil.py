"""Text helpers shared by the indexer and the query engine: case/diacritic folding, how a file
name is cut into search words, wrong-keyboard-layout variants (US <-> Ukrainian / Russian),
edit distance for typo tolerance, and small match helpers used for ranking.

Everything here is pure Python and has no dependencies, so every client can import it."""

import re
import unicodedata

# --------------------------------------------------------------------------- folding


class _Fold(dict):
    """str.translate table built on demand: lower-cased, Latin diacritics removed (the same thing
    SQLite's `unicode61 remove_diacritics 2` tokenizer does, so Python-side matching agrees with
    the index).  Cyrillic letters keep their marks: й/и and ї/і are different letters."""

    def __missing__(self, cp):
        ch = chr(cp)
        out = ch
        if cp > 127:
            d = unicodedata.normalize("NFD", ch)
            if len(d) > 1 and "LATIN" in unicodedata.name(d[0], ""):
                out = d[0]
        out = out.lower()
        self[cp] = out
        return out


_FOLD = _Fold()


def fold(s):
    """Case- and (Latin) accent-insensitive form of `s`."""
    return unicodedata.normalize("NFC", s).lower().translate(_FOLD)


# --------------------------------------------------------------------------- tokens

_CAMEL = re.compile(r"(?<=[a-zа-яёіїєґ])(?=[A-ZА-ЯЁІЇЄҐ])")
_ALDIG = re.compile(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])")
_WORD = re.compile(r"[^\W_]+")
_RUN = re.compile(r"[^\W\d_]{2,}")           # letters only, used for joined camelCase words


def split_words(name):
    """Words of a file name in order: 'MyHoliday_IMG2024.final.JPG' ->
    ['my', 'holiday', 'img', '2024', 'final', 'jpg']."""
    s = _ALDIG.sub(" ", _CAMEL.sub(" ", name))
    return _WORD.findall(fold(s))


def name_text(name):
    """The text indexed for a file name: its words in order, then every camelCase run joined
    ('MyHoliday' also gives 'myholiday') so a query typed without the capitals still finds it."""
    words = split_words(name)
    extra = []
    if _CAMEL.search(name):
        seen = set(words)
        for run in _RUN.findall(name):
            f = fold(run)
            if f not in seen:
                seen.add(f)
                extra.append(f)
    return " ".join(words + extra)


def query_words(q):
    """Words of a typed query (same cutting as names, but no camelCase guess)."""
    return _WORD.findall(fold(_ALDIG.sub(" ", q)))


def fts_quote(word):
    return '"' + word.replace('"', '""') + '"'


# --------------------------------------------------------------------------- keyboard layouts

_EN = "`qwertyuiop[]asdfghjkl;'zxcvbnm,./"
_UA = "'йцукенгшщзхїфівапролджєячсмитьбю."
_RU = "ёйцукенгшщзхъфывапролджэячсмитьбю."

_EN2UA = {ord(a): b for a, b in zip(_EN, _UA)}
_EN2RU = {ord(a): b for a, b in zip(_EN, _RU)}
_CYR2EN = {ord(b): a for a, b in zip(_EN, _RU)}
_CYR2EN.update({ord(b): a for a, b in zip(_EN, _UA) if b not in "'."})
_CYR2EN[ord("ґ")] = "\\"

_HAS_LATIN = re.compile(r"[a-z]")
_HAS_CYR = re.compile(r"[а-яёіїєґ]")


def layout_variants(q):
    """What `q` would be had it been typed in the other keyboard layout.
    'ыефке' -> ['start']; 'ghbdsn' -> ['привіт' (UA), 'привыт' (RU)].  [] for mixed-script text."""
    f = q.lower()
    lat, cyr = bool(_HAS_LATIN.search(f)), bool(_HAS_CYR.search(f))
    out = []
    if cyr and not lat:
        out.append(f.translate(_CYR2EN))
    elif lat and not cyr:
        ua, ru = f.translate(_EN2UA), f.translate(_EN2RU)
        out.append(ua)
        if ru != ua:
            out.append(ru)
    return [v for v in out if v != f]


# --------------------------------------------------------------------------- transliteration

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": "ye", "ж": "zh",
    "з": "z", "и": "y", "і": "i", "ї": "yi", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ь": "", "ю": "yu", "я": "ya", "ы": "y", "э": "e",
    "ё": "yo", "ъ": "", "'": "", "ʼ": "",
}
_TR_TABLE = {ord(k): v for k, v in _TRANSLIT.items()}


def translit(s):
    """Cyrillic -> Latin (Ukrainian national system, close enough for Russian)."""
    return fold(s).translate(_TR_TABLE)


# --------------------------------------------------------------------------- typos


def edit_distance(a, b, limit=2):
    """Damerau-Levenshtein distance (adjacent swaps count as one), or limit+1 when it is larger."""
    la, lb = len(a), len(b)
    if abs(la - lb) > limit:
        return limit + 1
    if a == b:
        return 0
    if la > lb:
        a, b, la, lb = b, a, lb, la
    prev2 = None
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        ca = a[i - 1]
        best = i
        for j in range(1, lb + 1):
            cb = b[j - 1]
            cost = 0 if ca == cb else 1
            v = prev[j - 1] + cost
            d = prev[j] + 1
            if d < v:
                v = d
            d = cur[j - 1] + 1
            if d < v:
                v = d
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                d = prev2[j - 2] + 1
                if d < v:
                    v = d
            cur[j] = v
            if v < best:
                best = v
        if best > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[lb] if prev[lb] <= limit else limit + 1


def typo_limit(word):
    """How many typos a word of this length may have and still match."""
    n = len(word)
    return 0 if n < 4 else 1 if n < 8 else 2


def trigrams(word):
    return [word[i:i + 3] for i in range(len(word) - 2)]


# --------------------------------------------------------------------------- match quality

EXACT, STARTS, WORDS_ORDER, WORDS_ANY, ACRONYM, INFIX, FUZZY, NONE = 7, 6, 5, 4, 3, 2, 1, 0


def match_quality(qfold, qwords, name, words=None):
    """How well a typed query matches a name (file, app, setting):
    EXACT (whole name or name without extension), STARTS (name begins with the query),
    WORDS_ORDER / WORDS_ANY (every query word begins a word of the name, in order / any order),
    ACRONYM ('vsc' -> Visual Studio Code), INFIX (query words appear inside), NONE."""
    nf = fold(name)
    if not qfold:
        return NONE
    if nf == qfold:
        return EXACT
    dot = nf.rfind(".")
    if dot > 0 and nf[:dot] == qfold:
        return EXACT
    if nf.startswith(qfold):
        return STARTS
    if words is None:
        words = split_words(name)
    if qwords:
        pos, in_order, ok = 0, True, True
        for qw in qwords:
            hit = -1
            for i, w in enumerate(words):
                if w.startswith(qw):
                    hit = i
                    if i >= pos:
                        break
            if hit < 0:
                ok = False
                break
            if hit < pos:
                in_order = False
            else:
                pos = hit + 1
        if ok:
            return WORDS_ORDER if in_order else WORDS_ANY
    if len(qwords) == 1 and 2 <= len(qfold) <= 6 and len(words) >= len(qfold):
        if "".join(w[0] for w in words).startswith(qfold):
            return ACRONYM
    if all(qw in nf for qw in qwords) if qwords else qfold in nf:
        return INFIX
    return NONE
