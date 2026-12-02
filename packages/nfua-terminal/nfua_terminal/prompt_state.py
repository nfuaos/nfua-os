"""OSC 133 prompt state machine and alt-screen / password / foreground safety gate."""
import re
import termios

# Password / secret prompt line heuristics (defense in depth alongside termios ~ECHO & OSC 133)
PASSWORD_PROMPT_RE = re.compile(
    r"(?:"
    r"\[sudo\]\s*password"
    r"|\bpassword(?:\s+for\s+[^\n:]+)?\s*:"
    r"|\bpassphrase(?:\s+for\s+[^\n:]+)?\s*:"
    r"|\benter\s+(?:new\s+|current\s+|your\s+)?(?:password|passphrase|pin|passcode|secret|token|otp)\b"
    r"|\b(?:retype|confirm)\s+(?:new\s+)?(?:password|passphrase)\b"
    r"|\bverification\s+code\s*:"
    r"|\b(?:pin|passcode|otp)\s*:"
    r"|\bsecret\s*key\s*:"
    r"|\bunlock\s+(?:key|keyring|disk|volume)\b"
    r"|\bsudo\b[^\n]*:\s*$"
    r")",
    re.IGNORECASE,
)

# Readline incremental history search prompt (`Ctrl+R` / `Ctrl+S`)
REVERSE_SEARCH_RE = re.compile(
    r"^\s*\((?:failed\s+)?(?:reverse|fwd)-i-search\)`",
    re.IGNORECASE,
)

# OSC 133 sequence: ESC ] 133 ; <code> [; <param>] (BEL | ESC \)
_OSC133_RE = re.compile(r"\x1b\]133;([A-Za-z0-9_]+)(?:;([^\x07\x1b]*))?(?:\x07|\x1b\\)")

# Alt-screen buffer DEC private mode sequences: 1049, 1047, 47 (h = enter, l = leave)
_ALT_SCREEN_RE = re.compile(r"\x1b\[\?(?:1049|1047|47)([hl])")

# Combined scanner to preserve exact sequence order in a byte/text stream
_SEQ_RE = re.compile(
    r"(?P<osc>\x1b\]133;(?P<code>[A-Za-z0-9_]+)(?:;(?P<param>[^\x07\x1b]*))?(?:\x07|\x1b\\))"
    r"|(?P<alt>\x1b\[\?(?:1049|1047|47)(?P<alt_op>[hl]))"
)


def is_password_prompt_line(line_text):
    """Return True if LINE_TEXT matches password / passphrase / PIN prompt heuristics."""
    if not line_text:
        return False
    return bool(PASSWORD_PROMPT_RE.search(line_text))


def is_reverse_search_line(line_text):
    """Return True when readline incremental history search is active on LINE_TEXT."""
    if not line_text:
        return False
    return bool(REVERSE_SEARCH_RE.match(line_text))


def lflag_suppresses_suggestions(lflag):
    """Inspect a termios c_lflag bitmask and return `(suppressed, reason)`.

    Interactive bash/readline sits in non-canonical mode with ISIG enabled
    (`~ICANON, ~ECHO, ISIG`) while reading a command line.
    Password readers (`sudo`, `ssh`, `passwd`, `read -s`, `getpass`) use
    canonical no-echo mode (`ICANON` set and `ECHO` cleared).
    Fullscreen TUI / raw-mode apps clear `ISIG`.
    """
    is_canon = bool(lflag & termios.ICANON)
    is_echo = bool(lflag & termios.ECHO)
    is_isig = bool(lflag & termios.ISIG)
    if is_canon and not is_echo:
        return True, "pty_no_echo"
    if not is_isig:
        return True, "pty_raw_mode"
    return False, ""


def check_pty_fd(fd):
    """Inspect PTY file descriptor FD via termios.tcgetattr; return `(suppressed, reason)`."""
    if fd is None or fd < 0:
        return False, ""
    try:
        attrs = termios.tcgetattr(fd)
    except (termios.error, OSError, ValueError):
        return False, ""
    return lflag_suppresses_suggestions(attrs[3])


