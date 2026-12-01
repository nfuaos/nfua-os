"""Executor: what each plan would run, with made-up windows (no display; nothing is started)."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from nfua_common import apps as shell_apps  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

import actions  # noqa: E402
import catalog  # noqa: E402
import parse  # noqa: E402

t = Checks("voice actions")

apps = [
    catalog.App("google-chrome", "Google Chrome", ["/usr/bin/google-chrome-stable"], path="/x/google-chrome.desktop",
                wm_class="google-chrome"),
    catalog.App("chrome-abc-Default", "Gemini", ["/opt/google/chrome/google-chrome", "--app-id=abc"],
                path="/x/chrome-abc-Default.desktop", wm_class="crx_abc"),
    catalog.App("nfua-paint", "Paint", ["python3", "/h/apps/nfua-paint/paint.py"], path="/x/nfua-paint.desktop",
                wm_class="nfua-paint"),
    catalog.App("Dota 2", "Dota 2", ["steam", "steam://rungameid/570"], path="/x/Dota 2.desktop", wm_class="dota2",
                steam_id="570"),
    catalog.App("net.local.home-assistant-app", "Open Home Assistant App", ["/h/.local/bin/home-assistant-app"],
                path="/x/ha.desktop", hidden=True),
    catalog.App("steam:1000010", "Sky Harbor", ["steam", "steam://rungameid/1000010"], steam_id="1000010"),
]
cat = catalog.Catalog(apps, {"home assistant": "net.local.home-assistant-app", "chrome": "google-chrome"})

W = actions.Window
OPEN_WINS = [
    W(0x1000001, "google-chrome", "Google-chrome", "News - Google Chrome", 0, []),
    W(0x1000002, "crx_abc", "Google-chrome", "Gemini", 0, []),
    W(0x1000003, "paint.py", "nfua-paint", "Untitled - Paint", 0, []),
    W(0x1000004, "dota2", "dota2", "Dota 2", 0, []),
    W(0x1000005, "crx_zzz", "Google-chrome", "Overview – Home Assistant", 0, []),
    W(0x1000006, "google-chrome", "Google-chrome", "Mail - Google Chrome", 0, []),
]


class Fake(actions.Executor):
    def __init__(self, wins=None, active=None, volume=40):
        self.calls = []
        super().__init__(dry_run=True, runner=self._run)
        self._wins, self._active, self._volume = OPEN_WINS if wins is None else wins, active, volume

    def _run(self, kind, argv):
        self.calls.append((kind, argv))
        if argv[:2] == ["pactl", "get-sink-volume"]:
            if self._volume is None:
                return ""
            return "Volume: front-left: 26214 /  %d%% / -23,88 dB,   front-right: 26214 /  %d%% / -23,88 dB" % (
                self._volume, self._volume)
        return True

    def windows(self):
        return list(self._wins)

    def active(self):
        return self._active


def run(text, **kw):
    ex = Fake(**kw)
    res = ex.run(parse.plan(text, cat), cat)
    return res, ex.calls


t.ok(actions.forced_dry_run(), "inside the test harness every executor is a dry run")
t.ok(actions.Executor(dry_run=False).dry_run, "dry_run=False cannot switch it off inside the harness")
t.ok(not actions.Executor().real_x, "no real window-manager requests without the hidden-screen switch")
for marker in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "AGY_SESSION"):
    t.ok(actions.forced_dry_run({marker: "1"}), "forced_dry_run triggers on %s" % marker)
t.ok(not actions.forced_dry_run({"PATH": "/usr/bin"}), "forced_dry_run is false in a clean env")

# window ownership
t.eq([w.xid for w in actions.windows_of(cat.by_id["google-chrome"], OPEN_WINS)], [0x1000001, 0x1000006],
     "chrome = the browser windows only, not the web apps")
t.eq([w.xid for w in actions.windows_of(cat.by_id["chrome-abc-Default"], OPEN_WINS)], [0x1000002], "Gemini = its crx window")
t.eq([w.xid for w in actions.windows_of(cat.by_id["nfua-paint"], OPEN_WINS)], [0x1000003], "Paint by WM_CLASS")
t.eq([w.xid for w in actions.windows_of(cat.by_id["Dota 2"], OPEN_WINS)], [0x1000004], "Dota by WM_CLASS")
t.eq([w.xid for w in actions.windows_of(cat.by_id["net.local.home-assistant-app"], OPEN_WINS)], [0x1000005],
     "a launcher app without a class: by its title")
t.eq(actions.windows_of(cat.by_id["steam:1000010"], OPEN_WINS), [], "a game that is not running owns nothing")

# launches
res, calls = run("Open Dota")
t.eq(calls, [("start", ["gio", "launch", "/x/Dota 2.desktop"])], "open dota -> gio launch its desktop file")
t.ok(res["ok"] and res["say"] == "Opening Dota 2", "open dota: message", res)
res, calls = run("Play Sky Harbor")
t.eq(calls, [("start", ["steam", "steam://rungameid/1000010"])], "a Steam game without a desktop file -> steam://")
res, calls = run("Open YouTube")
t.eq(calls, [("start", ["xdg-open", "https://www.youtube.com/"])], "a site -> xdg-open (default browser)")
res, calls = run("Search for funny cats")
t.eq(calls[0][1][0], "xdg-open", "a search -> xdg-open")

# closing: polite _NET_CLOSE_WINDOW for every window of that app, nothing else
res, calls = run("Close Chrome")
t.eq(calls, [("x11", ["_NET_CLOSE_WINDOW", 0x1000001, 0, 2]), ("x11", ["_NET_CLOSE_WINDOW", 0x1000006, 0, 2])],
     "close chrome -> close both browser windows, not Gemini")
res, calls = run("Close Paint")
t.eq(calls, [("x11", ["_NET_CLOSE_WINDOW", 0x1000003, 0, 2])], "close paint")
res, calls = run("Close Sky Harbor")
t.ok(not res["ok"] and calls == [] and "isn't open" in res["say"], "closing what is not open says so", res)

# focus: running -> activate, not running -> launch
res, calls = run("Switch to Paint")
t.eq(calls, [("x11", ["_NET_ACTIVE_WINDOW", 0x1000003])], "switch to a running app -> activate its window")
res, calls = run("Switch to Sky Harbor")
t.eq(calls, [("start", ["steam", "steam://rungameid/1000010"])], "switch to an app that is not running -> start it")

# active window
active = OPEN_WINS[2]
res, calls = run("Close this window", active=active)
t.eq(calls, [("x11", ["_NET_CLOSE_WINDOW", 0x1000003, 0, 2])], "close this window -> the active one")
res, calls = run("Minimize", active=active)
t.eq(calls, [("x11", ["WM_CHANGE_STATE", 0x1000003, 3])], "minimize -> IconicState")
res, calls = run("Maximize", active=active)
t.eq(calls, [("x11", ["_NET_WM_STATE", 0x1000003, 1, "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ", 2])],
     "maximize -> _NET_WM_STATE add both")
res, calls = run("Close this window", active=None)
t.ok(not res["ok"] and calls == [], "no active window (desktop / taskbar focused): nothing is closed", res)
res, calls = run("Show desktop")
t.eq(calls, [("x11", ["_NET_SHOWING_DESKTOP", 0, 1])], "show desktop")

# volume and others
res, calls = run("Set volume to 30")
t.eq([c for c in calls if c[1][0] == "pactl"][-1], ("call", ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "30%"]),
     "set volume")
def sets(calls):
    return [c[1][-1] for c in calls if c[1][:2] == ["pactl", "set-sink-volume"]]


res, calls = run("Volume up")
t.eq(sets(calls), ["50%"], "volume up from 40 -> exactly 50 %")
t.ok(("call", ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"]) in calls, "volume up unmutes")
t.eq(res["say"], "Volume 50% (was 40%)", "the pill shows the new level")
res, calls = run("More silent")
t.eq(sets(calls), ["30%"], "more silent from 40 -> 30 %")
res, calls = run("Sound louder", volume=43)
t.eq(sets(calls), ["53%"], "louder from 43 -> 53 % (not rounded to a step)")
res, calls = run("Louder", volume=95)
t.eq(sets(calls), ["100%"], "louder never goes over 100 %")
res, calls = run("Quieter", volume=4)
t.eq(sets(calls), ["0%"], "quieter never goes under 0 %")
res, calls = run("Much louder")
t.eq(sets(calls), ["60%"], "much louder = +20")
res, calls = run("Turn it down by 25")
t.eq(sets(calls), ["15%"], "down by 25")
res, calls = run("Set sound 60")
t.eq(sets(calls), ["60%"], "set sound 60")
res, calls = run("Set to 60")
t.eq(sets(calls), ["60%"], "set to 60 = the volume")
res, calls = run("Louder", volume=None)
t.eq(sets(calls), ["+10%"], "level unknown in a dry run: relative +10 % is shown")
res, calls = run("Lock the screen")
t.eq(calls, [("call", ["loginctl", "lock-session"])], "lock -> loginctl lock-session (as Win+L)")
res, calls = run("Take a screenshot")
t.ok(calls[0][1][0].endswith("/snip"), "screenshot -> snip")
res, calls = run("Shut down the computer")
t.ok(not res["ok"] and calls == [], "a refused plan runs nothing")

# step 1: one app's streams (stand-in pactl JSON), Game Mode, desktop by number
STREAMS = [
    {"index": 51, "properties": {"application.name": "Google Chrome", "application.process.id": "777",
                                 "application.process.binary": "chrome"},
     "volume": {"front-left": {"value_percent": "40%"}, "front-right": {"value_percent": "40%"}}},
    {"index": 52, "properties": {"application.name": "Steam", "application.process.id": "888",
                                 "application.process.binary": "steamwebhelper"},
     "volume": {"front-left": {"value_percent": "90%"}}},
    {"index": 53, "properties": {"application.name": "ALSA plug-in [dota2]", "application.process.id": "999",
                                 "application.process.binary": "dota2"},
     "volume": {"mono": {"value_percent": "100%"}}},
]


class FakeSound(Fake):
    def _run(self, kind, argv):
        if argv[:4] == ["pactl", "-f", "json", "list"]:
            self.calls.append((kind, argv))
            return __import__("json").dumps(STREAMS)
        return super()._run(kind, argv)


def run_sound(text):
    ex = FakeSound()
    res = ex.run(parse.plan(text, cat), cat)
    return res, [c for c in ex.calls if c[1][:2] != ["pactl", "-f"]]


res, calls = run_sound("Volume of chrome 30")
t.eq(calls, [("call", ["pactl", "set-sink-input-mute", "51", "0"]), ("call", ["pactl", "set-sink-input-volume", "51", "30%"])],
     "volume of chrome 30 -> only chrome's stream (by its application name)", res)
res, calls = run_sound("Make chrome quieter")
t.eq(calls, [("call", ["pactl", "set-sink-input-volume", "51", "30%"])], "chrome quieter: 40 -> 30 on its stream only")
res, calls = run_sound("Mute Dota")
t.eq(calls, [("call", ["pactl", "set-sink-input-mute", "53", "1"])], "a game's stream by its program (window class key)")
res, calls = run_sound("Mute Gemini")
t.ok(not res["ok"] and calls == [] and "not playing" in res["say"], "an app without a stream: says so, changes nothing",
     res)
t.ok(actions.Executor.app_streams is not None and actions._ancestors(os.getpid()) and os.getppid() in actions._ancestors(os.getpid()),
     "a stream's parent processes are walked (a browser's audio helper belongs to its window's process)")
res, calls = run("Turn on game mode")
t.eq([c[1][1:] for c in calls], [["--on"]], "game mode on -> nfua-gamemode --on")
t.ok(calls[0][1][0].endswith("gamemode"), "... the Game Mode command (old or new name)", calls)
res, calls = run("Game mode off")
t.eq([c[1][1:] for c in calls], [["--off"]], "game mode off -> --off")
res, calls = run("Switch to desktop 2")
t.eq(calls, [("x11", ["_NET_CURRENT_DESKTOP", 0, 1, 0])], "desktop 2 -> _NET_CURRENT_DESKTOP 1 (counted from 0)")
res, calls = run("Open devices and printers")
t.ok(len([c for c in calls if c[0] == "start"]) <= 1, "one app is never started twice")

# step 3: the panel is started, or brought to the front when open; volume changes show the indicator
res, calls = run("What can I say")
t.ok(calls and calls[0][0] == "start" and calls[0][1][1].endswith("panel.py") and calls[0][1][2:] == ["--tab", "commands"],
     "what can I say -> panel.py --tab commands", calls)
panel_win = W(0x1000009, "nfua-voice-panel", "nfua-voice-panel", "Voice Commands", 0, [])
res, calls = run("Show voice history", wins=OPEN_WINS + [panel_win])
t.eq(calls, [("x11", ["_NET_ACTIVE_WINDOW", 0x1000009])], "the panel already open: brought to the front")
res, calls = run("Set sound 60")
t.ok(any(c[1][-2:] == ["volume", "show"] and c[1][0].endswith("osd") for c in calls),
     "a volume change asks the shell's indicator to show (nfua-osd volume show)", calls)
import history  # noqa: E402
lines = ["[2026-11-19 11:30:00] heard 'Open Paint.' in 120 ms -> OK: Opening Paint\n",
         "[2026-11-19 11:30:05] heard \"It's loud\" in 90 ms -> OK: Volume down 10% (fixed: 'x') (dry run)\n",
         "[2026-11-19 11:31:00] confirmed 'next track' -> OK: Next track\n",
         "[2026-11-19 11:32:00] heard 'Island.' in 99 ms -> NO: Not a command: \"island\"\n",
         "[2026-11-19 11:33:00]    {\"kind\": \"start\"}\n"]
got = [history.parse_line(x) for x in lines]
t.eq([(g or {}).get("heard") for g in got], ["Open Paint.", "It's loud", "next track", "Island.", None], "history lines read")
t.ok(got[1]["say"] == "Volume down 10%" and got[1]["dry_run"] and got[3]["ok"] is False, "say / dry run / failed", got)
import tempfile  # noqa: E402
tmp = tempfile.mkdtemp(prefix="nfua-voice-hist-")
with open(os.path.join(tmp, "v.log"), "w") as f:
    f.writelines(lines)
t.eq([e["heard"] for e in history.read(2, files=[os.path.join(tmp, "v.log")])], ["Island.", "next track"],
     "history.read: newest first, limited")

# step 4: the shell's own commands, timers, layouts, typing, Settings pages, snapping
class FakeQ(Fake):
    def _run(self, kind, argv):
        if argv == ["setxkbmap", "-query"]:
            self.calls.append((kind, argv))
            return "rules: evdev\nmodel: pc105\nlayout: us,ua\n"
        return super()._run(kind, argv)


def run_q(text, **kw):
    ex = FakeQ(**kw)
    res = ex.run(parse.plan(text, cat), cat)
    return res, [c for c in ex.calls if c[0] != "query"]


res, calls = run("Next desktop")
t.ok(calls[0][1][0].endswith("alttab") and calls[0][1][1:] == ["--desktop", "right"], "next desktop -> nfua-alttab --desktop right", calls)
res, calls = run("New desktop")
t.eq(calls[0][1][1:], ["--desktop", "new"], "new desktop -> --desktop new")
res, calls = run("Task view")
t.eq(calls[0][1][1:], ["--taskview"], "task view -> nfua-alttab --taskview")
active_paint = OPEN_WINS[2]
res, calls = run("Move this window to desktop 2", active=active_paint)
t.eq(calls, [("x11", ["_NET_WM_DESKTOP", 0x1000003, 1, 2])], "move the active window to desktop 2")
res, calls = run("Snap left", active=active_paint)
t.eq(calls[0], ("x11", ["_NET_WM_STATE", 0x1000003, 0, "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ", 2]),
     "snap: unmaximize first")
res, calls = run("Turn on do not disturb for 30 minutes")
t.eq(calls[0][1][1:], ["--set", "focus_assist=+30"], "do not disturb 30 min -> Notification Center focus_assist=+30")
t.ok(calls[0][1][0].endswith("actioncenter"), "... through its own command", calls)
res, calls = run("Turn off do not disturb")
t.eq(calls[0][1][1:], ["--set", "focus_assist=off"], "do not disturb off")
# step 4b: the Clock through a stand-in nfua-clock (found by nfua_common.apps on PATH)
import json as _json  # noqa: E402
import stat  # noqa: E402
import tempfile  # noqa: E402
STUB = tempfile.mkdtemp(prefix="nfua-voice-clock-")
LIST = {"timers": [{"label": "Tea", "state": "running", "left": 200.4}, {"label": "Eggs", "state": "paused", "left": 61},
                   {"label": "Old", "state": "done", "left": 0}]}
with open(os.path.join(STUB, "nfua-clock"), "w") as f:
    f.write("#!/bin/sh\n[ \"$1 $2\" = '--list --json' ] && echo '%s' && exit 0\nexit 0\n" % _json.dumps(LIST))
os.chmod(os.path.join(STUB, "nfua-clock"), 0o755)
SAVED_PATH = os.environ["PATH"]
os.environ["PATH"] = STUB + ":/usr/bin:/bin"                     # the stand-in only; no real Clock


class ClockRun(Fake):
    def _run(self, kind, argv):                                  # read-only queries run (the stand-in answers)
        if kind == "query":
            return actions.Executor.query(actions.Executor(dry_run=True), argv)
        return super()._run(kind, argv)


def run_c(text, **kw):
    ex = ClockRun(**kw)
    res = ex.run(parse.plan(text, cat, context=kw.pop("context", None)), cat)
    return res, ex.calls


res, calls = run_c("Start a 10 minute timer called tea")
t.eq(calls, [("call", [os.path.join(STUB, "nfua-clock"), "--timer", "10m", "--label", "tea"])],
     "a timer -> nfua-clock --timer 10m --label tea", calls)
res, calls = run_c("Pause the timer")
t.eq(calls[-1], ("call", [os.path.join(STUB, "nfua-clock"), "--pause", "Tea"]),
     "pause the timer = the running one that ends first (read from --list --json)")
res, calls = run_c("How long is left")
t.ok(res["ok"] and res["say"] == "Tea 3:20 left; Eggs 1:01 left (paused)", "how long is left: from the Clock's list", res)
res, calls = run_c("How much time is left on the eggs timer")
t.eq(res["say"], "Eggs 1:01 left (paused)", "... for one timer by its name")
SAVED_HOME = os.environ.get("HOME", "")
os.environ["PATH"] = "/usr/bin:/bin"                             # no Clock at all (PATH nor ~/.local/bin)
os.environ["HOME"] = STUB
res, calls = run("Remind me in 10 minutes to call mom")
argv = calls[0][1]
t.ok(argv[:2] == ["systemd-run", "--user"] and "--on-active=600s" in argv and argv[-2:] == ["Reminder", "call mom"]
     and "notify-send" in argv, "no Clock: a reminder = a transient user timer that shows a notification", argv)
res, calls = run("Set a timer for 5 minutes")
t.eq(calls[0][1][-2:], ["Timer", "5 minutes are up"], "no Clock: a timer's notification")
res, calls = run("Cancel the timers")
t.eq(calls, [("call", ["systemctl", "--user", "stop", "nfua-voice-timer-*.timer"])], "no Clock: cancel = this app's timers")
res, calls = run("Start the stopwatch")
t.ok(not res["ok"] and "not installed" in res["say"] and calls == [], "no Clock: the stopwatch says so", res)
# brightness on a PC without its own brightness command: the shell's indicator (a stand-in
# nfua-osd) ranks the devices and sets them; the old pick by name order (acpi_video0 first) is gone
OSD_JSON, DDC_JSON = os.path.join(STUB, "osd.json"), os.path.join(STUB, "ddc.json")
with open(os.path.join(STUB, "nfua-osd"), "w") as f:
    f.write('#!/bin/sh\ncase "$*" in\n  *--get-brightness*--ddc*) cat "%s" ;;\n  *--get-brightness*) cat "%s" ;;\n'
            '  *) exit 0 ;;\nesac\n' % (DDC_JSON, OSD_JSON))
os.chmod(os.path.join(STUB, "nfua-osd"), 0o755)
OSD = os.path.join(STUB, "nfua-osd")
os.environ["PATH"] = STUB + ":/usr/bin:/bin"


def osd_answers(main, ddc):
    for path, data in ((OSD_JSON, main), (DDC_JSON, ddc)):
        with open(path, "w") as f:
            json.dump(data, f)


osd_answers({"devices": [{"id": "acpi_video0", "type": "firmware", "kind": "internal"},
                         {"id": "intel_backlight", "type": "raw", "kind": "internal"}], "default": "intel_backlight"},
            {"devices": [], "default": None})
res, calls = run_c("Brightness 50")
t.ok(res["ok"] and calls == [("call", [OSD, "brightness", "50", "--device", "intel_backlight"])],
     "a laptop: the indicator's pick (intel_backlight), not the first name (acpi_video0)", (res, calls))
osd_answers({"devices": [], "default": None},
            {"devices": [{"id": "ddc:5", "type": "ddc", "kind": "external"}], "default": None})
res, calls = run_c("Brightness 70")
t.ok(res["ok"] and calls == [("call", [OSD, "brightness", "70", "--device", "ddc:5"])],
     "no panel: the first DDC/CI monitor the indicator finds", (res, calls))
osd_answers({"devices": [], "default": None}, {"devices": [], "default": None})
res, calls = run_c("Brightness 70")
t.ok(not res["ok"] and "no brightness control" in res["say"] and calls == [], "neither: says so", res)
os.remove(OSD)
res, calls = run_c("Brightness 70")
t.ok(not res["ok"] and "nfua-osd" in res["say"] and calls == [], "no indicator at all: says what is missing", res)
os.environ["PATH"] = SAVED_PATH
os.environ["HOME"] = SAVED_HOME
res, calls = run_q("Switch the keyboard to Ukrainian")
t.eq(calls, [("x11", ["XkbLockGroup", 1])], "ukrainian = the second group of us,ua")
res, calls = run_q("Switch layout")
t.eq(calls, [("x11", ["XkbLockGroup", None])], "switch layout = the next group")
res, calls = run_q("Switch the keyboard to German")
t.ok(not res["ok"] and "No German" in res["say"] and calls == [], "a layout that is not set up: says so", res)
res, calls = run("Type: Hello, World!")
t.ok(calls[0][1][0].endswith("dictate") and calls[0][1][1:] == ["--type", "Hello, World!"],
     "type -> Dictation's --type with the words as said", calls)
os.environ["NFUA_VOICE_SETTINGS_PAGES"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nothing.json")
res, calls = run("Open display settings")
t.ok(res["ok"] is False or calls[0][1][-2:] != ["--page", "display"], "no page list: no page")
pages = os.path.join(__import__("tempfile").mkdtemp(prefix="nfua-voice-pages-"), "p.json")
with open(pages, "w") as f:
    f.write('[{"name": "display", "title": "Display", "aliases": []}]')
os.environ["NFUA_VOICE_SETTINGS_PAGES"] = pages
cat_pages = catalog.Catalog(apps, {})
ex = Fake()
res = ex.run(parse.plan("Open display settings", cat_pages), cat_pages)
t.ok(ex.calls and ex.calls[0][1][-2:] == ["--page", "display"] and ex.calls[0][1][0].endswith("settings"),
     "a Settings page -> nfua-settings --page NAME", ex.calls)

# list_windows filters (shell parts, protected processes) - pure function parts
t.ok({"nfua-taskbar", "nfua-desktop", "desktop.py", "taskbar.py"} <= actions.SHELL_CLASSES,
     "taskbar and desktop windows are never offered")
olds = {o for n in ("nfua-taskbar", "nfua-desktop", "nfua-tray") for o in shell_apps.names(n)[1:]}
t.ok(olds and olds <= actions.SHELL_CLASSES, "also under their old names while the shell moves", sorted(olds))

sys.exit(t.finish())
