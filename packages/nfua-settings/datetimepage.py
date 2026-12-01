"""Time & language > Date & time: the widget (the classic Date & time page). Back end: timedate.py.

Top: the current date and time (ticks only while shown), "Set time automatically" (NTP through
timedate1), "Set time zone automatically" (GeoClue; OFF by default, privacy note), the time zone
(greyed while the automatic one is on). Then the shell-wide clock format and first day of the week
(timedate.set_formats: the library's fmt setting) with a live sample, and the switch "Use local time for the
hardware clock (dual-boot fix)" (timedate1 SetLocalRTC, asked first; System Properties > Startup and Recovery
has the same switch). Every system change is asynchronous (polkit may ask) and only follows the user's click;
an automation session or a test off its own bus is refused (sysdbus.gate). When the time zone changes (here or
elsewhere) this process takes the new zone at once (time.tzset), so the clock on the page is never an hour off.
"""
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

import controls
import store
import timedate
import tlwidgets as tw
import wire  # noqa: F401  (finds nfua-common)
from nfua_common import fmt


RTC_TITLE = "Use local time for the hardware clock (dual-boot fix)"
RTC_ON = ("Keep the hardware clock in local time? Use this when another system on this computer expects it; Linux "
          "itself works best with UTC. It applies to every user at once.")
RTC_OFF = ("Keep the hardware clock in UTC (the usual way on Linux)? Another system on this computer that expects "
           "local time then shows the wrong time until its clock is set again. It applies to every user at once.")


