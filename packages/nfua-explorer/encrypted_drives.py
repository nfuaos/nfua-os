"""Show and unlock encrypted drives (BitLocker and LUKS) in This PC (R10).

- Read-only detection of BitLocker clear-key ("waiting for activation") volumes via
  `cryptsetup bitlkDump -- <dev>` (cached per device/UUID, when readable without root) or UDisks2 hints.
- 48-digit BitLocker recovery key normalization (accepts with or without hyphens).
- Unlock + mount via UDisks2 (`org.freedesktop.UDisks2.Encrypted.Unlock` +
  `org.freedesktop.UDisks2.Filesystem.Mount` + polkit, with Gio.Cancellable), with zero-disk
  `udisksctl` fallback (`--key-file /dev/stdin` + hibernation `-o ro` retry).
- Strictly honors `nfua_common.automation` (fail-closed, checking environ and process tree):
  automated/agent sessions stay read-only and never invoke real UDisks2/polkit unless a test
  mock backend is explicitly provided.
"""
import os
import re
import shutil
import subprocess
import threading
import time

import exwire  # noqa: F401
import look

from PyQt6.QtCore import QRect, QRectF, QSize, QThread, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIconEngine, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

ENCRYPTED_FS = frozenset({"bitlocker", "crypto_luks"})

GUIDE_CLEAR_KEY = (
    "Some laptops pre-encrypt the system drive in a 'BitLocker waiting for activation' "
    "(clear-key) state — if detected, you can unlock it directly without a key, or run "
    "manage-bde -off C: in an Admin Command Prompt in your other OS to remove pre-encryption permanently."
)
GUIDE_OPTION_A = (
    "Option A — Unlock right here (keeps encryption on): find your 48-digit BitLocker "
    "recovery key on your account recovery page or printed sheet, enter it above, choose "
    "Read-Only (safest if Fast Startup was on) or Read-Write, and click Unlock."
)
GUIDE_OPTION_B = (
    "Option B — Turn off encryption permanently: boot into your other OS → Settings → "
    "Privacy & security → Device encryption → Off (or run manage-bde -off C: in Admin Command Prompt)."
)
GUIDE_LUKS = (
    "LUKS partitions: enter your LUKS passphrase above to unlock via udisks2."
)

_CLEAR_KEY_RE = re.compile(r"protection\s+type\s*:\s*clear\s+key\b", re.IGNORECASE)
_HIBERNATE_RE = re.compile(r"hibernat|unclean|not cleanly|fast start", re.IGNORECASE)
_CLEAR_KEY_CACHE = {}
_CLEAR_KEY_LOCK = threading.Lock()
_DETACHED_WORKERS = set()


# --------------------------------------------------------------------------
# BitLocker key validation & clear-key probing (read-only, cached)
# --------------------------------------------------------------------------

def count_bitlocker_digits(raw):
    """Return (digit_count, has_invalid_chars) for a BitLocker recovery key input string."""
    s = (raw or "").strip()
    digits = 0
    invalid = False
    for ch in s:
        if "0" <= ch <= "9":
            digits += 1
        elif ch in ("-", " ", "\t", "\r", "\n", "\u2013", "\u2014"):
            continue
        else:
            invalid = True
    return digits, invalid


def normalize_bitlocker_key(raw):
    """Validate and format a 48-digit BitLocker recovery key (with or without hyphens).

    Returns (formatted_key, None) on success, or (None, error_message) on failure.
    """
    s = (raw or "").strip()
    cleaned = re.sub(r"[-\s\u2013\u2014]+", "", s)
    if not cleaned:
        return None, "Enter a 48-digit BitLocker recovery key (hyphens are optional)."
    if not cleaned.isascii() or not cleaned.isdigit():
        return None, "Recovery key must contain only digits (0-9) and optional hyphens."
    if len(cleaned) != 48:
        return None, "Recovery key must be 48 digits (currently %d digits)." % len(cleaned)
    formatted = "-".join(cleaned[i:i + 6] for i in range(0, 48, 6))
    return formatted, None


def parse_bitlk_dump(text):
    """Return True if `cryptsetup bitlkDump` output shows a Clear key protection slot."""
    if not text:
        return False
    return bool(_CLEAR_KEY_RE.search(text))


def _find_cryptsetup():
    env = os.environ.get("NFUA_CRYPTSETUP_BIN")
    if env is not None:
        return env if env and os.path.isfile(env) and os.access(env, os.X_OK) else None
    for cand in (shutil.which("cryptsetup"), "/usr/sbin/cryptsetup", "/sbin/cryptsetup"):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _find_udisksctl():
    env = os.environ.get("NFUA_UDISKSCTL_BIN")
    if env is not None:
        return env if env and os.path.isfile(env) and os.access(env, os.X_OK) else None
    return shutil.which("udisksctl") or "udisksctl"


