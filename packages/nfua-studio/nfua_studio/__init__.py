"""NFUA Studio: the personalization editor of NFUA OS.

Stage A: every icon slot of every app (the apps' `assets/slots.json` + the library's shared
slots), its guidelines, change / reset / import / export. The user's choices live in ONE user
file the library reads on top of the manifests (`userlayer`); no app repo is ever edited.

The data layer (catalog, userlayer, picture, packs, guide) is standard library only, except
`picture.inspect`, which reads pictures with Qt; the window is in `nfua_studio.ui`.
"""
APP = "nfua-studio"             # command, window class, config folder name
SHORT = "studio"                # paths.config_dir / data_dir name
DISPLAY_NAME = "NFUA Studio"    # the ONE place of the shown name
VERSION = "0.1.0"
