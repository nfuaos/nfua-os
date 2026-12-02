# nfua_common: shared plumbing of the NFUA OS shell apps

One implementation of the code every shell app in `<apps>` wrote for itself: single instance
and command socket, `--status / --get / --set`, clean restart as a systemd unit, settings files,
window place memory, raising a window, scaling and hard-pixel text, the dark colours, the tray
icon, install helpers, and the hidden-screen test harness.

Python 3 standard library for the neutral parts; PyQt6 and GTK 3 (GLib) parts are separate.
Version `0.1.3`, API 1 (changes since 0.1.0 at the end). Local git repo, never pushed. Not resident, no hotkey, no autostart.

| file | what |
|---|---|
| `SURVEY.md`, `survey/` | what was found in the 19 projects (2026-11-14) |
| `DIFFERENCES.md` | where the existing copies disagree and what the library does: the risky spots |
| `ADOPTION.md` | order, per-app steps, the message for each app's chat |
| `tests/all.sh` | all tests (385 checks, about 30 s), hidden screen / offscreen only |

## The move to NFUA OS (0.2.0)

Since 0.2.0 the library is `nfua_common` (folder `nfua-common` after the live switch; until then
it is still the old folder name). The old package name is a **temporary alias package** in the
same folder: `import <old name>.X` gives the very module object `nfua_common.X`, its `hidden.sh`
keeps the old harness functions and variables, and the old script paths run the new files. Apps
keep working unchanged and move one at a time; the alias goes away in phase 4 of the rename
(brief: `<apps>/notes/briefs/nfua-rebrand.md`).

Every old name lives in ONE place: `legacy-names.txt` inside the alias package, read by
`nfua_common.legacy` (which finds it without naming the alias). So `nfua_common` itself passes
the brand check, and when the alias package is deleted, every transition rule goes with it.

| new | what | old name kept by the alias |
|---|---|---|
| `nfua_common.X` | every module | the old package name |
| `nfua_hidden`, `nfua_offscreen`, `nfua_noscreen`, `nfua_check`, `nfua_count`, `nfua_summary`, `nfua_key` ... | bash harness | the old prefix (same functions) |
| `NFUA_COMMON`, `NFUA_COMMON_RESTART_TEST`, `NFUA_SHELL_THEME`, `NFUA_SHELL_REGION`, `NFUA_HIDDEN_DISPLAY`, `NFUA_TEST_*` ... | environment | the old variable (table, kind `env`) |
| `~/.config/nfua/shell/` (theme.json, region.json, scale.json, fonts.json, font-roles.json) | shell-wide settings | the old shell folder is used **until the new one exists** |
| `nfua-fonts`, `nfua-scale-signin`, `nfua-common` | commands | `install-library.py` (`install.py` until 0.2.31) installs these names; no old names since 0.2.31 |
| window theme `NFUA` (0.2.9; old names in the legacy table) | sign-in scale step | the old theme family is kept while it is the current one |
| `io.github.nfuaos.<Name>1` | D-Bus / polkit (`nfua_common.dbus`) | `dbus.all_bus_names()` adds the old prefix |

Environment rule (`legacy.getenv`): the new name, else an old one. When both are set and differ,
a process that imported the alias takes the old one (an app not moved yet changes only old names
in its tests), any other process the new one. Names a harness mirrored (both equal at import)
are tracked: the one changed later counts. Harnesses called through the old functions give
children both names (`$NFUA_LEGACY_MIRROR=1`); the new functions give only the new names.

New in 0.2.0:

- **`paths`**: `config_dir(app)` = `~/.config/nfua/<app>`, `data_dir`, `cache_dir`, `state_dir`,
  `runtime_dir` (`create=True` makes it 0700), `shell_file(name)` for the library's shell-wide
  files, and **`migrate(app, old)`**: once, at the app's start, copies the old folder (or file) to
  the new place: copy, never move, made under a temporary name and renamed into place, marked
  with `.migrated-from`; returns `{"done", "why": copied | new exists | no old | same}`.
- **`fonts` roles**: code asks `fonts.family("ui" | "mono" | "serif" | "symbol")` and never names
  a family. The choice: `font-roles.json` in the shell folder, else the desktop's xsettings font
  (this PC: Arial 10 for ui). Order: the chosen family if installed, else its free metric twin
  (`data/font-twins.txt`), else the role's free default (Liberation Sans / Mono / Serif), else
  fontconfig's generic answer. `fonts.resolve(role)` says which step gave it.
- **`assets`**: icons by slot name from a manifest (one `assets/slots.json` per app, plus the
  library's shared `data/slots.json` for the symbol glyphs). `Manifest.resolve(slot, size)`:
  the user's source folder, else the current picture, else the free fallback (Fluent UI System
  Icons, MIT, in `data/fluent/` with `SOURCE.txt`: commit, sizes, sha256; loaded only from there,
  into the drawing process, never installed), else "none". `python3 -m nfua_common.assets --list / --check /
  --resolve`. Qt face: `nfua_common.qt.assets.pixmap(resolved, size, colour, ratio)` / `icon()`.
  A source is `"<set>/<name>"` or a file, relative to the source roots: `$NFUA_ASSETS_DIR` (the
  user's concepts folder while choosing; read only), `~/.local/share/nfua/assets` (the assets
  repo, installed), `/usr/share/nfua/assets` (packaged). The lookup only picks the format of
  the named icon (the size's PNG, the SVG; `svg-tintable/` for a tinted slot), never an icon,
  set, style or logo variant. Tinted slots take a look colour: a role of `theme.named()`
  (`"text"`, `"accent"` ...) or `"#rrggbb"`; `currentColor` SVGs get it written in.
- **`brand.OS_NAME`** = "NFUA OS", `OS_LONG_NAME` = "NoobFromUA OS", `EDITIONS` (branding guide).
- **`dbus`**: `bus_name("Firewall")` = `io.github.nfuaos.Firewall1`, `object_path`, `interface`,
  `polkit_action`, `all_bus_names` (old prefix during the move).
- **`brand`**: the brand check (`nfua-shell --brand-check` calls it): `data/brand-banned.txt`
  (banned words in word parts, allow-list, per-file allowances, known third-party file hashes);
  `python3 -m nfua_common.brand [--json] [--under DIR] [--only brand|personal] REPO...`.
  Its `[personal]` part, reported apart (`rep["personal"]`, `personal_counts`), holds no
  personal value itself: the machine's home path, host name and user name (whole word) come
  from the running machine (`brand.machine_rules()`; generic names like `user` are left out),
  the tracked file adds only generic rules (192.168 addresses, precise coordinates), and the
  user's LOCAL untracked file (`--personal-file` prints its path: `brand-personal.txt` in the
  shell's config folder, i.e. `$XDG_CONFIG_HOME/nfua/shell/`, else `~/.config/nfua/shell/`, or
  `$NFUA_BRAND_PERSONAL`; same format) adds other hosts and servers, own labels, the user's own
  `[personal-allow]` / `[allow-file]` exceptions and e-mail addresses listed ONLY as sha256
  (found addresses are hashed and compared; a listed one shows as `<e-mail>` in every report).
  The local file is parsed on its own and merged after the tracked list (0.2.39). A missing one
  is fine: the check runs on the tracked list and says so (`rep["local_rules"]["state"]` =
  `absent`, header line `local rules: ... (absent: ...)`); a bad line in either file is
  reported (`rep["rule_problems"]`, `bad rule line (skipped): ...`) and skipped, never fatal.
  The tracked `[personal-allow]` holds only generic exceptions (the RFC 1918 range); the OS's
  own long name (`OS_LONG_NAME`) is built in (`brand.OWN_NAME_ALLOW`). `TERM *` in
  `[allow-file]` never covers personal labels. Tests and docs use neutral stand-ins (`jdoe`,
  `alice`, `192.0.2.x`); `tests/test_nfua.py` checks every tracked file against this machine's
  home / host / user plus, when `$NFUA_BRAND_PRIVATE_LIST` names a rules file outside the repo,
  its `[personal]` rules.
- **`legacy.apps_dir()`**: `<apps>` in these docs = the folder that holds the shell's project
  folders: `$NFUA_APPS_DIR`, else the folder the library's own checkout sits in. Nothing in
  the library names a user, a home folder or a folder layout of one PC.
- **Hidden harness power stand-ins**: the generic power commands plus every executable named
  `reboot-*`, `shutdown-*`, `poweroff-*`, `halt-*`, `suspend-*`, `hibernate-*` on the real PATH
  or in `~/.local/bin` (`hidden.power_commands()`): a user's own restart-to-other-OS or
  countdown helper is stood in for without being named.

## Finding the library (the ONE way)

Put these lines before the first `nfua_common` import of every program file that is started
directly (`run.py`, the main script, a test):

```python
import os, pwd, sys
sys.path.insert(0, os.environ.get("NFUA_COMMON") or
                os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "Claude", "nfua-common"))
from nfua_common import instance          # for example
```

An app with several started files may keep these lines in ONE small module of its own (the
Settings app's `wire.py`: path lines, socket path, key table) and import that first from each
entry file. That is the same way, written once per app; the module must stay free of toolkit
imports so a light `run.py` can load it.

Installed system (0.2.15): when that folder does not exist (an NFUA OS install), the same lines
import the packaged library from dist-packages, and its apps folder is `/usr/lib/nfua`.

Bash suites source the harness the same way:

```bash
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
```

Why this and not a `.pth` file or a link in the user site-packages:

- The folder is found from the **password database, not `$HOME`**, so it works inside test
  sandboxes with a throwaway HOME, with an empty environment (`env -i`), with `python3 -I`, for
  the system python the autostarted apps use, and at a fresh login. All of that is tested.
- A user site-packages folder is per Python version (`python3.14`) and is not seen with a
  private HOME; a system-wide `.pth` needs sudo and is outside the nightly backup.
- `<apps>` is what the nightly backup and the backup clone already carry; nothing is installed
  anywhere else, so there is nothing to re-create after a restore.
- `NFUA_COMMON` points a program at another copy (a scratch copy, a test of a new version).
  The hidden harness sets it (and `PYTHONPATH`) for everything it runs.

Until the live switch renames the folder, an app that already moved sets `NFUA_COMMON` (its
harness does) or relies on the coordinator's link `<apps>/nfua-common` (proposed with 0.2.0;
not made by the library chat). Apps not moved yet keep their old lines unchanged.

If the folder is missing the import fails with Python's own `ModuleNotFoundError: No module named
'nfua_common'`: clear enough, and an app must not half-work without its plumbing. An app that
needs a newer library says so itself: `nfua_common.require(api=1, version="0.2.0")` exits with
one line.

## Modules

Nothing is imported until asked for: `import nfua_common` loads one small file. Every module is
independent of the others except where noted.

### Neutral (standard library only; usable from the GTK taskbar and from light `run.py` files)

| module | what | main calls |
|---|---|---|
| `instance` | single instance + command socket | `socket_path(app, per_display=False)`, `lock(app)` / `lock_pid(app)` (lifetime lock; the probe never blocks a start, 0.1.13), `ask(path, line)` → `None` nobody / `""` no answer / reply, `deliver(path, line, wait=10)` (exactly once; busy vs hung), `hand_over(path, line, wait)`, `lock(app, display=None)` (0.2.38: also the display gate, see "Waiting for the display at a start"), `lock_pid(app)`, `Later(limit)` (deferred reply), `LineServer`, `SelectLineServer` |
| `cli` | `--status / --get / --set / --do` | key kinds `Bool Int Num Word Text Names Custom ReadOnly Action`, exit codes `OK` 0 / `REFUSED` 1 / `USAGE` 2, `run_hooks(args, app, keys, sock, cfg)` (front end; `--set K1=V1 K2=V2` all or nothing), `serve_hook(line, keys, settings, apply, state)` (in the app), `parse`, `effective`, `markdown_table` |
| `config` | JSON settings | `path(app, name)`, `read`, `atomic_write`, `merge_write(path, changes, replace_broken=False)`, `Config(path, defaults)` with `.data .error .change() .set() .changed_on_disk() .reload()`; for apps that save a whole state: `baseline(file, own)`, `save_changes(path, now, since, nested=…)`, `leaves`, `diff` |
| `restart` | clean (re)start, launching programs | `launch(argv)`, `session_env()`, `clean_env()`, `start_unit(argv, unit, ...)`, `stop_unit`, `restart(argv, unit, quit, alive, ready)`, `start_detached`; test mode: `test_calls()` |
| `scale` | desktop scale | `child_env()` (environment for started programs), `original_env()`, `desktop_scale()`, `app_scale(app)` (starts no program unless `ask_xfconf=True`), `from_xfconf()` (window scaling factor x /Xft/DPI / 96, 0.2.37), `qt_scaling_off(app)`, `Metrics(scale).px()` |
| `theme` | colours and metrics | `DARK`, `LIGHT`, `METRICS`, `style_sheet(...)` (model A) / `style_sheet(scale=2, font_px=12)` (model B), `scaled(factor)`, `menu_qss` …; the shell-wide dark / light mode: `mode(which)`, `colours_now`, `named`, `on_change`, `status_fields` (0.1.18) |
| `fmt` | numbers, sizes, dates and times in the shell-wide regional format (house rule; [REGION.md](REGION.md)) | `num(v, decimals)`, `size(bytes)`, `size_kb`, `byte_count`, `rate(bytes_per_s, bits=False)`, `percent`, `date(t, long=False)`, `time(t, long=False)`, `datetime(t, long=False)`, `strftime(pattern, t)`, `first_weekday()`, `twelve_hour()`, `am_pm()` (0.2.7), `region()`, `on_change(cb)`, `Region(numbers, dates, clock, week_start)`; Settings only: `set_region(numbers, dates, clock, week_start)`, `set_clock`, `set_week_start`, `locales()` |
| `winstate` | window place arithmetic | `parse`, `pack`, `to_list`, `fit(stored, screens, min_size, default)`, `clamp` |
| `x11` | X11 by ctypes | `activate(xid)`, `active_window()`, `wm_running()`, `compositor_running()`, `XWins`, `cached_wins()`, `close_cached_wins()`; waiting for the display at a start (0.2.38): `wait_for_display(display=None, timeout=8.0, interval=0.25)` → bool, `require_display(app, tries=None, pause=None)` (exit 75 when it never answers; 0.2.40: the server must accept our cookie, the 75s in a row are bounded: exit 0 at the (TRIES + 2)th), `retry_settings(app)`, `failures(app)` / `clear_failures(app)` / `fails_path(app)`, `probe(display, timeout, setup=True)`, `parse_display(name)`, `start_gate(app)` (called by `instance.lock`), `EX_TEMPFAIL`, `last_problem` |
| `embed` | the command-line half of embedding in Computer Management (0.1.26) | `parse(argv)` → `Spec(slot, top)` or None (removes `--embed-into` / `--embed-top`) |
| `protected` | the processes no shell tool may end (0.1.28; the list is `data/protected.txt`) | `names()`, `matches(comm, argv)`, `is_protected(pid)`, `python3 -m nfua_common.protected --json` |
| `apps` | finding another app's folder and command during the rename (0.2.1) | `folder(new)`, `command(new)`, `run_args(new, *args)`, `table()`, `names(new, kind)` |
| `keys` | sending keys to the user's own desktop (0.2.2; XTest, never xdotool) | `paste()`, `type_text(text)`, `activate(window, timeout)`, `repair()`, `check()`, recorder `$NFUA_KEYS_RECORD` + `recorded(path)` |
| `i18n` | translations (0.2.9): a gettext domain per app, the user's language, tools | `domain(app, base=)` -> `.gettext` / `.ngettext` / `.pgettext` / `.npgettext`, `N_`, `languages()`, `language()`, `direction()`; `python3 -m nfua_common.i18n extract|compile|check APPDIR` |
| `qt.i18n` | the app's catalog behind `tr()` and Qt's own texts (0.2.9) | `install(app, domain)`, `GettextTranslator` |
| `gpu` | graphics cards (0.2.10; the GPU sweep's proposal): cards, kind, the hybrid rule, fdinfo per process, sysfs numbers per driver, encoders; stand-ins `testing.gpu` | `cards()`, `usable()`, `kind()`, `display_card()`, `games_card()`, `render_card(cs, pid)`, `fdinfo(pid)`, `Sampler()`, `numbers(card)`, `render_numbers(pid=, nvidia=)`, `encode_card()`, `encoder(card)`, `parse_dri_prime()`, `normal_bus_id()`, `dash()`, `connectors(env, card)` → `[(name, type)]`, `pci_parent(env, slot)` (0.2.37) |
| `hw` | what this computer has (0.2.8): optional tools, machine kind, CPU topology, displays, backlight, battery, sensors, PCI GPUs; `$NFUA_SYSROOT` for tests | `tool(name)`, `tools()`, `machine()`, `cpu()`, `cpu_split(n)`, `displays()`, `mixed_refresh()`, `backlights()`, `batteries()`, `on_ac()`, `sensors()`, `gpus_pci()`, `bluetooth_adapters(root="")` → `{"working", "no_driver", "not_started"}` (0.2.37), `summary()`; `python3 -m nfua_common.hw [--json]` |
| `cpanel` | the Control Panel tree (one path per page, `data/cpanel.json`) and the address bar's logic, no toolkit (0.2.3) | `path(id)`, `children(id)`, `find(text)`, `command(text)`, `argv(id)`, `open_place(id)`, `up(loc)`, `Location`, `History` |
| `homescan` | report code that takes the home from the password database or a fixed user name (0.2.2; for the doctor) | `scan(folders)`, `scan_text(text)`, `projects()`; `python3 -m nfua_common.homescan [--json] [--all] [DIR...]` |
| `airplane` | the shell's one Airplane mode (0.2.34; Action Center, taskbar flyout and Network Settings call it): rfkill + NetworkManager, back as they were, one snapshot `~/.local/share/nfua/shell/airplane.json` | `state(sysfs=, nm=)` → True / False / None, `on(...)` / `off(...)` → result dict, `set_mode(want, ...)`, `radios(sysfs=)`, `snapshot_path(data_dir=)`, `load()`, `adopt(old=, data_dir=)`, `Nmcli(run)`, `default_run(argv, timeout)`, `kernel_handles_key(path=None)` (the kernel toggles the radios on the airplane key itself, 0.2.37); injection `sysfs= run= nm= bluez= data_dir= old=` |
| `cpu` | instruction sets of the processor (0.2.37; from System Information + Programs and Features) | `flags(root="/")` → set of the flags every processor shares, or None (unknown), `x86_level(flags)` → 0-4, `has(flags, name)`, `level_flags(n)`, `LEVELS` |
| `elf` | what an ELF program file is marked as needing (0.2.37; from Programs and Features) | `isa_needed(path)` → 1-4 (the GNU property note "x86 ISA needed") or None |
| `input` | pointer devices (0.2.37; from the volume / brightness indicator) | `touchpads(xinput="xinput")` → `[{"id", "name", "enabled", "floating"}]` (also switched-off ones), `xf_pointer_name(name)`, `touchpad_present(udev_dir=None)`, `Error` |
| `paths` | XDG app folders, one-time migration, test home guard, and packaged test-switch guard | `config_dir`, `data_dir`, `cache_dir`, `state_dir`, `runtime_dir`, `shell_dir`, `shell_file`, `migrate`, `retire`, `unretire`, `helper_path`, `in_test`, `is_packaged_entry(entry=None)`, `allow_test_switches(environ=None, entry=None)`, `test_env(name, default="", environ=None, entry=None)` (0.2.53: entries resolving under `/usr/` never honour test switches) |
| `lockwatch` | session-lock detection and logind / LockScreen watcher (0.2.51, cached `is_locked()` 0.2.53) | `is_session_locked(...)`, `LockWatch(on_lock, on_unlock=None, ...)` with `.locked` / `.is_locked()` (seeded once at startup from marker + `LockedHint`, updated by signals, zero subprocesses per call) |
| `gameactive` | shared fullscreen-window and Game Mode active detection (0.2.53, zero subprocesses) | `is_game_mode_active(environ=None, state_file=None)`, `active_window_fullscreen(display=None, exclude_classes=None)`, `is_game_in_front(..., max_age=0.25)`, `is_active(...)`, `gamemode_state_path(...)`, `clear_cache()`, `close()` |
| `automation` | the agent-session guard (0.2.42, Q7 / K5): the ONE check that a program runs from an AI agent session; the marker variables and the label of the messages are data (`data/automation.txt`), never spelled in code; same behaviour and messages as before | `in_environ(env)`, `keys(env)`, `env_keys(raw_bytes)`, `in_tree(pid, stop_pid=1, proc="/proc", max_depth=128)` → pid / -1 (fail closed) / None (the root helpers' walk), `session_problem(environ, euid, proc, pid)`, `refuse(app)` → `Refused` (exit 3); old names kept: `installer.claude_session_problem`, `installer.refuse_claude_session`, `installer.ClaudeSessionRefused` |
| `session` | what kind of session this is (0.2.42, K4) | `is_live(environ=None, cmdline_text=None)` (`boot=casper` on /proc/cmdline; `$NFUA_SYSROOT` for tests), `cmdline()` |
| `packaging` | packaging checks (0.2.42): the K2 `packaging/package.toml` template + validator, the K1 lint of a staged tree | `TEMPLATE`, `WIRE_TEMPLATE`, `load(path)` / `validate(data)` → (filled, problems, warnings), `check_repo(repo)`, `resolve_version(repo_dir, data)`, `hotkey_id(key)`, `stage_report(dest, arch)`, `stage_problems(dest, arch)`; `python3 -m nfua_common.packaging check REPO \| stage-check DIR [--arch all\|amd64] \| template` |
| `installer` | install + exact undo | `Installer(app)` with `.launcher .link .desktop_entry .autostart .icon_file .xfce_hotkey .finish .status .hotkey_status .undo` (0.2.40: `.autostart` keeps the replaced entry's `Hidden` / `X-GNOME-Autostart-enabled` / `X-XFCE-Autostart-Override` lines: the user's on / off choice survives a reinstall), `desktop_keys(path, keys)`, `main_flags`, `exit_code`; staged system install `Stage(app, destdir)` (0.2.15; K1 extensions 0.2.42: `.autostart` → `/etc/xdg/xdg-nfua/autostart` with `OnlyShowIn=XFCE;`, `.helper`, `.helper_path`, `.dbus_system_service`, `.dbus_session_service` (0.2.43: `systemd_service=` → `SystemdService=`), `.dbus_policy`, `.polkit`, `.system_unit`, `.user_unit`, `.system_defaults`, `.conffiles()`, `.scratch`, `.build_env`, `.build`, `.cc`, `.add_built`, `.finish`; 0.2.43: `.link(path, target)` relative links inside DESTDIR, `.code()` skips a worktree's `.git` file and the top-level `packaging/`) |

### PyQt6 (`nfua_common.qt`)

| module | what | main calls |
|---|---|---|
| `qt.instance` | the socket server on Qt's loop | `QtLineServer(path, handler, parent)` |
| `qt.config` | outside-change watcher | `ConfigWatcher(cfg, on_change)` |
| `qt.crisp` | hard-pixel text with Qt scaling on | `ui_font`, `px_font`, `device_font`, `draw_text`, `text_width`, `line_height`, `elide`, `wrap`, `grey_levels` |
| `qt.widgets` | small helpers | `plain_platform_theme()`, `dark_palette()`, `raise_window(win)`, `png_bytes(icon, size)`, `offscreen_gui_app()`, `region_numbers(spin_box)`, `region_locale()` |
| `qt.accesskeys` | access-key underlines only while Alt is held or menus are used by keyboard (house rule) | `install(app)`, `Style`, `shown()`, `flags(f)`, `plain(text)` |
| `qt.mode` | dark / light mode for Qt | `palette(which)`, `qcolors(which)`, `follow(app, restyle, which)` (0.1.18), `follow(..., pin=)` for the app's own switch (0.1.20) |
| `qt.marks` | tick and radio dot pictures | `for_sheet(c, size, form)` (0.1.21), `files(size, colour)`, `image(name, size, colour)` (0.1.20) |
| `qt.leave` | the end of the process | `leave(rc, threads=…)`, `at_exit(fn)`, `quit_loop(rc)` (ends the loop for sure, also embedded, 0.1.26), `shutdown(rc)` (tests, via `testing.qt_exit`) |
| `qt.cpanel` | the Control Panel navigation bar (0.2.3): back / forward / recent / up, crumbs with drop-downs, typed path or command, search, refresh | `NavBar(page, on_navigate=, on_search=, on_refresh=)`, `.go(place, extra)`, `.restyle(mode)` |
| `qt.signals` | quit at once on SIGTERM / SIGINT / SIGHUP while the loop sleeps (0.2.5) | `quit_on_signals(app, callback, signals=)` (also `nfua_common.qt.quit_on_signals`), `.off()`, `.fired` |
| `qt` (package) | `spinbox_css(palette, scale=)`: spin / time / date boxes with visible arrows (0.2.6); `quit_on_signals` (0.2.5); `qround(v)`, `snap_logical(native, base, dpr, mode)` (0.2.37; plain Python, no Qt loaded) | |
| `qt.filedialog` | Open / Save / Select Folder through the file chooser portal, Qt's dialog without one (0.1.28, unused until adopted) | `open(parent, title, folder, filters, multiple=)`, `save(...)`, `folder(...)`, `ask(mode, ...)` → `Result` |
| `qt.embed` | an app's main window inside another program's window (X11; Computer Management, 0.1.26) | `attach(win, spec, command=, quit=, tree=, toolbar=, pane=)` instead of `win.show()`, `is_embedded(win)`; wire protocol in the module text |
| `qt.winstate` | window place | `restore(win, stored, default)`, `NormalTracker(win)`, `save(win, tracker)`, `keep_on_screen(win)`, `work_areas()` |
| `qt.tray` | tray icon that survives a tray restart | `TrayIcon(icon, tooltip, menu, on_click, on_middle_click)` |

### GTK 3 (`nfua_common.gtk`)

| module | what |
|---|---|
| `gtk.instance` | `GLibLineServer(path, handler)`: the socket server on the GLib main loop |

The taskbar can use every neutral module as it is (`cli`, `config`, `restart`, `x11`,
`installer`, `testing`).

### Testing (`nfua_common.testing`)

| file | what |
|---|---|
| `hidden.py` | run a command on a private Xvfb + private D-Bus + throwaway HOME (`Session` for Python, a command line for everything else); `shot(path, window=0)`: PNG of the hidden screen, from inside a session; `--scale S`: `QT_SCREEN_SCALE_FACTORS=S`, `GDK_SCALE` = whole S, `GDK_DPI_SCALE` = S / whole S at a fractional S (0.2.37, `gtk_scale_env(S)`) |
| `hidden.sh` | the bash face: `nfua_hidden`, `nfua_offscreen`, `nfua_noscreen`, `nfua_shot FILE [WINDOW]`, `nfua_key …`, `nfua_mouse …`, `nfua_check`, `nfua_count`, `nfua_summary` |
| `offscreen.py` | `setup(app)`: Qt offscreen, forced; throwaway HOME. `model="A"` (default, Qt scales by 2) or `model="B"` (Qt 1:1, factor in `$<APP>_SCALE`) |
| `mouse.py` | real mouse input, same guard: `move`, `click`, `drag`, `scroll`, `down` / `up`, `position` (device pixels); bash `nfua_mouse` |
| `keys.py` | real key presses on the harness's own hidden screen (XTest): `press("alt+d")`, `hold` / `release` / `held`, `type_text`, `layouts("us,ua")`, `group(n)`, `target(window)`; bash `nfua_key`. Refuses `:0` and every display that is not the session's Xvfb |
| `stage.py` | the staged-install test of an app's own suite (0.2.42): `run(install_py, args=(), env=None)` → `StageRun` (rc, out, err, dest, home, files, staged, home_files, real_changed, `report(arch)`, `cleanup()`), `check(t, run, arch=, must=, autostart=)`; bash: `python3 -m nfua_common.testing.stage INSTALL_PY [--arch A] [--must P]... [--autostart N]...` |
| `check.py` | `Checks`: `ok / eq / raises / section / finish` → `N passed, M failed` |
| `__init__` | `require_harness()` (first line of a test file, 0.1.23), `qt_exit(t)` (last line of a Qt test file, 0.1.26: no segfault at exit) |
| `wmcheck.py` | ready-made checks under the real window manager: `maximize_restore`, `raise_from_behind`, `save_restore` |
| `fake_sni_watcher.py` | stand-in tray host for a private bus |

## Recipes

### Single instance with a light front end

```python
# run.py (no Qt loaded when a copy already runs)
from nfua_common import instance, cli
SOCK = instance.socket_path("nfua-x")
rc = cli.run_hooks(sys.argv[1:], "nfua-x", KEYS, SOCK, config.path("nfua-x"))
if rc is not None:
    sys.exit(rc)
