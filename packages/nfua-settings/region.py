"""Time & Language > Region: reading and the two writers. No Qt.

Shell-wide format (contract: notes/region-format.md):
    ~/.config/nfua/shell/region.json   {"numbers": <locale|"system">, "dates": <locale|"system">}
    written here only, through nfua_common.fmt.set_region (unknown keys kept); list, samples and
    state come from nfua_common.fmt too (locales(), Region, region()).

Other programs ("globally"): the system locale categories, through systemd-localed's own D-Bus
    org.freedesktop.locale1 SetLocale(<every assignment of /etc/default/locale, the changed ones replaced>, true)
(polkit asks where it must, for any user; 2026-11-20, was sudo -n localectl). It replaces the whole set, so the
unchanged assignments (LANG, LC_MESSAGES ...) are passed
along with their present values; this module never changes LANG or LC_MESSAGES, only uses
locales that `locale -a` lists, generates no locale and installs nothing.
"""
import json
import os
import re

import langdata
import store
import wire  # noqa: F401  (finds nfua-common)
from nfua_common import fmt

SYSTEM = "system"
REGION_FILE = lambda: fmt.region_file()      # noqa: E731
LOCALE_FILE = lambda: os.environ.get("NFUA_SETTINGS_ROOT", "") + "/etc/default/locale"   # noqa: E731
BACKUP_ORIGINAL = lambda: os.path.join(store.BACKUP_DIR(), "etc-default-locale.original")   # noqa: E731
BACKUP_PREVIOUS = lambda: os.path.join(store.BACKUP_DIR(), "etc-default-locale.previous")   # noqa: E731
DATE_CATEGORIES = ("LC_TIME",)
FORMAT_CATEGORIES = ("LC_NUMERIC", "LC_MONETARY", "LC_MEASUREMENT", "LC_PAPER", "LC_NAME", "LC_ADDRESS",
                     "LC_TELEPHONE", "LC_IDENTIFICATION")
GUARDED = ("LANG", "LANGUAGE", "LC_MESSAGES")   # the display language: only set_system_language (asked + undo)
NEVER = GUARDED + ("LC_ALL", "LC_CTYPE", "LC_COLLATE")   # never by the format paths below
CONFIRM = "This changes the number and date format of all programs at the next sign-in."
CONFIRM_LANG = ("This changes the display language of the sign-in screen and of every user who has not chosen "
                "their own, at the next sign-in.")
BACKUP_LANG = lambda: os.path.join(store.BACKUP_DIR(), "etc-default-locale-lang.previous")   # noqa: E731
_names = {}


class RegionError(Exception):
    pass


# ------------------------------------------------------------------ installed locales and their names
def base(name):
    """'uk_UA.UTF-8' / 'uk_UA.utf8' -> 'uk_UA'."""
    return (name or "").split(".")[0].split("@")[0]


def installed():
    """The names that can be chosen (nfua_common.fmt.locales(): installed UTF-8 locales)."""
    return fmt.locales()


def rescan():
    """Read the installed formats again on the next installed() (after "Add a format…" made one): the library keeps
    its `locale -a` answer for the whole run. App-side stand-in for a library call (candidate: fmt.rescan_locales())."""
    fn = getattr(fmt, "rescan_locales", None)
    if callable(fn):
        fn()
        return
    cache = getattr(fmt, "_cache", None)
    if isinstance(cache, dict) and "installed" in cache:
        cache["installed"] = None


def full(name):
    """'en_US' -> 'en_US.UTF-8' (the form /etc/default/locale uses)."""
    return base(name) + ".UTF-8"


def display_name(name):
    """Standard style: 'English (United States)', 'Ukrainian (Ukraine)', 'German (Austria)': from glibc's
    locale data (langdata.py), so every region has its name, installed or not."""
    name = base(name)
    if name in _names:
        return _names[name]
    if not re.match(r"^[a-z]{2,3}_[A-Z]{2}$", name):
        return "the plain C format" if name in ("C", "POSIX", "") else name
    _names[name] = langdata.english(name)
    return _names[name]


def language(name):
    """'Ukrainian' for uk_UA (the first part of the display name)."""
    return display_name(name).split(" (")[0]


def resolved(numbers, dates):
    """(numbers name, dates name) a choice really gives: "system" is the session's locale."""
    r = fmt.Region(numbers, dates)
    return r.numbers, r.dates


def choices():
    """[(value, text)] for a drop-down: the installed locales by their display names."""
    return sorted(((n, display_name(n)) for n in installed()), key=lambda c: c[1])


def format_name(name):
    """A format in its own language with the English name after it: "Українська (Україна) — Ukrainian (Ukraine)"."""
    eng = display_name(name)
    try:
        nat = langdata.native(base(name)) or ""
    except Exception:
        nat = ""
    return eng if not nat or nat == eng else "%s — %s" % (nat, eng)


