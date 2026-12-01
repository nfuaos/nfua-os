"""Spoken editing while dictating: what one transcribed piece does to the text (standard library only).

    edit.plan_piece("Hello there. New line. How are you?", prev="")
        -> {"kind": "text", "text": "Hello there.\\nHow are you? ", "backspace": 0}
    edit.plan_piece("Delete that.", prev="How are you? ")
        -> {"kind": "delete", "count": 13}          # BackSpace over the last piece
    edit.plan_piece("Comma", prev="Hello ")
        -> {"kind": "text", "text": ", ", "backspace": 1}

`prev` is the piece pasted last in this session ("" at its start). A piece that continues a
sentence (the previous one did not end with . ! ? or a line break) starts with a small letter
("I" and acronyms stay); punctuation never gets a space before it. English and Ukrainian words.
"""
import re

COMMANDS = {"delete that": "delete", "scratch that": "delete", "delete the last sentence": "delete",
            "undo": "undo", "undo that": "undo",
            "видали це": "delete", "видали останнє": "delete", "відміни": "undo", "скасуй це": "undo"}
PUNCT = {"comma": ",", "period": ".", "full stop": ".", "dot": ".", "question mark": "?", "exclamation mark": "!",
         "exclamation point": "!", "colon": ":", "semicolon": ";", "dash": " —",
         "кома": ",", "крапка": ".", "знак питання": "?", "знак оклику": "!", "двокрапка": ":", "тире": " —"}
BREAKS = [(r"new paragraph|новий абзац", "\n\n"), (r"new line|next line|новий рядок", "\n")]
_END = re.compile(r"(?:[.!?…]|\n)\s*$")


def _key(text):
    return re.sub(r"[\s.!?,;:]+$", "", (text or "").strip().lower()).strip()


def plan_piece(text, prev=""):
    """What to do with one transcribed piece: {"kind": "text", "text", "backspace"} (paste, after
    that many BackSpaces), {"kind": "delete", "count"} or {"kind": "undo"}."""
    key = _key(text)
    if key in COMMANDS:
        kind = COMMANDS[key]
        return {"kind": kind, "count": len(prev)} if kind == "delete" else {"kind": kind}
    if key in PUNCT:
        mark = PUNCT[key]
        return {"kind": "text", "text": mark + " ", "backspace": 1 if prev.endswith(" ") and not mark.startswith(" ") else 0}
    t = (text or "").strip()
    for pat, rep in BREAKS:
        t = re.sub(r"\s*\b(?:%s)\b[,.!?]?\s*" % pat, rep, t, flags=re.I)
    t = re.sub(r"[ \t]+\n", "\n", t)
    if prev and not _END.search(prev) and t[:1].isupper() and not re.match(r"I\b|I'", t) \
            and not (len(t) > 1 and t[1].isupper()):
        t = t[0].lower() + t[1:]                        # continues the sentence before
    if prev and _END.search(prev.rstrip(" ")) and t[:1].islower():
        t = t[0].upper() + t[1:]                        # a new sentence
    backspace = 1 if prev.endswith(" ") and (t[:1] in ",.;:!?" or t.startswith("\n")) else 0
    return {"kind": "text", "text": t if t.endswith("\n") else t + " ", "backspace": backspace}
