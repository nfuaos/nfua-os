"""Import photos and videos (NFUA OS): copy new photos and videos from a phone (MTP / iPhone),
a camera or a memory card into Pictures and Videos, grouped by date, without duplicates.

The engine (devices, gioio, media, scan, plan, state, importer, listing) is standard library plus
the `gio` command; the window is in `nfua_import.ui`.
"""
APP = "nfua-import"                          # command, window class, desktop file
CFG_APP = "import"                           # ~/.config/nfua/import, ~/.local/state/nfua/import
DISPLAY_NAME = "Import photos and videos"    # the ONE place of the shown name
VERSION = "0.1.0"
