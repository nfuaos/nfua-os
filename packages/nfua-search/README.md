# Windows 10 Search for Xfce

One indexed search service for the whole shell: **searchd** keeps an index of file names, file
contents, apps, settings pages and recent files, and answers every search over a local socket.
The Win+S flyout, the taskbar's search button, the start menu's search box and Explorer's search
bar all ask the same service, so they find the same things and rank them the same way.

Search only ever **reads** the indexed folders. It never writes, moves or deletes anything in
them, and it does not even change a file's access time when it reads it.

## Daily use

| Where | What |
|---|---|
| **Win+S** (or `nfua-search`) | opens / closes the search flyout next to the taskbar's Search button (bottom left without our taskbar) |
| type | results appear while typing: Best match + groups (Apps, Settings, Documents, Folders, Photos, Videos, Music, Other files, Search the web) |
| Up / Down, PgUp / PgDn | move through the results |
| Enter | open the selected result |
| Ctrl+Enter | open its file location (Explorer, with the file selected) |
| Ctrl+Shift+Enter | run the app as administrator (asks first: "Run as administrator", No is the default; then polkit asks for the administrator password, see below) |
| Right / Left | into the preview pane's actions and back (Up / Down + Enter there) |
| Tab / Shift+Tab | next / previous category: All, Apps, Documents, Folders, Pictures, Videos, Music, Settings, Web |
| Ctrl+C | copy the selected result's path (when nothing is selected in the box) |
| Esc, Win+S again, click outside | close |
| click a row | open it; click the **>** at its right end, or right-click, to preview / get the actions without opening |
| **...** (top right) | Search settings, Pause / Resume indexing, Clear search history |
| empty box | Top apps, Recent files, Recent searches (click one to run it again, right-click to forget it), index status |

The preview pane shows the icon or a thumbnail, the type, location, date and size, an excerpt of
the text around the words you typed, and the actions: Open, Run as administrator, Open file
location, Copy path, Pin to / Unpin from Start, Pin to / Unpin from taskbar, and an app's own
jump-list actions. "Pin to Start" asks the Win7 start menu to do it (its `--pin|--unpin
<launcher>`; the label is read from the menu's `pinned` list in its `config.json`,
nothing of the menu's is written from here); the flyout stays open and the row flips. The menu pins also
when it is not running (its `--pin` writes its own file, since its commit ce8fc40); if it refuses,
the row says "Could not pin to Start" for 3 seconds. Programs whose launcher points at a program or script
that no longer exists are left out of the results, as in the start menu.

**Run as administrator** (Wave B2 X1, 2026-11-27) goes through polkit: `pkexec --disable-internal-agent
/usr/bin/env DISPLAY=… XAUTHORITY=… (scaling and language variables) <program>` (`launch.admin_argv`), so the
session's polkit agent shows its password prompt (a terminal program: pkexec inside the terminal, which may use
its text prompt there). Before, it ran `sudo -n`, which fails without a word on a normal install (password
sudo). Nothing starts and a message says why when polkit refuses or the prompt is dismissed (pkexec 126), no
polkit agent answers (127), pkexec is not installed, or the flyout runs from a Claude session (read-only:
such a session never reaches pkexec; `launch.admin_problem`). The program's own exit code says nothing.
Test: `tests/admin_test.py` (a stand-in pkexec only).

What you can type besides names:

* **words inside files** (text, code, Markdown, PDF, office documents): `"exact phrase"` in quotes
* **wrong keyboard layout**: `ыефке` / `іефке` find *start*, `gjzcy.` finds *Пояснювальна…*
* **typos and unfinished words**: `chrmoe`, `reprot`, `gogle chr`
* **initials of an app**: `vsc` = Visual Studio Code; lower-case camelCase: `myholi` = MyHolidayPhoto
* **Windows words for settings**: `resolution`, `wallpaper`, `default apps`, `startup`, `sound`
* **a category first**, like Windows: `apps: term`, `documents: budget`, `folders:`, `photos:`, `videos:`, `music:`, `settings:`, `web:`
* **a sum**: `12*(3+4)`, `15% of 200`, `sqrt(2)` (Enter copies the result)
* **a path**: `~/Docu` completes to folders and files; **a web address** opens in the browser

## How it is built

```
 Win+S flyout      start menu        Explorer          searchd.py search …
 (flyout.py)     (its own code)   (explorer_hook.py)      (command line)
      \               |                 |                      /
       +--------------+--- JSON lines over a Unix socket ------+
                              |
                  searchd.py  (normal priority, read-only on the index)
                  query.py    ranking, typo / wrong-layout variants, history
                  catalog.py  apps, settings pages, recent files (in memory)
                              |  starts, feeds, restarts
                  indexer.py  (child process: nice 19, batch scheduling, idle I/O class)
                    main thread     inotify events (always) + scans of local drives
                    network thread  scans of shares (a hung server stalls only this one)
                    content thread  text of documents, typo dictionary
                              |
        ~/.cache/nfua/search/index.db    names: one row per file / folder + FTS5 over name words
        ~/.cache/nfua/search/content.db  FTS5 over text inside files + trigram word dictionary
        ~/.local/share/nfua/search/usage.db   what was opened / searched (ranking, Recent)
```

* **Why SQLite FTS5**: WAL mode gives crash safety for free (a killed writer leaves a sound
  file; tested with 8 kills mid-build), readers never block the writer, prefix look-ups are
  indexed (`prefix='1 2 3'`), it needs no extra package and one file can be thrown away and
  rebuilt. The index only proposes candidates, each look-up with a LIMIT, so the cost of a
  keystroke is bounded no matter how common the letters are; the ranking is done in Python on
  the real names.
* **Paths are not stored.** Every entry has `parent` + `name`; a path is the chain of parents.
  Renaming or moving a folder with a million files inside changes one row (measured: visible
  0.02 s after the rename).
* **Scanning is "reconcile a folder"**: list it, compare with the rows of that folder, write the
  difference. The first build, the catch-up after a start, the nightly re-check and the repair
  after a burst of events are the same code, so an interrupted run is continued by the next one.
* **Live updates**: one inotify watch per indexed folder (15 929 on this PC; about 20 MB of
  kernel memory). Events only say "this path changed"; the indexer then looks at the path and
  makes the index agree with the disk, so a lost or reordered event cannot corrupt anything.
  Renames keep the row (and its indexed text). A burst that overflows the kernel queue
  (tested: 60 000 files by 4 writers in 0.24 s) triggers a light re-check of every location.
  When the watch budget (`watch.max_watches`, and never more than 80 % of
  `fs.inotify.max_user_watches`) is used up, the remaining folders are re-checked every
  15 minutes instead, and that is logged once with advice. A budget changed while running (the
  setting, or the memory cap) applies at once: watches past a lower one are removed (the newest
  first; the folders near the top of each location keep theirs), a higher one after the old was used
  up watches the rest again through a light re-check (Wave B1, 2026-11-27; before, both waited for a
  restart). The `unwatched` count (status, settings window) counts each such folder once (a bitmap of folder
  ids, `indexer.IdSet`: a bit per id): before Wave B2 every visit added one, so it grew by all unwatched
  folders at each 15-minute re-check.
