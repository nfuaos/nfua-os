"""Sticky Notes (NFUA OS): small quick notes on the desktop.

The notes (`store`) are standard library only: one JSON file per note, written atomically, so a
crash or a broken file costs at most the last fraction of a second of one note. The windows,
the notes list and the tray entry are in `ui`.
"""
APP = "nfua-sticky"             # command, window class, socket name
SHORT = "sticky"                # folder name under ~/.config/nfua, ~/.local/share/nfua
DISPLAY_NAME = "Sticky Notes"   # the ONE place of the shown name
VERSION = "0.1.0"
KEEP_DELETED_DAYS = 7           # a deleted note stays in "Recently deleted" this long
