"""The Task View glyph: concept A "stacked cards"
(ours): a front window and one
card behind it, up and to the right, 2 px strokes on the 40 px grid, the front's inside cleared.

Drawn here at EXACTLY the device size of the button's icon (icon_size x screen scale: 24 / 32 /
40 / 48 px ...), every edge and stroke on whole pixels, one ink colour, alpha only 0 or 255: never
a picture scaled at draw time (the old 40 px picture was stretched to 48 and blurred).
icons/taskview.svg is the same drawing as a vector (the slot taskbar.taskview).

    render(px, rgb)  -> px * px * 4 bytes RGBA
    pixbuf(px, light) -> GdkPixbuf in the bar's ink (white on the dark bar, black on the light one)
"""
GRID = 40
BACK = (13, 8, 35, 26)        # x0, y0, x1, y1 on the 40 px grid, x1 / y1 exclusive
FRONT = (6, 14, 28, 32)
STROKE = 2
INK = {"dark": (255, 255, 255), "light": (0, 0, 0)}


def geometry(px):
    """(back box, front box, stroke) in device pixels for a px x px icon."""
    k = px / float(GRID)

    def box(b):
        return tuple(int(round(v * k)) for v in b)
    return box(BACK), box(FRONT), max(1, int(round(STROKE * k)))


def render(px, rgb=(255, 255, 255)):
    back, front, s = geometry(px)
    on = bytearray(px * px)

    def outline(b, value=1):
        x0, y0, x1, y1 = b
        for y in range(max(0, y0), min(px, y1)):
            for x in range(max(0, x0), min(px, x1)):
                if x < x0 + s or x >= x1 - s or y < y0 + s or y >= y1 - s:
                    on[y * px + x] = value
    outline(back)
    x0, y0, x1, y1 = front                    # the front window hides the card behind it
    for y in range(max(0, y0), min(px, y1)):
        for x in range(max(0, x0), min(px, x1)):
            on[y * px + x] = 0
    outline(front)
    out = bytearray(px * px * 4)
    r, g, b = rgb
    for i, v in enumerate(on):
        if v:
            out[i * 4:i * 4 + 4] = bytes((r, g, b, 255))
    return bytes(out)


def pixbuf(px, light=False):
    from gi.repository import GdkPixbuf, GLib
    data = render(px, INK["light" if light else "dark"])
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(data), GdkPixbuf.Colorspace.RGB, True, 8, px, px, px * 4)


def svg():
    """The drawing as a one-colour (currentColor) SVG on the 40 px grid."""
    def rects(b):
        x0, y0, x1, y1 = b
        s = STROKE
        return ['<rect x="%d" y="%d" width="%d" height="%d"/>' % r for r in
                ((x0, y0, x1 - x0, s), (x0, y1 - s, x1 - x0, s), (x0, y0, s, y1 - y0), (x1 - s, y0, s, y1 - y0))]
    x0, y0, x1, y1 = FRONT
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40" width="40" height="40">\n'
            '  <defs><mask id="front"><rect width="40" height="40" fill="white"/>'
            '<rect x="%d" y="%d" width="%d" height="%d" fill="black"/></mask></defs>\n'
            '  <g fill="currentColor" mask="url(#front)">%s</g>\n'
            '  <g fill="currentColor">%s</g>\n</svg>\n'
            % (x0, y0, x1 - x0, y1 - y0, "".join(rects(BACK)), "".join(rects(FRONT))))


if __name__ == "__main__":
    import sys
    sys.stdout.write(svg())