* **Shares** (network mounts such as `/mnt/shares/*`, added as locations) have no live events: a light re-check (one stat per folder)
  every 6 hours and the full one weekly. An automount point whose share is not mounted is only
  touched after the server answered on the SMB port, so a switched-off server costs nothing and
  logs nothing. While searching, shares are never touched at all.
* **Drives that go away** (unplugged, unmounted, server off): the location goes *offline*, its
  entries stay in the index but are hidden; when it is back a catch-up brings it up to date.
  An unmounted mount point (an empty folder) is never mistaken for "everything was deleted".
  Entries of a location that stays away for `offline_keep_days` (60) are dropped.
* **Pauses**: background scanning and reading file contents wait while a full-screen window is
  in front (`_NET_WM_STATE_FULLSCREEN` of the active window) or the whole CPU is busier than
  `pause.cpu_percent` (40 %), and for 20 s after. New / renamed / deleted names are still applied
  at once while paused, and so is the light catch-up after a start.
* **Nightly** (`nightly`, 03:30; done at the next chance when the PC was off): full re-check of
  every location, FTS merge, `PRAGMA optimize`, WAL truncate; weekly integrity check (a damaged
  index is moved aside and rebuilt by itself).

## What is indexed, what is not

Locations (`locations` in the settings): `~`, `/run/media/<user>/*`, `/media/<user>/*` (drives
while mounted); network shares and other folders are added in Search settings > Add a location.
Names of everything; contents of text / code / Markdown (up to 1 MB), PDF (`pdftotext`),
docx / xlsx / pptx / odt / ods / odp / epub / fb2 / rtf (read directly), doc / xls / ppt
(`catdoc`), up to 64 MB per document and 512 KB of text per file. Shares: names only unless
switched on per location.

Left out completely (built-in lists, all editable in **Search settings > Excluded**):

* caches, `.git` / `.svn` internals, `node_modules`, `__pycache__`, virtual environments, build
  tool stores, trash folders, thumbnails
* Steam libraries (`steamapps`, `compatdata`), every Wine / Proton prefix (a folder holding
  `drive_c` + `system.reg`), folders holding `CACHEDIR.TAG`, `.nosearch` or `.noindex`
  (drop an empty `.nosearch` file into any folder to hide it from search)
* browser and Electron profiles (Chrome, Chromium, Claude, Antigravity… and any folder that
  looks like one: cookies + preferences)
* `~/.ssh`, `~/.gnupg`, keyrings, `~/.config/homeassistant` (token), `gh`, `rclone`,
  `gdrive-backup`, clipboard and notification history, shell histories, `.netrc`, `.Xauthority`…
