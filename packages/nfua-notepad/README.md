# Notepad for Linux

A classic Notepad rebuilt in PyQt6: same menus, dialogs, status bar and title. All text is in the shell's
ui font role (`nfua_common.fonts.family("ui")`: editor 11 pt by default, menus/dialogs 9 pt; no family is named in
the code) with no font antialiasing; menus, labels,
buttons and the status bar draw their text 1:1 in device pixels (`crisp.py`), like the editor. Light
look by default and the Explorer clone's dark colours as **View > Dark Theme**. Own icon (slot `notepad.app`, see
the icon slots below).

    nfua-notepad [file ...]      # ~/.local/bin/nfua-notepad -> notepad.py (the old command names stay as links until the final clean-up)
    some-command | nfua-notepad -         # standard input opens as an unsaved document

## Outside control (`--status`, `--get`, `--set`, `--keys`)

    nfua-notepad --keys [--json]       # the key table below (the shell's common form; --json: kind, default, limits for editors);
                                       # no window, no display, no file read or written; exit 2 for a stray word
    nfua-notepad --status              # JSON: running, pids, settings file, every setting below (read-only, <1 s, no window)
    nfua-notepad --get KEY             # one value as JSON
    nfua-notepad --set KEY=VALUE       # or: --set KEY VALUE; exit 2 + one line on stderr for an unknown key or bad value

`--set` merges into `settings.json` (atomic) and signals every running Notepad (SIGUSR1; only processes that
registered in `$XDG_RUNTIME_DIR/nfua/notepad/<pid>` with a matching start time), whose open windows follow at once
through the menus' own code (check marks included). A running window saves only the keys *it* changed, on top of the
file's current content, so it never writes an old value back. Not exposed: window geometry, find options, page setup,
last folder (state, not options).

