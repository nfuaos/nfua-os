# NFUA Terminal (`nfua-terminal`)

Native GTK3 + `libvte` (`Vte.Terminal`) terminal emulator for NFUA OS.

## Features

- **Easy / Notepad Mode (Default, 1-Click Toggle):**
  - **Smart `Ctrl+C` / `Ctrl+V`:** `Ctrl+C` copies when text is selected, otherwise sends `SIGINT`; `Ctrl+V` pastes with a **Safe Paste Confirmation Dialog** when the clipboard contains newlines or risky tokens (`rm -rf`, `sudo`, `mkfs`, `dd`, `chmod -R`, `curl ... | sh`, device writes, power commands).
  - **Right-click paste** option when no text is selected.
  - **Slim Unified Tab Strip:** Single compact row combining tab switching, `+` new tab, split controls, search, mode toggle, cheat sheet (`?`), and menu (`☰`) without wasting vertical space.
  - **File editing (`edit <file>`):** Opens `micro` if installed, else `nfua-notepad` / `$EDITOR` / `nano`, plus menu actions for **Edit File...**, **Open Current Folder in Explorer**, and **Open in Notepad**.
  - **Local Command Suggestions & Inline Ghost-Text Completion:** 100% local suggestions from `~/.bash_history`, `$PATH` executables, shell built-ins, filesystem paths, curated plain-English descriptions, and live typo / alias hints (`Right`/`→` accepts ghost text, `Tab`/click/`Down`+`Enter` picks, `Esc` hides). Active only at interactive prompts via OSC 133 and automatically suppressed in alternate-screen TUI apps, password prompts (`~ECHO`), or while a foreground command is running. Includes a 1-click **Suggestions: On / Off** menu toggle and smart Bash readline defaults (case-insensitive completion and Up/Down prefix history search).
  - **Optional Beginner Helper Bar & Cheat Sheet:** Off by default (toggleable from the menu); quick actions plus a classic-to-Linux command mapping popover (`cls` → `clear`, `dir` → `ls -la`, `ipconfig` → `ip a`, `copy` → `cp`, `move` → `mv`, `del` → `rm`, `findstr` → `grep -rn`).

- **Standard Linux Mode (1-Click Toggle):**
  - Toggle directly from the tab strip mode button or menu; persisted in `~/.config/nfua/terminal/settings.json`.
  - `Ctrl+C` sends `SIGINT`, `Ctrl+V` passes directly to the shell.
  - `Ctrl+Shift+C` / `Ctrl+Shift+V` copy and paste.
  - Tabs (`Ctrl+Shift+T` new tab, `Ctrl+W` close pane/tab, `Ctrl+Shift+W` close tab, middle-click tab to close).
  - Split panes (`Ctrl+Shift+O` horizontal split, `Ctrl+Shift+E` vertical split, `Ctrl+Tab` cycle panes).
  - Scrollback search bar (`Ctrl+F`, `Enter` next, `Shift+Enter` previous, `Esc` close).
  - Drag-and-drop shell-quoted file paths (`shlex.quote`).
  - Clickable URLs and file paths (`Ctrl+Click`).
  - CLI compatibility: `--cwd DIR` / `--working-directory DIR`, `-e CMD...` / `-- CMD...`.

- **NFUA Look & Integration:**
  - Live NFUA Dark/Light palette and accent colour (`nfua_common.theme`).
  - Hard-pixel or smooth monospace font via `nfua_common.fonts` (`mono` and `ui` roles).
  - Window geometry memory (`nfua_common.winstate`).
  - CLI hooks: `--status`, `--get KEY`, `--set KEY VALUE`, `--keys [--json]`, `--quit`, `--version`, `--help`.

## Installation

User install:

```bash
python3 install.py
python3 install.py --status
python3 install.py --undo
```

System package staging (contract K1/K2):

```bash
python3 install.py --system --destdir /tmp/stage
```

## Tests

```bash
prlimit --core=1:1 bash tests/all.sh
```
