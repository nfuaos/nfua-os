# nfua-sticky (Sticky Notes)

Small quick notes on the desktop for NFUA OS. Brief: `<apps>/notes/briefs/nfua-sticky.md`;
notes and hand-over: `<apps>/notes/nfua-sticky.md`.

## What it does

- **Notes**: small windows without a window-manager frame: a thin coloured strip (colour dot,
  **+** new note beside this one, **…** menu, **×** close), the text, a format bar (bold, italic,
  underline, strikethrough, bullets) and a resize grip; the edges resize too. Ctrl+B / I / U,
  Ctrl+T strike, Ctrl+Shift+L bullets, Ctrl+Z / Ctrl+Y, Ctrl+N new, Ctrl+D delete, Ctrl+W close,
  Ctrl+H notes list, Ctrl+Shift+C copy note, Ctrl+Shift+V paste as plain text. Paste keeps only
  bold / italic / underline / strike (no fonts, sizes, colours or pictures).
- **Right-click menu** on the text: Copy note (the whole note as plain text, nothing selected
  needed; a short "Copied" hint shows in the strip), Copy note with formatting (HTML + plain),
  Cut / Copy / Paste / Paste as plain text / Select all, Undo / Redo, Colour ▸, Keep on top,
  New note, Notes list, Delete note. The strip and **…** show the same menu without the text items.
- **6 colours** (yellow, green, pink, purple, blue, grey). Dark look by default (follows the
  apps setting, or `theme=light|dark`): dark body, the colour in the strip and edge; the light
  look uses pale tinted bodies. Menu: Colour, Keep on top, Delete note. The colour swatches
  (Colour menu dots, the bar in the notes list) get a ring of the same hue (darker in the light
  look, lighter in the dark one) so they stay visible on menus, hovered rows and list cards; a
  live dark / light switch re-tints the list's search glass too.
- **Never lost**: every note is its own JSON file, written atomically (fsync) 0.4 s after typing
  stops, 0.6 s after a move / resize, and at once on close, colour change, delete and quit. A
  hard crash costs at most that last pause. A file that cannot be read is left alone and
  reported. × keeps the note (it stays in the list); an empty note is not kept.
- **Notes list** (Ctrl+H, `--notes`, tray middle click): search, open (Enter / double click),
  Delete; **Recently deleted** keeps deleted notes 7 days (Restore, Delete for good asks once).
- **Tray entry** (setting `tray`, on by default): left click = New note, middle click = Notes
  list, menu: New note / Notes list / Show all notes / Quit. With it on, the process stays while
  no note is open; with it off, it quits when no note and no list is open.
- **Sign-in**: `--restore` reopens the notes that were open, at their place and size. It starts
  the fixed user unit `nfua-sticky-tray` ("Sticky Notes (tray)") through the library's restart
  helper and ends; the copy in the unit (marker `NFUA_STICKY_UNIT` or its cgroup) runs the notes.

## Command line

```
nfua-sticky                 open notes up (none open: the list; no notes at all: a new note)
nfua-sticky --new [TEXT]    a new note
nfua-sticky --notes         the notes list
nfua-sticky --restore       sign-in step (exits 0 with no tray process when 0 open notes or restore is off)
nfua-sticky --list --json   every note as JSON (read only; also from a Claude session)
nfua-sticky --status | --get KEY | --set KEY=VALUE
nfua-sticky --quit          save everything and stop (open notes come back next time)
```

Settings (`~/.config/nfua/sticky/settings.json`): `theme` (follow/light/dark), `colour` (of a new
note), `tray`, `restore`, `font_size` (px at 100 %). Everything that writes is refused from a
Claude session (any `CLAUDE*` variable), also for a socket client whose environment has one.

## Files

| file | what |
|---|---|
| `~/.local/share/nfua/sticky/notes/<id>.json` | one note (format in `nfua_sticky/store.py`) |
| `~/.config/nfua/sticky/settings.json` | settings |
| `~/.config/nfua/sticky/list-window.json` | place of the notes list |
| `$XDG_RUNTIME_DIR/nfua-sticky-<uid>.sock` | command socket (library `instance`) |

## Code

`nfua_sticky/store.py` (notes on disk, settings, gate; standard library), `ui/app.py` (the one
process: windows, tray, socket), `ui/note.py` (a note window), `ui/notes_list.py`, `ui/look.py`.
`install.py`: launcher, menu entry with New note / Notes list actions, icon, sign-in step;
`--status`, `--undo` (never touches the notes), `--system --destdir DIR` (the package, below).

## Package (NFUA OS M3)

`install.py --system --destdir DIR` stages the `nfua-sticky` package (architecture all; metadata in
`packaging/package.toml`, Depends python3, python3-nfua-common, python3-pyqt6); nothing in a home folder:

| path | what |
|---|---|
| `/usr/lib/nfua/nfua-sticky/` | the code (no tests, shots, docs, packaging or install.py); executable bit only on files that start with `#!` |
| `/usr/bin/nfua-sticky` | `exec /usr/bin/python3 /usr/lib/nfua/nfua-sticky/run.py "$@"` |
| `/usr/share/applications/nfua-sticky.desktop` | the user install's keys and actions, `Exec=nfua-sticky` |
| `/usr/share/icons/hicolor/<n>x<n>/apps/nfua-sticky.png` | the icon drawn off screen from the slot (the same bytes as the user install) |
| `/etc/xdg/xdg-nfua/autostart/nfua-sticky.desktop` | the sign-in step `nfua-sticky --restore`, NFUA session only (`OnlyShowIn=XFCE;`) |

Settings and notes folders are made at the first start. `tests/test_system_stage.py` checks the
staged tree and that the user install prints and leaves exactly what the base commit's did (record in
`tests/data/`, `--record` writes it again).

## Tests

`tests/all.sh` (through the harness only): `test_store.py`, `gui_test.py dark|light` (4K at
200 %; real right clicks, the clipboard read back by `clip_read.py` on the test screen), `test_cli.py` (processes, gate, crash, tray with a stand-in host), `install_test.sh`, `test_system_stage.py` (the package),
20 quick starts. Official run: the shell's test runner with `--test sticky --tree <apps>/nfua-sticky-dev --wait`.
