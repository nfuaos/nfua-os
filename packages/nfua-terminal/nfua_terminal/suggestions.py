"""100% local IDE-style command suggestion, path completion, and typo hint engine."""
from dataclasses import dataclass
import os
import re

HISTORY_MAX_BYTES = 262144  # Bound reads so huge history files stay well under 5 ms
PATH_SCAN_MAX_ENTRIES = 500

_SENSITIVE_HISTORY_RE = re.compile(
    r"(?:PASSWORD|PASSWD|SECRET|API_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY)\s*=",
    re.IGNORECASE,
)

SHELL_BUILTINS = frozenset({
    "alias", "bg", "bind", "break", "builtin", "cd", "command", "complete",
    "continue", "declare", "dirs", "disown", "echo", "enable", "eval", "exec",
    "exit", "export", "false", "fc", "fg", "hash", "help", "history", "jobs",
    "kill", "local", "logout", "popd", "printf", "pushd", "pwd", "read",
    "readonly", "return", "set", "shift", "shopt", "source", "suspend", "test",
    "time", "times", "trap", "true", "type", "typeset", "ulimit", "umask",
    "unalias", "unset", "wait",
})

# Plain-English 1-line descriptions for common commands
COMMAND_DESCRIPTIONS = {
    "apt": "Install, update, search, or remove system packages",
    "awk": "Scan and transform structured text columns",
    "bash": "Start an interactive Bash shell or run a script",
    "btop": "Interactive resource monitor for CPU, memory, and disks",
    "cal": "Display a calendar in the terminal",
    "cargo": "Build, test, and run Rust projects",
    "cat": "Print file contents to the terminal",
    "cd": "Change the current working folder",
    "chmod": "Change file or folder permissions",
    "chown": "Change file or folder owner and group",
    "clear": "Clear the terminal screen",
    "code": "Open files or folders in the code editor",
    "cp": "Copy files or folders (`cp -r` for folders)",
    "crontab": "View or edit scheduled user cron jobs",
    "curl": "Transfer data or download URLs from the command line",
    "cut": "Extract columns or fields from lines of text",
    "date": "Show or format the current date and time",
    "dd": "Copy raw blocks between files or devices (use carefully)",
    "df": "Show free and used disk space (`df -h` for readable sizes)",
    "diff": "Compare files line by line",
    "dig": "Query DNS records for a domain",
    "dmesg": "Print kernel ring buffer messages",
    "docker": "Manage containers, images, and Compose stacks",
    "du": "Estimate folder and file disk usage (`du -sh *`)",
    "echo": "Print text or environment variables",
    "edit": "Open a file in micro, NFUA Notepad, or the default editor",
    "env": "List environment variables or run with modified env",
    "exit": "Close the current shell session or tab",
    "export": "Set an environment variable for child processes",
    "fastfetch": "Display system hardware and OS summary",
    "fd": "Fast user-friendly file finder",
    "file": "Identify a file's format and MIME type",
    "find": "Search folders for files by name, size, or date",
    "free": "Show free and used RAM and swap (`free -h`)",
    "gcc": "Compile C source files",
    "git": "Version control for source code repositories",
    "grep": "Search for matching text inside files (`grep -rn`)",
    "gzip": "Compress or decompress `.gz` files",
    "head": "Show the first lines of a file",
    "history": "List recently run shell commands",
    "htop": "Interactive process viewer and resource monitor",
    "id": "Print current user ID, group ID, and group memberships",
    "ip": "Show or configure network interfaces and routes (`ip a`)",
    "journalctl": "Browse system and service logs",
    "kill": "Send a signal to terminate a process by PID",
    "killall": "Signal processes by name",
    "la": "List all files including hidden entries",
    "less": "Page through long text or logs interactively",
    "ll": "List files in long detailed format",
    "ln": "Create hard or symbolic links (`ln -s target link`)",
    "ls": "List files and folders (`ls -la` for hidden + details)",
    "lsblk": "List block storage devices and partitions",
    "lscpu": "Display CPU architecture and core information",
    "lspci": "List PCI hardware devices (GPU, NIC, NVMe)",
    "lsusb": "List connected USB devices",
    "make": "Build targets defined in a Makefile",
    "man": "Read the manual page for a command",
    "micro": "Modern terminal text editor with familiar shortcuts",
    "mkdir": "Create a new folder (`mkdir -p` for parent folders)",
    "mount": "Show or attach filesystems to mount points",
    "mv": "Move or rename files and folders",
    "nano": "Simple terminal text editor",
    "netstat": "Display network connections and listening sockets",
    "nfua-shell": "Check status, restart, or test NFUA OS shell apps",
    "nmcli": "Inspect or manage NetworkManager connections",
    "node": "Run JavaScript with Node.js",
    "npm": "Manage Node.js packages and scripts",
    "nslookup": "Look up DNS hostnames and IP addresses",
    "nvidia-smi": "Show GPU usage, temperature, memory, and driver info",
    "passwd": "Change a user account password",
    "pgrep": "Find process IDs matching a name or pattern",
    "ping": "Test network connectivity and latency to a host",
    "pip": "Install or manage Python packages",
    "printf": "Format and print text safely",
    "ps": "List running processes (`ps aux` for all processes)",
    "pwd": "Print the full path of the current folder",
    "python3": "Run Python 3 scripts or open the interactive REPL",
    "rg": "Fast recursive text search across folders",
    "rm": "Delete files (`rm -r` for folders; permanent)",
    "rmdir": "Remove an empty folder",
    "rsync": "Fast incremental file copy and folder sync",
    "rustc": "Compile Rust source files",
    "scp": "Copy files securely over SSH",
    "sed": "Filter and transform text streams",
    "sensors": "Read hardware temperature and fan sensors",
    "sort": "Sort lines of text alphabetically or numerically",
    "ss": "Inspect open sockets and listening network ports",
    "ssh": "Connect securely to a remote machine",
    "stat": "Show detailed file metadata and timestamps",
    "su": "Switch to another user account",
    "sudo": "Run a command with administrator privileges",
    "systemctl": "Inspect or control systemd services and units",
    "tail": "Show the last lines of a file (`tail -f` to follow)",
    "tar": "Create or extract `.tar` / `.tar.gz` archives",
    "tee": "Write output to both the terminal and a file",
    "top": "Live view of running processes and CPU/RAM usage",
    "touch": "Create an empty file or update its timestamp",
    "traceroute": "Trace the network path to a destination host",
    "ufw": "Manage firewall status and rules",
    "umount": "Safely detach a mounted filesystem",
    "uname": "Print kernel and system architecture info (`uname -a`)",
    "uniq": "Filter adjacent duplicate lines",
    "unzip": "Extract files from a `.zip` archive",
    "uptime": "Show how long the system has been running and load averages",
    "vim": "Modal terminal text editor",
    "wc": "Count lines, words, and bytes (`wc -l`)",
    "wget": "Download files from HTTP, HTTPS, or FTP URLs",
    "whereis": "Locate binary, source, and manual files for a command",
    "which": "Show the full path of a command on PATH",
    "whoami": "Print the current logged-in username",
    "xargs": "Build and run commands from standard input",
    "xdg-open": "Open a file, folder, or URL with the default app",
    "zip": "Compress files into a `.zip` archive",
}

