"""Catalog + parser: spoken sentences -> plans, against a made-up set of apps (no display)."""
from nfua_common.testing import require_harness; require_harness()  # noqa: E702

import datetime
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from nfua_common import apps as shell_apps  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

WORK = tempfile.mkdtemp(prefix="nfua-voice-parse-")
APPS = os.path.join(WORK, "share", "applications")
os.makedirs(APPS)
STEAM = os.path.join(WORK, "steamlib")
os.makedirs(os.path.join(STEAM, "steamapps"))
os.environ["HOME"] = WORK
os.environ["NFUA_VOICE_SCREENSHOTS"] = os.path.join(WORK, "Desktop", "Screenshots")   # a stand-in of Snip's setting
for d in ("Downloads", "Documents", "Desktop/Screenshots", "Games"):
    os.makedirs(os.path.join(WORK, d), exist_ok=True)


def desktop(did, **kv):
    lines = ["[Desktop Entry]", "Type=Application"] + ["%s=%s" % (k, v) for k, v in kv.items()]
    lines += ["", "[Desktop Action new]", "Name=New Window", "Exec=ignored"]
    with open(os.path.join(APPS, did + ".desktop"), "w") as f:
        f.write("\n".join(lines) + "\n")


desktop("google-chrome", Name="Google Chrome", Exec="/usr/bin/google-chrome-stable %U", StartupWMClass="google-chrome")
# Shell apps during the move to the new names (old names from the library's transition table):
# Paint moved (its new entry shown, the old one hidden and starting the new command), the
# calculator not yet (only its old entry), Explorer's This PC entry still old, and the start menu
# has an entry whose id says nothing (found by the folder its Exec= starts).
OLD = {new: (shell_apps.names(new)[1:] or [new + "-old"])[0]
       for new in ("nfua-paint", "nfua-calc", "nfua-explorer", "nfua-startmenu")}
desktop("nfua-paint", Name="Paint", Exec="python3 /home/x/apps/nfua-paint/paint.py %f", StartupWMClass="nfua-paint")
desktop(OLD["nfua-paint"], Name="Paint", Exec="/home/x/.local/bin/nfua-paint %f", NoDisplay="true")
desktop(OLD["nfua-calc"], Name="Calculator", Exec="python3 /home/x/apps/%s/run.py" % OLD["nfua-calc"])
desktop(OLD["nfua-explorer"] + "-this-pc", Name="This PC", Exec="python3 /home/x/apps/%s/run.py" % OLD["nfua-explorer"])
desktop("nfua-devices", Name="Devices and Printers", Exec="/home/x/.local/bin/nfua-devices")
desktop("nfua-settings-mouse", Name="Mouse", Exec="/home/x/.local/bin/nfua-settings mouse")
desktop("nfua-clock", Name="Clock", Exec="/home/x/.local/bin/nfua-clock")
desktop("nfua-services", Name="Services", Exec="/home/x/.local/bin/nfua-services")
desktop("nfua-msinfo", Name="System Information", Exec="/home/x/.local/bin/nfua-msinfo")
desktop("xkill", Name="Kill a window", Exec="xkill")
desktop("format-disk", Name="Format Disk", Exec="disks --format")
desktop("net.local.menu", Name="Menu", Exec="python3 /home/x/apps/%s/menu.py" % OLD["nfua-startmenu"], NoDisplay="true")
desktop("Dota 2", Name="Dota 2", Exec="steam steam://rungameid/570", StartupWMClass="dota2")
desktop("steam", Name="Steam", Exec="/usr/games/steam %U", StartupWMClass="steam")
desktop("chrome-abc-Default", Name="Gemini", Exec="/opt/google/chrome/google-chrome --profile-directory=Default --app-id=abc",
        StartupWMClass="crx_abc")
desktop("net.local.shutdown-now", Name="Shut Down PC", Exec="/home/x/.local/bin/shutdown-countdown", NoDisplay="true")
desktop("hidden-thing", Name="Hidden Thing", Exec="thing", Hidden="true")
desktop("kde-only", Name="KDE Only", Exec="kthing", OnlyShowIn="KDE;")
desktop("org.qbittorrent.qBittorrent", Name="qBittorrent", Exec="qbittorrent %U", Keywords="torrent;download;")
desktop("xfce4-terminal", Name="Xfce Terminal", Exec="xfce4-terminal", GenericName="Terminal Emulator")
with open(os.path.join(STEAM, "steamapps", "appmanifest_1000010.acf"), "w") as f:
    f.write('"AppState"\n{\n\t"appid"\t\t"1000010"\n\t"name"\t\t"Sky Harbor®"\n}\n')