class DateTimeWidget(QWidget):
    done = pyqtSignal()                 # a change was answered and the page shows the new state (tests)

    def __init__(self, win):
        super().__init__()
        import app as appmod
        self.win = win
        self.state = None
        self.busy = False
        self.job = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        lay.addWidget(tw.label("Current date and time", "dim"))
        self.now = tw.label("", None)
        self.now.setStyleSheet("font-size:20px;")
        controls.selectable(self.now)
        lay.addWidget(self.now)

        # ---- NTP
        lay.addSpacing(14)
        lay.addWidget(QLabel("Set time automatically"))
        self.ntp, self.ntp_state = appmod.Toggle(), QLabel("")
        self.ntp.setAccessibleName("Set time automatically")
        self.ntp.toggled.connect(self.flip_ntp)
        lay.addLayout(self._row(self.ntp, self.ntp_state))
        self.ntp_note = tw.label("", "dim")
        lay.addWidget(self.ntp_note)

        # ---- automatic time zone
        lay.addSpacing(10)
        lay.addWidget(QLabel("Set time zone automatically"))
        self.auto, self.auto_state = appmod.Toggle(), QLabel("")
        self.auto.setAccessibleName("Set time zone automatically")
        self.auto.toggled.connect(self.flip_auto)
        lay.addLayout(self._row(self.auto, self.auto_state))
        lay.addWidget(tw.label(timedate.PRIVACY, "dim"))
        self.auto_note = tw.label("", "dim")
        lay.addWidget(self.auto_note)

        # ---- time zone
        lay.addSpacing(10)
        lay.addWidget(QLabel("Time zone"))
        self.zone = controls.Combo()
        self.zone.setStyleSheet("QComboBox { min-width:380px; max-width:380px; }")
        self.zone.setMaxVisibleItems(20)
        self.zone.activated.connect(self.pick_zone)
        lay.addWidget(self.zone, 0, Qt.AlignmentFlag.AlignLeft)
        self.zone_note = tw.label("", "dim")
        lay.addWidget(self.zone_note)
        self.confirm = tw.Confirm()
        lay.addWidget(self.confirm)

        # ---- formats
        lay.addSpacing(20)
        lay.addWidget(tw.label("Clock and calendar", "header"))
        lay.addWidget(tw.label("How every shell app shows the time (taskbar clock, calendar, lock screen, Explorer "
                               "dates) and which day the calendar weeks start on.", "dim"))
        lay.addSpacing(6)
        lay.addWidget(QLabel("Time format"))
        self.clock = controls.Combo()
        self.clock.setStyleSheet("QComboBox { min-width:380px; max-width:380px; }")
        self.clock.activated.connect(self.pick_formats)
        lay.addWidget(self.clock, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(6)
        lay.addWidget(QLabel("First day of week"))
        self.week = controls.Combo()
        self.week.setStyleSheet("QComboBox { min-width:380px; max-width:380px; }")
        self.week.activated.connect(self.pick_formats)
        lay.addWidget(self.week, 0, Qt.AlignmentFlag.AlignLeft)
        self.sample = tw.label("", "dim")
        controls.selectable(self.sample)
        lay.addWidget(self.sample)
        self.fmt_note = tw.label("", "dim")
        lay.addWidget(self.fmt_note)
        lay.addWidget(tw.label("Stored in: %s (keys clock, week_start)  ·  the shell apps follow at once"
                               % store.tilde(fmt.region_file()), "stored"))

        # ---- hardware clock (Wave B2 M-17: timedate1 SetLocalRTC; System Properties has the same switch)
        lay.addSpacing(20)
        lay.addWidget(tw.label("Hardware clock", "header"))
        lay.addWidget(QLabel(RTC_TITLE))
        self.rtc_switch, self.rtc_state = appmod.Toggle(), QLabel("")
        self.rtc_switch.setAccessibleName(RTC_TITLE)
        self.rtc_switch.toggled.connect(self.flip_rtc)
        lay.addLayout(self._row(self.rtc_switch, self.rtc_state))
        self.rtc = tw.label("", "dim")
        lay.addWidget(self.rtc)
        self.rtc_confirm = tw.Confirm()
        self.rtc_confirm.no.clicked.connect(self._rtc_cancelled)     # after the box's own cancel (it hides first)
        lay.addWidget(self.rtc_confirm)
        self.rtc_note = tw.label("", "dim")
        lay.addWidget(self.rtc_note)

        self.tick = QTimer(self)
        self.tick.timeout.connect(self.show_now)
        self.fill()

    # ---- helpers
    def _row(self, toggle, state):
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(toggle)
        row.addWidget(state)
        row.addStretch(1)
        return row

    def _set_toggle(self, t, label, on, enabled):
        t.blockSignals(True)
        t.setChecked(bool(on))
        t.blockSignals(False)
        t.setEnabled(enabled)
        label.setText("On" if on else "Off")

    def showEvent(self, e):
        super().showEvent(e)
        self.show_now()
        self.tick.start(1000)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.tick.stop()

    def show_now(self):
        t = time.time()
        self.now.setText("%s, %s" % (fmt.time(t), fmt.date(t, long=True)))

    # ---- reading
    def fill(self):
        try:
            self.state = timedate.clock_state()
            err = None
        except store.Missing as e:
            self.state, err = None, str(e)
        st = self.state or {}
        zone = st.get("timezone")
        if zone and zone != getattr(self, "_zone_seen", zone):
            time.tzset()                     # the system zone changed: this process takes it now (glibc keeps the old)
        if zone:
            self._zone_seen = zone
        free = not self.busy and self.state is not None
        self._set_toggle(self.ntp, self.ntp_state, st.get("ntp"), free and st.get("can_ntp"))
        tw.say(self.ntp_note, err or ("Synchronised with a time server." if st.get("ntp") and st.get("synced") else
                                      "Not synchronised yet." if st.get("ntp") else
                                      "This PC keeps its own time." if st.get("can_ntp") else
                                      "No time synchronisation service is installed."), "err" if err else "dim")
        auto = timedate.auto_timezone()
        gc_ok = timedate.geoclue_available()
        effective_auto = bool(auto and gc_ok)
        self._set_toggle(self.auto, self.auto_state, effective_auto, (not self.busy) and gc_ok)
        if not gc_ok:
            tw.say(self.auto_note, "Location service (GeoClue2) is not installed on this system.", "dim")
        elif self.auto_note.text() == "Location service (GeoClue2) is not installed on this system.":
            tw.say(self.auto_note, "", "dim")
        if self.zone.count() == 0:
            for z, text in timedate.zones():
                self.zone.addItem(text, z)
        cur = st.get("timezone", "")
        i = self.zone.findData(cur)
        if i < 0 and cur:
            self.zone.addItem(timedate.zone_label(cur), cur)
            i = self.zone.findData(cur)
        self.zone.setCurrentIndex(i)
        self.zone.setEnabled(free and not effective_auto)
        tw.say(self.zone_note, "Set automatically while the switch above is on." if effective_auto else "", "dim")
        self.fill_formats()
        self._set_toggle(self.rtc_switch, self.rtc_state, st.get("local_rtc"),
                         free and not self.rtc_confirm.isVisible())
        if self.state is None:
            self.rtc.setText("The hardware clock mode cannot be read.")
        else:
            self.rtc.setText(
                "Now: %s. Turn it on when this computer also starts another system that keeps the hardware clock in "
                "local time: the clock then no longer jumps by your time zone's offset after starting it." % (
                    "local time" if st.get("local_rtc") else "UTC (the usual way on Linux)"))

    def fill_formats(self):
        cur = timedate.formats()
        s = timedate.sample()
        self.clock.clear()
        for v, text in timedate.CLOCKS:
            if v == timedate.SYSTEM:
                text = "%s (now %s)" % (text, "12-hour" if s["region_twelve"] else "24-hour")
            self.clock.addItem(text, v)
        self.clock.setCurrentIndex(self.clock.findData(cur["clock"]))
        self.week.clear()
        self.week.addItem("Follow the regional format (now %s)" % s["region_first_day"], timedate.SYSTEM)
        for d, name in zip(timedate.DAYS, timedate.DAY_NAMES):
            self.week.addItem(name, d)
        self.week.setCurrentIndex(self.week.findData(cur["week_start"]))
        self.show_sample()

    def show_sample(self):
        s = timedate.sample(self.clock.currentData(), self.week.currentData())
        self.sample.setText("Short time: %s     Long time: %s     Calendar weeks start on %s" % (
            s["time"], s["time_long"], s["first_day"]))

    # ---- formats (a user file: written at once)
    def pick_formats(self, _i=None):
        try:
            timedate.set_formats(self.clock.currentData(), self.week.currentData())
        except timedate.TimeError as e:
            tw.say(self.fmt_note, "Not saved: %s" % e, "err")
            return
        self.show_sample()
        tw.say(self.fmt_note, "Saved. The shell apps use it now.", "ok")

    # ---- system changes
    def _start(self, text):
        self.busy = True
        for w in (self.ntp, self.auto, self.zone, self.rtc_switch):
            w.setEnabled(False)
        return text

    def _finish(self, note, err, ok_text):
        self.busy = False
        self.fill()
        if err:
            tw.say(note, "Not changed: %s" % err, "err")
        elif ok_text:
            tw.say(note, ok_text, "ok")
        self.done.emit()

    def flip_ntp(self, on):
        tw.say(self.ntp_note, self._start("Waiting for the system (it may ask for your password)…"), "dim")
        timedate.set_ntp(on, controls.if_alive(self, lambda err: self._finish(      # the page may be left meanwhile
            self.ntp_note, err, "The clock is set from a time server now." if on else
            "Automatic time is off: this PC keeps its own time.")))

    def flip_rtc(self, on):
        """Asks first (it changes how the computer's own clock is kept, for every system on it), then SetLocalRTC."""
        cur = bool((self.state or {}).get("local_rtc"))
        self._set_toggle(self.rtc_switch, self.rtc_state, cur, False)     # shown as it is until the answer
        if on == cur:
            return
        self.rtc_confirm.ask(RTC_ON if on else RTC_OFF, lambda: self.set_rtc(on),
                             yes="Use local time" if on else "Use UTC")

    def _rtc_cancelled(self):
        if not self.busy:
            self.fill()

    def set_rtc(self, on):
        tw.say(self.rtc_note, self._start("Waiting for the system (it may ask for your password)…"), "dim")
        timedate.set_local_rtc(on, controls.if_alive(self, lambda err: self._finish(
            self.rtc_note, err, "The hardware clock is kept in local time now." if on else
            "The hardware clock is kept in UTC now.")))

    def pick_zone(self, _i=None):
        z = self.zone.currentData()
        cur = (self.state or {}).get("timezone")
        if not z or z == cur:
            return
        self.confirm.ask("Change the time zone of this PC from %s to %s? It applies to every user at once." % (
            cur or "(unknown)", self.zone.currentText()), lambda: self.set_zone(z), yes="Change time zone")
        self.zone.setCurrentIndex(self.zone.findData(cur))

    def set_zone(self, z, note=None, ok=None):
        note = note or self.zone_note
        tw.say(note, self._start("Waiting for the system (it may ask for your password)…"), "dim")
        timedate.set_timezone(z, controls.if_alive(self, lambda err: self._finish(note, err, ok or "Time zone: %s." % z)))

    def flip_auto(self, on):
        if on and not timedate.geoclue_available():
            self._set_toggle(self.auto, self.auto_state, False, False)
            tw.say(self.auto_note, "Location service (GeoClue2) is not installed on this system.", "dim")
            self.done.emit()
            return
        why = timedate.sysdbus.gate()
        if why:
            self._set_toggle(self.auto, self.auto_state, not on, True)
            tw.say(self.auto_note, "Not changed: %s" % why, "err")
            self.done.emit()
            return
        try:
            timedate.set_auto_timezone(on)
        except timedate.TimeError as e:
            self.fill()
            tw.say(self.auto_note, "Not changed: %s" % e, "err")
            self.done.emit()
            return
        if not on:
            self.fill()
            tw.say(self.auto_note, "Off: the location service is not asked any more.", "ok")
            self.done.emit()
            return
        tw.say(self.auto_note, self._start("Asking the location service…"), "dim")
        self.job = tw.Job(timedate.detect, done=self._located, failed=self._not_located)

    def _located(self, found):
        cur = (self.state or {}).get("timezone")
        if found["zone"] == cur:
            self._finish(self.auto_note, None, "Found: %s, the time zone already in use." % cur)
            return
        self.busy = False
        self.set_zone(found["zone"], self.auto_note,
                      "Found: %s. The time zone is set; it is checked again at each sign-in." % found["zone"])

    def _not_located(self, text):
        self._finish(self.auto_note, None, None)
        tw.say(self.auto_note, "On, but the place was not found this time: %s" % text, "warn")
