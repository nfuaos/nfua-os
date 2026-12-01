"""How an icon's name is broken into lines (standard desktop wrapping rules).  No Qt: the caller
gives `adv(text) -> width`, so this is tested alone (tests/test_labels.py).

  * a line ends, by preference, at a space (the space goes), after a hyphen or an underscore,
    before a dot, or between the words of camelCase / a letter and a digit run ("fooBar",
    "IMG2024");
  * a piece with no such place that is still too long for a line is broken between characters,
    and so is one whose only such place would leave the line less than half full while the rest
    still would not fit below;
  * an unselected name gets at most `max_lines` lines and what is left over ends the last line
    with "…"; a selected name (max_lines=None) shows all of it;
  * both start with the same lines, so selecting an icon only adds lines below.
"""
ELLIPSIS = "…"


def _soft(text, i):
    """May a line end before text[i] (0 < i < len)?  Returns 2 at a space, 1 at a softer place."""
    a, b = text[i - 1], text[i]
    if b == " ":
        return 2
    if a == " ":
        return 0                            # never start a line inside the gap
    if a in "-_‐–—" and b not in "-_‐–—. ":
        return 1
    if b == "." and a != "." and i + 1 < len(text) and text[i + 1] not in ". ":
        return 1
    if a.islower() and b.isupper():
        return 1
    if (a.isalpha() and b.isdigit()) or (a.isdigit() and b.isalpha()):
        return 1
    return 0


def _fit(text, adv, width):
    """Number of leading characters of text that fit into width (at least 1)."""
    lo, hi = 1, len(text)
    if adv(text) <= width:
        return hi
    while lo < hi:                          # widths grow with length: binary search
        mid = (lo + hi + 1) // 2
        if adv(text[:mid]) <= width:
            lo = mid
        else:
            hi = mid - 1
    return lo


def elide(text, adv, width):
    """text cut so that it fits with "…" at its end."""
    if adv(text) <= width:
        return text
    n = len(text)
    while n > 0:
        cand = text[:n].rstrip(" .-_") or text[:n]
        if adv(cand + ELLIPSIS) <= width:
            return cand + ELLIPSIS
        n -= 1
    return ELLIPSIS


def wrap(text, adv, width, max_lines=None, cap=12):
    """The lines of a name.  max_lines=None: all of it (at most `cap` lines, the last cut)."""
    text = " ".join(text.split())
    limit = max_lines if max_lines else cap
    lines = []
    rest = text
    while rest:
        if adv(rest) <= width:
            lines.append(rest)
            break
        if len(lines) == limit - 1:
            lines.append(elide(rest, adv, width))
            break
        n = _fit(rest, adv, width)
        cut = 0
        for i in range(min(n, len(rest) - 1), 0, -1):       # the last place a line may end
            kind = _soft(rest, i)
            if kind == 2:
                cut = i
                break
            if kind and adv(rest[:i]) <= width:
                # after a hyphen / before a dot etc. only when that keeps the line at least half
                # full or lets all the rest fit below; else more of the name shows when the line
                # is simply filled ("DE-benchmark" / "-results.txt", not "DE-" / "benchmark-r…")
                if 2 * i >= n or adv(rest[i:]) <= width:
                    cut = i
                    break
        if n < len(rest) and rest[n] == " ":                # the line is exactly full at a space
            cut = n
        if not cut:
            cut = n                                         # no such place: between characters
        lines.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return lines or [text]
