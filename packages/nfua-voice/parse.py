"""Spoken text -> a plan: a list of safe actions plus what to show the user.

    p = plan("Open Dota.", catalog)
    p == {"ok": True, "heard": "open dota", "say": "Opening Dota 2",
          "actions": [{"do": "launch", "app": "Dota 2", "name": "Dota 2"}]}

Only the verbs below exist. Nothing spoken ever becomes a shell command: apps come from the
catalog (desktop files, Steam games, aliases), sites and search engines from fixed tables,
folders from the user folders. Power, delete and similar requests are refused on purpose.

Standard library only.
"""

import datetime
import os
import re
import urllib.parse

import uk
from catalog import HOME, norm

FILLER_START = ["hey computer", "ok computer", "okay computer", "hey pc", "hey windows", "computer",
                "hey", "ok", "okay", "please", "can you", "could you", "would you", "will you",
                "i want to", "i wanna", "i would like to", "id like to", "lets", "let us",
                "go ahead and", "just", "now", "and", "um", "uh", "so"]
FILLER_END = ["please", "for me", "now", "thanks", "thank you", "right now", "quickly"]
ARTICLES = ["the", "my", "a", "an", "up", "me", "some"]
SUFFIXES = ["app", "application", "program", "game", "window", "windows", "client", "browser window"]

OPEN = r"open|launch|start|run|play|load|fire up|execute|bring up|boot up|boot|turn on"
CLOSE = r"close|quit|exit|kill|terminate|end|shut|shut down|stop|turn off|get rid of"
FOCUS = r"switch to|go to|go back to|show me|show|focus|focus on|activate|bring|jump to|take me to"
SEARCH = r"search for|search|look up|lookup|look for|find|google|youtube"

# Spoken site names -> URL.
SITES = {
    "youtube": "https://www.youtube.com/", "gmail": "https://mail.google.com/",
    "google": "https://www.google.com/", "github": "https://github.com/",
    "reddit": "https://www.reddit.com/", "twitch": "https://www.twitch.tv/",
    "wikipedia": "https://en.wikipedia.org/", "netflix": "https://www.netflix.com/",
    "chat gpt": "https://chatgpt.com/", "chatgpt": "https://chatgpt.com/",
    "facebook": "https://www.facebook.com/", "instagram": "https://www.instagram.com/",
    "twitter": "https://x.com/", "x": "https://x.com/", "amazon": "https://www.amazon.com/",
    "google maps": "https://www.google.com/maps", "maps": "https://www.google.com/maps",
    "google translate": "https://translate.google.com/", "translate": "https://translate.google.com/",
    "translator": "https://translate.google.com/",
    "google drive": "https://drive.google.com/", "drive": "https://drive.google.com/",
    "google calendar": "https://calendar.google.com/", "calendar": "https://calendar.google.com/",
    "discord": "https://discord.com/app", "spotify": "https://open.spotify.com/",
    "telegram": "https://web.telegram.org/", "whatsapp": "https://web.whatsapp.com/",
    "steam store": "https://store.steampowered.com/", "weather": "https://www.google.com/search?q=weather",
    "news": "https://news.google.com/", "google news": "https://news.google.com/",
    "speed test": "https://www.speedtest.net/", "speedtest": "https://www.speedtest.net/",
}

# Search engines: spoken name -> URL prefix the quoted query is appended to.
ENGINES = {
    "google": "https://www.google.com/search?q=",
    "youtube": "https://www.youtube.com/results?search_query=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
    "wiki": "https://en.wikipedia.org/w/index.php?search=",
    "amazon": "https://www.amazon.com/s?k=",
    "github": "https://github.com/search?q=",
    "reddit": "https://www.reddit.com/search/?q=",
    "twitch": "https://www.twitch.tv/search?term=",
    "google maps": "https://www.google.com/maps/search/", "maps": "https://www.google.com/maps/search/",
    "google images": "https://www.google.com/search?tbm=isch&q=", "images": "https://www.google.com/search?tbm=isch&q=",
    "steam": "https://store.steampowered.com/search/?term=",
    "translate": "https://translate.google.com/?sl=auto&tl=en&text=",
    "google translate": "https://translate.google.com/?sl=auto&tl=en&text=",
    "duckduckgo": "https://duckduckgo.com/?q=", "bing": "https://www.bing.com/search?q=",
}
FILE_SEARCH = {"files", "my files", "file", "computer", "my computer", "pc", "my pc", "this pc", "disk", "drive",
               "documents", "folders"}

# Words Whisper hears instead of a command word (taken from real failed commands). Whole words,
# replaced before the rules; only words that never mean anything else in a command.
WORD_FIXES = {"lover": "lower", "lovers": "lower", "rightness": "brightness", "frightness": "brightness",
              "brightnes": "brightness", "mouth": "mouse", "unmet": "unmute", "unmut": "unmute",
              "loader": "louder", "lauder": "louder", "silenter": "quieter"}
# A first word heard instead of a verb: replaced only when the rest names an installed app.
VERB_FIXES = {"lost": "close", "clothes": "close", "closed": "close", "clause": "close", "claws": "close",
              "cloths": "close", "opened": "open", "opens": "open", "upon": "open", "quick": "quit"}
# Fixed commands a misheard sentence may be close to (suggested, never run without the second press).
PHRASES = ["volume up", "volume down", "louder", "quieter", "mute", "unmute", "brightness max", "dim the screen",
           "next track", "previous track", "pause", "play", "close this window", "minimize", "maximize",
           "restore the window", "show desktop", "lock the screen", "take a screenshot", "what time is it",
           "whats the date", "turn on game mode", "turn off game mode", "cancel"]
SUGGEST_VERBS = ("open", "close", "quit", "minimize", "switch to")

