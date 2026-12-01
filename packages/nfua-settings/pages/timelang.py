"""Time & language: Date & time, Region, Language, Keyboard (the widgets: datetimepage.py, regionpage.py,
languagepage.py, keyboardpage.py; back ends timedate.py, region.py, language.py, keyboard.py, langdata.py).

The taskbar clock's own format keys stay on Date & time below the shell-wide clock setting (through
nfua-taskbar --set) until the taskbar follows nfua_common.fmt's clock setting by itself.
"""
from model import Page, custom, header, value
from pages.personalisation import TASKBAR, T_LIVE


def _custom(module, cls, label, key, words):
    def factory(win):
        mod = __import__(module)
        return getattr(mod, cls)(win)
    return custom(label, factory, key=key, keywords=words)


def date_time():
    stored = lambda k: TASKBAR.stored("clock", k)          # noqa: E731

    def which_clock():
        items = TASKBAR.get("items")
        return ("System clock" if "clock" in items else
                "Solar clock (the formats below apply when the system clock is shown)" if "solarclock" in items
                else "None")

    return [
        _custom("datetimepage", "DateTimeWidget", "Date & time", "datetime",
                "date time clock set time automatically ntp synchronise sync time server set time zone automatically "
                "location geoclue time zone timezone utc 12 hour 24 hour am pm clock format first day of week "
                "monday sunday calendar dual boot dual-boot fix hardware clock rtc local time utc"),
        header("Taskbar clock", "The taskbar's own clock format (it takes these over the setting above until it "
                                "follows the shell-wide clock format)."),
        value("Clock on the taskbar", which_clock, stored=TASKBAR.stored("items"),
              readonly="switch it in Notification Area Icons (Personalisation > Taskbar)"),
        TASKBAR.choice("Time format", [("%H:%M", "13:05"), ("%H:%M:%S", "13:05:09"), ("%I:%M %p", "01:05 PM")],
                       "clock", "time", reload=T_LIVE, stored=stored("time"), keywords="clock 24 hour seconds"),
        TASKBAR.choice("Date format", [("%d.%m.%Y", "14.11.2026"), ("%Y-%m-%d", "2026-11-14"),
                                       ("%d/%m/%Y", "14/11/2026"), ("%m/%d/%Y", "11/14/2026"),
                                       ("%a %d %b", "Sat 14 Nov")],
                       "clock", "date", reload=T_LIVE, stored=stored("date"), keywords="clock date"),
        TASKBAR.choice("First day of the week in the calendar", [(0, "Monday"), (6, "Sunday"), (5, "Saturday")],
                       "clock", "week_start", reload=T_LIVE, stored=stored("week_start"), keywords="calendar week"),
    ]


def region_page():
    return [_custom("regionpage", "RegionWidget", "Region", "region",
                    "region regional format locale numbers decimal point comma dates times first day of week "
                    "system locale other programs my account country")]


def region_formats_page():
    return [_custom("regionpage", "FormatsWidget", "Change data formats", "region-formats",
                    "change data formats first day of week 12 hour 24 hour clock short date long date numbers decimal "
                    "separator units metric us mixed formats numbers from another format reset other programs my account "
                    "everyone on this pc details")]


def language_page():
    return [_custom("languagepage", "LanguageWidget", "Language", "language",
                    "language display language preferred languages add a language install remove uninstall "
                    "translation sign in locale deutsch français español українська")]


def keyboard_page():
    return [_custom("keyboardpage", "KeyboardWidget", "Keyboard", "keyboard-layouts",
                    "keyboard layout layouts input add a keyboard variant altgr third level dead keys international "
                    "intl compose key accents european switch layout")]


PAGES = [
    Page("dateandtime", "Date & time", 0xEC92, date_time,
         "clock date time format time zone automatically set time automatically ntp synchronise geoclue location "
         "12 hour 24 hour am pm first day of week dual boot hardware clock", aliases=("datetime",)),
    Page("region", "Region", 0xE774, region_page, "regional format locale numbers decimal dates country",
         aliases=("regionformatting", "dateandtime-region")),
    Page("region-formats", "Change data formats", 0xE774, region_formats_page,
         "change data formats 12 hour 24 hour first day of week date format numbers units", parent="region",
         aliases=("regionformatting-change",)),
    Page("language", "Language", 0xF2B7, language_page,
         "language display language add a language preferred languages install remove translation",
         aliases=("regionlanguage", "regionlanguage-languageoptions")),
    Page("keyboard-layouts", "Keyboard", 0xE765, keyboard_page,
         "keyboard layouts input add a keyboard altgr third level dead keys international compose european",
         aliases=("input-layouts", "language-keyboard",
                                                                              "regionlanguage-keyboard")),
]
