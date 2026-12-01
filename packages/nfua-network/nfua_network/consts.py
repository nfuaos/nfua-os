"""NetworkManager's numbers (from its public D-Bus API) and the words this program shows for them."""

BUS = "org.freedesktop.NetworkManager"
ROOT = "/org/freedesktop/NetworkManager"
SETTINGS = ROOT + "/Settings"
IFACE = "org.freedesktop.NetworkManager"
I_SETTINGS = IFACE + ".Settings"
I_CONN = IFACE + ".Settings.Connection"
I_DEVICE = IFACE + ".Device"
I_WIRED = IFACE + ".Device.Wired"
I_WIRELESS = IFACE + ".Device.Wireless"
I_AP = IFACE + ".AccessPoint"
I_ACTIVE = IFACE + ".Connection.Active"
I_IP4 = IFACE + ".IP4Config"
I_IP6 = IFACE + ".IP6Config"
I_DHCP4 = IFACE + ".DHCP4Config"
I_DHCP6 = IFACE + ".DHCP6Config"
I_CHECKPOINT = IFACE + ".Checkpoint"
PROPS = "org.freedesktop.DBus.Properties"
NO_PATH = "/"

# NMDeviceType
DEVICE_KINDS = {
    0: "unknown", 1: "ethernet", 2: "wifi", 5: "bluetooth", 6: "olpc-mesh", 7: "wimax", 8: "modem",
    9: "infiniband", 10: "bond", 11: "vlan", 12: "adsl", 13: "bridge", 14: "generic", 15: "team",
    16: "tun", 17: "ip-tunnel", 18: "macvlan", 19: "vxlan", 20: "veth", 21: "macsec", 22: "dummy",
    23: "ppp", 24: "ovs-interface", 25: "ovs-port", 26: "ovs-bridge", 27: "wpan", 28: "6lowpan",
    29: "wireguard", 30: "wifi-p2p", 31: "vrf", 32: "loopback", 33: "hsr", 34: "ipvlan",
}
KIND_WORDS = {
    "ethernet": "Ethernet", "wifi": "Wi-Fi", "bluetooth": "Bluetooth", "modem": "Mobile broadband",
    "bridge": "Bridge", "bond": "Bond", "vlan": "VLAN", "team": "Team", "tun": "VPN tunnel",
    "wireguard": "WireGuard VPN", "ip-tunnel": "IP tunnel", "loopback": "Loopback", "veth": "Virtual Ethernet",
    "macvlan": "Virtual adapter", "dummy": "Virtual adapter", "generic": "Network adapter", "vpn": "VPN",
}
HIDDEN_KINDS = ("loopback", "wifi-p2p", "ovs-port", "ovs-bridge")

# NMDeviceState
UNKNOWN, UNMANAGED, UNAVAILABLE, DISCONNECTED = 0, 10, 20, 30
PREPARE, CONFIG, NEED_AUTH, IP_CONFIG, IP_CHECK, SECONDARIES = 40, 50, 60, 70, 80, 90
ACTIVATED, DEACTIVATING, FAILED = 100, 110, 120
ACTIVATING_STATES = (PREPARE, CONFIG, NEED_AUTH, IP_CONFIG, IP_CHECK, SECONDARIES)

# NMDeviceStateReason (the ones we name)
R_NO_SECRETS, R_SUPPLICANT_DISCONNECT, R_SUPPLICANT_CONFIG_FAILED, R_SUPPLICANT_FAILED, R_SUPPLICANT_TIMEOUT = 7, 8, 9, 10, 11
R_DHCP_FAILED, R_CARRIER, R_USER_REQUESTED, R_SSID_NOT_FOUND = 17, 40, 39, 53
WRONG_KEY_REASONS = (R_NO_SECRETS, R_SUPPLICANT_DISCONNECT, R_SUPPLICANT_TIMEOUT)
REASON_WORDS = {
    4: "the settings could not be applied", 5: "no IP address was offered", 6: "the IP address expired",
    7: "the network asked for a key that was not given or not accepted",
    8: "the Wi-Fi network ended the connection", 9: "the Wi-Fi settings were not accepted",
    10: "the Wi-Fi connection failed", 11: "the Wi-Fi network did not answer in time",
    15: "the address service could not start", 16: "the address service failed", 17: "no IP address was offered",
    35: "the adapter's firmware is missing", 36: "the adapter was removed", 38: "the connection profile was removed",
    39: "you disconnected it", 40: "the cable was unplugged", 53: "the network was not found",
}