def format_choices():
    """[(value, text)] for the Regional format drop-down: installed formats, own-language name first."""
    return sorted(((n, format_name(n)) for n in installed()), key=lambda c: c[1].lower())


# ------------------------------------------------------------------ the shell-wide file (nfua_common.fmt)
KEYS = ("numbers", "dates", "clock", "week_start")      # what nfua_common.fmt honours today
LATER = ("date_short", "date_long", "decimal", "group", "units", "country")   # asked of the library (2026-11-20)


def supports(key):
    """Does the shared library's set_region take this key (newer keys come with library updates)?"""
    import inspect
    try:
        return key in inspect.signature(fmt.set_region).parameters
    except (TypeError, ValueError):
        return False


def _valid(v):
    return v == SYSTEM or (isinstance(v, str) and re.match(r"^[a-z]{2,3}_[A-Z]{2}$", v) is not None)


def read():
    """{"numbers", "dates", "clock", "week_start"} as written (fmt.region()["settings"]); a bad value = "system".
    Opening the page reads only: nothing is written until the user changes something."""
    s = fmt.region()["settings"]
    out = {k: (s.get(k) if _valid(s.get(k)) else SYSTEM) for k in ("numbers", "dates")}
    out["clock"] = s.get("clock") if s.get("clock") in fmt.CLOCKS else SYSTEM
    out["week_start"] = s.get("week_start") if s.get("week_start") in fmt.WEEKDAYS else SYSTEM
    for k in LATER:
        if k in s:
            out[k] = s[k]
    return out


def write(numbers, dates, clock=None, week_start=None, **later):
    """Set the format of the shell apps (fmt.set_region; unknown keys of the file are kept). clock / week_start
    None = leave as they are; LATER keys only when the library takes them."""
    for v in (numbers, dates):
        if not _valid(v):
            raise RegionError("%r is not an installed locale" % (v,))
    if clock is not None and clock not in fmt.CLOCKS:
        raise RegionError("the clock is 12, 24 or the format's own")
    if week_start is not None and week_start not in (SYSTEM,) + tuple(fmt.WEEKDAYS):
        raise RegionError("not a day of the week: %r" % (week_start,))
    old = read()
    kw = {"numbers": numbers, "dates": dates}
    if clock is not None:
        kw["clock"] = clock
    if week_start is not None:
        kw["week_start"] = week_start
    for k, v in later.items():
        if k in LATER and supports(k):
            kw[k] = v
    try:
        fmt.set_region(**kw)
    except (OSError, ValueError, TypeError) as e:
        raise RegionError(str(e))
    store.log_change("region", old, kw, store.tilde(REGION_FILE()))


def restore(settings):
    """Back to an earlier read() (the Undo of a format change)."""
    write(settings["numbers"], settings["dates"], settings.get("clock", SYSTEM), settings.get("week_start", SYSTEM),
          **{k: settings[k] for k in LATER if k in settings})


# ------------------------------------------------------------------ money and measurement of a format (locale -k in a
# child process: this program's own locale is never changed)
_extra = {}