def clear_probe_cache():
    """Drop cached clear-key probe results (for tests or forced re-probe)."""
    with _CLEAR_KEY_LOCK:
        _CLEAR_KEY_CACHE.clear()


def probe_bitlocker_clear_key(dev_path, uuid="", cryptsetup_bin=None, udisks_probe=None, use_cache=True):
    """Read-only probe (no root required) to detect a BitLocker clear-key ('waiting for activation') volume.

    Results are cached by (dev_path, uuid, cryptsetup_bin) so periodic drive refreshes do not
    re-spawn `cryptsetup bitlkDump` every 10 seconds. Returns True if clear-key is confirmed.
    """
    if not dev_path:
        return False
    cs = cryptsetup_bin if cryptsetup_bin is not None else _find_cryptsetup()
    cache_key = (dev_path, uuid or "", cs or "")
    if use_cache and udisks_probe is None:
        with _CLEAR_KEY_LOCK:
            if cache_key in _CLEAR_KEY_CACHE:
                return _CLEAR_KEY_CACHE[cache_key]

    found = False
    if callable(udisks_probe):
        try:
            if udisks_probe(dev_path):
                found = True
        except Exception:
            pass
    if not found and cs:
        try:
            r = subprocess.run(
                [cs, "bitlkDump", "--", dev_path],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5,
            )
            if r.returncode == 0 and parse_bitlk_dump(r.stdout):
                found = True
        except Exception:
            pass

    if use_cache and udisks_probe is None:
        with _CLEAR_KEY_LOCK:
            if len(_CLEAR_KEY_CACHE) > 256:
                _CLEAR_KEY_CACHE.clear()
            _CLEAR_KEY_CACHE[cache_key] = found
    return found


def subtitle_lines(drive, fmt_size_fn):
    """Return (line1, line2) subtitle strings for a locked encrypted drive tile in This PC."""
    enc_type = (drive.get("enc_type") or "").lower()
    enc_label = "BitLocker" if enc_type == "bitlocker" else "LUKS"
    total = drive.get("total")
    size_txt = fmt_size_fn(total) if total else ""
    line1 = ("%s · Encrypted (%s)" % (size_txt, enc_label)) if size_txt else ("Encrypted (%s)" % enc_label)
    if enc_type == "bitlocker" and drive.get("clear_key"):
        line2 = "Clear key · Double-click to unlock"
    else:
        line2 = "Locked · Double-click to unlock"
    return line1, line2


# --------------------------------------------------------------------------
# Automation gate (fail-closed) & UDisks2 unlock + mount backend
# --------------------------------------------------------------------------

def automation_blocked(environ=None):
    """True when running inside an AI/agent automation session (fail-closed).

    Checks both the process environment and (when `environ is None`) the process ancestor
    tree via `nfua_common.automation.agent_in_tree()`. Any failure to evaluate the guard
    fails closed (returns True).
    """
    try:
        from nfua_common import automation
        if environ is not None:
            return bool(automation.in_environ(environ))
        if automation.in_environ():
            return True
        return automation.agent_in_tree() is not None
    except Exception:
        return True


def _friendly_unlock_error(raw):
    msg = (raw or "").strip()
    low = msg.lower()
    if "notauthorizeddismissed" in low or "dismissed" in low or "cancelled" in low or "canceled" in low:
        return "Authentication was cancelled."
    if "notauthorized" in low:
        return "Administrator authentication is required to unlock this drive."
    if "no key available" in low or "passphrase" in low or "wrong" in low or "invalid" in low or "operation not permitted" in low:
        return "Could not unlock the drive. Check your recovery key or passphrase and try again.\n(%s)" % msg
    if "already unlocked" in low:
        return "This drive is already unlocked."
    return msg or "Could not unlock the encrypted drive."


def _udisks2_find_object_path(bus, dev_path, cancellable=None):
    """Find the UDisks2 block device D-Bus object path for DEV_PATH."""
    from gi.repository import Gio, GLib
    base = os.path.basename(dev_path)
    direct = "/org/freedesktop/UDisks2/block_devices/" + re.sub(
        r"[^A-Za-z0-9_]", lambda m: "_%02x" % ord(m.group(0)), base
    )
    try:
        res = bus.call_sync(
            "org.freedesktop.UDisks2", "/org/freedesktop/UDisks2",
            "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
            None, GLib.VariantType("(a{oa{sa{sv}}})"),
            Gio.DBusCallFlags.NONE, 10_000, cancellable,
        )
        objs = res.unpack()[0]
        target_b = os.fsencode(dev_path)
        real_b = os.fsencode(os.path.realpath(dev_path))
        for obj_path, ifaces in objs.items():
            blk = ifaces.get("org.freedesktop.UDisks2.Block")
            if not blk:
                continue
            for field in ("PreferredDevice", "Device"):
                raw = blk.get(field)
                if isinstance(raw, (bytes, bytearray)):
                    val = bytes(raw).rstrip(b"\x00")
                elif isinstance(raw, (list, tuple)):
                    val = bytes(raw).rstrip(b"\x00")
                else:
                    continue
                if val in (target_b, real_b):
                    return obj_path
        if direct in objs:
            return direct
    except Exception:
        pass
    return direct


