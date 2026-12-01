"""Text file I/O for the Notepad clone: encoding detection, lossless decoding, the line buffer and
atomic saving.  No Qt in here, so it can be tested and benchmarked on its own.

Lossless rule: every byte that a codec can't decode becomes one "escape" character
U+DC00 + byte (a lone surrogate, which no valid text can contain).  Encoding turns those back into
the same raw bytes, so opening and saving an unedited file always gives back identical bytes.
The loader also proves this while it reads: it re-encodes every piece and compares it with the
bytes on disk; if anything differs the file is opened as Latin-1 (one char per byte), which is
always exact.
"""

import bisect
import codecs
import errno
import itertools
import os
import re
import stat as statmod
import tempfile
import time

# --------------------------------------------------------------------------------------------
# Encodings
# --------------------------------------------------------------------------------------------

ESC_LO, ESC_HI = 0xDC00, 0xDCFF
ESC_RE = re.compile("[\udc00-\udcff]+")


def _raw_handler(exc):
    if isinstance(exc, UnicodeDecodeError):
        return "".join(chr(ESC_LO + b) for b in exc.object[exc.start:exc.end]), exc.end
    if isinstance(exc, UnicodeEncodeError):
        s = exc.object[exc.start:exc.end]
        if all(ESC_LO <= ord(c) <= ESC_HI for c in s):
            return bytes(ord(c) - ESC_LO for c in s), exc.end
    raise exc


codecs.register_error("npraw", _raw_handler)


class Enc:
    """One encoding Notepad can read and write."""

    def __init__(self, key, label, codec, bom=b"", short=None, menu=None):
        self.key, self.label, self.codec, self.bom = key, label, codec, bom
        self.short = short or label          # status bar text
        self.menu = menu or label            # name in lists
        self.wide = codec.startswith("utf-16") or codec.startswith("utf-32")
        self.unit = 4 if codec.startswith("utf-32") else 2 if codec.startswith("utf-16") else 1

    def __repr__(self):
        return f"Enc({self.key})"


ENCODINGS = [
    Enc("utf-8", "UTF-8", "utf-8"),
    Enc("utf-8-bom", "UTF-8 with BOM", "utf-8", codecs.BOM_UTF8),
    Enc("utf-16-le", "UTF-16 LE", "utf-16-le", codecs.BOM_UTF16_LE),
    Enc("utf-16-be", "UTF-16 BE", "utf-16-be", codecs.BOM_UTF16_BE),
    Enc("utf-16-le-nobom", "UTF-16 LE (no BOM)", "utf-16-le", b"", short="UTF-16 LE"),
    Enc("utf-16-be-nobom", "UTF-16 BE (no BOM)", "utf-16-be", b"", short="UTF-16 BE"),
    Enc("utf-32-le", "UTF-32 LE", "utf-32-le", codecs.BOM_UTF32_LE),
    Enc("utf-32-be", "UTF-32 BE", "utf-32-be", codecs.BOM_UTF32_BE),
    Enc("utf-32-le-nobom", "UTF-32 LE (no BOM)", "utf-32-le", b"", short="UTF-32 LE"),
    Enc("utf-32-be-nobom", "UTF-32 BE (no BOM)", "utf-32-be", b"", short="UTF-32 BE"),
    Enc("cp1251", "CP1251", "cp1251", menu="CP1251 (Cyrillic ANSI)"),
    Enc("koi8-u", "KOI8-U", "koi8_u", menu="KOI8-U (Ukrainian)"),
    Enc("koi8-r", "KOI8-R", "koi8_r", menu="KOI8-R (Russian)"),
    Enc("cp866", "CP866", "cp866", menu="CP866 (DOS Cyrillic)"),
    Enc("cp1125", "CP1125", "cp1125", menu="CP1125 (DOS Ukrainian)"),
    Enc("iso-8859-5", "ISO-8859-5", "iso8859_5", menu="ISO-8859-5 (Cyrillic)"),
    Enc("mac-cyrillic", "Mac Cyrillic", "mac_cyrillic"),
    Enc("cp1252", "CP1252", "cp1252", menu="CP1252 (Western ANSI)"),
    Enc("cp1250", "CP1250", "cp1250", menu="CP1250 (Central European)"),
    Enc("latin-1", "ISO-8859-1", "latin-1", menu="ISO-8859-1 (Latin-1, byte exact)"),
]
BY_KEY = {e.key: e for e in ENCODINGS}
# what the Save As dialog offers first (the rest are under "More")
SAVE_CHOICES = ["utf-8", "utf-8-bom", "utf-16-le", "utf-16-be", "cp1251", "koi8-u", "cp866", "cp1252"]


