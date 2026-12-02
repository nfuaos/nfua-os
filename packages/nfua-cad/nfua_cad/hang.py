"""Not responding detection and the culprit order.

`probe(x, pongs, ...)` runs in a worker thread on its own X connection: it lists the client
windows, pings every one that supports _NET_WM_PING, waits `ping_ms` for the pongs (which the
input thread collects into `pongs`), maps windows to processes through XRes and returns the
candidate list. `build_rows()` is pure: candidates + answers + focus history -> the panel rows,
culprit first. Tested without a screen.
"""
import os
import threading
import time

from nfua_cad import procs


class Pongs:
    """Pongs seen by the input thread, by window, for the current token."""

    def __init__(self):
        self.lock = threading.Lock()
        self.token = 0
        self.got = set()
        self.event = threading.Event()

    def start(self, token):
        with self.lock:
            self.token, self.got = token, set()
            self.event.clear()

    def add(self, window, token):
        with self.lock:
            if token == self.token:
                self.got.add(window)
                self.event.set()

    def answered(self):
        with self.lock:
            return set(self.got)


_token = [0x7cad0000]


def next_token():
    _token[0] = (_token[0] + 1) & 0x7fffffff
    return _token[0]


def covers(geo, mon):
    if not geo:
        return False
    mx, my, mw, mh = mon
    return geo["x"] <= mx and geo["y"] <= my and geo["x"] + geo["w"] >= mx + mw and geo["y"] + geo["h"] >= my + mh


CONSIDERED_TYPES = ("normal", "dialog")


def considered(info, pid, active, protect=None):
    """Is this client window one the page may talk about? Viewable, in the Normal state, of type
    normal / dialog (never the desktop, docks, splash screens, notifications, toolbars, menus),
    and not owned by a protected or session-part process unless it is the active window."""
    protect = protect or procs.protection
    if not info or not info.get("viewable") or info.get("state") not in ("normal", "none"):
        return False
    if info.get("type") not in CONSIDERED_TYPES:
        return False
    if pid and not active and protect(pid) in ("critical", "session"):
        return False
    return True


MOSTLY_MISSED = 0.6          # share of missed pings over `hung_after` s that also counts as Not responding


