"""Icon sizes at a fractional shell scale (125 / 150 / 175 %): snapped to a size a picture really has.

At a fractional scale GTK draws at the whole scale 1 and the bar's sizes are multiplied by S
(config.fractional_scale): a 24 px app icon becomes 30 / 36 / 42 px, sizes no icon theme ships as
a PNG, so GTK blew the nearest file up or down with a bilinear filter (soft icons). Here the size is
moved to the nearest size the picture exists in (theme folders, the file itself, a window's own
pictures), as long as that is close (within 15 %); a tie goes to the larger one:

    125 %: app 30 -> 32, tray 20          150 %: app 36 -> 40 or 32, tray 24
    175 %: app 42 -> 40 / 48, tray 28 -> 32

A vector picture (SVG) is drawn at the exact size (it is sharp there). At a whole scale (100 %,
200 %) nothing is moved: mult 1.0 returns the size as it is, so those bars stay pixel for pixel.
No GTK here (widgets.native_size asks the icon theme and calls nearest())."""

# The tray slot's own sizes (the notification area: one slot for every icon, filled by tray.pick from
# whatever the app offers): the sizes tray pictures are made in.
TRAY_LADDER = (16, 20, 24, 32, 40, 48, 64)


def window(n):
    """How far a size may move: 15 % of it, at least 2 px (30 -> 25..35, 36 -> 31..41, 42 -> 36..48)."""
    return max(2, int(n * 0.15 + 0.5))


def nearest(n, sizes, limit=None):
    """The size of SIZES nearest to N within window(N) (and at most LIMIT), a tie the larger one;
    None when none is close enough."""
    n = int(n)
    w = window(n)
    cands = sorted({int(s) for s in sizes if s and int(s) > 0 and abs(int(s) - n) <= w
                    and (limit is None or int(s) <= limit)})
    if not cands:
        return None
    return min(cands, key=lambda s: (abs(s - n), -s))


def snap(n, sizes, mult, limit=None):
    """N moved to the nearest of SIZES at a fractional scale (MULT != 1), else N as it is."""
    if not mult or float(mult) == 1.0:
        return int(n)
    s = nearest(n, sizes, limit)
    return int(n) if s is None else s


def tray_slot(n, mult):
    """The notification area's icon slot at a fractional scale: the nearest tray size (20 / 24 / 32)."""
    return snap(n, TRAY_LADDER, mult)