def enc(key):
    return BY_KEY[key]


def bom_variant(key, data):
    """The BOM / no-BOM twin of an encoding that matches what the bytes actually start with."""
    e = BY_KEY[key]
    for other in ENCODINGS:
        if other.codec == e.codec and other.key != key:
            if e.bom and not data.startswith(e.bom) and not other.bom:
                return other.key
            if not e.bom and other.bom and data.startswith(other.bom):
                return other.key
    return key


# --------------------------------------------------------------------------------------------
# Detection
# --------------------------------------------------------------------------------------------

# Letter frequencies (per cent) of Ukrainian and Russian prose; a letter gets the higher of the two.
_UK = dict(о=9.4, а=8.4, н=6.5, и=6.1, і=5.7, в=5.4, т=5.3, е=5.0, р=4.6, с=4.1, к=3.8, л=3.5, у=3.4,
           д=3.2, м=3.1, п=2.8, я=2.4, з=2.3, ь=2.2, б=1.8, г=1.7, ч=1.4, й=1.3, х=1.2, ж=0.9, ц=0.9,
           ї=0.8, ш=0.8, ю=0.8, щ=0.6, є=0.4, ф=0.3, ґ=0.05)
_RU = dict(о=11.0, е=8.5, а=8.0, и=7.4, н=6.7, т=6.3, с=5.5, р=4.7, в=4.5, л=4.4, к=3.5, м=3.2, д=3.0,
           п=2.8, у=2.6, я=2.0, ы=1.9, ь=1.7, г=1.7, з=1.7, б=1.6, ч=1.4, й=1.2, х=1.0, ж=0.9, ш=0.7,
           ю=0.6, ц=0.5, щ=0.4, э=0.3, ф=0.3, ъ=0.05, ё=0.05)
_FREQ = {}
for _k in set(_UK) | set(_RU):
    _FREQ[_k] = max(_UK.get(_k, 0), _RU.get(_k, 0))
_FREQ_MAX = max(_FREQ.values())
_WORD_RE = re.compile(r"[^\W\d_]+")
CANDIDATES = ["cp1251", "koi8-u", "cp866", "cp1125", "cp1252"]


def _is_cyr(c):
    return "Ѐ" <= c <= "ӿ"


def _score(text):
    """Plausibility of a decoded sample (higher = more like real text)."""
    score = 0.0
    for w in _WORD_RE.findall(text):
        if w.isascii():
            continue
        cyr = sum(1 for c in w if _is_cyr(c))
        lat = sum(1 for c in w if c.isascii())
        other = len(w) - cyr - lat                       # accented Latin, Greek, …
        if cyr and (lat or other):
            score -= 4 * len(w)                          # mixed scripts inside one word
            continue
        if not (w.islower() or w.isupper() or (w[0].isupper() and w[1:].islower())):
            score -= 3 * len(w)                          # "пРИВІТ", "ПрИв": wrong case table
            continue
        if cyr:
            for c in w.lower():
                f = _FREQ.get(c)
                score += (1.0 + f / _FREQ_MAX) if f else -1.0
        else:
            # Western accented letters: plausible only as a minority inside Latin words
            score += 0.5 * len(w) if other * 2 <= len(w) else -1.0 * other
    # symbols between letters (box drawing, currency, ©, ±, …) are rare in real text
    for c in text:
        if c > "\x7f" and not c.isalpha() and not c.isspace():
            score -= 1.5
    score -= 6 * text.count("�")
    return score


class Detection:
    def __init__(self, key, binary=False, note=""):
        self.key, self.binary, self.note = key, binary, note

    def __repr__(self):
        return f"Detection({self.key}, binary={self.binary}, note={self.note!r})"


def _utf16_guess(sample):
    """UTF-16 without a BOM: mostly-ASCII text has a zero in every other byte."""
    n = len(sample) // 2
    if n < 2:
        return None
    even = sample[0:2 * n:2].count(0)
    odd = sample[1:2 * n:2].count(0)
    if odd > 0.35 * n and even < 0.02 * n:
        return "utf-16-le-nobom"
    if even > 0.35 * n and odd < 0.02 * n:
        return "utf-16-be-nobom"
    return None


