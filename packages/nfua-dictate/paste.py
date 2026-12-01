"""Putting text into a window: through the clipboard history service + the paste key, else typed
(standard library only: the daemon and the client `nfua-dictate --type` both use it).

    p = paste.Paster(log=print, osd=lambda cmd: None)
    wid, title = p.active_window()
    p.paste("some text ", wid)      # into that window (it is activated first, then the old one again)
    p.paste("some text ", None)     # into whatever window is active

The clipboard history service is found by its new D-Bus name first (wire.clipboard_services);
the clipboard's previous text is put back after the paste. The keys and window calls still go
through xdotool until the library's key sender is live (rule 9a, step 8).
"""
import ast
import subprocess
import time

import wire  # first: finds the library


class Paster:
    def __init__(self, log=lambda msg: None, osd=lambda cmd: None):
        self.log = log
        self.osd = osd
        self._clip: tuple[str, str, str] | None = None     # the clipboard service of the paste running

    def active_window(self) -> tuple[str | None, str]:
        try:
            res = subprocess.run(
                ["xdotool", "getactivewindow"],
                capture_output=True, text=True, timeout=1.0,
            )
            wid = res.stdout.strip()
            if res.returncode == 0 and wid.isdigit():
                name_res = subprocess.run(
                    ["xdotool", "getwindowname", wid],
                    capture_output=True, text=True, timeout=1.0,
                )
                return wid, (name_res.stdout.strip() if name_res.returncode == 0 else "")
        except Exception as exc:
            self.log(f"getactivewindow failed: {exc}")
        return None, ""

    def window_exists(self, wid: str) -> bool:
        try:
            res = subprocess.run(
                ["xdotool", "getwindowname", wid],
                capture_output=True, text=True, timeout=1.0,
            )
            return res.returncode == 0
        except Exception:
            return False

    def paste(self, text: str, target_wid: str | None) -> None:
        prev_wid: str | None = None
        switched = False

        if target_wid is not None:
            if not self.window_exists(target_wid):
                self.log(f"Target window {target_wid} was closed; skipping paste")
                self.osd("error Target window closed")
                return
            cur_wid, _ = self.active_window()
            if cur_wid and cur_wid != target_wid:
                prev_wid = cur_wid

        clipboard_ready = False
        previous_clip: str | None = None
        try:
            self._clip = self.clipboard_service()
            if self._clip is not None:
                previous_clip = self.clipboard_text()
                res = self.clipboard_call("SetText", text)
                clipboard_ready = res.returncode == 0
        except Exception as exc:
            self.log(f"D-Bus clipboard failed: {exc}")

        try:
            if prev_wid is not None and target_wid is not None:
                act = subprocess.run(
                    ["xdotool", "windowactivate", "--sync", target_wid],
                    capture_output=True, timeout=2.0,
                )
                switched = act.returncode == 0
                if switched:
                    time.sleep(0.05)

            if clipboard_ready:
                time.sleep(0.03)
                subprocess.run(
                    ["xdotool", "key", "--clearmodifiers", "ctrl+v"],
                    capture_output=True, timeout=2.0,
                )
                time.sleep(0.05)
            else:
                subprocess.run(
                    ["xdotool", "type", "--clearmodifiers", "--delay", "1", "--", text],
                    capture_output=True, timeout=10.0,
                )
        except Exception as exc:
            self.log(f"Paste/type failed: {exc}")
        finally:
            if switched and prev_wid is not None:
                try:
                    subprocess.run(
                        ["xdotool", "windowactivate", "--sync", prev_wid],
                        capture_output=True, timeout=2.0,
                    )
                except Exception as exc:
                    self.log(f"Restore active window failed: {exc}")
            if clipboard_ready:
                self.restore_clipboard(previous_clip, text)

    def press(self, key: str, target_wid: str | None, repeat: int = 1) -> None:
        """A key (or chord, e.g. "BackSpace", "ctrl+z") REPEAT times in the target window (activated
        first, the window that was active before gets the focus back)."""
        if repeat <= 0:
            return
        prev_wid, switched = None, False
        if target_wid is not None:
            if not self.window_exists(target_wid):
                self.log(f"Target window {target_wid} was closed; no keys sent")
                return
            cur_wid, _ = self.active_window()
            if cur_wid and cur_wid != target_wid:
                prev_wid = cur_wid
        try:
            if prev_wid is not None:
                switched = subprocess.run(["xdotool", "windowactivate", "--sync", target_wid],
                                          capture_output=True, timeout=2.0).returncode == 0
            subprocess.run(["xdotool", "key", "--clearmodifiers", "--repeat", str(int(repeat)), "--delay", "8", key],
                           capture_output=True, timeout=10.0)
        except Exception as exc:
            self.log(f"Keys failed: {exc}")
        finally:
            if switched and prev_wid is not None:
                try:
                    subprocess.run(["xdotool", "windowactivate", "--sync", prev_wid], capture_output=True, timeout=2.0)
                except Exception as exc:
                    self.log(f"Restore active window failed: {exc}")

    def clipboard_service(self) -> tuple[str, str, str] | None:
        """(bus name, object path, interface) of the clipboard history service that runs: its new
        name first, then the old one (wire.clipboard_services); None when none runs."""
        for svc in wire.clipboard_services():
            owned = subprocess.run(
                [
                    "gdbus", "call", "--session",
                    "--dest", "org.freedesktop.DBus",
                    "--object-path", "/org/freedesktop/DBus",
                    "--method", "org.freedesktop.DBus.NameHasOwner",
                    svc[0],
                ],
                capture_output=True, text=True, timeout=1.5,
            )
            if "true" in (owned.stdout or ""):
                return svc
        return None

    def clipboard_call(self, method: str, *args: str) -> subprocess.CompletedProcess:
        name, path, iface = self._clip
        return subprocess.run(
            ["gdbus", "call", "--session", "--dest", name, "--object-path", path,
             "--method", f"{iface}.{method}", *args],
            capture_output=True, text=True, timeout=1.5,
        )

    def clipboard_text(self) -> str | None:
        """The clipboard's text now (from the clipboard history service), None when unknown."""
        try:
            res = self.clipboard_call("GetText")
            if res.returncode != 0:
                return None
            value = ast.literal_eval(res.stdout.strip())      # gdbus prints ('text',)
            return value[0] if isinstance(value, tuple) and value and isinstance(value[0], str) else None
        except Exception as exc:
            self.log(f"Clipboard read failed: {exc}")
            return None

    def restore_clipboard(self, previous: str | None, pasted: str) -> None:
        """Put the clipboard back as it was before the paste. The wait gives the target app time
        to fetch the pasted text first (it asks for it after Ctrl+V arrives). Only text can be put
        back: an image on the clipboard (GetText = "") stays replaced by the dictated text."""
        import settings
        delay_ms = float(settings.value("clip_restore_ms"))
        if delay_ms <= 0 or not previous or previous == pasted:
            return
        time.sleep(delay_ms / 1000.0)
        try:
            self.clipboard_call("SetText", previous)
        except Exception as exc:
            self.log(f"Clipboard restore failed: {exc}")
