"""Announce a .local mDNS hostname via Avahi for as long as this process runs.

Usage:
    python3 deploy/announce.py summer.local 192.0.2.10
Or set SUMMER_MDNS_NAME and SUMMER_MDNS_ADDRESS.
"""

import os
import sys
import time

import dbus

NAME = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SUMMER_MDNS_NAME", "")
ADDRESS = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("SUMMER_MDNS_ADDRESS", "")
if not NAME or not ADDRESS:
    sys.exit("Usage: announce.py <hostname.local> <ipv4-address>")

ANY = dbus.Int32(-1)
IPV4 = dbus.Int32(0)
NO_REVERSE = dbus.UInt32(16)
bus = dbus.SystemBus()


def iface(path, name):
    return dbus.Interface(bus.get_object("org.freedesktop.Avahi", path), "org.freedesktop.Avahi." + name)


group = iface(iface("/", "Server").EntryGroupNew(), "EntryGroup")
group.AddAddress(ANY, IPV4, NO_REVERSE, NAME, ADDRESS)
group.Commit()
time.sleep(5)
# systemd restarts this on exit, e.g. after avahi-daemon restarts.
while True:
    state = int(group.GetState())
    if state != 2:
        sys.exit(f"{NAME} is not established (Avahi state {state})")
    time.sleep(30)
