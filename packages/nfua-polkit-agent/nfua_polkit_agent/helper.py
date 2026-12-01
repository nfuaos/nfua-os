"""Polkit helper backend: systemd socket `/run/polkit/agent-helper.socket` + fallback `/usr/lib/polkit-1/polkit-agent-helper-1`.

Zero custom setuid code, zero secret logging, explicit timeout/cleanup, and zero leftover helper processes.
"""
import os
import socket
import stat
from PyQt6.QtCore import QObject, QProcess, QSocketNotifier, QTimer, pyqtSignal

from nfua_common import paths

from . import harden_memory, is_test_mode, wipe_bytearray

DEFAULT_HELPER_PATHS = (
    "/usr/lib/polkit-1/polkit-agent-helper-1",
    "/usr/libexec/polkit-agent-helper-1",
    "/usr/lib/policykit-1/polkit-agent-helper-1",
)
DEFAULT_HELPER_SOCKET = "/run/polkit/agent-helper.socket"
DEFAULT_TIMEOUT_MS = 30000
_BAD_WIRE_CHARS = ("\n", "\r", "\x00")
_BAD_WIRE_BYTES = (10, 13, 0)


def _has_bad_wire_chars(val):
    if isinstance(val, (bytes, bytearray)):
        return any(b in val for b in _BAD_WIRE_BYTES)
    return any(ch in val for ch in _BAD_WIRE_CHARS)


def _to_secret_buffer(val):
    if val is None:
        return None
    if isinstance(val, bytearray):
        return val
    if isinstance(val, bytes):
        return bytearray(val)
    return bytearray(str(val).encode("utf-8"))


def find_helper_binary():
    """Return the path to the standard polkit-agent-helper-1 binary, or None."""
    if is_test_mode():
        override = paths.test_env("NFUA_POLKIT_HELPER_PATH").strip()
        if override:
            return override
    for path in DEFAULT_HELPER_PATHS:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def find_helper_socket():
    """Return the path to the polkit agent helper socket if available."""
    if is_test_mode():
        override_path = paths.test_env("NFUA_POLKIT_HELPER_PATH").strip()
        override_sock = paths.test_env("NFUA_POLKIT_HELPER_SOCKET").strip()
        if override_sock:
            return override_sock
        if override_path:
            return None
    try:
        st = os.stat(DEFAULT_HELPER_SOCKET)
        if stat.S_ISSOCK(st.st_mode):
            return DEFAULT_HELPER_SOCKET
    except OSError:
        pass
    return None


def _timeout_ms():
    if is_test_mode():
        raw = paths.test_env("NFUA_POLKIT_HELPER_TIMEOUT_MS").strip()
        if raw.isdigit() and int(raw) > 0:
            return int(raw)
    return DEFAULT_TIMEOUT_MS