* the system part of a drive that holds a whole Windows or Linux (Windows, Program Files,
  ProgramData, Users/*/AppData; bin, etc, usr, var…), `$RECYCLE.BIN`, System Volume Information
* temporary / lock / partial-download files
* your own extra folders (e.g. a second system's copy of your home folder): Search settings >
  Excluded

Listed **by name only, content never read** (2 186 files here):

* names that look like keys or passwords: `passwords.txt`, `Resolve Keys.txt`, `*.pem`,
  `*.key`, `*.kdbx`, `id_rsa`, `wallet.dat`, `.env`, `credentials.json`, `recovery codes…`
* files only their owner may read (mode 0600) and everything inside a folder only its owner
  may enter (0700), on file systems that have real permissions
* files whose content is a key (`-----BEGIN … PRIVATE KEY-----`, PuTTY keys, Ansible vault…)

Inside ordinary documents, things that look like credentials are cut out before the text is
indexed or shown as an excerpt: `scheme://user:password@host` keeps only scheme and host,
`password = …` / `api_key: …` keep only the label, well-known token shapes (GitHub, AWS, Google,
Slack, JWT…), long hex and random-looking strings. The index files are mode 0600 in a 0700
folder under `~/.cache` (not in the nightly snapshot or the Google Drive backup).

## Ranking

1. how the name matches: whole name > begins with > every word begins a word (in order > any
   order) > initials > inside a word > typo > words only in the folder path > only in the text
2. **what you opened before for the same letters** (learned per typed prefix; the strongest signal)
3. how often and how recently you use it (own history + the start menu's launch counts)
4. apps and settings above files that match equally well, more so for 1 to 3 letters
5. recently changed files, shallow paths, home before other drives before shares; hidden paths,
   backups (`.bak`, `backup/`, `old/`) lower
6. the text typed in the other keyboard layout counts, a little lower than the text as typed

## Beyond files: Settings pages, Control Panel names, calculator

Win+S (and the start menu's and Explorer's search through it) also answers with:

- **every page of the Settings app**, by title, aliases and keywords, from the app's own list
  (`win10settings --list-pages --json`: name, title, group, aliases, keywords, exec; read once when
  the catalog loads, the text form is the fallback). Shown in the Settings group with the gear and
  the group under the name ("Time & language settings"); Enter runs the entry's `exec`, or
  `win10settings --page NAME` when it has none or names a missing program. An Xfce dialog with the
  same name as a page is left out (the page wins); the three own extra settings that now have a page
  (taskbar, date and time, search) step aside.
  Control Panel items and classic windows show **their own icon** (protocol P2, Wave B2 M-46): `--list-pages`
  gives them `"icon"` (an icon theme name, e.g. `nfua-settings-cp-power`) and `"icon_file"` (a 48 px picture);
  `catalog.page_icon` takes the name when a hicolor theme (the user's or the system's) has it, else the
  picture file, else the gear; pages carry no icon and keep the gear, and so does everything when an older
  `nfua-settings` has no `"icon"` key. The result's `icon` field is what the flyout, the start menu and
  Explorer get. Test: `tests/pageicon_test.py` (stand-in list, throwaway hicolor theme; `tests/all.sh reach`).
- **the Run box's Windows names** (`win10run/names.toml`, the same table `win10run` uses):
  `appwiz.cpl`, `devmgmt.msc`, `main.cpl`, `sysdm.cpl`, `taskmgr`, `eventvwr`, `intl.cpl` ... become
  keywords of the launcher or page they open.
- **launchers hidden from menus** (`NoDisplay=true`) that carry `X-Win10Search=true`, e.g. the
  taskbar's Volume Mixer (`sndvol`; `mmsys.cpl` is the Sound dialog, `win10sound`).
- **System Properties** (win10sysprop): its two NoDisplay entries made for Search ("Edit environment
  variables for your account", "Edit the system environment variables"; `SEARCHABLE_NODISPLAY`, by file
  name, found by their names only) and Windows' phrases that open a tab: "View advanced system
  settings", "Adjust the appearance and performance of Windows", "Rename this PC (advanced)", "Create a
  restore point" (`SYSPROP_PHRASES`, listed while `win10sysprop.desktop` is installed).
- **calculator answers**: text that is a whole arithmetic expression ("12*7", "2^10", "15% of 80",
  "sqrt(2)") is sent to the Calculator's own engine (its `--eval`, about 20 ms, cached) and
  shown as the top hit in the Region's number format ("= 1,024"). Enter copies the plain number,
  "Open in Calculator" runs the Calculator with `--expr TEXT`. Only text made of digits, operators, brackets
  and the function words sqrt/sin/cos/tan/log/ln/exp/abs/round/floor/ceil/pi/e/of is ever sent;
  the Ukrainian / Russian "of" ("15% від 80", "15% от 80") is sent as "of", to `--eval` and to
  `--expr` alike (Wave B1, 2026-11-27: those words were listed but the letter check let no Cyrillic
  text through); dates and ranges ("2024-01-15", "10-20") are not. Nothing is evaluated in this program.

An exact app name still wins over a settings page ("task manager", "device manager", "calculator").

## Next to the taskbar, on any edge

The taskbar can sit on any screen edge (contract `notes/taskbar-geometry.md`, row
"Search"). When the flyout opens it reads the bar's geometry file (`$XDG_RUNTIME_DIR/nfua/taskbar/
geometry.json`, the bar's old folder while it has not moved; tests: `NFUA_TASKBAR_GEOMETRY_FILE`) through `nfua_common.taskbar.geometry()`, or, with
a library that has no such module yet, directly in `placement.py`: only at opening, never watched or
polled. It opens at the `search` part the way the Start menu opens at Start (no `search` part: at
Start): above a bottom bar and below a top bar, left edges lined up; right of a left bar and left of a
right bar, top edges lined up; always inside the bar's monitor (an auto-hidden bar: where it comes
out). With a top bar the search box moves to the top of the flyout, next to
the bar, with the tabs and results below it (as in Windows 10); every other edge keeps it at the bottom. No file (no taskbar of ours), a broken one or an unknown `version` = the old place, at the bottom
left of the screen's free area. `--stats` reports `bar_edge` and `box_top`. Tests: `tests/test_place.py` (stand-in
dicts) and the flyout suite's four-edge section (stand-in file, pictures `12-bar-<edge>.png`).

Fractional scales and other monitors (Wave B, 2026-11-26): `placement.place()` works in the bar's screen px and
then picks the logical spot Qt really maps there (Qt puts a window at logical L on screen px corner +
qRound((L - corner) x dpr), and keeps every screen's screen px top-left as its logical top-left). So at 125 /
150 / 175 % the flyout is flush against the bar and never covers it (a 1 px gap only where no logical px reaches
that corner at that scale), and on a second monitor it opens on the bar's monitor. Before, every number was
divided by dpr and rounded: the flyout covered the bar's top px at 125 / 175 % (bottom / right bar), and a bar on
a monitor at 3840,0 sent it to logical 1920 (on the first monitor) at 200 %. Whole scales on one monitor (this
PC): the same spots as before. Tests: `tests/test_place.py` (each scale and edge, Qt's mapping) and
`tests/scale_inner.py` (the real window on a hidden screen at 1.25 / 1.5 / 1.75 / 2, run by `tests/all.sh place`).
Since Wave C (2026-11-26) Qt's qRound and the snapping are the shared library's `nfua_common.qt.qround` /
`qt.snap_logical` (0.2.37, the same answers as the copies `placement.py` had); `placement.py` asks for 0.2.37
(`nfua_common.require`). `tests/test_place.py` checks there is no copy left and compares with the old one.

## Taskbar search box (protocol P1, Wave B2, 2026-11-27)

The taskbar's own search box (`search.mode` "box", M-39) types inline and the flyout shows the
results above it. The flyout side, over the existing flyout socket (`run.py server_path()`:
`$XDG_RUNTIME_DIR/nfua-search-flyout-<uid>.sock`; tests `NFUA_SEARCH_FLYOUT_SOCKET` or
`NFUA_SEARCH_RUNTIME_DIR`), one UTF-8 line per message, every command answered by one line:

| line from the taskbar | what the flyout does | answer |
|---|---|---|
| `BOX x y w h` | opens in **box mode**: the results panel flush against that rectangle (root window px, i.e. X screen px of the taskbar's entry, numbers): directly **above** it for a bottom bar, **below** it for a top bar, **right / left** of it for a left / right bar, left (top) edges lined up, kept inside the monitor; the edge is the taskbar geometry file's when the rectangle lies on that bar, else the nearest screen edge. **No input field of its own** (the Full / Compact panel minus the box row: Full 790 x 602), **never takes the keyboard focus** (a no-focus, override-redirect panel; clicks on tabs, rows and actions still work and leave the focus in the taskbar), no caret timer. Starts with an empty text (start page). A `BOX` on the open connection, or a new `BOX` connection, moves it (the older connection hears `CLOSED`) | `OK`, and **this connection stays open** |
| `BOXTEXT <text>` | the whole current text of the box after every change (everything after `BOXTEXT `, spaces kept; empty = the start page) | `OK`, or `ERR no box open` |
| `BOXKEY <name>` | `Up` `Down` `Return` `Escape` `Tab` `Right` `Left` (also `PageUp` `PageDown`, and `Shift+` / `Ctrl+` in front: `Shift+Tab`, `Ctrl+Return` = open file location, `Ctrl+Shift+Return` = run as administrator), handled exactly as that key in the normal flyout minus text editing: Right = the actions pane (send it when the entry's cursor is at the end of the text), Left = back, Escape = hide the Compact pane first, else close | `OK`, `ERR unknown key <name>` or `ERR no box open` |
| `BOXCLOSE` | closes the panel | `OK` |

On the open `BOX` connection the flyout writes **`CLOSED`** when box mode ends: a launch (Return, a
click), Escape, `BOXCLOSE`, Win+S / `--show` (the normal flyout takes over), a newer `BOX`
connection; it then closes the connection. The taskbar may send `BOXTEXT` / `BOXKEY` / `BOXCLOSE`
either on that open connection (each answered `OK` / `ERR ...` there, in order, so it reads lines and
acts on `CLOSED`, ignoring `OK`) or each on a connection of its own (the usual one-line form). Lines
sent right behind `BOX` before its `OK` are kept. The taskbar closing the connection (or exiting)
ends box mode too. The flyout cannot see clicks outside the panel (no grab, so the taskbar's entry
keeps typing): the taskbar sends `BOXCLOSE` (or hangs up) when its entry loses the focus. A flyout
older than P1 answers `BOX` with `ERR unknown command`: anything but `OK` means "fall back to the old
click-opens-Search". Win+S (`TOGGLE`) while the panel is open closes it; `SHOW` / `QUERY` open the
normal flyout. `--stats` reports `box` (`rect`, `edge`, `connected`), `window_kind` (`normal` / `box`),
`blinking` and `active`. Keeping a connection open is app-side (`flyout.line_server`, a subclass of
the library's `QtLineServer`: library candidate `nfua_common.instance.Keep(reply, adopt)`).
Test: `tests/box_inner.py` (a stand-in taskbar with a real text field holding the focus, real keys
typed into it, at 200 % and 125 %; `tests/all.sh box`, also run by `place`).

## Full or Compact (flyout.layout, Wave A item 5, 2026-11-27)

One setting, **`flyout.layout`** = `auto` (default) / `full` / `compact` (`nfua-search --get flyout.layout`,
`--set flyout.layout compact`; in config.json `{"flyout": {"layout": "compact"}}`), read at every opening, so a
change needs no restart.

- **Full** = the flyout as it always was: 790 x 646 logical px (`flyout.width` / `flyout.height`), the result list
  (47 %) with the preview pane beside it, 36 px rows. Pixel-identical to the build before the layouts.
- **Compact** = one narrow list, 440 px wide (never wider than the work area), at most 78 % of the work area high
  (and never higher than Full), tighter rows (tabs / box 38, rows 30, best match 50, headers 26 px) so 8 to 10
  results fit. The preview pane is hidden: **Right Arrow** (at the end of the text) or a click on a result's
  **>** brings it out to the right of the list (the window grows to the Full width, never past the work area; the
  list keeps its 440 px); **Left Arrow**, **Esc**, the pane's own **<** or a second click on the same row's >
  (now <) hide it again; Esc on the bare list closes the flyout. The tabs that do not fit go behind a **More**
  drop-down (the active one's name shows there); the empty box lists Recent searches in the list itself, the
  index status line at its bottom.
- **auto** = Compact when the **logical work area** (the screen in logical px minus the taskbar) is narrower
  than 1280 **or** lower than 800 px, else Full. Examples: 1366 x 768 at 125 % (1093 x 614, work area 1093 x
  568) and 1920 x 1200 at 175 % (1097 x 686, work area 1097 x 640): Compact; 1920 x 1080 at 100 % (1920 x
  1034) and this PC (3840 x 2160 at 200 % = 1920 x 1080, work area 1920 x 1034): Full.

The work area is Qt's available area of the bar's screen, with the taskbar (its geometry file) cut off when the
area still covers it (no window manager strut); a bar on another monitor changes nothing
(`placement.work_area`, `layout_mode`, `compact_size`, plain Python). It is worked out at every opening and
again at once while the flyout is open when a screen comes or goes or changes its size, work area or scale
(`Flyout.watch_screens`). `--stats` reports `layout`, `layout_setting`, `expanded`, `pane_shown`, `work`,
`list_rect`, `row_h` and `visible_results`. Tests: `tests/test_place.py` (section "Full / Compact layout": the
spec's screens, strut or not, thresholds, sizes, other edges) and `tests/layout_inner.py` (the real window at
3840 x 2160 / 200 %, 1920 x 1080 / 100 %, 1366 x 768 / 125 %, 1920 x 1200 / 175 % and a 566 px work area:
auto's choice, sizes in logical and screen px, 8+ results visible, expand / collapse by key and by click, the
setting and the work area read again at the next opening, a live screen-size change, and this PC's Full picture
compared pixel for pixel with `tests/fixtures/layout-full-pc-{a,b}.png`, made from the build before the layouts
(commit ce77a1b, caret on / off); in `tests/all.sh place` and `tests/all.sh layout`; pictures in `shots/`).

## Dark / light mode

The flyout follows the shell-wide **Windows mode** (`"shell"` in `~/.config/win10shell/theme.json`,
contract `notes/theme-mode.md`), the Search settings window the **app mode** (`"apps"`),
both live: an open flyout or window changes at once and keeps its query and selection. No file =
dark = the look as before. Colours: `LOOKS` in `flyout.py` and in `settings.py` (one value per mode;
the settings window's table sits over the library's, whose roles the palette needs); glyph pictures
are redrawn after a change, check boxes and the Locations list's ticks use the shared accent form (nfua_common 0.1.21 `indicator_qss` + `qt.marks`). `searchd.py ping` reports
`theme` / `theme_which` (the flyout) and `theme_settings_window`. Search never writes `theme.json`.

## Settings

**Search settings** (start menu, the flyout's **...**, or typing "index"): status with Pause /
Re-check now / Rebuild index, the indexed locations (tick = indexed, "Search inside files here"
per location, Add a location), Excluded (your own folders, name patterns, file patterns, all
paths), and the options. Everything is stored in `~/.config/nfua/search/config.json` (only
changed keys; all keys with defaults and comments are in [config.py](config.py)); the daemons
watch the file, so a saved change applies at once. A typo in the file cannot break search and
cannot switch your exclusions off: the last settings that could be read stay in force (also across
restarts, from the copy `config.json.lastgood`), and the error is reported in the settings window,
`searchd.py status` and the journal. Deleting `config.json` is the way back to the defaults.

```json
{
  "location_options": { "/mnt/shares/Photos": { "enabled": false },
                        "/run/media/user/Games": { "content": false } },
  "pause": { "cpu_percent": 30 },
  "web": { "url": "https://duckduckgo.com/?q={q}" }
}
```

## Memory cap (Low-RAM, 2026-11-26)

For 4 GB machines: one setting, **`memory_cap`** = `auto` (default) / `on` / `off`, the first key of
`nfua-search --keys` (`--get memory_cap`, `--set memory_cap on`, `--status`). `auto` follows NFUA
Startup's session profile: capped while the profile it last applied is **Low-RAM** (`"profile":
"low-ram"` in `~/.config/nfua/startup/config.json`, written by `nfua-startup --profile apply low-ram`,
removed by its undo), today's values with Full, Headless or no profile. Startup only recommends a
profile and never applies one by itself, so `auto` never caps a machine nobody switched. This PC: Full
(no profile applied), so the cap is off and every value below is today's (`tests/memcap_test.py`
section `thispc` reads the real files to prove it, read-only).

| What | Today (Full) | Capped |
|---|---|---|
| idle database connection sets searchd keeps (each = 3 connections) | 4 | 1 |
| searchd threads looking up words inside files beside the name look-up | 4 | 1 |
| SQLite page cache: search connection to index.db / content.db and short connections / indexer's writer | 16 / 8 / 48 MB | 2 / 1 / 8 MB |
| index.db memory-mapped into each search connection | 256 MB | 0 (read through the small cache) |
| inotify watches (`watch.max_watches`; kernel memory ~1 KB each) | 300 000 | 20 000 (the rest re-checked every 15 min) |
| text read per file / largest text file / largest document / PDF pages | 512 KB / 1 MB / 64 MB / 400 | 128 KB / 256 KB / 16 MB / 100 (larger files: by name only) |
| address space of pdftotext / catdoc / xls2csv / catppt | 2 GB | 512 MB |
| preview excerpts / calculator answers / document paths kept | 200 / 500 / 5 000 | 20 / 50 / 1 000 |
| flyout: preview pictures kept / icon pictures kept / preview threads | 80 / no limit / 2 | 8 / 200 / 1 |

The capped column is `LIMITS` / `CAPPED_SETTINGS` in [config.py](config.py); a value in config.json
that is already smaller stays (the smaller one is in force). config.json itself is never changed by the
cap. Content indexing stays on: what degrades is speed (smaller caches, one content look-up thread,
fewer live watches) and big files, which are found by name only. **Where it shows:** `nfua-search
--status` (`memory_cap`: on, setting, profile, why, the limits; and what the running searchd uses),
`searchd.py status` (`memory_cap`), the indexer's status (`memory_cap`, `watch_budget`), the journal
("memory cap on: ..."), the flyout's index line ("... • memory cap on") and the Search settings
window's counts (beside the "re-checked every 15 minutes" line when the watch budget is used up; until
Wave B1 that line replaced it). **When it applies:** searchd and the indexer at once (they watch
config.json and NFUA Startup's folder: a profile applied or undone there reloads them; while that folder
is not there, the folder above it is watched, so the first-ever Low-RAM apply on a machine is seen at once
too; a cap that changes the content limits also re-checks the locations, like any content setting; the
watches past the capped budget are removed at once; the idle database connection sets searchd keeps are
reopened with the new page cache / mapping, none is kept with the old values); the flyout's own caches at
its next start. Turn it off on a capped machine: `nfua-search --set memory_cap off`.

Measured (`tests/memcap_test.py`, a stand-in index of 30 000 files in a sandbox HOME, searchd alone over
a copy of it, 3 x 300 queries from 4 resident and short clients, cap off vs. on; 2026-11-26):

| | cap off | cap on |
|---|---|---|
| searchd resident after the load (VmRSS) | 62-65 MB | 35-41 MB |
| ... private (RssAnon) / mapped index (RssFile) | 31-33 / 32 MB | 27 / 11 MB |
| searchd peak resident (VmHWM) | 69-70 MB | 46-47 MB |
| searchd threads | 10-11 | 8 |
| indexer peak during the build (VmHWM) | 37.7 MB | 36.4 MB |

The same run by hand over 120 000 files (`tests/memcap_test.py measure --files 120000`: 122 099 entries,
index.db 22 MB, content.db 5 MB): searchd resident 113 → 44 MB (mapped index 77 → 11 MB, private 36 → 32
MB), peak 133 → 48 MB, threads 11 → 8; indexer peak during the build 55 → 41 MB; build 37 → 39 s. The
answers (name matches) are the same with the cap on. The caches only fill as far as the index is big,
so the saving grows with the index (the real one here is 240 MB); on a small index the indexer's two
builds are within noise.

## Commands

```
nfua-search                 open / close the flyout (Win+S)     --toggle, --show, --query TEXT
nfua-search --daemon | --quit | --stats    (handed to run.py)
nfua-search --help | -h     the usage
nfua-search --keys [--json] the --get / --set keys: memory_cap, flyout.layout (everything else = config.json + the settings window)
nfua-search --get memory_cap | --set memory_cap auto|on|off | --status   (handed to run.py; never the flyout)
nfua-search --get flyout.layout | --set flyout.layout auto|full|compact     (Full / Compact, taken at the next opening)
searchd.py status           what the service and the indexer are doing (JSON)
searchd.py search TEXT      results as the flyout gets them
searchd.py pause | resume   hold / continue background indexing
searchd.py rescan [PATH]    re-check everything (or the location holding PATH) now
searchd.py rebuild          throw the index away and build it again
install.py --status | --restart | --taskbar-button | --no-taskbar-button | --undo [--purge]
systemctl --user status nfua-search        the service; logs: journalctl --user -t nfua-search -t nfua-search-indexer
run.py --stats              the flyout's state and its key-to-results timings
```

Anything else on the command line (`nfua-search --keys-x`, `--do`, a stray word, a second option
after a mode) is a usage error: exit 2 with a message, nothing is sent to the flyout and no run.py starts. Both
the C client and run.py check it (2026-11-26: the client used to send every unknown option as TOGGLE, and
`nfua-search --keys` opened the flyout on the real screen). Text after `--query` is never read as an option.
With no flyout running, `--query TEXT` starts one that opens with the text typed in (Wave B1, 2026-11-27:
the cold start opened it empty).
Callers (2026-11-26): Win+S and the taskbar button run it bare, the menu entry, the Action Center's tile and the
Run box `--show`, the Action Center's search link, the Start menu's "See more results" and voice commands
`--query TEXT`, the autostart / unit / Startup app `run.py --daemon` / `--quit`, the shell's tests `run.py --stats`.
Test: `tests/cli_test.py` (in `tests/all.sh install`; a stand-in flyout socket, the C client built in a work folder).

After editing the code: `python3 install.py --restart`.

App icon (theme name `nfua-search`, slot `search.app` in `assets/slots.json`): the user's set "Apps & Admin
Tools", picture `app-search` (CC0). `icons/app/` carries its exact PNG per size + SVG (`SOURCE.txt` = sha256 +
origin); install.py copies them into hicolor 16-256 byte for byte (checked by `tests/install_inner.py`), the
Search settings window loads them (`appicon.py`, `tests/appicon_test.py`). The taskbar's search glyph
(`icons/search-taskbar_<size>.png` white for the dark bar, `icons/search-taskbar-light_<size>.png` black
for the light bar; `tools/make_icons.py`) is separate and hand-built pixel art since 2026-11-20 (the user found the
scaled one pixelated): one file per size, 12-48 every pixel plus 56 64 72 80 96, so the taskbar loads the exact
0.4 x height file instead of scaling one. Round 8-way symmetric ring with an even stroke (1 px to 25, 2 px to 43,
3 to 59 ...), 45 degree handle of stroke + 1 px rows on whole pixels joined without a notch, alpha 0 / 255 only;
checked by `tests/taskbar_glyph_test.py` (`tests/all.sh glyph`). The flyout's own symbols come from the library's
shared slots (since nfua_common 0.2.13, `draw_glyph` maps the old code points through `assets.slot_for_code`; the
user's System UI Line set, a Fluent stand-in for a gap such as search). No icon font is carried (`tests/symbols_test.py`).

## API (for other programs)

Socket `$XDG_RUNTIME_DIR/nfua-search-<uid>.sock` (mode 0600, same user only; override
`NFUA_SEARCH_SOCKET`). One JSON object per line each way. Every request has `"op"` and may carry
`"id"`; the answer repeats the id and has `"ok"`. [client.py](client.py) is a ready-made client
(standard library only): `client.search("text")` returns `None` when searchd is not running, so
callers keep their own fallback.

| op | request fields | answer |
|---|---|---|
| `search` | `q`, `cat` (all, apps, documents, folders, pictures, videos, music, settings, web, files), `limit`, `flat` (one list instead of groups), `types` (e.g. `["app","setting","file","folder"]`), `base` (only below this folder) | `best`, `groups: [{cat, title, items, more}]` or `items`, `took_ms`, `state`, `partial`. Several searches sent at once: only the newest runs, the others answer `{"superseded": true}` |
| `find` | `q` (text or `*` `?` pattern), `base`, `hidden`, `contents`, `limit` | a stream: `{"batch": [items]}` lines, then `{"done": true, "count": n}`; every entry below `base` whose name contains `q` (what a crawl would find). `{"ok": false, "error": "not_covered"}` when the folder is not in the index |
| `covers` | `path` | `covered`, `location`, `content`, or `why` |
| `home` | | `apps` (top apps), `recent` (files), `searches` |
| `opened` | `key`, `name`, `q` | records that a result was opened (ranking, Recent) |
| `snippet` | `path`, `q` | `lines`: excerpts of an indexed document (credentials cut out) |
| `status` | | `indexer` (state, pause reason, jobs, locations, watches), `stats` (entries, sizes), query timings |
| `pause` | `on` | |
| `rescan` | `path`, `deep` | |
| `rebuild`, `reload`, `clear_history`, `forget` (`key` / `query`), `ping`, `quit` | | |

A result item: `type` (app, setting, file, folder, web, url, calc), `key`, `name`, `score`,
`match` (name, keyword, path, content, infix, fuzzy), `cat`; files and folders: `path`, `dir`,
`kind`, `size`, `mtime`, `hidden`, `link`, `network`, `content`; apps and settings: `argv`,
`icon`, `desktop`, `terminal`, `actions`; web: `url`, `argv`. searchd never starts anything: the
client launches.

## Measurements

Real index of a reference PC (2026-11-13/14; NVMe system disk, 3 NTFS drives, 3 SMB shares):

| | |
|---|---|
| entries (files + folders), 8 locations | 201 187 |
| files with searchable text / listed by name only (keys, private) | 79 430 / 2 186 |
| first build: names of the local drives / of everything incl. shares | 6.2 s / 10.9 s after the first start |
| first build: all file contents read | 3 min 43 s |
| catch-up after a restart (16 000 folders) | 0.3 s |
| index size: index.db / content.db | 35 MB / 205 MB (58 / 232 MB with their WAL files) |
| folders watched live | 15 929 |
| idle searchd | 0.00 % CPU, 64 MB RSS (54 MB private) |
| idle indexer | 0.03 % of one core, 62 MB RSS (50 MB private) |
| idle flyout (hidden, pre-loaded) | 0 % CPU, 74 MB RSS (27 MB private) |
| keystroke to answer, warm (477 keystrokes) | median 5.4 ms, 95 % under 10.0 ms, worst 14.0 ms |
| first query after a start (cold process) | 13.9 ms; 20.6 ms with the index files not in memory |
| searchd under load, copy of the real index (`tests/memory.py --real`, 12 rounds of 400 queries from resident and short clients, a rebuild every 2nd round; 2026-11-15) | before the fix: private 98 → 140 MB, resident 340-530 MB (238 MB of it old, deleted `index.db` files still mapped); after: private 30-68 MB with no trend, resident 54 MB after a rebuild, 170-220 MB while 4 pooled connections map the live `index.db` |

Sandbox stress test (`tests/stress.py`, 120 000 files = 122 090 entries on the Optane):

| | |
|---|---|
| build: names searchable / names + contents | 5.7 s (21 400 entries/s) / 36 s |
| index.db / content.db | 39 MB (338 bytes per entry) / 20 MB |
| 30 000 files created in 0.34 s | all searchable after 2.1 s |
| 20 000 renames | followed after 4.4 s |
| folder holding a 66 000-entry tree renamed | visible after 0.02 s, nothing re-indexed |
| 30 000 deletes | gone after 1.0 s |
| 60 000 files by 4 writers in 0.24 s (kernel event queue overflows) | index correct again after 1.9 s |
| drive pulled mid-scan / real unmount mid-scan (tmpfs, `umount -l`) | offline, entries kept, completes when back |
| 8 × `kill -9` during the build (searchd + indexer, or indexer only) | database sound every time, build completes |
| damaged index.db / deleted content.db | noticed, rebuilt by itself |

Flyout on a hidden screen (software rendering): window painted 4 to 6 ms after the request,
key press to painted results median 4.8 ms, worst 8.4 ms (102 keys).

## Tests

All tests run in a sandbox: a throwaway HOME with fake drives and a fake share under
`~/.cache/nfua-search-test/` (or the session scratch folder), private config / cache / runtime
folders, and for anything with a window the shared harness of `nfua_common` (`nfua_hidden`: private
Xvfb, own D-Bus session and runtime folder, no window manager here); `tests/hidden.sh` wraps it.
Keys are pressed only through `nfua_common.testing.keys` (`nfua_key` in bash), never `xdotool key` /
`type`; xdotool is used only to move and click the mouse on the private screen.
`NFUA_SEARCH_DRYRUN=1` makes the flyout print what it would start instead of starting it. They
never touch display `:0`, and they must never index, open or change real files. That last rule is
enforced, not just intended, since 2026-11-14: `tests/hidden.sh` and `tests/harness.py` start every
sandbox service with `NFUA_SEARCH_FENCE=<sandbox>`, which makes `config.py` refuse any search
location outside the sandbox, and `hidden.sh` writes a sandbox-only `config.json` when there is
none. Reason: the built-in location list names the real data drives, so a sandbox service without
its own config file (the start menu test on a fresh sandbox) or with a broken one (one step of the
daemon test) listed the real drives into its throwaway index. Never start a test searchd without
the fence.

All of them, each through the shared harness of `nfua_common` (no screen for the service,
offscreen for the Explorer code, `nfua_hidden` for windows), one count line per test file:

```bash
tests/all.sh            # or a part: tests/all.sh daemon explorer-hook explorer-ui flyout pin pause startmenu install reach place layout box fit memory memcap glyph   # + stress (slow, only when named)
```

| | checks | |
|---|---|---|
| `tests/test_daemon.py [section…]` | 274 | build + exclusions, secrets, contents, ranking, learning, live updates, share, offline drive, config changes, find, API, read-only proof (not even atime changes), crash recovery |
| `tests/stress.py [--files N] [section…]` (`tests/all.sh stress`, slow, only when named) | 77 | the stress table above; writes the measurements as JSON (`tests/results/`) |
| `tests/hidden.sh <sandbox> python3 tests/flyout_inner.py [shots]` | 126 | the flyout with real keys and clicks (dry run), a cold start by `--query TEXT`, incl. the pin rows with stand-in start menu / taskbar pin lists, a settings page, a Control Panel name, the Volume Mixer, a calculator answer and its two actions; dark / light: contrast of every text colour, the open flyout turning light when theme.json changes (same query and selection), the settings window light; next to a stand-in taskbar on each edge and with no file |
| `tests/memory.py [--real] [--rounds N]` | 3 | searchd alone (`NFUA_SEARCH_NO_INDEXER=1`) over a copy of an index, with resident and short clients, queries and rebuilds: private memory must not grow, no replaced (deleted) database file may stay mapped, no threads left behind. `all.sh memory` runs the sandbox form; `--real` (by hand) copies the real index read-only and removes the copy afterwards |
| `tests/memcap_test.py [--files N] [section…]` (`tests/all.sh memcap`, offscreen; also in `all.sh memory`, the shell's exclusive "memory" suite) | 124 | the Low-RAM memory cap: `auto` against stand-in NFUA Startup files (new / old folder, each profile, broken), the Full column = the values the code had before, SQLite pragmas / pool / threads / extractor limit / flyout caches at each value, config.json never changed; idle connection sets reopened across a cap change (`pool`); the settings window's counts and heading, the admin question's words; searchd + indexer in a sandbox (`reload`): the first-ever Low-RAM apply, a lower / higher watch budget while running (kernel watch count read); this PC's real files read only (cap off, nothing in force changes, its 15 929 watches and 4 connection sets kept by a reload); cap off vs. on over a 30 000-file stand-in index (memory lower, fewer threads, the same name matches, the status says so) |
| `tests/admin_test.py` (`all.sh install`) | 13 | Run as administrator through polkit with a stand-in pkexec: the command and its display environment, 126 / 127 messages, the program's own exit code silent, the Claude-session gate and a missing pkexec start nothing |
| `tests/cleantext_test.py` (`all.sh install`, offscreen) | 8 | no font family named in the code; crisp text, the flyout's menus and the settings window take the "ui" font role (stand-in roles file); jump-list names on the right-click menu keep their & as text |
| `tests/box_inner.py` (`all.sh box`, also in `place`) | 52 x 2 | protocol P1 with a stand-in taskbar holding a real text field and the focus, at 200 % and 125 % (see "Taskbar search box") |
| `tests/fit_inner.py` (`all.sh fit`, also in `place`) | 8 | a 1366 x 768 screen at 100 %: the settings window (first and smallest size), the flyout and the box panel fit |
| `tests/pageicon_test.py` (`all.sh reach`) | 7 | P2: Control Panel items' own icons from a stand-in `--list-pages`, the gear without one or with an older list |
| `tests/test_reach.py` | 113 | Settings pages, the Run box's names, hidden launchers with `X-Win10Search`, calculator answers (also the Ukrainian / Russian "of") and what is never evaluated, ranking against exact app names, degrading when the other apps' forms are missing |
| `tests/test_place.py` | 127 | the flyout's place next to the taskbar on each edge, without a Search part, auto-hide, kept inside the monitor, a second monitor (at every scale), 125 / 150 / 175 / 200 % (flush, never covering the bar), nothing usable, reading the file (library reader or its own) |
| `tests/layout_inner.py CASE` | 18 / 15 / 33 x 3 | Full / Compact (`flyout.layout`) with the real window at five screen sizes / scales (pc, fhd, hd, wuxga, short; see "Full or Compact"), incl. this PC's Full picture = the build before; in `tests/all.sh place` and `layout` |
| `tests/scale_inner.py` | 23 x 4 | the real flyout window against a stand-in taskbar at 1.25 / 1.5 / 1.75 / 2 (Qt scaled like the sign-in step), in `tests/all.sh place` |
| `tests/hidden.sh <sandbox> python3 tests/install_inner.py` | 74 | install / undo through nfua_common's installer in a fenced throwaway HOME, and the rename's move of the old folders / names and its undo |
| `tests/hidden.sh <sandbox> python3 tests/pin_inner.py [shots]` | 24 | "Pin to Start" end to end: the real start menu program resident on the private screen (throwaway HOME, its dry run), the real `--pin` / `--unpin` command, pinning while the menu is not running, a refused launcher; the launcher is the first installed of galculator / xfce4-appfinder / htop |
| `tests/hidden.sh <sandbox> python3 tests/pause_inner.py` | 20 | full-screen window, busy CPU, manual pause, restart while paused |
| `tests/hidden.sh <sandbox> tests/startmenu_inner.sh <menu file> <out>` | 12 | the start menu's search box against a sandbox searchd, and without one |
| `tests/test_explorer_hook.py` | 33 | the Explorer adapter: index answers = crawl answers, fallbacks |
| `tests/test_explorer_ui.py` | 20 | Explorer's real window code (offscreen, throwaway HOME) searching through a sandbox searchd; off switch; searchd gone |

A sandbox for the window tests: `python3 tests/gen_tree.py <dir> --files 1500` (`all.sh` makes and removes its own).
`tests/hidden.sh` is `nfua_hidden` with this app's sandbox layout (HOME and XDG folders in the sandbox, the harness's
own share folder first so the desktop portal and the keyring cannot start on the private bus).

## What uses it

| | |
|---|---|
| **Start menu** (`nfua-startmenu`) | its search box asks searchd for programs, settings and files and shows them Win7 style ("Programs", "Control Panel", "Files", then "See more results" = this flyout with the same text). No answer within 150 ms or no searchd: its own program filter, as before. Backup `win7startmenu.pre-searchd.py`. |
| **Explorer** (`nfua-explorer`) | feature "Indexed search": the search bar is answered from the index for every folder the index covers (same results as its crawl: name contains the text, `*` `?` patterns, hidden files as set in Explorer); folders that are not indexed, excluded, offline or still being indexed are crawled as before, also when searchd is not running. "Search in file contents" uses the indexed text where the location has it. Off switch: `"index_search": false` in `~/.config/win10explorer/config.json`. The code is `explorer_hook.py` here; Explorer only gained `index_search()` + 4 lines in `explorer.py` and one line in `features.py` (backups `win10explorer-backup-copydialog/*.before-index-search-2026-11-14`). |
| **Taskbar** (`nfua-taskbar`) | the magnifier next to Start is a `launcher` part in its `config.json` (`custom.search` + `"search"` in `items`); no taskbar code was changed. |
| **Autoruns Tuner** | items "Search service (searchd + indexer)" and "Search flyout (Win+S, background)" under Shell & UI. |
| **Event Viewer** | journal sources `nfua-search` and `nfua-search-indexer` (until 2026-11-20: `win10search`, `win10search-indexer`) (warnings: watch budget used up, event queue overflow, indexer restarts; errors: damaged index rebuilt, indexer keeps stopping). |

## Install / undo

`python3 install.py` builds `~/.local/bin/nfua-search` (C, 1 ms), writes the systemd user unit
`nfua-search.service` "Search index service" (enabled, `Restart=on-failure`; until 2026-11-20
`win10search.service`, which install.py stops, disables and removes, putting back what was there
before the first install), the login autostart of the hidden flyout, the launchers "Search" and "Search settings", and binds Win+S (Xfce custom command;
the shell's hotkey replay script binds it too). `install.py --taskbar-button` adds the Win10
magnifier next to Start through the taskbar's `config.json` (a `launcher` part; no taskbar code).

`python3 install.py --undo` stops and removes all of that and puts the old Win+S command and
the taskbar's item list back; settings, history and the index stay (`--undo --purge` deletes
them too). The start menu and Explorer need no undo: without searchd they use their own search.

Shared library (since 2026-11-15): the flyout's command socket and lifetime lock
(`nfua_common.instance`, `qt.instance.QtLineServer`), the installer's files and exact undo
(`nfua_common.installer`, state in `~/.config/nfua/search/install-state.json` together with this
installer's own keys), the flyout's (re)start as the user unit `nfua-search-flyout` "Search box (Win+S)" (old name
`win10search-flyout` stopped on every start; a flyout started by the login autostart or the
first Win+S hands itself to that unit too: `run.py` start_as_unit) with the
desktop session's environment (`nfua_common.restart`) and the flyout's dates (`nfua_common.fmt`)
come from `nfua_common` (found through `libpath.py`; no fallback copy). `searchd.py`,
`client.py` / `client.c`, `config.py`, `launch.py` and `crisp.py` are this app's own.
`install.py --status` also lists each installed file (installed / changed / missing).

### Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-search` (amd64) under DIR and nothing
else (no home folder, no xfconf, no taskbar config, no systemctl; `packaging/package.toml` has the
control fields and the Super+S row of the session's shortcut table): the code in
`/usr/lib/nfua/nfua-search/` (without tests, docs, `shots/`, `tools/`, the installer), the client
`/usr/bin/nfua-search` built from `client.c` with `RUN_PY=/usr/lib/nfua/nfua-search/run.py`, the
launchers "Search" and "Search settings" (its `Exec=` is the wrapper `/usr/bin/nfua-search-settings`,
which runs the installed `settings.py`), the icons, and two entries in the NFUA session's own
autostart folder `/etc/xdg/xdg-nfua/autostart/` (`OnlyShowIn=XFCE;`): `nfua-search-flyout` (the
hidden flyout) and `nfua-search-service` (`systemctl --user start nfua-search.service`). The packaged
user unit `/usr/lib/systemd/user/nfua-search.service` has **no `[Install]` section**: it is never
enabled for `default.target` (text sign-ins and the plain Xfce session do not start it; decision Q3),
only the NFUA session's entry starts it. Depends / Recommends name no Essential package (util-linux's
`ionice` is always there). The user install above (enabled unit) is unchanged. Test:
`tests/system_stage_test.py` (in `tests/all.sh install`).

## Files

| | |
|---|---|
| `searchd.py` | the service: socket, requests, supervisor of the indexer, command line |
| `indexer.py` | the worker: scans, inotify, content reading, schedule, pauses |
| `query.py` | ranking engine, history (`Usage`), calculator |
| `catalog.py` | apps (.desktop), settings pages + Windows words for them, recent files |
| `extract.py` | file kinds, text extraction, secret detection and scrubbing |
| `textutil.py` | folding, word splitting, keyboard-layout variants, edit distance |
| `config.py` | defaults, config.json, the exclusion rules (`Excluder`) |
| `db.py`, `inotify.py`, `sysmon.py`, `jlog.py` | schema, inotify binding, full-screen / CPU / mounts, journal logging |
| `client.py` | client for other programs |
| `flyout.py`, `run.py`, `client.c`, `launch.py`, `crisp.py` | the Win+S flyout, its launchers, starting things, hard-pixel text |
| `settings.py` | the Search settings window |
| `explorer_hook.py` | index-backed search thread for the Explorer clone |
| `install.py` | install, restart, status, undo |

Journal source names (Event Viewer): `nfua-search` (service), `nfua-search-indexer`, `nfua-search-flyout`
(`win10search…` until 2026-11-20).

## Limits

* Names that are not valid UTF-8 are not indexed.
* Shares are only as fresh as their last re-check (6 h light, weekly full, or "Re-check now").
* A file changed in place while searchd was not running is noticed by the nightly full
  re-check (or "Re-check now"), not by the light catch-up, which looks at folder times.
* `chmod` alone raises no event: a file made private or public is re-evaluated at the next
  full re-check.
* Content search is word-based: the word being typed counts as a beginning from 4 letters on.

## Names (rename phase 4, 2026-11-20)

New: command `nfua-search`, launchers `nfua-search.desktop` / `nfua-search-settings.desktop`, autostart
`nfua-search-flyout.desktop`, icon `nfua-search`, folders `~/.config/nfua/search`, `~/.local/share/nfua/search`,
`~/.cache/nfua/search`, sockets / lock / status `$XDG_RUNTIME_DIR/nfua-search-<uid>.*`, journal sources
`nfua-search*`, window class `nfua-search` / `nfua-search-settings`, environment `NFUA_SEARCH_*` (the old
`WIN10SEARCH_*` still read). install.py moves the old folders once (see its text: settings and history copied,
the old copy kept as `<old>.migrated-<time>`; the index renamed, no re-index) and retires the old launchers.

Since wave 2c (2026-11-21) no old name is created any more: no `win10search` command link, no `win10search`
icon, no link at the old folders or sockets, no second lock.  Old names an earlier install left are left alone (the
coordinator removes them; one that is gone is forgotten by the state file, so `--status` does not call it missing).
What stays is READING old names as a fallback: the clients try `win10search-<uid>.sock` / `-flyout-` after the new
socket, the folders fall back to `~/.config|.local/share|.cache/win10search` only while the new ones do not exist,
`WIN10SEARCH_*` variables and the `X-Win10Search=true` launcher key are still read, and the retired unit names
(`win10search.service`, `win10search-flyout`) are stopped on every start.
