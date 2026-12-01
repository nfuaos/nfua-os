#!/usr/bin/env python3
"""Taskbar icons for the Xfce Action Center button (genmon plugin, see xfce/README.md).

A speech bubble: outline when
nothing is unread, filled with text lines + blue #0078d7 badge (1-9, 9+) otherwise.
Written as SVG icons into ~/.local/share/icons/hicolor/scalable/apps/ so GTK draws them
crisp at any panel size and scale:  nfua-ac-bubble, nfua-ac-bubble-1 ... -9, nfua-ac-bubble-9plus
(white glyph, for the dark taskbar) and the same names + "-light" (nfua-ac-bubble-light,
nfua-ac-bubble-3-light, nfua-ac-bubble-9plus-light: dark glyph for the LIGHT taskbar of the
shell-wide mode, key "shell"; same blue badge).  Pick: name + ("-light" if shell is light).
"""
import os
import subprocess

OUT = os.path.expanduser("~/.local/share/icons/hicolor/scalable/apps")
PATH = ("M 3 1.5 L 21 1.5 Q 23 1.5 23 3.5 L 23 15.5 Q 23 17.5 21 17.5 L 11 17.5 L 5 22.5 "
        "L 5 17.5 L 3 17.5 Q 1 17.5 1 15.5 L 1 3.5 Q 1 1.5 3 1.5 Z")
# icon canvas 32x32: the bubble (drawn in a 24 box) scaled 1.3x to fill it (2026-11-12, user: larger)
T = 'transform="translate(0.4 0.6) scale(1.3)"'
# (glyph, cut-out lines / badge rim = the bar's colour) per taskbar mode
INK = {"": ("#ffffff", "#202020"), "-light": ("#1a1a1a", "#f0f0f0")}


def outline(glyph):
    return f'<path {T} d="{PATH}" fill="none" stroke="{glyph}" stroke-width="1.2"/>'


def filled(glyph, bar):
    return (f'<path {T} d="{PATH}" fill="{glyph}"/>'
            f'<path {T} d="M 5 6 L 19 6 M 5 9.5 L 19 9.5 M 5 13 L 14 13" '
            f'stroke="{bar}" stroke-width="1.2"/>')


def svg(body):
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">'
            + body + '</svg>\n')


def badge(text, bar="#202020"):
    fs = 11 if len(text) == 1 else 9
    return (f'<circle cx="24.5" cy="23.5" r="7.5" fill="#0078d7" stroke="{bar}" stroke-width="1"/>'
            f'<text x="24.5" y="{23.5 + fs * 0.36:.1f}" text-anchor="middle" font-family="sans-serif" '
            f'font-weight="bold" font-size="{fs}" fill="#ffffff">{text}</text>')


def main():
    os.makedirs(OUT, exist_ok=True)
    files = {}
    for sfx, (glyph, bar) in INK.items():
        files["nfua-ac-bubble" + sfx] = svg(outline(glyph))
        for n in range(1, 10):
            files[f"nfua-ac-bubble-{n}{sfx}"] = svg(filled(glyph, bar) + badge(str(n), bar))
        files["nfua-ac-bubble-9plus" + sfx] = svg(filled(glyph, bar) + badge("9+", bar))
    for name, data in files.items():
        with open(os.path.join(OUT, name + ".svg"), "w") as f:
            f.write(data)
    # The cache belongs in the theme folder (~/.local/share/icons/hicolor): a stale hicolor cache
    # hides new icons (GTK trusts it) and the button showed a broken image under Xfce.
    subprocess.run(["gtk-update-icon-cache", "-f", "-t", os.path.dirname(os.path.dirname(OUT))],
                   capture_output=True)
    print(f"{len(files)} icons in {OUT}")


if __name__ == "__main__":
    main()