# The cheat sheet ("what can I say"): groups of examples; "a / b" are two ways to say it, <...> a
# placeholder. tests/test_parse.py checks that every example is understood.
HELP = [
    ("Apps", ["open chrome", "open chrome and paint", "close chrome", "switch to steam", "minimize chrome",
              "play <a game>"]),
    ("Open windows and desktops", ["close this window", "minimize", "maximize", "restore the window", "show desktop",
                                   "snap left / snap right", "switch to desktop 2", "next desktop", "new desktop",
                                   "move this window to desktop 2", "task view"]),
    ("Sound", ["louder / quieter", "volume up by 20", "set sound 60", "mute / unmute", "volume of chrome 30",
               "mute chrome"]),
    ("Screen", ["brightness 50", "dim the screen", "brightness max", "take a screenshot", "lock the computer"]),
    ("Media", ["play / pause", "next track", "previous track"]),
    ("Web and files", ["open youtube", "search youtube for funny cats", "google best pizza",
                       "find files called invoice", "open downloads"]),
    ("Typing and settings", ["type hello world", "switch layout", "switch the keyboard to Ukrainian",
                             "open display settings", "settings for default apps"]),
    ("Clock", ["start a 5 minute timer", "start a 10 minute timer called tea", "remind me in 10 minutes to call mom",
               "how long is left", "cancel the timer", "start the stopwatch / lap", "start focus",
               "wake me at 7:30"]),
    ("Other", ["what time is it", "what's the date", "do not disturb for 30 minutes", "turn off do not disturb",
               "turn on game mode", "what can I say", "show voice history", "cancel"]),
]

POWER = re.compile(r"^(?:(?:shut|power) (?:it )?(?:down|off)|turn (?:it )?off|shutdown|reboot|restart|log ?off|log ?out|logoff|"
                   r"sign ?out|sleep|suspend|hibernate|go to sleep)"
                   r"(?: (?:the |my |this )?(?:computer|pc|system|machine|windows|session|device))?$")
DANGER = re.compile(r"\b(?:delete|remove|uninstall|format|erase|wipe|destroy|rm|empty (?:the )?(?:trash|recycle bin)|"
                    r"kill all|close all|close everything|sudo|install)\b")


