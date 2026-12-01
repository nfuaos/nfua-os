# Dictation (nfua-dictate)

System-wide local GPU Whisper voice typing for X11/Xfce.

## How it works
- **Super+H** (every keyboard has it) or `Scroll_Lock` runs `~/.local/bin/nfua-dictate` (toggle mode): the `keys` setting (default `<Super>h,Scroll_Lock`). `install.py` binds each one as an Xfce shortcut when it is FREE; a key that already runs Dictation under any of its names (this PC's Scroll Lock on the old command) is kept exactly as it is; a key that runs something else is left alone and reported as taken (`hotkeys.py`; `install.py --status` lists them). `nfua-dictate --set keys …` rebinds at once and puts back the keys taken off the list; Key Binder shows and rebinds them.
- First press locks onto whichever window is currently active, starts continuous audio capture (`parec`, 16 kHz mono s16le), temporarily grabs the flush keys (Numpad `0` (`KP_0`/`KP_Insert`), Numpad `Del` (`KP_Delete`/`KP_Decimal`) and **Super+Enter** for keyboards without a number pad), and shows a small dark status pill that never takes the focus (`osd.py`) at the top center (`Listening → <window title> (Num 0 / Del / Super+Enter: send · Super+H / Scroll Lock: stop)`, from the settings).
- Pressing a flush key (while recording) atomically swaps out all audio buffered so far to transcribe and paste into the locked window while audio capture continues seamlessly without dropping a millisecond.
- A second press of the start key flushes any final audio, ungrabs the flush keys, and ends the session. A further press while that final transcription still runs is refused ("busy") at once; requests are served in parallel.
- Pasting goes through the shell's clipboard history service (its D-Bus name from `nfua_common.dbus` first, the older name while the shell moves) + `Ctrl+V`; 400 ms later the clipboard's previous text is put back (images cannot be put back; the dictated text still shows in the clipboard history). Without the service the text is typed.
- Runs `faster-whisper` `large-v3` (`float16`, `beam_size=10`, `best_of=5`) on CUDA, in the language of the keyboard layout that is active when you press the start key (us → English, ua → Ukrainian); the pill shows it ("Listening → EN · Notepad"). `NFUA_DICTATE_LANG=auto` detects among your layouts on each piece; a code such as `en` fixes it.
- Live text: while you speak, the pill shows the words heard so far ("Listening → EN · Notepad “…search youtube for funny”"): about every 2 s a quick look (beam 1, the last ~12 s not yet sent) when no real transcription runs. The real text still comes at a flush key or the stop. Setting `live_text` (on; off saves GPU time while recording).
- Spoken editing (`edit.py`, English and Ukrainian): "new line" / "новий рядок", "new paragraph" / "новий абзац" anywhere in a piece; said alone: "delete that" / "scratch that" / "видали це" (BackSpace over the last piece), "undo" / "відміни" (Ctrl+Z), "comma", "period", "question mark", "exclamation mark", "colon" / "кома", "крапка", "знак питання" (the mark, no space before it). A piece that continues a sentence starts with a small letter ("I" and acronyms stay); after . ! ? or a line break the next piece starts with a capital.
- Nothing you said is lost by accident: the last recording's audio stays in memory (never on disk, at most its last 10 min) until the daemon unloads. A piece of 8 s or more that gives no text is reported in the pill with its loudness ("the microphone gave almost nothing (loudest -65 dB): is it muted?" or "nothing recognised in 166 s of audio"), and the daemon then keeps that audio 10 min. That hint (and any other error) stays up for its read time (2.5 s + 40 ms a letter, at most 9 s) even though the session ends right after it; a new press replaces it. `nfua-dictate --again` transcribes it once more, louder and without the speech filter (what a very quiet microphone loses), and pastes it into the active window; `nfua-dictate --paste-last` pastes the last text again. A lone "Thank you." that Whisper makes up from near-silence is never pasted.
- On-demand + auto-unload: starts on demand when the start key is pressed (binding the socket immediately while loading the GPU model in the background during your first ~1.6 s of speech), and exits automatically after 120 s of idle time to free all GPU VRAM.

## One speech engine
While its model is loaded, the daemon also transcribes short recordings for Voice Commands
(`transcribe {"audio": <file in $XDG_RUNTIME_DIR or /dev/shm, the caller's own>, "language", "initial_prompt",
"hotwords", "beam_size", "vad"}` on its socket), so the two apps never hold two models at once.
`install.py --speech-engine [--cpu] [--plan]` makes the shared venv `~/.local/share/nfua/speech/venv`
(faster-whisper, + the CUDA 12 libraries when NVIDIA's driver drives a card: an entry in
`/proc/driver/nvidia/gpus` or a 0x10de card bound to `nvidia`, `nfua_common.gpu.nvidia_present`; an
installed `nvidia-smi` or a stale `/dev/nvidiactl` alone does not count, audit H-19) and downloads the models of
the settings; it downloads ~2.6 GB of packages and 1.6-2.9 GB per model, so it is the user's own
action (refused from a Claude session; `--plan` shows the steps). Both apps use that venv first,
then this folder's `.venv`.

## Files
- `dictated.py` — on-demand GPU Whisper daemon (`$XDG_RUNTIME_DIR/nfua-dictate.sock`, user unit `nfua-dictate`).
- `nfua-dictate` — fast CLI client (`--toggle`, `--flush`, `--status`, `--get` / `--set` / `--keys`, `--stop`, `--quit`, `--restart`).
- `paste.py` — putting text into a window (clipboard history service + paste key, else typed; standard library only), used by the daemon and by `nfua-dictate --type TEXT` (Voice Commands' "type ...": no daemon, no model; refused from a Claude session on the real display).
- `wire.py` — finds the shared library (`nfua_common`) and this app's own names and places.
- `osd.py` — PyQt6 status pill (the shell's ui font role; its three marks are icon slots in `assets/slots.json`, drawn as text marks until a picture is assigned).
- `install.py` — links `~/.local/bin/nfua-dictate`; no old command name is created any more (an old link already there is left alone, one moved away shows as `retired` in `--status`). `--status`, `--undo` (puts back exactly what it changed).
- `~/.cache/nfua/dictate/dictate.log` — daemon log (timings, lengths, errors). It never keeps what you dictated or the target window's title (only "<N chars, M words>"), is readable by you only and moves to `dictate.log.1` past 1 MB. `log_text: true` in `~/.config/nfua/dictate/settings.json` (or `NFUA_DICTATE_LOG_TEXT=1`) keeps the text for debugging. `nfua-dictate --logs` shows the log files and how many lines hold dictated text (logs from before 2026-11-19 do); `nfua-dictate --forget-log` deletes them (your own action: a Claude session cannot run it in your real home).
- `.venv` (made by hand, not in git): `python3 -m venv .venv && .venv/bin/pip install faster-whisper numpy` plus the CUDA 12 runtime wheels (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`, `nvidia-cuda-nvrtc-cu12`); the daemon preloads them from the venv it runs in.

## Settings
`nfua-dictate --status` (settings + the daemon's state), `--get KEY`, `--set KEY VALUE` (or `K1=V1 K2=V2`), `--keys` (the settings table: key, values, default, meaning; `--keys --json` for editors; needs no display and no daemon, exit 0); the file is `~/.config/nfua/dictate/settings.json`. Keys: `model` (large-v3 / large-v3-turbo / medium / small / base), `language` (layout / auto / en / uk / ...), `idle_s` (120), `beam_size` (10), `best_of` (5), `clip_restore_ms` (400), `live_text` (true), `log_text` (false), `device` (auto: the GPU when it works, else the CPU with `cpu_model`, int8; cuda; cpu), `cpu_model` (small), `flush_keys` (X key names or combinations, default `KP_0,KP_Insert,KP_Delete,KP_Decimal,<Super>Return`: Numpad 0 and Numpad Del in both NumLock states, Super+Enter), `keys` (the start / stop shortcuts, default `<Super>h,Scroll_Lock`: bound at once by `--set`, see above). log_text, clip_restore_ms and flush_keys apply at once, the rest at the daemon's next start. The Settings app reads the same key table through these words. A key for `nfua-dictate --again` is the keyboard settings' (Key Binder).

## Configuration (env vars; each also wins over the settings file as `NFUA_DICTATE_<KEY>`)
- `NFUA_DICTATE_MODEL` (default `large-v3`)
- `NFUA_DICTATE_BEAM_SIZE` (default `10`)
- `NFUA_DICTATE_BEST_OF` (default `5`)
- `NFUA_DICTATE_LANG` (default `layout`: from the active keyboard layout; `auto`: detect among the layouts set up; or a code such as `en`)
- `NFUA_DICTATE_IDLE_S` (default `120`; `0` disables auto-unload)
- `NFUA_DICTATE_DEVICE` (default `cuda`)
- `NFUA_DICTATE_COMPUTE` (default `float16`)
- `NFUA_DICTATE_CLIP_RESTORE_MS` (default `400`; `0` leaves the dictated text on the clipboard)
- `NFUA_DICTATE_FONT` (the pill's font family; default: the shell's ui font role)
- `NFUA_DICTATE_PYTHON` (another Whisper venv's python)
- `NFUA_DICTATE_AUDIO_CMD` (tests only: a shell command printing 16 kHz s16le mono instead of `parec`)

Speed note (2026-11-17, 50 s of speech, a 12 GB desktop GPU): beam 10 = 0.91 s, beam 5 = 0.68 s, same text; `best_of` is used only when Whisper falls back to sampling.

## Tests
`tests/all.sh` (shared hidden harness, never the microphone or :0): `test_log.py` (no text in the log, the switch, rotation, `--logs` / `--forget-log` in a throwaway home), `test_paste.py` (fake gdbus / key sender: the clipboard service by its new name first, the clipboard put back), `test_install.py` (install, no old command created, exact undo in a fenced throwaway home), `test_daemon.py` (recorded speech, real large-v3: a press during the final transcription is refused, no new recording starts; a 12 s pause loses nothing; a muted microphone is reported and `--again` makes nothing up; very quiet speech is recovered by `--again`; `--paste-last`), `test_osd.py` (the pill offscreen on stand-in lines: `done` right after an error keeps the hint for its read time; window titles shown as plain text, never markup; a long error wraps inside the screen's width), `test_hint.py` (the empty-result hint is whole sentences: "is it muted? nfua-dictate --again tries once more."). Voice Commands (`nfua-voice`, its own project) runs in this project's `.venv` too: it finds this folder through `nfua_common.apps.folder("nfua-dictate")`. Tests find the venv the same way when the folder has none (a git worktree or commit snapshot), then next to the installed command; `NFUA_DICTATE_PYTHON` overrides.
