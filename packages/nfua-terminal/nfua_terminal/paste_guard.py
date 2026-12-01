"""Easy-mode paste analyzer: detects multi-line payloads and risky shell tokens."""
import re
from dataclasses import dataclass

LINE_SEPARATORS = ("\n", "\r", "\v", "\f", "\x85", "\u2028", "\u2029")
_LINE_SEP_STRIP = "".join(LINE_SEPARATORS)

RISKY_RULES = (
    ("Recursive/forced delete (`rm -rf`)", re.compile(r"(?:^|[;&|(\s])rm\s+(?:-[a-zA-Z]*[rf][a-zA-Z]*|--recursive|--force)\b")),
    ("Elevated privilege (`sudo`)", re.compile(r"(?:^|[;&|(\s])sudo(?:\s|$)")),
    ("Filesystem format (`mkfs`)", re.compile(r"(?:^|[;&|(\s])mkfs(?:\.[a-z0-9_+-]+)?\b")),
    ("Raw block copy (`dd`)", re.compile(r"(?:^|[;&|(\s])dd\s+")),
    ("Recursive permissions (`chmod -R` / `chown -R`)", re.compile(r"(?:^|[;&|(\s])(?:chmod|chown)\s+-[a-zA-Z]*R")),
    ("Remote pipe to shell (`curl/wget | sh`)", re.compile(r"\b(?:curl|wget)\b[^\n]*\|\s*(?:sudo\s+)?(?:sh|bash|zsh|dash|ksh|python3?)\b", re.I)),
    ("Direct device write (`> /dev/...`)", re.compile(r">\s*/dev/(?:sd|nvme|vd|hd|mmcblk|loop)[a-z0-9]*")),
    ("System power/halt command", re.compile(r"(?:^|[;&|(\s])(?:shutdown|poweroff|reboot|halt)\b")),
)


@dataclass(frozen=True)
class PasteCheck:
    needs_confirm: bool
    reasons: tuple
    line_count: int
    preview: str
    text: str


def has_line_separator(text):
    return any(ch in text for ch in LINE_SEPARATORS)


def inspect_paste(text, max_preview_chars=1200):
    """Analyze TEXT before pasting in Easy mode. Returns a PasteCheck."""
    if not text:
        return PasteCheck(False, (), 0, "", "")
    reasons = []
    has_newline = has_line_separator(text)
    lines = text.splitlines()
    line_count = max(1, len(lines))
    if has_newline:
        if len(lines) > 1:
            reasons.append("Contains %d lines (multi-line paste runs commands immediately)" % len(lines))
        else:
            reasons.append("Contains a line break (executes the command immediately upon paste)")
    for label, pattern in RISKY_RULES:
        if pattern.search(text):
            reasons.append("Risky command token: %s" % label)
    preview = text if len(text) <= max_preview_chars else (text[:max_preview_chars] + "\n... [truncated]")
    return PasteCheck(
        needs_confirm=bool(reasons),
        reasons=tuple(reasons),
        line_count=line_count,
        preview=preview,
        text=text,
    )


def strip_trailing_newlines(text):
    """Return TEXT with trailing CR/LF/Unicode line separators removed."""
    return (text or "").rstrip(_LINE_SEP_STRIP)