with open(os.path.join(STEAM, "steamapps", "appmanifest_570.acf"), "w") as f:
    f.write('"AppState"\n{\n\t"appid"\t\t"570"\n\t"name"\t\t"Dota 2"\n}\n')
with open(os.path.join(STEAM, "steamapps", "appmanifest_1493710.acf"), "w") as f:
    f.write('"AppState"\n{\n\t"appid"\t\t"1493710"\n\t"name"\t\t"Proton Experimental"\n}\n')
ALIASES = os.path.join(WORK, "aliases.conf")
with open(ALIASES, "w") as f:
    f.write("# test aliases\nmy game = Dota 2\nbank = url:https://bank.example/\nstuff = folder:~/Documents\n"
            "internet = folder:~/Downloads\n")

PAGES = os.path.join(WORK, "pages.json")          # a stand-in of `nfua-settings --list-pages --json`
with open(PAGES, "w") as f:
    __import__("json").dump([{"name": "display", "title": "Display", "aliases": []},
                             {"name": "mouse", "title": "Mouse", "aliases": ["mousetouchpad"]},
                             {"name": "defaultapps", "title": "Default apps", "aliases": []},
                             {"name": "notifications", "title": "Notifications & actions", "aliases": ["notifications"]}], f)
os.environ["NFUA_VOICE_SETTINGS_PAGES"] = PAGES
os.environ["NFUA_VOICE_DATA_DIRS"] = os.path.join(WORK, "share")
os.environ["NFUA_VOICE_STEAM_LIBS"] = STEAM
import catalog  # noqa: E402
import parse  # noqa: E402

t = Checks("voice parse")
cat = catalog.Catalog.load(alias_file=ALIASES)
ids = {a.id for a in cat.apps}
t.ok("google-chrome" in ids and "nfua-paint" in ids, "desktop files read", sorted(ids))
t.ok(all(OLD[n] != n + "-old" for n in OLD), "the library's transition table knows the old names", OLD)
t.eq(catalog.shell_entry("nfua-paint", cat.by_id, cat.apps).id, "nfua-paint",
     "a shell app by its new name: the shown new entry beats the hidden old one")
t.eq(catalog.shell_entry("nfua-calc", cat.by_id, cat.apps).id, OLD["nfua-calc"],
     "a shell app that has not moved yet: its old entry")
t.eq(catalog.shell_entry("nfua-explorer:this-pc", cat.by_id, cat.apps).id, OLD["nfua-explorer"] + "-this-pc",
     "a second menu entry of a shell app (<name>-<entry>) by its old name")
t.eq(catalog.shell_entry("nfua-startmenu", cat.by_id, cat.apps).id, "net.local.menu",
     "an entry whose id says nothing: found by the folder its Exec= starts")
t.ok(catalog.shell_entry("nfua-regedit", cat.by_id, cat.apps) is None, "an app that is not installed: no entry")
t.ok("paint" in cat.by_id["nfua-paint"].aliases and "paint" not in cat.by_id[OLD["nfua-paint"]].aliases,
     "the built-in alias goes to the new entry only")
t.ok("this pc" in cat.by_id[OLD["nfua-explorer"] + "-this-pc"].aliases, "the This PC alias finds the old entry")
t.ok("net.local.shutdown-now" not in ids, "a shutdown entry is never in the catalog")
t.ok("hidden-thing" not in ids and "kde-only" not in ids, "Hidden= and OnlyShowIn=KDE entries skipped")
t.ok("steam:1000010" in ids, "a Steam game without a desktop file comes from its manifest")
t.ok("steam:570" not in ids, "a Steam game with a desktop file is not listed twice")
t.ok("steam:1493710" not in ids, "Proton is not a game")
t.eq(cat.by_id["steam:1000010"].name, "Sky Harbor", "® is dropped from names")
t.eq(cat.by_id["chrome-abc-Default"].wm_keys(), {"crx_abc"}, "a Chrome web app owns only its crx_ windows")
t.eq(cat.by_id[OLD["nfua-calc"]].wm_keys(), {OLD["nfua-calc"]}, "a python app without a window class: its folder name")
t.eq(cat.by_id["Dota 2"].wm_keys(), {"dota2", "steam_app_570"}, "a Steam game: window class + steam_app_N")
t.ok("internet" in cat.by_id["google-chrome"].aliases and "my game" in cat.by_id["Dota 2"].aliases,
     "a user folder / url alias keeps the built-in app alias of that name; app aliases attach",
     cat.by_id["google-chrome"].aliases)