def _strict_ok(data, codec):
    try:
        data.decode(codec)
        return True
    except UnicodeDecodeError as e:
        # a cut-off sample may end inside a character
        return e.start >= len(data) - 4 and e.reason in ("unexpected end of data", "truncated data")


def guess_legacy(data):
    """Best single-byte encoding for non-UTF text."""
    sample = data[:256 * 1024]
    best, best_score = "cp1251", None
    for key in CANDIDATES:
        try:
            text = sample.decode(BY_KEY[key].codec, "replace")
        except Exception:
            continue
        s = _score(text)
        if best_score is None or s > best_score + 1e-9:
            best, best_score = key, s
    return best


CONTROL = set(range(0, 9)) | set(range(14, 27)) | set(range(28, 32))   # not TAB LF VT FF CR ESC


def detect(data, total_size=None):
    """Guess the encoding of a file from its first bytes (``data`` = up to a few MB)."""
    if data.startswith(codecs.BOM_UTF8):
        return Detection("utf-8-bom")
    if data.startswith(codecs.BOM_UTF32_LE) and (total_size or len(data)) % 4 == 0:
        if _strict_ok(data[4:4 + 65536], "utf-32-le"):
            return Detection("utf-32-le")
    if data.startswith(codecs.BOM_UTF32_BE) and (total_size or len(data)) % 4 == 0:
        if _strict_ok(data[4:4 + 65536], "utf-32-be"):
            return Detection("utf-32-be")
    if data.startswith(codecs.BOM_UTF16_LE):
        return Detection("utf-16-le")
    if data.startswith(codecs.BOM_UTF16_BE):
        return Detection("utf-16-be")
    if not data:
        return Detection("utf-8")
    sample = data[:65536]
    if 0 in sample:
        g = _utf16_guess(sample)
        if g and _strict_ok(sample[:len(sample) & ~1], BY_KEY[g].codec):
            return Detection(g)
        return Detection(_binary_text_encoding(data), binary=True,
                         note="contains NUL bytes")
    head = sample[:16384]
    ctrl = sum(1 for b in head if b in CONTROL)
    if ctrl >= 16 and ctrl > 0.08 * len(head):
        return Detection(_binary_text_encoding(data), binary=True, note="contains control bytes")
    if data.isascii():
        return Detection("utf-8")
    if _strict_ok(data, "utf-8"):
        return Detection("utf-8")
    # mostly UTF-8 with a few broken bytes: keep UTF-8 (broken bytes round-trip as escapes)
    if _utf8_mostly(data):
        return Detection("utf-8", note="has bytes that are not valid UTF-8")
    return Detection(guess_legacy(data))


def _utf8_mostly(data):
    text = data.decode("utf-8", "npraw")
    bad = len(ESC_RE.findall(text))
    good = sum(1 for c in text if "\x7f" < c < "\udc00" or c > "\udcff")
    return good >= 8 * bad and good > 0


def _binary_text_encoding(data):
    sample = data[:1 << 20]
    if _utf8_mostly(sample.replace(b"\x00", b"")):
        return "utf-8"
    return "latin-1"


# --------------------------------------------------------------------------------------------
# Line buffer
# --------------------------------------------------------------------------------------------

CHUNK = 1024
EOL_NAMES = {"\r\n": "CRLF", "\n": "LF", "\r": "CR"}
EOL_SPLIT = re.compile(r"(\r\n|\r|\n)")


class Chunk:
    __slots__ = ("lines", "eols", "rows", "rows_gen")

    def __init__(self, lines, eols=None):
        self.lines = lines
        self.eols = eols        # None: every line ends with the document's default EOL
        self.rows = 0
        self.rows_gen = -1      # view cache stamp (-1 = stale)


