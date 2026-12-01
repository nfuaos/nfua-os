"""The shell-wide font-smoothing setting (nfua_common.fonts), plus the sentence the windows show
under their samples."""

from nfua_common import fonts as _lib

setting_file = _lib.setting_file
smoothing = _lib.smoothing
is_smooth = _lib.is_smooth
status_fields = _lib.status_fields
on_change = _lib.on_change


def describe():
    """The sentence the windows show under their samples."""
    if is_smooth():
        return "Shown with font smoothing on (smooth edges), as text looks on this PC."
    return "Shown with font smoothing off (hard pixels), as text looks on this PC."


def qt_font(font, smooth=None):
    """A copy of the QFont with the antialias / hinting of the setting."""
    return _lib.qt_font(font, smooth)