t.eq(catalog.norm("Counter-Strike 2"), "counter strike 2", "norm: punctuation")
t.eq(catalog.norm("Dota two"), "dota 2", "norm: number words")
t.eq(catalog.norm("CS2"), "cs 2", "norm: letters glued to digits")
t.eq(catalog._unescape_exec('"/opt/my app/run" --x "a b" %U'), ["/opt/my app/run", "--x", "a b"], "Exec= quoting")


def P(text):
    return parse.plan(text, cat, now=datetime.datetime(2026, 11, 17, 9, 5))


def acts(text):
    return [(a["do"], a.get("app") or a.get("url") or a.get("op") or a.get("path") or a.get("query")) for a in P(text)["actions"]]


cases = [
    ("Open Dota.", [("launch", "Dota 2")]),
    ("open dota two", [("launch", "Dota 2")]),
    ("Open DotA 2!", [("launch", "Dota 2")]),
    ("Play Sky Harbor.", [("launch", "steam:1000010")]),
    ("Open Chrome.", [("launch", "google-chrome")]),
    ("Close Chrome.", [("close", "google-chrome")]),
    ("Quit Google Chrome please.", [("close", "google-chrome")]),
    ("Open Paint.", [("launch", "nfua-paint")]),
    ("Close paint.", [("close", "nfua-paint")]),
    ("Hey computer, could you open the calculator for me?", [("launch", OLD["nfua-calc"])]),
    ("Open this PC", [("launch", OLD["nfua-explorer"] + "-this-pc")]),
    ("Open crome", [("launch", "google-chrome")]),
    ("Chrome.", [("launch", "google-chrome")]),
    ("Open terminal", [("launch", "xfce4-terminal")]),
    ("Open torrent", [("launch", "org.qbittorrent.qBittorrent")]),
    ("Open my game", [("launch", "Dota 2")]),
    ("Open bank", [("url", "https://bank.example/")]),
    ("Open stuff", [("folder", os.path.join(WORK, "Documents"))]),
    ("Open the stuff folder", [("folder", os.path.join(WORK, "Documents"))]),
    ("Open internet", [("folder", os.path.join(WORK, "Downloads"))]),
    ("Open chrome and paint", [("launch", "google-chrome"), ("launch", "nfua-paint")]),
    ("Close Chrome and Dota", [("close", "google-chrome"), ("close", "Dota 2")]),
    ("Open Gemini", [("launch", "chrome-abc-Default")]),
    # step 1: a whole app name with "and" is one app, launched / closed once; no repeats
    ("Open devices and printers", [("launch", "nfua-devices")]),
    ("Close devices and printers", [("close", "nfua-devices")]),
    ("Open chrome and google chrome", [("launch", "google-chrome")]),
    ("Close chrome and google chrome", [("close", "google-chrome")]),
    # step 1: virtual desktop by number, never the desktop background settings
    ("Switch to desktop 2", [("desktop", "go")]),
    ("Go to desktop two", [("desktop", "go")]),
    ("Workspace 3", [("desktop", "go")]),
    ("Go to the desktop", [("window", "show_desktop")]),
    # step 1: Game Mode on / off through its own command; "open game mode" still opens its window
    ("Turn on game mode", [("gamemode", "on")]),
    ("Game mode off", [("gamemode", "off")]),
    ("Turn game mode off", [("gamemode", "off")]),
    ("Enable game mode", [("gamemode", "on")]),
    ("Toggle game mode", [("gamemode", "toggle")]),
    # step 1: one app's volume; the speakers' own phrases unchanged
    ("Volume of chrome 30", [("app_volume", "google-chrome")]),
    ("Set chrome volume to 40 percent", [("app_volume", "google-chrome")]),
    ("Mute chrome", [("app_volume", "google-chrome")]),
    ("Unmute Chrome", [("app_volume", "google-chrome")]),
    ("Make chrome quieter", [("app_volume", "google-chrome")]),
    ("Turn steam up", [("app_volume", "steam")]),
    ("Set sound 60", [("volume", "set")]),
    ("Set volume to 30", [("volume", "set")]),
    ("Mute the sound", [("volume", "mute")]),
    ("Turn it up", [("volume", "up")]),
    # step 4: desktops, Task View, snapping, do not disturb, timers, layouts, typing, Settings pages
    ("Next desktop", [("desktop", "next")]),
    ("Go to the previous desktop", [("desktop", "previous")]),
    ("New desktop", [("desktop", "new")]),
    ("Move this window to desktop 2", [("desktop", "move")]),
    ("Task view", [("taskview", None)]),
    ("Show all windows", [("taskview", None)]),
    ("Snap left", [("window", "snap")]),
    ("Snap this window to the right", [("window", "snap")]),
    ("Do not disturb", [("dnd", "on")]),
    ("Turn on do not disturb for 30 minutes", [("dnd", "on")]),
    ("Turn off do not disturb", [("dnd", "off")]),
    ("Set a timer for 5 minutes", [("clock", None)]),
    ("Remind me in 10 minutes to call mom", [("clock", None)]),
    ("Remind me to stretch in 1 hour", [("clock", None)]),
    ("Cancel the timer", [("clock", None)]),
    ("Switch layout", [("layout", None)]),
    ("Switch the keyboard to Ukrainian", [("layout", None)]),
    ("Open display settings", [("settings", None)]),
    ("Open the mouse settings", [("settings", None)]),
    ("Settings for default apps", [("settings", None)]),
    # step 2: misheard words from real failed commands are put right before the rules
    ("Volume Lover.", [("volume", "down")]),
    ("Lovers the Volume.", [("volume", "down")]),
    ("Rightness 100.", [("brightness", None)]),
    ("Lost Torrent.", [("close", "org.qbittorrent.qBittorrent")]),
    ("Clothes chrome", [("close", "google-chrome")]),
    ("Open Mouth.", [("launch", "nfua-settings-mouse")]),
    ("Open system information", [("launch", "nfua-msinfo")]),
    ("Switch to Steam.", [("focus", "steam")]),
    ("Go to YouTube.", [("url", "https://www.youtube.com/")]),
    ("Open youtube.com", [("url", "https://youtube.com/")]),
    ("Open github dot com", [("url", "https://github.com/")]),
    ("Open Downloads.", [("folder", os.path.join(WORK, "Downloads"))]),
    ("Open the downloads folder.", [("folder", os.path.join(WORK, "Downloads"))]),
    ("Open screenshots", [("folder", os.path.join(WORK, "Desktop", "Screenshots"))]),
    ("Open the recycle bin", [("folder", "trash:///")]),
    ("Search for weather in Kyiv.", [("url", "https://www.google.com/search?q=weather+in+kyiv")]),
    ("Search YouTube for funny cats.", [("url", "https://www.youtube.com/results?search_query=funny+cats")]),
    ("Search for funny cats on YouTube", [("url", "https://www.youtube.com/results?search_query=funny+cats")]),
    ("Play lo-fi beats on YouTube", [("url", "https://www.youtube.com/results?search_query=lo+fi+beats")]),
    ("Google best pizza", [("url", "https://www.google.com/search?q=best+pizza")]),
    ("Find files called invoice", [("file_search", "invoice")]),
    ("Search my computer for tax report", [("file_search", "tax report")]),
    ("Volume up.", [("volume", "up")]),
    ("Turn the volume down.", [("volume", "down")]),
    ("Set volume to 30 percent.", [("volume", "set")]),
    ("Mute.", [("volume", "mute")]),
    ("Louder.", [("volume", "up")]),
    ("Sound louder", [("volume", "up")]),
    ("Turn up the music", [("volume", "up")]),
    ("Quieter.", [("volume", "down")]),
    ("More silent.", [("volume", "down")]),
    ("Make it more quiet", [("volume", "down")]),
    ("It's too loud", [("volume", "down")]),
    ("Turn it down", [("volume", "down")]),
    ("Set sound 60", [("volume", "set")]),
    ("Set sound to 60%.", [("volume", "set")]),
    ("Set to 60.", [("volume", "set")]),
    ("Sound 60", [("volume", "set")]),
    ("Sound 40.", [("volume", "set")]),
    ("Sound Forty.", [("volume", "set")]),
    ("Set Sound Louder.", [("volume", "up")]),
    ("Set sound a bit louder.", [("volume", "up")]),
    ("Make the sound quieter", [("volume", "down")]),
    ("Turn the volume down a bit", [("volume", "down")]),
    ("Unmet.", [("volume", "unmute")]),
    ("Quiet.", [("volume", "down")]),
    ("Open calculator settings", [("launch", OLD["nfua-calc"])]),
    ("How long till sunrise?", [("url", "https://www.google.com/search?q=how+long+till+sunrise")]),
    ("Unmute", [("volume", "unmute")]),
    ("Brightness 50", [("brightness", None)]),
    ("Set Brightness 100.", [("brightness", None)]),
    ("Set brightness to 40", [("brightness", None)]),
    ("Set the brightness to sixty", [("brightness", None)]),
    ("Next track.", [("media", "Next")]),
    ("Pause the music.", [("media", "Pause")]),
    ("Play.", [("media", "Play")]),
    ("Take a screenshot.", [("screenshot", None)]),
    ("Lock the computer", [("lock", None)]),
    ("Close this window.", [("window", "close")]),
    ("Close it", [("window", "close")]),
    ("Minimize.", [("window", "minimize")]),
    ("Maximize the window", [("window", "maximize")]),
    ("Show the desktop.", [("window", "show_desktop")]),
    ("Minimize everything", [("window", "show_desktop")]),
    ("Minimize Chrome", [("minimize", "google-chrome")]),
    ("Never mind.", []),
]
for text, want in cases:
    t.eq(acts(text), want, "%-40s" % text, detail=P(text)["say"])