class HelperSession(QObject):
    """Asynchronous session communicating with polkit-agent-helper-1 over socket or QProcess."""

    prompt_requested = pyqtSignal(bool, str)   # (echo_on, prompt_text)
    info_message = pyqtSignal(str)
    error_message = pyqtSignal(str)
    completed = pyqtSignal(bool, str)          # (success, error_text)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc = None
        self._sock = None
        self._notifier = None
        self._buf = b""
        self._pending_secret = None
        self._waiting_user = False
        self._finished = False
        self._saw_result = False
        self._succeeded = False
        self._last_error = ""
        self._cookie = ""
        self._username = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)

    def start(self, username, cookie, initial_secret=None):
        """Start authenticating USERNAME for COOKIE, optionally buffering INITIAL_SECRET for the first prompt."""
        harden_memory()
        self.cancel(emit=False)
        self._finished = False
        self._saw_result = False
        self._succeeded = False
        self._last_error = ""
        self._buf = b""
        self._waiting_user = False

        raw_user = "" if username is None else str(username)
        raw_cookie = "" if cookie is None else str(cookie)
        if _has_bad_wire_chars(raw_user) or _has_bad_wire_chars(raw_cookie):
            if isinstance(initial_secret, bytearray):
                wipe_bytearray(initial_secret)
            self._finish(False, "Invalid authentication token or user.")
            return
        secret_buf = _to_secret_buffer(initial_secret)
        if secret_buf is not None and _has_bad_wire_chars(secret_buf):
            wipe_bytearray(secret_buf)
            self._finish(False, "Invalid characters in authentication response.")
            return

        self._username = raw_user.strip()
        self._cookie = raw_cookie.strip()
        self._pending_secret = secret_buf

        if not self._username or not self._cookie:
            self._clear_pending_secret()
            self._finish(False, "Missing user identity or authorization token.")
            return

        sock_path = find_helper_socket()
        if sock_path and self._start_socket(sock_path):
            return

        helper_bin = find_helper_binary()
        if not helper_bin:
            self._clear_pending_secret()
            self._finish(False, "Polkit authentication helper binary is not installed.")
            return
        self._start_process(helper_bin)

    def _clear_pending_secret(self):
        if self._pending_secret is not None:
            wipe_bytearray(self._pending_secret)
            self._pending_secret = None

    def _start_socket(self, sock_path):
        sock = None
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(2.0)
            sock.connect(sock_path)
            sock.setblocking(False)
            payload = (self._username + "\n" + self._cookie + "\n").encode("utf-8")
            sock.sendall(payload)
        except OSError:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            return False

        self._sock = sock
        self._notifier = QSocketNotifier(sock.fileno(), QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._on_socket_readable)
        self._arm_timeout()
        return True

    def _start_process(self, helper_bin):
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        proc.readyReadStandardOutput.connect(self._on_proc_stdout)
        proc.readyReadStandardError.connect(self._on_proc_stderr)
        proc.finished.connect(self._on_proc_finished)
        proc.errorOccurred.connect(self._on_proc_error)
        self._proc = proc
        proc.start(helper_bin, [self._username])
        if not proc.waitForStarted(2000):
            self._finish(False, "Failed to launch polkit authentication helper.")
            return
        try:
            proc.write((self._cookie + "\n").encode("utf-8"))
        except Exception:
            self._finish(False, "Failed to write authorization cookie to helper.")
            return
        self._arm_timeout()

    def submit_response(self, response):
        """Send a user response line to the active helper without logging or storing secrets."""
        if self._finished:
            if isinstance(response, bytearray):
                wipe_bytearray(response)
            return
        buf = _to_secret_buffer("" if response is None else response)
        self._waiting_user = False
        try:
            if self._write_line(buf):
                self._arm_timeout()
        finally:
            wipe_bytearray(buf)

    def _write_line(self, text):
        raw_buf = _to_secret_buffer("" if text is None else text)
        if _has_bad_wire_chars(raw_buf):
            wipe_bytearray(raw_buf)
            self._finish(False, "Invalid characters in authentication response.")
            return False
        payload = bytearray(raw_buf)
        payload.append(10)
        wipe_bytearray(raw_buf)
        try:
            if self._sock is not None:
                try:
                    self._sock.setblocking(True)
                    self._sock.sendall(payload)
                    self._sock.setblocking(False)
                    return True
                except OSError:
                    self._finish(False, "Authentication helper connection closed unexpectedly.")
                    return False
            if self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning:
                self._proc.write(bytes(payload))
                return True
            return False
        finally:
            wipe_bytearray(payload)

    def _arm_timeout(self):
        self._timer.start(_timeout_ms())

    def _on_timeout(self):
        if self._finished or self._waiting_user:
            return
        self._cleanup_io()
        self._finish(False, "Authentication helper timed out.")

    def _on_socket_readable(self, *_args):
        if self._sock is None or self._finished:
            return
        try:
            chunk = self._sock.recv(4096)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""
        if not chunk:
            self._drain_buffer(flush=True)
            self._cleanup_io()
            if not self._finished:
                if self._succeeded:
                    self._finish(True, "")
                else:
                    self._finish(False, self._last_error or "Authentication failed.")
            return
        self._buf += chunk
        self._drain_buffer(flush=False)

    def _on_proc_stdout(self):
        if self._proc is None or self._finished:
            return
        self._buf += bytes(self._proc.readAllStandardOutput())
        self._drain_buffer(flush=False)

    def _on_proc_stderr(self):
        if self._proc is None or self._finished:
            return
        err = bytes(self._proc.readAllStandardError()).decode("utf-8", errors="replace").strip()
        if err and not self._last_error:
            # Never expose raw internal paths unless nothing clearer arrived
            for line in err.splitlines():
                line = line.strip()
                if line and "setuid" in line.lower():
                    self._last_error = "Authentication helper lacks elevated permissions."
                    break

    def _on_proc_error(self, _err):
        if self._finished:
            return
        if not self._saw_result:
            self._cleanup_io()
            self._finish(False, self._last_error or "Authentication helper could not be started.")

    def _on_proc_finished(self, exit_code, _exit_status):
        if self._proc is not None:
            self._buf += bytes(self._proc.readAllStandardOutput())
        self._drain_buffer(flush=True)
        self._cleanup_io()
        if not self._finished:
            ok = self._succeeded or (self._saw_result and exit_code == 0 and self._succeeded)
            if ok:
                self._finish(True, "")
            else:
                self._finish(False, self._last_error or "Authentication failed.")

    def _drain_buffer(self, flush=False):
        while b"\n" in self._buf:
            raw_line, self._buf = self._buf.split(b"\n", 1)
            self._handle_line(raw_line.decode("utf-8", errors="replace").rstrip("\r"))
        if flush and self._buf:
            tail = self._buf.decode("utf-8", errors="replace").rstrip("\r")
            self._buf = b""
            if tail:
                self._handle_line(tail)

    def _handle_line(self, line):
        if self._finished or not line:
            return
        if line == "SUCCESS":
            self._saw_result = True
            self._succeeded = True
            self._clear_pending_secret()
            self._timer.stop()
            self._cleanup_io()
            self._finish(True, "")
            return
        if line == "FAILURE":
            self._saw_result = True
            self._succeeded = False
            self._clear_pending_secret()
            self._timer.stop()
            self._cleanup_io()
            self._finish(False, self._last_error or "Incorrect password. Please try again.")
            return
        if line.startswith("PAM_PROMPT_ECHO_OFF"):
            prompt = line[len("PAM_PROMPT_ECHO_OFF"):].strip() or "Password:"
            if self._pending_secret is not None:
                secret = self._pending_secret
                self._pending_secret = None
                try:
                    self._write_line(secret)
                finally:
                    wipe_bytearray(secret)
                    del secret
                self._arm_timeout()
            else:
                self._waiting_user = True
                self._timer.stop()
                self.prompt_requested.emit(False, prompt)
            return
        if line.startswith("PAM_PROMPT_ECHO_ON"):
            prompt = line[len("PAM_PROMPT_ECHO_ON"):].strip() or "Input:"
            self._waiting_user = True
            self._timer.stop()
            self.prompt_requested.emit(True, prompt)
            return
        if line.startswith("PAM_ERROR_MSG"):
            msg = line[len("PAM_ERROR_MSG"):].strip()
            if msg:
                self._last_error = msg
                self.error_message.emit(msg)
            return
        if line.startswith("PAM_TEXT_INFO"):
            msg = line[len("PAM_TEXT_INFO"):].strip()
            if msg:
                self.info_message.emit(msg)
            return

    def _cleanup_io(self):
        self._timer.stop()
        if self._notifier is not None:
            try:
                self._notifier.setEnabled(False)
                self._notifier.deleteLater()
            except RuntimeError:
                pass
            self._notifier = None
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._proc is not None:
            proc = self._proc
            self._proc = None
            try:
                proc.readyReadStandardOutput.disconnect(self._on_proc_stdout)
            except (TypeError, RuntimeError):
                pass
            try:
                proc.readyReadStandardError.disconnect(self._on_proc_stderr)
            except (TypeError, RuntimeError):
                pass
            try:
                proc.finished.disconnect(self._on_proc_finished)
            except (TypeError, RuntimeError):
                pass
            try:
                proc.errorOccurred.disconnect(self._on_proc_error)
            except (TypeError, RuntimeError):
                pass
            if proc.state() != QProcess.ProcessState.NotRunning:
                proc.terminate()
                if not proc.waitForFinished(300):
                    proc.kill()
                    proc.waitForFinished(500)
            proc.deleteLater()

    def _finish(self, ok, error_text):
        if self._finished:
            return
        self._finished = True
        self._clear_pending_secret()
        self._cleanup_io()
        self.completed.emit(bool(ok), "" if ok else (error_text or "Authentication failed."))

    def cancel(self, emit=False):
        """Abort any active helper session and ensure zero leftover processes."""
        self._clear_pending_secret()
        self._waiting_user = False
        self._cleanup_io()
        if emit and not self._finished:
            self._finished = True
            self.completed.emit(False, "Authentication canceled.")
        else:
            self._finished = True