SUBCOMMAND_DESCRIPTIONS = {
    "git": {
        "status": "Show working tree status and changed files",
        "diff": "Show unstaged changes line by line",
        "log": "Show commit history (`git log --oneline -10`)",
        "add": "Stage file changes for the next commit",
        "commit": "Record staged changes to the repository",
        "branch": "List, create, or delete branches",
        "checkout": "Switch branches or restore working files",
        "switch": "Switch to another branch cleanly",
        "pull": "Fetch and merge changes from a remote",
        "push": "Upload local commits to a remote repository",
        "fetch": "Download remote refs without merging",
        "stash": "Temporarily shelve uncommitted changes",
        "merge": "Join another branch into the current branch",
        "rebase": "Reapply commits on top of another base",
        "clone": "Copy a remote repository into a new folder",
        "reset": "Unstage changes or move HEAD",
        "show": "Inspect a commit's metadata and diff",
    },
    "apt": {
        "update": "Refresh available package lists from repositories",
        "upgrade": "Install newer versions of installed packages",
        "install": "Install one or more packages",
        "remove": "Remove installed packages",
        "search": "Search package names and descriptions",
        "show": "Display detailed metadata for a package",
        "list": "List packages (`--installed` or `--upgradable`)",
        "autoremove": "Review and remove unused dependency packages",
    },
    "systemctl": {
        "status": "Show current state and recent logs of a unit",
        "start": "Start a stopped service unit",
        "stop": "Stop a running service unit",
        "restart": "Stop and start a service unit",
        "reload": "Ask a service to reload its configuration",
        "enable": "Start a service automatically at boot",
        "disable": "Stop a service from starting at boot",
        "list-units": "List active systemd units",
        "--user": "Target user session units instead of system units",
    },
    "nfua-shell": {
        "--status": "Show running status of NFUA OS shell components",
        "--restart": "Restart a resident NFUA OS shell component",
        "--test": "Run the official test suite for a component",
        "--doctor": "Check shell environment and configuration health",
        "--brand-check": "Audit files for clean naming compliance",
        "--help": "Show NFUA shell command help",
    },
    "ip": {
        "a": "Show network interfaces and IP addresses",
        "addr": "Show or edit interface IP addresses",
        "r": "Show the kernel routing table",
        "route": "Show or manage network routes",
        "link": "Inspect or toggle network interface links",
        "neigh": "Show ARP / neighbor table entries",
    },
    "docker": {
        "ps": "List running containers (`docker ps -a` for all)",
        "images": "List downloaded container images",
        "run": "Create and start a new container",
        "exec": "Run a command inside a running container",
        "logs": "View stdout/stderr output from a container",
        "stop": "Gracefully stop a running container",
        "compose": "Manage multi-container Compose projects",
    },
    "journalctl": {
        "-xe": "Jump to recent log entries with explanations",
        "-u": "Filter logs for a specific systemd unit",
        "-f": "Follow new log entries live",
        "--user": "View logs for user session services",
        "-b": "Show logs from the current boot only",
    },
    "cargo": {
        "build": "Compile the current Rust crate",
        "run": "Compile and run the crate binary",
        "test": "Run unit and integration tests",
        "check": "Type-check quickly without producing binaries",
        "clippy": "Run Rust lints for common issues",
        "fmt": "Format Rust source files",
    },
    "ufw": {
        "status": "Show firewall state and active rules",
        "allow": "Allow incoming traffic on a port or service",
        "deny": "Block incoming traffic on a port or service",
        "enable": "Enable the firewall",
        "disable": "Disable the firewall",
    },
}

