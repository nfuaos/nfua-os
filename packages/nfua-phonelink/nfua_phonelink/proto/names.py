"""Wire names and limits of the phone protocol (protocol version 8).

Every packet type string of the protocol lives in this file. They are interop identifiers of the
third-party phone app (coordinator OK, 2026-11-20), the same kind of exception as the tray's
StatusNotifierItem names: never shown to the user, never used for our own names.
"""
import re

PROTOCOL_VERSION = 8              # the phone app refuses anything older since 2023
PREFIX = "kdeconnect"

T_IDENTITY = PREFIX + ".identity"
T_PAIR = PREFIX + ".pair"
T_PING = PREFIX + ".ping"
T_BATTERY = PREFIX + ".battery"
T_BATTERY_REQUEST = PREFIX + ".battery.request"
T_CLIPBOARD = PREFIX + ".clipboard"
T_CLIPBOARD_CONNECT = PREFIX + ".clipboard.connect"
T_FINDMYPHONE = PREFIX + ".findmyphone.request"
T_NOTIFICATION = PREFIX + ".notification"
T_NOTIFICATION_REQUEST = PREFIX + ".notification.request"
T_NOTIFICATION_REPLY = PREFIX + ".notification.reply"
T_NOTIFICATION_ACTION = PREFIX + ".notification.action"
T_SHARE = PREFIX + ".share.request"
T_SHARE_UPDATE = PREFIX + ".share.request.update"

TYPE_RE = re.compile(r"^%s(\.[a-z_]+)+$" % PREFIX)

# mDNS service the phone app browses for (used from milestone 2 on, through avahi).
MDNS_SERVICE = "_%s._udp" % PREFIX

# Ports (the firewall rule covers 1714-1764 TCP + UDP).
UDP_PORT = 1716
TCP_MIN, TCP_MAX = 1716, 1764
PAYLOAD_MIN, PAYLOAD_MAX = 1739, 1764

# Limits.
MAX_IDENTITY = 8192               # bytes of one identity line or UDP datagram
MAX_LINE = 16 * 1024 * 1024       # one packet line on a paired link (the phone allows 32 MB)
MAX_PAYLOAD = 64 * 1024 ** 3      # 64 GiB: larger declared payloads are refused
MAX_UNPAIRED = 16                 # links to unpaired devices at the same time
RATE_LIMIT_S = 0.5                # one connection per address / device id per half second
PAIR_TIMEOUT_S = 30.0
PAIR_CLOCK_SKEW_S = 1800          # pairing requests whose clock is further off are refused
HANDSHAKE_TIMEOUT_S = 10.0
IDENTITY_TIMEOUT_S = 5.0
PAYLOAD_ACCEPT_TIMEOUT_S = 30.0
