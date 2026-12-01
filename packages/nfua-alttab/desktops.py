"""Virtual desktops = xfwm4 workspaces (EWMH), for Task View and `nfua-alttab --desktop ...`.

Every change here is a user's action (a click or key in Task View, or one of the Win+Ctrl
shortcuts). Nothing runs on its own.

* count:   `_NET_NUMBER_OF_DESKTOPS` client message; xfwm4 applies it and saves it in its xfconf
           channel (`/general/workspace_count`) itself.
* names:   xfwm4 ignores a client's `_NET_DESKTOP_NAMES`, and re-publishes its own list on every
           count change, so names are written to xfconf `xfwm4 /general/workspace_names` (as its
           settings dialog does); xfwm4 then publishes them. A name that is xfwm4's default
           ("Workspace 3") or ours ("Desktop 3") is shown as "Desktop <position>", as the original
           numbers its unnamed desktops. A new desktop always starts unnamed (a stale trailing
           name of a desktop removed from outside is dropped first).
* close:   as the original: the windows of the closed desktop go to the neighbour on the left (the
           right one for the first desktop), desktops after it move one down with their windows
           and names; then the count goes down by one (xfwm4 always removes the last one, which
           is empty by then).
* move:    `_NET_WM_DESKTOP` client message (source 2 = a pager); 0xFFFFFFFF = on all desktops.
"""
import re
import subprocess

ALL = 0xFFFFFFFF
DEFAULT_NAME = re.compile(r"^(Workspace|Desktop) \d+$")


class Desktops:
    def __init__(self, x, log=None):
        self.x = x
        self.log = log or (lambda *a: None)

    # ---- reading
    def count(self):
        got = self.x.longs(self.x.root, "_NET_NUMBER_OF_DESKTOPS")
        return max(1, got[0]) if got else 1

    def current(self):
        got = self.x.longs(self.x.root, "_NET_CURRENT_DESKTOP")
        return got[0] if got else 0

    def names(self):
        got = self.x._get(self.x.root, "_NET_DESKTOP_NAMES", 4096)
        if not got or got[1] != 8:
            return []
        return [n.decode("utf-8", "replace") for n in got[2].split(b"\0")]

    @staticmethod
    def label(i, names):
        n = names[i].strip() if i < len(names) else ""
        return n if n and not DEFAULT_NAME.match(n) else "Desktop %d" % (i + 1)

    def labels(self):
        names, n = self.names(), self.count()
        return [self.label(i, names) for i in range(n)]

    def workarea(self):
        """(x, y, w, h) of the current desktop's work area (screen minus docks)."""
        wa = self.x.longs(self.x.root, "_NET_WORKAREA", 4 * 64)
        c = self.current()
        if len(wa) >= 4 * (c + 1):
            return tuple(int(v) for v in wa[4 * c:4 * c + 4])
        if len(wa) >= 4:
            return tuple(int(v) for v in wa[:4])
        return None

    def window_desktop(self, xid):
        got = self.x.longs(xid, "_NET_WM_DESKTOP")
        return (got[0] & 0xFFFFFFFF) if got else ALL

    # ---- acting (only ever on the user's action)
    def switch(self, i, time=0):
        if 0 <= i < self.count() and i != self.current():
            self.x.root_message("_NET_CURRENT_DESKTOP", self.x.root, [i, time])
            return True
        return False

    def add(self):
        """One more desktop at the end. Returns its index. xfwm4 keeps the trailing names of
        desktops removed from outside (its settings, another pager) in its xfconf list, and a new
        desktop took the old name back: the list is written first with the new desktop's default
        name, cut to the new count (the names of the desktops in place stay as they are)."""
        n = self.count()
        self._write_names(self._full_names(n) + ["Workspace %d" % (n + 1)])
        self.x.root_message("_NET_NUMBER_OF_DESKTOPS", self.x.root, [n + 1])
        self.log("desktops: added desktop %d" % (n + 1))
        return n

    def move(self, xid, d):
        self.x.root_message("_NET_WM_DESKTOP", xid, [d, 2])

    def _write_names(self, names):
        """xfwm4's own list in xfconf (it publishes _NET_DESKTOP_NAMES from it)."""
        args = ["xfconf-query", "-c", "xfwm4", "-p", "/general/workspace_names"]
        for n in names:
            args += ["-t", "string", "-s", n]
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=5)
            if r.returncode != 0:
                args.insert(5, "-n")                     # the property did not exist yet
                r = subprocess.run(args, capture_output=True, text=True, timeout=5)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError) as e:
            self.log("desktops: names not written:", e)
            return False

    def _full_names(self, n):
        names = self.names()
        return [names[i] if i < len(names) and names[i].strip() else "Workspace %d" % (i + 1) for i in range(n)]

    def rename(self, i, name):
        """New name of desktop i; an empty name gives the default back."""
        n = self.count()
        if not 0 <= i < n:
            return False
        names = self._full_names(n)
        name = " ".join(name.split())[:100]
        names[i] = name or "Workspace %d" % (i + 1)
        self.log("desktops: desktop %d renamed to %r" % (i + 1, names[i]))
        return self._write_names(names)

    def remove(self, k, time=0):
        """Close desktop k as the original does. Returns False when it is the only one."""
        n = self.count()
        if n <= 1 or not 0 <= k < n:
            return False
        target = k - 1 if k > 0 else 1                   # neighbour, index before the shift
        cur = self.current()
        newcur = target if cur == k else cur
        if newcur > k:
            newcur -= 1
        if cur == k and k > 0:
            # the user is on the closed desktop: go to the left neighbour first, so its windows
            # arrive on the desktop in view instead of disappearing and coming back
            self.x.root_message("_NET_CURRENT_DESKTOP", self.x.root, [newcur, time])
        moved = 0
        for xid in self.x.longs(self.x.root, "_NET_CLIENT_LIST", 8192):
            d = self.window_desktop(xid)
            if d == ALL or d >= n:
                continue
            new = target if d == k else d
            if new > k:
                new -= 1
            if new != d:
                self.move(xid, new)
                moved += 1
        if newcur != cur and not (cur == k and k > 0):
            self.x.root_message("_NET_CURRENT_DESKTOP", self.x.root, [newcur, time])
        names = self._full_names(n)
        del names[k]
        names = ["Workspace %d" % (i + 1) if DEFAULT_NAME.match(v.strip()) else v for i, v in enumerate(names)]
        self._write_names(names)
        self.x.root_message("_NET_NUMBER_OF_DESKTOPS", self.x.root, [n - 1])
        self.x.flush()
        self.log("desktops: closed desktop %d of %d, %d windows moved" % (k + 1, n, moved))
        return True
