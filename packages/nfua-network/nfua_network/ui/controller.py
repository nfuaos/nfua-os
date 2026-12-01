"""The one place the windows get NetworkManager's state from and send changes through.

    ctl.snap                       the last snapshot (model.snapshot)
    ctl.changed                    signal: a new snapshot is there (NM signals, debounced; or refresh())
    ctl.run(fn, *args, done=cb)    a write in a worker thread; cb(result, error) on the GUI thread
    ctl.apply_change(parent, what, fn, *args, done=cb)
                                   run fn (returns an actions.Pending or None), then the keep-or-revert
                                   countdown when the change touched a connection in use
    ctl.gate                       None, or why this window may not change anything (shown greyed)
"""
import threading
import traceback

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from .. import actions, gate, model, nm


class Controller(QObject):
    changed = pyqtSignal()
    _finished = pyqtSignal(object, object, object)      # callback, result, error

    def __init__(self, client=None, parent=None):
        QObject.__init__(self, parent)
        self.client = client or nm.Client()
        self.snap = {"running": False, "devices": [], "profiles": [], "error": "not read yet", "wireless": {"enabled": False,
                     "hardware": False}, "wwan": {"enabled": False, "hardware": False}, "connectivity": 0,
                     "checkpoints": [], "primary": None, "state": 0, "version": ""}
        self.gate = gate.gate()
        self.busy = 0
        self.pending = []               # actions.Pending waiting for Keep / Revert
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self.refresh)
        self._finished.connect(self._on_finished)
        self._stop_watch = None
        self.keep_seconds = actions.KEEP_SECONDS
        self.reset_seconds = actions.RESET_SECONDS
        self.refresh()
        self._watch()

    def _watch(self):
        try:
            self._stop_watch = self.client.watch(lambda kind, path: self._debounce.start())
        except nm.NMError:
            self._stop_watch = None

    def soon(self):
        self._debounce.start()

    def refresh(self):
        was = self.snap.get("running")
        self.snap = model.snapshot(self.client)
        if self._stop_watch is None and self.snap["running"]:
            self._watch()
        if was is False and self.snap["running"] is False and self.snap.get("error") == "not read yet":
            pass
        self.changed.emit()

    def stop(self):
        if self._stop_watch:
            try:
                self._stop_watch()
            except Exception:
                pass
            self._stop_watch = None

    # ---- writes
    def run(self, fn, *args, done=None):
        self.busy += 1

        def work():
            try:
                r, err = fn(*args), None
            except nm.NMError as e:
                r, err = None, e
            except Exception as e:          # a bug must reach the window as an error, not end the thread silently
                traceback.print_exc()
                r, err = None, nm.NMError("Failed", "%s: %s" % (type(e).__name__, e))
            self._finished.emit(done, r, err)
        th = threading.Thread(target=work, name="nfua-network-write", daemon=True)
        th.start()
        return th

    def _on_finished(self, cb, result, error):
        self.busy -= 1
        self.soon()
        if cb:
            try:
                cb(result, error)
            except RuntimeError:
                pass

    def _live_parent(self, parent):
        if parent is None:
            return None
        from PyQt6 import sip
        if not sip.isdeleted(parent):
            return parent
        shell = getattr(self, "shell", None)
        main = getattr(shell, "main", None) if shell is not None else None
        if main is not None and not sip.isdeleted(main):
            return main
        return None

    def apply_change(self, parent, what, fn, *args, done=None):
        """fn(*args) -> Pending or None. A Pending that needs an answer opens the countdown dialog."""
        from . import dialogs

        def after(result, error):
            live = self._live_parent(parent)
            if error is not None:
                dialogs.error(live, what, error)
                if done:
                    done(False)
                return
            if isinstance(result, actions.Pending) and result.needs_answer():
                self.pending.append(result)
                dlg = dialogs.KeepDialog(live, result, self.reset_seconds if isinstance(result, actions.ResetPending)
                                         else self.keep_seconds)

                def answered(keep):
                    revert = actions.revert_for(result)

                    def fin(r, e):
                        if result in self.pending:
                            self.pending.remove(result)
                        live2 = self._live_parent(parent)
                        if e is not None:
                            dialogs.error(live2, "Keep or revert", e)
                        elif keep and r is False:
                            dialogs.info(live2, "Too late", "NetworkManager had already put the old settings back.")
                        if done:
                            done(bool(keep and r))
                    self.run(actions.keep if keep else revert, self.client, result, done=fin)
                dlg.answered.connect(answered)
                dlg.open()
                return
            if done:
                done(True)
        self.run(fn, *args, done=after)

    def revert_all_now(self):
        """At exit: every change still waiting for an answer goes back (synchronously)."""
        for p in list(self.pending):
            try:
                actions.revert_for(p)(self.client, p)
            except nm.NMError:
                pass
            self.pending.remove(p)

    # ---- lookups
    def device(self, key):
        return model.find_device(self.snap, key) if key else None

    def profile(self, key):
        return model.find_profile(self.snap, key) if key else None