t.eq(P("Volume up by 20")["actions"][0]["by"], 20, "volume up by 20: the amount is kept")
t.eq(P("Set the volume to 30")["actions"][0]["value"], 30, "volume value")
t.eq(P("Set sound to sixty five")["actions"][0]["value"], 65, "number words: sixty five")
t.eq(P("Volume a hundred")["actions"][0]["value"], 100, "number words: a hundred")
t.eq(P("Louder")["actions"][0]["by"], 10, "louder = +10")
t.eq(P("Much louder")["actions"][0]["by"], 20, "much louder = +20")
t.eq(P("Quieter by twenty")["actions"][0]["by"], 20, "quieter by twenty")
t.ok(not P("Turn it off")["ok"], "turn it off is still refused (power)")
t.eq(P("Set Brightness 100.")["actions"][0]["value"], 100, "set brightness 100 = brightness 100, never the volume")
for text in ("Set brightness 100", "Set screen 100", "Set timer 60", "Set alarm to 7", "Set monitor 50"):
    t.ok(not any(a["do"] == "volume" for a in P(text)["actions"]), "never the volume: %s" % text, P(text)["say"])
t.eq(P("Set to sixty five")["actions"][0]["value"], 65, "set to sixty five = volume 65")
t.eq(P("What time is it?")["say"], "It's 09:05", "the time is said, nothing runs")
t.eq(P("Open Dota")["say"], "Opening Dota 2", "the message names the app")
t.eq(P("Open bank")["say"], "Opening Bank", "an alias is named like a site in the message")
t.eq([a.get("n") for a in P("Switch to desktop 2")["actions"]], [2], "desktop number 2")
def args(text, **kw):
    return [a.get("args") for a in parse.plan(text, cat, now=datetime.datetime(2026, 11, 17, 9, 5), **kw)["actions"]]


