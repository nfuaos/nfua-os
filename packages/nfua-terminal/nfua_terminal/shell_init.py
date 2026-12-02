"""Managed bash shell initialization for NFUA Terminal: OSC 133 prompt markers and readline defaults."""
import os
import stat
import tempfile

from nfua_terminal import APP

_FALLBACK_RUNTIME_DIR = None


def build_bash_init_script():
    """Return bash init script that preserves user rc files, adds OSC 133 + VTE termprops,
    and enables case-insensitive completion & Up/Down prefix history search."""
    return r'''# Managed interactive bash init for NFUA Terminal (nfua-terminal).
# Preserves system and user bashrc, adds OSC 133 prompt markers and smart readline defaults.

if [[ -r /etc/bash.bashrc ]]; then
    source /etc/bash.bashrc
fi
if [[ -r "${HOME}/.bashrc" ]]; then
    source "${HOME}/.bashrc"
fi

# Only configure interactive shells
if [[ $- != *i* ]]; then
    return 0 2>/dev/null || exit 0
fi

# Smart readline defaults: case-insensitive completion & Up/Down prefix history search
bind 'set completion-ignore-case on' 2>/dev/null || true
bind 'set completion-map-case on' 2>/dev/null || true
bind '"\e[A": history-search-backward' 2>/dev/null || true
bind '"\e[B": history-search-forward' 2>/dev/null || true

__nfua_urlencode_path() {
    local str="$1"
    if [[ -x /usr/libexec/vte-urlencode-cwd ]]; then
        /usr/libexec/vte-urlencode-cwd 2>/dev/null && return 0
    fi
    local i ch out=""
    local LC_ALL=C
    for (( i = 0; i < ${#str}; i++ )); do
        ch="${str:i:1}"
        case "$ch" in
            [a-zA-Z0-9.~_/-]) out+="$ch" ;;
            *) printf -v ch '%%%02X' "'$ch"; out+="$ch" ;;
        esac
    done
    printf '%s' "$out"
}

__nfua_prompt_command() {
    local __nfua_rc=$?
    if [[ -n "${__nfua_prompt_shown:-}" ]]; then
        printf '\033]133;D;%d\007\033]666;vte.shell.postexec=%d\033\\' "$__nfua_rc" "$__nfua_rc"
    fi
    __nfua_prompt_shown=1
    printf '\033]7;file://%s%s\033\\' "${HOSTNAME:-localhost}" "$(__nfua_urlencode_path "$PWD")"
    return $__nfua_rc
}

# Append __nfua_prompt_command without clobbering existing PROMPT_COMMAND hooks
if [[ "$(declare -p PROMPT_COMMAND 2>/dev/null)" == *"declare -a"* ]]; then
    __nfua_has_pc=0
    for __nfua_item in "${PROMPT_COMMAND[@]}"; do
        if [[ "$__nfua_item" == *__nfua_prompt_command* ]]; then
            __nfua_has_pc=1
            break
        fi
    done
    if [[ $__nfua_has_pc -eq 0 ]]; then
        PROMPT_COMMAND+=(__nfua_prompt_command)
    fi
    unset __nfua_has_pc __nfua_item
else
    if [[ "${PROMPT_COMMAND:-}" != *__nfua_prompt_command* ]]; then
        if [[ -n "${PROMPT_COMMAND:-}" ]]; then
            PROMPT_COMMAND="${PROMPT_COMMAND}"$'\n'"__nfua_prompt_command"
        else
            PROMPT_COMMAND="__nfua_prompt_command"
        fi
    fi
fi

# Wrap PS1 with OSC 133;A (prompt start) and OSC 133;B (command start) + VTE termprops
if [[ "${PS1:-}" != *vte.ext.nfua.cmdstart!* ]]; then
    if [[ "${PS1:-}" != *"]133;"* ]]; then
        PS1='\[\e]133;A\a\e]666;vte.shell.precmd!\e\\\]'"${PS1:-}"'\[\e]133;B\a\e]666;vte.ext.nfua.cmdstart!\e\\\]'
    else
        PS1='\[\e]666;vte.shell.precmd!\e\\\]'"${PS1:-}"'\[\e]666;vte.ext.nfua.cmdstart!\e\\\]'
    fi
fi

# Emit OSC 133;C (command executed) + VTE preexec before running any command
if [[ "${PS0:-}" != *vte.shell.preexec* ]]; then
    if [[ "${PS0:-}" != *"]133;C"* ]]; then
        PS0='\e]133;C\a\e]666;vte.shell.preexec!\e\\'"${PS0:-}"
    else
        PS0='\e]666;vte.shell.preexec!\e\\'"${PS0:-}"
    fi
fi

# Mark PS2 multi-line continuation so suggestions pause cleanly
if [[ "${PS2:-}" != *vte.ext.nfua.ps2!* ]]; then
    PS2='\[\e]666;vte.ext.nfua.ps2!\e\\\]'"${PS2:-> }"
fi
'''


