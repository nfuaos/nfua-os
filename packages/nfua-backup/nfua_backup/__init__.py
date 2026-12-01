"""Backup and Restore (NFUA OS): versioned backups of files and settings to any folder or drive
the user picks, an optional schedule, restore by date.

The engine (settings, drives, engine, restore, schedule, conditions, runner, listing) is standard
library + rsync only; the window is in `nfua_backup.ui`.
"""
APP = "nfua-backup"                  # command, window class
CFG_APP = "backup"                   # ~/.config/nfua/backup, ~/.local/state/nfua/backup
DISPLAY_NAME = "Backup and Restore"  # the ONE place of the shown name
VERSION = "0.1.0"
FOLDER = "NFUA Backup"               # the folder made on the backup drive