| key | values | default | what |
|---|---|---|---|
| `wrap` | true/false | false | Format > Word Wrap |
| `statusbar` | true/false | true | View > Status Bar |
| `zoom` | 10..500 | 100 | zoom percent |
| `theme` | follow, dark, light | follow | View > Theme |
| `dark` | true/false | false | old View > Dark Theme (true = theme dark, false = follow) |
| `super` | true/false | false | View > Super User Mode |
| `restore_unsaved` | true/false | true | View > Restore Unsaved Text on Start |
| `keep_on_close` | true/false | false | View > Keep Unsaved Text When Closing |
| `font_family` | name or `default` | default (the shell's ui font role) | editor font |
| `font_style` | style name | "" | e.g. Regular, Bold |
| `font_pt` | 1..200 | 11.0 | editor font size |
| `new_eol` | lf, crlf, cr | lf | line ending of new files (applies to open untouched new documents too) |

Launcher `~/.local/share/applications/nfua-notepad.desktop` (WM class `nfua-notepad`; written by `install.py`). It's the default
for text/plain, .log, .md, .ini, README, .nfo (`~/.config/mimeapps.list`, backup in
`backup/mimeapps.list.before-notepad.bak`). Settings: `~/.config/nfua/notepad/settings.json`
(window size, font, word wrap, zoom, status bar, theme, find options, page setup). Errors:
`~/.cache/nfua/notepad/errors.log`.

## Install, names and the one-time copy (NFUA rename)

`install.py` (user space; `--status`, `--undo` = exact undo) writes the launcher `~/.local/bin/nfua-notepad`, the menu entry
`nfua-notepad.desktop` with its icons, and, until the final clean-up of the rename, makes the old command names links to the new
launcher and the old menu entry (which the file-type defaults still name) a hidden redirect. The first start of the renamed
build copies (never moves) the old settings, saved sessions and cache to `~/.config|.local/share|.cache/nfua/notepad`
(`oldnames.py`, the only place that names the old folders); the old copies stay. The shared library is found by `wire.py`
(`$NFUA_COMMON`, else the library folder next to the apps).

Icon slots (`assets/slots.json`): `notepad.app` (window icon, taskbar button, About box, menu entry) = the user's icon set
"Apps & Admin Tools", picture `app-notepad` (CC0): `icons/app/` carries the set's exact PNG per size and its SVG
(`icons/app/SOURCE.txt` = sha256 + origin of each file), `appicon.py` loads them for the window and install.py copies them
into hicolor byte for byte (16-256; `tests/appicon_test.py`).

## Package (NFUA OS M3)

`install.py --system --destdir DIR` stages the `nfua-notepad` package (architecture all; metadata in
`packaging/package.toml`, Depends python3, python3-nfua-common, python3-pyqt6); nothing in a home folder,
no default-program lines (nfua-session's `nfua-mimeapps.list` names `nfua-notepad.desktop` for text types):

| path | what |
|---|---|
| `/usr/lib/nfua/nfua-notepad/` | the code (no tests, shots, docs, packaging or install.py); executable bit only on files that start with `#!` |
| `/usr/bin/nfua-notepad` | `exec /usr/bin/python3 /usr/lib/nfua/nfua-notepad/notepad.py "$@"` |
| `/usr/share/applications/nfua-notepad.desktop` | the user install's keys (text types, New Window action), `Exec=nfua-notepad %F` |
| `/usr/share/icons/hicolor/<n>x<n>/apps/nfua-notepad.png` | the carried app icon, 16-256, byte for byte |

The settings / session / cache folders are made at the first start. `tests/test_system_stage.py` (in
`run_all.sh`) checks the staged tree and that the user install prints and leaves exactly what the base
commit's did (record in `tests/data/`, `--record` writes it again).

## Files

| file | what |
|---|---|
| `textio.py` | encoding detection, lossless decoding, the chunked line buffer, atomic save (no Qt) |
| `editor.py` | the text view: virtualised rows, device-pixel text, undo, find/replace |
| `notepad.py` | window, menus, status bar, background loading, settings, styles |
| `wire.py`, `oldnames.py`, `install.py` | library lookup, one-time copy of the old folders, the installer |
| `dialogs.py` | Find, Replace, Go To, save prompt, Page Setup, About, Open/Save As with Encoding (shell chooser + own fallback), printing |
| `tests/` | `run_all.sh` (all suites, offscreen), `bench.py`, `startup.sh` |

## Behaviour beyond the classic Notepad

* Multi-level Undo **and** Redo (Ctrl+Y / Ctrl+Shift+Z); the classic one had one undo level.
* Status bar cells are clickable: line endings (convert all, undoable), encoding (Reopen with /
  Save with encoding), zoom presets, Go To.
* Before saving, a file changed by another program since it was opened gets a warning.
* Unencodable characters on save (e.g. emoji in CP1251) ask: save as UTF-8 / replace with ? / cancel.
* Binary files open only after a warning, byte-exact. Files larger than 256 MB warn when memory is short.
* `.LOG` first line appends the time/date on open (as the classic one does).
* Mnemonic underlines show only while Alt is used.

## Super User Mode (View > Super User Mode, Ctrl+Shift+U)

One toggle (remembered) for working with code and config files:
* syntax colours (VS-style light / Dark+ dark) for Python, C/C++, C#, Java/Kotlin, JavaScript/TypeScript/QML,
  Go, Rust, Shell, PowerShell, Batch, Lua, SQL, PHP, Perl/Ruby, Dockerfile, CMake, CSS, Makefile,
  XML/HTML/SVG, JSON, YAML, INI/config/.desktop, Markdown, Diff, Log. Language from the file name,
  shebang or first line; the status bar shows it and a click picks another (or Auto-Detect);
* indent guides (the nesting "tree"), with the file's indent step detected (2/3/4 spaces or tabs);
* line numbers (gutter grows with the line count), current-line band, matching-bracket boxes.

`syntax.py` tokenizes line by line with a carried state (block comments, triple-quoted strings,
XML comments/tags, Markdown fences). States are checkpointed every 64 lines and dropped from the
first edited line on (`Buffer.dirty_from`), so painting tokenizes only what's visible; jumping far
into an unvisited huge file starts at most 1500 lines back. Lines over 4096 characters stay
uncoloured. A 50 MB Python file: mode switch 30-40 ms, typing 1.5-3 ms, PageDown/jumps ~10 ms.
Tests: `test_super_mode`, plus a fuzz proving the checkpointed state always equals a full scan.

## Session restore (unsaved text is never lost)

View menu: **Restore Unsaved Text on Start** (default on), **Keep Unsaved Text When Closing** (off;
No prompt: closing doesn't ask, the window comes back next time) and **Discard Kept Unsaved Text...**.

* Every window with unsaved changes autosaves text, path, encoding, line endings (per line),
  cursor/selection, scroll position, word wrap and Super User Mode to
  `~/.local/share/nfua/notepad/sessions/` (0700; `session.py`): 1.5 s after typing stops, at least
  every 5 s while it goes on, cursor-only changes as metadata after 3 s.
* Snapshots are zlib-compressed UTF-8 (lone surrogates kept, so raw-byte escapes survive); the new
  snapshot is fsynced before the metadata is atomically replaced; the previous generation is kept;
  metadata is checked by SHA-256 + length on restore. Damaged metadata → text restored from the
  snapshot; damaged newest snapshot → previous one; nothing complete → the readable part, marked.
* Saving or "Don't Save" removes a window's entry. On SIGTERM/SIGHUP/Ctrl+C and logout
  (`commitDataRequest`) every entry is flushed before quitting. Entries carry their process's pid +
  start time + boot id: a running Notepad's entries are never taken by another one.
* Next start: entries of crashed/killed Notepads → "Notepad didn't close properly. Restore N unsaved
  documents?" (Restore / Discard / Not Now); entries kept on close → reopened directly. Restored text
  stays unsaved (`*` title) until saved; the file's old disk stamp is kept, so saving over a file that
  changed meanwhile still asks.
* Cost on 100 MB of varied text (1.2 M lines): snapshot 15–23 ms on the GUI thread per autosave,
  then 1.1 s in the background (38 MB on disk) with no GUI stall (5 ms ticks: max 6.9 ms); typing
  during it ≤ 5.4 ms per key; restore 1.0 s in the background, exact.
* Tests: `tests/test_session.py` (real processes on the harness's private screen): SIGKILL after autosave and mid-typing,
  truncated metadata / snapshot / only snapshot, two windows + a saved third, keep-on-close, Don't
  Save / Discard / Not Now, a live owner's entry left alone, file changed on disk after restore,
  six encodings round-tripped through restore + save, 106 MB file.

## Xfce (the only desktop; first checked 2026-11-12 on a second install)

* Rendering: Xfce's `Xft.dpi` is 96 with `QT_SCREEN_SCALE_FACTORS=2`,
  but Qt still works at logical 96 dpi × 2 and the hard-pixel text uses its own sizes (compared
  pixel for pixel on the harness's private screen with both settings).
* Notepad registers with Xfce's session manager (Qt links libSM, Xfce sets `SESSION_MANAGER`).
  Fixed: a session manager's `-session <id>` restart argument was taken for two file names
  ("Cannot find the -session file"); `split_args()` hands Qt's own arguments to Qt (`--` ends
  options). Notepad asks not to be relaunched (`RestartNever`) since its own restore brings the
  unsaved text back. At logout (`commitDataRequest`) unsaved text is flushed as a "logout" entry
  and the next start asks "Restore N unsaved documents from before you logged out?"; with restore
  off it goes to `~/.cache/nfua/notepad/recovered/`. Verified with a real `xfce4-session` (throwaway
  HOME, private display + D-Bus, SaveOnExit on): Notepad got the session manager, kept the text,
  quit cleanly, and Xfce stored no relaunch for it.
* Defaults (`text/plain` … → Notepad) and the Explorer's "Edit with Notepad" work the same. Xfce
  4.20 has no "text editor" preferred-application slot to set. Xfce's own Ctrl+F3/Ctrl+F5 workspace
  keys don't clash with Notepad's F3/F5.
* Tests force `QT_QPA_PLATFORM=offscreen` and drop `DISPLAY` (both sessions export xcb + DISPLAY,
  so `setdefault` would have opened test windows on the real desktop).

## Stability

`tests/test_stability.py` (part of `run_all.sh`, ~50 s) runs every scenario as its own real Notepad
process on a private hidden screen (nfua_common harness) with `-X faulthandler` and `PYTHONDEVMODE=1`; exit code, stderr
(fatal errors, tracebacks, resource warnings, Qt object warnings) and results are checked: closing
or quitting while a 100 MB file loads (one and two windows), 40 re-opens that abandon running loads,
every save-prompt answer, a window opening while another closes, 200 open/close cycles and 300
open/edit/save cycles (RSS and thread count), every dialog cancelled, file deleted / folder removed /
disk full (1 MB tmpfs) on save, 3000 random editing commands, 30 broken/binary inputs saved back
unchanged, and SIGINT/SIGTERM/SIGHUP. Ctrl+C, SIGTERM and SIGHUP quit cleanly in ~25 ms; unsaved
documents are written to `~/.cache/nfua/notepad/recovered/` first (path printed on stderr). Loader
threads are kept referenced by the app until they report back on the GUI thread.

## Never changing a file

Every byte a codec can't decode becomes an escape character (U+DC00+byte) and is written back as
that byte. The loader re-encodes every piece while reading and compares it with the disk bytes;
if anything differed it would reopen the file as Latin-1 (always exact). Each line keeps its own
line ending (mixed files stay mixed); new lines use the file's main one. BOM/no-BOM is kept.
Saving writes `.<name>.<random>.nptmp` beside the file, fsyncs, keeps mode/owner/xattrs and
renames over the original (then fsyncs the folder). Symlinks are written through; files with
several hard links, or in folders that can't be written (NTFS read-only folders), are rewritten in
place with a backup copy in `~/.cache/nfua/notepad` until the new data is on disk. Read-only files
are refused (Access is denied -> Save As), even though a rename could replace them.

Detection: BOMs (UTF-8/16/32), UTF-16 without BOM (zero-byte pattern), NUL/control bytes -> binary,
valid UTF-8 (also "mostly UTF-8" with a few broken bytes), else the best of CP1251, KOI8-U,
CP866, CP1125 and CP1252 by Cyrillic letter frequencies, word case patterns and mixed-script
penalties (23/23 test samples, including short lines and all-caps). Open dialog has an Encoding box
(Auto-Detect or forced); Save As offers the common encodings.

Open and Save As use the shell's file chooser (`nfua_common.qt.filedialog.portal_ask`, the desktop's
FileChooser portal, where the shell's own Open / Save dialog answers): the Encoding box goes along
as a portal choice (id `encoding`, `auto` = Auto-Detect) and its answer is used. Without a portal
(or with `NFUA_COMMON_FILEDIALOG=qt`) Notepad shows its own dialog (`dialogs.FileDialog`: Qt's dialog
with the same Encoding box), because the library's Qt fallback cannot show choices. A portal that
does not hand the choice back leaves Open on Auto-Detect and Save As on the document's encoding
(the status bar's Reopen with / Save with Encoding still change it). Line endings are no dialog
choice: they stay as the file has them (status bar: convert). `dialogs.ask_file` does all of it.

## Big files and long lines

`QPlainTextEdit` was measured first (100 MB / 1.4 M lines: 3.9 s blocking load, 640 MB; one 1 MB
line: 470 ms per keystroke, 10 MB line: 5 s). So the view is custom: lines live in chunks of 1024
(`textio.Buffer`), only visible rows are laid out (`QTextLayout`, cached by text), and the file is
decoded on a background thread in 2 MB steps. Lines over 4096 characters are shown as several rows
even with Word Wrap off (breaks after a space/comma once a row has 2048+ characters, so typing in a
huge line re-lays out only one row). Text is painted 1:1 in device pixels with a pixel-sized,
fully hinted font: at 200% with antialiasing off this spaces hard-pixel glyphs evenly (Qt's own 2x
text squeezes hard-pixel fonts; same finding as Twin Commander), while menus and dialogs keep normal 2x scaling.

Measured 2026-11-11 (window 1600x1000 logical at 2x on Xvfb, `tests/bench.py`):

| file | open | typing | other |
|---|---|---|---|
| 100 MB, 1.4 M lines | 0.73 s (UI stalls <= 75 ms) | ~1 ms | +290-340 MB RSS, find miss 0.45 s, Replace All (1.1 M) 0.86 s, save 0.17 s |
| 1 MB single line | 0.1 s | 10-16 ms | PageDown 12-35 ms |
| 10 MB single line | 0.15 s | 13-20 ms | |
| 50 MB single line | 1.4 s | 110-140 ms | Python copies the whole line string per edit; usable, no freeze |

Start-up: ~157 ms from launch to a painted window with the file loaded (`tests/startup.sh`).
The desktop's platform-theme plugin (qt6ct) cost ~70 ms and isn't needed (own styles), so Notepad starts with
the generic theme and puts the variable back for programs it launches. A resident background
instance (like the Explorer's) would save ~100 ms more but keep ~70 MB loaded; not added.

## Tests

    tests/run_all.sh            # ~20 s, offscreen; [--no-big] [--no-ntfs]

* `test_system_stage.py`: the package's staged install (layout lint, wrapper, menu entry, icons, `--keys` from
  the staged copy) and the user install unchanged against the base commit's record.
* `test_buffer.py`: buffer fuzz against a reference model (300 seeds) + byte round trips of every encoding.
* `test_detect.py`: legacy encoding detection.
* `test_fonts.py`: fonts by role: a roles file picks another ui family and the application font, the editor's
  default, both style sheets and `--keys` follow it; no family named in the code.
* `test_editor.py` (1400+ checks): typing/undo grouping, navigation, word wrap row movement, segment
  boundaries, clipboard, mixed EOL editing, Find/Replace (Cyrillic, case, wrap, windows), Go To,
  save prompts, unencodable/read-only/changed-on-disk saves, atomic save (permissions, symlink, hard
  link, failed rename, read-only folder), drops, stdin, zoom, settings, printing to PDF, cancel load.
* `test_corpus.py`: 155 files (all encodings x EOLs x trailing newline, BOM-only, empty, mixed EOLs,
  invalid UTF-8, odd UTF-16, binaries, 1 MB / 20 MB lines, 105 MB file) open with the right
  encoding and save back byte-identical, in the core and through the window; repeated on an NTFS
  drive (temporary folder on a mounted NTFS drive under /run/media/<user>/, removed afterwards) incl. a read-only folder.

Visual checks run on a private Xvfb (`tests/startup.sh`, via `nfua_hidden`; `QT_SCREEN_SCALE_FACTORS=2`).
Never run Notepad without `DISPLAY` pointing at the hidden screen in tests.

## Explorer integration

Notepad appears in the Explorer's **Open with** (it reads `gio mime`). The Explorer also got an
**Edit with Notepad** item for any text-type file (scripts, configs, logs): `_notepad_edit()` in
the Explorer's `explorer.py` (backup `backup/explorer.py.before-notepad-edit.bak`). The resident
Explorer picks it up after `explorer.py --quit` / next start.


## Dark / light (shell-wide)

View > Theme: **Follow the Shell** (default) / Dark / Light. Following means the look comes from
`~/.config/nfua/shell/theme.json` (key `apps`, written only by the Settings app; no file = dark),
through `nfua_common.qt.mode.follow`; open windows change at once and keep their text, caret and
session. Dark / Light pin this program. Stored as `"theme": "follow" | "dark" | "light"` in
settings.json. An old file with `"dark": true` (View > Dark Theme changed from its default) reads as
the pin Dark; `"dark": false` or no key reads as Follow. `notepad --set dark=true|false` still works
(true = pin dark, false = follow); `--set theme=follow|dark|light` is the new key. `--status` carries
`theme` (what it shows), `theme_which: "apps"` and `theme_setting` (follow / dark / light). Test: `tests/test_theme.py`.
