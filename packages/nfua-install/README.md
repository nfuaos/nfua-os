# App Installer (`nfua-install`)

NFUA OS program, NFUA-native from the start (2026-11-19). Python 3 + PyQt6 on `nfua_common`. On demand: no
hotkey, no autostart, not resident. Nothing is checked, downloaded or installed until the user clicks, with ONE
exception the user switches on: **automatic updates** (Settings > Update; OFF by default and off on the
development PC), the system timer `nfua-update.timer`, enabled only through the helper's SetAuto. Work
happens in `<apps>/nfua-install-dev` (branch `dev`); this folder only gets fast-forwards
from the coordinator after an official `nfua-shell --test install` run. Brief: `<apps>/notes/briefs/nfua-install.md`.

## Use

```
nfua-install                              the window (Updates)
nfua-install FILE                         the window with that package file (.deb) or AppImage (by its first bytes)
nfua-install --page updates|browse|extras|history
nfua-install --page browse --package NAME  Browse apps with that package's details open; a search pre-filled with
                                           NAME when no package has exactly that name (second start: PACKAGE<TAB>NAME);
                                           nothing installs before Install
nfua-install --page extras --select ID [ID...]   Components & Extras with those parts / bundles ticked; unknown ids are
                                           left out with a note; nothing installs before Install (plan, Yes, password)
nfua-install --list [--json]              updates waiting (from the last check: nothing downloaded), held, phased
nfua-install --search TEXT... [--json]    search the package catalog
nfua-install --show NAME [--json]         details of a package
nfua-install --plan OP [NAME... | FILE]   what apt would do (apt-get -s), JSON with the red lines;
                                          OP: install remove purge update update-all deb autoremove
nfua-install --inspect FILE [--json]      what is in a .deb or an AppImage (an AppImage is never run)
nfua-install --appimages [--json]         the AppImages installed with App Installer
nfua-install --extras [ID...] [--json]    Components & Extras with their state and about line; with ids: the plan
nfua-install --flatpak [--json]           Flatpak on / off, Flathub added or not, apps installed for you
nfua-install --catalog [--json]           featured apps (catalog/featured.json)
nfua-install --ge-proton [--check] [--json]
                                          installed GE-Proton builds and latest available version (--check queries
                                          GitHub; refused from a Claude session)
nfua-install --install-ge-proton          open App Installer to install or update GE-Proton (callable by nfua-games)
nfua-install --history [--json]           jobs run from the window
nfua-install --status | --version
```

The command line only reads, except `--updates` (below). Other changes are made in the window.

