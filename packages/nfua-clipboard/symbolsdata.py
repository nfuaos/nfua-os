"""Kaomoji and symbol groups for the emoji picker (plain text, no emoji font needed).
SYMBOLS: group -> [(text, name), ...]; names come from unicodedata, so search works on them."""
import unicodedata

KAOMOJI = [
    ("(╯°□°)╯︵ ┻━┻", "table flip angry"), ("┬─┬ ノ( ゜-゜ノ)", "put table back calm"),
    ("¯\\_(ツ)_/¯", "shrug whatever"), ("( ͡° ͜ʖ ͡°)", "lenny smirk"), ("ಠ_ಠ", "disapproval look stare"),
    ("(•_•)", "deadpan neutral"), ("(ノ◕ヮ◕)ノ*:･ﾟ✧", "sparkle happy throw"), ("(｡◕‿◕｡)", "cute happy"),
    ("(´• ω •`)", "cute shy"), ("(≧▽≦)", "joy laugh"), ("(^_^)", "smile happy"), ("(^o^)", "open smile"),
    ("(T_T)", "crying sad tears"), ("(;_;)", "sad cry"), ("(╥﹏╥)", "crying sad"), ("(ー_ー)!!", "annoyed"),
    ("(¬_¬)", "unimpressed side eye"), ("(-_-)", "tired meh"), ("(>_<)", "frustrated pain"),
    ("(*_*)", "starry eyed amazed"), ("(o_O)", "confused surprised"), ("(O_O)", "shocked wide eyes"),
    ("(╬ಠ益ಠ)", "furious rage"), ("(҂◡_◡)", "ready fight"), ("(ง •̀_•́)ง", "determined fight"),
    ("ヽ(•‿•)ノ", "cheer hello wave"), ("ʕ•ᴥ•ʔ", "bear cute"), ("(=^･ω･^=)", "cat neko"),
    ("(｡•́︿•̀｡)", "sad worried"), ("( ˘ ³˘)♥", "kiss love"), ("(づ｡◕‿‿◕｡)づ", "hug"),
    ("( ˙▿˙ )", "calm smile"), ("¯\\(°_o)/¯", "shrug confused"), ("(☞ﾟヮﾟ)☞", "point you"),
    ("☜(ﾟヮﾟ☜)", "point there"), ("(ᵔᴥᵔ)", "dog happy"), ("(◕‿◕)♡", "love"), ("(งツ)ว", "fight smile"),
    ("orz", "bow defeated failure"), ("m(_ _)m", "bow apology thanks"), ("\\(^o^)/", "hooray banzai"),
    ("(︶︹︶)", "sad bored"), ("(ಥ﹏ಥ)", "crying"), ("(・ω・)", "calm cute"), ("(*^‿^*)", "happy blush"),
    ("☆*:.｡.o(≧▽≦)o.｡.:*☆", "celebrate party joy"), ("(─‿‿─)", "peaceful content"),
]

_RANGES = [
    ("Punctuation", [(0x00A1, 0x00BF), (0x2010, 0x2027), (0x2030, 0x205E), (0x3001, 0x3003), (0x300A, 0x300F)]),
    ("Currency", [(0x0024, 0x0024), (0x00A2, 0x00A5), (0x20A0, 0x20C0), (0x058F, 0x058F), (0x060B, 0x060B),
                  (0x09F2, 0x09F3), (0x0E3F, 0x0E3F), (0xFDFC, 0xFDFC), (0xFE69, 0xFE69), (0xFF04, 0xFF04)]),
    ("Math", [(0x00B1, 0x00B1), (0x00D7, 0x00D7), (0x00F7, 0x00F7), (0x2200, 0x22FF), (0x2A00, 0x2A0C),
              (0x2070, 0x2079), (0x2080, 0x2089), (0x00BC, 0x00BE), (0x2150, 0x218B), (0x221E, 0x221E)]),
    ("Arrows", [(0x2190, 0x21FF), (0x27F0, 0x27FF), (0x2900, 0x297F), (0x2B00, 0x2B11), (0x2B60, 0x2B73)]),
    ("Shapes & misc", [(0x2500, 0x259F), (0x25A0, 0x25FF), (0x2600, 0x2605), (0x2606, 0x2613), (0x2660, 0x266F),
                       (0x2713, 0x2718), (0x2720, 0x2767), (0x2776, 0x2793), (0x2460, 0x2473), (0x2022, 0x2022)]),
    ("Latin", [(0x00C0, 0x00FF), (0x0100, 0x017F), (0x0180, 0x01BF), (0x00A9, 0x00AE), (0x00B5, 0x00B6),
               (0x1E00, 0x1E3F)]),
    ("Greek", [(0x0391, 0x03A9), (0x03B1, 0x03C9), (0x0386, 0x038F), (0x03AC, 0x03CE)]),
    ("Cyrillic", [(0x0400, 0x045F), (0x0490, 0x0491), (0x0410, 0x044F)]),
]


def _build():
    out = {}
    for group, ranges in _RANGES:
        seen, items = set(), []
        for lo, hi in ranges:
            for cp in range(lo, hi + 1):
                ch = chr(cp)
                if ch in seen:
                    continue
                cat = unicodedata.category(ch)
                if cat[0] in ("C", "Z") or cat == "Mn":
                    continue
                if group in ("Latin", "Greek", "Cyrillic") and cat not in ("Lu", "Ll", "So", "Lt", "Lo", "Lm", "Sk"):
                    continue
                seen.add(ch)
                items.append((ch, unicodedata.name(ch, "").lower()))
        out[group] = items
    return out


SYMBOLS = _build()