def extra(name):
    """{"currency": symbol, "frac": digits, "mon_decimal", "mon_group", "cs_precedes", "sep_by_space",
    "measurement": "metric" | "us"} of an installed format; {} when it cannot be read."""
    name = base(name)
    if name in _extra:
        return _extra[name]
    out = {}
    import subprocess
    full_ = None
    try:
        r = subprocess.run(["locale", "-a"], capture_output=True, text=True, timeout=5)
        for ln in r.stdout.split():
            if base(ln) == name and ln.lower().endswith(("utf-8", "utf8")):
                full_ = ln
                break
    except (OSError, subprocess.SubprocessError):
        pass
    if full_:
        try:
            r = subprocess.run(["locale", "-k", "LC_MONETARY", "LC_MEASUREMENT"], capture_output=True, timeout=5,
                               env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": full_})
            got = {}
            for line in r.stdout.decode("utf-8", "replace").splitlines():
                k, sep, v = line.partition("=")
                if sep:
                    got[k] = v[1:-1] if len(v) >= 2 and v[0] == v[-1] == '"' else v
            out = {"currency": got.get("currency_symbol", ""), "frac": int(got.get("frac_digits") or 2),
                   "mon_decimal": got.get("mon_decimal_point") or ".", "mon_group": got.get("mon_thousands_sep", ""),
                   "cs_precedes": got.get("n_cs_precedes", "1") == "1", "sep_by_space": got.get("n_sep_by_space", "0") != "0",
                   "measurement": "us" if got.get("measurement") == "2" else "metric"}
        except (OSError, subprocess.SubprocessError, ValueError):
            out = {}
    _extra[name] = out
    return out


def currency_sample(name, value=-1234.56):
    """A money sample in the format's own way (sign, grouping, symbol before or after)."""
    e = extra(name)
    if not e:
        return "not available"
    whole, frac = ("%.*f" % (e["frac"], abs(value))).partition(".")[::2]
    groups = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    num = e["mon_group"].join(groups) + ((e["mon_decimal"] + frac) if e["frac"] else "")
    sym, sp = e["currency"], " " if e["sep_by_space"] else ""
    body = "%s%s%s" % (sym, sp, num) if e["cs_precedes"] else "%s%s%s" % (num, sp, sym)
    return ("−" if value < 0 else "") + body


def measurement(name):
    return {"metric": "Metric", "us": "US"}.get(extra(name).get("measurement"), "not available")


def units_text(units, numbers_name, r=None):
    """"Metric (21 °C)" / "US (70 °F)": the units chosen, else the numbers format's own."""
    u = units if units in ("metric", "us") else extra(numbers_name).get("measurement")
    if u not in ("metric", "us"):
        return "not available"
    word = "Metric" if u == "metric" else "US"
    try:
        temp = make_region(numbers_name, numbers_name, units=u).temperature(21) if supports("units") else (
            "21 °C" if u == "metric" else "70 °F")
    except Exception:
        temp = "21 °C" if u == "metric" else "70 °F"
    return "%s (%s)" % (word, temp)


# ------------------------------------------------------------------ samples (fmt.Region: no setlocale,
# so this program's own locale is never changed)
def make_region(numbers, dates, clock=SYSTEM, week_start=SYSTEM, **extra):
    """fmt.Region with the newer keys (date_short ... country) when the library takes them."""
    extra = {k: v for k, v in extra.items() if k in LATER and v and supports(k)}
    try:
        return fmt.Region(numbers, dates, clock=clock or SYSTEM, week_start=week_start or SYSTEM, **extra)
    except TypeError:
        return fmt.Region(numbers, dates, clock=clock or SYSTEM, week_start=week_start or SYSTEM)


def samples(numbers, dates, when=None, clock=SYSTEM, week_start=SYSTEM, **extra):
    """Sample texts of a choice that need not be saved yet."""
    r = make_region(numbers, dates, clock, week_start, **extra)
    rn, _rd = resolved(numbers, dates)
    return {
        "calendar": "Gregorian Calendar",
        "first_day": r.days[(r.first_weekday + 1) % 7],
        "short_date": r.date(when),
        "long_date": r.date(when, long=True),
        "short_time": r.time(when),
        "long_time": r.time(when, long=True),
        "numbers": "%s      %s      %s" % (r.num(1234567.89, 2), r.percent(12.5, 1), r.size(1248346999194)),
        "currency": currency_sample(rn),
        "measurement": units_text(extra.get("units") or "", rn, r),
    }


def mixed_note(numbers, dates):
    """One line for the page when numbers and dates come from different languages; else ''."""
    n, d = resolved(numbers, dates)
    if n.split("_")[0] == d.split("_")[0] or "C" in (n, d):
        return ""
    return ("Numbers follow %s but dates follow %s: month and day names are written in %s (%s) "
            "next to the English text of the apps." % (language(n), language(d), language(d),
                                                       fmt.Region(numbers, dates).date(long=True)))


# ------------------------------------------------------------------ the system locale (other programs)
def parse_locale_file(text):
    out = {}
    for line in text.splitlines():
        m = re.match(r'^\s*([A-Z_]+)\s*=\s*"?([^"\n]*?)"?\s*$', line)
        if m and not line.lstrip().startswith("#"):
            out[m.group(1)] = m.group(2)
    return out


def system_values():
    """The assignments of /etc/default/locale, in the file's order."""
    try:
        with open(LOCALE_FILE(), encoding="utf-8") as f:
            return parse_locale_file(f.read())
    except OSError:
        return {}


def wanted_system(numbers, dates, current=None):
    """The full assignment set for a choice: the present one with the format categories
    replaced. A choice of "system" leaves its categories as they are."""
    new = dict(system_values() if current is None else current)
    have = installed()
    for value, cats in ((numbers, FORMAT_CATEGORIES), (dates, DATE_CATEGORIES)):
        if value == SYSTEM:
            continue
        if value not in have:
            raise RegionError("%s is not installed (locale -a does not list it)" % value)
        for c in cats:
            new[c] = full(value)
    return new


LOCALE1 = ("org.freedesktop.locale1", "/org/freedesktop/locale1", "org.freedesktop.locale1")


def set_args(values):
    """The assignments as systemd-localed's SetLocale takes them ("K=V", every one: it replaces the whole set)."""
    return ["%s=%s" % kv for kv in values.items()]


def _backup(text, previous=None):
    os.makedirs(store.BACKUP_DIR(), exist_ok=True)
    if not os.path.exists(BACKUP_ORIGINAL()):
        with open(BACKUP_ORIGINAL(), "w", encoding="utf-8") as f:
            f.write(text)
    prev = (previous or BACKUP_PREVIOUS)()
    tmp = prev + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, prev)