def _user_dir(key, default):
    try:
        with open(os.path.join(HOME, ".config", "user-dirs.dirs"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("XDG_%s_DIR=" % key):
                    return line.split("=", 1)[1].strip().strip('"').replace("$HOME", HOME)
    except OSError:
        pass
    return os.path.join(HOME, default)


_SNIP_DIR = []


def screenshots_dir():
    """Where Snip saves (its own setting: `snip --get save_dir`), else ~/Pictures/Screenshots;
    $NFUA_VOICE_SCREENSHOTS for tests. Read once per process."""
    if not _SNIP_DIR:
        found = os.environ.get("NFUA_VOICE_SCREENSHOTS")
        if not found:
            try:
                import json
                import subprocess
                from catalog import shell_apps
                cmd = shell_apps.command("snip")
                if cmd:
                    r = subprocess.run([cmd, "--get", "save_dir"], capture_output=True, text=True, timeout=3)
                    found = json.loads(r.stdout) if r.returncode == 0 else None
            except (OSError, ValueError, subprocess.TimeoutExpired):
                found = None
        _SNIP_DIR.append(os.path.expanduser(found) if isinstance(found, str) and found else
                         os.path.join(_user_dir("PICTURES", "Pictures"), "Screenshots"))
    return _SNIP_DIR[0]


def folders():
    """Spoken folder names -> paths (only the ones that exist are offered)."""
    out = {
        "home": HOME, "home folder": HOME, "my home": HOME,
        "desktop": _user_dir("DESKTOP", "Desktop"), "downloads": _user_dir("DOWNLOAD", "Downloads"),
        "download": _user_dir("DOWNLOAD", "Downloads"), "documents": _user_dir("DOCUMENTS", "Documents"),
        "pictures": _user_dir("PICTURES", "Pictures"), "images": _user_dir("PICTURES", "Pictures"),
        "music": _user_dir("MUSIC", "Music"), "videos": _user_dir("VIDEOS", "Videos"),
        "screenshots": screenshots_dir(), "games": os.path.join(HOME, "Games"),
    }
    out = {k: v for k, v in out.items() if os.path.isdir(v)}
    out["recycle bin"] = out["trash"] = "trash:///"
    return out


# ------------------------------------------------------------------------------ cleaning --

def clean(text):
    """Whisper's sentence -> plain lower-case words (domains kept as `name dot com` words)."""
    t = (text or "").strip().lower()
    t = re.sub(r"\b([a-z0-9-]+)\.(com|org|net|io|ai|tv|gov|edu|co|uk|ua|de|me|app|dev|gg)\b", r"\1 dot \2", t)
    t = norm(t)
    changed = True
    while changed and t:
        changed = False
        for f in FILLER_START:
            if t == f:
                return ""
            if t.startswith(f + " "):
                t, changed = t[len(f) + 1:], True
        for f in FILLER_END:
            if t.endswith(" " + f):
                t, changed = t[:-len(f) - 1], True
    return t.strip()


def strip_target(t):
    words = t.split()
    while words and words[0] in ARTICLES:
        words = words[1:]
    t = " ".join(words)
    for s in SUFFIXES:
        if t.endswith(" " + s):
            t = t[:-len(s) - 1]
            break
    return t.strip()


def split_targets(t):
    parts = [strip_target(p) for p in re.split(r" and | then |, | plus ", t) if p.strip()]
    return [p for p in parts if p]


TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
        "eighty": 80, "ninety": 90}
TEENS = {"thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
         "nineteen": 19}


# one spoken number 0..100 as the parser sees it after norm(): "60", "sixty", "sixty 5", "a hundred"
NUM = (r"(?:\d{1,3}|(?:twenty|thirty|forty|fourty|fifty|sixty|seventy|eighty|ninety)(?: \d)?|"
       r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|(?:a |1 )?hundred)")


def _number(t):
    """The first number in the words, 0..100: "60", "sixty", "sixty 5", "a hundred", "1 hundred"."""
    words = t.split()
    for i, w in enumerate(words):
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if w == "hundred" or (w in ("a", "1", "one") and nxt == "hundred"):
            return 100
        if w.isdigit() and len(w) <= 3:
            return max(0, min(100, int(w)))
        if w in TEENS:
            return TEENS[w]
        if w in TENS:
            return TENS[w] + (int(nxt) if nxt.isdigit() and len(nxt) == 1 else 0)
    return None


# --------------------------------------------------------------------------- the planner --

def _say_join(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _unique(acts):
    """The actions without repeats (two spoken names of one app start it once)."""
    out, seen = [], set()
    for a in acts:
        key = (a["do"], a.get("app") or a.get("url") or a.get("path"))
        if key not in seen:
            seen.add(key)
            out.append(a)
    return out


SOUND_WORDS = {"sound", "volume", "audio", "it", "music", "speaker", "speakers", "everything", "all", "this",
               "the sound", "the volume", "set", "set the", "turn", "turn the", "make", "make it"}


def _app_for_volume(target, cat):
    """The app a per-app volume phrase names ("chrome" in "volume of chrome 30"), None for the
    speakers' own words."""
    target = strip_target(target)
    if not target or target in SOUND_WORDS or _number(target) is not None:
        return None
    app, _score = cat.find(target, minimum=86)
    return app


def _plan_app_volume(t, cat):
    """Volume of ONE app's sound streams: set / mute / unmute / up / down."""
    pats = [
        (r"(?:(?:set|turn|put) )?(?:the )?(?:volume|sound|audio) (?:of|for|in|on) (.+?) (?:to |at )?(%s)(?: percent)?" % NUM, "set"),
        (r"(?:(?:set|turn|put) )?(?:the )?(.+?) (?:volume|sound|audio) (?:to |at )?(%s)(?: percent)?" % NUM, "set"),
        (r"(?:mute|silence) (.+)", "mute"),
        (r"un ?mute (.+)", "unmute"),
        (r"(?:make |turn )?(.+?) (?:louder|higher)", "up"),
        (r"(?:make |turn )?(.+?) (?:quieter|softer|lower)", "down"),
        (r"turn (.+?) up", "up"),
        (r"turn (.+?) down", "down"),
    ]
    for pat, op in pats:
        m = re.fullmatch(pat, t)
        if not m:
            continue
        app = _app_for_volume(m.group(1), cat)
        if app is None:
            continue
        act = {"do": "app_volume", "op": op, "app": app.id, "name": app.label}
        if op == "set":
            act["value"] = _number(m.group(2))
            return act, "%s volume %d%%" % (app.label, act["value"])
        if op in ("up", "down"):
            act["by"] = 10
            return act, "%s volume %s 10%%" % (app.label, op)
        return act, ("Muted %s" if op == "mute" else "Sound on for %s") % app.label
    return None


def _resolve_open(target, cat):
    """One 'open X' target -> an action, or None."""
    m = re.fullmatch(r"([a-z0-9 -]+?) dot (com|org|net|io|ai|tv|gov|edu|co|uk|ua|de|me|app|dev|gg)", target)
    if m:
        host = m.group(1).replace(" ", "") + "." + m.group(2)
        return {"do": "url", "url": "https://" + host + "/", "name": host}
    alias = cat.target(target)
    if alias:
        kind, value = alias.split(":", 1)
        if kind == "url":
            return {"do": "url", "url": value, "name": target.title()}
        return {"do": "folder", "path": os.path.expanduser(value), "name": target.title()}
    fold = folders()
    ft = re.sub(r"^(?:folder |directory )|(?: folder| directory)$", "", target)
    alias = cat.target(ft) if ft != target else None          # "open the work folder" -> alias "work"
    if alias and alias.startswith("folder:"):
        return {"do": "folder", "path": os.path.expanduser(alias.split(":", 1)[1]), "name": ft.title()}
    if ft in fold:
        return {"do": "folder", "path": fold[ft], "name": ft.title() if ft != "trash" else "Recycle Bin"}
    app, score = cat.find(target)
    m = re.fullmatch(r"(?:the )?(.+?) (?:settings|options|preferences|page)|settings (?:for |of )?(?:the )?(.+)", target)
    if m and score < 100 and hasattr(cat, "settings_page"):   # an exact app name / alias still wins
        page = cat.settings_page(m.group(1) or m.group(2))
        if page:                                               # "display settings" -> Settings' Display page
            return {"do": "settings", "page": page["name"], "name": page.get("title") or page["name"]}
    if app is not None and score >= 95:
        return {"do": "launch", "app": app.id, "name": app.label}
    site = target[:-8] if target.endswith(" website") else target[:-5] if target.endswith(" site") else target
    if site in SITES:
        return {"do": "url", "url": SITES[site], "name": site.title()}
    if app is not None:
        return {"do": "launch", "app": app.id, "name": app.label}
    m = re.fullmatch(r"(.+?) (?:settings|options|preferences|panel)", target)   # "mouse settings" -> Mouse
    if m:
        return _resolve_open(m.group(1), cat)
    return None


def _search(query, engine):
    query = query.strip()
    if not query:
        return None
    if engine in FILE_SEARCH:
        return {"do": "file_search", "query": query, "name": "files"}
    return {"do": "url", "url": ENGINES.get(engine, ENGINES["google"]) + urllib.parse.quote_plus(query),
            "name": engine or "google", "query": query}


def _plan_search(t):
    eng = "|".join(sorted((re.escape(e) for e in list(ENGINES) + list(FILE_SEARCH)), key=len, reverse=True))
    # search youtube for cats / search my files for invoice / find files called invoice
    m = re.fullmatch(r"(?:%s) (?:on |in |the )?(%s) (?:for |called |named |about )?(.+)" % (SEARCH, eng), t)
    if m and m.group(1) and m.group(2):
        return _search(m.group(2), m.group(1))
    # search for cats on youtube
    m = re.fullmatch(r"(?:%s) (.+?) (?:on|in|using|with) (?:the )?(%s)" % (SEARCH, eng), t)
    if m:
        return _search(m.group(1), m.group(2))
    # play cats on youtube
    m = re.fullmatch(r"(?:play|watch) (.+?) on youtube", t)
    if m:
        return _search(m.group(1), "youtube")
    # youtube cats / google cats / search cats / what is the weather
    m = re.fullmatch(r"(google|youtube|wikipedia|amazon) (.+)", t)
    if m:
        return _search(m.group(2), m.group(1))
    m = re.fullmatch(r"(?:search for|search|look up|lookup|look for) (.+)", t)
    if m:
        return _search(m.group(1), "google")
    m = re.fullmatch(r"(?:what|whats|who|whos|how|when|where|why|which|is there|define|meaning of) .+", t)
    if m:
        return _search(t, "google")
    return None


def correct(t, cat):
    """T with misheard command words put right (WORD_FIXES; a VERB_FIXES first word only when the
    rest names an installed app)."""
    words = [WORD_FIXES.get(w, w) for w in t.split()]
    if len(words) > 1 and words[0] in VERB_FIXES:
        app, _score = cat.find(strip_target(" ".join(words[1:])), minimum=90)
        if app is not None:
            words[0] = VERB_FIXES[words[0]]
    return " ".join(words)


def suggest(t, cat):
    """A command close to T that the rules understand, or None: a verb-like first word + an app
    name, else the nearest fixed command, else "open" + a name that is nearly an app's."""
    import difflib

    def ratio(a, b):
        return difflib.SequenceMatcher(None, a, b).ratio()

    words = t.split()
    if len(words) >= 2:
        verb = max(SUGGEST_VERBS, key=lambda v: ratio(words[0], v.split()[0]))
        rest = strip_target(" ".join(words[1:])).split()
        app = None
        if rest and ratio(words[0], verb.split()[0]) >= 0.5:
            app, _score = cat.find(" ".join(rest), minimum=66)          # "open steem" -> Steam
            if app is None:                                              # "system services" -> Services
                best = (0, 0, None)
                for size in range(len(rest) - 1, 0, -1):
                    for i in range(len(rest) - size + 1):
                        a, sc = cat.find(" ".join(rest[i:i + size]), minimum=90)
                        if a is not None and (sc, i) > best[:2]:         # best score, then the later words
                            best = (sc, i, a)
                app = best[2]
        if app is not None:
            return "%s %s" % (verb, norm(app.label))
    best = max(PHRASES, key=lambda p: ratio(t, p))
    if ratio(t, best) >= 0.72:
        return best
    app, _score = cat.find(strip_target(t), minimum=66)
    if app is not None:
        return "open " + norm(app.label)
    return None


# ------------------------------------------------------------------- the Clock app (nfua-clock) --

DUR_PART = r"(?:%s|an?|half an?) (?:hours?|hrs?|minutes?|mins?|seconds?|secs?)" % NUM
DUR = r"%s(?:(?: and)? %s)*" % (DUR_PART, DUR_PART)
DAYS = {"weekdays": "weekdays", "weekends": "weekends", "every day": "daily", "daily": "daily",
        "monday": "mon", "tuesday": "tue", "wednesday": "wed", "thursday": "thu", "friday": "fri",
        "saturday": "sat", "sunday": "sun"}


def duration(text):
    """Seconds of "1 hour 20 minutes", "90 seconds", "an hour", "half an hour" (None when none)."""
    total, found = 0, False
    for n_word, unit in re.findall(r"(%s|half an?|an?) (hours?|hrs?|minutes?|mins?|seconds?|secs?)" % NUM, text):
        n = 0.5 if n_word.startswith("half") else 1 if n_word in ("a", "an") else _number(n_word)
        if n is None:
            continue
        total += n * (3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1)
        found = True
    return int(total) if found else None


def clock_length(secs):
    """nfua-clock's length form: 5m, 90s, 1h20m."""
    h, rest = divmod(int(secs), 3600)
    m, sec = divmod(rest, 60)
    out = ("%dh" % h if h else "") + ("%dm" % m if m else "") + ("%ds" % sec if sec else "")
    return out or "0s"


def human_length(secs):
    h, rest = divmod(int(secs), 3600)
    m, sec = divmod(rest, 60)
    parts = [(h, "hour"), (m, "minute"), (sec, "second")]
    return " ".join("%d %s%s" % (n, w, "" if n == 1 else "s") for n, w in parts if n) or "0 seconds"


def _clock_time(text):
    """"7 30", "7", "19 30", "7 30 am", "7 oclock", "half past 7" -> "HH:MM" (None when not a time)."""
    m = re.fullmatch(r"half past (\d{1,2})(?: (am|pm))?", text)
    if m:
        h, mi, ap = int(m.group(1)), 30, m.group(2)
    else:
        m = re.fullmatch(r"(\d{1,2})(?: (\d{2}))?(?: (am|pm|a m|p m|oclock|o clock))?", text)
        if not m:
            return None
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(" ", "")
    if ap in ("pm",) and h < 12:
        h += 12
    if ap in ("am",) and h == 12:
        h = 0
    if not (0 <= h < 24 and 0 <= mi < 60):
        return None
    return "%02d:%02d" % (h, mi)


def _label(text):
    text = (text or "").strip()
    return re.sub(r"^(?:the|my|a|an) ", "", text).strip() or None


def plan_clock(t, context=None):
    """(actions, say) for a timer / stopwatch / focus / alarm phrase, ("", why) for a refused one,
    None when T is not about the clock. Every action goes to nfua-clock ("clock" with its argv);
    timers carry a fallback (a notification timer of this app) for a PC without the Clock."""
    def timer(secs, label=None, what=None):
        if not 1 <= secs <= 24 * 3600:
            return "", "A timer can be 1 second to 24 hours"
        args = ["--timer", clock_length(secs)] + (["--label", label] if label else [])
        human = human_length(secs)
        act = {"do": "clock", "args": args, "what": "timer",
               "fallback": {"do": "timer", "seconds": secs, "text": what or label or "", "human": human}}
        if what:
            return [act], "Reminder in %s" % human
        return [act], ("%s timer: %s" % (label.capitalize(), human)) if label else "Timer for %s" % human

    # reminders = a labelled timer
    m = (re.fullmatch(r"remind me in (%s)(?: to)? (.+)" % DUR, t) or re.fullmatch(r"remind me in (%s)" % DUR, t))
    if m:
        what = m.group(2) if m.lastindex and m.lastindex >= 2 else ""
        return timer(duration(m.group(1)), label=what or "Reminder", what=what or "Reminder")
    m = re.fullmatch(r"remind me to (.+?) in (%s)" % DUR, t)
    if m:
        return timer(duration(m.group(2)), label=m.group(1), what=m.group(1))
    # timers
    m = (re.fullmatch(r"(?:(?:start|set|make|create|put on) )?(?:a |an |the )?(%s) timer(?: (?:called|named|for) (.+))?" % DUR, t)
         or re.fullmatch(r"(?:(?:start|set|make|create) )?(?:a |an |the )?timer (?:for |of )?(%s)(?: (?:called|named) (.+))?" % DUR, t))
    if m:
        return timer(duration(m.group(1)), _label(m.group(2)))
    m = re.fullmatch(r"(?:(?:start|set|make) )?(?:a |an |the )?(.+?) timer (?:for |of )(%s)" % DUR, t)
    if m and m.group(1) not in ("a", "an", "the"):
        return timer(duration(m.group(2)), _label(m.group(1)))
    if context == "clock" and re.fullmatch(DUR, t):                   # the Clock's mic: "5 minutes"
        return timer(duration(t))
    # cancel / pause / resume / add time
    m = re.fullmatch(r"(?:cancel|stop|end) (?:all (?:the )?|the |my )?(?:(.+?) )?(timers?|reminders?)", t)
    if m:
        lab = _label(m.group(1))
        allof = m.group(2).endswith("s") or (t.startswith(("cancel all", "stop all", "end all")))
        args = ["--cancel", "all"] if allof and not lab else ["--cancel"] + ([lab] if lab else [])
        return ([{"do": "clock", "args": args, "what": "cancel", "fallback": {"do": "timer_cancel"}}],
                "Timers cancelled" if allof and not lab else ("%s timer cancelled" % lab.capitalize() if lab else "Timer cancelled"))
    m = re.fullmatch(r"(pause|resume|continue|unpause) (?:the |my )?(?:(.+?) )?timer", t)
    if context == "clock" and not m:
        m2 = re.fullmatch(r"(pause|resume|continue|unpause)", t)
        m = m2
    if m:
        op = "--pause" if m.group(1) == "pause" else "--resume"
        lab = _label(m.group(2)) if m.lastindex and m.lastindex >= 2 else None
        return ([{"do": "clock", "args": [op] + ([lab] if lab else []), "what": "timer", "need_label": lab is None}],
                ("Paused" if op == "--pause" else "Resumed") + (" %s" % lab if lab else " the timer"))
    m = re.fullmatch(r"add (%s) to (?:the |my )?(.+?)(?: timer)?" % DUR, t)
    if m:
        lab = _label(m.group(2)) if m.group(2) not in ("timer", "the timer") else None
        secs = duration(m.group(1))
        return ([{"do": "clock", "args": ["--plus"] + ([lab] if lab else []) + [str(secs)], "what": "timer",
                  "need_label": lab is None}], "Added %s" % human_length(secs))
    # stopwatch
    m = re.fullmatch(r"(start|stop|reset|pause|resume|restart) (?:the |my )?stop ?watch", t)
    if m:
        op = {"pause": "stop", "resume": "start", "restart": "reset"}.get(m.group(1), m.group(1))
        return [{"do": "clock", "args": ["--stopwatch", op], "what": "stopwatch"}], "Stopwatch: %s" % op
    if re.fullmatch(r"(?:take a |mark a |new |add a )?lap(?: time)?", t) or (context == "clock" and t == "reset"):
        op = "reset" if t == "reset" else "lap"
        return [{"do": "clock", "args": ["--stopwatch", op], "what": "stopwatch"}], "Stopwatch: %s" % op
    # focus rounds
    m = re.fullmatch(r"(start|begin|stop|end|pause|resume|continue) (?:a |the |my )?(?:focus(?: session| round| time)?|pomodoro)", t)
    if m:
        op = {"begin": "start", "end": "stop", "continue": "resume"}.get(m.group(1), m.group(1))
        return [{"do": "clock", "args": ["--focus", op], "what": "focus"}], "Focus: %s" % op
    if re.fullmatch(r"skip (?:the |this )?(?:break|focus(?: round)?|round)", t):
        return [{"do": "clock", "args": ["--focus", "skip"], "what": "focus"}], "Skipped"
    # alarms
    m = re.fullmatch(r"(?:wake me(?: up)?|set (?:an |the |my )?alarm(?: for)?|alarm(?: for)?)(?: at)? (.+?)"
                     r"(?: (?:on |every )?(weekdays|weekends|every day|daily|monday|tuesday|wednesday|thursday|friday|"
                     r"saturday|sunday))?(?: (?:called|named) (.+))?", t)
    if m:
        at = _clock_time(m.group(1))
        if at:
            args = ["--alarm", at]
            if m.group(2):
                args += ["--days", DAYS[m.group(2)]]
            if m.group(3):
                args += ["--label", m.group(3)]
            return [{"do": "clock", "args": args, "what": "alarm"}], "Alarm at %s%s" % (
                at, " (%s)" % m.group(2) if m.group(2) else "")
    # how long is left
    m = re.fullmatch(r"how (?:long|much time)(?: is)? left(?: on (?:the |my )?(.+?)(?: timer)?)?|time left|"
                     r"how long until (?:the |my )?(.+?)(?: timer)?(?: is)? (?:done|over|up)", t)
    if m:
        return [{"do": "clock_left", "label": _label(m.group(1) or m.group(2))}], "Time left"
    return None


# ------------------------------------------------------------- several sentences, repeats --

CLOSERS = {"thank you", "thanks", "thank you very much", "please", "ok", "okay", "bye", "you"}
TYPE_START = re.compile(r"(?:(?:hey |ok |okay )?computer )?(?:please )?(?:type|write)\b")


def _keys(words):
    """Compare keys of the words: lower case, punctuation out (any alphabet)."""
    return [re.sub(r"[^\w]+", "", w.lower()) for w in words]


def collapse_repeat(sentence):
    """The words once when the sentence is the same words said 2+ times ("run overwatch run
    overwatch", Whisper's habit of repeating a short clip); case and punctuation do not count."""
    words = [w for w in sentence.split() if re.sub(r"[^\w]+", "", w)]
    keys = _keys(words)
    n = len(keys)
    for size in range(1, n // 2 + 1):
        if n % size == 0 and keys == keys[:size] * (n // size):
            return " ".join(words[:size])
    return sentence.strip()


def sentences(text):
    """Whisper's text -> the sentences (. ! ? and new lines end one), each without an inner
    repeat, exact repeats (case / punctuation aside) said once."""
    out, seen = [], set()
    for part in re.split(r"(?<=[.!?])\s+|\n+", (text or "").strip()):
        part = collapse_repeat(part)
        key = " ".join(_keys(part.split())).strip()
        if key and key not in seen:
            seen.add(key)
            out.append(part)
    return out


def plan(text, cat, now=None, offer=True, context=None):
    """The plan for what was said. Each sentence is planned on its own (never glued into one app
    name); repeats count once. Several commands run in the order said, like "open X and Y";
    sentences that are no command are named in the answer, and the rest still run. "type ..."
    keeps every sentence as its text."""
    parts = sentences(text)
    if not parts:
        return _plan_one(text, cat, now, offer, context)
    first = parts[0]
    first_t = clean(uk.translate_map(first)[0] if uk.has_cyrillic(first) else first)
    if TYPE_START.match(first_t):
        return _plan_one(text, cat, now, offer, context)
    if len(parts) == 1:
        p = _plan_one(parts[0], cat, now, offer, context)
        if parts[0] != (text or "").strip() and "said" not in p:
            p["said"] = (text or "").strip()
        return p
    plans = [_plan_one(x, cat, now, offer, context) for x in parts]
    plans = [p for p in plans if p.get("heard") and p["heard"] not in CLOSERS]    # "Thank you." drops out
    if not plans:
        return _plan_one(parts[0], cat, now, offer, context)
    for p in plans:
        if p.get("ok") and p.get("say") == "Cancelled":
            return dict(p, said=(text or "").strip())
    good = [p for p in plans if p.get("ok")]
    if len(plans) == 1 or not good:
        return dict(plans[0], said=(text or "").strip())
    bad = [p for p in plans if not p.get("ok")]
    say = ". ".join(p["say"] for p in good if p.get("say"))
    if bad:
        say += " (skipped: %s)" % "; ".join(p["heard"] for p in bad)
    out = {"ok": True, "heard": ". ".join(p["heard"] for p in plans), "said": (text or "").strip(),
           "actions": _unique([a for p in good for a in p["actions"]]), "say": say}
    if any(p.get("fixed") for p in plans):
        out["fixed"] = ". ".join(p.get("fixed") or p["heard"] for p in plans)
    return out


def _plan_one(text, cat, now=None, offer=True, context=None):
    """The plan for one spoken sentence (see the module text). When nothing fits and OFFER, a
    near command is offered: "suggest" (run by a second press of the key, never by itself).
    A Ukrainian sentence is first put into the English command words (uk.translate_map); search
    words, reminders and timer names keep the words as said."""
    said, back = text, {}
    if uk.has_cyrillic(text):
        text, back = uk.translate_map(text)
    t = clean(text)
    out = {"ok": False, "heard": t, "actions": [], "say": ""}
    if back or said != text:
        out["said"] = said
    fixed = correct(t, cat)
    if fixed != t:
        out["fixed"] = t = fixed

    def done(actions, say):
        for a in actions if back else []:                  # Ukrainian words of a query / reminder as said
            for key in ("query", "text"):
                if a.get(key):
                    old, a[key] = a[key], uk.restore(a[key], back)
                    if key == "query" and a.get("url") and old != a[key]:
                        a["url"] = a["url"].replace(urllib.parse.quote_plus(old), urllib.parse.quote_plus(a[key]))
                    say = say.replace(old, a[key])
            if a.get("args"):                              # a Clock timer's name
                a["args"] = [uk.restore(x, back) if not x.startswith("--") else x for x in a["args"]]
            if a.get("fallback", {}).get("text"):
                a["fallback"]["text"] = uk.restore(a["fallback"]["text"], back)
            if a.get("label"):
                a["label"] = uk.restore(a["label"], back)
        if back:
            say = " ".join(back.get(w, w) for w in say.split(" "))
        out.update(ok=True, actions=actions, say=say)
        return out

    def fail(say, near=False):
        out.update(ok=False, say=say)
        if near and offer:
            s = suggest(t, cat)
            if s and s != t and plan(s, cat, now, offer=False, context=context).get("ok"):
                out.update(suggest=s, say='Did you mean "%s"? Press Menu to run it' % s.capitalize())
        return out

    if not t:
        return fail("Didn't catch a command")
    if t in ("cancel", "never mind", "nevermind", "nothing", "forget it", "stop listening", "stop", "no"):
        return done([], "Cancelled")
    if POWER.fullmatch(t):
        return fail("Power commands are not available by voice")
    # "type <text>": the words go to the active window as text (Dictation pastes them), never run
    m = re.match(r"^\W*(?:(?:hey |ok |okay )?computer\W+)?(?:please\W+)?(?:type|write)\W+(.+?)\s*$", text or "",
                 re.I | re.S)
    if m and re.match(r"(?:type|write)\b", t):
        words = m.group(1).strip()
        if words.endswith(".") and not words.endswith(".."):
            words = words[:-1]                      # Whisper's sentence end; "!" and "?" are kept
        return done([{"do": "type", "text": words}], 'Typing "%s"' % (words if len(words) <= 40 else words[:39] + "…"))
    if DANGER.search(t):
        return fail("Not available by voice: " + t)

    # time and date
    now = now or datetime.datetime.now()
    if re.fullmatch(r"(?:what time is it|whats the time|what is the time|time|the time|tell me the time)", t):
        return done([], "It's " + now.strftime("%H:%M"))
    if re.fullmatch(r"(?:whats the date|what is the date|what day is it|whats today|date|todays date)", t):
        return done([], "Today is " + now.strftime("%A, %d %B %Y"))

    # screenshot, lock
    if re.fullmatch(r"(?:take |make |grab )?(?:a )?(?:screenshot|screen shot|screen capture|snip|snippet|print screen)"
                    r"(?: of .+)?", t):
        return done([{"do": "screenshot"}], "Taking a screenshot")
    if re.fullmatch(r"lock(?: the| my)?(?: screen| computer| pc| it| session| windows)?", t):
        return done([{"do": "lock"}], "Locking the screen")

    # this app's own window: the cheat sheet and the recent commands
    if re.fullmatch(r"(?:what can i say|what do i say|help|voice help|(?:show (?:me )?)?(?:the |voice )?commands|"
                    r"what are the commands|list (?:the )?commands)", t):
        return done([{"do": "help", "tab": "commands"}], "What you can say")
    if re.fullmatch(r"(?:show (?:me )?)?(?:the |my )?(?:voice |last |recent )?(?:history|commands history)|"
                    r"what did i say|(?:show (?:me )?)?(?:the |my )?(?:last|recent) commands", t):
        return done([{"do": "help", "tab": "history"}], "Recent commands")

    # the Clock: timers, reminders, stopwatch, focus rounds, alarms (context "clock" = its mic button)
    c = plan_clock(t, context)
    if c is not None:
        if c[0] == "":
            return fail(c[1])
        return done(c[0], c[1])

    # Game Mode on / off (opening its window stays "open game mode")
    m = re.fullmatch(r"(?:(?:turn|switch|put) (on|off) game ?mode|(?:turn|switch|put) game ?mode (on|off)|"
                     r"game ?mode (on|off)|(enable|disable|toggle|start|stop|end) game ?mode)", t)
    if m:
        word = next(g for g in m.groups() if g)
        op = {"on": "on", "enable": "on", "start": "on", "off": "off", "disable": "off", "stop": "off", "end": "off",
              "toggle": "toggle"}[word]
        return done([{"do": "gamemode", "op": op}],
                    {"on": "Game Mode on", "off": "Game Mode off", "toggle": "Game Mode switched"}[op])

    # virtual desktops by number ("switch to desktop 2" is never the desktop background settings)
    m = re.fullmatch(r"(?:(?:switch|go|jump|move) to |show (?:me )?)?(?:the )?(?:virtual )?(?:desktop|workspace)"
                     r"(?: number)? (%s)" % NUM, t)
    if m:
        n = _number(m.group(1))
        if n is not None and n >= 1:
            return done([{"do": "desktop", "op": "go", "n": n}], "Desktop %d" % n)

    # more virtual desktops (the shell's own desktop commands of nfua-alttab), Task View
    if re.fullmatch(r"(?:(?:switch|go|move) to )?(?:the )?next (?:virtual )?(?:desktop|workspace)|desktop right", t):
        return done([{"do": "desktop", "op": "next"}], "Next desktop")
    if re.fullmatch(r"(?:(?:switch|go|move) to )?(?:the )?(?:previous|last) (?:virtual )?(?:desktop|workspace)|desktop left", t):
        return done([{"do": "desktop", "op": "previous"}], "Previous desktop")
    if re.fullmatch(r"(?:add|create|make|open|new)(?: a)?(?: new)? (?:virtual )?(?:desktop|workspace)", t):
        return done([{"do": "desktop", "op": "new"}], "New desktop")
    m = re.fullmatch(r"(?:move|send|put) (?:this |the |that )?(?:window |app )?to (?:the )?(?:virtual )?(?:desktop|workspace)"
                     r"(?: number)? (%s)" % NUM, t)
    if m and (_number(m.group(1)) or 0) >= 1:
        n = _number(m.group(1))
        return done([{"do": "desktop", "op": "move", "n": n}], "Moving the window to desktop %d" % n)
    if re.fullmatch(r"(?:open |show (?:me )?)?(?:the )?task ?view|show (?:me )?(?:all )?(?:the )?(?:open )?windows", t):
        return done([{"do": "taskview"}], "Task View")

    # snap the active window to one half of the screen
    m = re.fullmatch(r"(?:snap|move|put|dock)(?: (?:this|the|that))?(?: window| app)?(?: to)?(?: the)? (left|right)"
                     r"(?: side| half)?", t)
    if m:
        return done([{"do": "window", "op": "snap", "side": m.group(1)}], "Snapping %s" % m.group(1))

    # do not disturb (the Notification Center's focus assist)
    m = re.fullmatch(r"(?:(?:turn on|enable|start|switch on) )?(?:do not disturb|focus assist|quiet mode)(?: on)?"
                     r"(?: for (%s|an?) (minutes?|hours?))?" % NUM, t)
    if m:
        mins = None
        if m.group(1):
            n = 1 if m.group(1) in ("a", "an") else _number(m.group(1))
            mins = n * (60 if m.group(2).startswith("hour") else 1)
        return done([{"do": "dnd", "op": "on", "minutes": mins}],
                    "Do not disturb" + (" for %d min" % mins if mins else ""))
    if re.fullmatch(r"(?:turn off|disable|stop|end|switch off) (?:do not disturb|focus assist|quiet mode)|"
                    r"(?:do not disturb|focus assist|quiet mode) off", t):
        return done([{"do": "dnd", "op": "off"}], "Do not disturb off")

    # keyboard layout
    m = re.fullmatch(r"(?:switch|change) (?:the )?(?:keyboard )?(?:layout|language)(?: to (.+))?|"
                     r"(?:switch|change) (?:the )?keyboard to (.+)", t)
    if m:
        to = (m.group(1) or m.group(2) or "").replace(" layout", "").strip() or None
        return done([{"do": "layout", "to": to}], "Keyboard: %s" % (to.title() if to else "next layout"))

    # media keys
    media = [
        (r"(?:play|resume|unpause|continue)(?: the)?(?: music| song| track| video| playback| media| it)?", "Play", "Playing"),
        (r"(?:pause|stop)(?: the)?(?: music| song| track| video| playback| media| it)?", "Pause", "Paused"),
        (r"(?:next|skip)(?: the)?(?: song| track| video| one)?|play (?:the )?next(?: song| track| video)?", "Next", "Next track"),
        (r"(?:previous|last|go back)(?: the)?(?: song| track| video| one)?|play (?:the )?previous(?: song| track)?",
         "Previous", "Previous track"),
    ]
    for pat, op, say in media:
        if re.fullmatch(pat, t):
            return done([{"do": "media", "op": op}], say)

    # brightness (before volume: "set brightness 100" must never reach the volume rules)
    if re.search(r"\bbrightness\b", t) and _number(t) is not None:
        n = _number(t)
        return done([{"do": "brightness", "value": n}], "Brightness %d%%" % n)
    if re.fullmatch(r"(?:(?:set |turn )?(?:the )?brightness (?:up|max|maximum|full|high)|(?:max|maximum|full) brightness|brighter)", t):
        return done([{"do": "brightness", "value": 100}], "Brightness 100%")
    if re.fullmatch(r"(?:(?:set |turn )?(?:the )?brightness (?:down|low)|dim(?: the)?(?: screen| display| monitor)?|darker)", t):
        return done([{"do": "brightness", "value": 60}], "Brightness 60%")

    # one app's volume ("volume of chrome 30", "mute steam") before the speakers' own rules
    av = _plan_app_volume(t, cat)
    if av:
        return done([av[0]], av[1])

    # volume
    if re.fullmatch(r"(?:un ?mute|un ?muted|unmet|on mute|and mute|unmut|turn (?:the )?(?:sound|volume|audio) (?:back )?on|sound on)(?: the)?(?: sound| volume| audio)?", t):
        return done([{"do": "volume", "op": "unmute"}], "Sound on")
    if re.fullmatch(r"(?:mute|silence|turn (?:the )?(?:sound|volume|audio) off|sound off)(?: the)?(?: sound| volume| audio| it)?", t):
        return done([{"do": "volume", "op": "mute"}], "Muted")
    snd = r"(?:the )?(?:sound|volume|audio|speakers?|music)"
    # "set sound 60", "volume to 60 percent", "sound at 60", "set it to 60", "60 percent volume"
    if (re.search(r"\b(?:sound|volume|audio)\b", t) or re.fullmatch(r"set (?:it )?(?:to )?%s(?: percent)?" % NUM, t)) \
            and _number(t) is not None and not re.search(r"\b(?:up|down|louder|quieter|by)\b", t):
        n = _number(t)
        return done([{"do": "volume", "op": "set", "value": n}], "Volume %d%%" % n)
    if re.fullmatch(r"(?:(?:max|maximum|full) %s|%s (?:max|maximum|full))" % (snd, snd.replace("(?:the )?", "")), t):
        return done([{"do": "volume", "op": "set", "value": 100}], "Volume 100%")
    # louder / quieter: "louder", "sound louder", "set sound a bit louder", "turn it up", "turn down the
    # music", "more silent", "it's too loud", "volume up by 20" -> exactly +-10 % (much / a lot: 20)
    lead = r"(?:(?:set|make|turn|get|put) )?(?:(?:it|%s) )?(?:(?:a bit|a little|much|a lot|way|slightly) )?" % snd
    tail = r"(?: %s)?(?: (?:a bit|a little|a lot|much|more))?(?: by (\S+(?: \S+)?)(?: percent)?)?" % snd
    louder = r"(?:%s(?:louder|loader|lauder|higher|up)|(?:increase|raise|boost) %s|more (?:sound|volume)|up (?:the )?(?:sound|volume))" % (lead, snd)
    quieter = (r"(?:%s(?:quieter|quiet|softer|lower|down|more (?:silent|silence|quiet)|less loud|silenter)|"
               r"(?:decrease|lower|reduce) %s|less (?:sound|volume)|(?:its |it is )?too loud|not so loud)" % (lead, snd))
    for pat, op, word in ((louder, "up", "up"), (quieter, "down", "down")):
        m = re.fullmatch(pat + tail, t)
        if m and t not in ("up", "down", "lower", "higher"):
            n = _number(m.group(1)) if m.group(1) else None
            step = n if n is not None else 20 if re.search(r"\b(?:a lot|much|way)\b", t) else 10
            return done([{"do": "volume", "op": op, "by": step}], "Volume %s %d%%" % (word, step))

    # the active window
    this = r"(?: (?:this|the|current|active|that|it))?(?: window| app| program| one)?"
    if re.fullmatch(r"(?:close|quit|exit)" + this + "|close it|close this|close that", t):
        return done([{"do": "window", "op": "close"}], "Closing the window")
    if re.fullmatch(r"(?:minimi[sz]e|hide)" + this, t):
        return done([{"do": "window", "op": "minimize"}], "Minimizing")
    if re.fullmatch(r"(?:maximi[sz]e|full ?screen|make it (?:big|bigger|full ?screen))" + this, t):
        return done([{"do": "window", "op": "maximize"}], "Maximizing")
    if re.fullmatch(r"(?:restore|un ?maximi[sz]e|make it smaller)" + this, t):
        return done([{"do": "window", "op": "restore"}], "Restoring the window")
    if re.fullmatch(r"(?:minimi[sz]e (?:all|everything)(?: windows)?|show(?: me)? (?:the )?desktop|go to (?:the )?desktop|"
                    r"hide (?:all|everything)(?: windows)?)", t):
        return done([{"do": "window", "op": "show_desktop"}], "Showing the desktop")

    # search
    s = _plan_search(t)
    if s:
        if s["do"] == "file_search":
            return done([s], 'Searching files for "%s"' % s["query"])
        return done([s], 'Searching %s for "%s"' % (s["name"].title(), s["query"]))

    # close / minimize / switch to an app
    m = re.fullmatch(r"(?:%s) (.+)" % CLOSE, t)
    if m:
        acts = []
        whole, score = cat.find(strip_target(m.group(1)))
        targets = split_targets(m.group(1))
        if whole is not None and (score >= 95 or len(targets) == 1):    # "close devices and printers"
            acts = [{"do": "close", "app": whole.id, "name": whole.label}]
        else:
            for target in targets:
                app, _ = cat.find(target)
                if app is None:
                    return fail('No app called "%s"' % target, near=True)
                acts.append({"do": "close", "app": app.id, "name": app.label})
        acts = _unique(acts)
        if acts:
            return done(acts, "Closing " + _say_join([a["name"] for a in acts]))
    m = re.fullmatch(r"(?:minimi[sz]e|hide) (.+)", t)
    if m:
        app, _ = cat.find(strip_target(m.group(1)))
        if app is None:
            return fail('No app called "%s"' % strip_target(m.group(1)), near=True)
        return done([{"do": "minimize", "app": app.id, "name": app.label}], "Minimizing " + app.label)
    m = re.fullmatch(r"(?:%s) (.+)" % FOCUS, t)
    if m:
        target = strip_target(m.group(1))
        app, score = cat.find(target)
        if app is not None and (score >= 95 or target not in SITES):
            return done([{"do": "focus", "app": app.id, "name": app.label}], "Switching to " + app.label)
        act = _resolve_open(target, cat)
        if act:
            return done([act], "Opening " + act["name"])
        return fail('No app called "%s"' % target, near=True)

    # open / launch / start / run / play
    m = re.fullmatch(r"(?:%s) (.+)" % OPEN, t)
    if m:
        acts = []
        whole = _resolve_open(strip_target(m.group(1)), cat)
        targets = split_targets(m.group(1))
        exact = bool(whole) and (whole["do"] != "launch" or cat.find(strip_target(m.group(1)))[1] >= 95)
        if len(targets) > 1 and not exact:                    # "open devices and printers" is ONE app
            acts = [_resolve_open(x, cat) for x in targets]
            if not all(acts):
                acts = [whole] if whole else []
        elif whole:
            acts = [whole]
        acts = _unique(acts)
        if not acts:
            return fail('No app called "%s"' % strip_target(m.group(1)), near=True)
        return done(acts, "Opening " + _say_join([a["name"] for a in acts]))

    # a bare name: "Chrome" -> open it (exact names only)
    act = _resolve_open(strip_target(t), cat)
    if act and (act["do"] != "launch" or cat.find(strip_target(t))[1] >= 95):
        return done([act], "Opening " + act["name"])
    return fail('Not a command: "%s"' % t, near=True)