class Monitor:
    """Ping rounds while the page is up. A window counts as Not responding after it has
    answered no ping for `hung_after` seconds (the classic rule, ~5 s), or when it missed most
    pings (MOSTLY_MISSED) over at least that long: a stuck game that pumps its messages only
    now and then (a game under a compatibility layer) must not stay "checking" for ever. Before
    that it is "checking" (offered as a row, never preselected). Every round re-pings every
    considered window."""

    def __init__(self, x, pongs, mon, own_windows=(), ping_ms=400, hung_after=5.0, protect=None,
                 scan_games=None, display=None):
        self.x, self.pongs, self.mon = x, pongs, mon
        self.own = set(own_windows)
        self.ping_ms, self.hung_after = ping_ms, hung_after
        self.protect = protect or procs.protection
        self.scan_games = procs.hidden_games if scan_games is None else scan_games
        self.display = os.environ.get("DISPLAY", "") if display is None else display
        self.first_miss = {}                 # window -> monotonic time of the first unanswered ping
        self.hist = {}                       # window -> [(round start, answered)], last 2 x hung_after s
        self.rounds = 0

    def round(self, raw=True):
        """One round: ping, wait up to ping_ms, update the miss record. Candidates, bottom to top."""
        x = self.x
        active = x.active()
        clients = [w for w in x.clients() if w not in self.own]
        token = next_token()
        self.pongs.start(token)
        t0 = time.monotonic()
        pinged = set()
        cands = []
        cpu = {}
        for w in clients:
            info = x.info(w)
            pid, sure = x.pid(w)
            owner = pid
            claimed = x.claimed_pid(w) if hasattr(x, "claimed_pid") else 0
            if claimed and claimed != pid:
                pid, owner = procs.resolve(pid if sure else 0, claimed)
                sure = sure and bool(owner)
            if not considered(info, pid, w == active, self.protect):
                continue
            if x.ping(w, token):
                pinged.add(w)
            if pid and pid not in cpu:
                cpu[pid] = procs.cpu_ticks(pid)
            title, name, klass = x.text(w)
            cands.append({"win": w, "title": title, "name": name, "class": klass, "pid": pid, "sure": sure,
                          "owner": owner, "geo": x.geometry(w), "override": False, "pinged": w in pinged, "type": info["type"],
                          "active": w == active})
        x.sync()
        if raw:
            for w in x.overrides(skip=0):
                if w in self.own:
                    continue
                pid, sure = x.pid(w)
                if pid and self.protect(pid) in ("critical", "session"):
                    continue
                title, name, klass = x.text(w)
                cands.append({"win": w, "title": title, "name": name, "class": klass, "pid": pid, "sure": sure,
                              "geo": x.geometry(w), "override": True, "pinged": False, "type": "override",
                              "active": False})
        while True:
            left = self.ping_ms / 1000.0 - (time.monotonic() - t0)
            if left <= 0 or pinged <= self.pongs.answered():
                break
            self.pongs.event.wait(min(left, 0.05))
            self.pongs.event.clear()
        answered = self.pongs.answered()
        now = time.monotonic()
        secs = max(0.05, now - t0)
        for w in list(self.first_miss):
            if w not in pinged:
                self.first_miss.pop(w)           # gone, or no longer considered
        for w in list(self.hist):
            if w not in pinged:
                self.hist.pop(w)
        keep = max(2.0 * self.hung_after, 1.0)
        for c in cands:
            w = c["win"]
            c["answered"] = w in answered
            if c["pinged"]:
                h = self.hist.setdefault(w, [])
                h.append((t0, c["answered"]))
                h[:] = [e for e in h if now - e[0] <= keep]
            if c["pinged"] and not c["answered"]:
                self.first_miss.setdefault(w, t0)
            elif c["answered"]:
                self.first_miss.pop(w, None)
            age = now - self.first_miss[w] if w in self.first_miss else 0.0
            h = self.hist.get(w, [])
            misses = [e for e in h if not e[1]]
            mostly = (len(misses) >= 3 and now - misses[0][0] >= self.hung_after
                      and len(misses) >= MOSTLY_MISSED * len(h))
            if mostly and not age:
                age = now - misses[0][0]         # answered just now, but rarely: count from its first miss
            c["miss_age"] = round(age, 1)
            c["hung"] = bool((w in self.first_miss and age >= self.hung_after) or mostly)
            c["checking"] = not c["hung"] and (w in self.first_miss or
                                               (len(misses) >= 3 and len(misses) >= MOSTLY_MISSED * len(h)))
            c["hint"] = procs.hint(c["pid"], cpu.get(c["pid"]), secs) if c["pid"] else ""
            c["covers"] = covers(c["geo"], self.mon)
        if self.scan_games:
            mapped_pids = set()
            for c in cands:
                if c.get("pid"):
                    mapped_pids.add(c["pid"])
                if c.get("owner"):
                    mapped_pids.add(c["owner"])
            for g in self.scan_games(mapped_pids=mapped_pids, display=self.display, protect=self.protect):
                cands.append({
                    "win": 0, "title": g["title"], "name": g["comm"], "class": g["app"], "app": g["app"],
                    "appid": g["appid"], "pid": g["pid"], "pid_start": g["pid_start"], "sure": True,
                    "owner": g["pid"], "geo": None, "override": False, "pinged": False, "answered": False,
                    "hung": False, "checking": False, "miss_age": 0.0, "type": "hidden_game",
                    "active": False, "covers": False, "hint": g.get("hint", ""), "window_hidden": True,
                    "group": list(g["members"]), "group_root": g["root"], "group_starts": dict(g["starts"]),
                })
        self.rounds += 1
        return cands


def probe(x, pongs, mon, own_windows=(), ping_ms=400, raw=False, hung_after=0.0):
    """One round on its own (tests, --list): hung = no answer within ping_ms when hung_after = 0."""
    return Monitor(x, pongs, mon, own_windows, ping_ms, hung_after).round(raw)


def row_key(r):
    """Stable identity key for a row or candidate (distinguishes multiple windowless games)."""
    w = r.get("win") or 0
    if w:
        return ("w", w)
    return ("p", r.get("group_root") or r.get("pid") or 0)


def app_name(c):
    """What the row calls the program: a Wine program's .exe name ("GTAIV.exe"), else the
    class, else the process name."""
    if c.get("app"):
        return c["app"]
    exe = procs.exe_name(c["pid"]) if c.get("pid") else ""
    if exe:
        return exe
    if c.get("class"):
        return c["class"]
    if c.get("pid"):
        return procs.describe(c["pid"])["comm"] or "process %d" % c["pid"]
    return "unknown program"


def big(c, mon, share=0.5):
    """A viewable window covering at least `share` of the monitor (a game's override-redirect
    full-screen window, not a menu or a tooltip)."""
    g = c.get("geo") or {}
    if not g.get("viewable"):
        return False
    mx, my, mw, mh = mon
    w = max(0, min(g["x"] + g["w"], mx + mw) - max(g["x"], mx))
    h = max(0, min(g["y"] + g["h"], my + mh) - max(g["y"], my))
    return w * h >= share * mw * mh


