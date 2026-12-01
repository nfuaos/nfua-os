#!/usr/bin/env python3
"""Checks of the calendar-file reader (ics.py). No display needed.   python3 tests/test_ics.py"""
import os
import sys
from datetime import date, datetime

os.environ["TZ"] = "Europe/Kyiv"
import time
time.tzset()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
import ics   # noqa: E402

fails = 0
count = 0


def check(name, ok, detail=""):
    global fails, count
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)))


def cal(*events):
    return "BEGIN:VCALENDAR\r\nX-WR-CALNAME:Home\r\n" + "".join(
        "BEGIN:VEVENT\r\n" + e.strip().replace("\n", "\r\n") + "\r\nEND:VEVENT\r\n" for e in events) + "END:VCALENDAR\r\n"


def days(text, a, b):
    out = ics.expand(ics.parse(text), a, b)
    return {d.isoformat(): [(o["title"], o["start"].strftime("%H:%M"), o["end"].strftime("%d %H:%M")) for o in v]
            for d, v in sorted(out.items())}


N1, N30 = date(2026, 11, 1), date(2026, 11, 30)

r = days(cal("UID:1\nDTSTART:20261113T140000Z\nDTEND:20261113T150000Z\nSUMMARY:UTC call"), N1, N30)
check("UTC time is shown in local time (Kyiv winter = +2)", r == {"2026-11-13": [("UTC call", "16:00", "13 17:00")]}, r)

r = days(cal("UID:1\nDTSTART;TZID=America/New_York:20261113T090000\nDURATION:PT1H\nSUMMARY:NY"), N1, N30)
check("TZID zone + DURATION", r == {"2026-11-13": [("NY", "16:00", "13 17:00")]}, r)

r = days(cal("UID:1\nDTSTART;VALUE=DATE:20261113\nDTEND;VALUE=DATE:20261116\nSUMMARY:Trip"), N1, N30)
check("all-day event covers its days, end day excluded", sorted(r) == ["2026-11-13", "2026-11-14", "2026-11-15"], r)

r = days(cal("UID:1\nDTSTART:20261113T220000\nDTEND:20261114T000000\nSUMMARY:Late"), N1, N30)
check("an event ending at midnight is not on the next day", sorted(r) == ["2026-11-13"], r)

r = days(cal("UID:1\nDTSTART:20261113T220000\nDTEND:20261114T020000\nSUMMARY:Night"), N1, N30)
check("an event over midnight is on both days", sorted(r) == ["2026-11-13", "2026-11-14"], r)

r = days(cal("UID:1\nDTSTART;TZID=Europe/Kyiv:20261102T100000\nDTEND;TZID=Europe/Kyiv:20261102T110000\n"
             "RRULE:FREQ=WEEKLY;BYDAY=MO,FR;COUNT=4\nEXDATE;TZID=Europe/Kyiv:20261106T100000\nSUMMARY:Gym"), N1, N30)
check("weekly on two days, COUNT counts the excluded one", sorted(r) == ["2026-11-02", "2026-11-09", "2026-11-13"], r)

r = days(cal("UID:1\nDTSTART:20200107T180000\nDTEND:20200107T190000\nRRULE:FREQ=WEEKLY;INTERVAL=2\nSUMMARY:Biweekly"), N1, N30)
check("every 2 weeks since 2020 lands on the right weeks", sorted(r) == ["2026-11-03", "2026-11-17"], r)

r = days(cal("UID:1\nDTSTART:20260105T090000\nRRULE:FREQ=DAILY;UNTIL=20261103T235959Z\nSUMMARY:Daily"), N1, N30)
check("daily with UNTIL stops", sorted(r) == ["2026-11-01", "2026-11-02", "2026-11-03"], r)

r = days(cal("UID:1\nDTSTART:20260109T090000\nRRULE:FREQ=MONTHLY;BYDAY=2FR\nSUMMARY:2nd Fri",
             "UID:2\nDTSTART:20260130T090000\nRRULE:FREQ=MONTHLY;BYDAY=-1MO\nSUMMARY:Last Mon",
             "UID:3\nDTSTART:20260131T090000\nRRULE:FREQ=MONTHLY\nSUMMARY:31st"), N1, N30)
check("monthly: 2nd Friday, last Monday, no 31st in November",
      r == {"2026-11-13": [("2nd Fri", "09:00", "13 09:00")], "2026-11-30": [("Last Mon", "09:00", "30 09:00")]}, r)

r = days(cal("UID:1\nDTSTART;VALUE=DATE:19900229\nRRULE:FREQ=YEARLY\nSUMMARY:Leap",
             "UID:2\nDTSTART;VALUE=DATE:19851113\nRRULE:FREQ=YEARLY\nSUMMARY:Birthday"), N1, N30)
check("yearly birthday; 29 Feb only in leap years", r == {"2026-11-13": [("Birthday", "00:00", "14 00:00")]}, r)

r = days(cal("UID:1\nDTSTART:20261102T100000\nDTEND:20261102T110000\nRRULE:FREQ=WEEKLY;COUNT=3\nSUMMARY:Series",
             "UID:1\nRECURRENCE-ID:20261109T100000\nDTSTART:20261110T150000\nDTEND:20261110T160000\nSUMMARY:Series (moved)",
             "UID:9\nDTSTART:20261120T100000\nSTATUS:CANCELLED\nSUMMARY:Gone"), N1, N30)
check("a moved occurrence replaces the original; cancelled events are left out",
      r == {"2026-11-02": [("Series", "10:00", "02 11:00")], "2026-11-10": [("Series (moved)", "15:00", "10 16:00")],
            "2026-11-16": [("Series", "10:00", "16 11:00")]}, r)

evs = ics.parse("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261113T100000\r\nSUMMARY:Long \r\n title\\, with comma\\nline2\r\n"
                "LOCATION;LANGUAGE=\"x:y\":Room 1\r\nBEGIN:VALARM\r\nDESCRIPTION:alarm\r\nEND:VALARM\r\nEND:VEVENT\r\n"
                "BEGIN:VEVENT\r\nUID:2\r\nDTSTART:garbage\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nSUMMARY:no start\r\nEND:VEVENT\r\nEND:VCALENDAR")
check("folded lines, escapes, quoted parameters; broken events skipped",
      len(evs) == 1 and evs[0].title == "Long title, with comma\nline2" and evs[0].location == "Room 1", [(e.title, e.location) for e in evs])

check("rubbish input gives no events and no error", ics.parse("<html>Sign in</html>") == [] and ics.parse("") == [])

t0 = time.time()
big = cal(*["UID:%d\nDTSTART:2015%02d%02dT%02d0000\nRRULE:FREQ=%s\nSUMMARY:E%d" % (
    i, i % 12 + 1, i % 28 + 1, i % 24, ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")[i % 4], i) for i in range(2000)])
evs = ics.parse(big)
out = ics.expand(evs, date(2026, 10, 26), date(2026, 12, 6))
dt = time.time() - t0
check("2000 repeating events since 2015: one month view in under 2 s (%.2f s)" % dt, dt < 2 and len(out) == 42, len(out))

print("%d failed" % fails if fails else "all passed")
print("%d passed, %d failed" % (count - fails, fails))      # the line win10shell counts
sys.exit(1 if fails else 0)
