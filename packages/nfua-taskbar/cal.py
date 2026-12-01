"""System clock (time over date) and its calendar flyout.

  Clock            the bar part "clock"; click = calendar, right-click = switch to the solar clock
  CalendarFlyout   big time, month grid, the chosen day's events
  Store            events from iCalendar addresses (Google Calendar's "Secret address in iCal
                   format"), fetched in the background, kept in ~/.cache/nfua/taskbar/
  clock_items()    the menu entries both clocks put on top of the bar's right-click menu

The addresses are private (anyone holding one can read the calendar), so they live in their own
file ~/.config/nfua/taskbar/calendars.json (mode 600), never in config.json, --status or the log.
Read-only: events made in Google Calendar show here; nothing is ever sent to Google but the
request for that address.
"""
import hashlib
import json
import os
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango   # noqa: E402

import wire  # noqa: F401  (finds the common library)
from nfua_common import fmt

import apps
import config
import ics
from widgets import Cell, Flyout, menu_item, screen_rect

FEEDS_FILE = os.path.join(config.CONFIG_DIR, "calendars.json")
CACHE_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "nfua", "taskbar")
COLORS = ("#3a96dd", "#e8a33d", "#6cc24a", "#d86bd0", "#e0605a", "#4ac2b8")
MAX_BYTES = 32 * 1024 * 1024
import look  # noqa: E402
DOT = os.path.join(config.HERE, "icons", "dot.png")       # marks the clock in use
GOOGLE_SETTINGS = "https://calendar.google.com/calendar/u/0/r/settings"


def log(text):
    print("calendar: %s" % text, flush=True)


# Dates, times, day and month names and the first day of the week come from the shell-wide
# regional format (nfua_common.fmt, ~/.config/nfua/shell/region.json), like in every shell app.
def long_date(d):
    return fmt.date(d, long=True)


def clock_time(t):
    return fmt.time(t)


def cap(text):
    return text[:1].upper() + text[1:]


def clean_url(url):
    url = url.strip()
    if len(url) > 2000 or any(ch.isspace() or ord(ch) < 33 or ord(ch) == 127 for ch in url):
        return ""                                  # also keeps a mistyped address out of error texts
    if url.lower().startswith("webcal://"):
        url = "https://" + url[9:]
    if url.startswith("/"):
        url = "file://" + url
    return url if url.split(":", 1)[0].lower() in ("https", "http", "file") else ""