# Classic / familiar command aliases -> Linux equivalent + clean generic description
FAMILIAR_ALIASES = {
    "cls": ("clear", "Clear the terminal screen"),
    "dir": ("ls -la", "List files and folders with details"),
    "ipconfig": ("ip a", "Show network interfaces and addresses"),
    "tasklist": ("ps aux", "List running processes"),
    "taskkill": ("kill", "Terminate a process by PID"),
    "tracert": ("traceroute", "Trace network route to a host"),
    "findstr": ("grep -rn", "Search text inside files"),
    "copy": ("cp", "Copy files or folders"),
    "move": ("mv", "Move or rename files and folders"),
    "del": ("rm", "Delete files (`rm -r` for folders)"),
    "md": ("mkdir -p", "Create a folder and parent folders"),
    "rd": ("rmdir", "Remove an empty folder"),
    "where": ("which", "Locate a command on PATH"),
    "ren": ("mv", "Rename a file or folder"),
}

# Common command typos -> corrected command
COMMON_TYPOS = {
    "sl": "ls",
    "lss": "ls",
    "gti": "git",
    "igt": "git",
    "gt": "git",
    "gerp": "grep",
    "grpe": "grep",
    "cta": "cat",
    "mkdri": "mkdir",
    "mdir": "mkdir",
    "cd..": "cd ..",
    "pyhton": "python3",
    "pyton": "python3",
    "pytohn": "python3",
    "suod": "sudo",
    "sduo": "sudo",
    "atp": "apt",
    "clera": "clear",
    "claer": "clear",
    "clar": "clear",
    "exti": "exit",
    "eixt": "exit",
    "systmectl": "systemctl",
    "systemclt": "systemctl",
    "chmdo": "chmod",
    "chwon": "chown",
    "tuch": "touch",
    "whcih": "which",
    "pwdd": "pwd",
    "hsitory": "history",
    "pign": "ping",
    "crul": "curl",
    "wegt": "wget",
    "edti": "edit",
    "nnao": "nano",
    "ivm": "vim",
    "dcoker": "docker",
    "cagro": "cargo",
    "lsbk": "lsblk",
    "htpo": "htop",
    "fnd": "find",
}

DIR_ONLY_COMMANDS = frozenset({"cd", "pushd", "rmdir"})
PATH_ARG_COMMANDS = frozenset({
    "cd", "ls", "ll", "la", "cat", "less", "head", "tail", "cp", "mv", "rm",
    "mkdir", "rmdir", "touch", "chmod", "chown", "edit", "micro", "nano",
    "vim", "code", "grep", "rg", "find", "fd", "tar", "zip", "unzip", "gzip",
    "file", "stat", "wc", "diff", "ln", "du", "python3", "bash", "source",
    "xdg-open", "scp", "rsync", "pushd",
})

_SHELL_ESCAPABLE_CHARS = set(" \t'\"\\$`!&*?;|<>()[]{}")


@dataclass(frozen=True)
class Suggestion:
    text: str
    display: str
    description: str
    source: str
    score: int = 0


@dataclass(frozen=True)
class CommandAnalysis:
    input_text: str
    first_token: str
    command_status: str  # "empty" | "valid" | "typo" | "unknown"
    status_hint: str
    did_you_mean: tuple  # () or (suggested_cmd, description)
    ghost_suffix: str
    suggestions: tuple


@dataclass(frozen=True)
class _SegmentParse:
    prefix: str
    segment: str
    tokens: tuple
    token_spans: tuple
    current_token: str
    token_start_in_input: int
    quote_char: str
    trailing_space: bool


