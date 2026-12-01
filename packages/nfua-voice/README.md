# Voice Commands (nfua-voice): voice commands on Super+C or the Menu key

Press **Super+C** (every keyboard has it) or the **Menu key** (the dedicated key between the right Super
key and right Ctrl, missing on most laptops), say a command, stop talking. About a second later it runs. Examples:

| say | does |
|---|---|
| open steam / play <any installed game> / launch paint | starts the app or game (desktop files + installed Steam games) |
| open chrome and paint | starts both (a whole name with "and", such as Devices and Printers, is one app; no app starts twice) |
| close chrome / quit paint | closes every window of that app the polite way (the app may still ask to save) |
| switch to claude / go to steam | brings its window to the front, or starts it when it is not running |
| minimize chrome | minimizes that app's windows |
| close this window / minimize / maximize / restore | the active window |
| show desktop / minimize everything | shows the desktop |
| open youtube / go to gmail / open github.com | the site in the default browser |
| open downloads / open the screenshots folder / open the recycle bin | the folder in Explorer (screenshots = where Snip saves: `snip --get save_dir`) |
| search for weather in Kyiv / google best pizza | Google |
| search youtube for funny cats / play lo-fi beats on youtube | YouTube search (also wikipedia, amazon, github, reddit, twitch, maps, images, steam, translate) |
| find files called invoice / search my computer for tax report | the shell's Search (nfua-search) |
| louder / sound louder / turn it up / volume up | volume +10 % exactly (from 43 to 53; never over 100) |
| quieter / more silent / softer / turn it down / it's too loud | volume -10 % |
| much louder / a lot quieter / louder by 15 | +-20 % / the amount said |
| set sound 60 / set to 60 / sound sixty / volume 60 percent / max volume | volume to that level |
| mute / unmute | the default speaker |
| volume of chrome 30 / set steam volume to 50 / mute chrome / make chrome quieter | only that app's sound streams (pactl sink-inputs of its windows' processes, its application name or program) |
| switch to desktop 2 / go to desktop two / workspace 3 | that virtual desktop |
| turn on game mode / game mode off / toggle game mode | Game Mode itself (`nfua-gamemode --on/--off/--toggle`); "open game mode" opens its window |
| brightness 50 / dim the screen / brightness max | the PC's own `brightness-toggle` when it has one; else the shell's indicator does it with its own device ranking (`nfua-osd --get-brightness --json` → `brightness N --device <default>`: the laptop panel first, as the Action Center slider; without a panel the first DDC/CI monitor of `--get-brightness --ddc`) |
| play / pause / next track / previous track | the media player (MPRIS: Chrome, mpv...) |
| take a screenshot | Snip |
| lock the computer | the lock screen (as Super+L) |
| what time is it / what's the date | shown in the pill |
| how long till sunrise / who is ... / when ... | Google search |
| next desktop / previous desktop / new desktop | the shell's own desktop commands (`nfua-alttab --desktop right|left|new`) |
| move this window to desktop 2 | the active window to that desktop |
| task view / show all windows | Task View (`nfua-alttab --taskview`) |
| snap left / snap this window to the right | the active window on that half of the work area |
| do not disturb / do not disturb for 30 minutes / turn off do not disturb | the Notification Center's focus assist (`--set focus_assist=…`) |
| start a 5 minute timer / set a timer for 90 seconds / timer 1 hour 20 minutes / start a 10 minute timer called tea / remind me in 10 minutes to call mom | a timer in the Clock (`nfua-clock --timer 5m [--label tea]`); without the Clock installed, a notification from a transient user timer `nfua-voice-timer-*` (up to 24 h) |
| cancel the timer / cancel the tea timer / cancel all timers / pause the tea timer / resume the timer / add a minute to tea | the Clock's `--cancel [tea\|all]`, `--pause`, `--resume`, `--plus` ("the timer" = the running one that ends first) |
| start / stop / reset the stopwatch / lap | the Clock's stopwatch |
| start focus / start a pomodoro / pause focus / stop focus / skip the break | the Clock's focus rounds |
| wake me at 7:30 / set an alarm for 7:30 on weekdays / wake me up at 6 am | the Clock's alarms (`--alarm 07:30 [--days weekdays]`) |
| how long is left / how much time is left on the tea timer | read from the Clock (`--list --json`), shown in the pill |
| switch layout / switch the keyboard to Ukrainian | the next keyboard layout, or that one (the layouts you set up) |
| type hello world | the words into the active window as text (Dictation's `nfua-dictate --type`) |
| open display settings / settings for default apps / open the mouse settings | that page of Settings (its own page list); an app's exact name still wins ("sound settings" = the Sound dialog) |
| what can I say / help / show commands | this app's window: the cheat sheet |
| show voice history / what did I say / last commands | the same window: the recent commands, each with "Run again" |
| cancel / never mind | nothing |

Refused on purpose (the pill says so): shut down, restart, log off, sleep, hibernate, delete, remove,
uninstall, format, install, close everything / close all, empty the recycle bin. Entries whose
desktop file shuts down, reboots, logs out, uninstalls etc. are never in the catalog. Nothing
spoken is ever run as a shell command: apps come from the catalog, sites and search engines from
fixed tables, folders from the user folders. A window is closed with `_NET_CLOSE_WINDOW`, never
killed; the desktop, taskbar, other shell parts and protected processes are never touched.

Ukrainian: Whisper listens in the language of the keyboard layout that is active when you press
the key (us → English, ua → Ukrainian; `NFUA_VOICE_LANG=layout`, the default; `auto` detects
among your layouts; or a fixed code such as `en`). A Ukrainian sentence is put into the same
commands (`uk.py`): "Відкрий Хром", "Закрий Пейнт і Стім", "Гучність шістдесят", "Гучніше",
"Наступний робочий стіл", "Постав таймер на п'ять хвилин", "Нагадай мені через 10 хвилин подзвонити
мамі", "Розбуди мене о 7:30", "Знайди котиків на ютубі", "Надрукуй Привіт, світе!". Names said in
Ukrainian are transliterated to find the app ("Відкрий Дота"); search words, reminders, timer names
and typed text keep the words as said.

Misheard words: Whisper sometimes hears "volume lover", "rightness 100", "lost torrent" or "open
mouth". Words that never mean anything else in a command are put right before the rules
(lover → lower, rightness → brightness, mouth → mouse; lost / clothes → close only when the rest
names an installed app), and Whisper is pointed at the command words (faster-whisper hotwords).
When nothing fits but something is close ("next trek", "open steem", "open system services"),
the pill asks **Did you mean "Next track"? Press Menu to run it**: a second press within 8 s runs
it, otherwise nothing happens. An offer is never run by itself.

The pill at the top centre: red dot = listening, hourglass = working, green check = done (with
what was heard), amber = not done and why, blue ? = a near command offered (the key again runs it). Listening ends by itself 0.8 s after you stop talking;
press the key again to end it at once. No speech for 5 s = nothing happens. Max 12 s.

## How it works
- Keys: the `keys` setting (default `<Super>c,Menu`). `install.py` binds each one as an Xfce shortcut
  (`/commands/custom/<key>` = `~/.local/bin/nfua-voice`) when it is FREE; a key that already runs
  Voice Commands under any of its names is kept exactly as it is; a key that runs something else is
  left alone and reported as taken (`hotkeys.py`; `install.py --status` lists them).
  `nfua-voice --set keys "<Super>c,Menu"` rebinds at once and puts back the keys taken off the list;
  Key Binder shows and rebinds them like every shortcut. On a PC where Caps Lock is remapped to
  `Menu` (as on the one this was built on), the XKB option `compose:menu` (set by your keyboard
  setup) makes the physical Menu key (keycode 135) `Multi_key`, bound to Voice by hand there
  (`--set keys "<Super>c,Multi_key"` does the same); Menu stays the other app's.
- `nfua-voice` (client, system python3): starts the daemon when needed (user unit `nfua-voice`,
  session environment) and sends `toggle` over `$XDG_RUNTIME_DIR/nfua-voice.sock`.
- `wire.py`: finds the shared library (`nfua_common`), Dictation's venv and this app's own
  places; other shell apps are found and started only through `nfua_common.apps` (new name
  first, the old one while an app has not moved yet).
- `voiced.py` (daemon, runs in **Dictation's venv**: faster-whisper + CUDA libs; the client finds
  it in Dictation's folder (`nfua_common.apps.folder("nfua-dictate")`), next to Dictation's
  command, or `$NFUA_VOICE_PYTHON`): records with
  `parec` (16 kHz mono), Silero VAD ends listening, faster-whisper `large-v3-turbo` (float16,
  beam 5, English, primed with the app names) transcribes, then `parse.py` + `actions.py`.
  The model loads in the background while you speak (~1.2 s) and is warmed up once; warm
  transcription is ~0.1 s. The daemon ends right after each command and gives back its ~2.3 GB
  of VRAM; the next press starts it again, and the model is ready ~1.4 s after the key, before
  listening ends (~1.9 s even for "Louder."), so this costs no time.
- `catalog.py`: desktop files (user's first, then system, flatpak), Steam app manifests, built-in
  spoken aliases for the shell's own apps (by their new names; an app that has not moved yet is
  found by its old name) and common programs (chrome, paint, explorer, terminal, task
  manager...), and your aliases (games, your own launchers, folders).
- `parse.py`: sentence -> plan (rules, no AI guessing). `actions.py`: plan -> actions. Programs
  start in their own `systemd-run --user --scope` (they outlive the daemon).
- `panel.py`: this app's own window (class `nfua-voice-panel`): "What you can say" (from
  `parse.HELP`, every example is checked by the tests) and "Recent commands" (`history.py` reads
  the log) with "Run again". Opened by voice or by `python3 panel.py --tab commands|history`;
  brought to the front when it is open already; Esc closes it; dark / light follows the shell.