# step 5: Ukrainian commands (put into the English command words; free text kept as said)
import uk  # noqa: E402
import urllib.parse  # noqa: E402
for said, want in (("Відкрий Хром.", [("launch", "google-chrome")]), ("Закрий Пейнт", [("close", "nfua-paint")]),
                   ("Закрий Пейнт і Стім", [("close", "nfua-paint"), ("close", "steam")]),
                   ("Відкрий Дота", [("launch", "Dota 2")]), ("Гучніше!", [("volume", "up")]),
                   ("Зроби тихіше", [("volume", "down")]), ("Гучність шістдесят", [("volume", "set")]),
                   ("Вимкни звук", [("volume", "mute")]), ("Яскравість 50", [("brightness", None)]),
                   ("Закрий це вікно", [("window", "close")]), ("Наступний робочий стіл", [("desktop", "next")]),
                   ("Перейди до Стім", [("focus", "steam")]), ("Зроби скріншот", [("screenshot", None)]),
                   ("Що я можу сказати", [("help", None)]), ("Скасуй", [])):
    t.eq(acts(said), want, "ukrainian: %r" % said)
p = P("Гучність шістдесят")
t.ok(p["actions"][0]["value"] == 60 and p.get("said") == "Гучність шістдесят", "numbers in words; the plan keeps what was said", p)
p = P("Знайди котиків на ютубі")
t.ok(p["actions"][0]["query"] == "котиків" and urllib.parse.quote_plus("котиків") in p["actions"][0]["url"]
     and "котиків" in p["say"], "a search keeps the Ukrainian words (query, url, message)", p)
