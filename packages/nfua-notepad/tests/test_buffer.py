"""Fuzz the line buffer against a plain string, and check lossless decoding."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import textio as T

TOK = {"\r\n": "\x01", "\r": "\x02", "\n": "\x03"}
UNTOK = {v: k for k, v in TOK.items()}
import re
TOK_RE = re.compile("([\x01\x02\x03])")

def tok(s):
    return T.EOL_SPLIT.sub(lambda m: TOK[m.group()], s)

def untok(s):
    return TOK_RE.sub(lambda m: UNTOK[m.group()], s)

def ref_lines(s):
    parts = TOK_RE.split(s)
    return parts[0::2], [UNTOK[x] for x in parts[1::2]]

def offset(s, pos):
    ls, es = ref_lines(s)
    l, c = pos
    return sum(len(ls[i]) + 1 for i in range(l)) + c

def rand_pos(s, rnd):
    ls, es = ref_lines(s)
    l = rnd.randrange(len(ls))
    return (l, rnd.randint(0, len(ls[l])))

def rand_text(rnd):
    alphabet = ["a", "b", "ї", "\t", " ", "\n", "\r\n", "\r", "😀", "\udc98"]
    return "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 12)))

def check(buf, ref, tag):
    got = buf.full_text()
    assert got == untok(ref), (tag, got[:200], ref[:200])
    assert [buf.eol(i) for i in range(len(buf))] == ref_lines(ref)[1] + [""], tag
    ls, es = ref_lines(ref)
    assert len(buf) == len(ls), (tag, len(buf), len(ls))

def fuzz(seed, chunk):
    rnd = random.Random(seed)
    T.CHUNK = chunk
    d = rnd.choice(["\n", "\r\n", "\r"])
    ref = tok("".join(rnd.choice(["x", "y", d, d, "\n", "\r\n"]) for _ in range(rnd.randint(0, 60))))
    ls, es = ref_lines(ref)
    buf = T.Buffer(ls, es + [d], d)
    check(buf, ref, "init")
    for step in range(300):
        a, b = rand_pos(ref, rnd), rand_pos(ref, rnd)
        if b < a:
            a, b = b, a
        op = rnd.random()
        if op < 0.1:
            assert buf.text(a, b) == untok(ref[offset(ref, a):offset(ref, b)])
            continue
        if op < 0.13:
            info = buf.set_default_eol(rnd.choice(["\n", "\r\n", "\r"]))
            ls2, _ = ref_lines(ref)
            ref = TOK[buf.default_eol].join(ls2)
            check(buf, ref, "eolconv")
            if rnd.random() < 0.5:
                buf.restore_eols(info)
                ref = "".join(l + (TOK[buf.eol(i)] if buf.eol(i) else "") for i, l in enumerate(buf.lines_iter()))
            continue
        t = rand_text(rnd)
        keep = rnd.random() < 0.5
        oa, ob = offset(ref, a), offset(ref, b)
        old = buf.text(a, b)
        assert old == untok(ref[oa:ob]), ("text", old, ref[oa:ob])
        ins = tok(t) if keep else T.EOL_SPLIT.sub(lambda m: TOK[buf.default_eol], t)
        endpos = buf.replace(a, b, t, keep_eols=keep)
        ref = ref[:oa] + ins + ref[ob:]
        check(buf, ref, f"step{step}")
        assert offset(ref, endpos) == oa + len(ins), "endpos"
        # undo: put the old text back exactly
        if rnd.random() < 0.3:
            buf.replace(a, endpos, old, keep_eols=True)
            ref = ref[:oa] + tok(old) + ref[oa + len(ins):]
            check(buf, ref, f"undo{step}")

def roundtrip():
    rnd = random.Random(5)
    samples = [b"", b"a", b"\r", b"\n", b"\r\n", b"a\rb\nc\r\nd", b"x\r" * 5 + b"\n",
               os.urandom(9000), bytes(range(256)) * 3, "Привіт\r\nсвіт".encode("cp1251"),
               "Привіт".encode("utf-16-le") + b"\x00", codecs_bom := b"\xef\xbb\xbfabc\r\n"]
    for k in [e.key for e in T.ENCODINGS] + [None]:
        for data in samples:
            for step in (3, 1 << 22):
                T.STEP = step
                r = T.load_file(None, key=k, data=data)
                out = b"".join(T.encoded_pieces(r.buffer, r.enc))
                assert out == data, (k, data[:40], out[:40], r.enc, r.fallback)
    T.STEP = 4 << 20


def wide_escape_guards():
    """Raw-byte U+DC00..U+DCFF escapes must not silently byte-shift wide UTF-16/UTF-32 streams."""
    for key in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
        e = T.BY_KEY[key]
        # Mid-stream 1-byte raw escape -> must raise UnicodeEncodeError
        for sample in ("Header\udcff\nImportant text", "abc\udc00d"):
            raised = False
            try:
                T.encode_text(sample, e)
            except UnicodeEncodeError:
                raised = True
            assert raised, f"{key}: mid-stream unaligned raw escape must raise for {sample!r}"
        # Disallowed cross-encoding raw escapes -> even aligned or EOF escapes must raise
        for sample in ("Header\udcff", "Header\udcff\udcfe\nBody", "a\udc00\udc01\udc02\udc03b"):
            raised = False
            try:
                T.encode_text(sample, e, allow_wide_raw=False)
            except UnicodeEncodeError:
                raised = True
            assert raised, f"{key}: allow_wide_raw=False must raise for {sample!r}"
        # errors="replace" must emit encoded '?', never splice a 1-byte raw byte
        rep = T.encode_text("a\udcffb", e, errors="replace")
        assert rep == "a?b".encode(e.codec), (key, rep)
    # Multi-line buffer where line 0 ends in an unaligned escape -> check_encodable & save_file catch it
    buf = T.Buffer(["abc\udc00", "def"], ["\n", "\n"], "\n")
    first, cnt = T.check_encodable(buf, T.BY_KEY["utf-16-le"], allow_wide_raw=True)
    assert first == (0, 3, "\udc00") and cnt == 1, (first, cnt)
    raised = False
    try:
        b"".join(T.encoded_pieces(buf, T.BY_KEY["utf-16-le"], allow_wide_raw=True))
    except UnicodeEncodeError:
        raised = True
    assert raised, "unaligned escape at end of non-final line must raise"
    # Native UTF-16 trailing odd byte and aligned 2-byte surrogate still round-trip when allow_wide_raw=True
    assert T.encode_text("abc\udc00", T.BY_KEY["utf-16-le"], allow_trailing=True, allow_wide_raw=True) == \
        "abc".encode("utf-16-le") + b"\x00"
    assert T.encode_text("ab\udc00\udcd8cd", T.BY_KEY["utf-16-le"], allow_trailing=False, allow_wide_raw=True) == \
        "ab".encode("utf-16-le") + b"\x00\xd8" + "cd".encode("utf-16-le")


if __name__ == "__main__":
    for seed in range(300):
        fuzz(seed, random.Random(seed).choice([1, 2, 3, 1024]))
    roundtrip()
    wide_escape_guards()
    print("buffer fuzz + round trips OK")
