# Calculator (NFUA OS)

The NFUA OS Calculator in Python 3 + PyQt6 (classic desktop calculator look) with modes **Standard**, **Scientific**,
**Programmer**, **Currency** and **Converter** (12 offline unit categories). Icon: the user's "Apps & Admin Tools" picture `app-calculator` (slot `calc.app`, files in `icons/app`). Not resident: it
runs only while its window is open.

    nfua-calc                    open, or raise the running window (single instance)
    nfua-calc --mode programmer  open/switch to a mode: standard, programmer, or a converter
                                 category (length, volume, weight, temperature, energy, area,
                                 speed, time, power, data, pressure, angle)
    nfua-calc --quit             close the running window
    nfua-calc --status           JSON: running, pid, visible, every setting (read only)
    nfua-calc --get KEY          one setting as JSON
    nfua-calc --set KEY VALUE    change a setting (KEY=VALUE too), see "Hooks"
    nfua-calc --eval "EXPR"      JSON result of an arithmetic expression (see "Eval"); no window
    nfua-calc --expr "EXPR"      open/raise the calculator in Standard showing "EXPR =" and the result
    nfua-calc --value N          open/raise the calculator in Standard with the number N
    python3 install.py           ~/.local/bin/nfua-calc + nfua-calc.desktop + icon (hicolor 16–256);
                                 the old command name is no longer created (phase 4 wave 2c), the old
                                 menu entry and old icon files are removed
    python3 install.py --status  JSON: which files are there
    python3 install.py --undo    removes the files this version installs (and a leftover old link to nfua-calc)
    python3 install.py --system --destdir DIR
                                 NFUA OS packaging (contract K1): the package's layout under DIR only
                                 (see "Package"); the user install above stays as it was

No hotkey, pin, autostart or default handler is set up by this project (coordinator decides).
Settings: `~/.config/nfua/calc/settings.json` (copied once from the folder of the old name at
the first start, `nfua_common.paths.migrate`; the old copy stays until phase 4) (mode, converter category and unit pairs, programmer
word size / base / shift mode, window size and place, docked panel tab). History and memory are
not kept across starts (as in the classic calculator).

## Package (NFUA OS M3)

`install.py --system --destdir DIR` stages the `nfua-calc` package (architecture all; metadata in
`packaging/package.toml`, Depends python3, python3-nfua-common, python3-pyqt6):

| path | what |
|---|---|
| `/usr/lib/nfua/nfua-calc/` | the code (no tests, shots, docs, packaging or install.py); executable bit only on files that start with `#!` |
| `/usr/bin/nfua-calc` | `exec /usr/bin/python3 /usr/lib/nfua/nfua-calc/run.py "$@"` |
| `/usr/share/applications/nfua-calc.desktop` | the user install's keys, `Exec=nfua-calc`, the Programmer action |
| `/usr/share/icons/hicolor/<n>x<n>/apps/nfua-calc.png` | the carried app icon, 16-256, byte for byte |

No autostart, no hotkey, no first-run step (the settings folder is made at the first start).
`tests/test_system_stage.py` (in `all.sh`) checks the staged tree and that the user install prints
and leaves exactly what the base commit's did (record in `tests/data/`, `--record` writes it again).

## Files

