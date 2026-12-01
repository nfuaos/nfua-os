"""Resource Monitor (NFUA OS): live CPU, memory, disk and network use per process.

The data layer (procfs, sampler, sockets, details, actions, listing) is standard library only;
the window is in `nfua_resmon.ui`.
"""
APP = "nfua-resmon"             # command, window class, config folder name
DISPLAY_NAME = "Resource Monitor"   # the ONE place of the shown name
VERSION = "0.1.0"
TABS = ("overview", "cpu", "memory", "disk", "network")
TAB_TITLES = {"overview": "Overview", "cpu": "CPU", "memory": "Memory", "disk": "Disk",
              "network": "Network"}
