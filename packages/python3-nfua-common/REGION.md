# The shell-wide regional format: file and rules

For every program that formats numbers, dates or times for the NFUA OS shell: the Python
apps do it through `nfua_common.fmt` (which implements this page); a program in another
language (the Task Manager, C++) reads the same file and follows the same rules. The user's
decision and who writes the file: `<apps>/notes/region-format.md`.

## The file

`$XDG_CONFIG_HOME/nfua-shell/region.json`, normally `~/.config/nfua-shell/region.json`.

```json
{ "numbers": "en_US", "dates": "system", "clock": "system", "week_start": "system" }
```

| key | value |
|---|---|
| `numbers` | a locale name as `locale -a` lists it, without the encoding (`en_US`, `en_GB`, `uk_UA`), or `"system"` |
| `dates` | the same, for dates and times |
| `clock` | `"12"`, `"24"` or `"system"` (0.2.7): the hour clock of every time on screen; `"system"` (or missing / anything else) = as the `dates` locale writes it |
| `week_start` | `"monday"` ... `"sunday"` or `"system"` (0.2.7): the first day of the week (calendars, date pickers); `"system"` = the `dates` locale's |
| `date_short`, `date_long` | strftime patterns (0.2.23), `""` = the `dates` locale's own; must contain a `%` field, at most 64 characters |
| `decimal`, `group` | one character each (0.2.23), `""` = the `numbers` locale's own; not a letter or digit, never the same character (a group equal to the decimal is dropped); a group without the locale's grouping groups by 3 |
| `units` | `"metric"`, `"us"` or `""` (0.2.23): `""` = the `numbers` locale's measurement (LC_MEASUREMENT); temperatures follow it (`fmt.temperature(c)`: "21 °C" / "70 °F"), `fmt.units()` |
| `country` | an ISO 3166 code such as `"UA"` (0.2.23), stored only: "local content" for apps that want it; no effect on formats |
| anything else | kept by writers, ignored by readers (`comment` is there today) |

- `"system"` = the session's locale for that category: the first non-empty of `LC_ALL`, then
  `LC_NUMERIC` (numbers) or `LC_TIME` (dates), then `LANG`; cut at the first `.` or `@`
  (`uk_UA.UTF-8` → `uk_UA`); empty, `C` or `POSIX` → `C`.
- File missing, unreadable, not a JSON object, or a value that is not a non-empty string:
  that value is `"system"`.
- A name whose locale is not installed: the session's locale for that category instead; if
  that is unknown too, `C`.
- **Only the Settings app writes the file** (Region page), through `fmt.set_region`: written
  to a temporary file in the same folder and renamed over the old one, other keys kept. A
  reader must therefore watch the FOLDER (or stat the path), not only the old file.
- Two test hooks, honoured by `nfua_common.fmt` and worth honouring elsewhere:
  `$NFUA_SHELL_REGION_FILE` = use this file instead; `$NFUA_SHELL_REGION` = `en_US` or
  `en_US:uk_UA` (numbers:dates) or `en_US:uk_UA:24:monday` (numbers:dates:clock:week_start, 0.2.7)
  = fixed format, no file read (empty = not set). The test
  harnesses of nfua_common set `NFUA_SHELL_REGION=en_US:en_US`.

## Following a change

