"""Clock (NFUA OS): named timers, a stopwatch with laps, focus rounds and alarms.

The logic (`engine`, `store`, `durations`) is standard library only and takes its time from an
injected clock; the background holder of the timers and the window are in `service` and `ui`.
"""
APP = "nfua-clock"              # command, window class, socket name
SHORT = "clock"                 # folder name under ~/.config/nfua, ~/.local/state/nfua, $XDG_RUNTIME_DIR/nfua
DISPLAY_NAME = "Clock"          # the ONE place of the shown name
VERSION = "0.1.0"
TABS = ("timer", "stopwatch", "focus", "alarm")
TAB_TITLES = {"timer": "Timer", "stopwatch": "Stopwatch", "focus": "Focus", "alarm": "Alarm"}
