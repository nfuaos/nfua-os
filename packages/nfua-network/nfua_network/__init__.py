"""Network Settings for NFUA OS: NetworkManager's devices, connections, IP settings and Wi-Fi.

The display name lives in ONE constant (NAME); the program, window class and socket use APP.
"""
APP = "nfua-network"            # command, window class, socket, desktop file
ID = "network"                  # nfua_common.paths app name (~/.config/nfua/network), harness id
NAME = "Network Settings"       # what the user calls it (one place: the user may rename it)
ADAPTERS_NAME = "Network Connections"
VERSION = "0.1.0"
