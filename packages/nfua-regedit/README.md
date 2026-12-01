# Registry Editor (`nfua-regedit`), a regedit analog

The classic regedit over this PC's **real** settings stores, mapped honestly. Python 3 + PyQt6 on
`nfua_common`; GLib / Gio (gi) for D-Bus and GVariant. Brief: the project brief in the notes repo.

## Use
    nfua-regedit                       open, or bring the open window up
    nfua-regedit --key PATH            open (or switch the open window) at a key; PATH like
                                       HKCU\Software\Xfce\xfwm4\general (HKCU / HKLM, \ or /, any case)
    nfua-regedit --query PATH [NAME]   print a key's values and subkeys (as `reg query`)
    nfua-regedit --export PATH FILE|-  export a key and everything below it
    nfua-regedit --import FILE [--dry-run] [--yes]   apply an export (old values to the journal first;
                                       rows of protected keys need --yes)
    nfua-regedit --undo [--yes]        undo the newest change not undone yet (--yes for protected keys)
    nfua-regedit --changes             the undo journal, newest first
    nfua-regedit --guards              the protected (red: critical / danger) and careful (warn) keys
    nfua-regedit --status | --do refresh | --quit

## The tree
| Key | Store | Writable |
|---|---|---|
| `HKEY_CURRENT_USER\Software\Xfce\<channel>\<property path>` | xfconf, live over D-Bus (`org.xfce.Xfconf`) | yes (guards) |
| `HKEY_CURRENT_USER\Software\dconf\<path>` | `~/.config/dconf/user`, read as a GVDB file (no `dconf` command on this PC); written through `dconf-service`'s Writer (`ca.desrt.dconf`) | yes |
| `HKEY_CURRENT_USER\Software\NFUA\<App>` | each shell app's `--status` (apps with a JSON status in the shell's `apps.toml`, each command / folder found by the library's `apps.command` / `apps.folder`, + the Explorer copy dialog); written only with the app's own `--set` | change only |
| `HKEY_LOCAL_MACHINE\SOFTWARE\Xfce` | `$XDG_CONFIG_DIRS/xfce4/xfconf/xfce-perchannel-xml` (the package defaults) | read-only |
| `HKEY_LOCAL_MACHINE\SOFTWARE\dconf` | `/etc/dconf/db/*` (none on this PC today) | read-only |

HKEY_CLASSES_ROOT, HKEY_USERS and HKEY_CURRENT_CONFIG are left out rather than faked. An xfconf
property that has a value **and** children (`/nested` = "x", `/nested/child` = 7) is a value of its
parent key and a key of its own, as regedit keeps key and value names apart. "(Default)" is always
"(value not set)": no store has a default value per key.

### Types
| Real type | Shown as |
|---|---|
| string | REG_SZ |
| double | REG_SZ, Type "REG_SZ (double)" |
| bool | REG_DWORD 0 / 1 (tooltip and edit box say it is a boolean) |
| int, uint, int16, uint16, byte | REG_DWORD (`0xfffffffb (-5)`) |
| int64, uint64 | REG_QWORD |
| array of one type (`as`, `av`) | REG_MULTI_SZ, one item per line, each line checked against the type |
| array of mixed types | REG_MULTI_SZ, read-only |
| other GVariant (dconf tuples ...) | REG_SZ "(GVariant (ii))", edited as GVariant text of that type |
| app JSON object / mixed list | REG_SZ "(JSON)", read-only |