# ---------------------------------------------------------------- events from calendar addresses
class Store:
    """One per process (survives taskbar reloads). Everything here runs on the GTK thread except
    _fetch, which only downloads + parses and hands the result back with idle_add."""

    def __init__(self):
        self.urls = []
        self.events = {}             # url -> [ics.Event]
        self.names = {}              # url -> calendar name
        self.errors = {}             # url -> text
        self.updated = 0             # time of the last finished refresh
        self.version = 0
        self.busy = False
        self.listeners = []
        self._timer = 0
        self._range = None
        self._loaded = False
        self.error = None

    # ---- the address list
    def _read_feeds(self):
        try:
            with open(FEEDS_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("calendars.json must hold one { } object")
            self.error = None
            return data
        except FileNotFoundError:
            self.error = None
            return None
        except Exception as e:
            self.error = str(e)
            log("can't read calendars.json: %s" % e)
            try:
                broken = FEEDS_FILE + ".broken"
                os.replace(FEEDS_FILE, broken)
                self.error = None
                log("moved damaged calendars.json to %s" % broken)
            except OSError:
                pass
            return None

    def load(self):
        if self._loaded:
            return
        self._loaded = True
        data = self._read_feeds()
        if data is not None:
            self.urls = [u for u in (clean_url(str(x)) for x in data.get("feeds", [])) if u]
        if self.urls:                                      # last downloaded copies: events soon after
            threading.Thread(target=self._load_cached, args=(list(self.urls),), daemon=True).start()
        self._changed()

    def _load_cached(self, urls):
        got = {}
        for url in urls:
            try:
                with open(self._cache(url), "rb") as f:
                    got[url] = ics.parse(f.read(MAX_BYTES).decode("utf-8", "replace"))
            except OSError:
                pass
        GLib.idle_add(self._cached, got)

    def _cached(self, got):
        for url, events in got.items():
            if url in self.urls and url not in self.events:        # a fresh download wins
                self.events[url] = events
                self.names[url] = next((e.cal for e in events if e.cal), "")
        self._changed()
        return False

    def set_urls(self, urls):
        urls = list(dict.fromkeys(u for u in (clean_url(x) for x in urls) if u))
        self._read_feeds()
        os.makedirs(config.CONFIG_DIR, exist_ok=True)
        tmp = "%s.%d.tmp" % (FEEDS_FILE, os.getpid())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"feeds": urls}, f, indent=2)
            f.write("\n")
        os.replace(tmp, FEEDS_FILE)
        for gone in set(self.urls) - set(urls):
            for d in (self.events, self.names, self.errors):
                d.pop(gone, None)
            try:
                os.remove(self._cache(gone))
            except OSError:
                pass
        self.urls = urls
        self._changed()
        self.refresh(force=True)

    def _cache(self, url):
        return os.path.join(CACHE_DIR, "calendar-%s.ics" % hashlib.sha256(url.encode()).hexdigest()[:20])

    # ---- keeping it fresh
    def start(self, minutes):
        self.load()
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add_seconds(max(60, int(float(minutes) * 60)), self._tick)
        if time.time() - self.updated > 60:
            self.refresh()

    def _tick(self):
        if not self.listeners:                     # no clock on the bar any more: stop fetching
            self._timer = 0
            return False
        self.refresh()
        return True

    def refresh(self, force=False):
        if self.busy or not self.urls or (not force and time.time() - self.updated < 55):
            return
        self.busy = True
        threading.Thread(target=self._fetch, args=(list(self.urls),), daemon=True).start()
        self._notify()

    def _fetch(self, urls):
        got, errors = {}, {}
        for url in urls:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "nfua-taskbar-calendar"})
                deadline = time.monotonic() + 90           # a server feeding bytes slowly can't hold us
                parts, size = [], 0
                with urllib.request.urlopen(req, timeout=25) as r:
                    while True:
                        chunk = r.read(262144)
                        if not chunk:
                            break
                        parts.append(chunk)
                        size += len(chunk)
                        if size > MAX_BYTES:
                            raise ValueError("calendar file is too large")
                        if time.monotonic() > deadline:
                            raise ValueError("the server is too slow")
                raw = b"".join(parts)
                text = raw.decode("utf-8", "replace")
                if "BEGIN:VCALENDAR" not in text[:4096].upper():
                    raise ValueError("this address does not give a calendar file")
                events = ics.parse(text)
                got[url] = (events, raw)
            except Exception as e:
                errors[url] = why(e)
        GLib.idle_add(self._fetched, urls, got, errors)

    def _fetched(self, urls, got, errors):
        self.busy = False
        self.updated = time.time()
        for url in urls:
            if url not in self.urls:
                continue
            if url in got:
                events, raw = got[url]
                self.events[url] = events
                self.names[url] = next((e.cal for e in events if e.cal), "")
                self.errors.pop(url, None)
                try:
                    os.makedirs(CACHE_DIR, mode=0o700, exist_ok=True)
                    fd = os.open(self._cache(url) + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as f:
                        f.write(raw)
                    os.replace(self._cache(url) + ".tmp", self._cache(url))
                except OSError:
                    pass
            else:
                self.errors[url] = errors.get(url, "failed")
        for n, url in enumerate(self.urls, 1):
            if url in self.errors:
                log("calendar %d: %s" % (n, self.errors[url]))
        self._changed()
        return False

    def _changed(self):
        self.version += 1
        self._range = None
        self._notify()

    def _notify(self):
        for cb in list(self.listeners):
            try:
                cb()
            except Exception as e:
                log("listener: %s" % e)

    # ---- asking
    def between(self, first, last):
        """{date: [occurrence]} with a "color" added; cached for the last asked range."""
        key = (self.version, first, last)
        if self._range is None:
            self._range = {}
        if key not in self._range:
            out = {}
            for i, url in enumerate(self.urls):
                for day, occs in ics.expand(self.events.get(url, []), first, last).items():
                    for o in occs:
                        o["color"] = COLORS[i % len(COLORS)]
                    out.setdefault(day, []).extend(occs)
            for occs in out.values():
                occs.sort(key=lambda o: (not o["allday"], o["start"], o["title"].lower()))
            if len(self._range) >= 4:              # today (tooltip) + the month shown + a chosen day
                self._range.pop(next(iter(self._range)))
            self._range[key] = out
        return self._range[key]

    def status(self):
        if not self.urls:
            return ""
        if self.busy and not self.updated:
            return "Loading events…"
        bad = [u for u in self.urls if u in self.errors]
        if bad:
            what = self.errors[bad[0]]
            old = any(self.events.get(u) for u in bad)
            return "Can't update: %s%s" % (what[:60], " (showing the last copy)" if old else "")
        if self.updated:
            return "Updated %s" % clock_time(self.updated)
        return ""


def why(e):
    """A short reason for a failed download that can be shown and logged. The address is a secret
    and library error texts may quote it, so only our own messages and plain codes get through."""
    import socket
    import urllib.error
    if isinstance(e, urllib.error.HTTPError):
        return "the server answered %d" % e.code
    if isinstance(e, urllib.error.URLError):
        e = e.reason if isinstance(e.reason, BaseException) else e
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "no answer in time"
    if isinstance(e, socket.gaierror):
        return "the server name was not found (no internet?)"
    if isinstance(e, ValueError) and str(e) in ("calendar file is too large", "the server is too slow",
                                                "this address does not give a calendar file"):
        return str(e)
    if isinstance(e, OSError) and e.errno:
        return "network error %d (%s)" % (e.errno, os.strerror(e.errno))
    return "failed (%s)" % type(e).__name__


STORE = Store()


# ---------------------------------------------------------------- menu shared by both clocks
def switch_clock(bar, name):
    """Put `name` ("clock" or "solarclock") where the other clock is on the bar."""
    other = "solarclock" if name == "clock" else "clock"
    names = list(bar.cfg["items"])
    if name in names:
        names = [n for n in names if n != other]
    elif other in names:
        names[names.index(other)] = name
    else:
        at = names.index("actioncenter") if "actioncenter" in names else len(names)
        names.insert(at, name)
    GLib.idle_add(lambda: bar.set_items(names) and False)


def clock_items(bar):
    """Entries for the top of the bar menu when it is opened on a clock."""
    shown = bar.cfg["items"]
    solar = "solarclock" in shown and "clock" not in shown
    import apps
    import power
    page = bar.cfg["menu"].get("datetime_settings")
    out = []
    if power.available(page):
        out += [menu_item("Adjust date/time", lambda: apps.spawn(page), indent=True), Gtk.SeparatorMenuItem()]
    dot = look.icon(DOT)
    out += [menu_item("Solar clock", lambda: switch_clock(bar, "solarclock"), dot if solar else None, indent=True),
           menu_item("System clock and calendar", lambda: switch_clock(bar, "clock"),
                     None if solar else dot, indent=True),
           Gtk.SeparatorMenuItem(),
           menu_item("Google Calendar…", lambda: FeedsDialog.open(bar), indent=True)]
    STORE.load()
    if STORE.urls:
        out.append(menu_item("Refresh calendar events", lambda: STORE.refresh(force=True), indent=True))
    return out


# ---------------------------------------------------------------- the bar part
class Clock(Cell):
    def __init__(self, bar, name, cfg):
        super().__init__("item", "clock")
        self.bar, self.cfg = bar, cfg
        self.label = Gtk.Label(justify=Gtk.Justification.CENTER)
        self.label.set_margin_start(cfg["padding"])
        self.label.set_margin_end(cfg["padding"])
        self.add(self.label)
        self.flyout = None
        self._timer = 0
        self.connect("destroy", self._destroyed)
        STORE.listeners.append(self._events_changed)
        STORE.start(cfg.get("refresh_minutes", 15))
        self._tick()

    def _destroyed(self, *_a):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self._events_changed in STORE.listeners:
            STORE.listeners.remove(self._events_changed)
        if self.flyout is not None:
            self.flyout.destroy()

    def _events_changed(self):
        self._tooltip()
        if self.flyout is not None and self.flyout.get_visible():
            self.flyout.fill()

    def _tooltip(self):
        now = datetime.now()
        tip = long_date(now.date())
        nxt = [o for o in STORE.between(now.date(), now.date()).get(now.date(), [])
               if o["allday"] or o["end"] > now]
        for o in nxt[:3]:
            tip += "\n%s  %s" % ("All day" if o["allday"] else clock_time(o["start"]), o["title"])
        self.set_tooltip_text(tip)

    def _tick(self):
        now = time.localtime()
        text = time.strftime(self.cfg["time"], now)
        if self.cfg.get("date"):
            text += "\n" + time.strftime(self.cfg["date"], now)
        self.label.set_text(text)
        self._tooltip()
        wait = 1 if "%S" in self.cfg["time"] else 60 - now.tm_sec
        self._timer = GLib.timeout_add_seconds(max(1, wait), self._tick_again)

    def _tick_again(self):
        self._timer = 0
        self._tick()
        return False

    def run(self):                                 # `nfua-taskbar --refresh clock`
        STORE.refresh(force=True)

    def state(self):
        st = {"text": self.label.get_text(), "tooltip": self.get_tooltip_text(),
              "calendars": len(STORE.urls), "status": STORE.status(),
              "flyout": bool(self.flyout is not None and self.flyout.get_visible())}
        if st["flyout"]:
            st["calendar"] = self.flyout.state()
        return st

    def clicked(self, event):
        if event.button == 3:
            self.bar.context_menu(self, event, clock_items(self.bar))
            return
        if event.button != 1:
            return
        if self.cfg.get("command"):
            apps.spawn(self.cfg["command"])
            return
        if self.flyout is not None and self.flyout.get_visible():
            self.flyout.close()
            return
        if self.flyout is None:
            self.flyout = CalendarFlyout(self)
        self.flyout.reset()
        self.flyout.open_above(self, align="right")
        if time.time() - STORE.updated > 300:
            STORE.refresh()


# ---------------------------------------------------------------- the calendar
class CalendarFlyout(Flyout):
    ROWS = 6
    CELL_W, CELL_H = 44, 38
    MAX_EVENTS = 7

    def __init__(self, clock):
        super().__init__(clock, "calendar-flyout")
        self.clock = clock
        # 0 = Monday. The region decides; a "week_start" the user wrote into config.json wins.
        own = (clock.bar.cfg.user.get("clock") or {}).get("week_start")
        self.own_first_wd = int(own) % 7 if isinstance(own, int) and not isinstance(own, bool) else None
        self.first_wd = fmt.first_weekday() if self.own_first_wd is None else self.own_first_wd
        self.view = "days"                    # "days" (a month), "months" (a year), "years" (a decade)
        self.today = date.today()
        self.selected = self.today
        self.month = self.today.replace(day=1)
        self._timer = 0

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        head.get_style_context().add_class("head")
        self.time = Gtk.Label(xalign=0)
        self.time.get_style_context().add_class("time")
        head.pack_start(self.time, False, False, 0)
        self.date = Cell("datelink", on_click=lambda *_: self.go_today())
        self.date_label = Gtk.Label(xalign=0)
        self.date.add(self.date_label)
        self.date.set_halign(Gtk.Align.START)
        head.pack_start(self.date, False, False, 0)
        outer.pack_start(head, False, False, 0)
        outer.pack_start(self._line(), False, False, 0)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body.get_style_context().add_class("body")
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.title = Cell("monthlink", on_click=lambda *_: self.zoom_out())
        self.title_label = Gtk.Label(xalign=0)
        self.title.add(self.title_label)
        bar.pack_start(self.title, False, False, 0)
        self.next = Cell("nav", on_click=lambda *_: self.step(1))
        self.next.add(Gtk.Label(label="∨"))
        self.prev = Cell("nav", on_click=lambda *_: self.step(-1))
        self.prev.add(Gtk.Label(label="∧"))
        bar.pack_end(self.next, False, False, 0)
        bar.pack_end(self.prev, False, False, 0)
        body.pack_start(bar, False, False, 0)

        grid = Gtk.Grid(column_homogeneous=True, row_homogeneous=False)
        grid.get_style_context().add_class("days")
        self.weekdays = []
        for c in range(7):
            lab = Gtk.Label()
            lab.get_style_context().add_class("weekday")
            grid.attach(lab, c, 0, 1, 1)
            self.weekdays.append(lab)
        self.cells = []
        for i in range(self.ROWS * 7):
            cell = Cell("day", on_click=self._day_clicked, on_scroll=self._wheel)
            cell.add(Gtk.Label())
            cell.set_size_request(self.CELL_W, self.CELL_H)
            cell.day = None
            grid.attach(cell, i % 7, 1 + i // 7, 1, 1)
            self.cells.append(cell)
        wheel = Gtk.EventBox()
        wheel.add_events(Gdk.EventMask.SCROLL_MASK)
        wheel.connect("scroll-event", lambda _w, ev: self._wheel(None, ev.direction, ev) or True)
        # the zoomed-out views (click the title): 4 x 4 months of a year, then 4 x 4
        # years around a decade, in the same space as the days
        zoom = Gtk.Grid(column_homogeneous=True, row_homogeneous=True)
        zoom.get_style_context().add_class("zoom")
        self.zoom_cells = []
        for i in range(16):
            cell = Cell("day", "big", on_click=self._zoom_clicked, on_scroll=self._wheel)
            cell.add(Gtk.Label())
            cell.value = None
            zoom.attach(cell, i % 4, i // 4, 1, 1)
            self.zoom_cells.append(cell)
        self.stack = Gtk.Stack(homogeneous=True)
        self.stack.add_named(grid, "days")
        self.stack.add_named(zoom, "zoom")
        wheel.add(self.stack)
        body.pack_start(wheel, False, False, 0)
        outer.pack_start(body, False, False, 0)
        outer.pack_start(self._line(), False, False, 0)

        agenda = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        agenda.get_style_context().add_class("agenda")
        self.day_title = Gtk.Label(xalign=0)
        self.day_title.get_style_context().add_class("daytitle")
        agenda.pack_start(self.day_title, False, False, 0)
        self.events = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        agenda.pack_start(self.events, False, False, 0)
        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("dim")
        self.status.set_line_wrap(True)
        self.status.set_max_width_chars(40)
        agenda.pack_start(self.status, False, False, 0)
        self.link = Cell("link", on_click=lambda *_: self._link_clicked())
        self.link_label = Gtk.Label(xalign=0)
        self.link.add(self.link_label)
        self.link.set_halign(Gtk.Align.START)
        agenda.pack_start(self.link, False, False, 0)
        outer.pack_start(agenda, False, False, 0)
        self.add(outer)
        self.shown_events = []
        self.connect("key-press-event", self._keys)
        # the flyout holds keyboard and pointer while open, so focus cannot move away under it;
        # if the hold is taken from it all the same (another program's grab), it closes
        self.connect("grab-broken-event", lambda _w, ev: ev.grab_window is None and self.close())
        self.connect("show", self._shown)
        self.connect("hide", self._hidden)
        self.connect("destroy", self._hidden)

    @staticmethod
    def _line():
        sep = Gtk.Box()
        sep.get_style_context().add_class("line")
        sep.set_size_request(-1, 1)
        return sep

    # ---- time (ticks once a second, on the second, and only while the flyout is shown)
    def _shown(self, *_a):
        fmt.on_change(self._region_changed)
        self._tick()

    def _hidden(self, *_a):
        fmt.off_change(self._region_changed)
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _region_changed(self):
        if self.own_first_wd is None:
            self.first_wd = fmt.first_weekday()
        self.time.set_text(fmt.time(datetime.now(), long=True))
        self.fill()

    def _tick(self):
        self._timer = 0
        if not self.get_visible():
            return False
        now = datetime.now()
        text = fmt.time(now, long=True)
        if text != self.time.get_text():
            self.time.set_text(text)
        if now.date() != self.today:                      # midnight passed while open
            was = self.today
            self.today = now.date()
            if self.selected == was:
                self.selected = self.today
            self.fill()
        self._timer = GLib.timeout_add(1000 - now.microsecond // 1000 + 5, self._tick)
        return False

    # ---- moving about
    def reset(self):
        self.today = date.today()
        self.selected = self.today
        self.month = self.today.replace(day=1)
        self.view = "days"
        if self.own_first_wd is None:
            self.first_wd = fmt.first_weekday()
        self.time.set_text(fmt.time(datetime.now(), long=True))
        self.fill()

    def go_today(self):
        self.reset()

    def zoom_out(self):
        """The title: a month -> its year (12 months) -> its decade (years); no further."""
        if self.view != "years":
            self.view = "months" if self.view == "days" else "years"
            self.fill()

    def _zoom_clicked(self, cell, event):
        if event.button != 1 or cell.value is None:
            return
        if self.view == "months":                          # a month of the year shown
            self.month = cell.value
            self.view = "days"
        else:                                              # a year of the decade shown
            self.month = date(cell.value, self.month.month, 1)
            self.view = "months"
        self.fill()

    def step(self, months):
        if self.view != "days":                            # a year, or a decade, at a time
            months *= 12 if self.view == "months" else 120
        m = self.month.month - 1 + months
        y = self.month.year + m // 12
        if not 1 <= y <= 9998:
            return
        self.month = date(y, m % 12 + 1, 1)
        self.fill()

    def select(self, day):
        self.selected = day
        self.month = day.replace(day=1)
        self.view = "days"
        self.fill()

    def _wheel(self, _cell, direction, _event):
        if direction in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.DOWN):
            self.step(-1 if direction == Gdk.ScrollDirection.UP else 1)

    def _day_clicked(self, cell, event):
        if event.button == 1 and cell.day is not None:
            self.select(cell.day)

    def _keys(self, _w, ev):
        moves = {Gdk.KEY_Left: -1, Gdk.KEY_Right: 1, Gdk.KEY_Up: -7, Gdk.KEY_Down: 7}
        try:
            if ev.keyval in moves:
                self.select(self.selected + timedelta(days=moves[ev.keyval]))
            elif ev.keyval in (Gdk.KEY_Page_Up, Gdk.KEY_Page_Down):
                self.step(-1 if ev.keyval == Gdk.KEY_Page_Up else 1)
            elif ev.keyval == Gdk.KEY_Home:
                self.go_today()
            else:
                return False
        except (OverflowError, ValueError):
            pass
        return True

    def _link_clicked(self):
        if STORE.urls:
            d = self.selected
            apps.spawn(["xdg-open", "https://calendar.google.com/calendar/r/day/%d/%d/%d" % (d.year, d.month, d.day)])
            self.close()
        else:
            self.close()
            FeedsDialog.open(self.clock.bar)

    # ---- drawing
    def grid_start(self):
        return self.month - timedelta(days=(self.month.weekday() - self.first_wd) % 7)

    def _fill_zoom(self):
        """The 16 big cells: the year's months and the first four of the next year, or the
        decade's years with the three before and after."""
        y = self.month.year
        if self.view == "months":
            self.title_label.set_text(str(y))
            for i, cell in enumerate(self.zoom_cells):
                yy, mm = y + i // 12, i % 12 + 1
                cell.value = date(yy, mm, 1) if yy <= 9998 else None
                cell.get_child().set_text(cap(fmt.strftime("%b", cell.value)) if cell.value else "")
                cell.set_class("other", yy != y)
                cell.set_class("today", cell.value == self.today.replace(day=1))
        else:
            first = y - y % 10
            self.title_label.set_text("%d – %d" % (first, first + 9))
            for i, cell in enumerate(self.zoom_cells):
                yy = first - 3 + i
                cell.value = yy if 1 <= yy <= 9998 else None
                cell.get_child().set_text(str(yy) if cell.value else "")
                cell.set_class("other", not first <= yy <= first + 9)
                cell.set_class("today", yy == self.today.year)

    def fill(self):
        self.date_label.set_text(long_date(self.today))
        self.stack.set_visible_child_name("days" if self.view == "days" else "zoom")
        self.title.set_class("top", self.view == "years")
        if self.view == "days":
            self.title_label.set_text(cap(fmt.strftime("%OB %Y", self.month)))
        else:
            self._fill_zoom()
        for c, lab in enumerate(self.weekdays):
            lab.set_text(cap(fmt.strftime("%a", date(2024, 1, 1) + timedelta(days=(self.first_wd + c) % 7)))[:2])
        first = self.grid_start()
        try:
            last = first + timedelta(days=len(self.cells) - 1)
            events = STORE.between(first, last)
            sel = STORE.between(self.selected, self.selected).get(self.selected, []) \
                if not first <= self.selected <= last else events.get(self.selected, [])
        except OverflowError:
            events, sel = {}, []
        for i, cell in enumerate(self.cells):
            try:
                d = first + timedelta(days=i)
            except OverflowError:
                d = None
            cell.day = d
            cell.get_child().set_text(str(d.day) if d else "")
            cell.set_class("other", d is None or d.month != self.month.month)
            cell.set_class("today", d == self.today)
            cell.set_class("selected", d == self.selected and d != self.today)
            cell.set_class("busy", bool(d and events.get(d)))
        d = self.selected
        self.day_title.set_text("Today" if d == self.today else cap(fmt.strftime(
            "%A %-d %B" if d.year == self.today.year else "%A %-d %B %Y", d)))
        for child in self.events.get_children():
            self.events.remove(child)
            child.destroy()
        self.shown_events = []
        for o in sel[:self.MAX_EVENTS]:
            self.events.pack_start(self._event_row(o, d), False, False, 0)
        if len(sel) > self.MAX_EVENTS:
            more = Gtk.Label(label="+ %d more" % (len(sel) - self.MAX_EVENTS), xalign=0)
            more.get_style_context().add_class("dim")
            self.events.pack_start(more, False, False, 0)
        if not sel:
            none = Gtk.Label(label="No events", xalign=0)
            none.get_style_context().add_class("dim")
            self.events.pack_start(none, False, False, 0)
        self.events.show_all()
        status = STORE.status()
        self.status.set_text(status)
        self.status.set_visible(bool(status))
        self.status.set_no_show_all(not status)
        self.link_label.set_text("Open in Google Calendar" if STORE.urls else "Show Google Calendar events…")
        if self.get_visible():
            # shrink back after a long day (or grow), the side touching the bar kept on it: a bare
            # resize keeps the top-left corner, so a shorter calendar would hang above the bar
            self.refit()

    def _event_row(self, o, day):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        stripe = Gtk.Box()
        stripe.set_size_request(3, -1)
        css = Gtk.CssProvider()
        css.load_from_data(("* { background-color: %s; }" % o["color"]).encode())
        stripe.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        row.pack_start(stripe, False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        title = Gtk.Label(label=o["title"].split("\n")[0], xalign=0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(34)
        if o["allday"]:
            when = "All day"
        else:
            a = clock_time(o["start"]) if o["start"].date() == day else "…"
            b = clock_time(o["end"]) if o["end"].date() == day else "…"
            when = a if o["end"] == o["start"] else "%s – %s" % (a, b)
        place = o["location"].split("\n")[0]
        sub = Gtk.Label(label=when + ("  ·  " + place if place else ""), xalign=0)
        sub.set_ellipsize(Pango.EllipsizeMode.END)
        sub.set_max_width_chars(38)
        sub.get_style_context().add_class("dim")
        text.pack_start(title, False, False, 0)
        text.pack_start(sub, False, False, 0)
        row.pack_start(text, True, True, 0)
        self.shown_events.append({"title": title.get_text(), "when": when, "allday": o["allday"]})
        return row

    def state(self):
        days = {c.day.isoformat(): screen_rect(c) for c in self.cells if c.day is not None}
        return {"month": self.month.strftime("%Y-%m"), "title": self.title_label.get_text(), "view": self.view,
                "weekdays": [w.get_text() for w in self.weekdays], "ticking": bool(self._timer),
                "zoom": [{"text": c.get_child().get_text(), "rect": screen_rect(c), "other": c.has_class("other"),
                          "now": c.has_class("today")} for c in self.zoom_cells] if self.view != "days" else None,
                "selected": self.selected.isoformat(), "today": self.today.isoformat(),
                "time": self.time.get_text(), "date": self.date_label.get_text(),
                "day_title": self.day_title.get_text(), "events": list(self.shown_events),
                "busy": sorted(c.day.isoformat() for c in self.cells if c.day and c.has_class("busy")),
                "first": self.cells[0].day.isoformat() if self.cells[0].day else None,
                "status": self.status.get_text(), "link": self.link_label.get_text(),
                "rects": {"prev": screen_rect(self.prev), "next": screen_rect(self.next),
                          "title": screen_rect(self.title), "link": screen_rect(self.link), "days": days}}


# ---------------------------------------------------------------- "Google Calendar…" window
class FeedsDialog(Gtk.Window):
    current = None
    HELP = ("Events from your Google Calendar can show in the taskbar calendar.\n\n"
            "1.  Open Google Calendar settings and pick your calendar on the left\n"
            "     (under “Settings for my calendars”).\n"
            "2.  In “Integrate calendar”, copy “Secret address in iCal format”.\n"
            "3.  Paste it here. One address per line for more calendars.\n\n"
            "Read-only: new and changed events arrive within about 15 minutes.\n"
            "Keep the address private. It is stored only on this PC.")

    @classmethod
    def open(cls, bar):
        if cls.current is None:
            cls.current = cls(bar)
        cls.current.present()
        return cls.current

    def __init__(self, bar):
        super().__init__(title="Google Calendar")
        self.set_default_size(560, -1)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_wmclass("nfua-taskbar-calendar", "nfua-taskbar-calendar")
        self.get_style_context().add_class("caldialog")
        STORE.load()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        text = Gtk.Label(label=self.HELP, xalign=0)
        text.set_line_wrap(True)
        box.pack_start(text, False, False, 0)
        self.view = Gtk.TextView()
        self.view.set_wrap_mode(Gtk.WrapMode.CHAR)
        self.view.get_buffer().set_text("\n".join(STORE.urls))
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(90)
        scroll.add(self.view)
        frame = Gtk.Frame()
        frame.add(scroll)
        box.pack_start(frame, True, True, 0)
        self.note = Gtk.Label(xalign=0)
        self.note.set_line_wrap(True)
        self.note.set_no_show_all(True)
        box.pack_start(self.note, False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        site = Gtk.Button(label="Open Google Calendar settings")
        site.connect("clicked", lambda *_: apps.spawn(["xdg-open", GOOGLE_SETTINGS]))
        row.pack_start(site, False, False, 0)
        save = Gtk.Button(label="Save")
        save.get_style_context().add_class("suggested-action")
        save.connect("clicked", self._save)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.destroy())
        row.pack_end(save, False, False, 0)
        row.pack_end(cancel, False, False, 0)
        box.pack_start(row, False, False, 0)
        self.add(box)
        self.connect("destroy", self._closed)
        self.connect("key-press-event", lambda _w, ev: ev.keyval == Gdk.KEY_Escape and (self.destroy() or True))
        self.show_all()

    def _closed(self, *_a):
        FeedsDialog.current = None

    def _save(self, *_a):
        buf = self.view.get_buffer()
        lines = [x.strip() for x in buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).split("\n")]
        lines = [x for x in lines if x]
        bad = [x for x in lines if not clean_url(x)]
        if bad:
            self.note.set_text("Not an address (it should start with https://): %s" % bad[0][:50])
            self.note.show()
            return
        try:
            STORE.set_urls(lines)
        except OSError as e:
            self.note.set_text("Can't save: %s" % e)
            self.note.show()
            return
        self.destroy()
