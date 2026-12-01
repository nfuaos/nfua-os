"""The name-wrapping rules alone (labels.py), with every character 10 wide.   python3 tests/test_labels.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import labels as L
adv = lambda t: 10 * len(t)
fails = []
def check(name, got, want):
    ok = got == want
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "   got %r, want %r" % (got, want)))
    if not ok:
        fails.append(name)
W = 120                                     # 12 characters per line
check("short name: one line", L.wrap("notes.md", adv, W, 2), ["notes.md"])
check("two words: broken at the space", L.wrap("New Text Document.txt", adv, W, 2), ["New Text", "Document.txt"])
r = L.wrap("DE-benchmark-results.txt", adv, W, 2)
check("... two lines, nothing cut on line one", (len(r), "…" in r[0]), (2, False))
check("... the line is filled rather than left at 'DE-'", r, ["DE-benchmark", "-results.txt"])
check("... but a hyphen is used when the rest then fits", L.wrap("DE-benchmark", adv, 100, 2), ["DE-", "benchmark"])
check("hyphen: line ends after it", L.wrap("alpha-betagamma.md", adv, W, 2), ["alpha-", "betagamma.md"])
check("underscore: line ends after it", L.wrap("report_finalversion", adv, W, 2), ["report_", "finalversion"])
check("letters / digits: between them", L.wrap("report_final2024", adv, W, 2), ["report_final", "2024"])
check("dot: the extension stays whole", L.wrap("screenshots.tar.gz", adv, W, 2), ["screenshots", ".tar.gz"])
check("camelCase: between the words", L.wrap("DesktopConcepts", adv, W, 2), ["Desktop", "Concepts"])
check("one unbroken word: between characters", L.wrap("aaaaaaaaaaaaaaaaaaaa", adv, W, 2), ["aaaaaaaaaaaa", "aaaaaaaa"])
check("too long for two lines: the second ends with …",
      L.wrap("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", adv, W, 2), ["aaaaaaaaaaaa", "aaaaaaaaaaa…"])
check("… never on the first of two lines", all("…" not in L.wrap(n, adv, W, 2)[0] for n in (
      "DE-benchmark-2026-11-14-final.txt", "ОченьДлинноеИмяФайлаБезПробелов.txt", "TOP_100_movies_of_all_time.xlsx",
      "ArgonScript (2).ahk", "x" * 60)), True)
check("Cyrillic words: at the spaces", L.wrap("Новый текстовый документ.txt", adv, W, 2), ["Новый", "текстовый д…"])
check("Cyrillic, no spaces: between characters, then …",
      L.wrap("Оченьдлинноеимяфайлабезпробелов", adv, W, 2), ["Оченьдлинное", "имяфайлабез…"])
check("selected: the whole name", "".join(L.wrap("Оченьдлинноеимяфайлабезпробелов", adv, W)), "Оченьдлинноеимяфайлабезпробелов")
for n in ("DE-benchmark-2026-11-14-final.txt", "Новый текстовый документ.txt", "TOP_100_movies_of_all_time.xlsx", "a b c d e f g h i j k l m n o p q r s t"):
    plain, full = L.wrap(n, adv, W, 2), L.wrap(n, adv, W)
    check("selected starts with the same first line: " + n, full[0], plain[0])
    check("selected loses nothing: " + n, "".join(full).replace(" ", ""), n.replace(" ", ""))
    check("no line wider than the cell: " + n, all(adv(l) <= W for l in plain + full), True)
check("one line allowed: cut with …", L.wrap("New Text Document.txt", adv, W, 1), ["New Text Do…"])
check("spaces are tidied", L.wrap("  a   b  ", adv, W, 2), ["a b"])
check("no sliver before a break (x-…)", L.wrap("x-aaaaaaaaaaaaaaaa", adv, W, 2), ["x-aaaaaaaaaa", "aaaaaa"])
check("cap on selected lines", len(L.wrap("a" * 500, adv, W)), 12)
print("%d failed" % len(fails))
sys.exit(1 if fails else 0)