class Buffer:
    """The document as lines, split into chunks so edits stay cheap on huge files.

    Positions are (line, column) with column = index into the Python string (code points).
    Every line except the last ends with an EOL; mixed files keep each line's own EOL.
    """

    def __init__(self, lines=None, eols=None, default_eol="\n"):
        self.default_eol = default_eol
        self.chunks = []
        self.version = 0
        self._starts = None
        lines = lines if lines else [""]
        for i in range(0, len(lines), CHUNK):
            e = None if eols is None else eols[i:i + CHUNK]
            self.chunks.append(Chunk(lines[i:i + CHUNK], e))
        self._normalise_eols()

    @classmethod
    def from_chunks(cls, chunks, default_eol):
        b = cls.__new__(cls)
        b.default_eol = default_eol
        b.chunks = chunks or [Chunk([""])]
        b.version = 0
        b._starts = None
        return b

    def _normalise_eols(self):
        d = self.default_eol
        for c in self.chunks:
            if c.eols is not None and all(e == d for e in c.eols):
                c.eols = None

    # ---- index -------------------------------------------------------------------------------
    def starts(self):
        if self._starts is None:
            self._starts = [0] + list(itertools.accumulate(len(c.lines) for c in self.chunks))
        return self._starts

    def __len__(self):
        return self.starts()[-1]

    def locate(self, i):
        st = self.starts()
        k = bisect.bisect_right(st, i) - 1
        if k >= len(self.chunks):
            k = len(self.chunks) - 1
        return k, i - st[k]

    def line(self, i):
        k, o = self.locate(i)
        return self.chunks[k].lines[o]

    def eol(self, i):
        """EOL after line i ('' for the last line)."""
        if i >= len(self) - 1:
            return ""
        k, o = self.locate(i)
        c = self.chunks[k]
        return self.default_eol if c.eols is None else c.eols[o]

    def lines_iter(self, start=0, stop=None):
        n = len(self)
        stop = n if stop is None else min(stop, n)
        if start >= stop:
            return
        k, o = self.locate(start)
        left = stop - start
        while left > 0 and k < len(self.chunks):
            ls = self.chunks[k].lines
            part = ls[o:o + left]
            yield from part
            left -= len(part)
            k += 1
            o = 0

    def has_mixed_eols(self):
        return any(c.eols is not None for c in self.chunks)

    def eol_counts(self):
        counts = {"\r\n": 0, "\n": 0, "\r": 0}
        n = len(self)
        for k, c in enumerate(self.chunks):
            if c.eols is None:
                counts[self.default_eol] += len(c.lines)
            else:
                for e in c.eols:
                    counts[e] += 1
        counts[self._eol_raw(n - 1)] -= 1     # the last line has none
        return counts

    def char_count(self):
        return sum(sum(map(len, c.lines)) for c in self.chunks)

    # ---- editing ----------------------------------------------------------------------------
    def _dirty(self, i):
        d = getattr(self, "dirty_from", None)
        self.dirty_from = i if d is None or i < d else d

    def _touch(self, k):
        c = self.chunks[k]
        c.rows_gen = -1
        self.version += 1

    def set_line(self, i, s):
        self._dirty(i)
        k, o = self.locate(i)
        self.chunks[k].lines[o] = s
        self._touch(k)

    def splice(self, i, j, new_lines, new_eols):
        """Replace lines [i, j) (0 <= i < j <= len) with new_lines; new_eols[n] is the EOL after
        new_lines[n]."""
        d = self.default_eol
        self._dirty(i)
        k, o = self.locate(i)
        k2, o2 = self.locate(j - 1)
        o2 += 1
        if k != k2:
            lines, eols, mixed = [], [], False
            for c in self.chunks[k:k2 + 1]:
                lines.extend(c.lines)
                if c.eols is None:
                    eols.extend([d] * len(c.lines))
                else:
                    mixed = True
                    eols.extend(c.eols)
            o2 += sum(len(c.lines) for c in self.chunks[k:k2])
            self.chunks[k:k2 + 1] = [Chunk(lines, eols if mixed else None)]
        c = self.chunks[k]
        if c.eols is None and all(e == d for e in new_eols):
            c.lines[o:o2] = new_lines
        else:
            if c.eols is None:
                c.eols = [d] * len(c.lines)
            c.lines[o:o2] = new_lines
            c.eols[o:o2] = new_eols
            if all(e == d for e in c.eols):
                c.eols = None
        self._starts = None
        self._touch(k)
        if not c.lines:
            if len(self.chunks) > 1:
                del self.chunks[k]
            else:
                c.lines.append("")
                c.eols = None
        elif len(c.lines) > 2 * CHUNK:
            parts = []
            for x in range(0, len(c.lines), CHUNK):
                es = None if c.eols is None else c.eols[x:x + CHUNK]
                if es is not None and all(e == d for e in es):
                    es = None
                parts.append(Chunk(c.lines[x:x + CHUNK], es))
            self.chunks[k:k + 1] = parts
        self._starts = None

    def text(self, start, end):
        """Text between two positions, with the stored EOLs."""
        (l1, c1), (l2, c2) = start, end
        if l1 == l2:
            return self.line(l1)[c1:c2]
        out = [self.line(l1)[c1:], self.eol(l1)]
        if l2 - l1 > 1:
            out.append(self.join_lines(l1 + 1, l2, trailing=True))
        out.append(self.line(l2)[:c2])
        return "".join(out)

    def join_lines(self, i, j, trailing=False, eol=None):
        """Lines [i, j) joined with their stored EOLs (or ``eol``), plus the EOL after line j-1
        when ``trailing``."""
        if i >= j:
            return ""
        out = []
        k, o = self.locate(i)
        left = j - i
        d = self.default_eol
        while left > 0:
            c = self.chunks[k]
            ls = c.lines[o:o + left]
            if eol is not None or c.eols is None:
                e = d if eol is None else eol
                out.append(e.join(ls))
                out.append(e)
            else:
                out.append("".join(itertools.chain.from_iterable(zip(ls, c.eols[o:o + left]))))
            left -= len(ls)
            k += 1
            o = 0
        s = "".join(out)
        if not trailing:
            s = s[:-len(eol if eol is not None else self._eol_raw(j - 1))]
        return s

    def replace(self, start, end, text, keep_eols=False):
        """Replace [start, end) with text. Newlines in text become the default EOL unless keep_eols.
        Returns the position after the inserted text."""
        (l1, c1), (l2, c2) = start, end
        first = self.line(l1)
        last = first if l2 == l1 else self.line(l2)
        tail_eol = self._eol_raw(l2)
        if "\n" not in text and "\r" not in text:
            new = first[:c1] + text + last[c2:]
            if l1 == l2:
                self.set_line(l1, new)
            else:
                self.splice(l1, l2 + 1, [new], [tail_eol])
            return (l1, c1 + len(text))
        pieces, seps, single, _ = _split_eols(text)
        if seps is None or not keep_eols:
            seps = [single or self.default_eol if keep_eols else self.default_eol] * (len(pieces) - 1)
        end_col = len(pieces[-1])
        pieces[0] = first[:c1] + pieces[0]
        pieces[-1] = pieces[-1] + last[c2:]
        seps.append(tail_eol)
        self.splice(l1, l2 + 1, pieces, seps)
        return (l1 + len(pieces) - 1, end_col)

    def replace_lines(self, changes, use_new=True):
        """Set many lines at once: changes = [(index, old, new)] (line count unchanged)."""
        for i, old, new in changes:
            self.set_line(i, new if use_new else old)

    def _eol_raw(self, i):
        k, o = self.locate(i)
        c = self.chunks[k]
        return self.default_eol if c.eols is None else c.eols[o]

    def set_default_eol(self, eol):
        """Convert every line ending; returns undo info."""
        old = (self.default_eol, [(i, e) for i, e in self.exceptions()])
        self.default_eol = eol
        for k, c in enumerate(self.chunks):
            c.eols = None
            self._touch(k)
        return old

    def restore_eols(self, info):
        d, exc = info
        self.default_eol = d
        for k, c in enumerate(self.chunks):
            c.eols = None
            self._touch(k)
        for i, e in exc:
            k, o = self.locate(i)
            c = self.chunks[k]
            if c.eols is None:
                c.eols = [d] * len(c.lines)
            c.eols[o] = e

    def exceptions(self):
        st = self.starts()
        for k, c in enumerate(self.chunks):
            if c.eols is not None:
                for o, e in enumerate(c.eols):
                    if e != self.default_eol:
                        yield st[k] + o, e

    # ---- whole text --------------------------------------------------------------------------
    def iter_text(self):
        """The whole document as string pieces (one per chunk), EOLs included."""
        n = len(self.chunks)
        d = self.default_eol
        for k, c in enumerate(self.chunks):
            if c.eols is None:
                s = d.join(c.lines)
                yield s if k == n - 1 else s + d
            else:
                if k == n - 1:
                    es = c.eols[:-1] + [""]
                else:
                    es = c.eols
                yield "".join(itertools.chain.from_iterable(zip(c.lines, es)))

    def full_text(self):
        return "".join(self.iter_text())