def _is_safe_private_dir(path, uid):
    """True when PATH is an existing non-symlink directory owned by UID with no group/other perms."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return (
        stat.S_ISDIR(st.st_mode)
        and st.st_uid == uid
        and (st.st_mode & 0o077) == 0
    )


def _create_or_validate_dir(path, uid):
    """Ensure PATH exists as a safe private 0700 non-symlink directory owned by UID; return True if safe."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        try:
            os.makedirs(path, mode=0o700, exist_ok=True)
            # Re-check with lstat before tightening mode in case of race or umask
            st2 = os.lstat(path)
            if not stat.S_ISDIR(st2.st_mode) or st2.st_uid != uid:
                return False
            if (st2.st_mode & 0o077) != 0:
                os.chmod(path, 0o700)
        except OSError:
            return False
        return _is_safe_private_dir(path, uid)
    except OSError:
        return False
    return (
        stat.S_ISDIR(st.st_mode)
        and st.st_uid == uid
        and (st.st_mode & 0o077) == 0
    )


def _private_fallback_dir(uid):
    """Return a freshly created private mkdtemp directory verified owned by UID with 0700 perms."""
    global _FALLBACK_RUNTIME_DIR
    if _FALLBACK_RUNTIME_DIR and _is_safe_private_dir(_FALLBACK_RUNTIME_DIR, uid):
        return _FALLBACK_RUNTIME_DIR
    try:
        cand = tempfile.mkdtemp(prefix="%s-" % APP)
        os.chmod(cand, 0o700)
    except OSError:
        return None
    if _is_safe_private_dir(cand, uid):
        _FALLBACK_RUNTIME_DIR = cand
        return cand
    return None


def _read_safe_existing_file(path, uid):
    """Read PATH with O_NOFOLLOW only if it is a regular file owned by UID with mode 0600."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != uid or stat.S_IMODE(st.st_mode) != 0o600:
            return None
        with os.fdopen(fd, "r", encoding="utf-8") as f:
            fd = -1
            return f.read()
    except OSError:
        return None
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def _is_safe_regular_file(path, uid):
    """Verify PATH via O_NOFOLLOW + fstat is a regular file owned by UID with mode 0600."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return False
    try:
        st = os.fstat(fd)
        return stat.S_ISREG(st.st_mode) and st.st_uid == uid and stat.S_IMODE(st.st_mode) == 0o600
    except OSError:
        return False
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def runtime_dir():
    """Return private writable runtime directory for shell init files."""
    explicit = os.environ.get("NFUA_TERMINAL_RUNTIME_DIR")
    if explicit:
        return explicit
    uid = os.getuid()
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg and _is_safe_private_dir(xdg, uid) and os.access(xdg, os.W_OK):
        return os.path.join(xdg, APP)
    return os.path.join(tempfile.gettempdir(), "%s-%d" % (APP, uid))


def init_script_path(base_dir=None):
    """Return path to the managed bash init script."""
    d = base_dir or runtime_dir()
    return os.path.join(d, "nfua-bash-init.sh")


def _write_init_into_dir(parent, content, uid):
    """Write init script atomically inside already-validated private PARENT dir; return path or None."""
    target = os.path.join(parent, "nfua-bash-init.sh")
    try:
        st = os.lstat(target)
    except FileNotFoundError:
        st = None
    except OSError:
        return None

    if st is not None:
        # Never follow or overwrite a symlink, directory, or foreign-owned file
        if not stat.S_ISREG(st.st_mode) or st.st_uid != uid:
            return None
        existing = _read_safe_existing_file(target, uid)
        if existing == content:
            return target

    try:
        fd, tmp = tempfile.mkstemp(prefix=".nfua-bash-init-", dir=parent)
    except OSError:
        return None
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp, target)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return None

    if not _is_safe_regular_file(target, uid):
        return None
    return target


def ensure_bash_init_file(base_dir=None):
    """Atomically write the managed bash init script (mode 0600) into a validated private dir.
    Fails closed when an explicit BASE_DIR is unsafe; falls back to private mkdtemp when default dir is hijacked."""
    uid = os.getuid()
    content = build_bash_init_script()
    explicit = base_dir is not None or bool(os.environ.get("NFUA_TERMINAL_RUNTIME_DIR"))
    parent = base_dir if base_dir is not None else runtime_dir()

    if _create_or_validate_dir(parent, uid):
        written = _write_init_into_dir(parent, content, uid)
        if written:
            return written

    if explicit:
        return None

    fallback = _private_fallback_dir(uid)
    if not fallback:
        return None
    return _write_init_into_dir(fallback, content, uid)


def is_bash_shell(shell_path):
    """True when SHELL_PATH refers to bash."""
    return os.path.basename(shell_path or "") in ("bash", "bash5")


def build_shell_argv(shell_path, explicit_argv=None, base_dir=None):
    """Return argv to spawn: preserves EXPLICIT_ARGV verbatim; wraps interactive bash with managed rcfile."""
    if explicit_argv:
        return list(explicit_argv)
    if is_bash_shell(shell_path):
        rc = ensure_bash_init_file(base_dir=base_dir)
        if rc:
            return [shell_path, "--rcfile", rc, "-i"]
    return [shell_path]