class PromptStateTracker:
    """Tracks OSC 133 prompt lifecycle, alt-screen state, and safety gates for suggestions."""

    def __init__(self):
        self.phase = "idle"
        self.in_prompt = False
        self.last_exit_code = None
        self.prompt_start_pos = None
        self.prompt_end_pos = None
        self.alt_screen = False
        self._buf = ""

    def reset(self):
        self.phase = "idle"
        self.in_prompt = False
        self.last_exit_code = None
        self.prompt_start_pos = None
        self.prompt_end_pos = None
        self.alt_screen = False
        self._buf = ""

    def set_alt_screen(self, active):
        self.alt_screen = bool(active)
        if self.alt_screen:
            self.in_prompt = False

    def on_osc133(self, code, param=None, cursor_pos=None):
        """Apply an OSC 133 transition (`A`, `B`, `C`, `D`, or `PS2`)."""
        c = str(code or "").strip().upper()
        if c == "A":
            self.phase = "prompt_start"
            self.in_prompt = False
            self.alt_screen = False
            if cursor_pos is not None:
                self.prompt_start_pos = (int(cursor_pos[0]), int(cursor_pos[1]))
        elif c == "B":
            self.phase = "prompt_input"
            self.in_prompt = not self.alt_screen
            if cursor_pos is not None:
                self.prompt_end_pos = (int(cursor_pos[0]), int(cursor_pos[1]))
        elif c == "C":
            self.phase = "command_running"
            self.in_prompt = False
        elif c == "D":
            self.phase = "command_done"
            self.in_prompt = False
            if param is not None and str(param).strip() != "":
                try:
                    self.last_exit_code = int(str(param).strip().split(";")[0])
                except (TypeError, ValueError):
                    pass
        elif c == "PS2":
            self.phase = "continuation"
            self.in_prompt = False

    def on_vte_termprop(self, name, value=None, cursor_pos=None):
        """Map VTE 0.84 termprop-changed notifications onto OSC 133 state transitions."""
        if name == "vte.shell.precmd":
            self.on_osc133("A", cursor_pos=cursor_pos)
            return True
        if name == "vte.ext.nfua.cmdstart":
            self.on_osc133("B", cursor_pos=cursor_pos)
            return True
        if name == "vte.ext.nfua.ps2":
            self.on_osc133("PS2", cursor_pos=cursor_pos)
            return True
        if name == "vte.ext.nfua.osc133":
            self.on_osc133(value, cursor_pos=cursor_pos)
            return True
        if name == "vte.shell.preexec":
            self.on_osc133("C", cursor_pos=cursor_pos)
            return True
        if name == "vte.shell.postexec":
            self.on_osc133("D", param=value, cursor_pos=cursor_pos)
            return True
        return False

    def feed_stream(self, chunk, cursor_pos=None):
        """Parse raw terminal output bytes/str for OSC 133 and alt-screen transitions."""
        if not chunk:
            return
        if isinstance(chunk, (bytes, bytearray)):
            text = chunk.decode("utf-8", errors="ignore")
        else:
            text = str(chunk)
        combined = self._buf + text
        last_end = 0
        for m in _SEQ_RE.finditer(combined):
            if m.group("osc") is not None:
                self.on_osc133(m.group("code"), param=m.group("param"), cursor_pos=cursor_pos)
            elif m.group("alt") is not None:
                self.set_alt_screen(m.group("alt_op") == "h")
            last_end = m.end()
        tail = combined[last_end:]
        # Keep only a possible incomplete trailing ESC sequence (bounded to 64 chars)
        esc_idx = tail.rfind("\x1b")
        if esc_idx >= 0 and len(tail) - esc_idx <= 64:
            self._buf = tail[esc_idx:]
        else:
            self._buf = ""

    def suppression_reason(
        self,
        *,
        enabled=True,
        has_foreground_child=False,
        pty_fd=None,
        pty_lflag=None,
        current_line="",
        scrolled_up=False,
        focused=True,
        alt_screen_override=False,
    ):
        """Return empty string when safe to show suggestions, else a short suppression reason."""
        if not enabled:
            return "disabled"
        if not focused:
            return "unfocused"
        if scrolled_up:
            return "scrolled_up"
        if self.alt_screen or alt_screen_override:
            return "alt_screen"
        if not self.in_prompt:
            return "not_in_prompt"
        if has_foreground_child:
            return "foreground_running"
        if pty_lflag is not None:
            sup, why = lflag_suppresses_suggestions(pty_lflag)
            if sup:
                return why
        elif pty_fd is not None:
            sup, why = check_pty_fd(pty_fd)
            if sup:
                return why
        if is_password_prompt_line(current_line):
            return "password_prompt"
        if is_reverse_search_line(current_line):
            return "reverse_search"
        return ""

    def can_suggest(self, **kwargs):
        """True only when every safety gate allows showing command suggestions."""
        return self.suppression_reason(**kwargs) == ""