| file | what |
|---|---|
| `engine.py` | the three calculators without any GUI: number formatting, Standard state machine, Programmer (word sizes, precedence, parentheses, shifts), unit tables + converter state |
| `ui.py` | scale, colours, hard-pixel fonts, line icons, the key button, display, painted lists, popups |
| `app.py` | pages, history/memory panel, navigation pane, main window, keyboard, settings, icon, single-instance server |
| `run.py` | launcher: `--status/--get/--set`, hands over to a running window over `$XDG_RUNTIME_DIR/nfua-calc-UID.sock` (`$NFUA_CALC_SERVER`), else turns Qt scaling off and starts Qt; loads no Qt itself |
| `hooks.py` | the settings keys of `--status/--get/--set` (no Qt) and the settings file path |
| `install.py` | launcher `nfua-calc` (the old command is no longer created since phase 4 wave 2c; a leftover link is left alone), `.desktop`, icons; `--status`, `--undo` |
| `wire.py` | finds the shared library before any `nfua_common` import (no Qt) |
| `assets/slots.json` | the icon slots (below) |
| `currency.py` | Currency: NBU rates, cache, cross rates, state (no Qt) |
| `scientific.py` | Scientific engine: 60-digit functions, precedence, DEG/RAD/GRAD (no Qt) |
| `packaging/package.toml` | the package's metadata (contract K2) |
| `tests/` | `test_system_stage.py` (the package's staged install + the user install unchanged; `userinstall.py`, `data/`), `test_scientific.py`, `sci_gui_test.py`, `currency_test.py` (+ `fixtures/nbu.json`), `theme_test.py` (dark / light), `all.sh` (everything, through the shared harness `nfua_common/testing/hidden.sh` of the common library), `test_engine.py`, `gui_test.py`, `layout_test.py`, `wm_test.py`, `nfua_test.py` (settings migration, installer in the sandbox home) |

## Shared library

The plumbing comes from the common library `nfua_common` (0.2.1; `wire.py` finds it: `$NFUA_COMMON`, the
library README's spot found through the password database, or until the live switch the sibling
project folder holding `nfua_common`); without it the app stops at import with Python's own message:

* `instance`: socket path and client (`ask`, `hand_over`), the lifetime lock (`lock`: four starts
  at once leave one calculator), `qt.instance.QtLineServer` (one line in, one line out: `SHOW\t<mode>`,
  `QUIT`, `STATE`, and the hook lines `STATUS` / `GET key` / `SET key <json>`). A calculator that holds
  the socket but does not answer: a second start says so and exits 1 instead of opening a second one.
* `config`: settings read; a save writes only the keys (nested: the leaves) that differ from the
  baseline (the file's values plus the window's own for keys the file lacks), merged under a lock
  into the file as it is now, so a change from outside while the calculator runs is never undone.
  A settings file that is not readable JSON is replaced by the whole state at the next save (the
  Calculator's policy; the library itself would keep it).
* `scale.qt_scaling_off`, `qt.widgets.plain_platform_theme` / `raise_window` (also the window
  manager's activate request), `qt.winstate.restore` / `keep_on_screen`.
* Tests: `nfua_common/testing/hidden.sh` (`nfua_hidden`, `nfua_noscreen`).

## Icon slots

Every icon is a slot of `assets/slots.json` (`python3 -m nfua_common.assets --list assets/slots.json`):
`calc.app` (window / menu icon) and 20 line icons of the window (`calc.menu`, `calc.history`,
`calc.backspace`, `calc.ontop`, `calc.swap`, `calc.chevron`, `calc.trash`, `calc.keypad`,
`calc.bits`, `calc.bitwise`, `calc.bitshift`, `calc.check`, `calc.calc`, `calc.code`, `calc.sci`,
`calc.trig`, `calc.function`, `calc.layouts`, `calc.money`, `calc.ruler`). `calc.app` is the user's
icon set "Apps & Admin Tools" (picture `app-calculator`, CC0): `icons/app/` carries the set's exact PNG
per size (22 px rendered once from its SVG; `icons/app/SOURCE.txt` = sha256 + origin of each file),
`appicon.py` loads them for the window and install.py copies them into hicolor byte for byte
(`tests/appicon_test.py`). The line icons are this app's own drawings in code (origin `ours`, no
files, no fallback). When the user assigns a `source` to a
slot, that picture is drawn instead (`ui.user_icon`; the line icons tinted with the key colour);
until then the own drawing stays.

## Hooks

`--status` answers in well under a second and writes nothing, also when the calculator is closed
(`"running": false`, settings from the file). `--set` validates (exit 1 and one line on stderr for
an unknown key or a bad value, 2 for wrong usage); a running calculator applies it through the same
calls as its own buttons and menus and saves only that key; a closed one gets the file changed
(merged, atomic). Words are case-insensitive and stored in the file's spelling. Keys:

| key | values | default | what it does |
|---|---|---|---|
| `mode` | standard, programmer, converter | `"standard"` | the open mode |
| `category` | Volume, Length, Weight and mass, Temperature, Energy, Area, Speed, Time, Power, Data, Pressure, Angle | `"Length"` | converter category |
| `programmer.word` | QWORD, DWORD, WORD, BYTE | `"QWORD"` | Programmer word size |
| `programmer.base` | HEX, DEC, OCT, BIN | `"DEC"` | Programmer input base |
| `programmer.shift` | arithmetic, logical, rotate, rotate_carry | `"arithmetic"` | Programmer bit shift mode |
| `programmer.layout` | auto, narrow, wide, bits | `"auto"` | Programmer layout (auto = by width) |
| `dock_tab` | history, memory | `"history"` | tab of the docked side panel |
| `maximized` | on/off | `false` | window maximised |
| `geometry` | x,y,w,h | `null` | window place and size (device px; frame x, y, client w, h) |

Not exposed: `units` (the from/to unit pair of each converter category: a per-category pair of
unit names; nobody asked for it, and the unit menus are the natural place) and the history and
memory (not settings, not kept across starts, as in the classic calculator).

## Eval (for other apps, e.g. the Search flyout)

`nfua-calc --eval "EXPR"` → one JSON line on stdout:
`{"ok": true, "value": 12.0, "exact": "12"}` and exit 0 (`value` a float, or `"inf"` / `"-inf"`
beyond the float range, `"nan"` never in practice; `exact` = the Standard display's machine text,
16 digits, `1.e+400` style, no grouping). Anything that does not parse or has no result (÷ 0,
√ of a negative, Overflow ≥ 10^10000): `{"ok": false}` and exit 1. Wrong usage: exit 2. No Qt, no
window, no running instance (~30 ms). Exact fractions as in Standard (`0.1+0.2` → `0.3`).

`--expr "EXPR"` / `--value N` (N in machine form, e.g. `1234.5`) open the calculator in Standard
with that value as a result (expression line `EXPR =` for --expr), handed over to a running window
(`SHOW\tstandard\t<fraction>\t<expr>` on the socket) or starting one; exit 1 + one line on stderr,
no window, if it does not evaluate.

Scientific words (angles in degrees unless `--angle rad|grad` follows EXPR): `sin cos tan sec csc
cot`, inverses `asin` / `arcsin` …, hyperbolic `sinh` … and `asinh` / `arcsinh` …, `ln`, `log` / `lg`
(base 10), `exp(x)` = eˣ, `abs`, `|x|`, `floor`, `ceil`, `fact` or postfix `!` (Γ for non-integers),
`cbrt` / `∛`, constants `pi` / `π` and `e`. A function word takes the following power or bracket:
`sin 30`, `sin(30)`, `ln e^2`. Note: `--eval` keeps Standard's 16-digit text in `exact`, and its
`mod` takes the sign of the dividend (Scientific's mod key: sign of the divisor).

| accepted | examples |
|---|---|
| numbers | `12`, `1.5`, `.5`, `1e3`, `1,234.5` (`,` only as thousands groups; `1,2` is refused) |
| `+ - * /` and `× ÷ − ·`, `x` between numbers | `10 × 3 ÷ 4` → `7.5`, `2x3` → `6` |
| `^` or `**` (right-assoc., above unary minus) | `2^10` → `1024`, `-2^2` → `-4`, `2^0.5` |
| parentheses | `(1+2)*3` → `9` (no implicit `2(3)`) |
| `%` postfix = /100; `A% of B` | `50%` → `0.5`, `15% of 80` → `12` |
| `mod` (sign of the dividend, as the classic calculator) | `-7 mod 3` → `-1` |
| `sqrt(…)` or `√` | `sqrt(2)` → `1.414213562373095`, `√16` → `4` |
| trailing `=`, spaces | `1+1=` → `2` |

Max 300 characters. Normal precedence (not Standard's immediate execution).

## Dark / light mode

Follows the shell-wide switch, key `apps` (`~/.config/nfua/shell/theme.json`, written only by
Settings; contract: the shell's theme-mode notes), live: an open window changes at once and keeps
its numbers, mode and layout. Every interface colour is in ONE paired table, `ui.COLOURS`
(role: dark, light); dark = the look before the switch, light = the classic light calculator.
`app.restyle(colours, mode)` is the only place colours are applied (`qmode.follow`): it sets the
paint-time names (`ui.BG`, `ui.TEXT`, ...), the menu / tooltip style sheet, the backgrounds and
scroll areas built once (they keep role names, resolved by `ui.col`). The app icon is a picture
and stays. `--status` carries `theme` / `theme_which`. Test: `tests/theme_test.py` (light pass of
all three modes and every Programmer layout, contrast >= 4.5, the file changed while open);
screenshots to `$NFUA_CALC_SHOTS`.

## Region format

The display, the expression line, History, Memory and the Converter follow the shell-wide
**Region** setting (`~/.config/nfua/shell/region.json` `numbers`, via `nfua_common.fmt`; Settings >
Time & Language > Region): its digit-group and decimal characters (en_US `1,234.5`, uk_UA
`1 234,5` with a no-break space). A change of the file redraws a running calculator at once.
The engine itself works in machine form (`,` groups, `.` decimal); `app.loc()` dresses it.
Programmer keeps its own grouping (HEX / BIN nibbles, OCT triples); only the DEC row and DEC
display take the region's group character. Typing: `.` and `,` both type the decimal point
(whatever the region). Copy puts the plain machine number on the clipboard (`1234.5`, no groups);
paste takes the machine form (`1,234.5`, `1234.5`) or the region's (`1 234,5`, `1.234,5`).
Only the group character and the decimal are followed, not unusual group sizes (e.g. Indian 3;2).

## Rendering (hard pixels)

`run.py` turns Qt's own 2x scaling off (`QT_ENABLE_HIGHDPI_SCALING=0`, drops
`QT_SCREEN_SCALE_FACTORS`) and keeps the factor in `NFUA_CALC_SCALE`; every metric is a logical size
× that factor (`ui.px`), and all text is Arial with a pixel size, `NoAntialias` and full hinting, so it
is drawn 1:1 in device pixels (checked by the GUI test: 2 grey levels). If no scale is given the app
picks 2 for screens ≥ 3000 px wide. Another font: `NFUA_CALC_FONT`.

## Window size

* Minimum size per mode, in device pixels as the window manager sees it (logical × 2 on the 4K
  screen): Standard and Converter 640×1000, Programmer 680×1040 (layout *Wide* forced: 1120,
  *Wide with bit keypad* forced: 1920 wide). Smaller drags stop there; every key and label fits
  at the minimum (labels shrink to their key, a 64-bit BIN value wraps onto two lines in the
  display and in the BIN row instead of being cut).
* The docked History/Memory panel is never part of the minimum: it appears when the window is
  ≥ 600 logical px wide *and* the page keeps its own minimum beside it, and goes again below
  that, without the window jumping. Width: about a third of the window, 260–380 logical px.
* Keys, the display value (up to 2.2× in a big window) and the bit keypad grow with the window;
  font sizes are whole logical pixels so a drag reuses Qt's glyph cache (≈ 3–4 ms per resize step
  measured offscreen; 160 Hz is 6.25 ms).
* Switching to a mode with a bigger minimum grows the window and moves it back into the work
  area if it would hang over the screen edge. One size for all modes, as in the classic calculator.
* Maximised: `maximized: true` and the normal size/place are saved; the next start opens
  maximised and restoring gives the saved normal size exactly (xfwm4 sends the maximised size
  before the state; the app keeps the geometry from before it).

## Standard

Immediate execution like the classic calculator: `5 + 3 ×` shows 8; a second operator replaces the first; repeated
`=` repeats the last operation (`5 + 3 = =` → 11), `5 + =` → 10, a new number then `=` reuses the
last operation (`5 + 3 = 2 =` → 5). `%`: with `+`/`−` pending it is that percent of the first operand
(`50 + 10 %` → 5), with `×`/`÷` it is x/100, alone it gives 0. `1/x`, `x²`, `√x`, `±` show as
`1/(4)`, `sqr(3)`, `√(9)`, `negate(8)` in the expression line. CE, C, ⌫ (⌫ after `=` clears the
expression line only).

Exact arithmetic on fractions (0.1 + 0.2 = 0.3, 1 ÷ 3 × 3 = 1); square roots with 64 digits, and
the cancellation residue of `√2² − 2` is shown as 0. Display: 16 significant digits, digit grouping,
`1.e+16` style scientific notation from 10^16 and for small numbers that don't fit (more than two
zeros after the point and not exact in 16 places: `3.333333333333333e-4`). Messages: "Cannot divide by
zero", "Result is undefined" (0 ÷ 0), "Invalid input" (√ of a negative), "Overflow" (≥ 10^10000);
while one shows, operators are disabled and any digit/C/CE starts over.

Memory: MC MR M+ M− MS and the memory list (per item MC / M+ / M−, click recalls). History (last 20,
click recalls result and expression, trash clears). Window ≥ 600 logical px wide: History/Memory are
docked on the right; narrower: they open as a flyout over the keypad. **Keep on top** (button next to
the title, Alt+Up / Alt+Down): compact always-on-top view; size and place come back afterwards.

## Currency

The Currency converter (menu under Converter, `--mode currency`, `--set mode currency`):
two amounts with searchable currency pickers ("Ukraine - Hryvnia", "United States - Dollar"; type
part of a name or the ISO code, Enter takes the first match), swap, the rate line
"1 USD = 41.5325 UAH", "Updated <date time>" (Region dates) and the **Update rates** link.
Results are rounded to the currency's places (2; 0 for JPY, KRW, HUF ...); no negative amounts.

- **Source**: the National Bank of Ukraine's open, keyless API
  (`https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?json`, official rates against
  UAH, about 60 currencies; metals XAU/XAG/XPT/XPD left out). Cross rates through UAH, exact.
  No second source (the ECB is not used). `currency.py` (no Qt).
- **When**: on opening the mode when the cache is missing or from an earlier day, and on
  "Update rates". Only a plain GET with a generic user agent (`Mozilla/5.0 (X11; Linux x86_64)`):
  no cookies, no personal data, no other headers; in a thread, 10 s timeout.
- **Cache**: `~/.config/nfua-calc/rates.json` (rates, NBU date, fetch time). Offline the mode works
  from the cache and shows its date; a failed fetch says "Couldn't update rates. Check your
  connection and try again." and keeps the cached rates; no cache at all: "Rates are not available…".
- **Pair**: UAH -> USD by default, remembered (`currency.from` / `currency.to` in the settings and
  as hook keys).
- `$NFUA_CALC_RATES_URL` replaces the source (tests: a local stand-in server; `tests/all.sh` points
  every suite at a dead local port, so no test can reach the real network).

## Scientific

The Scientific mode (menu, Alt+2, `--mode scientific`, `--set mode scientific`). Engine:
`scientific.py` (no Qt): exact fractions for + − × ÷ mod and whole powers; functions computed with
`decimal` at 60 digits, kept at 44, shown with **32 significant digits** (e-notation from 10^32),
so textbook values are exact (sin 30° = 0.5, asin 0.5 = 30°, log 1000 = 3, √2² − 2 = 0).
**Real precedence and parentheses** (Standard keeps immediate execution): + − < × ÷ Mod < ^ yroot
log base, left to right (2 ^ 3 ^ 2 = 64); `=` closes open brackets; the `(` key shows the open count.

Keys: 2nd (x²→x³, ²√x→∛x, xʸ→ʸ√x, 10ˣ→2ˣ, log→logᵧx, ln→eˣ; off after one use), π, e, C/CE, ⌫, 1/x,
|x|, exp (2 exp 3 = 2.e+3; ± then flips the exponent), mod (sign of the divisor), ( ), n! (Γ(x+1) for
non-integers), ÷ × − + ± . =. **Trigonometry** flyout: sin cos tan sec csc cot with its own 2nd
(inverse) and hyp. **Function** flyout: |x| ⌊x⌋ ⌈x⌉ rand →dms →deg. **DEG / RAD / GRAD** button
(cycles; saved as `scientific.angle`, hook key too); expression text marks it (sin₀, sinᵣ, sing).
**F-E** forces scientific notation. Memory row and History as in Standard. Errors: "Cannot divide
by zero", "Result is undefined", "Invalid input" (tan 90°, ln 0, asin 2, (-1)!), "Overflow"
(≥ 10^10000, 3250!).

Keyboard: digits . , + - * / = Enter, ( ), q x², # x³, @ √, Ctrl+B ∛, y or ^ xʸ, Ctrl+Y ʸ√x,
Ctrl+G 10ˣ, l log, n ln, Shift+N eˣ, r 1/x, ! n!, p π, e e, x exp, % mod, | |x|, s o t sin cos tan,
Shift+S/O/T inverse, Ctrl+S/O/T hyperbolic, Ctrl+Shift+S/O/T inverse hyperbolic, F3 / F4 / F5
DEG / RAD / GRAD, v F-E, F9 ±, Delete CE, Esc C, Backspace, Ctrl+M/R/P/Q/L memory.

**Each mode keeps its own window size** (`sizes` in the settings); switching grows the window to
the new mode's minimum (Scientific 340×620 logical) or restores the size it had last time.

## Programmer

HEX / DEC / OCT / BIN shown at once, click a row (or F5–F8) to pick the input base; QWORD / DWORD /
WORD / BYTE (button cycles; F12 F2 F3 F4). Values are two's complement in the word size: DEC is
signed, the other bases show the bit pattern. Changing to a smaller word truncates; widening keeps
the signed value (sign-extended). Operator precedence and parentheses as in the classic calculator (OR XOR NOR <
AND NAND < + − < shifts Mod × ÷): `2 + 3 × 4 =` → 14. `÷` truncates toward zero, `%` is Mod (sign
of the dividend). Bitwise flyout: AND OR NOT NAND NOR XOR. Bit shift flyout: arithmetic, logical,
rotate circular, rotate through carry (the last two turn `<<` `>>` into one-bit RoL / RoR).
Typing is refused once a digit would not fit the word (DEC: signed range). A–F only in HEX, digits
outside the base disabled, `.` always disabled. The C key reads CE while a number is being typed.
Bit-toggling keypad (icon left of QWORD): 64 bits in groups of 4 with bit numbers; bits above the
word size are disabled. MS and memory list (own memory, separate from Standard).

**Layouts** (switch: the icon right of the title, "Programmer ▯▯"; remembered as
`programmer.layout` in the settings). *Automatic* picks by the width of the calculator page
(window minus the docked Memory panel):

| layout | page width (logical px) | what is visible |
|---|---|---|
| Narrow (compact) | < 560 | the classic compact layout: Bitwise / Bit shift flyouts, word-size cycle key, number keys *or* bit keypad |
| Wide | ≥ 560 | AND OR NOT NAND NOR XOR and the four shift modes (arithmetic, logical, rotate circular, rotate through carry; the active one underlined) as keys left of the number keys; QWORD DWORD WORD BYTE as four keys; no flyouts |
| Wide with bit keypad | ≥ 960 | as Wide, plus the bit keypad right of the number keys (both at once) |

With the 4K screen at 200 %: half-screen snap → Wide, maximised → Wide with bit keypad + docked
Memory. Forcing a layout raises the minimum width to that layout's threshold. HEX/DEC/OCT/BIN are
always shown.

## Converter

Volume, Length, Weight and mass, Temperature, Energy, Area, Speed, Time, Power, Data, Pressure,
Angle with the classic unit lists; converts as you type, exact factors (e.g. 1 tbsp (UK) = 3 tsp
(UK) exactly), 15 significant digits. Unit drop-downs, swap button (or click the result: it becomes
the input), ± only for Temperature. **Currency is left out**: it needs exchange rates from the
network, and this app makes no network access at all.

Deliberate differences from the classic tables: exact definitions where those round (knot = 1852/3600
m/s, mph = 1609.344/3600 m/s, international BTU 1055.05585262 J, electron volt 2019 SI). Mach = 340.3
m/s and a year = 365 days, as in the classic calculator. No "about equal to" hints.

## Keyboard

| keys | Standard | Programmer | Converter |
|---|---|---|---|
| 0–9, numpad | digits | digits | digits |
| `.` `,` numpad , | decimal point | — | decimal point |
| `+ - * /` | operators | operators | — |
| Enter, `=` | = | = | — |
| Esc / Del / Backspace | C / CE / ⌫ | C / CE / ⌫ | CE / CE / ⌫ |
| F9 | ± | ± | ± (Temperature) |
| `%` | percent | Mod | — |
| `@` / `q` / `r` | √x / x² / 1/x | — | — |
| A–F | — | hex digits | — |
| `& \| ^ ~ < > ( )` | — | AND OR XOR NOT Lsh Rsh ( ) | — |
| F5 F6 F7 F8 | — | HEX DEC OCT BIN | — |
| F12 F2 F3 F4 | — | QWORD DWORD WORD BYTE | — |
| Ctrl+M / R / P / Q / L | MS MR M+ M− MC | MS | — |
| Ctrl+C / Ctrl+V | copy / paste (no grouping; paste accepts `1,234.5`, `0x1F`) | | |
| Ctrl+H, Ctrl+Shift+D | history, clear history | | |
| Alt+1 / Alt+3 (Alt+4) | Standard / Programmer | | |
| Alt+Up / Alt+Down | keep on top on / off | | |

Ukrainian layout: letter and symbol keys are also recognised by their key position (X keycode of
the US layout), so `й` = Q (x²), `к` = R, `ф` = A, Shift+2 (`"`) = @, Shift+7 (`?`) = &, `ю` = `.`,
Ctrl+С = copy. The numpad works in both layouts (its `,` is the decimal point).

## Tests

    bash tests/all.sh

* `test_engine.py` (no display): ~3800 checked cases — Standard chains, %, repeated =, unary
  nesting, precision, formatting, errors, memory, history; Programmer in every word size and base,
  wrap, precedence, parentheses, every shift mode, bit toggling, paste parsing, 300 generated cases
  against an independent reference; every converter category with known values plus exact round
  trips between all unit pairs.
* `layout_test.py` (hidden screen, ~135 checks): minimum size per mode and forced layout, keys
  inside the window / not overlapping / labels not cut at the minimum and at odd sizes, the
  former minimum-width lock (mode switch while docked), dock state and width and the Programmer
  layout at every width from the minimum to 3840 in 20 px steps, the wide keys and the layout
  switch, saved layout, long values wrapped, fonts growing, maximised state saved with the
  normal size, window kept on screen, compact view, time of one resize step.
* `wm_test.py` (hidden screen, 32 checks): the real launcher under a real **xfwm4** with the
  user's xfwm4 settings (copied) and the window theme they name (linked from ~/.local/share/themes into
  the sandbox; checked by its 2/2/62/2 frame extents), mouse drags on the 2 px borders only:
  WM size hints in device pixels, edge/corner/left-edge drags against the minimum, slow drag
  across the dock threshold (no jumps), mode switch while docked then narrow, layouts at dragged
  widths, maximise/restore exact, half-screen snap, maximised state and place across restarts.
  The app answers `STATE` on its socket (JSON: mode, layout, dock, minimum, size) for this.
* `hooks_test.py` (hidden screen, 109 checks): `--status/--get/--set` as real processes, good and
  bad values, calculator closed and running (applied at once, saved at once, nothing written by
  `--status`), an outside change of `settings.json` while it runs survives its quit, four starts
  at once (5 rounds) leave one calculator, a broken settings file.
* `gui_test.py` (hidden screen: private Xvfb from `-displayfd`, private D-Bus, throwaway HOME; refuses
  `:0`): every button clicked, keyboard map incl. numpad and Ukrainian scan codes, mode switching by
  keys and the navigation pane, history/memory flyout and docked panel, clipboard, compact view,
  bit keypad and flyouts, hard-pixel text, settings saved and restored (size, place, mode, units,
  word/base), broken settings file, and the launcher as real processes (second start hands over in
  < 1.5 s, `--quit`).
