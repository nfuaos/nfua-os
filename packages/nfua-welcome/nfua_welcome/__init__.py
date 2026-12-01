"""Welcome (NFUA OS): the first sign-in setup. Three short steps, each one skippable:
keyboard layouts and the switch key, the look (desktop style, light / dark, accent colour,
folder style, window corners, wallpaper), and optional components (handed to App Installer).
Shows once per user.

The logic (marker, safety, keyboard, studio, extras, finish) is standard library only; the
window is in `nfua_welcome.ui`.
"""
APP = "nfua-welcome"          # command, window class
CFG_APP = "welcome"           # ~/.config/nfua/welcome
DISPLAY_NAME = "Welcome"      # the ONE place of the shown name
VERSION = "0.1.0"
