"""Security (NFUA OS): one page that says whether this PC is protected.

Tiles for the firewall, updates, restore points, backup, disk encryption, Secure Boot, the
account, firmware and an optional virus scanner. Every tile is read through the app that owns
it (its `--list --json`) or a read-only system tool, and its button opens that app; this app
never changes the system itself.

The checks (`checks`, `probes`) are standard library only; the window is in `nfua_security.ui`.
"""
APP = "nfua-security"            # command, window class
CFG_APP = "security"             # ~/.config/nfua/security
DISPLAY_NAME = "NFUA Security"   # the ONE place of the shown name (branding guide)
VERSION = "0.1.0"
