"""NFUA Overlay: instant replay, recording, screenshots, FPS / GPU stats and benchmark runs
over full-screen games.

Parts: `plan` (what the capture runs: pure functions), `ring` (the replay ring of segments in
RAM), `audio` (the sound tracks, mic mute), `games` (clip names), `engine` (the capture daemon),
`gate` (agent sessions and test harnesses never capture the real screen or microphone).
"""
APP = "nfua-overlay"            # command, window class, socket name
SHORT = "overlay"               # folder name under ~/.config/nfua, ~/.local/state/nfua, $XDG_RUNTIME_DIR/nfua
DISPLAY_NAME = "NFUA Overlay"   # the ONE place of the shown name
VERSION = "0.1.0"