def split_command_line(text):
    """Parse TEXT gracefully (even with unclosed quotes) and isolate the active command segment."""
    if not text:
        return _SegmentParse("", "", (), (), "", 0, "", False)

    # Find last unquoted command separator (&&, ||, ;, |)
    seg_start = 0
    quote = ""
    escaped = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if escaped:
            escaped = False
            i += 1
            continue
        if ch == "\\" and quote != "'":
            escaped = True
            i += 1
            continue
        if quote:
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if ch in (";", "|") or (ch == "&" and i + 1 < n and text[i + 1] == "&"):
            if ch in ("&", "|") and i + 1 < n and text[i + 1] == ch:
                i += 2
            else:
                i += 1
            while i < n and text[i] in (" ", "\t"):
                i += 1
            seg_start = i
            continue
        i += 1

    prefix = text[:seg_start]
    segment = text[seg_start:]

    # Tokenize segment while recording exact start/end spans of every token in TEXT
    tokens = []
    token_spans = []
    cur_chars = []
    cur_start = None
    quote = ""
    escaped = False
    j = 0
    m = len(segment)
    while j < m:
        ch = segment[j]
        if escaped:
            if cur_start is None:
                cur_start = j - 1
            cur_chars.append(ch)
            escaped = False
            j += 1
            continue
        if ch == "\\" and quote != "'":
            if cur_start is None:
                cur_start = j
            escaped = True
            j += 1
            continue
        if quote:
            if ch == quote:
                quote = ""
            else:
                cur_chars.append(ch)
            j += 1
            continue
        if ch in ("'", '"'):
            if cur_start is None:
                cur_start = j
            quote = ch
            j += 1
            continue
        if ch in (" ", "\t"):
            if cur_start is not None:
                tokens.append("".join(cur_chars))
                token_spans.append((seg_start + cur_start, seg_start + j))
                cur_chars = []
                cur_start = None
            j += 1
            continue
        if cur_start is None:
            cur_start = j
        cur_chars.append(ch)
        j += 1

    trailing_space = cur_start is None and (len(segment) > 0 and segment[-1] in (" ", "\t"))
    if trailing_space:
        return _SegmentParse(
            prefix=prefix,
            segment=segment,
            tokens=tuple(tokens),
            token_spans=tuple(token_spans),
            current_token="",
            token_start_in_input=len(text),
            quote_char="",
            trailing_space=True,
        )
    cur_tok = "".join(cur_chars)
    tok_start = seg_start + (cur_start if cur_start is not None else len(segment))
    return _SegmentParse(
        prefix=prefix,
        segment=segment,
        tokens=tuple(tokens),
        token_spans=tuple(token_spans),
        current_token=cur_tok,
        token_start_in_input=tok_start,
        quote_char=quote,
        trailing_space=False,
    )


def escape_shell_path(path_text, quote_char=""):
    """Format a completed filesystem path safely for bash input."""
    if quote_char == '"':
        escaped = path_text.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")
        return '"' + escaped
    if quote_char == "'":
        return "'" + path_text.replace("'", "'\"'\"'")
    if any(ch in _SHELL_ESCAPABLE_CHARS for ch in path_text):
        out = []
        for ch in path_text:
            if ch in _SHELL_ESCAPABLE_CHARS:
                out.append("\\" + ch)
            else:
                out.append(ch)
        return "".join(out)
    return path_text


def compute_line_edit_bytes(current_input, target_text):
    """Return minimal terminal bytes (DEL backspaces + UTF-8 suffix) to turn CURRENT_INPUT into TARGET_TEXT."""
    cur = current_input or ""
    tgt = target_text or ""
    if cur == tgt:
        return b""
    common = 0
    limit = min(len(cur), len(tgt))
    while common < limit and cur[common] == tgt[common]:
        common += 1
    deletes = len(cur) - common
    suffix = tgt[common:]
    return (b"\x7f" * deletes) + suffix.encode("utf-8")