t.eq(args("Нагадай мені через 10 хвилин подзвонити мамі"), [["--timer", "10m", "--label", "подзвонити мамі"]],
     "a reminder's words as said")
t.eq(args("Розбуди мене о 7:30"), [["--alarm", "07:30"]], "ukrainian alarm")
t.eq(args("Постав будильник на 6 30 по буднях"), [["--alarm", "06:30", "--days", "weekdays"]], "ukrainian alarm, weekdays")
t.eq(args("Запусти секундомір"), [["--stopwatch", "start"]], "ukrainian stopwatch")
t.eq(P("Надрукуй Привіт, світе!")["actions"], [{"do": "type", "text": "Привіт, світе!"}], "type in Ukrainian, as said")
t.eq(uk.translate("Open Chrome"), "Open Chrome", "no Cyrillic: unchanged")
t.eq(uk.translate("відкрий телеграм"), "open telegram", "names said in Ukrainian")
t.eq(uk.translate("сімдесят п'ять"), "75", "numbers in words")
# the language of a session: the keyboard layout active at the key press
import wire  # noqa: E402
for layout, setting, want in (("us,ua:1", "layout", ("uk", ["en", "uk"])), ("us,ua:0", "layout", ("en", ["en", "uk"])),
                              ("us,ua", "layout", (None, ["en", "uk"])), ("us,ua:1", "auto", (None, ["en", "uk"])),
                              ("us,ua:1", "de", ("de", None)), ("xx:0", "layout", (None, None))):
    os.environ["NFUA_VOICE_LAYOUT"] = layout
    t.eq(wire.language_now(setting), want, "language: layout %s, setting %s" % (layout, setting))
del os.environ["NFUA_VOICE_LAYOUT"]

# step 4: details
t.eq(P("Turn on do not disturb for 30 minutes")["actions"][0]["minutes"], 30, "do not disturb for 30 min")
t.eq(P("Focus assist for an hour")["actions"][0]["minutes"], 60, "... for an hour = 60 min")
# step 4b: the Clock (nfua-clock argv; a timer falls back to this app's notification timer)
def args(text, **kw):
    return [a.get("args") for a in parse.plan(text, cat, now=datetime.datetime(2026, 11, 17, 9, 5), **kw)["actions"]]