A running program follows a change without a restart. `nfua_common.fmt` stats the file on
every call (about 1 µs) and re-reads it when modification time, size or inode differ; a
program with its own loop watches the folder instead (`QFileSystemWatcher` on the folder and
the file, re-adding the file after a rename). A number already on screen changes at its next
refresh; `fmt.on_change(callback)` is for windows that want to redraw at once. The clock
and week_start keys are in the same file, so the same callback covers them (the taskbar clock, the
calendar flyout, the lock screen, the Clock app, Explorer's dates).

A 12 h clock over a locale that has no AM / PM words of its own (glibc's `uk_UA`) writes
"AM" / "PM"; a 24 h clock drops them. Dates themselves (order, names) always stay the
`dates` locale's. Readers: `fmt.twelve_hour()`, `fmt.am_pm()`, `fmt.first_weekday()`
(0 = Monday ... 6 = Sunday), `fmt.region()["clock"]` / `["week_start"]` (in force) and
`["settings"]` (as written). Writers (Settings only): `fmt.set_clock(v)`,
`fmt.set_week_start(v)`, or `fmt.set_region(clock=..., week_start=...)`. 0.2.23: `fmt.set_region(date_short=,
date_long=, decimal=, group=, units=, country=)` (ValueError for a bad value; a bad value in the file
is ignored), `fmt.region()` gives the values in force, `fmt.temperature(c)` and `fmt.units()`.

## Where a locale's format comes from

From the locale's own data, never by changing the process locale (`setlocale`,
`QLocale::setDefault`, `std::locale::global` are all forbidden for this): the process locale
also steers parsing, sorting and other libraries.

`nfua_common.fmt` reads `locale -k LC_NUMERIC LC_TIME` once per name, run as a child with
`LC_ALL=<name>.UTF-8`. A C++ program can run the same command, or
`python3 -m nfua_common --region NAME` (JSON, below), or use `QLocale(name)` for the NUMBER
marks only (see the notes on dates).

### Numbers

| item | source (`locale -k LC_NUMERIC`) | en_US | en_GB | uk_UA | C |
|---|---|---|---|---|---|
| decimal mark | `decimal_point` | `.` | `.` | `,` | `.` |
| thousands mark | `thousands_sep`; **U+202F is replaced by U+00A0** (no-break space: the narrow one is missing in the hard-pixel UI fonts, and U+00A0 is what the classic desktop writes) | `,` | `,` | U+00A0 | none |
| group sizes | `grouping`, from the right, the last size repeats; `-1` or empty = no grouping | 3 | 3 | 3 | none |

- No grouping mark = no grouping. A number is grouped only when it has more digits than the
  first group size. The minus sign is `-` in front. No `-0`.
- The helpers and their fixed parts (the same in every format; only the marks change):
  - `num(v)`: whole numbers as they are; others rounded to at most 2 decimals, trailing zeros
    dropped. `num(v, N)`: exactly N decimals.
  - `size(bytes)`: below 1024 `N bytes` (ungrouped); else KB, MB, GB, TB, PB (steps of 1024),
    the unit changes when the value reaches 1,000; three significant digits, CUT OFF, never
    rounded up (`1.13 GB`, `14.9 GB`, `662 GB`, `0.97 MB`).
  - `size_kb(bytes)`: whole KB rounded up, grouped, ` KB`. `byte_count(bytes)`: grouped, ` bytes`.
  - `rate(bytes_per_s)`: `size` + `/s`. `rate(bytes_per_s, bits=True)`: bits, decimal units
    Kbps, Mbps, Gbps, Tbps (steps of 1000, unit change at 999.5), one decimal below 99.95,
    none above; exactly zero is `0 Kbps`.
  - `percent(v, N=0)`: `num(v, N)` + `%`, no space.
- Units (`KB`, `Mbps`, `bytes`, `%`) are not translated.

### Dates and times

Names come from `locale -k LC_TIME`: `day` / `abday` (Sunday first), `mon` (the form used
inside a date: Ukrainian `листопада`), `alt_mon` (the month alone: `листопад`), `abmon`,
`am_pm`. The four forms:

| form | rule | en_US | en_GB | uk_UA |
|---|---|---|---|---|
| short date | the locale's `d_fmt` with `%y` replaced by `%Y` (always a four-digit year, the classic desktop way) | `%m/%d/%Y` → 11/05/2026 | `%d/%m/%Y` → 05/11/2026 | `%d.%m.%Y` → 05.11.2026 |
| long date | by language where listed (uk: `%-d %B %Y р.`); else `%A, %B %-d, %Y` when `d_fmt` starts with the month, else `%-d %B %Y` | Thursday, November 5, 2026 | 5 November 2026 | 5 листопада 2026 р. |
| short time | 12-hour locale: `%-I:%M %p`; else `%H:%M` | 2:05 PM | 14:05 | 14:05 |
| long time | the same with `:%S` | 2:05:09 PM | 14:05:09 | 14:05:09 |

- 12-hour locale = `am_pm` is not empty AND `t_fmt` is `%r` or contains `%I`, `%l`, `%p` or `%P`.
- Date and time together: date, one space, time (short with short, long with long).
- First day of the week: `first_weekday` counted from the day in `week`'s second field
  (19971130 = a Sunday: 1 → Sunday, 2 → Monday). en_US Sunday; en_GB and uk_UA Monday.
- **`QLocale(name).toString(date, ShortFormat)` does NOT give these forms** (Qt's own data
  says `M/d/yy`, `dd.MM.yy`): a Qt program builds the four patterns by the rules above
  (`MM/dd/yyyy` and so on) and may take names and number marks from `QLocale(name)`, replacing
  U+202F by U+00A0 in the group mark.

## Check your implementation against the library

```bash
python3 -m nfua_common --region                # the format in force, as JSON
python3 -m nfua_common --region uk_UA --fixed  # a named locale, samples for the instant 1794665109
```

The JSON has `decimal`, `group`, `grouping`, `patterns` (`date`, `date_long`, `time`,
`time_long`, strftime letters), `twelve_hour`, `am_pm`, `first_weekday` (0 = Monday … 6 =
Sunday), the name lists, and `samples`.

## Rules for apps

- Format through `nfua_common.fmt` (or these rules); never hard-code a format; never change
  the process locale for it.
- Sorting and parsing never depend on displayed text: keep the number or the timestamp next
  to its text and sort by that.
- Text the user types (a size filter, a spin box) is read in the chosen number format
  (`widgets.region_numbers(spin_box)`); files and command lines always use the plain form
  (`1234.5`).
