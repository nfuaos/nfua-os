"""Game Library (NFUA OS): one launcher for the Steam library and the games in ~/Games.

The readers (`vdf`, `steam`, `local`, `library`) are standard library only and never write a
file of Steam's or of a game; per-game choices (`profiles`), the links to Game Mode, Performance
Presets and the NFUA Overlay (`links`) and starting a game (`launch`) are separate. The window
is in `ui`.
"""
APP = "nfua-games"              # command, window class, socket name
SHORT = "games"                 # folder name under ~/.config/nfua, ~/.local/state/nfua, ...
DISPLAY_NAME = "Game Library"   # the ONE place of the shown name
VERSION = "0.1.0"