for said, want in (("Start a 5 minute timer", ["--timer", "5m"]), ("Set a timer for 90 seconds", ["--timer", "1m30s"]),
                   ("Timer 1 hour 20 minutes", ["--timer", "1h20m"]), ("Set a timer for half an hour", ["--timer", "30m"]),
                   ("Start a 10 minute timer called tea", ["--timer", "10m", "--label", "tea"]),
                   ("Start a tea timer for 5 minutes", ["--timer", "5m", "--label", "tea"]),
                   ("Remind me in 10 minutes to call mom", ["--timer", "10m", "--label", "call mom"]),
                   ("Remind me to stretch in 1 hour", ["--timer", "1h", "--label", "stretch"]),
                   ("Cancel the timer", ["--cancel"]), ("Cancel the tea timer", ["--cancel", "tea"]),
                   ("Cancel all timers", ["--cancel", "all"]), ("Cancel the timers", ["--cancel", "all"]),
                   ("Pause the tea timer", ["--pause", "tea"]), ("Resume the timer", ["--resume"]),
                   ("Add a minute to tea", ["--plus", "tea", "60"]),
                   ("Start the stopwatch", ["--stopwatch", "start"]), ("Lap", ["--stopwatch", "lap"]),
                   ("Stop the stopwatch", ["--stopwatch", "stop"]), ("Reset the stopwatch", ["--stopwatch", "reset"]),
                   ("Start focus", ["--focus", "start"]), ("Start a pomodoro", ["--focus", "start"]),
                   ("Stop focus", ["--focus", "stop"]), ("Pause focus", ["--focus", "pause"]),
                   ("Skip the break", ["--focus", "skip"]),
                   ("Wake me at 7:30", ["--alarm", "07:30"]), ("Wake me up at 6 am", ["--alarm", "06:00"]),
                   ("Set an alarm for 7:30 on weekdays", ["--alarm", "07:30", "--days", "weekdays"]),
                   ("Alarm at half past 7", ["--alarm", "07:30"]), ("Set an alarm for 10 pm", ["--alarm", "22:00"])):
    t.eq(args(said), [want], "clock: %r" % said)
t.eq(P("Remind me in 10 minutes to call mom")["actions"][0]["fallback"],
     {"do": "timer", "seconds": 600, "text": "call mom", "human": "10 minutes"}, "a reminder's fallback")
t.ok(not P("Set a timer for 30 hours")["ok"], "a timer over 24 h is refused")
t.eq([(a["do"], a.get("label")) for a in P("How much time is left on the tea timer")["actions"]], [("clock_left", "tea")],
     "how long is left (one timer)")
t.eq(args("5 minutes", context="clock"), [["--timer", "5m"]], "the Clock's mic: a bare length is a timer")
t.ok(not P("5 minutes")["ok"], "... elsewhere it is not")
t.eq(args("Pause", context="clock"), [["--pause"]], "the Clock's mic: pause = the timer")
t.eq(P("Pause")["actions"][0]["do"], "media", "... elsewhere pause = the media player")
t.eq(P("Open clock")["actions"][0]["do"], "launch", "open clock still opens it")
t.eq(P("Switch the keyboard to Ukrainian")["actions"][0]["to"], "ukrainian", "layout by name")
t.eq(P("Type: Hello, World!")["actions"], [{"do": "type", "text": "Hello, World!"}], "type keeps the words as said ('!' too)")
t.eq(P("Type hello world.")["actions"][0]["text"], "hello world", "... but not Whisper's closing period")
t.ok(P("Type remove the file")["ok"], "typed words are text, never a refused command")
t.eq([(a.get("page"), a.get("name")) for a in P("Open display settings")["actions"]], [("display", "Display")],
     "a Settings page by its title")
t.eq(P("Open the notifications page")["actions"][0]["page"], "notifications", "... or its alias")
t.eq(P("Open calculator settings")["actions"][0]["do"], "launch", "no such page: the app as before")
# step 3: every example of the cheat sheet is understood; help / history open the panel
for group, examples in parse.HELP:
    for ex in examples:
        for alt in ex.split(" / "):
            if "<" not in alt:
                t.ok(P(alt)["ok"], "cheat sheet (%s): %r is understood" % (group, alt), P(alt))
for said, tab in (("What can I say?", "commands"), ("Help", "commands"), ("Show commands", "commands"),
                  ("Show voice history", "history"), ("What did I say", "history"), ("Last commands", "history")):
    t.eq([(a["do"], a.get("tab")) for a in P(said)["actions"]], [("help", tab)], "%r -> the panel (%s)" % (said, tab))
# step 2: corrections are shown; near commands are only OFFERED (never run without the second press)
t.eq(P("Volume Lover.").get("fixed"), "volume lower", "the corrected words are in the plan")
t.ok("fixed" not in P("Volume down"), "nothing to correct: no fixed key")
t.ok("lost" not in catalog.norm(P("Lost my keys")["heard"]) or not P("Lost my keys")["ok"],
     "lost -> close only when the rest is an app")
