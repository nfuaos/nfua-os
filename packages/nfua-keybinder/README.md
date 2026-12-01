# Key Binder (`nfua-keybinder`)

NFUA OS program: a drawn keyboard that shows every key binding of the desktop, per modifier
layer, with where each one comes from. Later versions rebind anything to anything (see the
plan in the shell's notes, `notes/nfua-keybinder.md`).

**Version 0.4 (milestone 4: the key overlay) writes**, on the user's click only, with a safety net: an automatic
backup before the first write of every run, one journal entry per change (Undo), a red warning +
15 s keep-or-revert for anything that touches input, and recovery commands that also work from a
text console. A Claude session only reads (see Safety).

## Install

```bash
python3 install.py            # ~/.local/bin/nfua-keybinder, menu entry, icon (user space, no root)
python3 install.py --status   # what it wrote
python3 install.py --undo     # removes exactly that
```

No hotkey (the user picks one), no autostart: the remap sign-in step is written by the program
itself, only while a remap exists.

## Package (NFUA OS, M3)

`install.py --system --destdir DIR` stages the package `nfua-keybinder` (architecture all) under DIR and nothing
else (no home folder, no hotkey, no autostart, nothing started; `packaging/package.toml` has the control fields):
the code in `/usr/lib/nfua/nfua-keybinder/` (no tests, docs, installer, nor the repo's own `nfua-keybinder` link to
`run.py`), the wrapper `/usr/bin/nfua-keybinder`, the menu entry (`Exec=nfua-keybinder`, the same keys as the user
install) and the 11 icon sizes (the user's pictures, byte for byte). The remap sign-in entry stays per user
(written by the program while a remap exists) and names the command found on PATH: `/usr/bin/nfua-keybinder` on
the distro. Depends python3-pyqt6, xfconf (xfconf-query) and x11-xkb-utils (setxkbmap, xkbcomp). The user install
(`install.py`, `--undo`, `--status`) is unchanged. Test: `tests/test_system_stage.py` (step `stage` of
`tests/all.sh`).

## Use

```bash
nfua-keybinder                          # the window
nfua-keybinder --layer alt --key AC02   # open on the Alt layer with the S key selected
nfua-keybinder --list                   # every binding in use, one per line
nfua-keybinder --list --all             # also the defaults that are not in use
nfua-keybinder --list --json            # everything: bindings, sources, counts, conflicts
nfua-keybinder --list --layer ctrl+alt  # one layer;  --key CAPS = one physical key
nfua-keybinder --status                 # JSON: version, counts, whether writes are allowed here
nfua-keybinder --plan "Alt+S=shell:search"   # dry run of one change (JSON)
nfua-keybinder --plan "Scroll Lock=key:Delete"
nfua-keybinder --plan-restore-all       # dry run of Restore all
```

`--plan` actions: `program:COMMAND`, `shell:ID` (ids in `data/actions.json`), `wm:ACTION`
(`data/wm-actions.json`), `key:KEYSYM` (a key -> key remap, one key without modifiers), `none`
(disabled), `default`. The plan says what the combination does now (and so would be replaced),
where it would write, notes (a raw-key watcher on the same keys keeps acting), a game warning
(a plain key without modifier), and the safety class: red + 15 s keep-or-revert for anything that
touches input (remaps, Ctrl+Alt+Delete, Alt+Tab, the power key, Super, Ctrl / Shift / Alt, Enter,
Esc, Backspace, Super+L).

Window: the modifier buttons on the left (or a click on a modifier key) choose the layer; every
key shows how many bindings it has in that layer (big number, diagonal shading in the colour of
their kinds) and in all layers (small `Σn`). Hover = the list; click = the bindings of that key
below, with a details pane (what it does, where it comes from, default or changed, conflicts).
**Change…** / **Add to this key…** open the editor: tick the modifiers, name the key, choose
Program (installed apps or a command), Shell action, Window action, Another key, Do nothing or
Default; the plan below updates as you choose. A double-click on a row is **Change…**, only when
Change is on for that row. **Restore default…** and **Restore all…** show their plan; Restore
default works on a changed Xfce shortcut and on an own key remap (the remap of that physical key
goes, even when another key gives the same symbol); a keyboard layout option (Caps Lock gives
Menu ...) belongs to the keyboard settings and is not restored here. Bindings of raw-key watchers
are changed in their own program's settings. The search box finds a key (`alt+s`) or what it does
(`terminal`). The layout buttons (`US`, `UA` ...) switch the key labels. The summary line never
widens the window (its whole text is in its tooltip), so the window fits a 1366x768 screen.
Open dialogs repaint on a Dark / Light switch; the **Overlay…** dialog names the keys of the
newest read (after **Bind a key…** applied one).

Kinds and colours: program (cyan), shell action (violet), window action (amber), key remap
(pink), disabled (grey).

## Key overlay (cheat sheet)

`nfua-keybinder --overlay` shows a see-through keyboard over the desktop with the bindings of
the modifiers you hold (hold Alt = the Alt layer); a second `--overlay` closes it. **Opt-in: no key
starts it until you bind one** (window: **Overlay…** > **Bind a key…**, or any key's editor:
Shell action "Key Binder overlay (cheat sheet)").

- Toggle mode (default): it stays until the overlay key again, or `idle_s` seconds (30) with
  no key held. Hold mode: it closes as soon as no key is held. Settings in **Overlay…**
  (`~/.config/nfua/keybinder/overlay.json`).
- It never takes input: an override-redirect, input-transparent window shown without
  activation; keys and clicks reach the window below; held keys are only READ (XQueryKeymap,
  every 60 ms while it is shown; the process exists only while shown).
- It never covers a full-screen game: not shown (exit 3) and closed at once when the active
  window is full screen, has a game launcher's game id or a Wine prefix in its process, or has a game
  window class.
- Without a compositor (this desktop's default) the window is shaped to the keys and the
  header, so the desktop shows between the keys; with one, a dimmed see-through panel.
- `--overlay-status`: JSON of the shown overlay (tests).

## Theme (dark / light)
Two looks, both in the gamer style: dark (black board, dark caps) and light (light board and
caps, dark legends). The accents (selection, bound / changed keys, kinds) keep their hue in both;
in light they are deeper so every colour used as text is at least 4.5:1 on the panels and every
outline at least 3:1 (checked in `tests/test_view.py`). Colours: `nfua_keybinder/look.py`.
- **Theme ▾** in the window: *Follow the apps setting* (default: the shell's apps mode from
  Settings > Colours, followed live), *Light* or *Dark*. Saved in `look.json` in the app's config
  folder (a Claude session only reads: there the choice lasts until the window closes).
- The key overlay and the dialogs take the same choice (the overlay never shows over a
  full-screen game, so it needs no setting of its own).
- `--status` reports `theme` (shown), `theme_setting` (follow / dark / light), `theme_which`, `theme_has_light`.

## Where bindings come from

| source | read from |
|---|---|
| Keyboard shortcuts (commands) | Xfce channel `xfce4-keyboard-shortcuts`, `/commands/custom` (or `/default` when `override` is off), through `xfconf-query`; without a session bus the channel files (`$XDG_CONFIG_DIRS`, then `$XDG_CONFIG_HOME`) |
| Window manager shortcuts | the same channel, `/xfwm4/...` |
| Keyboard map options | the X server's XKB rules names (`setxkbmap -query`, read only); the keymap is compiled offline through libxkbcommon to find what each option changes (`caps:menu`: Caps Lock gives Menu) and which key gives which keysym |
| Key watchers | resident helpers that act on raw key events (lone Super tap, raw Ctrl+Alt+Delete, Ctrl+Shift layout switch, Print watcher, the task switcher's own grab, the power button handler, NFUA Overlay's hotkeys): listed when their autostart entry exists (`data/watchers.json`). A watcher marked `planned` (a program still being built) lists its keys as planned (`~`, reserved: shown as taken on the board, noted by `--plan`, a clash is a conflict marked planned) while its command is not installed |
| Shell apps | the shell's `apps.toml` `hotkeys`: who expects a key; an expected key that is not bound shows as missing (`!`) |

Labels: shell actions from `data/actions.json`, programs from their desktop files, window
actions from `data/wm-actions.json`. Program names in this repo are NFUA names; older names a
program still has on a system come from the library's legacy table.

## Writing

| what | how it is written |
|---|---|
| program, shell action, disable | `xfconf-query -c xfce4-keyboard-shortcuts -p /commands/custom/<keys> -n -t string -s …` (a shell action is written with the command that exists NOW: the library's `apps.command`, else the NFUA name or its older name on PATH / `~/.local/bin`; the plan says when it is the older name) |
| window action | the same under `/xfwm4/custom/<keys>`; a command on the same keys is removed (and the other way round) |
| default | the default's value copied into the own list (Xfce uses only the own list while `override` is on); an own addition without a default is removed |
| key -> key remap | `~/.config/nfua/keybinder/remaps.json` + `xkb/symbols/nfua-keybinder`, loaded with `setxkbmap -print` of exactly the names in use (every option kept: `caps:menu`, `compose:menu` …) + `xkbcomp`; the root's rules names are not changed |
| Restore all | both own lists = their defaults (`override` on); remaps and key watchers are not touched |

When an own list is off (`override` false), the first write copies the defaults in and switches it
on, as Xfce's own dialog does.

**Journal** `~/.config/nfua/keybinder/changes.jsonl`: one entry per change, with every property's
value before and after; `--changes`, `--undo [ID]` (an undo is a new entry), `--changed-keys` (what
Key Binder changed, net of undos: for scripts that replay an old hotkey list).
**Backups** `~/.config/nfua/keybinder/backups/<time>.json`: before the first write of each run of
the program, everything it may touch (both own shortcut lists, `setxkbmap -query`, the remaps);
`--backups`, `--restore-backup FILE`. **Profiles**: `--export FILE` / `--import FILE` (the same
format; a profile with anything outside the shortcut lists is refused).

**Remaps at sign-in.** The login's keyboard setup loads layouts and options with `setxkbmap`,
and a keyboard plugged in later makes the layout guard run it again; both drop a keymap loaded
with `xkbcomp`. So a remap adds the autostart entry `~/.config/autostart/nfua-keybinder-remaps.desktop`
(`nfua-keybinder --apply-remaps --after-login`): it waits until no keyboard setup step of the
session runs, loads the remaps on top of the names then in use, checks them after 3 s and loads
them once more if they were dropped. Without remaps the entry is removed.

## Safety

- **Full control with warnings**: the user may change every key. Red warning + 15 s
  keep-or-revert (default: revert) for key remaps, Restore all, imports and the keys that touch
  input (Ctrl+Alt+Delete, Alt+Tab, the power key, Super, Ctrl / Shift / Alt, Enter, Esc,
  Backspace, Super+L). A failing write puts back what it already did.
- **Claude sessions only read**: every write asks `nfua_keybinder/gate.py`. With any `CLAUDE*`
  variable it is refused unless every target is a stand-in (a private session bus, a hidden X
  server :100+, a config folder outside the real one), which is what the tests use.
  `--status` shows `writes_allowed`.
- **Recovery**:
  - in the window: Undo; or `nfua-keybinder --undo`, `--restore-backup <file>` (`--backups`).
  - a remap made the keyboard unusable: wait 15 s (the change undoes itself), or from a
    terminal `nfua-keybinder --reset-remaps`.
  - from a text console (Ctrl+Alt+F3, sign in):
    `DISPLAY=:0 XAUTHORITY=~/.Xauthority nfua-keybinder --reset-remaps` (loads the plain keymap
    of the names in use at once), or with no X at all:
    `rm ~/.config/nfua/keybinder/remaps.json ~/.config/autostart/nfua-keybinder-remaps.desktop`
    and sign in again (the remaps are only ever loaded by that sign-in step).
  - a shortcut list went wrong: `nfua-keybinder --restore-backup "$(nfua-keybinder --backups | head -1)"`
    (the oldest backup) or Xfce's own Keyboard settings > Application Shortcuts > Reset.

## Tests

Only through the shell harness: `nfua-shell --test keybinder` (a work tree:
`--tree <apps>/nfua-keybinder-dev --wait`). `tests/all.sh`, one log line per step: `model`
(readers on stand-in files, no screen), `view` (the window offscreen at 2x), `hidden` (live
readers on a hidden screen with a private xfconfd, screen shot), `write` (every writer, the
journal, undo, backups, profiles, remaps with xkbcomp, the sign-in step, --reset-remaps, the
window's confirm / keep-or-revert flow and the gate, all on the private xfconfd + hidden X
server), `overlay-unit` (offscreen) and `overlay` (hidden screen: no focus taken, clicks and keys
reach the window below, layer of held keys, toggle, hold, idle end, full-screen and game-id
guards, shot), `theme` (hidden screen: the window and the overlay in dark and light, following
the apps mode and pinned, pixel checks on the shots, `--status`), `install` (install.py in a throwaway home with the installer's fence), `realstate` (the real shortcut files, Key Binder's real files and the real keyboard map
are unchanged; read only). Shots go to `~/.cache/nfua-keybinder-test/shots/<time>`.

## Icon slots

`assets/slots.json`: `keybinder.app` (window icon, launcher, menu entry) = the user's pick of
2026-11-20, set "Control Panel", picture `cp-keyboard` (source `Control Panel/cp-keyboard`). The files
are copied as they are into `icons/app/` (`png-full/cp-keyboard_<size>.png` for 16 20 24 32 40 48 64
96 128 192 256, `svg/cp-keyboard.svg`; sha256 in `icons/app/SOURCE.txt`). `install.py` installs
exactly these bytes per hicolor size (nothing drawn); the window icon comes from the same slot.

## Files

`run.py` (+ `nfua-keybinder` link) · `nfua_keybinder/`: `cli.py`, `app.py` (window), `view.py`
(keyboard drawing), `keyboard.py` (geometry), `readers.py`, `xkb.py`, `catalog.py`, `combo.py`,
`model.py`, `names.py`, `gate.py`, `lib.py`, `plan.py` (dry runs), `editor.py` (editor, plan + keep-or-revert dialogs), `apply.py` (plan -> writes,
backup, undo), `store.py` (xfconf, own files), `xkbapply.py` (remaps), `journal.py`, `overlay.py` + `overlay_app.py` (the key overlay) · `data/` · `assets/` · `tests/`.