def _edit_distance_le1(a, b):
    """True when strings A and B differ by 1 edit (insert, delete, substitute, or adjacent swap)."""
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if a == b:
        return True
    if la == lb:
        diffs = [i for i in range(la) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        if len(diffs) == 2:
            i, j = diffs
            return j == i + 1 and a[i] == b[j] and a[j] == b[i]
        return False
    short, long_s = (a, b) if la < lb else (b, a)
    i = j = 0
    skipped = False
    while i < len(short) and j < len(long_s):
        if short[i] == long_s[j]:
            i += 1
            j += 1
        elif not skipped:
            skipped = True
            j += 1
        else:
            return False
    return True


class HistoryCache:
    """Fast bounded reader for `~/.bash_history` with stat-based invalidation."""

    def __init__(self, history_path=None, max_bytes=HISTORY_MAX_BYTES):
        self._explicit_path = history_path
        self._max_bytes = max_bytes
        self._key = None
        self._entries = []  # Most recent first, deduplicated
        self._session_entries = []  # Recorded during active terminal session (most recent first)

    def _resolve_path(self):
        if self._explicit_path:
            return self._explicit_path
        return os.environ.get("HISTFILE") or os.path.expanduser("~/.bash_history")

    def record(self, cmd):
        """Record a command entered during the active session for immediate recall."""
        if not cmd or cmd[:1].isspace():
            return
        line = cmd.strip()
        if not line or "\n" in line or "\r" in line or _SENSITIVE_HISTORY_RE.search(line):
            return
        if line in self._session_entries:
            self._session_entries.remove(line)
        self._session_entries.insert(0, line)
        if len(self._session_entries) > 200:
            del self._session_entries[200:]

    def entries(self):
        """Return deduplicated recent commands (most recent first)."""
        p = self._resolve_path()
        disk_entries = self._load_disk(p)
        if not self._session_entries:
            return disk_entries
        seen = set()
        merged = []
        for item in self._session_entries:
            if item not in seen:
                seen.add(item)
                merged.append(item)
        for item in disk_entries:
            if item not in seen:
                seen.add(item)
                merged.append(item)
        return merged

    def _load_disk(self, p):
        try:
            st = os.stat(p)
        except OSError:
            self._key = None
            self._entries = []
            return self._entries
        key = (p, st.st_mtime_ns, st.st_size)
        if key == self._key:
            return self._entries
        try:
            with open(p, "rb") as f:
                if st.st_size > self._max_bytes:
                    f.seek(st.st_size - self._max_bytes)
                    # Drop partial first line when seeking into the middle
                    f.readline()
                raw = f.read()
        except OSError:
            self._key = None
            self._entries = []
            return self._entries
        text = raw.decode("utf-8", errors="ignore")
        seen = set()
        out = []
        for raw_line in reversed(text.splitlines()):
            line = raw_line.strip()
            if not line or line.startswith("#") or any(ord(c) < 32 for c in line):
                continue
            if _SENSITIVE_HISTORY_RE.search(line):
                continue
            if line not in seen:
                seen.add(line)
                out.append(line)
        self._key = key
        self._entries = out
        return out


class PathCommandCache:
    """Lazy `$PATH` executable scanner with directory-mtime invalidation."""

    def __init__(self, path_env=None):
        self._explicit_path_env = path_env
        self._key = None
        self._commands = frozenset()
        self._sorted = ()

    def _get_path_env(self):
        if self._explicit_path_env is not None:
            return self._explicit_path_env
        return os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin"

    def _refresh(self):
        path_env = self._get_path_env()
        dirs = [d for d in path_env.split(os.pathsep) if d]
        sig = []
        for d in dirs:
            try:
                sig.append((d, os.stat(d).st_mtime_ns))
            except OSError:
                sig.append((d, -1))
        key = (path_env, tuple(sig))
        if key == self._key:
            return
        found = set()
        for d, mtime in sig:
            if mtime < 0:
                continue
            try:
                with os.scandir(d) as it:
                    for entry in it:
                        name = entry.name
                        if name in found or name.startswith("."):
                            continue
                        try:
                            if not entry.is_dir(follow_symlinks=True) and os.access(entry.path, os.X_OK):
                                found.add(name)
                        except OSError:
                            continue
            except OSError:
                continue
        self._key = key
        self._commands = frozenset(found)
        self._sorted = tuple(sorted(found))

    def commands(self):
        self._refresh()
        return self._commands

    def sorted_commands(self):
        self._refresh()
        return self._sorted


def complete_paths(prefix_token, cwd, dirs_only=False, quote_char="", limit=12):
    """Return list of `(completed_raw_path, escaped_token, is_dir, description)` for local filesystem paths."""
    base_cwd = cwd if (cwd and os.path.isdir(cwd)) else os.path.expanduser("~")
    token = prefix_token or ""

    tilde_prefix = ""
    work = token
    if token == "~":
        return [("~/", "~/", True, "Home folder")]
    if token.startswith("~/"):
        tilde_prefix = "~/"
        work = token[2:]

    if "/" in work:
        dir_part, name_part = work.rsplit("/", 1)
        display_dir = (dir_part + "/") if dir_part else ("/" if work.startswith("/") else "")
        if tilde_prefix:
            search_dir = os.path.join(os.path.expanduser("~"), dir_part)
        elif work.startswith("/"):
            search_dir = "/" + dir_part.lstrip("/")
        else:
            search_dir = os.path.join(base_cwd, dir_part)
    else:
        name_part = work
        display_dir = ""
        search_dir = os.path.expanduser("~") if tilde_prefix else base_cwd

    if not os.path.isdir(search_dir):
        return []

    show_hidden = name_part.startswith(".")
    low_name = name_part.lower()
    exact_matches = []
    ci_matches = []
    scanned = 0
    try:
        with os.scandir(search_dir) as it:
            for entry in it:
                scanned += 1
                if scanned > PATH_SCAN_MAX_ENTRIES:
                    break
                ename = entry.name
                if not show_hidden and ename.startswith("."):
                    continue
                is_exact = ename.startswith(name_part)
                is_ci = (not is_exact) and ename.lower().startswith(low_name)
                if not is_exact and not is_ci:
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=True)
                except OSError:
                    is_dir = False
                if dirs_only and not is_dir:
                    continue
                raw_path = tilde_prefix + display_dir + ename + ("/" if is_dir else "")
                escaped = escape_shell_path(raw_path, quote_char=quote_char)
                desc = "Folder" if is_dir else "File"
                item = (raw_path, escaped, is_dir, desc)
                if is_exact:
                    exact_matches.append(item)
                else:
                    ci_matches.append(item)
    except OSError:
        return []

    exact_matches.sort(key=lambda x: (not x[2], x[0].lower()))
    ci_matches.sort(key=lambda x: (not x[2], x[0].lower()))
    return (exact_matches + ci_matches)[:limit]


