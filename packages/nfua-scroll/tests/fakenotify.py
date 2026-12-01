#!/usr/bin/python3
"""A stand-in notification server for the PRIVATE test bus (never the real session bus).
Logs every call as one JSON line to $1; a file "$1.click" with "ID ACTION" makes it press a button."""
import json, os, sys
from gi.repository import Gio, GLib

LOG = sys.argv[1]
bus_addr = os.environ.get('DBUS_SESSION_BUS_ADDRESS', '')
if not os.environ.get('NFUA_HIDDEN_DISPLAY') or not bus_addr:
    sys.exit('fakenotify: only inside the hidden test session')
XML = """<node><interface name="org.freedesktop.Notifications">
<method name="Notify"><arg direction="in" type="s"/><arg direction="in" type="u"/><arg direction="in" type="s"/>
<arg direction="in" type="s"/><arg direction="in" type="s"/><arg direction="in" type="as"/><arg direction="in" type="a{sv}"/>
<arg direction="in" type="i"/><arg direction="out" type="u"/></method>
<method name="CloseNotification"><arg direction="in" type="u"/></method>
<method name="GetCapabilities"><arg direction="out" type="as"/></method>
<signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
<signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
</interface></node>"""
state = {'next': 1, 'open': set()}
conn = None


def log(**kw):
    with open(LOG, 'a') as f:
        f.write(json.dumps(kw) + '\n')


def emit(name, args):
    conn.emit_signal(None, '/org/freedesktop/Notifications', 'org.freedesktop.Notifications', name, args)


def call(_c, _s, _p, _i, method, params, inv):
    a = params.unpack()
    if method == 'Notify':
        nid = state['next']; state['next'] += 1
        state['open'].add(nid)
        log(op='notify', id=nid, app=a[0], summary=a[3], actions=a[5])
        inv.return_value(GLib.Variant('(u)', (nid,)))
    elif method == 'CloseNotification':
        log(op='close', id=a[0], was_open=a[0] in state['open'])
        if a[0] in state['open']:
            state['open'].discard(a[0])
            emit('NotificationClosed', GLib.Variant('(uu)', (a[0], 3)))
        inv.return_value(None)
    else:
        inv.return_value(GLib.Variant('(as)', (['actions', 'body'],)))


def poll_click():
    p = LOG + '.click'
    if os.path.exists(p):
        nid, act = open(p).read().split()
        os.unlink(p)
        nid = int(nid)
        log(op='click', id=nid, action=act)
        emit('ActionInvoked', GLib.Variant('(us)', (nid, act)))
        if nid in state['open']:
            state['open'].discard(nid)
            emit('NotificationClosed', GLib.Variant('(uu)', (nid, 2)))
    return True


def acquired(c, _name):
    global conn
    conn = c
    c.register_object('/org/freedesktop/Notifications', Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)


Gio.bus_own_name(Gio.BusType.SESSION, 'org.freedesktop.Notifications', 0, acquired, lambda *a: log(op='ready'), lambda *a: sys.exit('fakenotify: name taken'))
GLib.timeout_add(50, poll_click)
GLib.MainLoop().run()