def _udisks2_unlock_and_mount(dev_path, passphrase, read_only=False, cancellable=None):
    """Unlock DEV_PATH via org.freedesktop.UDisks2.Encrypted.Unlock and mount the cleartext volume."""
    from gi.repository import Gio, GLib

    if cancellable is not None and cancellable.is_cancelled():
        return False, None, "Authentication was cancelled."

    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, cancellable)
    obj_path = _udisks2_find_object_path(bus, dev_path, cancellable=cancellable)
    unlock_opts = {}
    if read_only:
        unlock_opts["read-only"] = GLib.Variant("b", True)

    try:
        res = bus.call_sync(
            "org.freedesktop.UDisks2", obj_path,
            "org.freedesktop.UDisks2.Encrypted", "Unlock",
            GLib.Variant("(sa{sv})", (passphrase, unlock_opts)),
            GLib.VariantType("(o)"),
            Gio.DBusCallFlags.NONE, 120_000, cancellable,
        )
        cleartext_obj = res.unpack()[0]
    except Exception as ex:
        return False, None, _friendly_unlock_error(str(ex))

    mount_opts = {"options": GLib.Variant("s", "ro")} if read_only else {}
    last_err = ""
    notice = None
    for _attempt in range(25):
        if cancellable is not None and cancellable.is_cancelled():
            return False, None, "Authentication was cancelled."
        try:
            mres = bus.call_sync(
                "org.freedesktop.UDisks2", cleartext_obj,
                "org.freedesktop.UDisks2.Filesystem", "Mount",
                GLib.Variant("(a{sv})", (mount_opts,)),
                GLib.VariantType("(s)"),
                Gio.DBusCallFlags.NONE, 60_000, cancellable,
            )
            mount_path = mres.unpack()[0]
            return True, mount_path, notice
        except Exception as ex:
            last_err = str(ex)
            low = last_err.lower()
            if cancellable is not None and cancellable.is_cancelled():
                return False, None, "Authentication was cancelled."
            if "no such interface" in low or "does not have interface" in low or "unknownobject" in low:
                time.sleep(0.15)
                continue
            if "already mounted" in low:
                try:
                    mp_res = bus.call_sync(
                        "org.freedesktop.UDisks2", cleartext_obj,
                        "org.freedesktop.DBus.Properties", "Get",
                        GLib.Variant("(ss)", ("org.freedesktop.UDisks2.Filesystem", "MountPoints")),
                        GLib.VariantType("(v)"),
                        Gio.DBusCallFlags.NONE, 10_000, cancellable,
                    )
                    mps = mp_res.unpack()[0]
                    if mps:
                        raw = mps[0]
                        mp = (
                            bytes(raw) if isinstance(raw, (list, tuple, bytes, bytearray)) else b""
                        ).rstrip(b"\x00").decode("utf-8", "surrogateescape")
                        if mp:
                            return True, mp, notice
                except Exception:
                    pass
            if not read_only and _HIBERNATE_RE.search(last_err):
                mount_opts = {"options": GLib.Variant("s", "ro")}
                read_only = True
                notice = "Mounted read-only because Fast Startup / hibernation was detected on this volume."
                continue
            return False, None, "Drive was unlocked, but mounting failed:\n%s" % last_err

    return False, None, "Drive was unlocked, but no mountable filesystem appeared.\n%s" % last_err


def _kill_proc(proc, grace=1.0):
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        return
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
            proc.wait(timeout=1.0)
        except Exception:
            pass