# --------------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------------

STEP = 2 << 20        # bytes decoded per step (keeps each GIL hold short)


class LoadResult:
    def __init__(self):
        self.buffer = None
        self.enc = None
        self.detection = None
        self.size = 0
        self.mtime = None
        self.stat = None
        self.lossless = True
        self.escapes = 0
        self.fallback = False
        self.error = None


class Cancelled(Exception):
    pass


def _split_eols(text):
    """Lines and their EOLs for a piece of text that does not end inside a CRLF."""
    nl = text.count("\n")
    cr = text.count("\r")
    if not cr:
        parts = text.split("\n")
        return parts, None, "\n", nl
    if not nl:
        parts = text.split("\r")
        return parts, None, "\r", cr
    crlf = text.count("\r\n")
    if crlf == cr == nl:
        return text.split("\r\n"), None, "\r\n", crlf
    parts = EOL_SPLIT.split(text)
    return parts[0::2], parts[1::2], None, None


def decode_bytes(data, key, progress=None, cancel=None):
    """Decode ``data`` with encoding ``key`` into a Buffer, proving the result encodes back to the
    same bytes.  Returns (buffer, lossless, escapes)."""
    e = BY_KEY[key]
    bom = e.bom if e.bom and data.startswith(e.bom) else b""
    base = len(bom)
    dec = codecs.getincrementaldecoder(e.codec)("npraw")
    total = len(data) - base
    pos = base                  # bytes confirmed by the round-trip check
    lines_all, eols_all = [], []
    counts = {"\r\n": 0, "\n": 0, "\r": 0}
    carry = ""                  # unfinished last line
    lossless = True
    escapes = 0
    off = base
    end = len(data)
    while True:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        nxt = min(end, off + STEP)
        piece = data[off:nxt]
        off = nxt
        last = off >= end
        text = dec.decode(piece, final=last)
        del piece
        if text:
            # round trip: re-encode and compare with the bytes on disk.  A strict encode only
            # fails when raw-byte escapes are present, so it also counts them cheaply.
            try:
                back = text.encode(e.codec)
            except UnicodeEncodeError:
                escapes += sum(len(m) for m in ESC_RE.findall(text))
                back = encode_text(text, e, allow_trailing=last)
            if lossless:
                if data[pos:pos + len(back)] != back:
                    lossless = False
                pos += len(back)
            del back
        text = carry + text
        carry_cr = not last and text.endswith("\r")
        if carry_cr:
            text = text[:-1]
        ls, es, single, cnt = _split_eols(text)
        del text
        if es is None:
            counts[single] += cnt
            es = [single] * (len(ls) - 1)
        else:
            for x in es:
                counts[x] += 1
        carry = ls.pop()
        if carry_cr:
            carry += "\r"   # the next piece decides between CR and CRLF
        lines_all.extend(ls)
        eols_all.extend(es)
        del ls, es
        if progress is not None:
            progress(off - base, total)
        if last:
            break
    lines_all.append(carry)
    if lossless and pos != end:
        lossless = False
    default = max(("\r\n", "\n", "\r"), key=lambda k: (counts[k], k == "\n"))
    if not any(counts.values()):
        default = None
    chunks = []
    d = default or "\n"
    for i in range(0, len(lines_all), CHUNK):
        ls = lines_all[i:i + CHUNK]
        es = eols_all[i:i + CHUNK]
        if len(es) < len(ls):
            es.append(d)
        if es.count(d) == len(es):
            es = None
        chunks.append(Chunk(ls, es))
    buf = Buffer.from_chunks(chunks, d)
    buf.detected_eol = default
    return buf, lossless, escapes