def _apply(new, what, done, allow=(), previous=None):
    """Set the system locale to `new` through systemd-localed (org.freedesktop.locale1 SetLocale, interactive: polkit
    asks the password where it must, for any user). Checks that fail raise RegionError at once (nothing asked);
    then done(error text or None, the line to show) on the main loop. allow: GUARDED names this call may change."""
    cur = system_values()
    if not cur:
        raise RegionError("%s could not be read; nothing was changed" % LOCALE_FILE())
    for k in NEVER:
        if new.get(k) != cur.get(k) and k not in allow:
            raise RegionError("refusing to change %s" % k)
    if new == cur:
        done(None, "The system already uses this format; nothing was changed.")
        return
    import sysdbus
    why = sysdbus.gate()
    if why:
        raise RegionError("%s; nothing was changed" % why)
    try:
        with open(LOCALE_FILE(), encoding="utf-8") as f:
            before = f.read()
        _backup(before, previous)
    except OSError as e:
        raise RegionError("no backup could be made (%s); nothing was changed" % e)
    ok_text = ("Done. The sign-in screen and new users use it after the next sign-out." if allow else
               "Done. Other programs use the new format after you sign out and in again.")

    def answered(err, _res):
        if err:
            done("%s; nothing was changed" % err, None)
            return
        store.log_change(what, cur, new, "org.freedesktop.locale1 SetLocale")
        done(None, ok_text)
    sysdbus.call_async(LOCALE1[0], LOCALE1[1], LOCALE1[2], "SetLocale", "(asb)", (set_args(new), True), answered)


def set_system(numbers, dates, done):
    """Use the choice in other programs too (every user). done(error, line); raises RegionError for a bad choice."""
    _apply(wanted_system(numbers, dates), "system locale", done)


def previous_values():
    try:
        with open(BACKUP_PREVIOUS(), encoding="utf-8") as f:
            return parse_locale_file(f.read())
    except OSError:
        return {}


def restore_previous(done):
    """Back to the assignments kept before the last change (LANG is never touched)."""
    prev = previous_values()
    if not prev:
        raise RegionError("there is no earlier state to restore")
    cur = system_values()
    new = dict(prev)
    for k in NEVER:                               # the display language stays as it is now
        new.pop(k, None)
        if k in cur:
            new[k] = cur[k]
    have = installed()
    bad = [v for k, v in new.items() if k not in NEVER and base(v) not in have]
    if bad:
        raise RegionError("%s is not installed any more; nothing was changed" % bad[0])
    _apply(new, "system locale (restore)", done)


# ------------------------------------------------------------------ the system display language (asked + undo)
def wanted_language(name, current=None):
    """The full assignment set with LANG (and LANGUAGE / LC_MESSAGES when the file has them) set to `name`."""
    import langdata
    if base(name) not in installed():
        raise RegionError("%s is not installed (locale -a does not list it)" % base(name))
    new = dict(system_values() if current is None else current)
    e = langdata.entry(name)
    new["LANG"] = e.full if e else full(name)
    if "LANGUAGE" in new:
        new["LANGUAGE"] = langdata.language_list([base(name)])
    if "LC_MESSAGES" in new:
        new["LC_MESSAGES"] = new["LANG"]
    return new


def set_system_language(name, done):
    """The display language for the sign-in screen and new users (asked on the page first)."""
    _apply(wanted_language(name), "system display language", done, allow=GUARDED, previous=BACKUP_LANG)


def previous_language():
    try:
        with open(BACKUP_LANG(), encoding="utf-8") as f:
            return parse_locale_file(f.read())
    except OSError:
        return {}


def restore_language(done):
    """Back to the display language kept before the last set_system_language (formats stay as they are now)."""
    prev = previous_language()
    if not prev:
        raise RegionError("there is no earlier display language to restore")
    cur = system_values()
    new = {k: (prev[k] if k in GUARDED else v) for k, v in cur.items() if k not in GUARDED or k in prev}
    for k in GUARDED:                                  # keep the file's order; a name only the old file had goes first
        if k in prev and k not in new:
            new = dict([(k, prev[k])] + list(new.items()))
    if base(new.get("LANG", "C")) not in installed() + ["C", "POSIX"]:
        raise RegionError("%s is not installed any more; nothing was changed" % new.get("LANG"))
    _apply(new, "system display language (restore)", done, allow=GUARDED, previous=BACKUP_LANG)


if __name__ == "__main__":
    r = read()
    print(json.dumps({"file": r, "samples": samples(r["numbers"], r["dates"]), "system": system_values(),
                      "choices": choices()}, indent=1, ensure_ascii=False))
