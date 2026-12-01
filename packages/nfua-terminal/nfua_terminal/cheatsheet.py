"""Classic-to-Linux command cheat sheet and Notepad-style editor / Explorer launchers."""
import os
import shlex
import shutil
from urllib.parse import urlparse

from nfua_common import apps, restart, scale

ALLOWED_URI_SCHEMES = frozenset({"http", "https", "ftp", "file"})

CLASSIC_TO_LINUX = (
    ("cls", "clear", "Clear the terminal screen"),
    ("dir", "ls -la", "List files and folders with details"),
    ("cd", "pwd / cd <dir>", "Print or change current folder"),
    ("copy <src> <dst>", "cp <src> <dst>", "Copy files (`cp -r` for folders)"),
    ("move <src> <dst>", "mv <src> <dst>", "Move or rename files and folders"),
    ("del <file>", "rm <file>", "Delete a file (`rm -r` for folders)"),
    ("mkdir <dir>", "mkdir -p <dir>", "Create a folder and parent folders"),
    ("type <file>", "cat <file>", "Print file contents (`less` to page)"),
    ("findstr <text> <file>", "grep -rn <text> <path>", "Search text inside files"),
    ("ipconfig", "ip a", "Show network interfaces and addresses"),
    ("tracert <host>", "traceroute <host>", "Trace network route to a host"),
    ("tasklist", "ps aux", "List running processes"),
    ("taskkill /pid <id>", "kill <pid>", "Terminate a process by PID"),
    ("where <cmd>", "which <cmd>", "Find a command on PATH"),
    ("echo %VAR%", "echo $VAR", "Print an environment variable"),
    ("set", "env", "List environment variables"),
)


def _safe_cli_path(path):
    """Normalize PATH so leading '-' can never be parsed as an option."""
    if not path:
        return path
    return os.path.abspath(path) if path.startswith("-") else path


def pick_editor(env=None):
    """Return `(kind, argv_prefix)` for Easy-mode file editing:
    - `("cli", ["micro"])` when `micro` is installed,
    - `("gui", [notepad_cmd])` when `nfua-notepad` is available,
    - `("cli", editor_argv)` for `$VISUAL` / `$EDITOR` / `nano` / `vi` / `sensible-editor`,
    - `(None, [])` when no editor binary is available."""
    e = os.environ if env is None else env
    path_val = e.get("PATH")
    micro_bin = shutil.which("micro", path=path_val)
    if micro_bin:
        return ("cli", [micro_bin])
    notepad = apps.command("nfua-notepad")
    if notepad:
        return ("gui", [notepad])
    for var in ("VISUAL", "EDITOR"):
        raw = (e.get(var) or "").strip()
        if not raw:
            continue
        try:
            parts = shlex.split(raw)
        except ValueError:
            continue
        if parts and shutil.which(parts[0], path=path_val):
            return ("cli", parts)
    for fallback in ("nano", "vi", "sensible-editor"):
        found = shutil.which(fallback, path=path_val)
        if found:
            return ("cli", [found])
    return (None, [])


def build_shell_edit_command(file_path, env=None):
    """Return `(kind, argv)` to open FILE_PATH safely in the chosen editor."""
    kind, prefix = pick_editor(env=env)
    if not kind:
        return (None, [])
    if kind == "gui":
        return ("gui", list(prefix) + [os.path.abspath(file_path)])
    return ("cli", list(prefix) + ["--", _safe_cli_path(file_path)])


def open_in_explorer(folder_path):
    """Open FOLDER_PATH in `nfua-explorer`, falling back to `xdg-open`."""
    if folder_path and os.path.isdir(folder_path):
        target = os.path.abspath(folder_path)
    else:
        target = os.path.expanduser("~")
    cmd = apps.run_args("nfua-explorer", target)
    if not cmd:
        gio = shutil.which("gio")
        cmd = [gio, "open", "--", target] if gio else ["xdg-open", target]
    restart.launch(cmd, env=scale.child_env())
    return cmd


def open_in_notepad(file_path=None):
    """Open FILE_PATH (or blank window) in `nfua-notepad`, falling back to `gio open`/`xdg-open`."""
    target = os.path.abspath(file_path) if file_path else None
    args = [target] if target else []
    cmd = apps.run_args("nfua-notepad", *args)
    if not cmd and target:
        gio = shutil.which("gio")
        cmd = [gio, "open", "--", target] if gio else ["xdg-open", target]
    if not cmd:
        return None
    restart.launch(cmd, env=scale.child_env())
    return cmd


def validate_uri(uri):
    """Validate URI against safe allowlist schemes or existing local paths.
    Returns normalized target string, or None when rejected."""
    if not isinstance(uri, str):
        return None
    s = uri.strip()
    if not s or any(ord(c) < 32 for c in s):
        return None
    parsed = urlparse(s)
    if parsed.scheme:
        if parsed.scheme.lower() not in ALLOWED_URI_SCHEMES:
            return None
        if parsed.scheme.lower() in ("http", "https", "ftp") and not parsed.netloc:
            return None
        return s
    if s.startswith("-") and not os.path.exists(s):
        return None
    expanded = os.path.expanduser(s)
    if not os.path.exists(expanded):
        return None
    return os.path.abspath(expanded)


def open_uri(uri):
    """Open a validated URL or existing local path safely with `gio open --` / `xdg-open`."""
    target = validate_uri(uri)
    if not target:
        return False
    gio = shutil.which("gio")
    cmd = [gio, "open", "--", target] if gio else ["xdg-open", target]
    restart.launch(cmd, env=scale.child_env())
    return cmd