- A change of the speakers' volume asks the shell's indicator to show the new level
  (`nfua-osd volume show`, through `nfua_common.apps.command`).
- `osd.py`: the pill (PyQt6, never takes the focus; the shell's ui font role; its four marks are
  icon slots in `assets/slots.json`, drawn as text marks until a picture is assigned).

## Settings
`nfua-voice --status` (settings + the daemon's state), `--get KEY`, `--set KEY VALUE` (or
`K1=V1 K2=V2`); the file is `~/.config/nfua/voice/settings.json`, read at each daemon start (the
next key press). Keys: `model` (large-v3-turbo / large-v3 / medium / small / base), `device` (auto: the GPU when
it works, else the CPU int8 with `cpu_model`; cuda; cpu), `cpu_model` (small), `language`
(layout / auto / en / uk / ...), `idle_s` (0 = unload after each command, -1 = stay), `end_silence_s`,
`no_speech_s`, `max_s`, `confirm_s`, `beam_size`, `keys` (the shortcuts, default `<Super>c,Menu`: bound at once, see How it works). An environment variable `NFUA_VOICE_<KEY>`
still wins. The Settings app reads the same key table through these words; `nfua-voice --keys`
prints it in the shell's common form (`--keys --json`: kind, default, limits, choices, the two
`--do` actions; no settings file, no daemon, no display needed).