class SuggestionEngine:
    """100% local suggestion, validation, and typo-hint engine."""

    def __init__(self, history_path=None, path_env=None, extra_aliases=None):
        self.history = HistoryCache(history_path=history_path)
        self.path_cache = PathCommandCache(path_env=path_env)
        self.extra_aliases = frozenset(extra_aliases or ())

    def record_session_command(self, cmd):
        self.history.record(cmd)

    def _known_commands(self):
        return self.path_cache.commands() | SHELL_BUILTINS | self.extra_aliases

    def _is_valid_command(self, token, cwd, path_cmds=None):
        if not token:
            return False
        pc = self.path_cache.commands() if path_cmds is None else path_cmds
        if token in SHELL_BUILTINS or token in self.extra_aliases or token in pc:
            return True
        if "/" in token:
            expanded = os.path.expanduser(token)
            if not os.path.isabs(expanded):
                base = cwd if (cwd and os.path.isdir(cwd)) else os.path.expanduser("~")
                expanded = os.path.join(base, expanded)
            return os.path.isfile(expanded) and os.access(expanded, os.X_OK)
        return False

    def _find_typo_or_alias(self, token, known, allow_fuzzy=True):
        """Return `(suggested_cmd, description, is_alias)` or None."""
        low = token.lower()
        if low in FAMILIAR_ALIASES:
            target, desc = FAMILIAR_ALIASES[low]
            return (target, desc, True)
        if low in COMMON_TYPOS:
            target = COMMON_TYPOS[low]
            base_cmd = target.split()[0]
            if base_cmd in known or base_cmd in COMMAND_DESCRIPTIONS:
                desc = COMMAND_DESCRIPTIONS.get(base_cmd, "Suggested command")
                return (target, desc, False)
        if allow_fuzzy and len(low) >= 3 and "/" not in token:
            for cand in sorted(COMMAND_DESCRIPTIONS.keys()):
                if cand != low and (cand in known) and _edit_distance_le1(low, cand):
                    return (cand, COMMAND_DESCRIPTIONS[cand], False)
        return None

    def _description_for_line(self, line):
        parts = line.split()
        if not parts:
            return ""
        cmd = parts[0]
        if cmd == "sudo" and len(parts) >= 2:
            sub_map = SUBCOMMAND_DESCRIPTIONS.get(parts[1])
            if sub_map and len(parts) >= 3 and parts[2] in sub_map:
                return sub_map[parts[2]]
            if parts[1] in COMMAND_DESCRIPTIONS:
                return "As admin: " + COMMAND_DESCRIPTIONS[parts[1]]
        sub_map = SUBCOMMAND_DESCRIPTIONS.get(cmd)
        if sub_map and len(parts) >= 2 and parts[1] in sub_map:
            return sub_map[parts[1]]
        if cmd in COMMAND_DESCRIPTIONS:
            return COMMAND_DESCRIPTIONS[cmd]
        if cmd in SHELL_BUILTINS:
            return "Shell built-in command"
        return "From command history"

    def analyze(self, input_text, cwd=None, max_items=6):
        """Analyze INPUT_TEXT and return a CommandAnalysis with ghost suffix, status, and ranked suggestions."""
        raw = input_text or ""
        if not raw.strip():
            return CommandAnalysis(
                input_text=raw,
                first_token="",
                command_status="empty",
                status_hint="",
                did_you_mean=(),
                ghost_suffix="",
                suggestions=(),
            )

        parsed = split_command_line(raw)
        # Skip leading environment assignments like FOO=1 cmd ... while tracking exact spans in `raw`
        eff_items = list(zip(parsed.tokens, parsed.token_spans))
        while eff_items and "=" in eff_items[0][0] and not eff_items[0][0].startswith("="):
            eff_items.pop(0)
        eff_tokens = [tok for tok, _span in eff_items]

        in_cmd_pos = (len(eff_tokens) == 0) and not parsed.trailing_space
        if in_cmd_pos:
            first_token = parsed.current_token
            first_span = (parsed.token_start_in_input, len(raw))
        elif eff_items:
            first_token, first_span = eff_items[0]
        else:
            first_token = ""
            first_span = (len(raw), len(raw))

        path_cmds = self.path_cache.commands()
        known = path_cmds | SHELL_BUILTINS | self.extra_aliases

        # ---- 1. Command validation & typo / familiar-alias detection
        cmd_valid = self._is_valid_command(first_token, cwd, path_cmds=path_cmds)
        has_prefix_matches = False
        if in_cmd_pos and first_token and not cmd_valid:
            low_ft = first_token.lower()
            has_prefix_matches = any(c.lower().startswith(low_ft) for c in known)

        typo_info = None
        if not cmd_valid:
            typo_info = self._find_typo_or_alias(
                first_token,
                known,
                allow_fuzzy=not (in_cmd_pos and has_prefix_matches),
            )
        elif first_token.lower() in FAMILIAR_ALIASES and first_token.lower() == "dir":
            # `dir` exists in GNU coreutils, still offer helpful `ls -la` alias tip
            typo_info = (FAMILIAR_ALIASES["dir"][0], FAMILIAR_ALIASES["dir"][1], True)

        did_you_mean = ()
        if cmd_valid and not (typo_info and first_token.lower() == "dir"):
            command_status = "valid"
            status_hint = COMMAND_DESCRIPTIONS.get(first_token, "Valid command")
        elif typo_info and (not cmd_valid or first_token.lower() == "dir"):
            sug_cmd, sug_desc, _is_alias = typo_info
            did_you_mean = (sug_cmd, sug_desc)
            if cmd_valid:
                command_status = "valid"
                status_hint = "Tip: try '%s' — %s" % (sug_cmd, sug_desc)
            else:
                command_status = "typo"
                status_hint = "Did you mean '%s'? — %s" % (sug_cmd, sug_desc)
        elif in_cmd_pos and has_prefix_matches:
            command_status = "valid"
            status_hint = "Matching commands"
        else:
            command_status = "unknown"
            status_hint = "Unknown command '%s'" % first_token

        # ---- 2. Gather candidate suggestions from local sources
        candidates = []
        seen_texts = set()

        def add_candidate(text, display, description, source, score):
            if not text or text == raw:
                return
            if text in seen_texts:
                return
            seen_texts.add(text)
            candidates.append(Suggestion(
                text=text,
                display=display,
                description=description,
                source=source,
                score=score,
            ))

        # 2a. Typo / familiar alias suggestion
        if did_you_mean:
            sug_cmd, sug_desc = did_you_mean
            fixed = raw[:first_span[0]] + sug_cmd + raw[first_span[1]:]
            add_candidate(fixed, sug_cmd, sug_desc, "typo", 1100 if not cmd_valid else 820)

        # 2b. History prefix matches (most recent first)
        raw_low = raw.lower()
        hist_exact = 0
        hist_ci = 0
        for idx, hline in enumerate(self.history.entries()):
            if hline == raw:
                continue
            if hline.startswith(raw):
                add_candidate(
                    hline,
                    hline,
                    self._description_for_line(hline),
                    "history",
                    1000 - min(idx, 180),
                )
                hist_exact += 1
                if hist_exact >= max_items:
                    break
            elif hist_ci < 3 and hline.lower().startswith(raw_low):
                add_candidate(
                    hline,
                    hline,
                    self._description_for_line(hline),
                    "history",
                    880 - min(idx, 180),
                )
                hist_ci += 1

        # 2c. Command-position completions ($PATH + builtins + curated + relative/abs paths)
        if in_cmd_pos:
            tok = parsed.current_token
            tok_low = tok.lower()
            if "/" in tok:
                for _raw_p, esc_p, is_dir, pdesc in complete_paths(
                    tok, cwd, dirs_only=False, quote_char=parsed.quote_char, limit=max_items
                ):
                    full = raw[:parsed.token_start_in_input] + esc_p
                    add_candidate(full, esc_p, pdesc, "path", 760 if is_dir else 740)
            else:
                # Curated commands first, then remaining PATH/builtins
                curated_matches = []
                other_matches = []
                for cmd in sorted(known):
                    if cmd == tok:
                        continue
                    if cmd.startswith(tok):
                        rank_bonus = 780 if cmd in COMMAND_DESCRIPTIONS else 640
                        if cmd in COMMAND_DESCRIPTIONS:
                            curated_matches.append((cmd, rank_bonus))
                        else:
                            other_matches.append((cmd, rank_bonus))
                    elif tok and cmd.lower().startswith(tok_low):
                        rank_bonus = 700 if cmd in COMMAND_DESCRIPTIONS else 560
                        if cmd in COMMAND_DESCRIPTIONS:
                            curated_matches.append((cmd, rank_bonus))
                        else:
                            other_matches.append((cmd, rank_bonus))
                before_cmd = raw[:parsed.token_start_in_input]
                for cmd, sc in curated_matches[:max_items * 2]:
                    full = before_cmd + cmd
                    desc = COMMAND_DESCRIPTIONS.get(cmd, "Shell built-in" if cmd in SHELL_BUILTINS else "Executable on PATH")
                    src = "builtin" if cmd in SHELL_BUILTINS and cmd not in path_cmds else "command"
                    add_candidate(full, cmd, desc, src, sc)
                for cmd, sc in other_matches[:max_items]:
                    full = before_cmd + cmd
                    desc = "Shell built-in command" if cmd in SHELL_BUILTINS else "Executable on PATH"
                    src = "builtin" if cmd in SHELL_BUILTINS and cmd not in path_cmds else "command"
                    add_candidate(full, cmd, desc, src, sc)

        # 2d. Argument-position completions (curated subcommands + local filesystem paths)
        else:
            cur_tok = parsed.current_token
            cur_low = cur_tok.lower()
            before_cur = raw[:parsed.token_start_in_input]

            # Subcommand completion for `cmd <sub>` and `sudo cmd <sub>`
            sub_owner = None
            if len(eff_tokens) == 1:
                sub_owner = eff_tokens[0]
            elif len(eff_tokens) == 2 and eff_tokens[0] == "sudo":
                sub_owner = eff_tokens[1]

            sub_added = 0
            if sub_owner and sub_owner in SUBCOMMAND_DESCRIPTIONS:
                sub_map = SUBCOMMAND_DESCRIPTIONS[sub_owner]
                for sub_name, sub_desc in sub_map.items():
                    if sub_name == cur_tok:
                        continue
                    if sub_name.startswith(cur_tok):
                        full = before_cur + sub_name
                        add_candidate(full, "%s %s" % (sub_owner, sub_name), sub_desc, "subcommand", 860)
                        sub_added += 1
                    elif cur_tok and sub_name.lower().startswith(cur_low):
                        full = before_cur + sub_name
                        add_candidate(full, "%s %s" % (sub_owner, sub_name), sub_desc, "subcommand", 790)
                        sub_added += 1

            # If `sudo <cmd>` in token 1, suggest curated commands after `sudo `
            if len(eff_tokens) == 1 and eff_tokens[0] == "sudo":
                for cmd in ("apt", "systemctl", "ufw", "mount", "umount", "journalctl", "dmesg", "lsblk", "ip", "edit"):
                    if cmd in known and (not cur_tok or cmd.startswith(cur_tok) or cmd.lower().startswith(cur_low)):
                        full = before_cur + cmd
                        sc = 840 if cmd.startswith(cur_tok) else 760
                        add_candidate(full, "sudo " + cmd, COMMAND_DESCRIPTIONS.get(cmd, ""), "command", sc)

            # Local filesystem path completion for arguments
            want_paths = (
                first_token in PATH_ARG_COMMANDS
                or "/" in cur_tok
                or cur_tok.startswith((".", "~"))
                or (sub_added == 0 and (cur_tok != "" or parsed.trailing_space))
            )
            if want_paths and not cur_tok.startswith("-"):
                dirs_only = first_token in DIR_ONLY_COMMANDS
                for raw_p, esc_p, is_dir, pdesc in complete_paths(
                    cur_tok, cwd, dirs_only=dirs_only, quote_char=parsed.quote_char, limit=max_items * 2
                ):
                    full = before_cur + esc_p
                    exact_bonus = 25 if raw_p.startswith(cur_tok) else 0
                    dir_bonus = 10 if is_dir else 0
                    add_candidate(full, esc_p, pdesc, "path", 750 + exact_bonus + dir_bonus)

        # Sort deterministically by score descending, then shorter/alphabetical
        candidates.sort(key=lambda s: (-s.score, len(s.text), s.text.lower()))
        top_items = tuple(candidates[:max_items])

        # ---- 3. Compute inline ghost suffix (only when a top suggestion cleanly extends `raw`)
        ghost_suffix = ""
        for item in top_items:
            if item.text.startswith(raw) and len(item.text) > len(raw):
                ghost_suffix = item.text[len(raw):]
                break

        return CommandAnalysis(
            input_text=raw,
            first_token=first_token,
            command_status=command_status,
            status_hint=status_hint,
            did_you_mean=did_you_mean,
            ghost_suffix=ghost_suffix,
            suggestions=top_items,
        )