reply = instance.ask(SOCK, "SHOW")
if reply:            sys.exit(0)          # handed over
if reply == "":      sys.exit("nfua-x: the running copy does not answer")
import app; sys.exit(app.main())

# app.py
lock = instance.lock("nfua-x")            # keep the fd for the whole run
if lock is None:                          # another copy is starting right now
    sys.exit(0 if instance.hand_over(SOCK, "SHOW", wait=8) else 1)
def command(line, pid):
    r = cli.serve_hook(line, KEYS, settings=lambda: cfg.data, apply=apply_setting,
                       state=lambda: {"visible": win.isVisible()})
    if r is not None:      return r
    if line == "SHOW":     widgets.raise_window(win); return "OK"
    if line == "QUIT":     return "OK", app.quit          # reply first, then quit
    return "ERR unknown command"
server = QtLineServer(SOCK, command, parent=app); server.listen()
```

`apply_setting(key, value)` must be the SAME code path the app's own menu uses (apply at once
and save with `cfg.set(key, value)`).

### Zero work while idle (resident apps)

Nothing in the library ticks. The servers have no periodic timer at all: they arm ONE single
shot for the moment a silent client or an open deferred reply runs out (`next_deadline()`),
and nothing when there is neither. `ConfigWatcher`, `fmt.on_change`, `TrayIcon` and
`accesskeys` use file or bus notifications and one-shot timers only. The one exception is
asked for by name: `ConfigWatcher(..., poll_ms=N)` polls (for a file system without change
notices) and is not for resident apps.

**Measuring a resident app, and what the number means.** Read `voluntary_ctxt_switches` per
thread (`/proc/<pid>/task/*/status`) twice, some seconds apart. On the REAL desktop a
windowless Qt app is still woken by the X server: Qt itself listens on the root window, so
every window switch (`_NET_ACTIVE_WINDOW`, the stacking list), clipboard change and keyboard
state change wakes every Qt program once. The sign: the main thread and the `QXcbEventQueue`
thread show the SAME count. That is not a timer and cannot be switched off from Python. A
timer shows as main-thread wake-ups WITHOUT matching `QXcbEventQueue` ones. To measure the
app alone, run it in `nfua_hidden` on a quiet screen: it must show 0 (measured 2026-11-15:
Snip's daemon and the Photo Viewer's background copy, 0 in 10 s; `tests/hidden_idle.py` is
the pattern, with a bare Qt app as the control).

### Answering later (the reply depends on something that has not happened yet)

A handler must not wait in a nested event loop. It returns an `instance.Later`, the client
stays connected, the loop runs on, and the app answers when it knows:

```python
def handler(line, pid):
    if line == "SNIP":
        later = instance.Later(limit=2.5)                # after 2.5 s: the empty reply
        self.overlay.start(on_painted=lambda: later.reply("ok"))
        return later
    return None                                          # unknown lines: None (PING -> PONG)
```

`later.reply(text, after=None)` returns False when it came too late. The limit is exact on the
Qt and GLib servers. Return `None` for lines the handler does not know: `PING` is then answered
`PONG` (it is also when the handler gave an `ERR …` text for it; an own answer such as `OK` is
kept).

### A second start while the first copy is busy

A copy that is loading something huge takes the connection but cannot answer yet. Its request
is queued and will be done; sending it again would do it twice. `instance.deliver` sends once,
then only `PING`, and tells the cases apart (every `LineServer` answers `PING`):

```python
r = instance.deliver(SOCK, "OPEN\t" + path)          # nobody listens: None at once; busy: 10 s limit
if r is None:        ...                              # nobody there: become the instance
elif r == "":                                         # took it, silent for 10 s: hung
    print(instance.hung_text("nfua-x"), file=sys.stderr); return 1
else:                return 0                         # answered (instance.Late: was busy, done now)
```

`deliver` returns None at once when nobody listens (a cold start costs nothing). Until 0.1.13
its default was `starting=True`, which kept trying for the whole 10 s on every cold start
unless the caller passed `starting=False`; pass `starting=True` only after `instance.lock()`
failed, when a copy is known to be starting (or use `hand_over` there, as the apps do).

**A request that was taken is carried out, whatever the front end printed.** When the copy
stays silent past the limit, the front end prints "did not answer" and exits 1, but the line
is already in the copy's socket: a `--set`, a `QUIT` or a window request is done when the copy
wakes up. That cannot be taken back (nothing can be removed from another process's socket);
a script that got exit 1 from a silent copy must read the state again (`--status` / `--get`)
before it acts on "nothing was changed".

`hand_over` (for the copy that is still starting) no longer re-sends a request that was taken
either. File names travel unchanged, also when they are not valid UTF-8: pass the `str` from
`sys.argv` / `os.fsdecode`, and the handler gets the same `str`.

### Settings

```python
cfg = config.Config(config.path("nfua-x"), DEFAULTS)     # a broken file changes nothing
cfg.set("mode", "programmer")                             # writes only this key, atomically
watch = ConfigWatcher(cfg, on_change=lambda keys: win.apply_settings(keys), parent=app)
```

Never dump the whole dict at exit: save what changed (`cfg.change({...})`).

Every write (`atomic_write`, `merge_write`, `save_changes`, `Config.set / change`) ends with an
`fsync` on the caller's thread, which in a GUI app is the GUI thread. Measured in the Explorer
(Optane, 2026-11-15): 0.4 ms on a quiet system, median 5 ms and worst 13 ms while a heavy copy
was writing. Fine for a save after a click; do not save on every mouse move or scroll step
(collect and save once, a single-shot timer), and nothing in the library does.

An app that keeps one state dict and saves it as a whole (window state, last mode…) uses the
leaf-wise save, so that outside changes survive, also of a sibling inside a nested object:

```python
since = config.baseline(config.read(path), win.state())     # right after loading
...
since = config.save_changes(path, win.state(), since, nested=("programmer", "units"),
                            replace_broken=True)            # True only if that is your policy
```

`nested` names the objects that are opened into dotted keys; every other object (a geometry
dict) or list is one value. Take the baseline as shown: not the file alone (every default would
be written at the first save) and not the window's state alone (a change back to a default
would not be written over the file's value). Both mistakes were made in the proof.

A hot path that asks for a setting very often (a key handler, a paint, every clipboard event)
uses the cached reader: one `os.stat` per call, the file is read again only after it changed.

```python
if config.cached(PATH).get("sounds", True): ...       # plain dict of the file, {} when missing
gap = cfg.fresh()["tasks"]["gap"]                      # Config: defaults + file + clean hook
```

Both hand out the SAME dict until the file changes: read it, never edit it.

**What a move onto `config` / `cli` changes on disk and for the user** (say these in the move's
report; none changes what a setting means):

- A `<file>.lock` appears beside every settings file the library writes (`merge_write` locks
  on it; it is empty and stays). A `<file>.lastgood` appears beside files read through `Config`.
- A broken settings file is NOT overwritten: `--set` and `change()` refuse it ("ValueError")
  and the last good settings stay in force, unless the app says `replace_broken=True` (then the
  broken text is kept once as `<file>.broken`).
- Files are rewritten with indent 1 and a trailing newline at the first save.
- `cli.Names`: a plain string in the file counts as a list (`"a"` = one item, `"a, b"` = two),
  as on the command line; it is written back as a JSON array at the next `--set`.
- `cli.Custom`: the app's parser is called with command-line TEXT from `--set` and with the
  STORED value (list, dict, number) when the file is read (`effective()`), so it must take
  both. A parser that only takes text does not crash since 0.1.11: the stored value then counts
  as not allowed and the default is in force.
- `--get / --set / --do` exit 0 / 1 / 2 (below).

### Window place

```python
qws.restore(win, cfg.get("geometry"), default=(900, 600))   # before show(); list or dict form
track = qws.NormalTracker(win)                              # the un-maximized place, right under xfwm4
g = qws.save(win, track)                                    # {"x","y","w","h","max"}; winstate.to_list(g) = old form
```

A suite that runs with `--no-wm` never sees xfwm4, so `NormalTracker` and `raise_window` are
not exercised by it. Add one short run WITH the window manager that calls the ready-made
checks on the app's real window (no mouse, no keys):

```python
from nfua_common.testing import wmcheck
wmcheck.maximize_restore(t, win, tracker=win.track)
wmcheck.raise_from_behind(t, win)
wmcheck.save_restore(t, win, make_window)
```

### An app without a command socket (found by its lock file)

A watcher that only holds `instance.lock(app)` and reads its settings file has nothing to ask.
Its front end says how to find it:

```python
rc = cli.run_hooks(sys.argv[1:], APP, KEYS, None, CFG,          # sock=None: no socket
                   running=lambda: instance.lock_pid(APP),      # pid, or None when not running
                   stopped=lambda: {"inbox": count_inbox()})    # extra status fields, built here
```

`--status` then reports `"running"` and `"pid"` from the lock; `--set` writes the file, which
the app watches (`qt.config.ConfigWatcher`); `--do` runs through `do=`.

### An app whose instance is not a nfua_common socket (a bus name, its own wire)

`cli.run_hooks` and `cli.status` take a function in place of the socket path (0.1.16): it
sends one line to the running app and returns the answer, with the three meanings of
`instance.ask` (None = not running, "" = running but no answer, else the reply). The app
keeps its own instance; the hook words, checks, exit codes and output are the library's.

```python
def send(line, timeout):                       # the app's own transport
    try:
        return bus_call("org.example.App", "Hook", line, timeout=timeout)   # -> str
    except NotRunning:
        return None
    except TimedOut:
        return ""

rc = cli.run_hooks(sys.argv[1:], APP, KEYS, send, CFG)
# in the running app, the method behind "Hook":
#     return cli.serve_hook(line, KEYS, settings=..., apply=..., state=...) or "ERR unknown"
```

### Leaving without a crash at exit (every PyQt6 app)

When `main()` returns, Python frees its locals and takes the interpreter apart in an order
nobody chose; the QApplication can go before a window, a worker can still be inside a
library call. Some of the time that is a segfault after the program did everything right
(Programs and Features: 8 of 40 quick runs). Save first, then leave through the library:

```python
from nfua_common.qt import leave

def main():
    app = QApplication(sys.argv); win = Window(); win.show()
    rc = app.exec()
    win.save_state()                              # all that must reach the disk: before
    server.close()                                # removes the socket file
    return leave.leave(rc, threads=[win.scanner, QThreadPool.globalInstance()])   # never returns
```

`leave` ends the workers (QThread, `threading.Thread`, QThreadPool, or a function of yours),
closes windows that are still open, runs the functions given to `leave.at_exit(fn)`, closes
the `logging` handlers, flushes the output and ends with `os._exit(rc)`: Qt is never taken
apart. `finally:` blocks above it do not run, **and neither do the standard `atexit`
functions**: PyQt6's own exit hook is one of them and is the crash itself (0.1.14 to 0.1.16
ran them and made it worse: Twin Commander 31 of 40 quick runs crashed, 10 of 40 without the
helper, 0 of 40 since 0.1.17). Something that must happen at the very end goes through
`leave.at_exit(fn, *args)`, not `atexit.register`. A test
that calls `main()` in its own process sets `NFUA_COMMON_LEAVE=return` and gets rc back.

The check that finds this kind of crash (it shows only some of the time, so one start in a
suite is not enough): N quick starts and quits, looking at how each copy ended.

```python
from nfua_common.testing import startquit
r = startquit.run([sys.executable, "run.py"], app="nfua-x", n=40)     # PING, then QUIT on its socket
t.eq((r["crashed"], r["stuck"]), ([], []), startquit.text(r))
```
```bash
nfua_hidden --app nfua-x -- python3 -m nfua_common.testing.startquit -n 40 --app nfua-x -- python3 run.py
nfua_quick_starts -n 40 --window Notepad -- python3 notepad.py          # no socket: by window title
```

`--quit-line WORD`, `--quit-cmd "run.py --quit"`, `--hold SECONDS` (quit a little later, when
the workers are busy). It refuses the real desktop, and its starts run with core dumps off,
so a crash it finds leaves nothing in the real crash list.

### The lifetime lock and its probes (0.1.13)

`instance.lock(app)` is the start's question "am I the only one"; `instance.lock_pid(app)` is
everybody else's question "who holds it". The probe never stands in a start's way:

- The holder keeps, besides the flock, a **holder's mark** on the lock file (an
  open-file-description lock on byte 0). `lock_pid` only asks for the mark and takes nothing.
- Where there is no mark (nobody holds the lock, or the holder started with a library before
  0.1.13), `lock_pid` tries a shared flock for the instant of the check. Two probes never take
  each other for a holder, and `lock()` repeats its attempt for up to 0.06 s (`wait=`) when
  it finds the lock taken without a mark, so a status poll cannot make a start give up.
- A lock with the mark is a real holder: `lock()` answers None at once, as before.

An app with a socket AND a lifetime lock passes the lock to its status too, so that a copy
that is busy or hung is not reported as stopped:

```python
rc = cli.run_hooks(sys.argv[1:], APP, KEYS, SOCK, CFG,
                   running=lambda: instance.lock_pid(APP))
# silent copy: {"running": true, "pid": N, "answering": false, "note": "running but did not answer", ...}
```

Without `running=` a silent copy reads `"running": false` with a note, as before.

### Exit codes of the hook words (every app the same)

| code | name | when |
|---|---|---|
| 0 | `cli.OK` | done; value, status or result on stdout |
| 1 | `cli.REFUSED` | understood but not done: unknown key or action, value not allowed, read-only key, the action needs the running app, the file cannot be written |
| 2 | `cli.USAGE` | the command line itself is wrong (argument count or form) |

Settings and nfua-shell rely on this. An app that used 2 for a bad key or value before its
move changes to 1 and says so in its report.

### A suite with its own sandbox, moved onto `nfua_hidden`

A suite that used to build its own Xvfb and HOME (the Desktop's `tests/hidden.sh`) keeps its
layout through three options:

```bash
nfua_hidden --app nfua-desktop --work "$SANDBOX" --home "$SANDBOX/home" \
    --pass-prefix NFUA_DESKTOP_ --pass-prefix NFUA_EXPLORER_ \
    --wm-key '<Primary><Alt>d=show_desktop_key' --wm-key '<Alt>F4=close_window_key' \
    -- python3 tests/drive.py
```

- `--home DIR`: the throwaway HOME where the suite's fence expects it (default `$W/home`); it
  may already hold prepared files; under `~/.cache` or `/tmp` only.
- `--real-bin`: the real `~/.local/bin` at the END of PATH, for a test that starts another shell
  app by name (Snip's Ctrl+E starts `paint`): the launcher is found and runs inside the sandbox
  (its HOME, its screen). Without the option such launchers are not found, on purpose
  (DIFFERENCES.md H10). `--path DIR` puts one folder in FRONT instead.
- `--compositor`: xfwm4 with its compositor ON in the sandbox (the setting file of the sandbox
  is changed, not only the command line; check with `x11.compositor_running()`). Never with
  `--real-home`: the real compositor setting stays off.
- `--pass-prefix P`: every variable of the caller that starts with P goes into the session
  (the environment is otherwise built from nothing). `--env K=V` and `--pass NAME` as before.
- `--wm-key KEYS=ACTION`: one of xfwm4's own shortcuts (`close_window_key`,
  `show_desktop_key`, `cycle_windows_key`, `maximize_window_key`…; names as in
  `xfce4-keyboard-shortcuts.xml`). Command shortcuts stay off in every sandbox: they would
  start real launchers.

### Testing an app's own `--restart`

Inside every harness (`nfua_hidden`, `nfua_offscreen`, `nfua_noscreen`, `offscreen.setup`)
`nfua_common.restart` is in test mode (`$NFUA_COMMON_RESTART_TEST`): systemd is never touched,
so the real fixed unit cannot be stopped by a test. The app's restart path still runs end to
end: the old copy is asked to quit, its end is awaited, the unit calls are RECORDED, the new
copy is started detached, and `ready()` is awaited.

```python
rc = subprocess.run([launcher, "--restart"]).returncode          # the app's own path, in the sandbox
calls = restart.test_calls()         # [{"op": "stop", "unit": "nfua-x"}, {"op": "start", "unit": "nfua-x",
                                     #   "argv": [...], "restart_on_failure": True, "command": [...], ...}]
```

Check the record (unit name, options, argv) and that the new copy answers. Outside a harness
nothing changes.

### An app with status only

```python
rc = cli.run_hooks(args, "nfua-x", {}, SOCK, None, stopped=lambda: {"visible": False})
```

`--status` prints `{"running": …, "pid": …, …, "settings": {}}`; `--get` / `--set` exit 1 with
"nfua-x has no settings". In the app: `cli.serve_hook(line, {}, settings=dict, apply=None,
state=...)` answers `STATUS`.

### An installer that draws its icon

```python
from nfua_common.qt import widgets
qa = widgets.offscreen_gui_app()                 # never opens a screen
ins.icon_bytes("nfua-x", 256, widgets.png_bytes(app.app_icon(), 256))
```

An installer with more words than `--undo` and `--status` passes them to `main_flags`:

```python
sys.exit(installer.main_flags(sys.argv[1:], install, undo, status,
                              extra={"--purge": purge, "--restart": restart},     # further actions
                              options=("--taskbar-button",)))                     # switches WITH an action
```

`extra`: one action per run, a function like `install`. `options`: switches that go with any
action (`install.py --taskbar-button`, `install.py --undo --taskbar-button`); when `options`
is given every action function gets ONE argument, the frozenset of the switches on the command
line (`def install(opts): if "--taskbar-button" in opts: ...`). Two actions, an unknown flag
or a switch twice: usage line, exit 2, nothing runs.

### Starting other programs (every app that turns Qt scaling off MUST do this)

`scale.qt_scaling_off()` changes `os.environ` (Qt high-DPI off, scale factors removed), and a
program started the plain way inherits that: a Qt program would come up unscaled on the 4K
screen. Start programs with the session's environment instead:

```python
restart.launch(argv, cwd=folder, drop_prefixes=("NFUA_X_",))       # detached, home as default folder
subprocess.Popen(argv, env=scale.child_env(drop_prefixes=("NFUA_X_",)))   # or your own Popen / QProcess
```

`child_env()` = the environment before `qt_scaling_off`, without `CLAUDE*`, systemd's per-unit
variables, startup-notification ids and the app's own variables. It is safe (a cleaned copy of
the own environment) in apps that never turn scaling off, so any launcher may use it. The
originals travel in `$NFUA_COMMON_ENV_SAVED`, so it also works in a process the app started.

### Finding another app (0.2.1; every lookup of another app's folder or command)

During the rename waves some apps already have their new folder and command and others not; the
folders move only at the live switch. Never write another app's folder or command by hand: ask
`apps` with the app's NEW name (`nfua-<app>`) and it gives what exists now.

```python
from nfua_common import apps, restart
hw = apps.folder("nfua-devmgr")             # <apps>/nfua-devmgr, else its old folder, else None
if hw:
    sys.path.insert(0, hw)                   # e.g. System Information importing hw.py
argv = apps.run_args("nfua-taskmgr", "--page", "startup")   # [path of the command, args...] or None
if argv:
    restart.launch(argv)                     # the session's environment ("Starting other programs")
```

- `folder(new, apps_dir=None)`: the new folder if it exists, else the first old one that exists,
  else None. `<apps>` = `legacy.apps_dir()` (`$NFUA_APPS_DIR` for tests).
- `command(new, environ=None)`: absolute path of the new command if it is on PATH or in
  `~/.local/bin` (looked at even when PATH lacks it), else of the first old command, else None.
  Only executable files count. A caller that needs a bare name (a hotkey entry) takes its basename.
- An old name given is turned into the new one first. Programs born under their new name have no
  row: only the new name is tried.
- The rows: the `folder` / `command` rows of the shell's `legacy-names.txt` (its folder is found
  through the library's own row), plus the library's own two folder rows. A command without a
  `command` row has the old names of its `folder` row. When the rows are deleted in phase 4 every
  call is the plain new-name lookup, with no change in the apps.
- No `-dev` variant on purpose: an app always uses the other app's live folder (a worktree holds
  another chat's unfinished work). A test that needs another copy points `$NFUA_APPS_DIR` (or
  `apps_dir=`) at a folder of its own.

### Sending keys (0.2.2; paste or type into another app on the user's desktop)

`nfua_common.keys` is the ONE production key sender (XTest by ctypes). Never `xdotool key` /
`xdotool type` (house rule) and never `nfua_common.testing.keys` in an app (it refuses every
display but a test harness's own screen).

```python
from nfua_common import keys
if keys.activate(prev_window, timeout=2.0):     # True once it really is the active window
    keys.paste()                                 # Ctrl+V: held modifiers let go first, V by position
# or, without the clipboard:
keys.type_text(text)                             # any Unicode text, whatever layout is active
```

- `paste()` lets go of every modifier still down (Ctrl, Shift, Alt, Super, AltGr, Scroll Lock:
  the user may still hold the key that started the action) and presses Control_L + the key that
  is V in the FIRST layout, so it works with the Ukrainian layout active.
- `type_text()` types characters the active layout has by their keys; every other character
  gets a spare keycode of its own, mapped for the part of the text that needs it and emptied
  afterwards, also after an error or SIGTERM; after a SIGKILL the next call (any process)
  repairs it (`repair()`). `settle=0.25` s around each remap: an app that is busy longer than
  that may miss characters (paste is the safer way for long text). A letter that only a spare
  keycode types arrives in capitals while Caps Lock is on.
- Guard: a test run (`$NFUA_HARNESS` / `$NFUA_HIDDEN_DISPLAY`) may send only to its own hidden
  Xvfb; a Claude session (any `CLAUDE*`) never sends; `keys.Refused` otherwise.
- Tests of an app: `NFUA_KEYS_RECORD=<file>` sends nothing and opens no display; each call
  appends one JSON line (`{"op": "paste"}`, `{"op": "type", "text": ...}`, `{"op": "activate",
  "window": N, "timeout": T}`), read back with `keys.recorded(file)`. Calls made from a thread
  are fine (one lock); signals are caught only in the main thread.

### Control Panel address bar (0.2.3; every Control Panel app)

One bar for every Control Panel app, so every one shows the same path and behaves the same. The
path comes from ONE table, `nfua_common/data/cpanel.json` (Control Panel > category > page, each
place with the program that opens it); a new page or a renamed one is a row there, never a
string in an app.

```python
from nfua_common.qt import cpanel

def show(place, keys):                     # the user went to one of this window's own places
    self.set_view(keys[0] if keys else "main")      # return False to refuse

self.bar = cpanel.NavBar("programs", on_navigate=show, on_search=self.filter_rows, on_refresh=self.reload,
                         extra_children=lambda place, keys: [] if keys else [("Installed Updates", "updates")])
layout.insertWidget(0, self.bar)
self.bar.go("programs", [("Installed Updates", "updates")])   # the app moved by itself (a link)
# in the app's restyle (qt.mode.follow): self.bar.restyle(mode)
```

- Path: `Control Panel ▸ Category ▸ Page ▸ the app's own levels`. Each crumb opens its place;
  each ▸ lists the places under the crumb before it (the one shown now in bold). The app's
  own levels are `(title, key)` pairs: `go(page, extra)` shows them, `extra_children(place,
  keys)` fills the ▸ after them.
- A place of this window (`owned`, default the page) goes to `on_navigate(place_id, keys)`;
  any other place is opened by its own program (`cpanel.open_place`: the command found through
  `apps.run_args`, started with the session's environment, `left` signal) and this window
  stays (`close_on_leave=True` closes it). Back / Forward / the recent list hold this
  window's own places.
- The address turns into a field on a click on its empty part, Alt+D, Ctrl+L or F4 (F4 and the
  ▾ at its right end list every place): a path (`\`, `/`, `>` or `›` between the parts,
  "Control Panel" may be left out), a page or category name, an alias, or a command (its
  first word on PATH) followed by Enter. A name that is nothing of these marks the field red
  (`failed` signal) and leaves it open; Esc leaves it.
- Keys: Alt+Left / Alt+Right / Alt+Up, F5 Refresh (shown only with `on_refresh`), Ctrl+F /
  F3 / Ctrl+E the search box (`search=False` hides it; Esc clears it).
- Look: the theme's pane, field and border colours (`restyle(mode)` from the app's own restyle,
  so the app's dark / light pin wins); arrows from the shared symbol slots; `scale=` the app's
  factor for model B apps.
- Tests: pass `launch=list.append` so nothing is started; `bar.crumb_texts()`, `bar.history`,
  `bar.location`, `bar._menu` (the last drop-down) are there to look at.

### The user's own icons (0.2.4; NFUA Studio writes them, every app reads them)

The user's picture choices live in ONE file, `assets.user_file()` =
`~/.config/nfua/shell/icons.json` (`$NFUA_ICONS_FILE` in tests): `{"format": 1, "slots":
{"<slot>": {"source": "<set>/<name>" | "/abs/path", "tint": false}}}`. No app repo is edited.
`resolve()` looks there first (step `"user"`, the entry's `tint` overrides the slot's, the
`tint=` argument still wins), and falls back to the manifest's order when the picture is not
found. An app redraws live with one line:

```python
from nfua_common import assets
assets.on_change(lambda: self.redraw_icons())    # re-resolve + repaint; Qt loop or GLib
```

Writing (the Studio): `write_user_choices({slot: entry | None})` (all or nothing, merges with
the file, keeps unknown fields, refuses to overwrite a broken file), `set_user_choice`,
`clear_user_choice`, `clear_user_choices`; reading `user_choices()` (cached by the file's
signature), `user_problems()`; `python3 -m nfua_common.assets --list FILE` shows a `user`
column. The library has no CLAUDE* gate here: the Studio gates its own saving.

### Accent colour, font roles, key lists, quit on a signal (0.2.5)

- **Accent**: one shell-wide colour in theme.json (`"accent": "#rrggbb"`). `theme.accent()`,
  `theme.set_accent("#rrggbb" | None)`; `colours_now()`, `named()`, `colours()`,
  `table_for(mode)` and `qt.mode` (palette Highlight, `follow`, which also restyles when only
  the accent changed) give tables with it; an app's own table: `theme.with_accent(table, mode)`.
  Derived: hover 10 % lighter, pressed 25 % darker, the fill under white accent text darkened
  until 4.5:1. `theme.DARK` / `LIGHT` stay the default-accent constants: code that reads them
  directly does not follow the accent (use `colours_now()`). `$NFUA_SHELL_ACCENT` pins it in tests.
- **Font roles**: `fonts.set_role(role, family | None, size=None)`, `fonts.reset_roles()`,
  `fonts.size(role)`; the file takes `"Family"` or `{"family": ..., "size": N}`.
- **Quit on a signal**: `nfua_common.qt.quit_on_signals(app, self.quit)` (module `qt.signals`)
  calls the app's normal quit path once, in the GUI thread, on SIGTERM / SIGINT / SIGHUP even
  while the Qt loop sleeps (`set_wakeup_fd` on a socket pair + `QSocketNotifier`; a plain
  `signal.signal` handler waits for the next event: 40-135 s on a unit stop). Main thread,
  after the QApplication exists; `.off()` undoes it, `.fired` is the signal that ran it.
- **`--keys`** in every app on `cli.run_hooks`: the key table (`--keys`, README form) or
  `--keys --json` (`cli.describe`: kind, default, help, min / max, choices, lengths, flags).

### Spin, time and date boxes (0.2.6; every app with a QSpinBox / QTimeEdit)

A sheet that styles `QSpinBox` / `QTimeEdit` but not their buttons leaves Qt's fallback: two
faint lines, nearly invisible at 200 % (the Clock's time boxes; Backup, Key Binder, Studio;
2026-11-19). The rules come from the sweep's local `spinlook.spin_css` (same arguments, same
rules), now shared: two stacked buttons in the button colours (border, hover, pressed), a
pixel-exact arrow in the text colour, grey when the box is off or the value at its end.

```python
from nfua_common import qt as nq
def restyle(c, m):                                   # qt.mode.follow's callback
    self.setStyleSheet(self.own_sheet(c) + nq.spinbox_css(c, scale=1, font_px=24))
```

- `nq.spinbox_css(palette=None, scale=1, font_px=None, folder=None, boxes=None, box=False)`:
  palette = a colour table, "dark" / "light" or None (the apps mode now); scale = model B's
  factor (model A: 1, Qt takes the `@2x` pictures); font_px = the boxes' font (the arrow is
  never under its x-height); box=True also styles the box itself (field colours, border) for
  an app without rules of its own. Needs a QGuiApplication; the arrows are drawn once into
  `$XDG_CACHE_HOME/nfua/common/marks` (`folder=` another).
- Lower level: `theme.spin_sizes(scale, font_px)`, `theme.spinbox_qss(c, z, **marks.arrows(c,
  z["half"]))`, `theme.style_sheet(..., spinboxes=True, arrows=...)`.
- Tests: `nfua_common.testing.spin_check.check(t, box, page, c, s, set_sheet, old, new, shots,
  tag, spin, label)` (the sweep's `tests/spin_check.py`: button and arrow colours, contrast
  >= 3:1, size, up / down clicks, hover, disabled; before / after pictures). Hover on a
  QTimeEdit does not arrive on Qt's offscreen platform: check time boxes on a hidden screen.
- Swap in an app: `spinlook.spin_css(c, scale, font_px, folder)` -> `nq.spinbox_css(c, scale,
  font_px, folder)`; `tests/spin_check.py` -> `from nfua_common.testing import spin_check`.

### What this computer has (0.2.8; never guess hardware)

Any PC, laptop or VM: ask `nfua_common.hw` instead of assuming this PC (16 cores, 160 Hz,
NVIDIA, no battery). Nothing raises for missing hardware or tools; nothing needs root.

```python
from nfua_common import hw
t = hw.tool("ddcutil")              # .state "available" | "missing" | "unsupported", .package, .sentence, .ok
if not t.ok:
    row.setEnabled(False); hint.setText(t.sentence)     # 'Brightness of external monitors: not available here (virtual machines ...)'
m = hw.machine()                    # kind "bare" | "vm" | "container", virt, laptop, battery, lid, chassis
game, rest = hw.cpu_split(2)        # along CCDs (L3), P / E cores on hybrid Intel, siblings together
taskset = hw.cpu_text(game)         # "0-7"
for d in hw.displays():             # name, width, height, refresh, primary, x, y, mm, modes, on, scale
    ...
```

- Tools known by name (package, purpose, when it cannot work): ddcutil, mangohud, smartctl,
  pactl, nvidia-smi, sensors, upower, nmcli, bluetoothctl, lspci, dmidecode, gamemoderun.
  "unsupported" = it cannot work on this computer (no NVIDIA card, a VM for DDC/CI, no hwmon,
  no Bluetooth adapter, a container for SMART / DMI) whether installed or not.
- Machine kind: `systemd-detect-virt`, else DMI vendor / product, the cpuinfo `hypervisor`
  flag and container marks. Laptop = battery (not a mouse's: scope Device), lid or a portable
  DMI chassis.
- CPU: `cpu()` gives online CPUs, cores (SMT sibling groups), L3 groups, P / E cores, packages
  (2 to 128+ CPUs).
- Displays: RandR through `xrandr --query` (read only); X11 has one scale for all monitors
  (`scale` = the shell's); `mixed_refresh()`.
- Tests: `$NFUA_SYSROOT` (a folder) goes in front of every /sys, /proc, /run, /dev read, and
  `systemd-detect-virt` is not run then; tools are found on `$PATH` (a stand-in folder or a
  PATH without them); `$NFUA_HW_XRANDR` = a file standing in for `xrandr --query`. The shell's
  `--profile vm|laptop|small|intel|amd` sets these.

### Waiting for the display at a start (0.2.38; every resident, mostly with no change)

A Qt program that starts while the X server is not there yet, or is restarting, ends with
SIGABRT ("could not connect to display") and leaves a core dump. Since 0.2.38 a resident waits
for the display briefly and, when it never answers, exits with **75 (EX_TEMPFAIL)** and one clear
line, so systemd's `Restart=` (or a launcher loop) tries again. No SIGABRT, no core.

- **Most residents get it with no change**: `instance.lock()` is the gate. Once the lock is taken,
  a process that builds a GUI waits for `$DISPLAY` (up to `$NFUA_DISPLAY_WAIT` seconds, default 8):
  at once when Qt's GUI part (`PyQt6.QtGui` / `QtWidgets`) or GTK is already imported, else at the
  first such import (a one-shot import hook; apps that lock before importing Qt for a fast start).
  Headless lock holders (they never import Qt's GUI part or GTK: the power-button handler, watchers)
  are never held up. Nothing happens without `$DISPLAY`, for a non-X platform
  (`QT_QPA_PLATFORM=offscreen`), once a QApplication exists, or with `NFUA_DISPLAY_WAIT=0`.
  `lock(app, display=False)` never waits; `display=True` waits now, GUI or not. When the wait
  fails, the lock is released and the program exits 75.
- **Apps that build their GUI before or without `instance.lock()`** add one line right before their
  `QApplication(...)` or `from gi.repository import Gtk`:

      from nfua_common import x11
      x11.require_display(APP)      # waits; exit 75 when the display never answers

- `x11.wait_for_display(display=None, timeout=8.0, interval=0.25)` → True / False for callers that
  decide themselves. The first try only connects to the server's socket (one connect, about
  0.1 ms, no X client is made); only after a failed first try is the full X11 connection setup
  with the Xauthority cookie required, so a late display is really serving before True. (A full
  X client as the first try would cost ~40 ms: an X server makes the next client wait that long
  after any client closes; measured on Xvfb, 0.2 ms → 38 ms for the app's own connection.)
  Every step has a timeout: a server that takes the connection but never answers costs one
  timeout per try, never a hang (why it is not libX11's XOpenDisplay, which also prints a line
  per failed try). Retries are logged once: one line when the first try fails, one at the end
  (`nfua_common.x11: display :N answered after 2.6 s (11 tries)`); `x11.last_problem` keeps why
  it gave up.
- Inside a test harness the display is the harness's (`$DISPLAY` it set); :0 to :99 are never
  tried (False at once, silently). Socket-path displays (stand-ins) work.
- Launchers with their own restart loop see 75 like any other failure (the taskbar's and the
  desktop's loops ask `xset q` first and stop when the display is gone: the app's own decision).

**0.2.40: the server must accept us, and the 75s are bounded.**

- Every try of `wait_for_display` is the full X11 connection setup with this process's cookie
  (`$XAUTHORITY`, else `~/.Xauthority`). 0.2.38's first try only connected to the socket, so at a
  relog or a user switch (the socket of :N belongs to the login screen's or another user's
  server) it said True and Qt then aborted with "Authorization required". A refusal is now a
  failed try with the server's reason (`refused: ...`), retried within the wait, then the same
  one line + 75. The ~40 ms 0.2.38 avoided is an X server's reset after its LAST client closed (a
  test screen with nothing else on it); with any other client connected (a session's window
  manager) a full setup costs ~0.06 ms and the app's own connect after it is not slowed.
- No `$DISPLAY` at all (and no `$WAYLAND_DISPLAY`): a lock holder ends with the one line + 75 at
  its first window toolkit import (Qt Widgets, GTK) instead of Qt's abort; one that only uses
  Qt's image / colour classes is untouched.
- Failed waits are counted per app in a row in `$XDG_RUNTIME_DIR/nfua/display-wait/<app>.fails`
  (a success clears it; a count older than 5 minutes is forgotten; only failures under the same
  restarter count, `x11.restarter()` = the parent's pid + start time and the cgroup: a unit keeps
  its cgroup across Restart=, a launcher loop or a re-exec keeps the parent, so a new launcher run
  or a start by hand begins its own count). The **(TRIES + 2)th failure
  in a row exits 0** with a give-up line (`... after N tries in a row (...); giving up: exit 0 ...`),
  so a unit with `Restart=on-failure` (`restart.start_unit(..., restart_on_failure=True)`,
  RestartSec=1: before, a 75 every ~9 s for ever) stops after ~1 minute. TRIES =
  `$NFUA_<APP>_DISPLAY_TRIES` (default 5; 0 = never counted, always 75), the apps' own variable:
  their loops (taskbar and desktop launchers, the Ctrl+Alt+Del screen's `run_resident`, the
  Event Viewer's and Restore's `displayretry`) give up at the (TRIES + 1)th themselves, so they
  decide first with their own lines and codes; the library's limit is the backstop. A later
  start (by hand, the next sign-in) has a fresh budget.
- `require_display(app, pause=S)`: retry in this process S seconds apart instead of exiting 75, at
  most TRIES times, then exit 0 (for a program nothing starts again; locks stay held). Off by
  default. `retry_settings(app)` = (TRIES, PAUSE) from `$NFUA_<APP>_DISPLAY_TRIES / _PAUSE`.

### Processor level, program markers, Bluetooth, touchpads, the airplane key (0.2.37)

Helpers that apps had written for themselves, now in one place (the apps keep their copies until
the coordinator switches them over). All read only, standard library, `$NFUA_SYSROOT` for tests.

```python
from nfua_common import cpu, elf, hw, airplane, gpu
from nfua_common import input as ninput
f = cpu.flags()                       # {"avx2", ...} common to every processor, or None = unknown: claim nothing
lvl = cpu.x86_level(f)                # 3 on an AVX2 desktop, 4 with AVX-512 F/BW/CD/DQ/VL, 0 when unknown
need = elf.isa_needed(path)           # the file's own "x86 ISA needed" marker: 1-4 or None
if need and need > lvl: badge("needs x86-64-v%d" % need)   # the loader would refuse to start it
bt = hw.bluetooth_adapters()          # {"working": [...], "no_driver": [...], "not_started": [...]}
pads = ninput.touchpads()             # [{"id", "name", "enabled", "floating"}]; raises input.Error without X
if airplane.kernel_handles_key():     # the kernel already toggled the radios on KEY_RFKILL:
    show_state()                      # only show it (a second toggle would undo it)
gpu.connectors(None, "card1")         # [("eDP-1", "eDP"), ...] from the folder listing: wakes nothing
gpu.pci_parent(None, "0000:01:00.0")  # the bridge above a card: class, ids, power/control, runtime_status
```

- `cpu.x86_level` uses the psABI's whole baseline (lm, cmov, cx8, fpu, fxsr, mmx, sse, sse2) for
  level 1, as Programs and Features did; System Information counted "lm" alone as level 1. Real
  x86-64 processors list them all, so only a made-up flag set tells the two apart.
- `hw.tool("bluetoothctl")` now says "this computer's Bluetooth adapter has no driver" (or "did not
  start") when `bluetooth_adapters()` finds an adapter without an hci device; "no Bluetooth adapter"
  only when there is none at all.

### Placing a window flush against the taskbar at a fractional scale (0.2.37)

Qt puts a window at logical L on screen px `corner + qRound((L - corner) x dpr)`. At 125 / 150 /
175 % some screen px cannot be reached (150 %: 0, 2, 3, 5, 6, ...), so a plain `round(px / dpr)`
can cover the bar by a pixel. Work out the wanted screen px corner first, then:

```python
from nfua_common import qt
x = qt.snap_logical(native_x, monitor_x, dpr, "near")
y = qt.snap_logical(bar_top - qt.qround(h * dpr), monitor_y, dpr, "le")   # bottom bar: never over it
# "le" for a bottom / right bar, "ge" for a top / left bar, "near" along the bar
```

The Start menu's `logical_origin` and Search's `placement.snap` give the same answers (tested on 8
scales, 4 monitor corners, 3 modes). Plain Python: importing `nfua_common.qt` loads no Qt.

### Airplane mode (0.2.34; every app with an Airplane mode switch)

One implementation, so the Action Center tile, the taskbar's network flyout and Network Settings always
agree. Each app keeps its own UI (warnings such as Network Settings' red one when the connection in use
is wireless, greyed switches in a Claude session); the radios are switched only here.

```python
from nfua_common import airplane
airplane.state()                   # True / False / None (no kernel radios and no nm= given)
r = airplane.on(bluez=my_bluez)    # {"on", "rfkill", "nm", "bluez", "snapshot"}
r = airplane.off(bluez=my_bluez)   # {"on", "from": "snapshot" | "all", "unblocked": [idx], "nm": ["wifi"], "bluez"}
airplane.set_mode(want)            # on() or off()
```

- On: the snapshot first (kernel radios by index / type / name, NetworkManager's `wifi` / `wwan`
  switches, BlueZ power when the hook had to be used), then `rfkill block all` AND NetworkManager's
  switches off. rfkill refused (no /dev/rfkill access): NetworkManager + the caller's `bluez(on)` hook.
- Off: only what was on before comes back (a replugged radio is found by type + name, else by type);
  no snapshot (turned on elsewhere) = everything back on.
- One snapshot for the whole shell: `~/.local/share/nfua/shell/airplane.json`; the Action Center's
  0.2.33-era `~/.local/share/nfua/actioncenter/airplane.json` is moved there once (`adopt()`, also run
  by `on()` / `off()`).
- `nm=`: an object with `get(kind)` → "enabled" / "disabled" / None, `set(kind, on)`, `all(on)`; default
  `Nmcli(run)`. Network Settings passes its own D-Bus client (gate, polkit, test bus); its errors reach
  the caller after the snapshot is saved. `state(nm=...)` falls back to the switches without kernel radios.
- Tests: `sysfs=` (default `hw.path("/sys")`, i.e. `$NFUA_SYSROOT/sys`), `run=` (a stand-in runner),
  `data_dir=`, `old=`. Inside a harness `default_run` refuses every real system program (/usr, /bin,
  /sbin, /lib*, /opt, /snap, ~/.local/bin: exit 126), so only stand-ins on a test PATH run.
- `python3 -m nfua_common.airplane` prints the state, the radios and the snapshot (read only).

### Translations (0.2.9; every user-visible text through _())

```python
from nfua_common import i18n
tr = i18n.domain("nfua-clock", base=APP_DIR)          # the app's folder: APP_DIR/locale/<lang>/LC_MESSAGES/nfua-clock.mo
_, ngettext, pgettext = tr.gettext, tr.ngettext, tr.pgettext
self.setWindowTitle(_("Alarms & Clock"))
label.setText(ngettext("%d alarm", "%d alarms", n) % n)
KINDS = [i18n.N_("Daily"), i18n.N_("Weekdays")]       # marked here, translated where shown: _(kind)
# Qt apps, before the first window: from nfua_common.qt import i18n as qi18n; qi18n.install(app, tr)
```

- Language: `$LANGUAGE` / `LC_ALL` / `LC_MESSAGES` / `LANG` (gettext's order; Settings sets them
  per user through AccountsService); it applies at the next start of the app. Missing
  catalog or entry = the English source text, never an error.
- The app's folder: `po/<app>.pot` (template, `python3 -m nfua_common.i18n extract APPDIR
  --domain nfua-<app>`), `po/uk.po` ... (translations, in git), `locale/` (compiled at install:
  `python3 -m nfua_common.i18n compile APPDIR --domain nfua-<app>`; build output, not in git;
  pure Python, no gettext tools needed).
- Test: `python3 -m nfua_common.i18n check APPDIR` (exit 1) or `i18n.unwrapped(APPDIR)` lists
  plain texts handed to visible-text calls (Qt setters / constructors, message boxes, tabs,
  GTK labels) without `_()`; a line with `# i18n: ok (why)` is left out. Suites stay English:
  the harnesses pin `NFUA_LANGUAGE=en` (a translation test sets `NFUA_LANGUAGE=uk`).
- Write whole sentences with placeholders (`_("Delete %s?") % name`), never glued pieces;
  plurals through `ngettext`; the same English word with two meanings gets a context
  (`pgettext("menu", "Open")`).
- Right to left (Arabic, Hebrew, Persian, Urdu ...): `i18n.direction()`; mirroring is for later
  (`qi18n.install(..., mirror=True)` sets the layout direction; no app has been checked so).

### Graphics cards (0.2.10; never card0, never one GPU)

```python
from nfua_common import gpu
cs = gpu.cards()                                  # every DRM card, by number; dicts (card, slot, driver, boot_vga, render, ...)
card, how = gpu.render_card(cs, game_pid)         # fdinfo -> NVML pids -> PRIME environment -> the desktop's card
g = gpu.render_numbers(pid=game_pid, nvidia=self.nvml_read, sampler=self.sampler)   # Overlay's one call
text = gpu.dash(g.get("temp"), lambda v: "%d °C" % v)                             # "—" when the driver gives none
real = gpu.real_gpus(cs)                          # 0.2.36: real graphics processors only (c["real_gpu"])
gpu.driver_family(cs)                             # 0.2.36: "nvidia" | "mesa" | "hybrid" | "none"
```

- Decisions go by DRIVER (`nouveau` is NVIDIA hardware on Mesa). `kind()`: none / nvidia /
  amd / intel / hybrid / other, by maker. `driver_family()` (0.2.36, Presets' levers): nvidia /
  mesa / hybrid / none over the real GPUs: an AMD APU next to a Radeon card is "mesa" there and
  "hybrid" in `kind()`.
- Two card lists: `usable()` = every display driver but firmware / virtual ones (a server's
  management chip on `ast`, a USB dock on `evdi` / `udl` count: the desktop may run on them;
  Settings' desktop card). `real_gpus()` / `real_gpu_cards()` / `is_real_gpu()` (0.2.36) = only
  nvidia, amdgpu, radeon, i915, xe, nouveau of a known maker: numbers, encoders, games.
  `render_numbers()` counts only real GPUs (one NVIDIA card next to a chip = the single-card path);
  `render_card()` works on the list it is given (pass `real_gpus(cs)` for games).
- A sleeping card is never woken (0.2.32 / 0.2.36): no device read, no NVIDIA reader call, no NVML
  process list (`render_card` skips `nvidia_pids` for it); an NVIDIA card listed only in
  /proc/driver/nvidia/gpus is checked through its PCI device's runtime_status (`nvidia_sleeping()`);
  the reading keeps the name the reader gave while the card was awake.
- NVIDIA numbers stay with the caller's NVML reader (`nvidia(selector)`: None = the single-card
  path, else the bus id; `normal_bus_id()` for NVML's form); a single NVIDIA card costs no
  extra reads.
- Per process: `fdinfo(pid)` (each client once, resident memory preferred, KiB / MiB / GiB),
  `Sampler().busy(pid, slot)` (busiest engine %, Task Manager's group names), Intel energy -> W.
- Tests: `nfua_common.testing.gpu.build(tmp, profile)` (nvidia, amd, intel-i915, intel-xe,
  hybrid-intel-nvidia, hybrid-amd-nvidia, hybrid-amd-amd, none, virtio, partial), `fdinfo(...)`,
  `environ(...)`; `$NFUA_GPU_ROOT` (else `$NFUA_SYSROOT`, so `hw` profiles cover it too).
- Adoption: Overlay's `gpuinfo.py` and Presets' `gpu.py` switch to it (same trees, same
  results); Task Manager's C++ reader keeps the same rules.

### Distro fonts: free look-alikes, smooth by default (0.2.11)

- Smoothing default: with no valid `fonts.json`, `fonts.smoothing()` is the user's fontconfig
  choice when `~/.config/fontconfig/fonts.conf` assigns antialias (this PC: false -> "off",
  so a lost or broken file never flips it), else **"on"** (hintslight; a fresh user).
  `fonts.setting()["from"]`: file / fontconfig / default / pin. The live switch's folder
  migration (`paths.migrate("shell", old)`) carries `fonts.json`. The harnesses still pin
  `NFUA_SHELL_FONT_SMOOTHING=off`.
- Role defaults with free fonts (`fonts.FREE`): ui Liberation Sans, else Selawik (0.2.42, Q5; Selawik first until 0.2.41); mono Noto
  Mono, else Liberation Mono (0.2.54, R19; Cascadia Mono first until 0.2.53); serif Liberation Serif; symbol = the Fluent icon font per slot.
- Look-alikes (`data/font-twins.txt`): Arial / Times New Roman / Courier New -> Liberation
  (exact metrics); the classic UI face -> Selawik (metric-compatible); Consolas -> Cascadia Mono; Calibri -> Carlito, Cambria
  -> Caladea (exact metrics); Tahoma -> Wine Tahoma (metric clone, LGPL 2.1+), else DejaVu
  Sans; Verdana -> DejaVu Sans (close; no free exact clone).
- Proposed packages: meta-package depends on `fonts-liberation` (2.1.5 in 26.04;
  `fonts-liberation2` is a transitional name of the same version), `fonts-cascadia-code`,
  `fonts-crosextra-carlito`, `fonts-crosextra-caladea`, `fonts-wine`, `fonts-dejavu-core`;
  our own `nfua-fonts` (not in the archive) ships both fonts UNMODIFIED (no renames, subsets
  or hinting edits: the OFL's Reserved Font Name rule) with their licence texts beside them:
      /usr/share/fonts/truetype/nfua/selawik/selawk*.ttf + OFL.txt (+ upstream's FONTLOG.txt /
          copyright notice when it has one)
      /usr/share/fonts/truetype/nfua/fluent/FluentSystemIcons-Regular.ttf + LICENSE (MIT)
      /usr/share/doc/nfua-fonts/ selawik-OFL.txt, fluent-LICENSE, copyright (DEP-5, a stanza
          per font)
  The licence file names the shell's release check looks for next to a font: `OFL.txt`,
  `LICENSE`, `LICENSE.txt`, `COPYING`.

### Hook words in free text, and actions

```python
KEYS = {"history_size": cli.Int(26, 1, 200, "commands remembered"),
        "clear_history": cli.Action("forget every remembered command")}
rc = cli.run_hooks(args, "nfua-run", KEYS, SOCK, CFG, strict=True, do=offline_action)
```

`strict=True`: `--status / --get / --set / --do` count only as the FIRST argument, for apps whose
other arguments are free text. `cli.Action` is something to do, not a value: listed under
`"actions"` in the status, run by `<app> --do NAME [ARGUMENT]` (wire `DO name [<json>]`,
handled by `serve_hook(..., do=fn)`), refused by `--get` / `--set`.

### A hotkey in the installer

```python
ins.xfce_hotkey("<Super>r", ins.bin("nfua-run"))     # live at once, startup-notify off
```

`undo()` puts back what the key ran before (command and flag, or nothing), and leaves the key
alone when someone re-bound it since. The live Xfce hotkeys are also listed in
`<apps>/xfce-move/bin/apply-hotkeys.sh` (coordinator's file): tell the coordinator.

### Dialog colours

`theme.DARK` has the roles of the shell's dark dialog: `dialog` (body), `dialog_strip` +
`dialog_strip_line` (button strip), `button` / `button_border` / `button_default_border` /
`button_hover_dialog` / `button_focus_border`, `field` / `field_border` / `field_border_hover` /
`field_border_focus` / `field_text`, `list` / `list_border`; sizes in `theme.METRICS`
(`dialog_margin`, `dialog_strip_pad`, `dialog_button_min_height`, `default_button_border`).
Values only, taken from the taskbar's Shut Down box, the Explorer's dialogs and the Run box.

### Scale on a start path

`scale.app_scale(app)` reads only the environment (`$<APP>_SCALE`, Qt's variables, `GDK_SCALE`).
`ask_xfconf=True` adds a call of `xfconf-query` (about 10 ms, up to 1 s when the bus does not
answer): for daemons started outside the session, not for a window that should open at once.

### Restart of a resident app

```python
ok, detail = restart.restart(["/usr/bin/python3", SCRIPT, "--daemon"], "nfua-x",
                             quit=lambda: instance.ask(SOCK, "QUIT"),
                             alive=lambda: instance.ask(SOCK, "PING") is not None,
                             restart_on_failure=True, description="NFUA X")
```

### A test suite

```bash
#!/bin/bash
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
out=$(nfua_noscreen python3 tests/test_logic.py 2>&1);                      nfua_count "$out" "$?"
out=$(nfua_offscreen python3 tests/test_ui.py 2>&1);                        nfua_count "$out" "$?"
out=$(nfua_hidden --app nfua-x --timeout 300 -- python3 tests/gui.py 2>&1); nfua_count "$out" "$?"
nfua_summary                      # prints "N passed, M failed", returns 0 only when M = 0

# 0.1.27: pass the step's exit status ("$?" right after the step, or rc=$? kept for later): a
# step that exits non-zero without a FAIL, shows a traceback / segfault, or prints no result
# line is one more failure (nfua_count says which).
```

**A private system bus with Gio (found by the Network chat, 2026-11-19).** Gio's shared bus
connection (`Gio.bus_get_sync(Gio.BusType.SYSTEM)`, `DBUS_SYSTEM_BUS_ADDRESS` pointing at a
test's own bus) has exit-on-close ON: when the test stops its private bus, the app under test
gets SIGTERM and the suite ends without its result line. An app that may outlive its bus (and
every test that stops one under a running app) calls `conn.set_exit_on_close(False)` on that
connection. The library's harnesses give a private SESSION bus only; a system bus is the
suite's own.

**The end of a Qt test file (0.1.26): `qt_exit(t)`, not `sys.exit(t.finish())`.** A plain exit
lets Python take PyQt apart in an order nobody chose; test processes segfaulted there in
several projects (coredumpctl, 2026-11-16: gui_test.py, visual.py, theme_test.py,
disable_gui_test.py), after every check had passed. `qt_exit` closes and deletes every
top-level window while the QApplication still stands, calls app.quit(), runs the cleanups
(offscreen.setup's throwaway folders among them), flushes the result line and ends with
`os._exit`. Workers: `qt_exit(t, threads=[...])`.

```python
from nfua_common import testing
...
testing.qt_exit(t)               # t = Checks(...); or an exit code
```

The windows are HIDDEN, not closed (0.1.30): no closeEvent runs, so an app window with unsaved
changes cannot stop the test with its "Save changes?" prompt. `qt_exit(t, close=True)` closes
them (the app's own close path runs; a prompt there then waits for a person).

**Throwaway folders are swept (0.1.26).** `offscreen.setup()` removes, once per process,
`/tmp/nfua-run-*` and `~/.cache/<name>-test/off-*` folders of earlier runs that are this user's,
real folders, with nothing in them newer than an hour, and used by no process of this user
(environment, working folder, open files): a run that ended through `os._exit` or a crash
never got to remove its own (46 + 150 had piled up). Its own folders are removed through
`atexit` AND `leave.at_exit` (so also after `leave()` / `qt_exit`). `offscreen.leftovers()` /
`offscreen.sweep()` take `tmp=` / `cache=` for tests.

`nfua_hidden` options: `--app NAME --work DIR --screen WxH --dpi N --scale N --no-wm --xfsettingsd
--no-bus --real-home --look fonts,icons,themes --allow SERVICE --env K=V --pass NAME --path DIR
--timeout S --keep`. Inside: `$W` (work folder), `$REAL_HOME`, `$HOME` (throwaway), `$DISPLAY`
(never `:0`), PATH with power stand-ins first. What it guarantees is written at the top of
`nfua_common/testing/hidden.py`.

**The real look is readable, never writable through the sandbox (0.1.11).** The user's own
icons, themes and fonts are NOT inside the sandbox HOME any more: `$W/look/icons|themes|fonts`
point at the real folders and are found through `XDG_DATA_DIRS` (fonts: through a file in the
sandbox's fontconfig folder). The sandbox's own `~/.local/share/icons`, `themes` and `fonts`
are empty real folders, so an installer under test writes its icons into the sandbox even
without a fence. (Before 0.1.11 they were links into the real folders and such a test wrote
REAL icon files.) Nothing in a test may write under `$W/look` or `$REAL_HOME`. A test that
needs an icon to be in `$XDG_DATA_HOME/icons` itself copies that one file there. `--look
fonts` still limits what is readable.

**`XDG_DATA_DIRS`: add, never replace.** The harness's own share folder (`$W/share`) is first
in that variable and holds the files that keep the desktop portal and the keyring from being
started on the private bus. A suite that sets `XDG_DATA_DIRS=/my/dir` for the whole session
(`--env`) drops them (`$W` is not known outside), so put your folder in from inside the
command: `export XDG_DATA_DIRS="/my/dir:$XDG_DATA_DIRS"`.
Since 0.1.11 the session checks itself at the end: if a blocked service owns its name on the
private bus, or left `doc` / `keyring` in the private runtime folder, the run prints
`hidden: FAIL: blocked service(s) ran in this session: …` and exits **97** whatever the suite
printed; the work folder is kept (`$W/blocked-ran` has the names). A test that needs one of
them on purpose says `--allow NAME`.

### Visible is not painted (waiting for a window in a test)

`isVisible()` is true right after `show()`; the first paint comes later. An app whose command
socket answers quickly is asked for its numbers before anything is on the screen (the Action
Center's STATS, after its move made the server faster). Wait for the paint, not for the window:

```python
self.paint_watch = widgets.PaintWatch(self)             # in the app's window (nfua_common.qt.widgets)
... "painted": self.paint_watch.painted                 # in its STATUS answer; tests wait for it

widgets.wait_painted(win, 5.0)                          # a test in the app's own process
hidden.wait_painted(window_id, 5.0)                     # from outside, by the picture (testing.hidden)
```

```bash
nfua_wait_painted "$WINDOW_ID" 5 || echo "not painted"   # bash form, inside nfua_hidden
```

The outside form looks at the picture (more than one colour), so a window that really is one
flat colour never passes it: use the app's `painted` status there.

### Never kill by name (in a test: by pid, or the session's own way)

`pkill` and `killall` reach every display. On 2026-11-15 a probe inside a hidden session ran
`pkill -9 -f "^xfce4-session"` meaning its own test session; it killed the user's real desktop
session, every chat died and the PC had to be reset. The harness had been used correctly:
nothing in it stood between a name and the real session. Since 0.1.15 something does:

- Inside `nfua_hidden`, `pkill` and `killall` are stand-ins (`$W/guard`, first on PATH, before
  `--path` folders). They signal only processes of THIS session (its DISPLAY or `$W` in
  `/proc/<pid>/environ`, or a descendant of the harness), never the session's X server, the
  harness or the caller's own parents, and print one line when they left others alone:
  `pkill: nfua_hidden: left 1 matching process(es) outside this hidden session alone (pid …)`.
  An option they do not know is refused (exit 2), nothing is signalled.
- The documented way needs no pattern: exact names, TERM, then KILL after 2 s.

```bash
nfua_kill_session_procs xfce4-session explorer.py      # inside nfua_hidden
```
```python
from nfua_common.testing import sessionkill
sessionkill.kill_session_procs("xfce4-session")
```

The rule itself is unchanged: **kill your own processes by pid** (keep the `Popen`, or `$!`).
The stand-ins cannot stop `/usr/bin/pkill` called by its full path, a kill outside the
harness (there `~/.local/bin/pkill` refuses session-critical names in Claude sessions), or a
suite that replaces PATH. Add to PATH, never replace it.

### Real keys in a test (never `xdotool key`)

```python
from nfua_common.testing import keys          # inside nfua_hidden only
keys.target(int(win.winId()))                 # each press waits until this window is active
keys.press("F11"); keys.press("alt+d"); keys.press("ctrl+shift+Escape")
with keys.held("alt"):                        # or keys.hold("alt") ... keys.release("alt")
    keys.press("Tab")
keys.type_text("report 2026")                 # characters; Shift and layout group as needed
keys.layouts("us,ua"); keys.group(1)          # the session's layouts, Ukrainian active
keys.type_text("привіт")                      # alone is enough since 0.1.11: ua is added on demand
keys.press("alt+d")                           # the D KEY: access keys must work in both groups
```

```bash
nfua_key --title Notepad press ctrl+s          # bash, inside nfua_hidden
nfua_key type 'some text';  nfua_key hold alt;  nfua_key press Tab;  nfua_key release alt
```

- A key is named by the FIRST layout and pressed by position, as a keyboard does; `type_text`
  goes by character. After a press the test still has to let the app's loop run (`spin`).
- `keys.press` blocks while it waits for the target window: when the test process IS the app,
  activate the window first (`widgets.raise_window(win)`) and let the loop run.
- Timing tests: `keys.down("ctrl")` / `keys.up("ctrl")` are the bare events (no wait for the
  window, no pause); `keys.hold(name, settle=0)` skips the 30 ms pause after the press.
- `keys.hold` and `keys.press` wait for the TARGET window: set `keys.target(...)` to the window
  that is in front before holding a modifier for a mouse action in another window.
- The mouse: `from nfua_common.testing import mouse`; `mouse.click(x, y)`, `mouse.drag(a, b)`,
  `mouse.scroll(-3)`, `mouse.move(x, y)`, in DEVICE pixels of the hidden screen
  (`(widget.mapToGlobal(p)) * devicePixelRatioF()`); bash `nfua_mouse click X Y`. A test whose
  own process is the app sleeps during a drag, so Qt merges the moves it finds queued: check
  the press, a move and the release, not a count of moves.
- A modifier is released at once when the press or the `held` block ends. A test that holds
  Ctrl during a MOUSE drag keeps it held about 0.3 s past the button release
  (`keys.hold("ctrl")` … drag … `time.sleep(0.3)` … `keys.release("ctrl")`): Qt asks for the
  modifiers when the drop arrives, not when the button goes up (found by the Desktop: "Ctrl held
  at the drop copies").
- It raises `keys.Refused` for `:0`, for a display that is not the session's own
  (`$NFUA_HIDDEN_DISPLAY`) and for an X server that is not Xvfb. Why not xdotool:
  DIFFERENCES.md H16.

## Commands

```bash
python3 <apps>/nfua-common/install-library.py          # install.py until 0.2.31 (0.2.32, H-31)
```

The name has a hyphen on purpose: every app puts this folder on `sys.path`, and the old
`install.py` here was what an app's own `import install` found. Nothing importable named after a
plain module may sit at the library's root (`tests/test_installed.py` checks it).

installs the `nfua_common` command (`~/.local/bin/nfua_common`) and `nfua-fonts`
(`~/.local/bin/nfua-fonts`, font smoothing; 0.1.22) and `nfua-scale-signin` (the sign-in step of the
shell-wide scale; 0.1.23); `--status`, `--undo`. Apps do not need them.

```bash
nfua_common --test
```

runs `tests/all.sh` (also `nfua_common --test neutral|qt|hidden`, `--version`, `--where`,
`--hidden …` = the harness).

### Access-key underlines (house rule, every app with `&` labels)

The underline of an access key (the F of File, the O of OK) is not drawn all the time: only
while Alt is held or the menus are used from the keyboard. One call, before the style sheet:

```python
from nfua_common.qt import accesskeys
app = QApplication(sys.argv)
accesskeys.install(app)                      # wraps the app's style, watches the keys
app.setStyleSheet(...)
```

- The app has its own proxy style: derive it from `accesskeys.Style` and pass the object,
  `accesskeys.install(app, style=MyStyle("Fusion"))`. When it overrides `styleHint` or
  `drawItemText` it calls the base class.
- The app paints labels itself (hard-pixel menus): `accesskeys.install(app, style=False)` if
  it has no Qt-drawn labels at all, and in its painting
  `draw_text(p, rect, accesskeys.flags(my_flags), "&File", ...)`; `accesskeys.plain("&File")`
  for measuring. Widgets are repainted when the state changes.
- Covered: menu bar, menus, push buttons, check boxes, radio buttons, group boxes, tabs, labels
  with a buddy. Access keys keep working while hidden. Tested with real keys under xfwm4
  (`tests/hidden_accesskeys.py`: copy its pattern for the app's own check).

### Numbers, dates and times (house rule)

The user chooses the format once, on the Region page of Settings
(`~/.config/nfua-shell/region.json`: `numbers` and `dates`, each a locale name or `system`;
[REGION.md](REGION.md)). An app never hard-codes a format and never changes the process
locale (`setlocale`, `QLocale.setDefault`) to get one. It writes everything through `fmt`:

```python
from nfua_common import fmt
fmt.num(1053.8)            # '1,053.8'  (uk_UA: '1 053,8')      fmt.num(4, 2) -> '4.00'
fmt.size(n)                # '1.13 GB'   fmt.size_kb(n) '1,234 KB'   fmt.byte_count(n)
fmt.rate(bps)              # '1.46 MB/s' fmt.rate(bps, bits=True) '12.3 Mbps'
fmt.percent(45.2)          # '45%'
fmt.date(t)                # '11/05/2026'   fmt.date(t, long=True) 'Thursday, November 5, 2026'
fmt.time(t)                # '2:05 PM'      fmt.time(t, long=True) '2:05:09 PM'
fmt.datetime(t)            # date + ' ' + time;  t = None (now), seconds, struct_time, datetime
fmt.strftime("%B %Y", t)   # an own form with the region's names
fmt.first_weekday()        # 0 = Monday ... 6 = Sunday (the user's week_start setting, else the region's)
fmt.twelve_hour()          # True with AM / PM (the user's clock setting, else the region's); fmt.am_pm()
fmt.region()               # {'numbers': 'en_US', 'dates': 'uk_UA', 'settings': {...}, 'file': ..., 'pinned': False}
```

- A change is followed without a restart: the file is checked on every call, so the next
  refresh shows the new format. A window that wants to redraw at once:
  `off = fmt.on_change(self.refresh)` (Qt or GLib main loop; `off()` when the window goes).
- Spin boxes: `widgets.region_numbers(spin)` (again from the `on_change` callback).
- Sort and parse by the value, never by the text.
- Not for anything on screen: `locale.format_string`, `'{:n}'`, `time.strftime` with
  `%x %X %c %a %b %p`, `QLocale().toString(...)`.
- **Tests:** `nfua_hidden`, `nfua_offscreen`, `nfua_noscreen` and `offscreen.setup()` pin
  `NFUA_SHELL_REGION=en_US:en_US`, so texts in a suite do not depend on the machine or on the
  user's choice. A test of another format sets `os.environ["NFUA_SHELL_REGION"] = "uk_UA"`
  (or `"en_US:uk_UA"` = numbers:dates); a test of the file itself sets it to `""` and writes
  the file in its throwaway config folder (`fmt.region_file()` must not be the real one).
  **The variable must be EMPTY, not unset**: every harness pins en_US, and while it is
  pinned the region file is never read (a suite that writes the file and sees no change has
  hit this; the Desktop's move did). Bash: `NFUA_SHELL_REGION= nfua_offscreen …`; a hidden
  session: `nfua_hidden --env NFUA_SHELL_REGION= -- …`; Python: `os.environ["NFUA_SHELL_REGION"] = ""`
  after `offscreen.setup()`.
- **Settings app only:** `fmt.set_region(numbers=None, dates=None)` writes the file (atomic,
  other keys kept, ValueError for a locale that is not installed), `fmt.locales()` lists the
  names to offer, `fmt.Region("uk_UA", "uk_UA").num(...)` formats the sample block for a
  choice not yet saved. No other app calls `set_region`.

### Dark / light mode (house rule; contract `<apps>/notes/theme-mode.md`)

One file for the whole shell, `~/.config/nfua-shell/theme.json`: `{"apps": "dark"|"light",
"shell": "dark"|"light"}` (the reference's app mode and shell mode). Missing file, key or a bad
value = dark. Only the Settings app writes it (`theme.set_mode`). Every app follows it live:

```python
from nfua_common import theme
from nfua_common.qt import mode as qmode

def restyle(c, m):                                  # the app's ONE place that applies colours
    app.setStyleSheet(theme.style_sheet(font=theme.FONT, light=(m == "light")) + MY_QSS % c)

stop = qmode.follow(app, restyle, which="apps")     # palette + restyle now and on every change
st.update(theme.status_fields("apps"))              # --status: "theme": "light", "theme_which": "apps"
```

- `theme.mode(which)`, `theme.is_light(which)`, `theme.colours_now(which)` (the full table,
  `DARK` or `LIGHT`), `theme.named(mode)` (the contract's named colours as plain `#rrggbb`),
  `theme.modes()`, `theme.on_change(fn)` / `off_change` (Qt or GLib, no polling),
  `theme.gtk_css()` (`@define-color nfua_…` lines), `theme.contrast(a, b)`.
- Text on the accent colour: fill `accent_text_bg`, text `accent_text` (both tables and
  `named()`, `@nfua_accent_text_bg`). White on the accent `#0078d7` itself is 4.499, under the
  4.5 rule; light uses `#0067c0` (5.67). Dark keeps `#0078d7`, the look before the switch.
- The stop function of `on_change` is safe at any time, also inside the callback; nothing is
  called after it. The watcher watches the folder `mode_file()` named when the first
  callback was added: after changing `$NFUA_SHELL_THEME_FILE` or `$XDG_CONFIG_HOME` while
  listening (a test), call `theme.rewatch()`. `on_change` is called on the main thread.
- `python3 -m nfua_common.theme --json | --mode [apps|shell] | --css [dark|light]` for readers
  that are not Python. The Task Manager reads the file itself.
- `qmode.palette(which, mode=None, colours=None)`, `qmode.qcolors(which)`,
  `qmode.follow(app, restyle, which, set_palette=True, colours=fn)`.
- Rules: every interface colour in one table with a value per mode; nothing fixed when a
  widget is built; glyphs and generated pictures take their colour from the table. An app
  without a light look does not follow: it stays dark and reports
  `theme.status_fields(which, has_light=False)`. The system's qt6ct palette is never written
  and not relied on: start inside `widgets.plain_platform_theme()` and set your own palette.
- **Tests:** every harness pins `NFUA_SHELL_THEME=dark`. The other look:
  `NFUA_SHELL_THEME=light` (or `apps:shell`, e.g. `light:dark`; a hidden session:
  `nfua_hidden --env NFUA_SHELL_THEME=light`). The file itself: the variable EMPTY and
  `NFUA_SHELL_THEME_FILE` or the throwaway config folder; never the real file.

### Embedding in Computer Management (0.1.26)

Computer Management (`<apps>/nfua-compmgmt`, DESIGN.md) shows the admin apps inside its
window: each runs as its own process, started with `--embed-into SLOT --embed-top TOP`, and
creates its main window inside the host's slot. An app's hook has four parts (exact patches:
`nfua-compmgmt/proposal/hooks/<app>.patch`, sent by the coordinator):

```python
spec = embed.parse(sys.argv)          # run.py, first thing: None when not embedded
# embedded: no single-instance lock, no hand-over, no socket server
qembed.attach(win, spec, command=command, quit=quit_now, tree=win.nav, toolbar=win.toolbar,
              pane=win.pane)          # instead of win.show()
if qembed.is_embedded(win): return    # first line of save_state(): the place is the host's
```

The wire (stdin / stdout lines), the exports (menus, toolbar, tree), the dialogs' transient
parent and the ways out are in the text of `nfua_common/qt/embed.py`. Rules that matter for the
app: end the loop with `leave.quit_loop()` (`app.quit()` does not end it for an embedded
window), never write protocol lines yourself (attach() takes fd 1 for the wire; a print() lands
in the host's log), X11 only (attach() raises RuntimeError elsewhere: show the own window).

### An app that draws at its own scale ("model B")

An app that calls `scale.qt_scaling_off` gets everything in device pixels, so it says so in
two places:

```python
app.setStyleSheet(theme.style_sheet(scale=m.s, font=theme.FONT, font_px=12))   # every length x scale
TMP = offscreen.setup(app="nfua-x", model="B")     # tests: Qt 1:1, NFUA_X_SCALE=2
```

`theme.scaled(factor)` gives the multiplied `METRICS` for the app's own style sheet text.
Model A apps (Qt scales) change nothing: `theme.style_sheet()` and `offscreen.setup(app)`.

## Changes

**0.2.43** (2026-11-28, dev; NFUA M3: the staged-install gaps the wave 1 groups reported; `installer.Stage`
only, so nothing on this PC's live code paths changes)
- **`Stage.code()`** no longer copies a git worktree's (or submodule's) `.git` FILE (`".git"` added to
  `CODE_SKIP_GLOBS`; a `.git` folder was already skipped) nor the top-level `packaging/` folder (the
  package description the pipeline reads from the repo; `"./packaging"` in `CODE_SKIP`, so only the top
  one: a vendored Python package named `packaging` deeper down still ships). Rule of `skip` and
  `extra_skip` (now the same for both): a bare name is a FOLDER at any depth; an entry with a `/` is one
  path from the top, a folder or a file: `"./install.py"` (a top-level file), `"./packaging"`,
  `"icons/src"`. The apps' own `"packaging"`, `"./.git"` and `CODE_SKIP_GLOBS + (".git",)` skips still
  work and can go at the next touch. Proved against a frozen copy of 0.2.42's `code()`
  (`tests/fixtures/stage_code_0242.py`): the same files, bytes and modes except the `.git` files and
  `packaging/`, on a fake tree and on the real taskbar / filedialog / cursors / run worktrees (read
  only). Every wave 1 app already skipped `packaging/` itself (none ships it on purpose).
- **`Stage.link(abs_path, target)`**: a relative symlink inside DESTDIR (cursor aliases,
  `/usr/bin/x -> ../lib/nfua/x/x`). The path goes through `path()` (only /usr or /etc, not /usr/local);
  an absolute target, a target climbing above `/`, or one leading out through an already staged link is
  refused; the target may be staged later (the lint flags a link still dangling at the end); a file or
  link there is replaced, a folder refused; listed in `files`. Makes the same links as the cursors
  package's own `_stage_link` on every target that one accepts (which also refuses any `..`).
- **`Stage.dbus_session_service(bus, exec, systemd_service=None)`**: `SystemdService=<unit>` after
  `Exec=` (dbus asks the user's systemd for that unit: the file dialog's activation file); a name that is
  not a `*.service` unit name is refused; without it the text is byte for byte 0.2.42's.
- **The library's own K1 stage (P0: a fresh install had no `/usr/bin` commands, so the display scale never
  applied)**: `python3 install-library.py --system --destdir DIR` stages python3-nfua-common: `nfua_common`
  → `DIR/usr/lib/python3/dist-packages/nfua_common` (the same 166 files as the ISO's copy staging: no
  `tests`, `*.md`, `data/legacy-names.txt`) and the user install's three commands as `/usr/bin` wrappers
  on the installed module: `nfua-scale-signin` = `exec /usr/bin/env NFUA_SCALE_LAUNCHER=1 /usr/bin/python3
  -P -m nfua_common.signin "$@"`, `nfua-fonts` (same with `NFUA_FONTS_LAUNCHER=1`, `nfua_common.fonts`),
  `nfua-common` (`-m nfua_common`); `-P` keeps the start folder off `sys.path`. The file stays
  `install-library.py` (0.2.32 H-31: nothing named `install` at the library's root), so the pipeline calls
  it by that name. `Stage.code(dest=)` (an absolute /usr folder in place of `/usr/lib/nfua/<app>`).
  K2: `packaging/package.toml` (python3-nfua-common, architecture all, Depends python3, Recommends
  python3-gi + python3-pyqt6, version auto = `__version__`; was the pipeline's overlay). Tested from the
  staged tree: `--where` / `--version` / `--help`, `--dry-run`, and `--sh` at 1.5 and 2.0 in a fake HOME
  with a stand-in xfconf-query (exports; /Xft/DPI 144 then removed, frame theme NFUA-150 then NFUA).
- `packaging.stage_report()` warns when a D-Bus service file's `SystemdService=` unit is not staged
  (`/usr/lib/systemd/user` for the session bus, `/usr/lib/systemd/system` for the system bus).

**0.2.42** (2026-11-27, dev; NFUA M3 wave 0a: packaging foundations, contracts K1 K2 K4 K5, Q5)
- **K1 staged install** (`installer.Stage`, used by `install.py --system --destdir DIR`; no app uses it
  yet, so nothing changes on this PC): `autostart()` writes `/etc/xdg/xdg-nfua/autostart/<name>.desktop`
  (the NFUA session's own config folder) with `OnlyShowIn=XFCE;` (+ NoDisplay / StartupNotify as before);
  an OnlyShowIn without XFCE or a NotShowIn with it is refused (xfce4-session 4.20 compares against a fixed
  XFCE: the old `/etc/xdg/autostart` + `OnlyShowIn=NFUA;` entries would never start). New:
  `helper(name, source|text)` → `/usr/libexec/nfua/<name>` (name starts with `nfua-`), `helper_path(name)`,
  `dbus_system_service(bus, exec, user="root")` → `/usr/share/dbus-1/system-services`,
  `dbus_session_service(bus, exec)` → `/usr/share/dbus-1/services`, `dbus_policy(bus, text|source)` →
  `/usr/share/dbus-1/system.d` (default policy: root owns, everyone may call; XML checked, must name the
  bus), `polkit(id, text|source)` → `/usr/share/polkit-1/actions` (XML checked), `system_unit` →
  `/usr/lib/systemd/system`, `user_unit(name, text|source)` (never enabled), `system_defaults(rel, ...)` →
  `/etc/xdg/nfua/<short app>/` (conffile), `conffiles()`, `short`; compiled parts: `scratch()`
  (`DIR/.nfua-build`, removed when `system(st)` returns), `build_env()` (PATH + SOURCE_DATE_EPOCH kept,
  C.UTF-8, HOME / TMPDIR in the scratch folder, nothing else inherited), `build(argv)`,
  `cc(out, sources, defines={"RUN_PY": ...})` (installed paths baked in as C strings), `add_built(path)`.
  `path()` refuses `/usr/local`; `code()` skips `*.md`, `*.orig`, `*.rej`, `*~`, `.gitignore`,
  `.gitattributes` and takes `extra_skip=("shots", "icons/src")`.
- **`paths.helper_path(app, name, layout=None)`**: `/usr/libexec/nfua/<name>` when the library runs from
  an installed package, `/usr/local/libexec/nfua-<app>/<name>` (this PC's helpers, unchanged) from a
  checkout; `helper_layout()`, `helper_paths()`, `$NFUA_HELPER_LAYOUT` (tests).
- **K4 `session.is_live()`**: `boot=casper` as one word on /proc/cmdline (`$NFUA_SYSROOT` for tests).
- **K5 `nfua_common.automation`**: the agent-session guard under a neutral name; the marker prefix and
  the messages' label live in `data/automation.txt`. `session_problem` / `refuse` / `Refused` are the
  installer's 0.2.41 rule (proved equal on 28 environments / fake proc trees against a frozen copy,
  `tests/fixtures/guard_0241.py`); `in_tree()` is the root helpers' `claude_in_tree` walk (equal on 10
  chains). Old names stay as aliases in `installer` (a test that replaces
  `installer.claude_session_problem` still steers `refuse_claude_session`).
- **K2 `packaging/package.toml`**: template `nfua_common/data/templates/package.toml`, validator
  `nfua_common.packaging` (unknown keys, required name / summary, Debian names, one-line summary, brand
  terms and personal details in summary / description, architecture all | amd64, version auto | a
  native version, one Debian relation per list item, `[[hotkey]]` key in xfconf syntax with known
  modifiers, duplicate keys, types; maintainer script parts parse as POSIX sh, no other files in
  `packaging/`), and `stage_report(DIR, arch)`: the K1 layout lint (only /usr + /etc, no /usr/local,
  tests, .git, byte code, `*.md` outside /usr/share/doc, scratch; autostart only in the session folder
  with XFCE; wrappers, `.desktop` Exec (+ desktop-file-validate), D-Bus Exec / Name / policy, polkit XML,
  units not enabled, ELF only in amd64 and x86-64, no dangling links).
- **K2 follow-up (same version)**: the validator applies the ISO pipeline reader's rules exactly
  (nfua-iso `nfua_iso/pkgtoml.py` at 1a72f5d): `description` REQUIRED; optional `main` (repo-relative
  file); summary at most 80 characters (a problem, was a warning); section from the reader's list of
  Debian sections; version digit first, then letters, digits, `. + ~` (no epoch, no revision); one
  relation per item with `:any` only, no `[arch]`, alternatives only in depends / recommends / suggests,
  provides only `(= version)`, no package twice; hotkey modifiers spelled exactly
  Primary|Control|Shift|Alt|Super|Mod1-5|Hyper|Meta, duplicate = same spelling (one chord spelled two
  ways is a warning); command one line starting with a letter, digit or `/`, no tabs; a maintainer
  fragment with a `#!` line or that is a link is a problem. New `packaging.resolve_version(repo_dir,
  data)` (= the reader's `base_version`: explicit version, else the repo's VERSION file, else
  `__version__` / `VERSION` in `main`, else "0"; errors raise `VersionError`); `check_repo()` reports
  it as `"version"`. The test runs every fixture through the reader too when its repo is beside the
  library (46 files, 9 version cases agree).
- **`nfua_common.testing.stage`**: the `system_stage` step of every app's suite (plan 3.1 step 8): stages
  with `python3 -I -B` and a fresh HOME, checks nothing went into HOME, the real /usr, /etc and the
  real home's install folders are unchanged, and the lint is clean.
- **wire template** `nfua_common/data/templates/wire.py`: `$NFUA_COMMON`, else the `nfua-common` folder
  beside the app, else the installed library; no home-folder fallback (the sweep of the apps' copies
  is a later wave).
- **Fonts (Q5)**: `fonts.FREE["ui"]` = Liberation Sans, then Selawik (was Selawik first). Only a role
  whose choice and twins are all missing reaches it; this PC's real mapping is unchanged (tested on
  its read-only xsettings file + fontconfig: ui Arial chosen, mono Liberation Mono, serif Liberation
  Serif).

**0.2.41** (2026-11-27, dev; NFUA Wave B0 items L1-L5)
- Folders (`legacy.xdg_dir`, so `paths.shell_dir` / `shell_file`, `taskbar.geometry_file`,
  `qt.marks`): a brand-new user (neither the new folder nor any old one exists) gets the NEW
  folder. Until 0.2.40 the first old name came back, so a fresh account created the pre-rebrand
  config / state / cache / runtime folders. An old folder that exists is still used while the
  new one does not (the move copies it); once the new one exists it wins, as before.
- Fonts without a fixed name: `theme.FONT` and `qt.crisp.FAMILY` (the family of `crisp.ui_font`
  / `px_font` when none is given) are `fonts.family("ui")` (read when asked; re-resolved when the
  roles file or the desktop's xsettings file changes; "sans-serif" when nothing resolves). New
  `theme.ui_font_family()`, `crisp.default_family()`; an app may still set `crisp.FAMILY`.
  This PC: the desktop's font, unchanged. A test HOME without the desktop's xsettings file now
  gets the ui role's free default (Liberation Sans) where it got the fixed name.
- `crisp._ratio()` (text_width / line_height without a widget or dpr): the widget's ratio, else
  the ACTIVE screen's (the focus window's screen, else the primary screen), 1.0 without an
  application (`crisp.screen_dpr()`). Until 0.2.40 a fixed 2.0: such a call measured for a
  200 % screen everywhere. This PC (one screen at 2.0): the same numbers.
- `fmt.on_change`: the stop-safe Qt watcher of `theme.on_change` (signals blocked and
  disconnected, paths removed, then deleteLater; GLib: the handler disconnected first) and
  `fmt.rewatch()`. Until 0.2.40 a stopped Qt watcher stayed connected and a pending change after
  `gc.collect()` ran on freed objects (segfault under a bare processEvents()).
- `qt.filedialog`: the wait for the user's answer ends when the portal leaves the bus
  (NameOwnerChanged of org.freedesktop.portal.Desktop: auto = Qt's dialog takes over, portal only
  = cancelled with the reason) or the application is closing down (`closingDown()`, no
  application any more: cancelled, no new dialog). Until 0.2.40 a portal that died mid-dialog
  left `_pump()` turning forever. A connection without a unique name is `PortalMissing` (was a
  TypeError); GLib.Error, gi's RepositoryError and TypeError from the attempt fall back to Qt's
  dialog like a missing portal. Stand-in portal: `PORTAL_MODE=die` / `hang`.
- `fonts.desktop_font()`: the style words at the end of the desktop's font name are dropped
  (`fonts.parse_font_name`, `fonts.STYLE_WORDS`: weight, style, variant, stretch, gravity
  names; a comma ends the family list). "X Regular 9" was the family "X Regular", which no font
  has, so the role fell through to a stand-in.
- `config.path(app, "windows.json")` with `$<APP>_CONFIG` set: `<that file's folder>/<its name
  without .json>.windows.json` (`config.PLACES_FILE`). Until 0.2.40 it was the settings file the
  variable names, so `qt.winstate.remember` merged its places into it and replaced it when it
  was broken; `remember()` never replaces the app's settings file now.
- Font smoothing: fontconfig gets the hint style too (`fonts.WANT`): "off" = antialias false +
  **hintfull** (hard pixels: uniform 1 px stems of digits at 100 %), "on" = antialias true +
  hintslight. `layers()["fontconfig"]["agree"]` checks both (a missing hintstyle block counts as
  fontconfig's own hintslight); `switch()`'s plan names it. This PC: `~/.config/fontconfig/
  fonts.conf` holds hintslight under "off", so `nfua-fonts --status` shows fontconfig "agree":
  false until the next `nfua-fonts --smoothing off` (Settings > Fonts or the Fonts folder), which
  changes exactly that one value to hintfull (backup + `--undo` as always). Nothing is applied by
  the library release itself.
- Tests: fresh-user folders on a fake HOME, desktop font names, fmt watcher stopped + gc.collect,
  hintfull plan / agreement, windows.json beside an overridden settings file, crisp family +
  ratio at screen factors 1 and 1.5, portal leaving mid-dialog / closing down / the three
  errors (stand-in portal on the hidden session's private bus); the watcher scripts' core limit
  is 1 byte (was 0, which still reaches systemd-coredump).

**0.2.40** (2026-11-26, dev; NFUA Round 2 Wave A items 1-3)
- X display wait (`x11`): every try is the full X11 connection setup with this process's
  Xauthority cookie (0.2.38's first try only connected to the socket, so a relog / user switch
  with the login screen's or another user's server on :N passed and Qt aborted with
  "Authorization required"); a refusal is a failed try (`refused: <the server's reason>`). The
  ~40 ms 0.2.38 avoided is an X server's reset after its last client closed (test screens only):
  with any other client connected a full setup costs ~0.06 ms. No `$DISPLAY` (and no
  `$WAYLAND_DISPLAY`): a GUI lock holder ends with the one line + 75 at its first window toolkit
  import. Bounded: failed waits in a row are counted per app (`$XDG_RUNTIME_DIR/nfua/display-wait/
  <app>.fails`, a success clears it, 5 min stale, per restarter: `restarter()`); the (TRIES + 2)th exits 0 with a give-up line
  (`$NFUA_<APP>_DISPLAY_TRIES`, default 5, 0 = never counted); `require_display(app, tries=,
  pause=)` (pause = in-process retries, off by default), `retry_settings`, `failures`,
  `clear_failures`, `fails_path`. README "Waiting for the display at a start".
- Sign-in cursor size (`signin`): 32 x S snapped to the nearest size the ACTIVE cursor theme ships
  (`cursor_choice(s)`, `cursor_size(s)`; the theme from xsettings `/Gtk/CursorThemeName`, else
  `$XCURSOR_THEME`, else "default"; its sizes from the Xcursor files' table of contents on
  libXcursor's path, `$XCURSOR_PATH` else `~/.icons:/usr/share/icons:/usr/share/pixmaps`, following
  `Inherits`); the exact 32 x S when the theme cannot be read. Until 0.2.39: round(30 x S) = 30 /
  38 / 45 / 52 / 60, none of them in NFUA Cursors. With NFUA Cursors (24 ... 96, 11 sizes since
  2026-11-26): 24 / 32 / 40 / 48 / 56 / 64 / 72 / 72 / 96 at 75 ... 300 %. This PC (200 %, NFUA
  Cursors): XCURSOR_SIZE and /Gtk/CursorThemeSize 60 -> 64 at the next sign-in. `plan()` has
  "cursor_size" (how it was chosen).
- Installer (`installer.Installer.autostart`): the user's on / off lines of the entry it replaces
  (`AUTOSTART_USER_KEYS` = Hidden, X-GNOME-Autostart-enabled, X-XFCE-Autostart-Override, from its
  [Desktop Entry]) are kept as they are; Exec and every other key are the new ones. Before, a
  reinstall turned an entry NFUA Startup had switched off (Low-RAM: Hidden=true) back on until the
  next sign-in. An entry turned back on stays on. New `installer.desktop_keys(path, keys)`.

**0.2.39** (2026-11-26, dev; NFUA Part 2 Polish pass item 5: brand-banned.txt privacy clean-up)
- `data/brand-banned.txt` holds generic rules only: the account-name exceptions (`[personal-allow]`
  for the OS long name and for the copyright holder) and the two `[allow-file]` lines of the
  user's local label `old-handle` left the tracked file. The copyright holder rule and the
  `old-handle` allowances belong in the user's LOCAL rules file (`brand-personal.txt` in
  `$XDG_CONFIG_HOME/nfua/shell/`, `--personal-file` prints it); the OS's long name is built in
  (`brand.OWN_NAME_ALLOW` from `OS_LONG_NAME`, a product name).
- `brand.load()`: the local file is parsed on its own and merged after the tracked list
  (`Rules.merge`; before, its text was glued to the tracked text, so a rule before its first
  `[section]` landed in the tracked list's last section); `rules.local` = {path (home as `~`),
  state loaded / absent / unreadable / refused / off, lines, why}; a test guard's refusal of the
  real home is a state, not a crash.
- `brand.parse(text, source="data")`: a bad line (before any section, unknown section, a regular
  expression that does not compile, bad label, bad e-mail / sha256 hash, allow-file without a
  term) is skipped and listed in `rules.problems` ({source, line, text, why}); before, a bad
  regular expression stopped the whole check.
- `brand.personal_file(environ)` follows ENVIRON's `XDG_CONFIG_HOME` / `HOME` (before: always
  this process's environment).
- Reports: `rep["local_rules"]`, `rep["rule_problems"]`; `report_text` header line
  `local rules: ...` and `bad rule line (skipped): ...`; `brand.local_line(loc)`. Exit codes
  unchanged (bad rule lines and a missing local file never fail the check).
- Tests: `test_nfua.py` `test_brand_local_0239` (every tracked file vs this machine's home /
  host / user + `$NFUA_BRAND_PRIVATE_LIST`; built-in long name; merge; missing; bad lines;
  XDG path; guard refusal), `test_brand_personal` (data file: no machine name on any line, the
  allow lines included), `test_brand_personal_029` (copyright holder rule as a local stand-in).

**0.2.38** (2026-11-26, dev; NFUA Part 2 Wave C item 3: X display wait at a start)
- New `x11.wait_for_display(display=None, timeout=8.0, interval=0.25)`, `x11.require_display(app)`
  (exit 75 = EX_TEMPFAIL with one clear line instead of Qt's SIGABRT + core dump), `x11.probe`,
  `x11.parse_display`, `x11.start_gate`, `x11.wait_seconds` (`$NFUA_DISPLAY_WAIT`, 0 = off).
  No libX11, no Qt, no GTK: the X11 connection setup over the server's socket with a timeout on
  every step; the Xauthority cookie is read as libXau picks it.
- `instance.lock(app, path, wait, display=None)`: the lock is the resident start path's display
  gate (README "Waiting for the display at a start"): a GUI lock holder waits for the display
  before its QApplication / GTK, a headless one never does. Measured on a private Xvfb: the gate
  adds 0.03 ms to `lock()` when the display is there; the app's own connect right after it is
  not slowed (0.24 ms vs 0.18 ms).
- Before (live 0.2.37) a stand-in resident with no display ended by SIGABRT (rc -6) at once;
  now it waits and exits 75 (`tests/test_display_wait.py`: late display after 2.5 s → comes up,
  both when Qt is imported before and after the lock; no display ever → 75 in 2 s; a headless
  lock holder is not held up; the harness never tries :0 to :99).

**0.2.37** (2026-11-26, dev; NFUA Part 2 Wave B, the library release: fractional scale fixes and
helpers moved in from the apps)
- `scale.from_xfconf()` = the window scaling factor x /Xft/DPI / 96 when the DPI is set (150 %:
  factor 1 + 144 dpi = 1.5; 250 %: 2 + 120 = 2.5). Before it returned the factor alone (1 at 150 %),
  so `desktop_scale()` was wrong for a caller without a Qt / GDK variable. 200 % here (factor 2,
  DPI 96): 2, unchanged. Only callers that ask xfconf see it: `desktop_scale()` (default
  `ask_xfconf=True`) and `app_scale(..., ask_xfconf=True)` (Alt+Tab's daemon).
- Sign-in (`nfua-scale-signin --sh`): `QT_SCREEN_SCALE_FACTORS` is the factor once per screen slot
  (`signin.SCREEN_SLOTS` = 8, `signin.qt_screen_factors(s)`), printed quoted:
  `export QT_SCREEN_SCALE_FACTORS='2;2;2;2;2;2;2;2'`. Qt reads one factor per screen: a lone "1.5"
  scaled only the first monitor (a second one stayed at 1.0). Checked with Qt 6.10 on a private
  two-monitor Xvfb: the list scales both, a monitor added while the program runs gets its slot's
  factor, extra entries are ignored without a message; one 3840x2160 screen at "2" and at the list:
  the same 1920x1080 logical screen at ratio 2.
- `testing.hidden`: at a fractional `--scale` also `GDK_DPI_SCALE` = S / whole S (1.5: GDK_SCALE 1 +
  GDK_DPI_SCALE 1.5), so GTK text in tests is at the full scale as in a real session (there the
  sign-in writes the rest as /Xft/DPI); before, GTK text in a 1.5 test was at 96 dpi. Whole scales
  unchanged. `hidden.gtk_scale_env(scale)`.
- New: `qt.qround`, `qt.snap_logical(native, base, dpr, mode)` (Start menu + Search), `cpu.flags /
  x86_level / has / level_flags` (System Information + Programs and Features), `elf.isa_needed`
  (Programs and Features), `hw.bluetooth_adapters` (Settings), `input.touchpads / xf_pointer_name /
  touchpad_present` and `airplane.kernel_handles_key` (the volume / brightness indicator),
  `gpu.connectors / gpu.pci_parent` (the hardware setup). The apps keep their copies for now.
- `hw.tool("bluetoothctl")`: an adapter without a driver (or one that did not start) is no longer
  "this computer has no Bluetooth adapter".
- Tests: `test_neutral.py` `test_scale_xfconf_0237`, `test_signin_screens_0237`,
  `test_hidden_gdk_dpi_0237`; new `test_moved.py`; `test_hidden.sh` 1c7 (a GTK 3 label at
  --scale 1.5 is 1.5x its 96 dpi height); `hidden_scale.py` expects the per-screen exports.

**0.2.36** (2026-11-26, dev; NFUA Part 2 Wave A: the GPU gaps the Overlay found, so the Overlay and
Presets keep no app-side GPU rules)
- `gpu.render_numbers`: a card that NVIDIA's driver lists only in /proc/driver/nvidia/gpus (no DRM
  card) is not asked through `nvidia(None)` while its PCI device's power/runtime_status sleeps
  (wake-free read; new `gpu.nvidia_sleeping(env)` -> (bus, state) or None).
- A sleeping NVIDIA card's reading keeps the name the caller's NVML / nvidia-smi reader gave while
  it was awake (per root + PCI bus; was the vendor's plain name), DRM card or not.
- `gpu.render_card` step 2: NVML's process list (`nvidia_pids(slot)`) is not asked for a sleeping
  NVIDIA card (it woke the card, audit H-19).
- The "real GPU" notion: `gpu.REAL_GPU_DRIVERS` (nvidia, amdgpu, radeon, i915, xe, nouveau),
  `gpu.is_real_gpu(c)` (a usable card on one of them, of a known maker), `gpu.real_gpus(cs)`,
  `gpu.real_gpu_cards(env)`, the card dict's `"real_gpu"`. `render_numbers` counts only real GPUs
  (a server's management chip or a USB dock next to one NVIDIA card no longer makes it a
  several-card computer). `usable()` keeps its meaning (Settings' desktop card uses it).
- `gpu.driver_family(cs)`: "nvidia" | "mesa" | "hybrid" | "none" by driver family over the real
  GPUs (Presets' levers); `kind()` keeps its meaning (by maker). `summary()` adds `driver_family`
  and per card `real_gpu`.
- Stand-ins (`nfua_common.testing.gpu`): profiles `bmc-nvidia`, `dock-nvidia`, `nvidia-no-drm`;
  `pci_runtime(root, bus, status)`. Tests `test_gpu.py` `test_real_gpu_0236`, `test_nvidia_sleep_0236`.

**0.2.35** (2026-11-26; hardening audit Part 1 Batch 3 close)
- Brand check data: ACPI hardware ids the firmware reports (`MSFT0101`, the TPM; Device Manager's lookup key)
  are allowed (`\bMSFT[0-9A-F]{4}\b`): a real device id, not a product name.

**0.2.34** (2026-11-26, dev; hardening audit 2026-11-25, Part 1 Batch 3: one Airplane mode, H-39 library part)
- New `nfua_common.airplane`: the Action Center's fixed Airplane mode (H-26: snapshot first, `rfkill block
  all` AND NetworkManager's switches off, back AS THEY WERE, BlueZ fallback when rfkill is refused) moved
  into the library, so the Action Center, the taskbar flyout and Network Settings share one logic and one
  snapshot (`~/.local/share/nfua/shell/airplane.json`; the Action Center's old file is moved there once).
  Calls `state / on / off / set_mode / radios / snapshot_path / load / adopt`, `Nmcli`, `default_run`;
  injection `sysfs= run= nm= bluez= data_dir= old=`. Inside a test harness the default runner refuses real
  system programs. Tests `tests/test_airplane.py` (stand-in /sys + runner + NetworkManager, the replug
  cases, rfkill refused, the move of the old file, the harness refusal).
- H-39: the historical survey texts (SURVEY.md, DIFFERENCES.md, survey/look.md) name the old UI and icon
  fonts by their role ("the classic UI face", "the old icon font") instead of the vendor's font names:
  the brand check's font-name hits 17 -> 0. The one mapping that needs the name as data (`data/font-twins.txt`, a user's
  possible font choice -> its free metric twin) keeps its allow-list entry and reason.

**0.2.33** (2026-11-26, dev; hardening audit 2026-11-25, Part 1 Batch 2: the rest of H-22)
- `scale` (H-22): a fresh user's scale (no scale.json) is no longer snapped to 1 or 2. New
  `scale.fit_scale(w, h, wmm, hmm)` = the login screen's "auto" rule (nfua-greeter `screens.auto_scale`):
  density / 96 dpi in 25 % steps (a step from 0.05 below it), 1 .. 3, at least 720 logical pixels in
  height; without a believable size 2 from 2000 px high, else 1. `default_shell_scale()` applies it to
  the widest connected monitor: 15.6" 1080p and 14" 1920x1200 laptops 1.5 (were 2), 27" 4K 1.75, 32" 4K
  1.5 (was 2), 13" 2560x1600 2, 1366x768 1, headless 1 (0.2.32). A scale.json wins as before (this PC:
  2, unchanged); the harnesses still pin 2. `scale.STEPS` = 1.0 .. 3.0 in 0.25 steps (Settings' list);
  the old name `STAGE1` is the same list (was (1.0, 2.0)). The taskbar draws fractional scales (H-20)
  and the frames have NFUA-125 / 150 / 175. Tests: the greeter's size table, this PC's file, two
  monitors, the cap at 3.

**0.2.32** (2026-11-26, dev; hardening audit 2026-11-25, Part 1 Batch 1: H-03, H-09, H-19, H-22, H-23, H-31, H-38)
- `installer` (H-03): as root (euid 0: sudo drops CLAUDE* from the environment) `claude_session_problem()`
  also walks the parent processes through /proc/<pid>/status PPid up to pid 1 and refuses when any of them
  has a CLAUDE* variable in /proc/<pid>/environ, or when this process itself has one whatever HOME says
  (`sudo -E`). An unreadable environ / status refuses too (fail closed), except with a test HOME. User
  space is unchanged (only the own environment counts, so the coordinator's `env -i` deploys pass), and
  so are the read-only actions of `main_flags` (`--status`, `--…-status`, `--dry-run`). Same calls:
  `refuse_claude_session()` / `claude_session_problem()` take `euid=`, `proc=`, `pid=` for tests.
- `gpu` (H-09): `cards()` and `numbers()` read the wake-free `device/power/runtime_status` first; for
  "suspended" / "suspending" / "error" nothing else of the device is read (no product_name, busy %,
  memory, hwmon) and `render_numbers()` does not call the caller's NVIDIA reader for it. Card dicts get
  "power" (the status, None without the file) and "state" ("" / "powered down" / "unavailable"); the name
  of a sleeping card is the one read while it was last awake, else the vendor's plain name. New
  `gpu.power_state(card_path)`, `gpu.asleep(card)`. The library reads no PCIe link files (the finding's
  PCIe part is Task Manager's C++ reader).
- `gpu.nvidia_present()` (H-19): true only with an entry in /proc/driver/nvidia/gpus or a DRM card with
  vendor 0x10de bound to the driver "nvidia"; a static /dev/nvidiactl alone no longer counts
  (`$NFUA_GPU_ROOT` still roots every path). `encode_card()` follows it. Stand-in profiles
  `stale-nvidiactl`, `hybrid-intel-amd-asleep`; `testing.gpu.card(..., runtime=)`.
- `scale` (H-22): `DEFAULT_SHELL_SCALE` = 1.0 (was 2.0): with no monitor found (headless, VM, no EDID and
  no xrandr) a fresh user gets 1. A monitor's EDID decides as before (a 32" 4K screen: 1.5, snapped to 2
  by STAGE1). STAGE1 stays (1, 2) until the taskbar's fractional fix (H-20). Docstrings say so.
- `signin` (H-23): when the NFUA frame theme for the scale is not installed (and the old family has none
  either), the sign-in step moves to the NEAREST installed theme of ours (a tie takes the larger) instead
  of keeping a stale one; `signin.theme_choice(s, current)` = (theme, why), in the plan as "theme_choice",
  logged in scale-signin.log. The module text no longer claims /Xft/DPI is written x1024 (it is plain dpi;
  xfsettingsd multiplies).
- `install.py` -> `install-library.py` (H-31): every app puts this folder on sys.path, so an app's
  `import install` found the library's installer. The hyphen makes it unimportable; same flags
  (`--status`, `--undo`), same launchers and record. Test: nothing importable at the root.
- `restart` (H-38): when no session program on :0 can give the environment, `session_env()` accepts the
  display of this user's own logind graphical session (local, x11, class user, active / online, :1 .. :98)
  and nothing else: never :99 (Claude's browser) or :100+ (test servers). `restart.logind_display()`,
  `restart.session_display()`. `start_unit(scope=True)` watches systemd-run for SCOPE_SETTLE (0.5 s): an
  early non-zero exit is now a failure (it used to report ok), a running one is reaped by a thread.

**0.2.31** (2026-11-21, dev; rebrand phase 4 wave 2c)
- `install.py`: KEPT is empty: `win10fonts` and `win10scale-signin` are no longer installed (their
  callers ~/.xsessionrc, Settings and System Properties use nfua-scale-signin / nfua-fonts; the
  coordinator moved the old links out at 10:03). They join `win10common` in REMOVED: an install takes
  them away when they are still the files this installer wrote.
- `installer`: a Claude-session guard. `Installer.write / link / xfce_hotkey / undo` and `main_flags` (every
  action but `--status`) refuse with exit 3 and a clear message when the process's OWN environment has a
  `CLAUDE*` variable and `HOME` is the real home (`claude_session_problem()`, `refuse_claude_session()`,
  `ClaudeSessionRefused`). Only its own environment counts, not its parents': the coordinator's deploys run
  through `env -i` and pass. A test HOME passes. Reason: at 10:08 a broken heredoc in a Claude session ran an
  app's install.py and `--undo` on the real home. `Stage` (`--system` into a DESTDIR) is not guarded.
  install.py files that do not use `Installer` can call `installer.refuse_claude_session(app)` themselves.
- Tests: `test_library_install_0226` expects only the new commands after an install over the 0.2.25 state;
  `test_claude_guard_0231` (refused with the real HOME, works with a test HOME or without CLAUDE*, `--status` allowed);
  `hidden_scale` supplies its own `Default-hdpi` base-theme stand-in when the old themes are gone from the PC.

**0.2.30** (2026-11-21, dev; rebrand phase 4 wave 2: the library's last commit of the rename)
- The `win10common` alias package is gone (its `__init__` / `__main__`, the old bash face
  `testing/hidden.sh` with the `w10_*` functions, its copy of protected.txt), with `tests/test_alias.py`
  and the alias parts of `tests/test_hidden.sh` / `tests/all.sh`. Before: no live app imported it
  (checked across every nfua-*, snip and window-memory main); the shell-wide folders were migrated to
  nfua/shell / nfua/common (coordinator); Task Manager 1b83f78 reads only the library's lists.
- The rename table `nfua_common/data/legacy-names.txt` stays (0.2.28): its config / state / cache rows
  for the shell folders until the coordinator retires the old folders, its old process names, env
  names (apps that still read an old variable keep working), and the launcher rows.
- `legacy.prefer_old()` / `NFUA_LEGACY_MIRROR` stay as they are (no caller left; harmless).

**0.2.29** (2026-11-21, dev)
- `qt.winstate`: a program that ends (sys.exit) with remembered windows still alive no longer
  segfaults in PyQt's clean-up (Phone Link's and Folder sharing's place tests, 20261121-034623; the
  same on the live library). An `atexit` hook, which runs before PyQt's own, takes this module's event
  filters off their windows and deletes the remembered windows while Python is still whole. The
  first-show fit timers are owned by the saver (stop once fitted), and the filters ignore events while
  the program is closing.
- Tests: `test_qt_offscreen.py` `test_remember_exit_0229`.

**0.2.28** (2026-11-21, dev; wave 2: preparing the alias removal)
- The rename table moved out of the alias package: `nfua_common/data/legacy-names.txt`
  (`legacy.DATA_TABLE`, read first by `legacy.table_files()`, the bash harness and the alias's own
  hidden.sh). Nothing reads it from `win10common/` any more, so removing the alias package no longer
  removes the table. The table still carries live fallbacks: the shell-wide settings are in
  ~/.config/win10shell (theme, region, scale, fonts) until they are migrated to ~/.config/nfua/shell,
  and the old process names of programs still running under them.
- The units table test is strict again (the shell's units.toml 40fb5ea is live and equal).
- The `win10common` alias package itself stays for now: Task Manager (C++) reads its copy of
  protected.txt, the only list that names the programs still running under old names (win10taskbar,
  win10desktop, win10shell).

**0.2.27** (2026-11-21, dev; rebrand phase 4 wave 2a: callers switch)
- `data/units.json`: no resident starts by an old command any more: Task Manager runs
  `~/.local/bin/nfua-taskmgr --hidden`, the display switcher `~/.local/bin/nfua-settings --project
  --resident` (both commands exist). The library leads the shell's units.toml for these two rows until
  it follows; every other row matches it (incl. the search flyout's `"restart": "own"`, f1e64c5).
- The library's modules, protected.txt and launcher code already try new names first; old names
  remain only in the legacy table and as `install.py`'s KEPT links.
- Tests: `test_neutral.py`: no resident's exec names an old command or script.

**0.2.26** (2026-11-20, dev; rebrand phase 4 wave 1, notes/briefs/nfua-phase4-cleanup.md)
- `install.py`: installs `nfua-common`, `nfua-fonts` (NFUA_FONTS_LAUNCHER=1) and `nfua-scale-signin`
  (NFUA_SCALE_LAUNCHER=1) with the new modules; keeps `win10fonts` (Settings fontspage.py, System
  Properties sysinfo.py) and `win10scale-signin` (~/.xsessionrc) running the same new command
  (`KEPT`, listed by `--status`); removes the unused `win10common` command (only when it is still the
  file this installer wrote). Its record moves from ~/.config/win10common to ~/.config/nfua/common
  (`paths.migrate`); the old folder is renamed `win10common.migrated-<date>`, `--undo` puts it back.
- `paths.retire(app, old)` / `paths.unretire(old)`: what every app's install.py does with its old
  config folder after `paths.migrate`: renamed to `<old>.migrated-<YYYYMMDD>` (only when the new
  folder was copied from it), never deleted; undo gives the name back.
- `data/units.json` = the shell's dev units.toml (9838bfe), row for row: Alt+Tab runs
  `nfua-alttab/nfua_alttab.py`, the Start menu `nfua-startmenu/nfua-startmenu.py` (their wave-1
  names), keys / scroll carry `"restart": "own"` and sit at the end as there. The table test lets the
  library lead only for those two rows until the shell's dev table is live.
- Tests: the shell's units.toml is found with `apps.folder("nfua-shell")`; `test_installed.py`
  `test_library_install_0226` (the 0.2.25 installer's state, the new one twice, --undo, the real
  ~/.local/bin untouched) and `test_retire_0226`.

**0.2.25** (2026-11-20, dev; keys, scroll and the lock screen renamed and live since 20:10)
- `data/protected.txt`: `nfua-scroll`, `nfua-scroll-watch` (nfua-keys, nfua-keys-watch and
  nfua-lockscreen were there); the old names come from the legacy table (`name` rows added for
  win10scroll / win10scroll-watch) and the alias package's own copy, until the switch.
- `data/units.json`: `nfua-keys` (Win key tap opens the Start menu) and `nfua-scroll` (Mouse wheel
  scroll speed) as residents (23); the lock screen runs `nfua-lockscreen/nfua-lockscreen` (the old
  script name is a link). The library leads the shell's units.toml for these three rows until the
  shell follows (the table test names them; every other row must still match).
- `apps.launcher_id(name, environ=None)` (the Explorer's phase 2b plan, notes/briefs/explorer-rebrand-2b-plan.md):
  an old desktop launcher id becomes its new one when the new .desktop file exists (user or system
  applications folder); a new id whose file does not exist yet falls back to the first old one that
  does; anything else comes back as given (a ".desktop" suffix kept). Rows: the new table kind
  `launcher` (legacy-names.txt): `nfua-explorer` <- `win10explorer`, `nfua-explorer-this-pc` <-
  `win10explorer-this-pc` (in the library's table; the shell's table may add more). Also
  `apps.launcher_exists(id)`. The taskbar, Start menu and Settings map their pins / counters with it.
- Tests: `test_neutral.py` (23 rows, unit_for keys / scroll, the lock screen's script, protected
  scroll names under both names); `test_nfua.py` `test_launcher_id_0225` (both directions, a new id
  not installed, ids not in the table).

**0.2.24** (2026-11-20, dev; the window-place sweep's two findings)
- `qt.winstate.remember`: right after the first show, once the window manager has framed the
  window, its WHOLE frame (title bar included) is fitted into the work area
  (`Remembered.fit_frame`): the client shrinks by what the frame adds when it does not fit (the
  minimum size honoured); a first open is centred by its frame, a restored place only moved as far
  as needed. Before, a window taller than the screen got its client trimmed to the work area and the
  frame ran past the bottom edge (Game Mode at 2x); on a 2560x1440 screen at 2x (1280x720 logical)
  Presets' 1180x800 window was trimmed to the top, which looked like the top-left corner.
- Tests: `tests/hidden_remember.py` on four screens with xfwm4 (3840x2160 x2, 2560x1440 x1 and x2,
  1920x1080 x1), in `tests/test_hidden.sh`: framed, whole frame inside the work area, centred,
  re-opened at the same place.

**0.2.23** (2026-11-20, dev)
- Region keys for the Settings Region page rework (brief settings-region-page.md), names as Settings
  proposed: `date_short`, `date_long` (strftime patterns), `decimal`, `group` (one character each),
  `units` ("metric" / "us"), `country` (ISO 3166, stored only); `""` = the format's own. `fmt.Region`
  honours them for every shell app; `fmt.set_region(...)` writes them (ValueError for a bad value: a
  two-character separator, an unknown units value, the same decimal and group ...; a bad value in
  the file is ignored); `fmt.region()` reports the values in force (`.settings` lists a new key only
  when it is set). New: `fmt.temperature(celsius, decimals=0)` ("21 °C" / "70 °F" by the units in
  force), `fmt.units()`, `fmt.extra_problem(key, value)`. Units default to the numbers locale's
  LC_MEASUREMENT. REGION.md updated.
- Brand data: `[allow]` for VS Code's real download host as a quoted data value
  (`vscode.download.prss.microsoft.com`, nfua-install's programs.json); other "microsoft" still counts.
- Tests: `test_neutral.py` `test_region_keys_0223`; `test_nfua.py` brand cases for the host.

**0.2.22** (2026-11-20, dev)
- `qt.winstate.remember(window, app, key, default=(w, h), file="windows.json", maximize=True)`:
  one call before show() makes a top-level window or non-modal dialog open at its last place:
  restores `config.path(app, file)[key]` (a place no longer on any screen comes back inside the
  nearest work area), installs a NormalTracker, saves on hide and close with `config.merge_write`
  (only that key: several windows and processes share one file). A first open gets DEFAULT centred
  on the screen under the pointer (`pointer_area()`, `place_default()`). Returns the saver (call
  it to save now). For the window-place sweep's 17 apps.
- `scratch/` removed (the Calculator proof port of 0.1.x; nothing imported it; the brand-leftovers
  sweep, approved by the user). It stays in the git history (`git show bf69f20:scratch/PROOF.md`).
- Tests: `test_qt_offscreen.py` `test_remember_0222`.

**0.2.21** (2026-11-20, dev; after the 13:19 reboot 7 residents came up outside their fixed units)
- `restart.adopt(app_id, argv, ...)`: call it in a resident's start path AFTER its own "already
  running?" check: when the process runs straight from the session (its login autostart), not in a
  unit of its own, a user manager exists and this is not a test / sandbox / Claude session, the same
  command is started as the fixed unit (units.json name + plain description, its own environment
  cleaned, `NFUA_IN_UNIT=<unit>` as the loop guard) and True comes back: the caller exits.
  Otherwise False (run inline): in its unit already (cgroup), in an OLD unit (a restart moves it;
  stopping that unit here would end this process), the fixed unit already active (never stopped),
  no user manager, not a resident. Test mode records {"op": "adopt", ...} and starts nothing.
  `restart.adopt_reason()` says why it would stay inline; `cgroup_unit()`, `unit_active()`.
- `data/units.json`: edge-grab's row has its app id ("edge-grab"), as the shell's units.toml now.
- Tests: `test_neutral.py` `test_adopt_0221` (every inline reason, a full adoption through a
  recording runner, test mode).

**0.2.20** (2026-11-20, dev; the user's icon pick "for wired and wired warn disconnected, use new icon sets")
- `symbol.ethernet-warn` (wired-warn: connected without Internet / limited) and
  `symbol.network-disconnected` (disconnected), the user's Tray-Net pictures; tinted line art, the
  amber / red badges keep their own colours (tinting replaces currentColor only).
- `data/tray-net/wired.svg` replaced by the user's 11:00 redraw (0.2.19 had the earlier drawing);
  wired-warn and disconnected copied as redrawn; wifi-4 unchanged. SOURCE.txt has the new sha256.
- Tests: `test_tray_net_0219` covers the four slots and the badge colours; look sheet updated.

**0.2.19** (2026-11-20, dev; the user's icon pick "Yes, use them")
- `symbol.ethernet` and `symbol.wifi` draw the user's Tray-Net pictures (the taskbar tray's own):
  `data/tray-net/wired.svg`, `wifi-4.svg` (copied unchanged, SOURCE.txt sha256, CC0 LICENSE);
  origin ours, source `Taskbar & Tray/Tray-Net/wired` / `.../wifi-4`, tinted. 33 slots stay free
  (symbol.network and symbol.globe keep their stand-ins). Both go through svgpaint (0.2.18) and the
  small-stroke rules; look sheet `<apps>/notes/shots/tray-net-slots/`.
- Tests: `test_nfua.py` `test_tray_net_0219`; the release-gate and slot-kind checks know the set.

**0.2.18** (2026-11-20, dev; PRIORITY: Photo Viewer froze (its fuzz run, logs 20261120-093343 / -093900))
- The freeze: the GUI thread drew a tinted slot through `QImageReader(svg)` (Qt's image-plugin
  loader, Python's GIL held across read()) while decode threads read damaged pictures whose Qt
  warnings go to the app's Python message handler: the plugin lock and the GIL met (every thread
  on a futex, 0 CPU).
- `nfua_common.qt.svgpaint.render(data, w, h=None)`: the slot SVGs painted with QPainter (no
  image-plugin loader, no QtSvg needed: it is not installed here): svg / g, line, polyline,
  polygon, rect, circle, ellipse, path (M L H V C S Q T A Z), fill / stroke and their options,
  opacity; anything else (gradients, transforms, text ...) returns None and the old way is used.
  All 57 System UI Line icons match Qt's svg reader within 3 / 255 per pixel.
- `qt.assets`: `_svg_bytes` (tinted slots, draw_slot, slot_icon) and untinted SVG slots use it;
  `pixmap()` caches file pictures per (file, change time, device size, ratio, colour, tint) and
  hands out copies.
- Tests: `test_qt_offscreen.py` `test_svgpaint_0218` (the 57 icons against the reader; no
  QImageReader constructed on the GUI thread for a set icon; cache copies); `tests/stress_slots.py`
  (20 s: slot pictures on the GUI thread while 6 threads decode damaged TIFF / PNG / JPG / BMP by
  path with a Python message handler; a watchdog dumps and fails a hang).

**0.2.17** (2026-11-20, dev; the coordinator's queue after 0.2.16)
- `nfua_common.testing.fdcheck`: the file-dialog checks the sweep copied into 14 apps'
  `tests/fdcheck.py` (identical copies), now in the library with the same API: `Portal(answers)`
  (the stand-in FileChooser portal on the hidden session's private bus, the real portal blocked),
  `.calls()`, `.stop()`, `expect(check, calls, label, mode, title, folder=, name=, filters=,
  multiple=)`, `portal_filters()`, `no_qfiledialog(check, root)`. Apps:
  `from nfua_common.testing import fdcheck` and delete their copy.
- The stand-in portal moved to `nfua_common/testing/portal_standin.py`; `tests/portal_standin.py`
  stays as a forwarding stub for the apps' current copies until they switch.
- `qt.filedialog`: Qt's fallback QFileDialog gets the shell's look of the mode in force
  (`fallback_look(dialog, mode=None)`: `look_palette(table)` + `fallback_sheet(table)`, the
  shell's buttons / menus / scroll bars plus its views, fields and header): dark list with light
  text in the dark look (before: white panels with the app's white text), light in the light look.
- Tests: `tests/hidden_filedialog.py` (the real fallback dialog sampled in dark and light, contrast
  at least 7; fdcheck's Portal / expect / no_qfiledialog; the old stub path).

**0.2.16** (2026-11-20, dev; the user's "tidy the services", notes/briefs/fixed-unit-names.md step 1)
- `data/units.json`: the shell's 21 resident units, the same rows as win10shell's `units.toml`
  (fixed name, plain description, command, old names; `<x>-*` = `<x>-<digits>` only, so a named
  sibling such as win10explorer-fmproxy is never an old copy).
- `restart.unit_for(app_or_old_name)` -> (fixed unit, description); `restart.units()`,
  `unit_row()`, `old_names()`, `old_matches()`.
- `restart.start_unit()` / `stop_unit()` / `restart()`: an old name an app passes (win10alttab,
  win7startmenu, snip-daemon, edge-grab-<n> ...) becomes the fixed name with the table's plain
  description; a resident is never numbered (fixed=False is ignored for table units); every stop
  also stops and reset-fails the old names. Names the table does not know behave as before.
  Test mode records `unit` as the app asked for it plus `real_unit` / `real_description` (so the
  apps' existing test assertions keep passing while systemd would get the fixed name).
- Brand data: `data/units.json` may name the old units (win10, win7).
- Tests: `test_neutral.py` `test_fixed_units_0216` (units.json == win10shell/units.toml read only,
  unit_for, the mapping in test mode, systemd never called).

**0.2.15** (2026-11-20, dev; the NFUA OS ISO's M3: the library's installed layout, nfua-iso README 4.3 / 12)
- `legacy.installed()` and `legacy.apps_dir()`: when the library was loaded from an installed
  package (`dist-packages` / `site-packages`, python3-nfua-common), the apps folder is
  `/usr/lib/nfua` (`legacy.INSTALLED_APPS_DIR`); from a checkout it stays the checkout's own apps
  folder; `$NFUA_APPS_DIR` still wins. An installed library never mixes with dev folders.
  Folders there carry the full package name (`/usr/lib/nfua/nfua-calc`), no short-name fallback
  (agreed with the ISO chat). Commands: `apps.command()` already searches PATH (/usr/bin).
- "Finding the library": the README lines need no change: when `$NFUA_COMMON` / `<apps>/nfua-common`
  does not exist, Python imports the installed package (tested with a stand-in dist-packages).
- Fresh-user scale (no scale.json) from the screen: `scale.default_shell_scale()` reads the
  widest connected monitor's EDID (`/sys/class/drm/*/edid`, else xrandr): density / 96 dpi in 0.25
  steps (`screen_scale()`), snapped to what Settings offers (1 or 2, a tie takes 2): this PC's 32"
  4K = 2 (as before), 24" 1080p = 1, 27" 1440p = 1, 14" 2880 px = 2; no size: 2 from 3000 px wide;
  no monitor: 2. `$NFUA_SHELL_SCALE_DEFAULT` pins it; the three harnesses pin 2 (tests unchanged).
- `installer.Stage` + `main_flags(..., system=fn, app=NAME)`: `install.py --system --destdir DIR`
  stages the /usr layout under DIR only (code -> /usr/lib/nfua/<app>/ without tests / .git / caches,
  /usr/bin launcher = `exec /usr/bin/python3 /usr/lib/nfua/<app>/run.py "$@"`, desktop files,
  /etc/xdg/autostart with OnlyShowIn=NFUA, hicolor icons, /usr/libexec / D-Bus / polkit files via
  `file()`, user units). Refuses DESTDIR /, paths outside /usr and /etc, links leading out; writes
  nothing into a home folder; no undo state (the package manager owns the files).
- Tests: `tests/test_installed.py` (35 checks, fake root and stand-in EDID).

**0.2.14** (2026-11-20, dev; the user: "Snap them crisp", after the ui-line-small look sheet)
- `assets.snap_svg(data, dev)` + `SNAP_BELOW` = 24: below 24 device pixels the straight horizontal /
  vertical strokes of a line, polyline, polygon or stroked rect get a whole-pixel width (at least 1)
  and a position that covers full pixels (no two-pixel grey band); filled rects land on pixel edges.
  A coordinate value is snapped once for every shape that uses it; a diagonal-only shape touching a
  snapped line (an arrow head) moves with it as a whole, so it stays symmetric. Curves and diagonals
  keep the 0.2.13 widening. 24 device px and up: exactly as the set is made.
- `qt.assets.slot_pixmap` / `draw_slot` / `slot_icon` apply it after the stroke widening
  (`qt.assets.SNAP`, default on).
- Look sheets: `<apps>/notes/shots/ui-line-small/` (exact / widened / snapped).
- Tests: `test_qt_offscreen.py` `test_snap_0214` (grip, forward and up stems at 15-20 device px:
  no grey across the line, within 3 % because Qt's rasteriser gives 254 on some exact edges; head
  symmetric; 24 px unchanged; chevrons still solid).

**0.2.13** (2026-11-20, dev; the UI Line sweep's library part; the user picked TINTED)
- `data/ui-line/`: the user's System UI Line set, the 57 one-colour (`svg-tintable`, currentColor)
  files copied unchanged + `SOURCE.txt` (sha256 of each) + `LICENSE` (CC0). The gradient `svg/`
  is not carried.
- Shared slots (`data/slots.json`, 93): the 21 old `symbol.*` slots with a set icon now draw it
  (current `ui-line/<name>.svg`, origin ours, source `System UI Line/<name>`, tint true); the 12
  without one (back, brightness, chevron-up, diagnostic, document, folder, globe, monitor, moon,
  power, search, settings) are origin **"free"**: no picture yet, only the Fluent stand-in (MIT,
  `data/fluent/`). New by meaning: 22 set-backed (unpin, open-external, folder-open, run-admin,
  history, filter, help, view, pane-open / pane-close (by the drawing: expand / collapse), grip,
  stop, calculator, app, pc, volume-mute, volume-0..3, tile-compositor, tile-ventilation), 14 set
  icons no app draws yet (chevron-left, down, delete, edit, open, rotate, prev, next, fit,
  actual-size, picture, error, alert, event-log) and 23 gap meanings with Fluent stand-ins
  (event-properties, laptop, battery, plugged-in, mic, clipboard, snip, network, wifi, ethernet,
  airplane, hotspot, vpn, person, all-apps, touchpad, autoplay, sync, ok, backup, personalise,
  date-time, keyboard). No gap got a picture: the user assigns them (icons.json or the manifest).
- `assets.ORIGINS` gains "free" (current null + a `fluent:` fallback; the schema checks it). The
  release gate passes a free slot when the Fluent font, map, LICENSE and SOURCE.txt are carried
  and the name is in the map; a `"<set>/<name>"` source now counts as found when the set has
  that name's picture files (before, only a file or folder of that exact path counted).
- `data/codepoints.txt` + `assets.codepoints()` / `assets.slot_for_code(code)`: old symbol-font
  code point -> shared slot (93 points), for an app's 1:1 switch.
- `nfua_common.qt.assets`: `draw_slot(painter, slot, cx, cy, size, colour=None, ratio=None,
  manifest=None)` (centred, snapped to device pixels, QColor alpha kept, False when nothing to
  draw), `slot_icon(slot, size, colour=None, disabled_colour=None)` (Normal + Disabled at
  100-200 %), `slot_pixmap(...)`; rendered straight from the SVG at the device size, cached per
  slot / device size / colour / icons.json. Below about 21 device pixels the strokes are widened
  in proportion to `MIN_STROKE_PX` = 1.2 device px (`min_stroke`): measured, 1.0 left a 7.5 px
  chevron at 200 % grey (alpha 135); larger sizes are drawn exactly as made.
- `assets.check()` (`--check`): a `"<folder>/<name>"` current (resolve's form since 0.2.11, e.g.
  `icons/app/<name>` with `<name>_<N>.png`) is fine when one size file or the SVG of that name
  exists; before it warned "missing" (NFUA Security's report).
- `cpanel.available(page, environ=None)` and `pages(..., only_available=False)` /
  `children(..., only_available=False)`: a page whose app / settings page / script is not
  installed here can be left out (opt-in; the default still lists every page: the Control Panel
  window of Settings chooses).
- Tests: `test_nfua.py` `test_ui_line_0213` (files, hashes, licence, one slot per icon, gaps,
  code points, the gate with a stand-in root, free slots), `test_qt_offscreen.py`
  `test_draw_slot_0213` (chevrons 7.5-9 px at 100-200 % solid, colour, alpha, centring, Fluent
  stand-in, None, slot_icon modes, min_stroke, cache).

**0.2.12** (2026-11-20, dev; the coordinator: launcher icons follow icons.json)
- `nfua_common.launchers` (+ `assets.install_launcher_icon(app, icon_name, manifest=None,
  sizes=None, plan=False)`, `assets.refresh_launcher_icons(apps=None, plan=False)`,
  `assets.undo_launcher_icons(apps=None, plan=False)`): an app's launcher slot `<app>.app`,
  resolved exactly as the app resolves it (icons.json first), rendered into the hicolor files
  its install.py wrote (`$XDG_DATA_HOME/icons/hicolor/<N>x<N>[@2]/apps/<name>.png`, plus
  `scalable/apps/<name>.svg` where installed or when the picture is an SVG). User space only.
  Only changed bytes are written; the first replaced / removed file is backed up under
  `$XDG_STATE_HOME/nfua/launcher-icons` (undo puts it back while still as written here); the
  app installer's own record follows, so the app's `--undo` still works; the icon cache is
  refreshed only on a change. Every result says `changed`: reload what caches QIcons (the
  Start menu) only when it is above 0. No watcher.
- Never picks a picture: a slot resolving to a glyph / theme / nothing, or a tinted one, is
  named and skipped (the installed file stays). A sized picture (`name_256.png`) is used per
  size through its own size file beside it (`name_48.png`, the set's `png-full/`); other
  sizes are scaled (Qt offscreen).
- Which apps: folders under <apps> (not `-dev`) with an `<app>.app` slot; icon names = those
  recorded by `install_launcher_icon`, else the installed ones among folder name, new and old
  names (the shell's legacy table), `nfua-<app>`, `<app>` (current names kept).
- CLI: `python3 -m nfua_common.assets --refresh-launchers [APP...] [--plan] [--json]`
  (last line `changed: N` / `would change: N`), `--undo-launchers [APP...] [--plan]`.
- Tests: `tests/test_launchers.py` (throwaway HOME, stand-in apps / set / hicolor / installer
  record; the real `~/.local/share/icons` checked unchanged). `test_nfua.py`: the copyright
  allow rule tested on a stand-in holder name (brand check personal 0).
- `data/cpanel.json`: "NFUA Security" (System and Security, `{"app": "nfua-security"}`, alias
  "security"), the new read-only security dashboard.

**0.2.11** (2026-11-19, dev; the user: "ship with all lookalike free ones with AA fonts on by default")
- `fonts`: no valid fonts.json -> the user's fonts.conf antialias, else "on" (DEFAULT);
  `setting()["from"]`; FREE role defaults Selawik / Cascadia Mono first; twins Calibri ->
  Carlito, Cambria -> Caladea, package names (README "Distro fonts").
- Admin shield (the user's final NFUA "needs admin rights" marker, CC0): `data/shield/`
  (svg + png-full 16 ... 256, copied unchanged; sizes up to 48 are hand-snapped) and the shared
  slot `symbol.admin-shield` (full colour, no tint, origin ours, source `shield/nfua-shield`:
  the nfua-icons package under `/usr/share/nfua/assets` or `$NFUA_ASSETS_DIR` first, else the
  library's copy). `resolve()` gives the exact PNG of a listed size, else the SVG (above 256
  too). `nfua_common.qt.assets.admin_shield_icon()`: a QIcon of the exact PNGs per device size.
  `symbol.shield` stays the one-colour glyph for security in general. A slot's `current` may
  now name "<set folder>/<name>" (the source layout).
- Brand data: `[personal-allow]` for the user's public creator name as copyright holder, only
  in a `Copyright:` field or a `COPYRIGHT = "..."` constant (the shell's licence tool).
- `LICENSE`: The Unlicense (the user's choice for all NFUA code, 2026-11-19); third-party parts
  keep their own (`nfua_common/data/fluent/LICENSE`, MIT).
- Tests: `test_neutral.py` `test_fonts_default_0211` (fresh user on; this PC's fonts.conf keeps
  off with fonts.json missing or broken; migration carries the file; the pin wins);
  `test_0122` expectations for the new default.

**0.2.10** (2026-11-19, dev; the GPU sweep's proposal, notes e847a40)
- New `gpu` (README "Graphics cards") merged from Overlay's `gpuinfo.py` and Presets' `gpu.py`;
  new `testing.gpu` (the shared stand-in trees). Root `$NFUA_GPU_ROOT`, else `$NFUA_SYSROOT`.
- Tests: `tests/test_gpu.py` (every profile, the hybrid rule's four steps, fdinfo quirks,
  busy % from engine time and xe cycles, numbers per driver, encoders).
- Hidden screen: its size from `--screen`, else `$NFUA_TEST_SCREEN` (the shell's
  `--profile small`: 1366x768 / 1280x800; `WxH[xDEPTH]`), else 3840x2160; the scale from
  `--scale`, else `$NFUA_TEST_SCALE`, else 2 (`hidden.screen_size()`; `test_hidden_screen_0210`,
  `test_hidden.sh` 1c6).
- Sign-in scale step: `signin.wanted_theme(s, current)`: either theme family (NFUA or its old
  names) moves to the NFUA name for the scale when that theme is installed (win10frames 6fd8372
  installs them), else the current family is kept; `test_neutral.py` `test_signin_theme_029`.

**0.2.9** (2026-11-19, dev; the user's "english Ukrainian hard baked not enough", brief `nfua-languages.md` part 3)
- New `i18n` (README "Translations"): `domain`, `Domain` (`gettext`, `ngettext`, `pgettext`,
  `npgettext`, `lookup`), `N_`, `languages`, `language`, `direction`; tools `extract` (.pot),
  `parse_po` / `write_mo` / `compile_all` (.mo, pure Python), `unwrapped` / `check`; CLI.
- New `qt.i18n`: `install(app, domain)` (the catalog behind `tr()`, Qt's own `qtbase_<lang>.qm`).
- Harnesses: `NFUA_LANGUAGE=en` (suites see the English texts).
- Brand check, personal details (asked by the coordinator after the audit): tracked generic rule
  `coords` (latitude / longitude with 5+ decimals); the user's own values (monitor model, old
  handle, own mpv build, city) are LOCAL labels in the untracked rules file (`monitor`,
  `old-handle`, `own-build`, `city`); the tracked data only allows the label `old-handle` in
  the legacy alias file and the old xfwm4 fixtures, and no longer allows the old theme names
  everywhere. The sign-in step's window theme is `NFUA` (old names from the legacy table).
- Tests: `test_nfua.py` `test_brand_personal_029` (neutral stand-ins).
- Tests: `tests/test_i18n.py` (fake app: extract, Ukrainian po with three plural forms, compile,
  load, context, fuzzy, pin, broken file, the check, same answers as GNU msgfmt);
  `test_qt_offscreen.py` `test_i18n_qt`.

**0.2.8** (2026-11-19, dev; the user's "run well on any PC, laptop or VM", brief `nfua-hw-portability.md` part 1)
- New `hw` (README "What this computer has"): `tool` / `tools` with friendly sentences,
  `machine`, `virt`, `cpu`, `cpu_split`, `cpu_list` / `cpu_text`, `displays` / `parse_xrandr`
  / `mixed_refresh`, `backlights`, `batteries`, `on_ac`, `lid`, `sensors`, `gpus_pci`,
  `summary`, CLI; `$NFUA_SYSROOT`, `$NFUA_HW_XRANDR`. `nfua_common.gpu` (the GPU sweep's
  proposal) comes next to it.
- Tests: `tests/test_hw.py` (fake roots: this PC's shape, Intel hybrid laptop, QEMU VM, Hyper-V,
  container, 128 CPUs, empty; stand-in PATH; xrandr text; CLI).

**0.2.7** (2026-11-19, dev; the user's request for international users, brief `nfua-dualboot-locale.md` part 4)
- `fmt`: `"clock"` (`"system"` / `"12"` / `"24"`) and `"week_start"` (`"system"` / `"monday"` ...
  `"sunday"`) in the region file (REGION.md; keys agreed with the Settings chat);
  `Region(numbers, dates, clock, week_start)`, `set_clock`, `set_week_start`,
  `set_region(..., clock=, week_start=)`, `twelve_hour()`, `am_pm()`, `CLOCKS`, `WEEK_STARTS`,
  `WEEKDAYS`; `region()` gives `clock` / `week_start` in force and in `settings`; the pin takes
  `numbers:dates:clock:week_start`. `on_change` covers them (same file). "system" = the look
  before (this PC: uk_UA, 24 h, Monday).
- Tests: `test_neutral.py` `test_clock_week_027`.

**0.2.6** (2026-11-19, dev; asked by the coordinator after the user found the Clock's spin arrows almost invisible)
- `qt.spinbox_css(palette, scale, font_px, folder, boxes, box)`, `theme.spin_sizes`,
  `theme.spinbox_qss`, `theme.SPIN_BOXES`, `style_sheet(spinboxes=True, arrows=)`,
  `qt.marks.arrows` and the marks "up" / "down" (README "Spin, time and date boxes"); the rules,
  sizes and arrow drawing are the sweep's `spinlook.py` (Clock, Backup, Key Binder, Studio).
- `testing.spin_check` (the sweep's `tests/spin_check.py`, shared).
- Tests: `test_qt_offscreen.py` `test_spinbox_css` (spin box through spin_check in both modes,
  grey arrow at the end of the range, scale and font_px sizes, box=True);
  `tests/hidden_spin.py` (QSpinBox and QTimeEdit in both modes on a hidden screen).

**0.2.5** (2026-11-19, dev; NFUA Studio's presets, brief `nfua-studio-missing-keys.md` item 1)
- `theme`: the accent colour (`accent`, `accent_setting`, `set_accent`, `with_accent`,
  `table_for`, `contrast`); `on_change` already fires on it; `qt.mode.follow` restyles on it.
- `fonts`: `set_role`, `reset_roles`, `size`; the roles file also takes `{"family", "size"}`.
- `cli`: `--keys` (README table) and `--keys --json` (`describe`, `keys_json`) as a hook word.
  The apps that printed their own `--keys` table get the same text from the library now.
- `qt.quit_on_signals` / `qt.signals` (asked by the coordinator: Sticky Notes and the Overlay
  panel sat 40-135 s on SIGTERM until SIGKILL): replaces the apps' local `wake_on_signals` copies.
- Tests: `test_nfua.py` `test_presets_025`; `test_qt_offscreen.py` `test_accent_follow`;
  `tests/hidden_signals.py` (idle hidden window quits < 2 s on each signal, callback once in the
  GUI thread, a plain-handler control shows the old hang).

**0.2.4** (2026-11-19, dev; for NFUA Studio, brief `nfua-studio-library-api.md`)
- `assets`: the user's icon choices (README "The user's own icons"): `user_file`,
  `user_choices`, `user_problems`, `write_user_choices`, `set_user_choice`, `clear_user_choice`,
  `clear_user_choices`, `on_change` / `off_change` / `rewatch`; `Manifest.resolve` step "user";
  `rows()` / `--list` user column.
- Tests: `test_nfua.py` `test_assets_user` (absent / broken / other format, user over source /
  current / fallback, missing user picture falls through, tint override and `tint=`, write merge,
  all or nothing, unknown fields kept, clear, `--list --json`, on_change once per write on GLib);
  `test_qt_offscreen.py` `test_assets_user_qt` (on_change on the Qt loop).

**0.2.3** (2026-11-19, dev; asked by the coordinator: "fix address / navigation bars" of the Control Panel apps)
- New `cpanel` (the Control Panel tree as data: `data/cpanel.json`, 8 categories, 24 pages,
  every target through `apps.run_args`) and `qt.cpanel.NavBar` (README "Control Panel address
  bar"): Back / Forward / recent list / Up, crumbs with drop-downs of the places under them,
  typed path / page name / command with the list of places (F4), search box with a callback,
  Refresh, Alt+Left / Right / Up, Alt+D / Ctrl+L, Ctrl+F / F3, F5, light / dark from the theme.
- Names left for the user to confirm: "Administrative Tools" (the tools page), "Explorer Options",
  "NFUA Firewall", "Installed Programs" (brief), "Network and Sharing Center" (opens Network
  Settings, else the Settings page).
- Fix: `testing.qt_exit` / `leave.close_windows(dispose=True)` no longer deletes a popup that has
  no parent widget (a QCompleter's list): its owner deletes it, and deleting it here as well
  ended a test that had shown such a list with a segfault now and then (the bar's own suite:
  1 of 2 runs before, 0 of 4 after).
- Tests: `tests/test_cpanel.py` (tree, paths, typed text, targets with a fake <apps> and PATH,
  history; no display), `tests/hidden_cpanel.py` (the bar under xfwm4 with real clicks and keys,
  a recording launcher: nothing is started).

**0.2.2** (2026-11-19, dev; asked by the coordinator for the Dictation app, brief rule 9a)
- New `keys`: the production key sender (README "Sending keys"): `paste()`, `type_text()`,
  `activate()`, `repair()`, the guard `check()` (harness screen only in a test run, nothing from a
  Claude session) and the recorder `$NFUA_KEYS_RECORD`. Replaces `xdotool key ctrl+v` /
  `xdotool type` / `xdotool windowactivate --sync` in apps.
- Found while testing: an app reads the keymap again only when it handles the change, so a
  sender that maps one spare keycode per character and puts it back at once loses the text in a
  busy app (here: every character in the test's own window). `type_text` now types what the
  layout has by its keys and maps the rest all at once per part, with a settle pause.
- **Safety (asked by the coordinator after Game Mode's old tests wrote into the real
  `~/.local/state`):** both harnesses also point `XDG_STATE_HOME` and `XDG_BIN_HOME` into the
  throwaway HOME (`nfua_hidden`, `offscreen.setup`); inside a test (`$NFUA_HARNESS` /
  `$NFUA_HIDDEN_DISPLAY`) `paths.*_dir()` / `shell_file()` guard the account's real home with
  `paths.RealHome`: under a sandbox `$HOME` every path must stay in it (or `$W`,
  `~/.cache/*test*`; an `XDG_*_HOME` left at the real one raises); the screenless shell
  harnesses (`nfua_noscreen` / `nfua_offscreen`) keep the real `$HOME` and their suites read the
  account's files, so there only a new folder (`create=True`) and `migrate` raise (`nfua_hidden --real-home`
  sets `$NFUA_TEST_REAL_HOME=1`: reading, never `create=True`); new `homescan` lists code in `<apps>` that takes the home from the password
  database or a fixed user name (report only; lines with `home-scan: ok (why)` are left out:
  the library's own guards and test bases are marked so). The shell builds no sandbox of its
  own: nothing to change there.
- Tests: `tests/hidden_sendkeys.py` (hidden screen, a Qt window reading what arrives: Latin,
  Cyrillic, symbols, Return, more characters than spare keycodes, Ukrainian layout active, held
  Ctrl / Alt / Shift / Scroll Lock, paste by key position, error / SIGTERM / SIGKILL leave nothing
  mapped, repair, recorder); `test_nfua.py` `test_keys_guard` (guard and recorder, no display),
  `test_safety_022` (both sandboxes, the RealHome guard in and out of a test, homescan);
  `hidden_inner.py` checks the two new variables.

**0.2.1** (2026-11-19, dev; phase 2b step 0, asked by the coordinator)
- New `apps`: `folder(new)`, `command(new)`, `run_args(new, *args)` find another app's folder and
  command while the rename waves run (new name if it exists, else the old one, else None; README
  "Finding another app"). One source of truth for the app rows: the shell's own
  `legacy-names.txt` (unchanged, still read by the shell itself); the library adds only its own
  two folder rows, which find the shell's folder. Both go away in phase 4.
- Brand check: the OS's long name (`brand.OS_LONG_NAME`) is in `[personal-allow]`: since the
  account rename of 2026-11-19 the user name is part of it, and the library's own `brand.py` was
  reported as holding a personal detail (0.2.39: built in, no longer in the data file).
- Tests: `test_nfua.py` `test_apps` (fake <apps> with a fake shell table, fake PATH and
  ~/.local/bin: both / only old / only new / neither, born-NFUA, old name given, command row vs
  folder row, non-executable file, the real table read-only).

**0.2.0** (2026-11-18, dev; NFUA OS rename, phase 1)
- The package is `nfua_common`; the old name is an alias package (see "The move to NFUA OS"):
  same module objects, old harness functions, old variables, old script and data paths.
- `legacy` (old names from the alias's table), `paths` (nfua folders + copy-once migration),
  `fonts` roles (ui / mono / serif / symbol, free metric twins), `assets` (slots + manifests,
  shared symbol slots, Fluent fallback), `dbus` (io.github.nfuaos names), `brand` (the brand
  check and its data, with a separate personal-details part), `qt.assets`.
- Shell-wide files moved to `~/.config/nfua/shell/` through `paths`: the old folder is used
  until the new one exists (nothing changes on the live PC before the switch copies it).
- Sign-in scale step: our window theme is `NFUA` (0.2.9; its old names come from the legacy
  table); the old family is kept while current.
- `protected.names()` adds the old process names; the alias keeps the old `data/protected.txt`
  for the C / C++ readers.
- Fluent UI System Icons (regular font + name map + MIT licence) in `data/fluent/` (approved
  download 2026-11-18); the 33 shared symbol slots draw from it until the user assigns sources.
- Tests: `tests/test_nfua.py` (new parts), `tests/test_alias.py` (every public name both ways,
  old names, the old bash face), hidden checks of both bash faces.

**0.1.30** (2026-11-17, dev; found by the Paint chat)
- **`testing.qt_exit` no longer closes app windows: it hides them.** Closing ran each window's
  closeEvent, so an app window with unsaved changes opened its "Save changes?" prompt (a modal
  dialog) and the end of the test waited for a person for ever; Paint's visual.py lost its 10
  screenshot checks that way and went back to flush + os._exit. Now the windows are hidden
  (no closeEvent) and deleted while the QApplication stands, then the clean leave as before.
  A test's end saves nothing for the app. `qt_exit(t, close=True)` closes them as before, for
  a test that wants the app's own close path to run (then answer or avoid its prompts).
  `leave.close_windows(app, dispose, close=True)`, `leave.shutdown(..., close=False)`;
  `leave.leave()` for apps is unchanged (it closes: apps save there).
- Neutral `test_0130`: a stand-in window whose closeEvent opens a modal "Save changes?" ends
  at once with exit 0 and the closeEvent not run; close=True runs it for each window. By hand:
  close=True with the modal dialog hangs (killed by a 10 s timeout), the default ends in 0 s.

**0.1.29** (2026-11-16, live cfc7115; asked by the coordinator)
- **Test crashes stay out of the user's journal.** Every harness sets RLIMIT_CORE to exactly
  1 byte, soft and hard, for everything it runs: `nfua_hidden` (hidden.py, before Xvfb starts),
  `nfua_noscreen` / `nfua_offscreen` (`prlimit --core=1:1`), `offscreen.setup()` (its own process
  and children), and startquit as before. With core_pattern piped to systemd-coredump, a limit of
  0 still logged every crash ("none" entries); 1 byte makes the kernel skip the pipe (found by
  the shell tools chat). Shell `ulimit -c 1` means 1 KB and does not do it. Crashes still show
  as the exit status / signal (and `nfua_count` fails such a step). `testing.no_core_dumps()`.
  `startquit --dumps` cannot raise it inside a harness any more. Tests: test_hidden.sh 1u
  (each harness: the limit is 1 1 bytes, and a deliberate SIGSEGV leaves no coredumpctl entry).

**0.1.28** (2026-11-16, live 7c27d7f; asked by the coordinator: protected list, no gvfs in tests, file chooser helper)
- **`nfua_common/data/protected.txt`**: the processes no shell tool may end or offer to end,
  one shared list for Task Manager (C++), nfua-cad, nfua-keys (C) and Python. Plain text: one
  name per line (the first word before `#` or white space), `#` comments, blank lines skipped;
  names are compared with `/proc/<pid>/comm` (15 bytes: a longer name matches by its first 15);
  Python residents also by their script's project folder. pid 1 and kernel threads always.
  Seeded from Task Manager's `criticalNames()` and nfua-cad DESIGN §7: the X server and display
  manager (Xorg, X, Xwayland, lightdm, lightdm-gtk-greeter, nfua-greeter), the session
  (xfce4-session, xfwm4 = restart only, dbus-daemon, dbus-broker), systemd / logind (init,
  systemd, (sd-pam), systemd-logind, systemd-journal, systemd-udevd), the lock screen
  (nfua-lockscreen, xsecurelock, its saver and auth modules), nfua-power, nfua-keys,
  nfua-keys-watch, nfua-cad. Changes only through the library chat.
- **No gvfs in test sessions** (the Open / Save dialog chat; nfua-cad's harness hit it too):
  a client in a hidden session made gvfsd start `wsdd --no-host --discovery`, and wsdd's
  AppArmor profile refuses signals from Claude's processes, so nothing here could end it.
  `GIO_USE_VFS=local` in `nfua_hidden`, `nfua_noscreen`, `nfua_offscreen` and `offscreen.setup`
  (the caller's value is kept when set). At its end a hidden session REPORTS (never ends) gvfs /
  wsdd processes started during it that it could not end: `hidden: left running, not ended …
  wsdd pid N` on stderr (`hidden.vfs_leftovers(since_ticks, marks)`); they are idle and go at
  log-off or with `kill <pid>` in the user's own terminal.
- **`nfua_common.qt.filedialog`** (shipped unused; apps adopt it one by one, routed by the
  coordinator; design `<apps>/nfua-filedialog/DESIGN.md` §1.3, §4): `open(parent, title,
  folder, filters, multiple=)`, `save(parent, title, folder, name, filters)`, `folder(parent,
  title, folder)`, `ask(mode, …) -> Result(paths, uris, filter, choices, via, cancelled)`. Calls
  `org.freedesktop.portal.FileChooser` (OpenFile / SaveFile) on the session bus through Gio:
  handle_token (the Response path is subscribed before the call), filters from Qt's
  "Name (*.a);;…" string or [(name, [glob or MIME])], current_filter, current_folder (bytes),
  current_name, multiple, directory, accept_label (& -> _), choices, modal, parent
  "x11:<xid>"; waits like QFileDialog's static functions (Qt events and the GLib context both
  run). No portal, or one that refuses the call: Qt's own QFileDialog (non-native). Switch
  `NFUA_COMMON_FILEDIALOG=auto|portal|qt`. Until nfua-filedialog is installed the portal shows
  the GTK chooser, hence unused for now.
- **`nfua_common.protected`**: `names(path=None)`, `matches(comm, argv=None)`,
  `is_protected(pid)`, `parse(text)`, `python3 -m nfua_common.protected [--json | --path]`.
- Neutral `test_0128`: parses, no repeats (also after the 15-byte cut), one word per line, a
  sed + awk reader gets the same names, Task Manager's `criticalNames()` all present (read-only
  look at its source), matching rules, pid 1 / kernel thread, the command line.

**0.1.27** (2026-11-16, live c1b1349; BrokenPipe in qt.embed, no root for tests, nfua_count verdict)
- **`nfua_count` fails a step that ended badly** (a crashed run inside hidden.py still showed
  PASS 142/0; found by the wheel-scroll chat). New form `nfua_count "$out" "$rc" [NAME]` (and
  `-f FILE RC [NAME]`): ONE more failure, with a FAIL line saying why, when (a) RC is not 0 while
  the step reported no FAIL of its own, (b) the output holds `Traceback (most recent call
  last)`, `Segmentation fault`, `core dumped` or `Fatal Python error` (add 2>&1 to the step so
  stderr is looked at), or (c) it printed no result line (`N passed, M failed`, or a
  nfua_quick_starts line). RC cannot be taken from `$?` inside nfua_count: most suites run a grep
  between the step and the count, so **suites must pass it**: `out=$(...); rc=$?; ...;
  nfua_count "$out" "$rc"`. Without RC, (b) and (c) still apply. `nfua_summary` exits non-zero
  whenever anything failed (as before; a bad step now counts). The library's own all.sh and
  test_hidden.sh pass RC. Tests: test_hidden.sh 1r (stand-in outputs for each rule, the -f form,
  a real step killed by SIGSEGV after a PASS, with core limit 1 so nothing reaches coredumpctl).
- **No root for tests** (a test removed real root files through passwordless sudo, 2026-11-16
  15:58; asked by the shell tools chat and the coordinator). Every harness of the library puts a
  sudo stand-in FIRST on PATH: `nfua_hidden` (hidden.py), `nfua_noscreen` / `nfua_offscreen`
  (hidden.sh) and `offscreen.setup()`. Which one: `$NFUA_TEST_SUDO_SHIM` when it names a folder
  with an executable `sudo` (`nfua-shell --test` sets it to its allow-list shim; then
  `NFUA_TEST_NO_ROOT`, `NFUA_TEST_ROOT`, `NFUA_TEST_ROOT_LOG`, `NFUA_TEST_SUDO_SHIM` pass unchanged);
  else (a suite run by hand) `<apps>/nfua-shell/tools/test-sudo` when installed, else the
  library's own `testing/nosudo/sudo`, which refuses everything (exit 1, a line on stderr and in
  `$NFUA_TEST_ROOT_LOG`); then `NFUA_TEST_NO_ROOT=1` and `NFUA_TEST_ROOT` empty. Python face:
  `testing.sudo_shim(src)`, `testing.apply_sudo_shim(env)`. A program that runs `/usr/bin/sudo`
  by full path must check `NFUA_TEST_NO_ROOT` itself. Tests: neutral `test_0127`, `test_hidden.sh`
  1q (all three harnesses, with and without the variable; `sudo -n true` refused by hand).
  Where on PATH: right BEFORE the first folder whose `sudo` is the real one (the same file as
  /usr/bin/sudo, or set-user-ID root), first of all when there is none: a test's own sudo
  stand-in earlier on PATH (`$W/bin`, `--path`, a PATH the suite set) keeps winning (found by
  Settings' region_test in the all-apps run). `testing.real_sudo(folder)`.
- `qt.embed`: a write that fails because the host is gone marks the wire dead quietly
  (`Embedded.wire_dead()`): the wire is pointed at /dev/null and closed, so its finaliser no
  longer prints "Exception ignored while finalizing ... BrokenPipeError" on the app's stderr
  (Event Viewer chat). Tests in `hidden_embed.py`: a broken stdout, and the host's pipes gone
  with answers queued, leave no traceback / "Exception ignored" / BrokenPipe on stderr.

**0.1.26** (2026-11-16; Computer Management's embedding, and two harness findings of the coordinator)
- **`nfua_common.embed` + `nfua_common.qt.embed`** (proposed, spiked and tested by the Computer
  Management chat, `nfua-compmgmt` 9c66caa; reviewed here): `embed.parse(argv)` → `Spec(slot, top)`;
  `qembed.attach(win, spec, command=, quit=, tree=, toolbar=, pane=)`, `is_embedded(win)`. Review
  changes: nothing after a lone `--` is parsed; the wire is a copy of fd 1 and fd 1 itself goes to
  stderr (a stray print() corrupted the protocol); a line whose handling raises answers `R ERR`
  (an exception in the stdin slot reached PyQt's excepthook, which aborts); EAGAIN is no EOF; the
  app's quit failing still ends the loop; the loop ends through `leave.quit_loop()`; attach()
  raises RuntimeError on any platform but xcb and then leaves the window unmarked. Standard
  library + PyQt6 only, no CLAUDE* handling, no file writes. Tests `tests/hidden_embed.py` (stand-in
  host and app `tests/embed_child.py` on a hidden screen: X parent = slot, exports, commands and
  errors, stray print, pushes, dialog transient for the host's top-level, @QUIT through an app
  quit that only calls app.quit(), stdin closed, broken stdout without a busy loop, both pipes
  gone: each way out in ~0.02 s), offscreen refusal, neutral parse cases.
- **`qt.leave`**: `quit_loop(rc)` (= `QCoreApplication.exit`), `shutdown(rc)` (close AND delete
  every top-level, app.quit, at_exit functions, flush, `os._exit`), `close_windows(dispose=)`;
  `leave()` unchanged in behaviour (shares its last steps with `shutdown`).
- **`testing.qt_exit(t)`**: the clean end of a Qt test file (segfaults at exit in several
  projects' tests, coredumpctl 2026-11-16). Never returns; result line flushed, folders removed.
- **Throwaway folders swept**: `offscreen.setup` removes old unused `/tmp/nfua-run-*` and
  `~/.cache/*-test/off-*` folders once per process, and its own folders also through
  `leave.at_exit`; `offscreen.leftovers()`, `offscreen.sweep()`. First run here: 68 → 1 and 150 → 4.
- Neutral `test_0126`: parse; the sweep on stand-in folders (old / new / deep-new / in use by
  cwd, environment, open file / a link / other names); `leave` and `qt_exit` from a child with
  3 windows, a dialog and a running QThread: exit codes, result line on a pipe, folders gone,
  15 runs without a crash.

**0.1.25** (2026-11-16; the start menu's reload command left the live Start menu down for about 20 s: after the
old copy quit, its transient unit stayed "loaded, inactive (dead)" and systemd-run refused the name with
"already loaded or has a fragment file")
- `restart.stop_unit` now also waits (at most 3 s) until systemd has dropped the unit (LoadState
  not-found), returns whether the name is free, and stops `<unit>-<digits>` copies a fallback start
  left. New `restart.unit_load_state(unit)`.
- `start_unit(fixed=True)` on "already loaded": reset-failed, wait up to 2 s, try the name once more,
  then start under `<unit>-<unix time>` with the same options. The new copy always comes up; the detail
  says when the fallback name was used. Other systemd-run errors are reported as before (no retry).
- Exposed (fixed=True, the default): Start menu, Alt+Tab, Clipboard, Snip daemon, OSD, Event Viewer
  watcher, Power daemon, lock screen daemon and its trial watchdog, xfce4-screensaver start in the lock
  screen's install. They get the fix with the library; no app change.
- Test `test_0125`: stand-in systemctl / systemd-run first on PATH and a fake user manager (real systemd
  is never asked): the bounded wait, "already loaded" once (same name), always (fallback name, options
  kept), restart() through it, another error (no fallback), fixed=False (no stop).

**0.1.24** (2026-11-16; the taskbar can sit on any edge: contract `notes/taskbar-geometry.md` §2 + §4,
adoption `notes/taskbar-geometry-adoption.md`)
- **`nfua_common.taskbar`**, the one shared reader of `$XDG_RUNTIME_DIR/nfua-taskbar/geometry.json`
  (`NFUA_TASKBAR_GEOMETRY_FILE` for tests): `geometry()` (the dict with unknown keys kept, or None:
  missing / unreadable / not an object / version > 1), `workarea()` (the file's, else `_NET_WORKAREA`
  of the current desktop, else the screen, else None), `edge()` ("bottom" without a taskbar), `part(name)`,
  `POPUPS_OPEN`.
- `watch(callback, flavour=None)` → handle with `close()`: `callback(geometry_or_None)` only when the
  parsed content changed. inotify on the taskbar's folder for the file's name (the file is replaced
  with every write), no polling, a quiet file wakes nothing; a missing folder is waited for on the
  nearest existing folder above (creations only). Flavours "qt" (QSocketNotifier) and "glib"
  (GLib.unix_fd_add_full); the default is Qt when a Qt application runs.
- Tests: `tests/hidden_taskbar.py` (both flavours: missing folder, atomic replace, unchanged rewrite,
  broken JSON, file and folder removed and back, close, 2 s of writes next door and a quiet second
  = 0 wake-ups; workarea fallbacks), neutral `test_0124`.

**0.1.23** (2026-11-16; the user: "Yes, start it" for a shell-wide scale; plan `notes/briefs/scale-setting.md`, step 1)
- **Shell-wide scale setting.** `~/.config/nfua-shell/scale.json` `{"scale": S}`: missing, broken or
  not a number = 2 (today); clamped 1..4, rounded to 0.25 steps. In `nfua_common.scale`:
  `shell_scale()`, `shell_scale_if_set()` (None without a file), `shell_scale_setting()`,
  `set_shell_scale(S)` (Settings only, on the user's click; stored `{"scale": 2}` for whole numbers),
  `status_fields()` (`"shell_scale"`), `on_change(cb)` / `off_change` / `rewatch` (Settings' "sign out
  to apply"; apps don't re-scale live), `STAGE1 = (1.0, 2.0)`. `NFUA_SHELL_SCALE` pins it,
  `NFUA_SHELL_SCALE_FILE` moves the file.
- `desktop_scale()`: Qt variables → GDK_SCALE → xfconf (when asked) → **the file, when it exists** →
  default (nothing changes without a file). New `screen_or_shell(width)`: the file when it exists,
  else `guess_from_screen` (which stays as it was).
- **Sign-in step `nfua-scale-signin`** (`python3 -m nfua_common.signin`; `install.py` writes the
  launcher with `NFUA_SCALE_LAUNCHER=1`). `--sh` prints `export QT_SCREEN_SCALE_FACTORS=S` /
  `export XCURSOR_SIZE=<cursor size>` for `~/.xsessionrc` to eval, after setting through xfconf-query only
  the keys that differ: xsettings `/Gdk/WindowScalingFactor` = floor(S), `/Gtk/CursorThemeSize` =
  the cursor size (0.2.40: 32*S snapped to a size the active cursor theme ships, see below; until
  0.2.39 30*S), `/Xft/DPI` = 96*S/floor(S) only for a fractional S (left alone at whole scales, its original
  saved and put back after a fractional one), xfwm4 `/general/theme` = our window theme /
  its `-<percent>` variants only between our themes and only when the folder exists. It first
  compares the XML files and asks the bus (NameHasOwner) whether xfconfd runs: at today's scale with
  no xfconfd it starts no xfconf-query and no xfconfd. Any failure (3 s limit) prints nothing, so
  today's export line stays the fallback. Log `~/.local/state/nfua-shell/scale-signin.log`.
  `--status`, `--dry-run` start nothing.
- **`testing.require_harness()`** (after a library test run by hand switched the real font smoothing
  for a minute, 2026-11-16, restored): the first statement of every test file that can write
  anything; exits 2 at once unless `$NFUA_HARNESS` is set (nfua_noscreen / nfua_offscreen /
  nfua_hidden / offscreen.setup set it), DISPLAY is not :0 and the bus is not the real one.
  `testing.harness_problems(env)`; files that need no call carry `# nfua-harness: exempt (<why>)`.
  `nfua-fonts` / `nfua-scale-signin` refuse the real HOME when `NFUA_HARNESS` is set; tests never
  pass a launcher variable with the real HOME.
- Tests: neutral (file, pin, desktop_scale order, text of the exports, targets); hidden
  `tests/hidden_scale.py` (session without xfconfd at the start, fixtures of today's xsettings.xml /
  xfwm4.xml): S = 2 no-op (bytes, mtime, no xfconf-query, no xfconfd), S = 1 picked up by xfsettingsd
  and xfwm4 started afterwards, back to 2 byte-identical, theme rules, 1.5 DPI and its restore, a
  hanging xfconf, the guard.
**0.1.22.1** (2026-11-16; hotfix: hidden test screens killed LightDM's Switch user greeter)
- **Hidden screens are :100 and above.** `Xvfb -displayfd` alone takes the LOWEST free number, so every
  test screen sat on :1, :2 ... - the numbers LightDM gives its Switch user / Other user greeters; at 13:02
  the greeter's X server died with "server already running" because a taskbar stress test held :1.
  `testing/hidden.py` now picks the number itself: the first from :100 (to :999) without a lock file,
  socket or abstract socket, and the next one when Xvfb refuses it (a race with another run); `-displayfd`
  still reports readiness. Xvfb 21.1 does not search upwards from a given number, hence the loop.
  Never :0-:99 (:99 = claude-chrome). `NFUA_HIDDEN_FIRST_DISPLAY` moves the start, never below 100.
  The library starts Xvfb nowhere else. Tests in `test_hidden.sh` 1m: :100 or above, a low start
  ignored, a held number skipped, a lost race moves on.

**0.1.22** (2026-11-16; the user asked for "system wide fonts smoothing" on / off in Settings)
- **Shell-wide font smoothing.** One setting, `~/.config/nfua-shell/fonts.json`
  `{"smoothing": "off" | "on"}` (missing / anything else = "off", the hard-pixel look). Module
  `nfua_common.fonts`: `smoothing()`, `is_smooth()`, `setting()`, `status_fields()` (adds
  `"font_smoothing"` to an app's `--status`), `on_change(cb)` / `off_change` / `rewatch` (a file
  watcher, Qt or GLib, the same stop-safe design as `theme.on_change`), `qt_font(font)` (a QFont
  with the setting's antialiasing and hinting, for model B apps that set NoAntialias themselves).
  `NFUA_SHELL_FONT_SMOOTHING=off|on` pins it (the harnesses pin "off"), `NFUA_SHELL_FONTS_FILE`
  moves the file.
- **`qt.crisp` follows it live**: "off" = hard device pixels as before; "on" = PreferAntialias +
  vertical (slight) hinting, `draw_text` draws straight at the widget's ratio. The setting is read
  on every call; an app repaints on `fonts.on_change` and fonts it made with `ui_font` / `px_font`
  before the switch must be made again.
- **Command `nfua-fonts`** (`python3 -m nfua_common.fonts`; `install.py` writes the launcher):
  `--status` (setting + every layer, `"agree"`), `--smoothing on|off [--dry-run]`, `--undo`.
  Layers: fontconfig `~/.config/fontconfig/fonts.conf` (only the unconditional antialias and
  hintstyle blocks' values are edited, 0.2.41: "off" = antialias false + hintfull, "on" = true +
  hintslight; until 0.2.40 the antialias block only, so "off" kept hintslight; rgba none and every
  other block kept), xsettings
  through xfconf (`/Xft/Antialias` 0/1, `/Xft/HintStyle` hintfull/hintslight; live for GTK, kept
  across log-ins), the Xft X resources (xfsettingsd writes them from xsettings; merged by hand with
  `xrdb` only when it did not, and then reported). No xfsettingsd: fontconfig + the setting are
  written and xsettings is reported "not running". Backups in
  `~/.local/state/nfua-shell/fonts-backup/<time>/`, plus `today/` = the state before the first
  change, never overwritten. The report lists the running Qt programs that change only after a
  restart and the fixed exceptions (Chrome, the Claude app, qBittorrent, the lock screen).
  Guard: the real session is changed only through the launcher (`NFUA_FONTS_LAUNCHER=1`) and
  never with a test mark in the environment; a sandbox HOME is refused on `:0`, on the real bus
  or with the real config folder (exit 3).
- `theme._QtModeWatch(fire=)` and `theme._glib_watch(path, folder, fire)`: the watchers shared
  with `fonts` (no change for theme callers).

**0.1.21** (2026-11-16; the Event Viewer chat declined 0.1.20's plain indicators)
- **Harness fault fixed (found by the Settings chat with strace):** `nfua_noscreen`,
  `nfua_offscreen` and `offscreen.setup()` only UNSET `DBUS_SESSION_BUS_ADDRESS`; libdbus,
  GDBus and xfconf then fall back to `$XDG_RUNTIME_DIR/bus` = the user's REAL session bus, so
  screenless tests could reach it (xfconf-query woke the real xfconfd). Now every screenless
  helper sets `DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent/nfua-common-no-bus`
  (`offscreen.NO_BUS`, `$NFUA_NO_BUS`), drops `DBUS_SESSION_BUS_PID`, and gives the run a
  throwaway `XDG_RUNTIME_DIR` (`/tmp/nfua-run-*`, removed afterwards; a runtime folder the
  caller set outside /run/user is kept). `nfua_hidden --no-bus` uses the same address.
  `offscreen.setup(keep_bus=True)` (inside a private bus) is unchanged. A test that wants a
  bus starts its own (`dbus-run-session`, or `nfua_hidden`); code that checks "is there a bus"
  uses `offscreen.real_bus(address)`.
- The shared check boxes and radio buttons now default to the **accent form**: a ticked
  box is filled with the accent colour and carries a white tick; a selected radio button has
  an accent ring and an accent dot; disabled: grey outline on a grey field, a disabled ticked
  box filled grey, a disabled selected radio button with a grey ring and dot. These are the
  Event Viewer's rules, pixel for pixel in both looks apart from the 13 vs 12 px size (its
  disabled radio buttons stayed blue; the shared form greys them).
- New roles `box_border`, `box_bg`, `box_hover`, `box_disabled`, `box_disabled_bg` in `DARK` /
  `LIGHT`. `indicator_qss(..., form="accent" | "plain")`, `style_sheet(...,
  indicator_form=)`; the plain form is 0.1.20's.
- `qt.marks.for_sheet(c, size, form="accent")` gives the pictures as keyword arguments
  (`check` white, `dot` accent, `dot_disabled` grey); every picture also gets an `@2x`
  twin, so a model A app (Qt scales) passes the logical size 13. Marks are drawn on the
  Event Viewer's 12 px grid; file names end `-v2`.
- The check-box rules also cover the ticks of item views (`QAbstractItemView::indicator`:
  QListWidget, QTreeView / QTreeWidget, QTableView with checkable items; Search's Locations
  list, the Settings list editor). Qt does not make a row taller for the box: rows need at
  least 15 px logical (30 at scale 2), e.g. `QListWidget::item { padding:4px 6px; }`.

  ```python
  c = theme.colours_now("apps"); m = theme.scaled(s)          # model A: m = theme.METRICS
  qss = theme.style_sheet(scale=s, light=…, indicators=True, **marks.for_sheet(c, m["indicator"]))
  ```

**0.1.20** (2026-11-15; three findings of the Task Scheduler's chat, all additions)
- **An app's own switch "Follow the shell / Dark / Light":** `qmode.follow(app, restyle,
  which, pin=…)`. `pin` is the setting (`"follow"` / `"dark"` / `"light"`) or a function
  returning it. `follow` now returns a `Follow` object: call it to stop (as before),
  `.apply(force=False)`, `.set_pin(setting)` (live), `.mode`, `.setting`, `.status_fields()`.
  Plain part: `theme.mode_for(setting, which)`, `theme.status_fields(which, has_light,
  setting=…)` (adds `"theme_setting"`), `theme.SETTINGS`.

  ```python
  f = qmode.follow(app, restyle, which="apps", pin=lambda: cfg.data.get("theme"))
  ...                       # the user picked View > Theme > Dark and the app saved it:
  f.apply()                 # (or f.set_pin("dark") when pin is a plain value)
  st.update(f.status_fields())      # "theme", "theme_which", "theme_setting"
  ```
- **Check boxes and radio buttons that scale:** `theme.style_sheet(indicators=True, check=…,
  dot=…)` / `theme.indicator_qss(c, m, check, dot)`, metrics `indicator` (13) and
  `indicator_spacing` (6); new module `nfua_common.qt.marks`: `files(size, colour)` draws
  the tick and the dot once into `~/.cache/nfua/common/marks`. Off by default: an existing
  app's pixels do not change. A model B app (Qt scaling off) needs it, Qt's own indicators
  stay at 13 device pixels there.

  ```python
  m = theme.scaled(s)
  mk = marks.files(m["indicator"], c["field_text"])
  qss = theme.style_sheet(scale=s, font="Arial", font_px=12, light=light, indicators=True, **mk)
  ```
- **`--status` during a start:** the lifetime lock is taken before the socket listens. With
  `running=` next to a socket, `cli.status` now adds `"starting": true` while the lock's
  process is younger than `cli.STARTING_SECONDS` (10 s) and nobody listens; `"running"`
  stays true and the `stopped()` fields (`"visible": false`) stay. Nothing to change in an
  app that already passes `running=lambda: instance.lock_pid(APP)`.

**0.1.19** (2026-11-15; two notes from the Explorer chat, one from the Taskbar chat)
- **Defect fixed:** after the stop function of `theme.on_change`, the Qt watcher was only
  `deleteLater`ed and still delivered; with a `gc.collect()` and a bare `processEvents()`
  its callback ran on freed objects (segfault). Stopping now disconnects and unwatches first,
  the Qt objects belong to the application, the GLib monitor is disconnected too.
- `theme.rewatch()`: watch the folder of `mode_file()` as it is now; `on_change` checks it
  on every call.
- Roles `accent_text_bg` (`#0078d7` dark, `#0067c0` light) and `accent_text` (`#ffffff`) in
  `DARK`, `LIGHT`, `named()` and `gtk_css()`: `named()` has eleven names now.

**0.1.18** (2026-11-15; the user ordered one dark / light switch for the whole shell)
- `nfua_common.theme`: the shell-wide mode: `mode`, `is_light`, `modes`, `colours_now`,
  `named`, `on_change` / `off_change`, `status_fields`, `set_mode` (Settings only), `gtk_css`,
  `contrast`, `python3 -m nfua_common.theme`; pin `NFUA_SHELL_THEME`, file override
  `NFUA_SHELL_THEME_FILE`. New module `nfua_common.qt.mode`: `palette`, `qcolors`, `follow`.
  Nothing changes for an app until it calls them; with no file the mode is dark.
- Harness: `nfua_hidden`, `nfua_offscreen`, `nfua_noscreen` and `offscreen.setup()` pin
  `NFUA_SHELL_THEME=dark`.
- The harness's own files carry the doctor's `kill-by-name: reviewed` marker where they only
  name the tools.

**0.1.17** (2026-11-15, defect found by the Twin Commander chat)
- **Defect fixed:** `qt.leave.leave()` ran `atexit._run_exitfuncs()`, and PyQt6's own exit
  hook is registered there: it takes the QApplication apart and segfaults in sip, the very
  crash the helper is for. `leave` no longer runs the `atexit` module's functions. The hook
  cannot be removed alone (no list of registered functions, the function is private), so the
  app's own end-of-run functions go through the new `leave.at_exit(fn, *args)`; `logging` is
  shut down by `leave` itself. An app that relied on `atexit.register` together with `leave`
  must move that call to `leave.at_exit`.
- Suite: `tests/bigapp.py`, a stand-in shaped like Twin Commander (window tree, models,
  thread-pool jobs with signal objects, running QThreads, QSettings, no socket). With the
  exit hook run it crashes (SIGABRT every time with running QThreads, SIGSEGV some of the
  time without); through `leave` 40 of 40 clean. The earlier check was too gentle.

**0.1.16** (2026-11-15, after the last moves: Desktop 16, Taskbar 17; all 17 apps are on the library)
- `cli.run_hooks` / `cli.status`: `sock` may be a function `send(line, timeout)` (None / "" /
  reply), the transport of an app whose instance is not a nfua_common socket (the Taskbar's
  D-Bus instance). Recipe "An app whose instance is not a nfua_common socket".
- README: a suite that tests the region FILE needs `NFUA_SHELL_REGION=` (empty), also through
  `nfua_hidden --env`. ADOPTION.md: moves 15, 16, 17 done, with what each app kept as its own.

**0.1.15** (2026-11-15, after the real session was killed by a test probe's `pkill`)
- Harness: inside `nfua_hidden`, `pkill` and `killall` are stand-ins that only signal the
  session's own processes and say when they left others alone (`testing/sessionkill.py`,
  `$W/guard` first on PATH); `nfua_kill_session_procs NAME…` /
  `sessionkill.kill_session_procs()`; `$NFUA_HIDDEN_PID`. Recipe "Never kill by name".

**0.1.14** (2026-11-15, from Programs and Features)
- `instance.deliver`: the default is now `starting=False` (None at once when nobody listens).
  With the old default a front end written after the recipe waited 10 s on every cold start.
  No app is affected: every `deliver` call in the apps already passed `starting=False`.
- `qt.leave.leave(rc, threads=…)`: leave a PyQt6 program without taking Qt apart (no native
  crash at exit); `leave.stop_workers`, `leave.close_windows`.
- `testing.startquit` / `nfua_quick_starts`: N quick starts and quits, fails when a copy was
  killed by a signal or did not end. Recipe "Leaving without a crash at exit".

**0.1.13** (2026-11-15, from the Explorer's move)
- **Defect fixed:** `instance.lock_pid()` took the lifetime lock for an instant, and a start
  that called `instance.lock()` in that instant got None and believed another copy was
  starting (with hooks polling `--status`, a `--background` start could end without becoming
  the instance). The holder now carries a mark the probe only asks for, the probe's fallback
  is a shared lock, and `lock()` repeats its attempt (up to 0.06 s, `wait=`) when the lock is
  taken without a mark. A real holder is still refused at once. Recipe "The lifetime lock and
  its probes".
- `cli.status(..., running=fn)` / `run_hooks(..., running=fn)`: `running()` is now also asked
  when a copy holds the socket but gave no status; the status then reads `"running": true`,
  the pid, `"answering": false`. Without `running=` nothing changes.
- README: a request taken by a silent copy is carried out when it wakes, although the front
  end printed "did not answer"; every settings write fsyncs on the caller's thread (numbers).
- ADOPTION.md: move 15 (Explorer) done, and what it did differently.

**0.1.12** (2026-11-15)
- `testing/fake_sni_watcher.py` does nothing when imported (it starts its service only when
  run as a command), so every module of the library imports; the import test skips nothing
  but `__main__`.

**0.1.11** (2026-11-15, after the moves of the Clipboard, the Action Center and Search; one
hazard closed, additions)
- **Hazard closed (harness):** the real `~/.local/share/icons`, `themes` and `fonts` were
  links inside the sandbox HOME, so an installer test without a fence wrote REAL icon files.
  They are now outside it (`$W/look`, on `XDG_DATA_DIRS`; fonts through fontconfig); the
  sandbox's own folders are empty. Icons, fonts and the window theme are found as before.
  A test that looked for a real icon at `$HOME/.local/share/icons/...` by path must use
  `$NFUA_LOOK/icons/...` or the icon theme.
- Harness: the session fails (exit 97, `hidden: FAIL`) when the desktop portal or the keyring
  ran in it all the same (a suite replaced `XDG_DATA_DIRS`); `hidden.blocked_ran()`.
- `config.cached(path)` and `Config.fresh()`: settings for a hot path, one `os.stat` per call.
- `keys.type_text`: Cyrillic text on a screen without a Cyrillic layout adds `ua` on demand
  (`keys.layouts("us,ua")` first is no longer needed); `keys.current_layouts()`.
- `cli.Custom`: a parser that only takes text no longer crashes `effective()` on a stored
  list or dict (the default is in force); the rule "parsers take typed values too" is written
  down.
- `qt.widgets.PaintWatch`, `qt.widgets.wait_painted`, `testing.hidden.wait_painted`,
  `nfua_wait_painted`: "visible is not painted".
- `installer.main_flags(..., extra={flag: fn}, options=(switch, ...))`.
- README: what a move onto `config` / `cli` changes on disk and for the user.
- **Defect fixed (the first rule, tests never touch `:0`):** `qt.widgets.raise_window` →
  `x11.activate` opened `$DISPLAY` also in an offscreen process; with the Claude shell's
  `DISPLAY=:0` an offscreen test sent window id 1 to the real screen (BadWindow, the test app
  died). Now `x11` opens `$DISPLAY` only for an X program (`x11.platform_is_x11()`: not when
  `QT_QPA_PLATFORM` or the running Qt application is offscreen / minimal / wayland);
  `raise_window` does only its Qt part off xcb; `activate` refuses ids that cannot be X client
  windows. A display the caller names is still used. `NFUA_COMMON_DEBUG=1` prints a line when
  a call is skipped. Tested with a stand-in display socket that records every connection:
  none arrives from `raise_window`, any `x11` call, `keys`, `mouse`, `shot`. An offscreen test
  should still drop `DISPLAY` itself (`offscreen.setup()`, `nfua_offscreen` do).
- `offscreen.setup()`: the user's fonts are named in the sandbox's fontconfig, no longer a link
  inside its HOME (same reason as the look folders).
- Working rule: the live folder is only fast-forwarded to tested commits; work happens in the
  worktree `<apps>/nfua-common-dev` ("Rules for changing the library"). New test: every
  module imports with warnings as errors and no function uses a name its module lacks.

**0.1.10** (2026-11-15)
- Servers: no periodic timer even while a client is connected: one single shot at the next
  deadline (`LineServer.next_deadline()`). A client that stays connected and silent costs 0
  wake-ups until it is dropped after 5 s (tested for Qt, GLib and select).
- **Defect fixed:** `instance.ask` left its socket unclosed when nobody listened (a
  ResourceWarning under `-W error` / `PYTHONDEVMODE` on every start of a first copy; so did
  `deliver`, `hand_over` and every hook through it). A test runs every front-end call
  against missing, stale, busy and hung sockets with warnings as errors.
- `tests/hidden_idle.py`: a bare Qt app against one with every library piece, on a real X
  screen: both 0 while quiet, both woken alike by root-window changes.

**0.1.9** (2026-11-15, after Alt+Tab's move; one defect fixed, additions)
- **Defect fixed:** `QtLineServer` and `GLibLineServer` ran a timer every second for the whole
  life of the process, and `SelectLineServer` woke once a second. Now only while a client is
  connected or a reply is open: an idle server has 0 wake-ups (tested over 5 s for all
  three). Resident apps get it at their next restart.
- Harness: `--compositor` (really on in the sandbox), `x11.compositor_running()`.
- `instance`: a socket path over the kernel's 107 bytes is reached through its folder
  (`/proc/self/fd/N/name`) by `ask`, `deliver` and the servers.
- `testing.keys`: `down` / `up` (bare events), `hold(settle=0)`; new `testing.mouse` / `nfua_mouse`.
- `cli.Int` / `cli.Num(..., clamp=True)`: an out-of-range stored value counts as the nearest bound.

**0.1.8** (2026-11-15, after Snip's move; additions, one warning fixed)
- `instance.Later(limit, fallback)`: a handler may answer later (`later.reply(text)`), with a
  time limit; exact on the Qt and GLib servers.
- `PING` is answered `PONG` also when the handler returned an `ERR …` text for it.
- `restart.start_detached` waits for its child in a thread: no ResourceWarning under
  `PYTHONDEVMODE`, no zombie.
- Harness: `--real-bin` (real `~/.local/bin` at the end of PATH).

**0.1.7** (2026-11-15, after the Event Viewer's move; additions)
- `cli.ReadOnly(default, why, help)`: shown by `--status` / `--get`, refused by `--set`.
- `cli.Num` with a whole-number default keeps whole values whole (10, not 10.0).
- `cli.run_hooks(..., running=fn)` / `cli.status(..., running=fn)` and `instance.lock_pid(app)`
  for an app without a command socket.
- Exit codes named and fixed: `cli.OK` 0, `cli.REFUSED` 1, `cli.USAGE` 2.
- Harness: `--home DIR`, `--pass-prefix PREFIX`, `--wm-key KEYS=ACTION` (xfwm4 shortcuts in the
  sandbox) for suites that had their own sandbox.
- `restart` test mode (`$NFUA_COMMON_RESTART_TEST`, on in every harness): unit calls are
  recorded (`restart.test_calls()`), systemd is never touched, the command starts detached.

**0.1.6** (2026-11-15, after the Photo Viewer's move; additions, two behaviour fixes)
- Instance line: `surrogateescape` on both ends (server and `ask` reply), so a file name that
  is not valid UTF-8 arrives unchanged (it arrived with replacement characters).
- `instance.deliver` (send once, then PING; reply / `Late` / `""` hung / `None` nobody),
  `instance.hung_text`, `instance.PING`; every `LineServer` answers `PING` with `PONG` when
  the handler has no answer of its own. `hand_over` no longer sends a taken request twice.
- `cli`: `--set K1=V1 K2=V2 ...` all or nothing (wire `SETMANY`, `parse_many`,
  `serve_hook(apply_many=)`, `run_hooks(write_many=)`).
- Harness: `nfua_shot FILE [WINDOW]` / `testing.hidden.shot(path, window=0)`.
- Harness: `testing.keys` / `nfua_key`: the one real-key sender (XTest), replacing `xdotool key`
  and the three per-app copies; the session exports `$NFUA_HIDDEN_DISPLAY`. `x11.Display.text`.

**0.1.5** (2026-11-15; the user's decision: the format is chosen on a Region page, not fixed)
- `fmt` follows `~/.config/nfua-shell/region.json` (`numbers`, `dates`: a locale name or
  `system`); same function names, same text as 0.1.4 when numbers = `en_US`. The locale's
  data is read once per name from `locale -k`; `setlocale` is never called.
- New: `fmt.date`, `fmt.time`, `fmt.datetime`, `fmt.strftime`, `fmt.first_weekday`,
  `fmt.region`, `fmt.on_change` / `off_change`, `fmt.Region`, `fmt.locales`, and for the
  Settings page `fmt.set_region`. `qt.widgets.region_numbers` / `region_locale`
  (`us_numbers` is kept for its callers). `nfua_common --region [NAME]`.
- The test harnesses pin `NFUA_SHELL_REGION=en_US:en_US`.
- [REGION.md](REGION.md): the file and the rules, for programs in other languages too.

**0.1.4** (2026-11-15, after the Device Manager; additions only, old calls give the same text)
- `theme`: the lengths the style sheet text hard-coded (1 px borders, menu icon / indicator /
  arrow, scroll handle margin) are in `METRICS`; `theme.scaled(factor)`,
  `style_sheet(scale=, font_px=)` for model B apps.
- `testing.offscreen.setup(model="A" | "B")`: says which scaling model the app uses.
- New `qt.accesskeys`: access-key underlines only while Alt is held or menus are used by
  keyboard (house rule).
- New `fmt`: number forms (since 0.1.5 in the chosen regional format); `qt.widgets.us_numbers(widget)`.

**0.1.3** (2026-11-15, after the Run box; additions, one exit-code fix)
- **Defect fixed:** `scale.qt_scaling_off` leaked into started programs with no way back. It now
  records what it changed; `scale.child_env()` / `original_env()` / `restart.launch()` give
  started programs the session's environment.
- `installer.main_flags`: a step that returns True (or None) exits 0, False exits 1
  (`return ins.undo()` used to exit 1 on success). `installer.exit_code`.
- `cli`: `strict=True` (hook word only as first argument), `cli.Action` + `--do`.
- `Installer.xfce_hotkey` / `hotkey_status`, undone by `undo()`.
- `theme`: dialog roles and metrics.

**0.1.2** (2026-11-15, after the Settings move; additions only)
- `cli.run_hooks` takes `keys={}` / `cfg=None` for an app with status only, and `cfg` may be a
  function returning the settings dict.
- `qt.widgets.png_bytes(icon | pixmap | image, size)` and `offscreen_gui_app()` for installers.
- `qt.winstate.save(win, tracker)` gives the tracked normal place also for a window that is
  minimized when saved.
- `testing.wmcheck`: ready-made window-manager checks. `Checks.eq` takes an optional detail.
- README: one small per-app module for the path lines is fine.

**0.1.1** (2026-11-15, after the Calculator's move; 0.1.0 callers work unchanged)
- `cli.Word` matches without regard to case and returns the choice as the table writes it
  (0.1.0 lowercased the value and could not accept `QWORD`).
- `scale.app_scale` no longer runs `xfconf-query` by default (`ask_xfconf=False`); the query's
  time limit is 1 s (was 5 s). `desktop_scale` still asks by default.
- `config.merge_write(..., replace_broken=True | dict)` and `Config(..., replace_broken=True)`
  for the "a broken settings file is replaced" policy; the broken text is kept as
  `<file>.broken`.
- `instance.lock` / `lock_path` follow `$<APP>_SERVER`: the lock sits next to an overridden
  socket. Without the override the path is the 0.1.0 one.
- New: `config.leaves`, `baseline`, `diff`, `save_changes` (leaf-wise save of a whole state);
  `qt.winstate.NormalTracker`, `is_big`; `winstate.to_list`.
- Fixed: `qt.winstate.save` gave the client position while `restore` sets the frame position
  (a window would creep by the frame size at each restart). Now both use the frame position.

## Rules for changing the library

- **`<apps>/nfua-common` is the LIVE library and is never edited.** Every app imports it
  from that folder each time it starts (Win+R, the Calculator, Settings, the daemons at their
  next restart), so a half-written file there breaks whatever the user opens in that moment
  (it happened on 2026-11-15: a class based on `QObject` without the import, for a few
  minutes). The rule:
  1. All work happens in the git worktree `<apps>/nfua-common-dev` (branch `dev`). Its own
     suite runs there (`tests/all.sh` finds the library from its own place).
  2. App suites are run against the dev copy before anything goes live:
     `NFUA_COMMON=<apps>/nfua-common-dev nfua-shell --test <apps>`.
  3. The live folder only ever moves from one tested commit to the next, in one step:
     `git -C <apps>/nfua-common merge --ff-only <commit>` (the live checkout stays on
     `master`, always clean: `git status --short` prints nothing).
  4. `tests/all.sh` imports every module with warnings as errors (also under `-X dev`) and
     checks that no function uses a name its module never imports, so a missing import
     cannot be committed.
- Every app depends on it: run `tests/all.sh` before a commit, and `nfua-shell --test shell`
  (through the coordinator) after any change of behaviour.
- Keep the API small. Adding a call or an optional argument: raise the last version number.
  Changing what an existing call does: avoid; if it must be, raise `API` in `__init__.py`,
  write it in DIFFERENCES.md and tell the coordinator before committing.
- Neutral modules import only the standard library (tested). Qt code goes in `qt/`, GLib code
  in `gtk/`.
- Tests only on hidden screens / offscreen, a private runtime folder on every
  `dbus-run-session` (the harness does both). Nothing here ever touches `:0`.
- This project never edits another project. An app moves onto the library in its own chat,
  one app at a time (ADOPTION.md).

## Left alone on purpose

- **Looks.** No app is asked to change a colour, a font or a pixel. `theme` and `qt.crisp` are
  there for new windows and for app chats that choose to converge.
- **Flyout windows** (popup flags, keyboard-grab retry, placement above the taskbar), **icon
  lookup** (Search's app resolver, the Explorer's file-icon engine; slots since 0.2.0 are
  `nfua_common.assets`), the **symbol glyph helper**, **self-painted menus** (`NPMenu`), toggle switches: surveyed (SURVEY.md section 6),
  not in version 0.1. They are look code with visible differences between apps; a later version
  can take them one at a time, with the user looking at the result.
- **A hand-written StatusNotifierItem.** Nobody has one; `qt.tray` wraps `QSystemTrayIcon` like
  the three apps do. The host side stays in the taskbar.
- **Installer parts tied to one app**: xfce4-session client lists, hotkeys, mimeapps, D-Bus
  activation files, systemd unit files.
- **Fake notification server, fake windows, input drivers** used by single suites: they stay
  with their apps until a second app needs them.
- **nfua-taskmgr** (C++/Qt6): it can use `testing/hidden.sh` and the wire conventions, nothing
  else.
- **Wire formats.** The library carries lines; what an app's socket speaks stays the app's.