xfconf names allow only `A-Z a-z 0-9 _ - : . , [ ] { } < >`: new names there are `New_Key_1`,
`New_Value_1` (regedit's `New Key #1` elsewhere). Settings stores keep no empty keys: a new key exists
in the window until a value is put in it.

## Window
Menus File (Import, Export, Exit; Load / Unload Hive, Network Registry, Print greyed), Edit
(Modify, Modify Binary Data greyed, New > Key / String / Binary (greyed) / DWORD / QWORD /
Multi-String / Expandable (greyed) / Boolean, Permissions greyed, Delete, Rename, Copy Key Name,
Find Ctrl+F, Find Next F3, Undo Last Change Ctrl+Z, Changes), View (Status Bar, Split, Address
Bar, Refresh F5), Favorites (Add, Remove, the list), Help (About). Address bar takes typed or pasted
paths. Rename in place (F2). Right-click menus as regedit. Status bar: path + which store.
Remembers size, split, columns, last key, favorites (`~/.config/nfua/regedit/state.json`). Follows
the shell's `apps` dark / light mode live; model B scaling.

## Safety
- **Every change goes through one path** (`registry.Registry.apply`): read-only check, guards, then
  the old and new value of every touched value are appended to the journal
  `~/.local/share/nfua/regedit/changes.jsonl` (fsync) **before** the store is written; the entry
  is then marked done or failed. Edit > Undo Last Change / `--undo` puts the old values back
  (and says when a value changed again since). Edit > Changes lists the journal.
- **Delete Key offers Export first** (the question box has an "Export first..." button); deleting
  an xfconf value that has a package default says it will go back to that default.
  **No is the default** (and has the focus) in Delete Value and Delete Key, so Enter deletes nothing
  (audit E3, 2026-11-27; `tests/gui_test.py` presses Enter and checks the value / key is still there).
  The message boxes' buttons answer real clicks and Enter again: `clicked(bool)` had been filling the
  answer with `False`, so a click on Yes / Export first did nothing (tests had called `_done()` only;
  now one delete is confirmed with a real click).
- **Guards** (`guards.py`, `--guards`), after the user's "full control with warnings" rule
  (the full-control rule in the notes repo, 2026-11-16): **no hard locks**. Protected keys show a
  **red warning** (red band, what the change does on this PC, the right tool, "Export key
  first...", No is the default):
  - *critical*, the user must also **type the value's or key's name** before Yes works: the xfwm4
    compositor (`use_compositing`), `displays`, `xsettings /Gdk/WindowScalingFactor` and `/Xft/DPI`,
    the `xfce4-session` failsafe list, dconf `scaling-factor` / `text-scaling-factor`;
  - *danger*, Yes / No: the compositor's `vblank_mode`, xfce4-power-manager's power button / dpms /
    blanking / presentation mode / inactivity keys, `keyboard-layout` XKB options, the whole
    `xfce4-keyboard-shortcuts` channel (the keyboard shortcut tool, nfua-keybinder, writes it).
  *Warned* (yellow "Are you sure?", No the default): the rest of xfce4-session,
  xfce4-power-manager, xfce4-screensaver, xfwm4 theme / wrap_windows / tile_on_move / compositor
  keys, xsettings Xft (font smoothing → `nfua-fonts`), GTK / icon theme, UI font, keyboard-layout,
  pointers, xfce4-desktop, xfce4-panel, dconf font names. Deleting or renaming
  a key takes the most severe rule anywhere inside it; Import, Undo and New Value check every row
  the same way. The model enforces it too: `Registry.apply` raises `NeedsConfirm` for a red row
  unless the caller passes `force_red` after showing the warning; the command line needs `--yes`
  (`--import FILE --yes`, `--undo --yes`) and prints the red warnings on stderr.
- **The one hard block**: HKEY_LOCAL_MACHINE (the package defaults in `/etc/xdg`, root-owned) stays
  read-only. No polkit path on purpose: those files belong to the packages (an upgrade overwrites
  them), and every one of their values can be overridden under HKEY_CURRENT_USER, which needs no root.
- **Shell apps only through their own `--set`** (validated and applied live by the app; its
  refusal text is shown); their options cannot be added, deleted or renamed.
- **No root**: no sudo / pkexec / polkit anywhere.
- **A Claude Code session never edits real values**: started with any `CLAUDE*` variable in its own
  environment (not only `CLAUDECODE`; since 2026-11-26) on the real session bus, the editor is read-only
  (title "Registry Editor (read-only)"). Only the editor's own environment counts, never a parent's, so
  the user's own window stays writable. `NFUA_REGEDIT_READONLY=1` does the same for anyone.

- **Generic texts** (wave B2, 2026-11-27): the warnings name what a key does and the tool that owns it,
  never one PC's refresh rate, cable, scale, scripts, hotkeys or layouts (`tests/test_model.py` checks
  every rule); the value marks draw with the shell's `ui` font role (`nfua_common.fonts`). Labels with
  a mnemonic have a buddy (Value name, Favorite name, Select Favorite(s)); a favorite's name keeps its
  "&" in the Favorites menu; the red warning's detail is plain text (`<Super>Tab` stays text).
  `tests/polish_test.py` also opens the window and every dialog on a 1366x768 screen at 100 %.

## Export format (File > Export, `--export`; round-trips exactly)
    NFUA Registry Editor Version 1.0
    ; comments start with ;

    [HKEY_CURRENT_USER\Software\Xfce\xfwm4\general]
    "workspace_count"=i:4
    "theme"=s:'Default'
    "names"=av:[<'one'>, <'two'>]
    "gone"=-                                     <- Import: delete this value
    [-HKEY_CURRENT_USER\Software\Xfce\scratch]   <- Import: delete this key

A value is `"NAME"=TYPE:TEXT`: NAME a JSON string, TYPE the GVariant type string (`s i u b d x t
n q y av as (ii)` ...) or `json` (app values), TEXT the GVariant / JSON text. Import shows every
change (old, new, guarded or read-only rows marked) before writing; values equal to the current
ones are skipped; the whole import is one journal entry (one Undo).

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-regedit` (architecture all) under DIR and nothing
else (no migration, no home folder; `packaging/package.toml` has the control fields): the code in
`/usr/lib/nfua/nfua-regedit/` (no tests, shots, docs, installer), `/usr/bin/nfua-regedit`, the menu entry (the
user install's keys, `Exec=nfua-regedit`) and the icon in each hicolor size, copied byte for byte from
`icons/app`. No autostart (on demand). Depends python3-pyqt6, python3-gi + gir1.2-glib-2.0 (Gio / GLib);
Recommends xfconf, dconf-service (writes to the user database) and nfua-shell (its `apps.toml` lists the shell
apps of the Applications hive). The user install (`install.py`, `--undo`, `--status`) is unchanged (checked old
vs new in one fake HOME: the same 14 files, the same bytes but the HOME path). Test:
`tests/test_system_stage.py` (step `stage` of `tests/all.sh`).

## Old names (rename to NFUA OS, phase 4 wave 1)
`wire.py` holds the names (`nfua-regedit`; folders `~/.config/nfua/regedit`,
`~/.local/share/nfua/regedit`) and finds the library ($NFUA_COMMON, $WIN10COMMON read only, the
apps folder's `nfua-common`). The old names come from the shell's transition table
(`apps.names`), so they vanish with it. Until then: the old settings and journal folders are
copied once at the start (never moved); `install.py` renames the old settings folder to
`<old>.migrated-<date>` (put back by `--undo`) and creates no old command or menu entry (wave 2c;
one still there is left to the clean-up, `--status` shows recorded ones as "old name (clean-up)",
`--undo` restores the state from before the rename); a window of the
old build (old socket) is reused; key paths with `Win10Shell` open `NFUA`; exports with the old
header import; `$WIN10REGEDIT_*` is read when `$NFUA_REGEDIT_*` is not set.

## Files
`values.py` (Val, REG_* faces, parsing), `gvdb.py` (dconf database reader), `stores.py` (xfconf,
xfconf defaults, dconf, dconf system, shell apps), `guards.py`, `registry.py` (tree, changes,
journal, find, export / import), `icons.py`, `appicon.py` + `icons/app/` (the app icon: the user's set
"Apps & Admin Tools", picture `admin-regedit`, CC0; exact PNG per size + SVG, `SOURCE.txt` = sha256 + origin; slot
`regedit.app`; installed byte for byte, `tests/appicon_test.py`), `dialogs.py`, `app.py` (window), `run.py` (CLI),
`install.py` (`~/.local/bin/nfua-regedit`, desktop entry with keywords regedit / regedit.exe,
hicolor icons; `--undo`, `--status`). Not resident, no hotkey, no autostart.

## Tests
`bash tests/all.sh` (hidden screens only). `tests/sandbox.sh` builds the stand-in machine: a
throwaway HOME under `~/.cache/nfua-regedit-test/` with **copies** of the xfconf channel files plus
a test channel with every type, read by the harness's private xfconfd on a private bus; private
system defaults (`XDG_CONFIG_DIRS`); a private `dconf-service` on that bus writing the throwaway
`~/.config/dconf/user`; stand-in app CLIs (`tests/fakeapp.py`) in a private apps.toml. Suites:
model (stores, types, guards, journal, undo, export / import, find, the Claude-session guard),
GUI dark / light / live theme switch (real dialogs answered by timers; pictures in `shots/`),
processes (CLI, single instance, hand-over), polish (1366x768 at 100 %, mnemonics, fonts by role), installer, quick starts.
