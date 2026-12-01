"""NFUA Phone Link: the phone's notifications, files, links, clipboard and "find my phone" on the PC.

The phone runs the free open-source companion app named in `interop.PHONE_APP_NAME`; this package
is our own client of its LAN protocol (`proto`). No toolkit is imported here.
"""
APP = "phonelink"                 # nfua_common.paths app name: ~/.config/nfua/phonelink
COMMAND = "nfua-phonelink"
DISPLAY_NAME = "Phone Link"       # the ONE place of the user-visible name (the user may rename it)
VERSION = "0.1.0"