## Update engine (`--updates`): Settings > Update drives it
```
nfua-install --updates check                    Check now: package lists through the helper (refresh action), then the list
nfua-install --updates list [--json]            updates by channel ("NFUA OS" = Release Origin "NFUA OS", "Ubuntu" = the rest),
                                                counts, security, held, phased, last check, helper version + what it can do
nfua-install --updates install [NAME...]        none: everything that updates without removing anything (upgrade --with-new-pkgs)
             [--only security|nfua|ubuntu]      a group from the list
             [--accept-remove A,B] [--accept-downgrade C]   red lines the user confirmed
             [--plan]                           the plan only (allowed from a Claude session)
nfua-install --updates history [--json]         update sets, App Installer's jobs, apt's own /var/log/apt/history.log
nfua-install --updates hooks                    the after-change hooks an automatic run left pending
nfua-install --updates auto [get] [--json]      automatic updates: {enabled, installed, schedule daily|weekly, day 0-6
                                                (0 = Monday), time HH:MM, what security|all, mode notify|install,
                                                keep_sets, timer {enabled, next}, last_run}
nfua-install --updates auto on | off | set KEY=VALUE...   through the helper's SetAuto (password every time)
nfua-install --updates undo SET [--plan] [--accept-downgrade A,B] [--accept-remove C]
nfua-install --updates clean --plan [--json]    Remove old: {items [{kind kernel|cache|set|autoremove, name, bytes}], bytes}
nfua-install --updates clean [KIND...] [--accept-remove LIST]   runs it; autoremove only with its exact list (else exit 3)
```
`--json-progress`: every stdout line is one JSON object `{"phase", "package", "percent", "message", "overall", ...}`;
phases `start plan confirm authorize check download install hooks done error`; `percent` is the phase's own,
`overall` the job's (0-100, never goes back); the last line is `done` (with `ok`, `hooks`, `fix_patches`, and for
check the new `state`) or `error` (with `kind`) or `confirm`. Exit codes: 0 done, 1 failed / cancelled, 2 usage,
3 needs confirmation (`confirm` line with `red` and `unaccepted`; run again with the `--accept-*` lists, or the
helper answered PlanChanged), 4 refused (`ClaudeSession`, `NotAuthorized`, `Dismissed`, `NotInstalled`, `Outdated`
(helper too old for that feature), `Busy`, `Invalid`). SIGTERM / SIGINT = Cancel (only while downloading; the
helper refuses once dpkg runs and the job finishes). The plan is simulated as the user first; red lines (removals,
downgrades) stop at `confirm` before any password prompt. After a job that changed packages the hooks run as the
user (`check-patches`, `post-change.d`) and the job goes into History. From a Claude session everything except
`list`, `history` and `--plan` is refused before the helper is called. A feature the installed helper is too old
for answers `Outdated` (`list`'s `helper.can.auto|undo|clean` say it beforehand: they need helper 1.1).

**Automatic updates** (`autocfg.py`): settings `/etc/nfua-install/auto.json` (root-owned, readable), schedule in
`/etc/systemd/system/nfua-update.timer.d/10-schedule.conf` (OnCalendar, RandomizedDelaySec 20 min, Persistent).
Each run (`nfua-install-helper --auto-run`, root, no bus) is skipped while the user of the active seat
(logind seat0, `loginctl`; no seat = no Game Mode / game check) has NFUA Game Mode on
(`/run/user/<uid>/nfua/gamemode/state.json`, read as root with no link followed anywhere below /run/user, opened
non-blocking, and only a regular file of that user of at most 4 KiB in a folder that user owns: a FIFO, a link to
/dev/zero, a huge file or another account's file is ignored, so no other user can hang or hold back the timer), a
game of that user runs (a process of that uid with SteamGameId other than 0, WINEPREFIX or `cs2` in /proc),
on battery, on a metered connection (NetworkManager) or while another package job runs; else Check for updates,
then `notify` (a notification per signed-in user: "N updates ready") or `install` (security only or all, as an
update set with source `automatic`; anything that would remove or downgrade a package or touch a hold is NOT
installed: "Updates need you"). Every run goes to `/var/lib/nfua-install/auto/runs.jsonl` + `last.json`; the
user's hooks of an automatic install run at the next `--updates hooks` (Settings calls it; `list.hooks_pending`).

**Update sets / Undo** (`rollback.py`; ext4 root: package-level rollback, no snapshots): every helper job that
changes packages (install, remove, purge, update, update-all, deb; not autoremove) first keeps the OLD version of
each package it upgrades, downgrades or removes in `/var/lib/nfua-install/rollback/<id>/` (a hard link to apt's
cache copy, else `apt-get download name=version`; checked by its own fields and sha256) with `set.json`. Undo
(`--updates undo ID`): only when every package is still as the set left it and each old copy exists (else
`why`); the plan (downgrades + removal of what the set newly installed) is red and confirmed; the helper checks
the set again as root, verifies every file's sha256, simulates and runs `apt-get install --allow-downgrades
[--no-remove] FILES... NEW-`; hooks run after. The newest `keep_sets` (default 3) sets are kept.

**NFUA OS channel** (`channel.py`): NFUA OS ships as signed .debs in its own apt repository (Release `Origin:
NFUA OS`, `/etc/apt/sources.list.d/nfuaos.sources` with `Signed-By: /usr/share/keyrings/nfuaos.gpg`), so its
updates use this same engine and apt checks the signatures. `list` puts packages whose candidate origin is
"NFUA OS" in the `nfua` section and the rest in `ubuntu`. The `nfua` section has `version` (the `nfua-os`
package's, else `/etc/nfua-release`) and `message`: "Development install: updated by the coordinator" (the shell
runs from a git checkout: `read_only`, and `install --only nfua` is refused with `ReadOnly`), "No NFUA releases
published yet" (no sources file), or a note when the sources file has no key. Tested against a stand-in signed
repository with the real apt-get (private APT_CONFIG and DPKG_ADMINDIR, throwaway GPG key); nothing is published.

**A package's own questions** (helper 1.2; debconf): a package that asks something while it is set up (the
installer of the classic web fonts asks to accept its licence) is installed with debconf's passthrough frontend
on a root-only socket the helper serves (`/run/nfua-install`); each question goes to the caller (`Question`
signal) and waits for its `Answer` (only the caller that started the job; refused from a Claude session). The
window shows the package's own texts (the licence in a scroll box, "I accept the licence" / "I do not accept
it", not accepted until the user picks); `--updates install` writes a JSON `question` line and reads
`{"answers": {...}}` from stdin. Nothing is ever pre-answered (no debconf-set-selections anywhere): no answer,
Cancel, the caller gone or 30 minutes keep the package's default, so a licence is declined; the install then
stops with "The licence was not accepted..." and what this job newly added is removed again (only when that
removal takes nothing else); a package that was already installed and is left not set up is named. The timer
and older callers keep the noninteractive frontend. Tested with the stand-in and with the REAL debconf
passthrough frontend (as the user, private debconf database).

**Fonts group** (Browse apps): free fonts and the distribution's installer of the classic web fonts
(multiverse), each with the archive's own name and summary.

**Recommended (curated entries, `catalog/featured.json` "curated")**: one archive package under a title and
subtitle in NFUA's words, first in Browse apps; deep link `nfua-install --page browse --entry ID` (second start:
`ENTRY<TAB>id`); `--catalog --json` gives each entry's state. "Classic web fonts" = `ttf-mscorefonts-installer`
(it downloads the publisher's original installers; never loose font files or other download links). Install is
two clicks: **Install** -> (password) -> the package's own licence -> **Accept** (Decline is the default button);
the plan dialog appears only when something would be removed or downgraded. When the entry's archive component
(multiverse) is off, one question first, then the same job turns it on (helper `components`: the archive's own
entries only, PPAs untouched, a copy of each changed sources file in /var/lib/nfua-install/sources-backup),
reads the lists again and installs. The entry's `expect` (the font folder, at least 10 .ttf) is checked by the
helper after the job: missing = a failed install in the log and History, the message "The fonts could not be
downloaded (network or mirror problem). Nothing else was changed." with **Retry** (`reinstall`: the package's
download again) and **Remove**. The download runs inside dpkg (update-notifier's downloader, a dpkg trigger, with
its own 60 s timeout per stalled connection); it is not killed from outside (that would leave dpkg unfinished and
block apt), and the window never waits silently: the helper sends "Still working ... (N min so far)" whenever apt
has been quiet for 30 s. A declined licence (the real installer then exits 0 without fonts) is rolled back:
what the job added is removed again.

**Smart search** (`catalog/alternatives.json`, `alternatives.py`; extend the table freely): a search for a
well-known program that has no Linux build (Photoshop, Illustrator, Premiere, After Effects, Lightroom, Paint.NET,
InDesign, Audition, 3ds Max, Maya, Clip Studio, Canva, Final Cut, Vegas, FL Studio, AutoCAD...; case-insensitive,
partly typed, small typos, the name inside a longer text) shows a card above the normal results: "X isn't made
for Linux. Similar:" and rows: distribution packages (the usual Install; their Flathub id only when the archive
lacks them and Flatpak is on; unknown ones left out), web apps (badge Web · Free / Account / Paid plan; **Open in
browser** = xdg-open of the maker's own address, **Pin as app** = `~/.local/share/applications/
nfua-webapp-ID.desktop` opening it in an app window of a Chromium-family browser, else xdg-open; Unpin),
makers' download pages (**Open download page** + a one-line how-to; never an installer link or copy), and
App Installer's curated entries (a search for arial / times new roman / fonts finds Classic web fonts). A name
that is itself a package (blender, obs, gimp) shows no card; real results always follow. `nfua-install
--alternatives TEXT [--json]` shows the card from the command line. The table is checked by the tests: https
pages of the makers only, no installer files, prices, alternatives that exist.

**Apps first** (`appstream.py`): search results are grouped with the distribution's own AppStream data (the
dep11 `Components-*.yml.gz` files apt keeps in `/var/lib/apt/lists`, icons from `/var/lib/swcatalog/icons`;
read by a small line reader, cached in `~/.cache/nfua/install/appstream.json`, rebuilt when a list file changes;
no network). **Apps (n)** first (desktop / console / web applications: display name, one-line summary, icon; the
package name in the tooltip), **Other packages (n)** (folded when there are apps or programs), **Developer
packages (n)** folded (libraries, -dev, -doc, -dbg, plugins / add-ons, language bindings: lib*, python3-*,
ruby-*, node-*, golang-*, purple-*, gstreamer1.0-*, *-perl ...). Without AppStream data: one plain list.
`--search` prints the same groups; `--search --json` rows carry `"kind": "app" | "other" | "developer"` (apps
first) and apps also `title`, `app_summary`, `icon`.

**Well-known programs** (`catalog/programs.json`, `programs.py`): always on top of a search that names them
(Discord, Chrome, VS Code, Zoom, Spotify, Telegram, Signal, Slack, Firefox, Thunderbird, Chromium, Brave, Heroic
(epic games), Prism Launcher (minecraft), Steam, OBS, VLC, LibreOffice, qBittorrent; typos and partial names).
One route each, shown with the publisher:
- `archive`: the distribution's package (Steam = steam-installer, OBS, VLC, LibreOffice, qBittorrent).
- `flathub` (Spotify, Telegram, Signal, Slack, Firefox / Thunderbird / Chromium: the archive only has snap
  wrappers, Brave, Heroic, Prism): needs Flatpak turned on and Flathub added (the Flatpak page, the user's
  clicks; **Set up Flatpak...** goes there), then the usual Flathub install for the user (permissions first).
- `deb` (Discord, Chrome, VS Code, Zoom): the maker's own package from its official https address. **Install**
  first asks the server for the size (HEAD; only now anything reaches the network) and shows host, publisher,
  size, whether the maker publishes a checksum, and whether the package adds the maker's update source (Chrome:
  yes; VS Code: its own set-up question; Discord / Zoom: no) + the full-rights warning; **Yes** downloads into
  `~/.cache/nfua/install/downloads` (0700). Every redirect must stay https on the entry's `hosts`, size limit as
  for package files, VS Code's sha256 from the maker's update API must match, the file's `Package` must be the
  expected one and its architecture this computer's; any failure removes the file. Then the normal package-file
  install (plan, red lines, password, hooks, update set). When apt already knows the package (the maker's update
  source is set up, e.g. Chrome here) Install is a plain apt install. No checksum published (Discord, Chrome,
  Zoom): said in the details and the question. Zoom's package signature is not checked yet.
- Probe and download are refused from a Claude session (before any network). `--programs TEXT [--json]` shows
  the entries a search puts on top (no network). Nothing new runs as root: no helper change.

**Makers' updates** (programs installed as the maker's own package without an update source: Discord, Zoom,
VS Code without its maker's own source): **Check for updates** (the user's click; never at start, never by the root
timer) also asks each maker for its current version without downloading: Discord / Zoom = the official
address's redirects followed by hand with HEAD (only https on the entry's hosts) and the version read from the
path (`/x64/1.0.170/Discord.deb`), VS Code = `productVersion` of its update service; compared with dpkg's
rules. Newer ones are listed under Updates in "Programs from their makers" (saved in
`~/.local/state/nfua/install/maker-updates.json`, shown again without network; one installed meanwhile drops
out); **Update program** = the same verified download + package-file install. A maker that cannot be asked, or an answer without a readable version, is a "can't check" row (reason in the tooltip), never an update. A program apt already knows a
newer version of is left to the normal list. `--maker-updates [--check] [--json]`. While automatic updates are on, a
**user timer** `nfua-maker-check.timer` (`~/.config/systemd/user`, `makerauto.py`, same schedule, 30 min random
delay) runs `nfua-install --maker-updates --check --notify`: versions only, one notification ("Open App
Installer > Updates"), never a download, never root. It is written / removed to follow automatic updates (after
every change of them, by install.py, at the window's start; `--maker-updates --sync`); a run that finds them
off removes it.

**Maker's signature** (`sigcheck.py`): Zoom signs its .deb dpkg-sig style (a `_gpgbuilder` member). The entry
pins the fingerprint from Zoom's support page (84C3 65D6 CC9A 4886 CA92 6BCC 4F21 9739 9706 AC24, key for 6.7.5
and later, checked 2026-11-20); after the download the key file comes from `https://zoom.us/linux/download/pubkey`
and must hold that fingerprint, the signed list must be signed by it (gpg VALIDSIG, throwaway GnuPG home, never
the user's keyring, no agent) and must cover every part of the package with matching md5 / sha1 / size. Test
packages: `tests/samples/sig` (throwaway keys; secret keys not kept). Discord's 1.0.x package is a ~4.4 MB
starter that downloads the ~94 MB app into the home folder on first start and updates it itself; its card says
so.

**Gaming tab** (`catalog/gaming.json`): native programs gamers commonly use, by section (Launchers & stores,
Recording & streaming, Performance & monitoring, Mice / keyboards / RGB, Mods & tools, Voice & remote play);
each one is a `programs.json` entry with its route, publisher and `checked` date (routes checked 2026-11-20:
archive where 26.04 has it, else Flathub (verified or said to be a community package: TeamSpeak) or the maker's
.deb: Discord, Parsec). Same cards, details and installs as the programs on top of search; read again each time
the tab is shown and after every package job (Browse apps likewise redraws its featured list or search after a
job, the picked row kept, so the Installed column and the buttons are current). `--gaming [--json]`. Left out on purpose: Nexus Mods app (its repository is archived),
programs made only for other systems.

**Icons**: the user's set "App Installer iOS" (2026-11-20), copied 1:1 into `icons/app` and `icons/tabs`
(`SOURCE.txt` = sha256 + where from; `png-full/<name>_<size>.png` + `svg/`): `install.app` (window, menu entry
at every size byte for byte) and the seven sidebar slots incl. `install.gaming`; untinted, exact sizes (all 11 sizes 16-256 are in the set: nothing missing, nothing shrunk); no Fluent stand-in for these slots.

**One package job for other programs** (`--packages`, `packages.py`; Device Manager's driver switch):
```
nfua-install --packages --install A,B[:i386] --remove C,D [--accept-remove LIST] [--accept-downgrade LIST]
             --reason TEXT --from APP [--restore-type driver|install] [--skip-restore] [--plan] --json-progress
```
ONE helper Run (operation `change`: `apt-get install A B:i386 C- D-`, helper 1.2): one password, every removal in
red (the named ones too) and accepted first (exit 3 + `confirm`), its own update set with the reason (Undo puts
the old branch back, `:i386` copies kept apart), the hooks, History with reason and caller. Output and exit codes as
`--updates install`; `--plan` works from a Claude session.

**Restore points** (nfua-restore, optional): its apt hook (`DPkg::Pre-Install-Pkgs`) makes a point as root before
dpkg changes anything, with no second password. The helper labels every apt run it starts through apt-get's
environment: `NFUA_RESTORE_DESCRIPTION` ("Update: 22 packages", "Install: gimp", "Remove: ...", "Undo of the
update of DATE (...)", "Remove old kernels: ...", "Language: add de_DE.UTF-8", "Automatic update: ...", or the
`--packages` reason), `NFUA_RESTORE_TYPE` only when it is clear (Update for updates, Driver / Install from
`--packages`; otherwise the hook decides, it sees driver packages), `NFUA_RESTORE_SKIP=1` for `--packages
--skip-restore`. Without nfua-restore these variables are simply unused. After a job
that changed packages the progress lines include `{"phase": "restore", "restore": "made", "id", "point"}` for the
point the hook made (found by comparing `nfua-restore --status --json` `last_point` before and after; read only),
or `"restore": "none"` with `last_point`; no restore line without nfua-restore. App Installer never calls
`nfua-restore --create` (one password, one point).

**Languages** (`--language`, `language.py` + `locales.py`; Settings > Time & language calls it):
```
nfua-install --language list [--json]                  generated locales, in_use {locale: [where]}, supported (UTF-8)
nfua-install --language add LOCALE [--plan|--run]       locale-gen LOCALE + its language-support packages
nfua-install --language remove LOCALE [--plan|--run] [--accept-remove A,B]
```
LOCALE as `de_DE`, `de_DE.UTF-8` or `de_DE.utf8` (glibc's SUPPORTED, UTF-8 only). Support packages: `check-language-support
-l xx` when installed, else language-pack-xx, hunspell-xx and the script's fonts (only names apt knows). Remove: the
packages only when no other generated locale of that language stays (red, accepted with `--accept-remove`),
the line in /etc/locale.gen commented out, `localedef --delete-from-archive`. Never removed: a locale in use
(/etc/default/locale, an account's Language / FormatsLocale in AccountsService, this session: exit 4 `InUse`), a
locale a kept language pack lists in supported.d (it would come back), C / POSIX. One helper call (`Language`,
polkit `...install.change`) does packages + locale with one password; JSON progress and exit codes as `--updates`.

**Remove old** (`clean.py`): old kernels (`linux-*-<version>` of every kernel except the running one and the
newest other one; flavourless packages only when no kept kernel shares the version), apt's cached `.deb`s that
are not the installed version of an installed package (installed versions stay: the next update's Undo needs
them; the store's hard links are not affected), update sets except the newest undoable one, and `apt-get
autoremove`'s exact list (separate confirm, its own helper job). The helper's Clean recomputes the plan as root
and refuses anything outside it. When old kernels are part of the request it simulates their purge first and
deletes nothing (no update set, no cached file) unless that plan passes: a purge apt-get cannot plan, or one that
would take other packages with it, ends "nothing was removed" and leaves everything as it was.

## The window
- Sidebar: **Updates**, **Browse apps**, **AppImages**, **Flatpak**, **Components & Extras**, **History**.
- **Updates**: "Last checked", **Check for updates** (`apt-get update` through the helper; password), the list
  (security updates first, ticks), **Update selected** (`apt-get install --only-upgrade NAMES`), **Update all**
  (`apt-get upgrade --with-new-pkgs`: never removes, never dist-upgrade). Held packages stay held and are named;
  phased / kept-back updates are named as "not offered now". Unneeded packages: **Review...** shows the exact
  autoremove list (red, tick to accept); apt's own `autoremove` runs only when the list the helper sees again as
  root is exactly the list the user accepted.
- **Updates, second half** (the same `--updates` engine Settings drives, run as `nfua-install --updates ...
  --json-progress` in the usual progress window): **Automatic updates...** (on / off, every day or a weekday, time,
  security or all, tell me or install them; one password), **Recent updates** (the update sets: date, by you or
  automatic, packages, "can be undone" or why not) with **Undo this update** (its plan in the red confirmation),
  **Remove old files...** (a tick per kind with its size; packages nothing needs are unticked and red with their
  own tick). Greyed with a reason while the installed helper is older than 1.1. After-change checks an automatic
  update left pending run once when the page opens.
- **Browse apps**: visual App Store **Cards** view (default) with a **Compact Table** toggle, category filter pills
  (`Featured`, `Games`, `Video & Audio`, `Graphics`, `Internet`, `Tools`), runtime `48×48` icons (resolved at runtime
  from local `.desktop`/hicolor themes, `/var/cache/swcatalog/icons/`, and Flatpak AppStream caches into
  `~/.cache/nfua/install/icons/`, with procedural `QPainter` category glyph fallbacks), human-readable titles with
  secondary package ids, full descriptions, source badges (`Archive` / `Flathub` / `Official`), inline
  `Install` / `Installed ✓` actions, search (`apt-cache search` + AppStream + smart search), details, and
  **Install / Update / Remove**.
- **GE-Proton tracker & installer** (`geproton.py`): tracks installed `GE-Proton*` builds in
  `~/.steam/root/compatibilitytools.d/` (or detected Steam folder), checks GitHub `GloriousEggroll/proton-ge-custom`
  releases on user click (**Updates** / **Gaming** / `--ge-proton --check`), verifies `.sha512sum` BEFORE extracting,
  and keeps older GE-Proton builds intact so game prefixes never break. Launchable directly via
  `nfua-install --install-ge-proton`.
- **Package file**: a double-clicked `.deb`: fields, size, SHA-256, a warning that a package runs its own set-up
  with full rights, **Install** (through the helper, with the confirmation below).
- **AppImage** (user space, no password, never run to be read): the ELF header gives the squashfs offset and the
  `.upd_info` update information; `unsquashfs` extracts only the top-level `.desktop` file and the icon (following
  `.DirIcon` one link inside the image) into a private temporary folder. Page: icon, name, version, file, target
  folder, update source, SHA-256, the red "runs without a sandbox" warning, **Install** = copy into
  `~/Applications` (checksum checked), executable, menu entry `nfua-appimage-<id>.desktop`, icon under
  `~/.local/share/nfua/install/appimage-icons`. **AppImages** page: the installed ones, **Add an AppImage...**,
  **Check for update** (`zsync|URL` or `gh-releases-zsync|...` through GitHub's public releases API; the address
  is shown and confirmed before zsync downloads; zsync checks the result; the old version goes to the Recycle
  Bin), **Remove** (to the Recycle Bin via `gio trash`; menu entry and icon deleted; only files in the home folder
  named `.AppImage`). Manifest `~/.local/share/nfua/install/appimages.json`.
- **Components & Extras** (`catalog/extras.json`): bundles (**Streamer mode**: OBS Studio; **Gamer**: Steam, MangoHud, the gamemode daemon, NFUA Game Mode, Performance Presets) and parts (`nfua-voice`, `nfua-gamemode`, `nfua-presets`, `nfua-studio`).
  A part is steps: `apt` (one job through the helper, the usual confirmation), `module` (detected via
  `dpkg` status or `/usr/bin/<module>` / `PATH` when `.deb`-installed, or that NFUA program's own
  `install.py` in user space; Remove = its `--undo`), `script` (a script from an NFUA program folder, `--status`
  says whether it is installed, `--undo` removes it).
  The commands are shown before they run; packages a part needed stay when it is removed. Programs are found
  through `nfua_common.apps` by their new names. The right details pane scrolls inside a `QScrollArea`,
  labels wrap cleanly, the `QTreeWidget` has a 240 px minimum width with interactive columns, and the
  main window clamps to available screen geometry.
- **obs-vkcapture**: `tools/vkcapture-build.sh` (like the overlay's gsr-build.sh): builds only the PINNED tag,
  checked by commit and by the sha512 of `git archive`; user-space install (`~/.local`, the Vulkan layer in
  `~/.local/share/vulkan/implicit_layer.d`, links in `~/.config/obs-studio/plugins/linux-vkcapture`),
  `--check / --status / --undo / --pinned / --pin TAG`. Pinned to v1.5.6 (commit a9ea91fe, checked against the
  AUR package's sha512 of GitHub's release tarball and its file tree); `--check` names the missing build packages.
- **Flatpak** (opt-in, `nfua_install/flatpak.py`): off until the user clicks **Turn on Flatpak** (the `flatpak`
  package through the helper, plan + password); **Add Flathub** only on a click (its `.flatpakrepo` address shown,
  `--user`); then search, **Install** for the user only (the app's sandbox permissions shown in plain words
  first), **Check for updates** (asks only), **Update all**, **Remove** (data in `~/.var/app` stays). Every call is
  `--user`; nothing updates by itself. Apps appear in the menu after the next sign-in.
  **Chromium-based browsers (M-16)**: a Flathub entry of `catalog/programs.json` with `"browser_flags":
  "NAME-flags.conf"` (the flags file its launcher reads in its own config folder) gets, right after a successful
  install and in the same job window, Hardware setup's user part for it (`nfua_install/browserflags.py`:
  `python3 -I -B <hardware setup>/install.py --user --browser APP-ID=NAME-flags.conf`, as the user): one clean
  `--enable-features=` line with the VA-API video decoding features where the GPU's driver offers them and, on a
  hybrid laptop, `--render-node-override=` the integrated GPU's render node (the browser never wakes a sleeping
  discrete GPU). A computer with one card on NVIDIA's driver (this PC) gets nothing. Hardware setup is found at
  `$NFUA_INSTALL_HWSETUP` (tests), the shell's app folder, else `/usr/lib/nfua/nfua-hwsetup`; missing or refusing,
  it is one line in the job window and the browser stays installed. Not covered: a browser from a maker's `.deb`
  (its launcher reads no flags file; a copied launcher would go stale with its updates).
- **Default opener**: the menu entry lists the .deb and AppImage MIME types (Exec `nfua-install %f`);
  `install.py --default-opener` makes App Installer the default in `~/.config/mimeapps.list` (earlier choices
  kept and put back by `--undo`, each only while it still names App Installer).
- Every change: simulation as the user -> **Confirm changes** (removals and downgrades in red with a warning;
  Continue stays grey until "I understand" is ticked, Cancel is then the default) -> password (polkit) -> progress
  (Cancel while downloading; once packages unpack it is too late and the window says so) -> the after-change hooks
  (`check-patches` and `~/.config/nfua/install/post-change.d/*`; when check-patches reports an overwritten patch,
  **Fix patches** runs `check-patches --fix`; that tool changes files through `sudo -n`, so where sudo wants a
  password the window says "Fix patches needs your password, which only a terminal can ask for: run
  check-patches --fix in a terminal" instead of only an exit code).
- **Dark <-> Light**: tinted slot glyphs (password shield, package, search, file, warning) are drawn when shown,
  in the colours of the mode in force (`_SlotEngine` / `SlotLabel` in `ui/app.py`), so a live mode switch redraws
  them; they used to keep the colour of the mode they were made in.

## Root helper `io.github.nfuaos.Install1`
`service/install_helper.py` (stdlib + gi), installed root-owned in `/usr/local/libexec/nfua-install/` with its three
modules (`names`, `aptplan`, `debfile`), bus-activated, leaves after 60 s idle.
`GetInfo`, `Run(request)` (blocks until apt ends; signals `Progress`, `Output`, 1.1: `Step` with the package),
`Cancel(token)`; 1.1: `Undo(request)`, `Clean(request)` (polkit `...install.change`), `SetAuto(request)` (polkit
`...install.auto`, password every call); `nfua-install-helper --auto-run` for the timer. Root copies of `names`,
`aptplan`, `aptread`, `autocfg`, `debfile`, `rollback` (stdlib only); `nfua-update.timer` / `.service` in
`/etc/systemd/system` (shipped disabled).
- Refused before any password prompt: CLAUDE* in the caller's process tree; unknown keys or operations (there is no
  dist-upgrade / full-upgrade / release upgrade / hold operation); anything that is not a package name; a `.deb`
  path that is relative, not plain, or comes without the SHA-256 the user saw; removing a
  session-critical package (`names.SESSION_CRITICAL`: X server, LightDM, xfwm4, Python + PyQt6, D-Bus, systemd,
  polkit, sudo, apt, dpkg, libc, bash, coreutils, login).
- Polkit `io.github.nfuaos.install.change` (password on every call) for changes, `...install.refresh`
  (auth_admin_keep) for Check for updates.
- After polkit it simulates again as root with the same command line; any removal or downgrade the user did not
  accept -> `PlanChanged` with the new plan, nothing runs (the window shows that plan for a new confirmation; a
  step that was to follow the job, e.g. a Components & Extras part's own installer, still runs after the retry). The real run adds `--no-remove` whenever no removal was
  accepted, `--allow-downgrades` only for accepted downgrades, never `--allow-change-held-packages`,
  `--allow-remove-essential`, `--force-yes`; config files kept (`--force-confold`).
- A `.deb` is opened only as the caller could open it: root never resolves the user's path. A short-lived child
  with the caller's uid, primary gid and login groups (dropped between fork and exec, so the helper's other threads
  stay root) walks the path from `/` one folder at a time (`O_PATH|O_DIRECTORY|O_NOFOLLOW`), opens the file
  `O_RDONLY|O_NOFOLLOW` and passes the descriptor back over a socket. The kernel checks every right as for the
  caller (search right on each folder, read right, groups, ACLs); any link on the way, or one swapped in mid-walk,
  is refused. The helper then checks it is a regular file under the size limit, copies it into
  `/var/lib/nfua-install/staging` (root only) while hashing; apt installs that copy only when the hash matches; the
  copy is removed afterwards. Tests: `tests/ns_stage.py` runs the staging as root of a private user namespace
  against the `nobody` account (real kernel checks, no real root).
- One job at a time (`Busy`), also against the timer (`/var/lib/nfua-install/job.lock`); log
  `/var/lib/nfua-install/changes.log`. The password is asked BEFORE the job slot and job.lock are taken: an open
  or refused polkit question holds nothing, so other callers and the timer go on meanwhile (Busy before the
  question only while a job already runs; Busy after a yes when another job started meanwhile; Cancel works while
  the question is open). At most 16 requests are worked at once; more are answered `Busy` at once. The CLAUDE*
  walk up the caller's process tree fails closed (refused) when it is deeper than 128 levels.
- A `.deb` copy is written completely (short writes looped; a write that makes no progress is an error) and its
  `.part` is removed on any error. SetAuto writes one call at a time, each on top of the settings saved at that
  moment, through temporary files of their own (unique name, O_EXCL). Turning on an archive component puts every
  changed sources file back when reading the package lists afterwards fails (or anything else fails), and says so. `install.py --undo` disables the timer, removes its schedule and settings,
  and keeps a copy of the logs (not of the kept .debs).

## Install / undo
```
python3 install.py            launcher, menu entry (System), icon
python3 install.py --helper   the root helper + D-Bus + polkit files (sudo; run it yourself)
python3 install.py --default-opener   App Installer opens .deb files and AppImages (mimeapps.list)
python3 install.py --undo     removes exactly what was installed (helper log kept as a copy, file types given back)
python3 install.py --status
```
Run every mode **as your own user, never under sudo**: `--helper` asks for the sudo password itself for each
system file and records them in `~/.local/share/nfua-install/install-root.json`. As root (sudo, pkexec, a root
shell) install.py refuses every mode (exit 2, nothing changed): a sudo run used to put its record in
/root/.local/share/nfua-install and leave the user's record stale. `--status` compares the record with the
installed files (`record.state`: `matches`, `missing` = installed without a record, `stale` = the `changed` /
`gone` / `unrecorded` files listed, `none`) and adds a `note`. `--undo` (and `--undo --dry-run`) with a missing or
stale record removes nothing, exits 1 "NOT done" and names the files; `install.py --helper` as the user rewrites
the system part and its record, then `--undo` works.

## Package (NFUA OS, M3)
`install.py --system --destdir DIR` stages the package `nfua-install` (architecture all) under DIR and nothing else
(no home folder, no sudo, no systemctl, no bus reload, no makers' timer, no mimeapps; allowed as root, before the
root refusal, for the package build; `packaging/package.toml` has the control fields; Depends `nfua-hwsetup`: the
Flathub browser step runs its user part from `/usr/lib/nfua/nfua-hwsetup`):

- the code in `/usr/lib/nfua/nfua-install/` with `catalog/`, `icons/` and `tools/` (Components & Extras runs
  `tools/vkcapture-build.sh`; no tests, docs, installer, `system/`, `service/`), `/usr/bin/nfua-install`, the menu
  entry with the .deb / AppImage types and the icon sizes (the user's set byte for byte);
- the root helper (plan 3.3) in its own folder `/usr/libexec/nfua/nfua-install/` (`nfua-install-helper` =
  `service/install_helper.py`, 0644: the bus and the timer run it through python3 and it has no `#!` line, and its
  stdlib `nfua_install/` modules, byte for byte: the same set as this PC's `/usr/local` copy), bus-activated by
  `/usr/share/dbus-1/system-services/io.github.nfuaos.Install1.service`
  (`Exec=/usr/bin/python3 -I -B /usr/libexec/nfua/nfua-install/nfua-install-helper`, `User=root`), its bus policy in
  `/usr/share/dbus-1/system.d/`, the polkit actions;
- `nfua-update.timer` / `.service` in `/usr/lib/systemd/system` (ExecStart = the packaged helper), **shipped
  disabled**: only the helper's SetAuto enables the timer after the user's password (its schedule drop-in stays in
  `/etc/systemd/system/nfua-update.timer.d/`), as on this PC. `/var/lib/nfua-install` and `/etc/nfua-install` are
  made by the helper. Nothing under `/etc`.

The window reads the package's helper version first (`client.helper_version`: without it every 1.1+ feature would
read "Outdated"), and the package's timer counts as installed (`autocfg.timer_installed`, used by SetAuto and
`--updates auto`). `install.py --helper` refuses (exit 2, nothing written) where the package's helper is installed,
`--undo` leaves the package's system part alone. Everywhere else (this PC) the user install, `--helper`, `--status`
and `--undo` are unchanged (checked against the last commit before the package mode in a throwaway HOME + fake root:
`tests/system_stage_test.py`, `tests/data/user-install-c351911.json`); only the two helper files this wave changed
(`nfua-install-helper`, `nfua_install/autocfg.py`) differ in content, so this PC's installed helper reads "older"
until `install.py --helper`.

## Tests
`bash tests/all.sh` (through the harness, ~20 s): request checks and the plan parser on real `apt-get -s` outputs
(`tests/samples`, Ubuntu 26.04); stand-in `apt-get` / `apt-cache` / `dpkg-query` / `check-patches` acting on a fake
package world (`tests/standins`, `tests/fixture.py`); root's reads and writes for the user (`tests/test_rootsafety.py`: the seat user's Game Mode file as a FIFO, a link to /dev/zero, oversize, linked, another owner in a private user namespace (`tests/ns_state.py`); the ancestor walk at depth 128; short writes and no `.part` after an error); the helper on a private bus with a stand-in polkit (the question before job.lock, 16 requests at once, every
operation, refusals, PlanChanged, cancel, busy, log); the command line; the installer in a sandbox HOME + fake
root; the window offscreen at scale 2 in both looks (pictures in `~/.cache/nfua-install-test/shots`); a check that
the real dpkg database, apt lists and helper folders did not change. Nothing real is ever installed.