def _run_tracked(args, stdin_bytes=None, timeout=120, cancel_event=None, proc_hook=None):
    """Run subprocess with optional stdin bytes (zero disk) and cancellation tracking."""
    if cancel_event is not None and cancel_event.is_set():
        return -1, "", "Authentication was cancelled."
    proc = subprocess.Popen(
        args,
        stdin=subprocess.PIPE if stdin_bytes is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if callable(proc_hook):
        if not proc_hook(proc):
            _kill_proc(proc, 0.5)
            return -1, "", "Authentication was cancelled."
    try:
        out_b, err_b = proc.communicate(input=stdin_bytes, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_proc(proc, 0.5)
        return -1, "", "Timed out waiting for udisksctl."
    finally:
        if callable(proc_hook):
            proc_hook(None)
    return (
        proc.returncode,
        (out_b or b"").decode("utf-8", "replace"),
        (err_b or b"").decode("utf-8", "replace"),
    )


def _udisksctl_unlock_and_mount(
    dev_path, passphrase, read_only=False, cancel_event=None, proc_hook=None, udisksctl_bin=None
):
    """Zero-disk fallback unlock + mount via udisksctl (used when Gio D-Bus bindings are unavailable).

    Passes passphrase (including empty '' for clear-key BitLocker) strictly over stdin via
    `--key-file /dev/stdin` — zero secret bytes ever touch disk or argv. Matches UDisks2's
    hibernation read-only fallback (`-o ro`).
    """
    ctl = udisksctl_bin or _find_udisksctl()
    args = [ctl, "unlock", "-b", dev_path, "--key-file", "/dev/stdin"]
    if read_only:
        args.append("--read-only")

    secret_bytes = (passphrase or "").encode("utf-8")
    try:
        rc, out, err = _run_tracked(
            args, stdin_bytes=secret_bytes, timeout=120,
            cancel_event=cancel_event, proc_hook=proc_hook,
        )
    except Exception as ex:
        return False, None, str(ex)
    finally:
        secret_bytes = b""

    if cancel_event is not None and cancel_event.is_set():
        return False, None, "Authentication was cancelled."
    if rc != 0:
        return False, None, _friendly_unlock_error(err or out)

    m = re.search(r" as (/dev/\S+?)\.?\s*$", (out or "").strip())
    if not m:
        return False, None, "Drive unlocked, but cleartext device path was not reported."
    clear_dev = m.group(1)

    m_args = [ctl, "mount", "-b", clear_dev]
    if read_only:
        m_args += ["-o", "ro"]
    mrc, mout, merr = _run_tracked(
        m_args, stdin_bytes=None, timeout=60,
        cancel_event=cancel_event, proc_hook=proc_hook,
    )
    if cancel_event is not None and cancel_event.is_set():
        return False, None, "Authentication was cancelled."
    mm = re.search(r" at (.+?)\.?\s*$", (mout or "").strip())
    if mrc == 0 and mm:
        return True, mm.group(1), None

    combined_err = (merr or mout).strip()
    if not read_only and _HIBERNATE_RE.search(combined_err):
        ro_args = [ctl, "mount", "-b", clear_dev, "-o", "ro"]
        rrc, rout, rerr = _run_tracked(
            ro_args, stdin_bytes=None, timeout=60,
            cancel_event=cancel_event, proc_hook=proc_hook,
        )
        rm = re.search(r" at (.+?)\.?\s*$", (rout or "").strip())
        if rrc == 0 and rm:
            return (
                True,
                rm.group(1),
                "Mounted read-only because Fast Startup / hibernation was detected on this volume.",
            )
        combined_err = (rerr or rout).strip() or combined_err

    return False, None, combined_err or "Could not mount unlocked drive."


def unlock_and_mount(
    dev_path, enc_type, passphrase="", read_only=False, clear_key=False,
    backend=None, cancellable=None, cancel_event=None, proc_hook=None
):
    """Validate input, enforce fail-closed automation gate, unlock encrypted DEV_PATH, and mount it.

    `backend`: optional callable(dev_path, enc_type, passphrase, read_only, clear_key) -> (ok, mount_path, msg)
    for unit tests (stand-in only; never touches real UDisks2).

    Returns (ok: bool, mount_path: str | None, message_or_notice: str | None).
    """
    enc = (enc_type or "").lower()
    if not dev_path:
        return False, None, "No block device path for this drive."

    key_to_use = ""
    if enc == "bitlocker":
        if clear_key:
            key_to_use = ""
        else:
            formatted, err = normalize_bitlocker_key(passphrase)
            if err:
                return False, None, err
            key_to_use = formatted
    elif enc == "luks":
        if not passphrase:
            return False, None, "Enter the LUKS passphrase to unlock this drive."
        key_to_use = passphrase
    else:
        return False, None, "Unsupported encryption type: %r" % (enc_type,)

    if backend is None:
        if automation_blocked():
            return (
                False,
                None,
                "Unlocking encrypted drives is disabled in automated sessions. "
                "Run File Explorer from your own desktop session to unlock this drive.",
            )
        try:
            return _udisks2_unlock_and_mount(
                dev_path, key_to_use, read_only=bool(read_only), cancellable=cancellable
            )
        except ImportError:
            return _udisksctl_unlock_and_mount(
                dev_path, key_to_use, read_only=bool(read_only),
                cancel_event=cancel_event, proc_hook=proc_hook,
            )

    return backend(dev_path, enc, key_to_use, bool(read_only), bool(clear_key))


# --------------------------------------------------------------------------
# Crisp procedural padlock emblem over base drive icon (no third-party art)
# --------------------------------------------------------------------------

def draw_padlock_badge(painter, rect):
    """Paint a crisp padlock badge inside RECT (bottom-right emblem on a drive icon)."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    if w < 6 or h < 6:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    sh_w = max(w * 0.50, 3.0)
    sh_h = max(h * 0.44, 3.0)
    sh_x = x + (w - sh_w) / 2.0
    sh_y = y + h * 0.06
    stroke = max(w * 0.14, 1.4)

    sh_path = QPainterPath()
    sh_path.moveTo(sh_x, sh_y + sh_h)
    sh_path.lineTo(sh_x, sh_y + sh_w * 0.5)
    sh_path.arcTo(QRectF(sh_x, sh_y, sh_w, sh_w), 180.0, -180.0)
    sh_path.lineTo(sh_x + sh_w, sh_y + sh_h)

    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor("#384252"), stroke + 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    painter.drawPath(sh_path)
    painter.setPen(QPen(QColor("#dde3ec"), stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    painter.drawPath(sh_path)

    body_x = x + w * 0.10
    body_y = y + h * 0.44
    body_w = w * 0.80
    body_h = h * 0.52
    body_rc = QRectF(body_x, body_y, body_w, body_h)
    rad = max(w * 0.08, 1.0)

    painter.setPen(QPen(QColor("#7a5200"), max(1.0, w * 0.06)))
    painter.setBrush(QColor("#f0b429"))
    painter.drawRoundedRect(body_rc, rad, rad)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#ffd970"))
    painter.drawRect(QRectF(body_x + 1.0, body_y + 1.0, max(body_w - 2.0, 1.0), max(body_h * 0.22, 1.0)))

    if w >= 12:
        kh_r = max(w * 0.09, 1.2)
        cx = body_x + body_w / 2.0
        cy = body_y + body_h * 0.42
        painter.setBrush(QColor("#3b2600"))
        painter.drawEllipse(QRectF(cx - kh_r, cy - kh_r, kh_r * 2.0, kh_r * 2.0))
        painter.drawRect(QRectF(cx - kh_r * 0.48, cy, kh_r * 0.96, body_h * 0.34))

    painter.restore()


class LockedDriveEngine(QIconEngine):
    """Composites the base drive icon with a crisp padlock badge at any requested size/DPI."""

    def __init__(self, base_icon_fn, base_name):
        super().__init__()
        self._base_icon_fn = base_icon_fn
        self._base_name = base_name

    def _render(self, px):
        px = max(int(px), 1)
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        base = self._base_icon_fn(self._base_name)
        base.paint(p, QRect(0, 0, px, px))
        badge = max(int(round(px * 0.46)), 7)
        draw_padlock_badge(p, QRectF(px - badge, px - badge, badge, badge))
        p.end()
        return pm

    def pixmap(self, size, mode, state):
        return self._render(min(size.width(), size.height()))

    def scaledPixmap(self, size, mode, state, scale):
        pm = self._render(round(min(size.width(), size.height()) * scale))
        pm.setDevicePixelRatio(scale)
        return pm

    def actualSize(self, size, mode, state):
        s = min(size.width(), size.height())
        return QSize(s, s)

    def paint(self, painter, rect, mode, state):
        side = min(rect.width(), rect.height())
        if side <= 0:
            return
        target = QRect(rect.x() + (rect.width() - side) // 2, rect.y() + (rect.height() - side) // 2, side, side)
        base = self._base_icon_fn(self._base_name)
        base.paint(painter, target, Qt.AlignmentFlag.AlignCenter, mode, state)
        badge = max(side * 0.46, 7.0)
        draw_padlock_badge(painter, QRectF(target.right() + 1 - badge, target.bottom() + 1 - badge, badge, badge))

    def clone(self):
        return LockedDriveEngine(self._base_icon_fn, self._base_name)


# --------------------------------------------------------------------------
# Native Unlock Encrypted Drive Dialog
# --------------------------------------------------------------------------

class _UnlockWorker(QThread):
    done = pyqtSignal(bool, object, object)

    def __init__(self, dev_path, enc_type, passphrase, read_only, clear_key, backend=None, parent=None):
        super().__init__(parent)
        self.dev_path = dev_path
        self.enc_type = enc_type
        self.passphrase = passphrase
        self.read_only = read_only
        self.clear_key = clear_key
        self.backend = backend
        self._cancel_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._proc = None
        self._cancellable = None
        try:
            from gi.repository import Gio
            self._cancellable = Gio.Cancellable()
        except Exception:
            self._cancellable = None

    def _track_proc(self, proc):
        with self._proc_lock:
            if proc is not None and self._cancel_event.is_set():
                return False
            self._proc = proc
            return True

    def cancel(self):
        self._cancel_event.set()
        if self._cancellable is not None:
            try:
                self._cancellable.cancel()
            except Exception:
                pass
        with self._proc_lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
            threading.Thread(
                target=_kill_proc, args=(proc, 1.0), daemon=True, name="nfx-unlock-kill"
            ).start()

    def run(self):
        try:
            ok, mp, msg = unlock_and_mount(
                self.dev_path, self.enc_type,
                passphrase=self.passphrase,
                read_only=self.read_only,
                clear_key=self.clear_key,
                backend=self.backend,
                cancellable=self._cancellable,
                cancel_event=self._cancel_event,
                proc_hook=self._track_proc,
            )
            self.done.emit(bool(ok), mp, msg)
        finally:
            self.passphrase = ""


class UnlockDriveDialog(QDialog):
    """Clean native dialog to unlock a BitLocker or LUKS encrypted drive via UDisks2 + polkit."""

    def __init__(self, drive, parent=None, backend=None, fmt_size_fn=None, icon_fn=None):
        super().__init__(parent)
        self.drive = dict(drive or {})
        self.backend = backend
        self.enc_type = (self.drive.get("enc_type") or "luks").lower()
        self.is_bitlocker = self.enc_type == "bitlocker"
        self.clear_key_detected = bool(self.is_bitlocker and self.drive.get("clear_key"))
        self.mount_path = None
        self.notice = None
        self._worker = None

        self.setWindowTitle("Unlock Encrypted Drive")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(480)
        self.setMaximumWidth(600)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        # Header with padlock drive icon + details
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        if callable(icon_fn):
            ic_lbl = QLabel()
            ic_name = "drive_usb_locked" if self.drive.get("kind") == "usb" else "drive_locked"
            ic_lbl.setPixmap(icon_fn(ic_name).pixmap(36, 36))
            ic_lbl.setFixedSize(36, 36)
            hdr.addWidget(ic_lbl, 0, Qt.AlignmentFlag.AlignTop)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        name_lbl = QLabel(self.drive.get("name") or self.drive.get("label") or "Encrypted Drive")
        f = name_lbl.font()
        f.setBold(True)
        name_lbl.setFont(f)
        title_col.addWidget(name_lbl)

        enc_label = "BitLocker" if self.is_bitlocker else "LUKS"
        total = self.drive.get("total")
        sz = fmt_size_fn(total) if (callable(fmt_size_fn) and total) else ""
        parts = [p for p in (sz, "Encrypted (%s)" % enc_label, self.drive.get("dev") or "") if p]
        sub_lbl = QLabel(" · ".join(parts))
        sub_lbl.setWordWrap(True)
        look.styled(sub_lbl, "color:%(dim)s;")
        title_col.addWidget(sub_lbl)
        hdr.addLayout(title_col, 1)
        lay.addLayout(hdr)

        # Clear-key banner for BitLocker "waiting for activation"
        self.clear_key_banner = None
        if self.clear_key_detected:
            self.clear_key_banner = QFrame()
            bl = QVBoxLayout(self.clear_key_banner)
            bl.setContentsMargins(10, 8, 10, 8)
            bl.setSpacing(4)
            b_lbl = QLabel(
                "Clear-key state detected ('BitLocker waiting for activation') — no recovery key is "
                "needed. Click Unlock directly, or run manage-bde -off C: in an Admin Command Prompt "
                "in your other OS to strip hidden pre-encryption permanently."
            )
            b_lbl.setWordWrap(True)
            bl.addWidget(b_lbl)
            look.styled(
                self.clear_key_banner,
                "QFrame{background:%(notice_bg)s;border:1px solid %(notice_line)s;}"
                "QFrame QLabel{color:%(text)s;background:transparent;border:none;}",
            )
            lay.addWidget(self.clear_key_banner)

        # Input controls
        self.chk_clear_key = None
        self.key_edit = None
        self.digit_lbl = None
        self.pass_edit = None
        self.btn_show_pass = None

        if self.is_bitlocker:
            self.chk_clear_key = QCheckBox(
                "Unlock without a key (BitLocker clear-key / waiting for activation)"
            )
            self.chk_clear_key.setChecked(self.clear_key_detected)
            lay.addWidget(self.chk_clear_key)

            self.key_prompt = QLabel("48-digit BitLocker recovery key (with or without hyphens):")
            lay.addWidget(self.key_prompt)

            self.key_edit = QLineEdit()
            self.key_edit.setPlaceholderText("000000-000000-000000-000000-000000-000000-000000-000000")
            self.key_edit.setClearButtonEnabled(True)
            lay.addWidget(self.key_edit)

            self.digit_lbl = QLabel("0 / 48 digits")
            look.styled(self.digit_lbl, "color:%(note)s;")
            lay.addWidget(self.digit_lbl)

            self.key_edit.textChanged.connect(self._on_key_changed)
            self.chk_clear_key.toggled.connect(self._sync_bitlocker_inputs)
            self._sync_bitlocker_inputs()
        else:
            lay.addWidget(QLabel("LUKS passphrase:"))
            prow = QHBoxLayout()
            prow.setSpacing(6)
            self.pass_edit = QLineEdit()
            self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.pass_edit.setPlaceholderText("Enter passphrase")
            self.btn_show_pass = QPushButton("Show")
            self.btn_show_pass.setCheckable(True)
            self.btn_show_pass.setAutoDefault(False)
            self.btn_show_pass.toggled.connect(self._toggle_pass_visibility)
            prow.addWidget(self.pass_edit, 1)
            prow.addWidget(self.btn_show_pass)
            lay.addLayout(prow)

        # Access mode (BitLocker defaults Read-Only; LUKS defaults Read-Write)
        mode_box = QFrame()
        ml = QVBoxLayout(mode_box)
        ml.setContentsMargins(10, 8, 10, 8)
        ml.setSpacing(4)
        look.styled(mode_box, "QFrame{background:%(field)s;border:1px solid %(border)s;}")
        self.access_group = QButtonGroup(self)
        self.rb_ro = QRadioButton(
            "Read-Only (safest if Fast Startup was on)" if self.is_bitlocker else "Read-Only"
        )
        self.rb_rw = QRadioButton("Read-Write")
        self.access_group.addButton(self.rb_ro, 0)
        self.access_group.addButton(self.rb_rw, 1)
        if self.is_bitlocker:
            self.rb_ro.setChecked(True)
            ml.addWidget(self.rb_ro)
            ml.addWidget(self.rb_rw)
        else:
            self.rb_rw.setChecked(True)
            ml.addWidget(self.rb_rw)
            ml.addWidget(self.rb_ro)
        lay.addWidget(mode_box)

        # Built-in collapsible "How to unlock this drive" guide (100% brand-check clean)
        self.guide_btn = QPushButton("How to unlock this drive \u25b8")
        self.guide_btn.setCheckable(True)
        self.guide_btn.setAutoDefault(False)
        self.guide_btn.setFlat(True)
        self.guide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        look.styled(
            self.guide_btn,
            "QPushButton{color:%(link)s;text-align:left;border:none;background:transparent;padding:2px 0;}"
            "QPushButton:hover{text-decoration:underline;}",
        )
        self.guide_btn.toggled.connect(self._toggle_guide)
        lay.addWidget(self.guide_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.guide_scroll = QScrollArea()
        self.guide_scroll.setWidgetResizable(True)
        self.guide_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.guide_scroll.setMaximumHeight(170)
        self.guide_box = QWidget()
        gl = QVBoxLayout(self.guide_box)
        gl.setContentsMargins(10, 8, 10, 8)
        gl.setSpacing(6)
        guide_items = (
            (GUIDE_CLEAR_KEY, GUIDE_OPTION_A, GUIDE_OPTION_B, GUIDE_LUKS)
            if self.is_bitlocker
            else (GUIDE_LUKS, GUIDE_OPTION_A, GUIDE_CLEAR_KEY, GUIDE_OPTION_B)
        )
        self.guide_labels = []
        for para in guide_items:
            pl = QLabel(para)
            pl.setWordWrap(True)
            pl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            gl.addWidget(pl)
            self.guide_labels.append(pl)
        self.guide_scroll.setWidget(self.guide_box)
        look.styled(
            self.guide_scroll,
            "QScrollArea{background:%(field)s;border:1px solid %(border)s;}"
            "QScrollArea QLabel{color:%(dim)s;background:transparent;border:none;}",
        )
        self.guide_scroll.hide()
        lay.addWidget(self.guide_scroll)

        # Error / status label
        self.err_lbl = QLabel("")
        self.err_lbl.setWordWrap(True)
        look.styled(self.err_lbl, "color:%(warn_note)s;")
        self.err_lbl.hide()
        lay.addWidget(self.err_lbl)

        # Buttons
        bot = QHBoxLayout()
        bot.addStretch(1)
        self.btn_unlock = QPushButton("Unlock")
        self.btn_unlock.setDefault(True)
        self.btn_cancel = QPushButton("Cancel")
        bot.addWidget(self.btn_unlock)
        bot.addWidget(self.btn_cancel)
        lay.addLayout(bot)

        self.btn_unlock.clicked.connect(self.start_unlock)
        self.btn_cancel.clicked.connect(self.reject)

    def _toggle_pass_visibility(self, shown):
        if self.pass_edit is not None:
            self.pass_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
            )
            self.btn_show_pass.setText("Hide" if shown else "Show")

    def _toggle_guide(self, shown):
        self.guide_scroll.setVisible(bool(shown))
        self.guide_btn.setText(
            "How to unlock this drive \u25be" if shown else "How to unlock this drive \u25b8"
        )
        self.adjustSize()

    def _sync_bitlocker_inputs(self):
        if not self.is_bitlocker:
            return
        use_clear = bool(self.chk_clear_key and self.chk_clear_key.isChecked())
        self.key_prompt.setVisible(not use_clear)
        self.key_edit.setVisible(not use_clear)
        self.digit_lbl.setVisible(not use_clear)
        self.adjustSize()

    def _on_key_changed(self, text):
        n, bad = count_bitlocker_digits(text)
        if bad:
            self.digit_lbl.setText("%d / 48 digits (digits and hyphens only)" % n)
        elif n == 48:
            self.digit_lbl.setText("48 / 48 digits — ready")
        else:
            self.digit_lbl.setText("%d / 48 digits" % n)

    def is_read_only(self):
        return self.rb_ro.isChecked()

    def is_clear_key_selected(self):
        return bool(self.is_bitlocker and self.chk_clear_key and self.chk_clear_key.isChecked())

    def entered_passphrase(self):
        if self.is_bitlocker:
            return "" if self.is_clear_key_selected() else (self.key_edit.text() if self.key_edit else "")
        return self.pass_edit.text() if self.pass_edit else ""

    def _clear_secrets(self):
        if self.key_edit is not None:
            self.key_edit.clear()
        if self.pass_edit is not None:
            self.pass_edit.clear()

    def _set_busy(self, busy):
        self.btn_unlock.setEnabled(not busy)
        self.rb_ro.setEnabled(not busy)
        self.rb_rw.setEnabled(not busy)
        if self.chk_clear_key is not None:
            self.chk_clear_key.setEnabled(not busy)
        if self.key_edit is not None:
            self.key_edit.setEnabled(not busy)
        if self.pass_edit is not None:
            self.pass_edit.setEnabled(not busy)
        self.btn_unlock.setText("Unlocking..." if busy else "Unlock")

    def start_unlock(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self.err_lbl.hide()
        self.err_lbl.setText("")

        clear_key = self.is_clear_key_selected()
        raw_pass = self.entered_passphrase()

        if self.is_bitlocker and not clear_key:
            _fmt, err = normalize_bitlocker_key(raw_pass)
            if err:
                self.err_lbl.setText(err)
                self.err_lbl.show()
                return
        elif not self.is_bitlocker and not raw_pass:
            self.err_lbl.setText("Enter the LUKS passphrase to unlock this drive.")
            self.err_lbl.show()
            return

        self._set_busy(True)
        self._worker = _UnlockWorker(
            self.drive.get("dev"),
            self.enc_type,
            raw_pass,
            self.is_read_only(),
            clear_key,
            backend=self.backend,
            parent=self,
        )
        self._worker.done.connect(self._on_done)
        self._worker.start()

    def _on_done(self, ok, mount_path, msg):
        self._set_busy(False)
        if ok and mount_path:
            self._clear_secrets()
            self.mount_path = mount_path
            self.notice = msg
            self.accept()
            return
        self.err_lbl.setText(str(msg or "Could not unlock the drive."))
        self.err_lbl.show()

    def _stop_or_detach_worker(self):
        w = self._worker
        if w is None or not w.isRunning():
            return
        w.cancel()
        if w.wait(500):
            return
        # Worker still finishing (e.g. blocked polkit/D-Bus call): detach so Qt never aborts on close
        try:
            w.done.disconnect()
        except TypeError:
            pass
        w.setParent(None)
        _DETACHED_WORKERS.add(w)
        w.finished.connect(lambda worker=w: (_DETACHED_WORKERS.discard(worker), worker.deleteLater()))
        self._worker = None

    def reject(self):
        self._clear_secrets()
        self._stop_or_detach_worker()
        super().reject()

    def closeEvent(self, ev):
        self._clear_secrets()
        self._stop_or_detach_worker()
        super().closeEvent(ev)