t.eq(P("Lost my keys").get("fixed"), None, "... 'lost my keys' is left as it was")
for heard, offer in (("lose chrome", "close google chrome"), ("next trek", "next track"), ("vol up", "volume up"),
                     ("take a screen", "take a screenshot"), ("open steem", "open steam"),
                     ("Open System Services.", "open services")):
    p = P(heard)
    t.ok(not p["ok"] and p["actions"] == [] and p.get("suggest") == offer and "Press Menu" in p["say"],
         "%r: offers %r, runs nothing" % (heard, offer), p)
for heard in ("Island.", "foo bar baz", "Session Time."):
    t.ok(not P(heard)["ok"] and "suggest" not in P(heard), "%r: nothing near, no offer" % heard, P(heard))
t.ok(parse.plan("lose chrome", cat, offer=False).get("suggest") is None, "offer=False: no offer (the confirm path)")
ids_now = {a.id for a in cat.apps}
t.ok("xkill" not in ids_now and "format-disk" not in ids_now, "kill / format entries stay out of the catalog")
t.ok("nfua-msinfo" in ids_now, "... but System Information (format inside a word) is in")
t.eq([a.get("value") for a in P("Volume of chrome 30")["actions"]], [30], "app volume value 30")
t.eq(P("Mute chrome")["actions"][0]["op"], "mute", "mute chrome = mute that app only")

refused = ["Shut down the computer.", "Shutdown", "Restart.", "Reboot the PC", "Log off", "Sign out",
           "Go to sleep", "Hibernate", "Delete my files", "Uninstall Steam", "Format the drive", "Close everything",
           "Close all windows", "Empty the recycle bin", "Open shut down pc", "Install something"]
for text in refused:
    p = P(text)
    t.ok(not p["ok"] and not p["actions"], "refused: %s" % text, detail=p["say"])
t.ok(not P("Open frobnicator 9000")["ok"], "an unknown app is not guessed")
t.ok(not P("Thank you.")["ok"], "Whisper's 'Thank you.' is not a command")
t.ok(not P("")["ok"], "nothing heard")
t.ok("frobnicator" in P("Close frobnicator")["say"], "the message names what was not found")

# several sentences / repeats: never glued into one app name (live bug 2026-11-20: "Run Overwatch. Run Overwatch.")
t.eq(acts("Run Dota. Run Dota."), [("launch", "Dota 2")], "a repeated sentence runs once")
t.eq(acts("Run dota run dota"), [("launch", "Dota 2")], "a repeat without punctuation runs once")
t.eq(acts("run Dota 2, run dota 2!"), [("launch", "Dota 2")], "a repeat with a comma runs once")
t.eq(acts("Open Chrome. Open Paint."), [("launch", "google-chrome"), ("launch", "nfua-paint")],
     "two sentences = two commands, in order (like 'open X and Y')")
t.eq(acts("Open Chrome.\nOpen Chrome!"), [("launch", "google-chrome")], "repeat on a new line runs once")
t.eq(acts("Run Dota. Thank you."), [("launch", "Dota 2")], "Whisper's closing 'Thank you.' drops out")
t.eq(P("Run Dota. Thank you.")["say"], "Opening Dota 2", "... and is not named")
p = P("Open Chrome. Shut down the computer.")
t.eq([a["do"] for a in p["actions"]], ["launch"], "a refused sentence never runs next to a good one")
t.ok("skipped" in p["say"], "... and the answer names it", detail=p["say"])
t.ok(not P("Shut down. Shut down.")["ok"], "a repeated power command is still refused")
t.ok(not P("Open frobnicator. Open frobnicator.")["ok"], "a repeated unknown app is still not found")
t.eq(P("Never mind. Open Chrome.")["actions"], [], "a cancel sentence cancels the rest")
t.eq(P("Type hello. How are you?")["actions"][0]["text"], "hello. How are you?", "type keeps every sentence")
t.eq(acts("Open Chrome."), [("launch", "google-chrome")], "one sentence as before")
t.ok("said" not in P("Open Chrome."), "one plain sentence: no 'said' note")
t.ok("polymarket" not in parse.SITES, "polymarket removed from SITES")
t.ok(not P("Open Polymarket")["ok"], "Open Polymarket is not recognized as a known site")

sys.exit(t.finish())