## Your own names
`~/.config/nfua/voice/aliases.conf` (an example is in `aliases.example.conf`; `install.py`, or the
first command, copies an older settings folder there once):
```
my game = Some Game                   # spoken name = desktop file id (without .desktop)
bank = url:https://bank.example/      # a site
work = folder:~/Documents/Work        # a folder
```
Or in this app's window ("what can I say" → **Your names**): the list with Remove, and Add with
**Say it** (one listen that only writes down what you said: `nfua-voice --listen-once --for name`)
and the app / site / folder it opens. On the command line: `nfua-voice --do add_alias
"work=folder:~/Work"`, `--do remove_alias work`, `--aliases`. `nfua-voice --apps` lists every app with its id. Changes apply at the next command. A site or
folder name here does not take the name away from an app ("open X" goes to the site / folder,
"switch to X" still finds the app); "open the work folder" also finds the folder alias `work`.

## Commands
```
nfua-voice                 listen (what the keys run); again = done
nfua-voice --say TEXT      run TEXT as if spoken (no microphone)
nfua-voice --plan TEXT     what TEXT would do (JSON), nothing runs
nfua-voice --apps          the catalog        nfua-voice --windows   open windows and their app
nfua-voice --status        daemon state       nfua-voice --log [N]   last heard commands
nfua-voice --quit          end the daemon now (frees the GPU)   --restart
nfua-voice --history [N]   recent commands (JSON)               --commands   the cheat sheet
nfua-voice --listen-once [--for clock]   listen once, run it, print the result, exit (the Clock's
                           microphone button; --for clock: "5 minutes" = a timer, "pause" = the timer)
```
Log: `~/.cache/nfua/voice/voice.log`.
Settings (environment of the unit): `NFUA_VOICE_MODEL` (large-v3-turbo), `NFUA_VOICE_BEAM_SIZE`
(5), `NFUA_VOICE_LANG` (`layout`: from the active keyboard layout; `auto`; or a code such as `en`), `NFUA_VOICE_IDLE_S` (seconds to stay after a command: 0 =
unload at once (default), -1 = stay resident), `NFUA_VOICE_END_SILENCE_S` (0.8),
`NFUA_VOICE_NO_SPEECH_S` (5), `NFUA_VOICE_MAX_S` (12), `NFUA_VOICE_CONFIRM_S` (8: how long an offer waits), `NFUA_VOICE_DEVICE` / `NFUA_VOICE_COMPUTE`
(cuda / float16), `NFUA_VOICE_PYTHON` (the venv), `NFUA_VOICE_FONT` (the pill's font family).

## One speech engine
When Dictation is running with its model loaded (it stays 2 min after dictating), a voice command
is transcribed by that model instead of loading a second one (setting `engine`: auto; `own` =
always ours): the recording goes to Dictation's socket through a private file in the runtime
folder, deleted at once. Measured on the test clips: large-v3-turbo (ours) 9/9, 104 ms median,
~2.3 GB GPU memory; large-v3 (Dictation's) 9/9, 145 ms median, ~3.7 GB. Both apps look for the
speech engine's venv in `~/.local/share/nfua/speech/venv` first (Dictation's `install.py
--speech-engine` makes it on a new PC), then in Dictation's folder.

## Install
`install.py` links `~/.local/bin/nfua-voice` to the client here and copies the old settings
folder once. No old command name is created any more (an old link already there is left alone,
one moved away shows as `retired` in `--status`). `install.py --status`, `install.py --undo` (puts back exactly what it changed).

## Claude sessions and tests
In a Claude session or a test harness every action is a dry run (shown, never done) and
`--toggle` refuses to use the real microphone. Tests: `tests/all.sh` (parser, executor, daemon
with the real model on recorded speech, install in a throwaway home, window commands on a hidden
xfwm4 screen, the pill).
The speech clips in `tests/fixtures` were made with piper TTS (en_US-lessac-medium).

## Undo
```
nfua-voice --quit; ./install.py --undo
```
(puts back every shortcut it bound; a Multi_key shortcut made by hand: `xfconf-query -c
xfce4-keyboard-shortcuts -p /commands/custom/Multi_key -r`, and remove the XKB option `compose:menu`
from your keyboard setup).
