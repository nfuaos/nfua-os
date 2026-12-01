#!/usr/bin/env python3
# nfua-harness: exempt (read-only: lists the real NetworkManager's profiles and devices through nmcli, writes nothing)
"""A read-only fingerprint of the REAL NetworkManager (and the real proxy settings) for the suite's "unchanged" check (tests/all.sh runs it
before and after every step). Prints one sha256 line, never names or addresses (they are this PC's)."""
import hashlib
import os
import subprocess

ENV = {k: v for k, v in os.environ.items() if k not in ("DBUS_SYSTEM_BUS_ADDRESS", "NFUA_NETWORK_TEST_BUS")}
FIELDS = ("connection.id,connection.uuid,connection.type,connection.autoconnect,connection.metered,connection.interface-name,"
          "ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns,ipv4.dns-search,ipv4.ignore-auto-dns,ipv4.route-metric,"
          "ipv6.method,ipv6.addresses,ipv6.gateway,ipv6.dns")


def run(*args):
    try:
        return subprocess.run(["nmcli", "-t"] + list(args), capture_output=True, text=True, env=ENV, timeout=15).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return "error %r" % e


h = hashlib.sha256()
uuids = [line.split(":")[1] for line in run("-f", "NAME,UUID", "con", "show").splitlines() if ":" in line]
h.update(("\n".join(sorted(uuids))).encode())
for u in sorted(uuids):
    h.update(run("-f", FIELDS, "con", "show", "uuid", u).encode())
h.update(run("-f", "DEVICE,TYPE,STATE,CONNECTION", "dev").encode())
h.update(run("radio").encode())
# the real proxy settings too (GSettings and the sign-in variables file), read-only
try:
    h.update(subprocess.run(["gsettings", "list-recursively", "org.gnome.system.proxy"], capture_output=True, text=True,
                            env=ENV, timeout=15).stdout.encode())
except (OSError, subprocess.TimeoutExpired):
    pass
_pf = os.path.join(os.path.expanduser("~"), ".config", "environment.d", "60-nfua-proxy.conf")
h.update(open(_pf, "rb").read() if os.path.exists(_pf) else b"no proxy file")
print("real-nm %s (%d profiles)" % (h.hexdigest()[:16], len(uuids)))