# NMActiveConnectionState
AC_UNKNOWN, AC_ACTIVATING, AC_ACTIVATED, AC_DEACTIVATING, AC_DEACTIVATED = 0, 1, 2, 3, 4

# NMState (global)
NM_STATE_WORDS = {0: "unknown", 10: "asleep", 20: "disconnected", 30: "disconnecting", 40: "connecting",
                  50: "connected (local only)", 60: "connected (site only)", 70: "connected"}
# NMConnectivityState
CONN_UNKNOWN, CONN_NONE, CONN_PORTAL, CONN_LIMITED, CONN_FULL = 0, 1, 2, 3, 4
CONNECTIVITY_WORDS = {0: "Unknown", 1: "No network access", 2: "Sign-in page (portal)",
                      3: "No Internet access", 4: "Internet"}

# NMMetered
METERED_UNKNOWN, METERED_YES, METERED_NO, METERED_GUESS_YES, METERED_GUESS_NO = 0, 1, 2, 3, 4

# NM80211ApFlags / NM80211ApSecurityFlags
AP_PRIVACY = 0x1
SEC_KEY_MGMT_PSK, SEC_KEY_MGMT_8021X, SEC_KEY_MGMT_SAE = 0x100, 0x200, 0x400
SEC_KEY_MGMT_OWE, SEC_KEY_MGMT_OWE_TM, SEC_KEY_MGMT_EAP_SUITE_B_192 = 0x800, 0x1000, 0x2000
SECURITY_WORDS = {"open": "Open", "wep": "Secured (WEP, outdated)", "wpa-psk": "Secured",
                  "sae": "Secured (WPA3)", "owe": "Open (encrypted)", "wpa-eap": "Secured (enterprise)"}

# NMCheckpointCreateFlags
CP_DESTROY_ALL, CP_DELETE_NEW_CONNECTIONS, CP_DISCONNECT_NEW_DEVICES, CP_ALLOW_OVERLAPPING = 0x1, 0x2, 0x4, 0x8
# NMSettingsUpdate2Flags
UPDATE2_TO_DISK, UPDATE2_IN_MEMORY = 0x1, 0x2

# Ethernet wake-on-LAN flags (802-3-ethernet.wake-on-lan)
WOL_DEFAULT, WOL_MAGIC, WOL_IGNORE = 0x1, 0x40, 0x8000

# the wired / wireless section of a profile, by profile type
LINK_SECTION = {"802-3-ethernet": "802-3-ethernet", "802-11-wireless": "802-11-wireless"}
PROFILE_KINDS = {"802-3-ethernet": "ethernet", "802-11-wireless": "wifi", "bridge": "bridge", "bond": "bond",
                 "vlan": "vlan", "vpn": "vpn", "wireguard": "wireguard", "gsm": "modem", "cdma": "modem",
                 "bluetooth": "bluetooth", "loopback": "loopback", "tun": "tun", "team": "team"}

# NMDeviceWifiCapabilities / NM80211Mode
WIFI_CAP_AP, WIFI_CAP_FREQ_5GHZ = 0x40, 0x400
WIFI_MODE_AP = 3
HOTSPOT_NAME = "Hotspot"            # the profile's name (NetworkManager's own tools use the same)
HOTSPOT_MAX = 8                     # shown as "N of 8" like the familiar page