def load_file(path, key=None, progress=None, cancel=None, data=None):
    """Read and decode a file.  ``key`` forces an encoding (None = detect)."""
    r = LoadResult()
    if data is None:
        st = os.stat(path)
        r.stat = st
        r.size = st.st_size
        r.mtime = st.st_mtime_ns
        chunks = []
        got = 0
        with open(path, "rb") as f:
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                b = f.read(16 << 20)
                if not b:
                    break
                chunks.append(b)
                got += len(b)
                if progress is not None:
                    progress(got // 4, max(r.size, got))      # reading is ~1/4 of the work
        data = b"".join(chunks)
        del chunks
    r.size = len(data)
    det = detect(data[:4 << 20], len(data))
    r.detection = det
    use = bom_variant(key, data) if key else det.key
    pr = None
    if progress is not None:
        pr = lambda a, b: progress(b // 4 + a * 3 // 4, b)
    buf, lossless, escapes = decode_bytes(data, use, pr, cancel)
    if key is None and escapes and not det.note and det.key == "utf-8" and len(data) > 4 << 20:
        # the start looked like UTF-8 but later parts aren't: decide again on the whole file
        det2 = detect(data, len(data))
        r.detection = det2
        if det2.key != use:
            use = det2.key
            buf, lossless, escapes = decode_bytes(data, use, pr, cancel)
    if not lossless:
        # cannot happen with the error handler, but never risk a silent change
        buf, lossless, escapes = decode_bytes(data, "latin-1", pr, cancel)
        use = "latin-1"
        r.fallback = True
    r.buffer, r.enc, r.lossless, r.escapes = buf, BY_KEY[use], lossless, escapes
    return r


# --------------------------------------------------------------------------------------------
# Encoding / saving
# --------------------------------------------------------------------------------------------

def encode_text(text, e, errors="npraw", allow_trailing=True, allow_wide_raw=True):
    """Encode without BOM. Escape characters become their raw bytes. Raises UnicodeEncodeError
    (errors='npraw') when a character can't be represented in this encoding."""
    if errors != "npraw":
        return text.encode(e.codec, errors)
    if not e.wide:
        return text.encode(e.codec, errors)
    # UTF-16/32 encoders only take an even/aligned number of raw bytes from an error handler,
    # so escapes are written piecewise.  Never splice unaligned raw bytes mid-stream (which would
    # byte-shift the remainder of the file) or raw bytes imported from another encoding.
    if not ESC_RE.search(text):
        return text.encode(e.codec, "strict")
    out = []
    pos = 0
    for m in ESC_RE.finditer(text):
        if not allow_wide_raw:
            raise UnicodeEncodeError(e.codec, text, m.start(), m.start() + 1,
                                     "raw-byte escape cannot be saved in wide encoding")
        aligned = len(m.group()) % e.unit == 0
        at_eof = allow_trailing and m.end() == len(text)
        if not aligned and not at_eof:
            raise UnicodeEncodeError(e.codec, text, m.start(), m.start() + 1,
                                     "unaligned raw-byte escape in wide encoding")
        out.append(text[pos:m.start()].encode(e.codec, "strict"))
        out.append(bytes(ord(c) - ESC_LO for c in m.group()))
        pos = m.end()
    out.append(text[pos:].encode(e.codec, "strict"))
    return b"".join(out)


class Unencodable(Exception):
    def __init__(self, char, line, col, count):
        super().__init__(f"character {char!r} at line {line + 1}")
        self.char, self.line, self.col, self.count = char, line, col, count


def check_encodable(buffer, e, limit=1, allow_wide_raw=True):
    """Find characters that can't be stored in encoding e.  Returns (first (line, col, char), count)."""
    first = None
    count = 0
    last_line = len(buffer) - 1
    for i, s in enumerate(buffer.lines_iter()):
        if e.wide:
            try:
                encode_text(s, e, allow_trailing=(i == last_line), allow_wide_raw=allow_wide_raw)
            except UnicodeEncodeError:
                for m in ESC_RE.finditer(s):
                    aligned = allow_wide_raw and len(m.group()) % e.unit == 0
                    at_eof = allow_wide_raw and (i == last_line) and m.end() == len(s)
                    if not aligned and not at_eof:
                        for col in range(m.start(), m.end()):
                            count += 1
                            if first is None:
                                first = (i, col, s[col])
                for col, ch in enumerate(s):
                    if not (ESC_LO <= ord(ch) <= ESC_HI):
                        try:
                            ch.encode(e.codec, "strict")
                        except UnicodeEncodeError:
                            count += 1
                            if first is None:
                                first = (i, col, ch)
                if count >= 1000:
                    break
            continue
        try:
            encode_text(s, e)
        except UnicodeEncodeError:
            for col, ch in enumerate(s):
                try:
                    encode_text(ch, e)
                except UnicodeEncodeError:
                    count += 1
                    if first is None:
                        first = (i, col, ch)
            if count >= 1000:
                break
    return first, count


def encoded_pieces(buffer, e, errors="npraw", allow_wide_raw=True):
    yield e.bom
    n = len(buffer.chunks)
    for k, piece in enumerate(buffer.iter_text()):
        yield encode_text(piece, e, errors, allow_trailing=(k == n - 1), allow_wide_raw=allow_wide_raw)


class SaveError(Exception):
    pass


def _cache_dir():
    from nfua_common import paths as NPATHS
    d = NPATHS.cache_dir("notepad")
    os.makedirs(d, exist_ok=True)
    return d


def save_file(path, buffer, e, errors="npraw", fsync=True, allow_wide_raw=True):
    """Save atomically: write a temporary file next to the target, fsync, rename over it.
    Keeps the target's permissions/owner; writes through symlinks; in-place (with a backup) when
    the folder isn't writable or the file has other hard links.  Raises SaveError / OSError;
    the old file is never lost."""
    target = os.path.realpath(path)
    try:
        st = os.stat(target)
    except FileNotFoundError:
        st = None
    folder = os.path.dirname(target) or "."
    if st is not None and statmod.S_ISDIR(st.st_mode):
        raise SaveError(f"{path} is a folder.")
    if st is not None and not os.access(target, os.W_OK):
        # the rename below would replace a read-only file anyway; respect the permission instead
        raise PermissionError(errno.EACCES, "Access is denied", path)
    if st is not None and not statmod.S_ISREG(st.st_mode):
        # a device / FIFO: just write to it
        with open(target, "wb") as f:
            for b in encoded_pieces(buffer, e, errors, allow_wide_raw=allow_wide_raw):
                f.write(b)
        return
    in_place = st is not None and (st.st_nlink > 1 or not os.access(folder, os.W_OK | os.X_OK))
    if in_place:
        return _save_in_place(target, buffer, e, errors, st, fsync, allow_wide_raw=allow_wide_raw)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(target)[:80] + ".", suffix=".nptmp",
                               dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            for b in encoded_pieces(buffer, e, errors, allow_wide_raw=allow_wide_raw):
                f.write(b)
            f.flush()
            if fsync:
                os.fsync(f.fileno())
        if st is not None:
            _copy_meta(st, tmp, target)
        else:
            mask = os.umask(0)
            os.umask(mask)
            try:
                os.chmod(tmp, 0o666 & ~mask)
            except OSError:
                pass
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if fsync:
        try:
            dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass


def _copy_meta(st, tmp, target):
    try:
        os.chmod(tmp, statmod.S_IMODE(st.st_mode))
    except OSError:
        pass
    if st.st_uid != os.getuid() or st.st_gid != os.getgid():
        try:
            os.chown(tmp, st.st_uid, st.st_gid)
        except OSError:
            pass
    try:
        for name in os.listxattr(target):
            try:
                os.setxattr(tmp, name, os.getxattr(target, name))
            except OSError:
                pass
    except OSError:
        pass


def _save_in_place(target, buffer, e, errors, st, fsync, allow_wide_raw=True):
    """Rewrite the file itself (keeps hard links / works in read-only folders).  A copy of the old
    contents is kept in ~/.cache/nfua/notepad until the new data is safely on disk."""
    # encode first, so an unencodable character can't leave a half-written file
    data = b"".join(encoded_pieces(buffer, e, errors, allow_wide_raw=allow_wide_raw))
    backup = os.path.join(_cache_dir(), f"inplace-{os.getpid()}-{int(time.time() * 1000)}.bak")
    import shutil
    shutil.copyfile(target, backup)
    try:
        with open(target, "r+b") as f:
            f.write(data)
            f.truncate()
            f.flush()
            if fsync:
                os.fsync(f.fileno())
    except BaseException:
        try:
            shutil.copyfile(backup, target)
        except OSError:
            raise SaveError(f"Saving failed and the old file could not be put back. "
                            f"Its contents are kept in {backup}")
        os.unlink(backup)
        raise
    os.unlink(backup)


def text_end(start, text):
    """Position after ``text`` inserted at ``start``."""
    l, c = start
    n = text.count("\n") + text.count("\r") - text.count("\r\n")
    if not n:
        return (l, c + len(text))
    idx = max(text.rfind("\n"), text.rfind("\r"))
    return (l + n, len(text) - idx - 1)


def normalise_newlines(text, eol):
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\n", eol) if eol != "\n" else text