def build_rows(cands, active_history, raw, own_pid=None, protect=None, group=None, limit=40, mon=None):
    """The panel rows, culprit first. `active_history` = windows, last active first.
    protect(pid) -> None | "session" | "critical"; group(pid) -> (root, [pids])."""
    own_pid = own_pid if own_pid is not None else os.getpid()
    protect = protect or procs.protection
    group = group or procs.game_group
    by_win = {c["win"]: c for c in cands if c.get("win")}
    stack = [c for c in reversed(cands) if not c.get("override") and not c.get("window_hidden")]  # top first
    hidden = [c for c in cands if c.get("window_hidden")]
    hung = [c for c in stack if c.get("hung")]
    last = next((by_win[w] for w in active_history if w in by_win and not by_win[w].get("override")), None)
    order = []
    seen_wins = set()
    seen_pids = set()

    def add(c, kind):
        if c is None:
            return
        w = c.get("win") or 0
        if w and w in seen_wins:
            return
        pid = c.get("pid") or 0
        if kind != "hung" and pid and protect(pid) == "critical":
            return                       # a guess about a protected process is only noise
        if pid and (pid == own_pid or pid in seen_pids):
            return
        order.append((c, kind))
        if w:
            seen_wins.add(w)
        if pid:
            seen_pids.add(pid)

    # (a) hung and last focused, (b) hung and full screen, (c) other hung, top first
    if last is not None and last.get("hung"):
        add(last, "hung")
    for c in hung:
        if c.get("covers"):
            add(c, "hung")
    for c in hung:
        add(c, "hung")
    # (c2) windows that missed pings but are not yet Not responding: offered (End task / Force
    # kill work on them), never preselected; the wait never hides them
    if last is not None and last.get("checking"):
        add(last, "slow")
    for c in stack:
        if c.get("checking"):
            add(c, "slow")
    if raw:
        # (d) more candidates in raw mode: the last focused, the topmost full-screen window,
        # then foreign popups (top first) - offered, never preselected unless confirmed hung
        add(last, "focused")
        for c in stack:
            if c.get("covers"):
                add(c, "fullscreen")
                break
        for c in reversed(cands):
            if c.get("override") and c.get("geo", {}) and c["geo"].get("viewable"):
                add(c, "popup")
    # (d2) withdrawn / unmapped games from /proc: shown before ordinary answering windows so a
    # stuck headless game is immediately visible (never preselected as culprit)
    mapped_pids = {c.get("pid") for c in stack if c.get("pid")} | {c.get("owner") for c in stack if c.get("owner")}
    for c in hidden:
        grp = set(c.get("group") or ())
        if grp and (grp & (seen_pids | mapped_pids)):
            continue
        add(c, "hidden_game")
    # (e) every other program with a window, top first: the user can end any of them from here
    # (2026-11-20: "ctrl alt del must catch those windows"). Big override-redirect windows
    # (games drawing full screen without the window manager) count as programs too.
    for c in stack:
        add(c, "fullscreen" if c.get("covers") else "window")
    for c in reversed(cands):
        if c.get("override") and big(c, mon or (0, 0, 1, 1)):
            add(c, "fullscreen" if c.get("covers") else "window")
    rows = []
    # the culprit (preselected in raw mode): only a CONFIRMED hung window that is the last active
    # one or covers the screen (the likely holder of the grab)
    culprit_c = None
    if order:
        c0, k0 = order[0]
        if k0 == "hung" and c0.get("hung") and (c0 is last or c0.get("covers")):
            culprit_c = c0
    for i, (c, kind) in enumerate(order[:limit]):
        pid = c.get("pid") or 0
        owner = c.get("owner") or pid
        if c.get("window_hidden"):
            root = c.get("group_root")
            members = list(c.get("group") or ([pid] if pid else []))
            starts = dict(c.get("group_starts") or procs.snapshot_identities(members))
            row_group = members
        else:
            root, members = group(pid) if pid else (None, [])
            starts = procs.snapshot_identities(members) if members else {}
            row_group = members if (len(members) > 1 or root is not None) else []
        pid_start = c.get("pid_start") if c.get("pid_start") is not None else (procs.pid_start(pid) if pid else None)
        owner_start = procs.pid_start(owner) if owner else None
        appid = c.get("appid") or (procs.appid_of(pid) if pid else "")
        rows.append({"win": c["win"], "title": c.get("title") or app_name(c), "app": app_name(c), "appid": appid,
                     "pid": pid, "pid_start": pid_start, "owner": owner, "owner_start": owner_start,
                     "sure": c.get("sure", False), "hint": c.get("hint", ""), "kind": kind,
                     "window_hidden": bool(c.get("window_hidden")),
                     "protection": protect(pid) if pid else None,
                     "group": row_group, "group_root": root, "group_starts": starts,
                     "culprit": c is culprit_c, "state": "", "age": c.get("miss_age", 0.0)})
    return rows
