"""Installing font files from a window: plan, ask about duplicates (the "Font Already
Installed"), copy in a worker thread with the "Installing Font" box, then report. Used by the
folder's drop and by the Font Viewer's Install button."""

import os
import threading

from PyQt6.QtCore import QObject, pyqtSignal

import dialogs
import fontdb

RUNNING = []


class Job(QObject):
    done = pyqtSignal(object)            # the plans, with .result

    def __init__(self, parent_window, look, paths, faces=None):
        super().__init__(parent_window)
        self.win = parent_window
        self.look = look
        self.paths = paths
        self.faces = faces
        self.plans = []
        self.state = "new"               # new / cancelled / empty / running / finished
        self.done.connect(self._finish)  # first: the progress box closes before the window reports

    def start(self):
        """Returns False when nothing was started (cancelled, nothing to install)."""
        self.plans = plans = fontdb.plan_install(self.paths, self.faces)
        if not plans:
            self.state = "empty"
            dialogs.message(self.win, self.look, "Install Font", "No font files were found there.",
                            detail="Fonts are .ttf, .otf, .ttc, .woff2 or .woff files.")
            return False
        packages = fontdb.owners([f.file for pl in plans for f in pl.existing if not f.user])
        for_all = {}
        for pl in plans:
            if not pl.valid or pl.conflict in (None, "self"):
                continue
            if pl.conflict in for_all:
                pl.decision = for_all[pl.conflict]
                continue
            a, every = dialogs.ask_conflict(self.win, self.look, pl, packages)
            if a == "cancel":
                for x in plans:
                    x.decision = "skip"
                self.state = "cancelled"
                return False
            pl.decision = a
            if every:
                for_all[pl.conflict] = a
                other = "system" if pl.conflict == "user" else "user"
                yes = a in ("replace", "install")
                for_all[other] = ("install" if other == "system" else "replace") if yes else "skip"
        self.state = "running"
        RUNNING.append(self)
        self.progress = dialogs.Progress(self.win, self.look)
        self.progress.set("Installing %s" % (plans[0].name if len(plans) == 1 else "%d fonts" % len(plans)))
        self.progress.show()

        def work():
            try:
                fontdb.install(plans)
            except Exception as ex:          # reported in the window, never lost
                for pl in plans:
                    if pl.result is None:
                        pl.result, pl.error = "error", str(ex)
            self.done.emit(plans)
        self.worker = threading.Thread(target=work, name="install", daemon=True)
        self.worker.start()
        return True

    def _finish(self, plans):
        self.state = "finished"
        if self in RUNNING:
            RUNNING.remove(self)
        if getattr(self, "progress", None):
            self.progress.close()
            self.progress = None

    def report_errors(self):
        bad = [pl for pl in self.plans if pl.result in ("invalid", "error")]
        if bad:
            dialogs.message(self.win, self.look, "Install Font",
                            bad[0].error or "The font could not be installed.",
                            detail="\n".join(pl.error or pl.src for pl in bad[1:6]) or None)

    def installed(self):
        return [pl for pl in self.plans if pl.result in ("installed", "replaced")]

    def summary(self):
        return [(os.path.basename(pl.src), pl.result) for pl in self.plans]
