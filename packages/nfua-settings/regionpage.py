"""Time & Language > Region, for any user (brief notes/briefs/settings-region-page.md, 2026-11-20).

RegionWidget (page `region`):
    Country or region · Regional format (one choice: numbers, dates, times, money, measurement together; applied at
    once to the shell's apps, Undo for 10 s) · Regional format data (preview) · "Change data formats" (the sub-page)
    · "Add a format…" (formats that are not installed: a root step, see AddFormatDialog).
FormatsWidget (sub-page `region-formats`):
    Calendar, First day of week, Time (12 / 24 hours), Short / Long date, Numbers, Units (the last four greyed until
    the shared library takes them: region.LATER), "Numbers and sizes from another format" (the old split, advanced),
    Reset to the format's defaults; Other programs: "Only my account" / "Everyone on this PC", Use / Undo, the LC_*
    lines behind Details, a pointer to the Language page.
Nothing is written by opening the page (the user's setup, e.g. numbers en_US + dates uk_UA, shows as it is).
"""
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QButtonGroup, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QPushButton, QRadioButton, QToolButton, QVBoxLayout, QWidget)

import controls
import look
import region
import wire  # noqa: F401  (finds nfua-common)
from nfua_common import fmt

SAMPLE_ROWS = (("calendar", "Calendar"), ("first_day", "First day of week"), ("short_date", "Short date"),
               ("long_date", "Long date"), ("short_time", "Short time"), ("long_time", "Long time"),
               ("numbers", "Numbers"), ("currency", "Currency"), ("measurement", "Measurement"))
UNDO_MS = 10000
SHORT_DATES = ("%d.%m.%Y", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d", "%d.%m.%y", "%-d.%-m.%Y")
LONG_DATES = ("%-d %B %Y", "%A, %-d %B %Y", "%B %-d, %Y", "%A, %B %-d, %Y")
NUMBER_STYLES = ((".", ","), (",", " "), (",", "."), (".", " "), (".", "'"))      # (decimal, group)
WAITING = "Comes with the next shared-library update."
COMBO_W = "QComboBox { min-width:360px; max-width:360px; }"


def _unwatch(callback):
    try:
        fmt.off_change(callback)
    except RuntimeError:          # at program end Qt has already deleted the library's file watcher
        pass


def _label(text, name=None):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(True)
    return lab


def _restyle(w):
    w.style().unpolish(w)
    w.style().polish(w)


def _say(label, text, ok):
    label.setObjectName("dim" if ok else "err")
    label.setText(text)
    _restyle(label)


def _link(text, cb):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(cb)
    return b


def format_of(s):
    """The format the page shows for a setting: the dates' one (numbers may come from another format)."""
    return s["dates"]


def recommended_text():
    try:
        _n, d = region.resolved(region.SYSTEM, region.SYSTEM)
        return "Recommended (%s)" % region.display_name(d)
    except Exception:
        return "Recommended"


# ================================================================== the main page
class RegionWidget(QWidget):
    changed = pyqtSignal()

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.saved = region.read()
        self.undo_to = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        lay.addWidget(_label("Country or region", "header"))
        lay.addWidget(_label("Apps may use this to give you local content.", "dim"))
        self.country = controls.Combo()
        self.country.setStyleSheet(COMBO_W)
        self._fill_countries()
        self.country.activated.connect(self._country_picked)
        lay.addSpacing(4)
        lay.addWidget(self.country, 0, Qt.AlignmentFlag.AlignLeft)
        self.country_note = _label("", "dim")
        lay.addWidget(self.country_note)

        lay.addSpacing(18)
        lay.addWidget(_label("Regional format", "header"))
        lay.addWidget(_label("Numbers, dates, times, money and measurement in the shell's apps follow this.", "dim"))
        self.format = controls.Combo()
        self.format.setStyleSheet(COMBO_W)
        self.format.addItem(recommended_text(), region.SYSTEM)
        for value, text in region.format_choices():
            self.format.addItem(text, value)
        self.format.activated.connect(self._format_picked)
        lay.addSpacing(4)
        lay.addWidget(self.format, 0, Qt.AlignmentFlag.AlignLeft)
        undo_row = QHBoxLayout()
        self.note = _label("", "dim")
        self.undo = QPushButton("Undo")
        self.undo.clicked.connect(self.do_undo)
        self.undo.hide()
        undo_row.addWidget(self.note, 1)
        undo_row.addWidget(self.undo)
        lay.addLayout(undo_row)
        self.undo_timer = QTimer(self)
        self.undo_timer.setSingleShot(True)
        self.undo_timer.setInterval(UNDO_MS)
        self.undo_timer.timeout.connect(self._undo_gone)

        lay.addSpacing(18)
        lay.addWidget(_label("Regional format data", "header"))
        grid = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(5)
        grid.setColumnMinimumWidth(0, 190)
        grid.setColumnStretch(1, 1)
        self.sample = {}
        for r, (key, text) in enumerate(SAMPLE_ROWS):
            name = QLabel(text + ":")
            name.setObjectName("dim")
            grid.addWidget(name, r, 0)
            val = QLabel("")
            val.setStyleSheet("font-size:14px;")
            controls.selectable(val)
            grid.addWidget(val, r, 1)
            self.sample[key] = val
        lay.addLayout(grid)
        self.mixed = _label("", "dim")
        lay.addWidget(self.mixed)
        lay.addSpacing(8)
        self.fine_link = _link("Change data formats", lambda: self.win.open_page("region-formats") if self.win else None)
        lay.addWidget(self.fine_link, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(14)
        lay.addWidget(_label("A format missing from the list?", "dim"))
        self.add_link = _link("Add a format…", self.open_add)
        lay.addWidget(self.add_link, 0, Qt.AlignmentFlag.AlignLeft)
        self.add_dialog = None
        self.show_saved()
        fmt.on_change(self.file_changed)             # another writer / a hand edit shows at once
        self.destroyed.connect(lambda *_a, cb=self.file_changed: _unwatch(cb))

    # ---- country (stored by the shared library once it takes it)
    def _fill_countries(self):
        import langdata
        seen = {}
        try:
            for e in langdata.supported():
                code, name = e.territory or "", e.country_english or ""
                if len(code) == 2 and code.isupper() and name:
                    seen.setdefault(code, name)
        except Exception:
            pass
        if not seen:                               # langdata without territories: the installed formats' ones
            for v, _t in region.format_choices():
                code = region.base(v).split("_")[-1]
                seen.setdefault(code, region.display_name(v).split("(")[-1].rstrip(")"))
        for code, name in sorted(seen.items(), key=lambda kv: kv[1].lower()):
            self.country.addItem(name, code)

    def _country_picked(self, _i):
        if not region.supports("country"):
            return
        try:
            s = dict(self.saved)
            region.write(s["numbers"], s["dates"], country=self.country.currentData())
            self.saved = region.read()
        except region.RegionError as e:
            _say(self.country_note, "Not saved: %s" % e, False)

    # ---- the format
    def show_saved(self):
        s = self.saved
        f = format_of(s)
        i = self.format.findData(f)
        if i < 0:
            self.format.addItem("%s (not installed)" % f, f)
            i = self.format.findData(f)
        self.format.setCurrentIndex(i)
        has_country = region.supports("country")
        self.country.setEnabled(has_country)
        c = s.get("country")
        if not c:
            _n, d = region.resolved(s["numbers"], s["dates"])
            c = region.base(d).split("_")[-1]
        j = self.country.findData(c)
        if j >= 0:
            self.country.setCurrentIndex(j)
        self.country_note.setText("" if has_country else "Choosing a country " + WAITING[0].lower() + WAITING[1:])
        self.country_note.setVisible(not has_country)
        self.update_samples()

    def update_samples(self):
        s = self.saved
        sm = region.samples(s["numbers"], s["dates"], clock=s.get("clock"), week_start=s.get("week_start"),
                            **{k: s[k] for k in region.LATER if k in s})
        for key, _text in SAMPLE_ROWS:
            self.sample[key].setText(sm.get(key, "") or "not available")
        if s["numbers"] != s["dates"]:
            rn, _rd = region.resolved(s["numbers"], s["dates"])
            self.mixed.setText("Numbers and sizes come from %s (Change data formats)." % region.display_name(rn))
        else:
            self.mixed.setText("")
        self.mixed.setVisible(bool(self.mixed.text()))

    def _format_picked(self, _i=None):
        v = self.format.currentData()
        if v == format_of(self.saved) and self.saved["numbers"] == self.saved["dates"]:
            return
        before = dict(self.saved)
        try:                                       # a format comes whole: its own clock, first day, dates, numbers, units
            region.write(v, v, region.SYSTEM, region.SYSTEM, **{k: "" for k in region.LATER if k != "country"})
        except region.RegionError as e:
            _say(self.note, "Not changed: %s" % e, False)
            self.show_saved()
            return
        self.saved = region.read()
        self.undo_to = before
        _say(self.note, "The shell's apps use %s now." % self.format.currentText().split(" — ")[-1], True)
        self.undo.show()
        self.undo_timer.start()
        self.show_saved()
        self.changed.emit()

    def do_undo(self):
        if not self.undo_to:
            return
        try:
            region.restore(self.undo_to)
        except region.RegionError as e:
            _say(self.note, "Not undone: %s" % e, False)
            return
        self.saved = region.read()
        self.undo_to = None
        self._undo_gone()
        _say(self.note, "Back to the earlier format.", True)
        self.show_saved()
        self.changed.emit()

    def _undo_gone(self):
        self.undo.hide()
        self.undo_to = None

    def file_changed(self):
        new = region.read()
        if new != self.saved:
            self.saved = new
            self.show_saved()

    # ---- formats that are not installed
    def open_add(self):
        if self.add_dialog is None:
            self.add_dialog = AddFormatDialog(self)
            self.add_dialog.added.connect(self.refill_formats)
        self.add_dialog.show()
        self.add_dialog.raise_()

    def refill_formats(self, *_a):
        """The Regional format drop-down read again (a format was just added): the choice in force stays."""
        self.format.blockSignals(True)
        try:
            self.format.clear()
            self.format.addItem(recommended_text(), region.SYSTEM)
            for value, text in region.format_choices():
                self.format.addItem(text, value)
        finally:
            self.format.blockSignals(False)
        self.show_saved()


# ================================================================== Change data formats (sub-page)
class FormatsWidget(QWidget):
    account_done = pyqtSignal()           # the account's formats were answered (tests)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.saved = region.read()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(_label("Each choice starts from the regional format; change any of them here.", "dim"))
        grid = QGridLayout()
        grid.setContentsMargins(0, 8, 0, 0)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        grid.setColumnMinimumWidth(0, 190)
        grid.setColumnStretch(2, 1)
        self.rows = {}

        def row(key, text, box):
            r = len(self.rows)
            grid.addWidget(QLabel(text), r, 0)
            box.setStyleSheet("QComboBox { min-width:300px; max-width:300px; }")
            grid.addWidget(box, r, 1, Qt.AlignmentFlag.AlignLeft)
            self.rows[key] = box
            return box

        self.calendar = row("calendar", "Calendar", controls.Combo())
        self.calendar.addItem("Gregorian Calendar", "gregorian")
        self.calendar.setEnabled(False)
        self.week = row("week_start", "First day of week", controls.Combo())
        self.week.activated.connect(lambda _i: self._write(week_start=self.week.currentData()))
        self.clock = row("clock", "Time", controls.Combo())
        self.clock.activated.connect(lambda _i: self._write(clock=self.clock.currentData()))
        self.later = {}
        for key, text in (("date_short", "Short date"), ("date_long", "Long date"), ("decimal", "Numbers"),
                          ("units", "Units")):
            box = row(key, text, controls.Combo())
            box.activated.connect(lambda _i, k=key: self._later_picked(k))
            self.later[key] = box
        lay.addLayout(grid)
        self.later_note = _label(WAITING, "dim")
        lay.addWidget(self.later_note)
        self.reset = QPushButton("Reset to the format's defaults")
        self.reset.clicked.connect(self.do_reset)
        lay.addSpacing(8)
        lay.addWidget(self.reset, 0, Qt.AlignmentFlag.AlignLeft)
        self.note = _label("", "dim")
        lay.addWidget(self.note)

        # ---- the old split, as one advanced choice
        lay.addSpacing(16)
        lay.addWidget(_label("Mixed formats", "header"))
        lay.addWidget(_label("Numbers, sizes and money from another format, dates and times from the regional format.",
                             "dim"))
        self.numbers = controls.Combo()
        self.numbers.setStyleSheet(COMBO_W)
        self.numbers.addItem("The same as the regional format", "same")
        for value, text in region.format_choices():
            self.numbers.addItem(text, value)
        self.numbers.activated.connect(self._numbers_picked)
        lay.addWidget(_label("Numbers and sizes from another format"))
        lay.addWidget(self.numbers, 0, Qt.AlignmentFlag.AlignLeft)

        # ---- other programs
        lay.addSpacing(16)
        lay.addWidget(_label("Other programs", "header"))
        lay.addWidget(_label("Programs outside the shell take the formats at the next sign-in.", "dim"))
        self.who = QButtonGroup(self)
        self.mine = QRadioButton("Only my account")
        self.everyone = QRadioButton("Everyone on this PC")
        self.mine.setChecked(True)
        for i, b in enumerate((self.mine, self.everyone)):
            self.who.addButton(b, i)
            lay.addWidget(b)
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 6, 0, 0)
        self.use = QPushButton("Use these formats in all programs")
        self.use.clicked.connect(self.ask_use)
        self.undo = QPushButton("Undo")
        self.undo.clicked.connect(self.ask_undo)
        row2.addWidget(self.use)
        row2.addWidget(self.undo)
        row2.addStretch(1)
        lay.addLayout(row2)
        self.confirm = QWidget()
        cl = QVBoxLayout(self.confirm)
        cl.setContentsMargins(0, 8, 0, 0)
        self.confirm_text = _label("")
        cl.addWidget(self.confirm_text)
        crow = QHBoxLayout()
        self.yes = QPushButton("Yes, change")
        self.yes.clicked.connect(self.do_confirmed)
        self.no = QPushButton("Cancel")
        self.no.clicked.connect(self.cancel)
        crow.addWidget(self.yes)
        crow.addWidget(self.no)
        crow.addStretch(1)
        cl.addLayout(crow)
        lay.addWidget(self.confirm)
        self.sys_note = _label("", "dim")
        lay.addWidget(self.sys_note)
        self.details_button = QToolButton()
        self.details_button.setObjectName("expander")
        self.details_button.setText("Details")
        self.details_button.setCheckable(True)
        self.details_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.details_button.setArrowType(Qt.ArrowType.RightArrow)
        look.styled(self.details_button, "QToolButton { border:none; color:%(s_text)s; }")
        self.details_button.toggled.connect(self._details)
        self.details = _label("", None)
        look.styled(self.details, "font-size:13px; color:%(s_soft)s;")
        controls.selectable(self.details)
        self.details.hide()
        lay.addSpacing(6)
        lay.addWidget(self.details_button, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.details)
        lay.addSpacing(10)
        lay.addWidget(_label("The display language is set on the Language page.", "dim"))
        lay.addWidget(_link("Language", lambda: self.win.open_page("language") if self.win else None), 0,
                      Qt.AlignmentFlag.AlignLeft)
        self.pending = None
        self.confirm.hide()
        self.who.idToggled.connect(lambda _i, _on: self.refresh_system())
        self.show_saved()
        fmt.on_change(self.file_changed)
        self.destroyed.connect(lambda *_a, cb=self.file_changed: _unwatch(cb))

    # ---- the formats
    def show_saved(self):
        s = self.saved
        r = fmt.Region(s["numbers"], s["dates"])           # the format's own clock and first day
        self.week.clear()                                  # day names in the page's own language
        self.week.addItem("As the format (%s)" % fmt.WEEKDAYS[r.first_weekday].capitalize(), region.SYSTEM)
        for day in fmt.WEEKDAYS:
            self.week.addItem(day.capitalize(), day)
        self.week.setCurrentIndex(max(0, self.week.findData(s.get("week_start", region.SYSTEM))))
        own = "12-hour" if r.twelve_hour else "24-hour"
        r24 = fmt.Region(s["numbers"], s["dates"], clock="24")
        r12 = fmt.Region(s["numbers"], s["dates"], clock="12")
        import time as _t
        t = _t.mktime((2026, 11, 20, 17, 9, 0, 0, 0, -1))
        self.clock.clear()
        self.clock.addItem("As the format (%s)" % own, region.SYSTEM)
        self.clock.addItem("24-hour (%s)" % r24.time(t), "24")
        self.clock.addItem("12-hour (%s)" % r12.time(t), "12")
        self.clock.setCurrentIndex(max(0, self.clock.findData(s.get("clock", region.SYSTEM))))
        rn, _rd = region.resolved(s["numbers"], s["dates"])
        own = region.make_region(s["numbers"], s["dates"], s.get("clock"), s.get("week_start"))   # the format's own
        mk = lambda **kw: region.make_region(s["numbers"], s["dates"], s.get("clock"), s.get("week_start"), **kw)  # noqa
        ready = all(region.supports(k) for k in ("date_short", "date_long", "decimal", "group", "units"))
        opts = {"date_short": [("", "As the format (%s)" % own.date(t))],
                "date_long": [("", "As the format (%s)" % own.date(t, long=True))],
                "decimal": [("", "As the format (%s)" % own.num(1234567.5, 1))],
                "units": [("", "As the format (%s)" % region.units_text("", rn))]}
        if ready:
            opts["date_short"] += [(p, mk(date_short=p).date(t)) for p in SHORT_DATES]
            opts["date_long"] += [(p, mk(date_long=p).date(t, long=True)) for p in LONG_DATES]
            opts["decimal"] += [("%s|%s" % dg, mk(decimal=dg[0], group=dg[1]).num(1234567.5, 1)) for dg in NUMBER_STYLES]
            opts["units"] += [("metric", region.units_text("metric", rn)), ("us", region.units_text("us", rn))]
        now = {"date_short": s.get("date_short", ""), "date_long": s.get("date_long", ""), "units": s.get("units", ""),
               "decimal": ("%s|%s" % (s.get("decimal", ""), s.get("group", ""))) if (s.get("decimal") or s.get("group"))
               else ""}
        for key, box in self.later.items():
            box.clear()
            for v, text in opts[key]:
                box.addItem(text, v)
            i = box.findData(now[key])
            if i < 0:
                box.addItem("Custom (%s)" % now[key].replace("|", " / "), now[key])
                i = box.findData(now[key])
            box.setCurrentIndex(i)
            box.setEnabled(ready)
        self.later_note.setVisible(not ready)
        mixed = s["numbers"] != s["dates"]
        self.numbers.setCurrentIndex(max(0, self.numbers.findData(s["numbers"] if mixed else "same")))
        self.reset.setEnabled(mixed or s.get("clock", region.SYSTEM) != region.SYSTEM
                              or s.get("week_start", region.SYSTEM) != region.SYSTEM
                              or any(s.get(k) for k in region.LATER if k != "country"))
        self.refresh_system()

    def _write(self, **kw):
        s = self.saved
        try:
            region.write(s["numbers"], s["dates"], kw.get("clock"), kw.get("week_start"))
        except region.RegionError as e:
            _say(self.note, "Not changed: %s" % e, False)
            return
        self.saved = region.read()
        _say(self.note, "", True)
        self.show_saved()

    def _later_picked(self, key):
        v = self.later[key].currentData()
        kw = {"decimal": v.split("|")[0] if v else "", "group": v.split("|")[1] if v else ""} if key == "decimal" \
            else {key: v}
        s = self.saved
        try:
            region.write(s["numbers"], s["dates"], **kw)
        except region.RegionError as e:
            _say(self.note, "Not changed: %s" % e, False)
            self.show_saved()
            return
        self.saved = region.read()
        _say(self.note, "", True)
        self.show_saved()

    def _numbers_picked(self, _i):
        v = self.numbers.currentData()
        s = self.saved
        try:
            region.write(s["dates"] if v == "same" else v, s["dates"])
        except region.RegionError as e:
            _say(self.note, "Not changed: %s" % e, False)
            return
        self.saved = region.read()
        self.show_saved()

    def do_reset(self):
        s = self.saved
        try:
            region.write(s["dates"], s["dates"], region.SYSTEM, region.SYSTEM,
                         **{k: "" for k in region.LATER if k != "country"})
        except region.RegionError as e:
            _say(self.note, "Not reset: %s" % e, False)
            return
        self.saved = region.read()
        _say(self.note, "Back to the format's own choices.", True)
        self.show_saved()

    def file_changed(self):
        new = region.read()
        if new != self.saved:
            self.saved = new
            self.show_saved()

    # ---- other programs
    def everyone_chosen(self):
        return self.everyone.isChecked()

    def refresh_system(self):
        import language
        cur = region.system_values()
        own = {k: v for k, v in language.read_env().items() if k in language.FORMAT_KEYS}
        lines = ["Everyone on this PC (/etc/default/locale):"]
        cats = region.FORMAT_CATEGORIES + region.DATE_CATEGORIES
        lines += ["    %s=%s" % (c, cur[c]) for c in sorted(cats) if c in cur] or ["    (not set: the display language's)"]
        lines += ["Your account:"] + (["    %s=%s" % kv for kv in sorted(own.items())] or ["    (nothing of its own)"])
        self.details.setText("\n".join(lines))
        n, d = self.saved["numbers"], self.saved["dates"]
        if self.everyone_chosen():
            try:
                self.use.setEnabled(bool(cur) and region.wanted_system(n, d, cur) != cur)
            except region.RegionError:
                self.use.setEnabled(False)
            self.undo.setEnabled(bool(region.previous_values()))
        else:
            try:
                self.use.setEnabled(bool(language.plan_formats(n, d)["changes"]))
            except language.LanguageError:
                self.use.setEnabled(False)
            self.undo.setEnabled(bool(getattr(language, "can_undo", lambda: True)()))

    def _details(self, on):
        self.details_button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.details.setVisible(on)

    def _ask(self, what, text, warn):
        self.pending = what
        self.sys_note.setText("")
        self.confirm_text.setText(text)
        look.styled(self.confirm_text, "color:#e0b000;" if warn else "color:%(s_text)s;")
        self.confirm.show()

    def ask_use(self):
        import language
        n, d = self.saved["numbers"], self.saved["dates"]
        if self.everyone_chosen():
            cur = region.system_values()
            try:
                new = region.wanted_system(n, d, cur)
            except region.RegionError as e:
                _say(self.sys_note, str(e), False)
                return
            if new == cur:
                _say(self.sys_note, "Everyone already uses these formats.", True)
                return
            self._ask("system", "Every user of this PC gets these formats in other programs at the next sign-in. "
                      "Your password may be asked.", True)
            return
        try:
            p = language.plan_formats(n, d)
        except language.LanguageError as e:
            _say(self.sys_note, str(e), False)
            return
        if not p["changes"]:
            _say(self.sys_note, "Your account already uses these formats.", True)
            return
        self._ask("account", "Your account gets these formats in other programs at the next sign-in.", False)

    def ask_undo(self):
        if self.everyone_chosen():
            self._ask("restore", "Every user of this PC gets the formats from before the last change, at the next "
                      "sign-in. Your password may be asked.", True)
        else:
            self._ask("account-undo", "Your account gets the formats from before the last change, at the next sign-in.",
                      False)

    def cancel(self):
        self.pending = None
        self.confirm.hide()

    def do_confirmed(self):
        what, self.pending = self.pending, None
        self.confirm.hide()
        import language
        if what in ("account", "account-undo"):
            def done(err):
                _say(self.sys_note, ("Not changed: %s" % err) if err else
                     "Done. Programs use it after you sign out and in again.", err is None)
                self.refresh_system()
                self.account_done.emit()
            done = controls.if_alive(self, done)       # the answer may come after the sub-page was left
            if what == "account":
                language.set_formats(self.saved["numbers"], self.saved["dates"], done)
            else:
                language.undo(done)
            return
        def answered(err, text):
            _say(self.sys_note, ("Not changed: %s" % err) if err else text, err is None)
            self.refresh_system()
            self.account_done.emit()
        answered = controls.if_alive(self, answered)
        try:
            if what == "system":
                region.set_system(self.saved["numbers"], self.saved["dates"], answered)
            elif what == "restore":
                region.restore_previous(answered)
        except region.RegionError as e:
            _say(self.sys_note, "Not changed: %s" % e, False)
            self.refresh_system()


# ================================================================== Add a format
class AddFormatDialog(QDialog):
    """Formats glibc can make that are not installed. Making one is a root step: the formats helper (a polkit-
    asked D-Bus service, `install.py --helper`); until it is installed the list shows and Add says why.
    The search box and the list wear the window's field / list looks (object names textitem / listedit): with the
    bare widgets the light palette's white base met the dark mode's white text."""
    added = pyqtSignal(str)               # a format was made: the page's drop-down reads the list again

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add a format")
        self.resize(560, 520)
        self.busy = False
        lay = QVBoxLayout(self)
        lay.addWidget(_label("Formats that can be added for every user of this PC (about 3 MB each).", "dim"))
        self.search = QLineEdit()
        self.search.setObjectName("textitem")
        self.search.setPlaceholderText("Search formats")
        self.search.textChanged.connect(self.fill)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("listedit")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        look.styled(self.list, "QListWidget#listedit::item { padding:3px 6px; }"
                               "QListWidget#listedit::item:selected { background:%(s_sel)s; color:%(s_sel_text)s; }")
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.msg = _label("", "dim")
        self.add = QPushButton("Add")
        self.add.clicked.connect(self.do_add)
        row.addWidget(self.msg, 1)
        row.addWidget(self.add)
        lay.addLayout(row)
        self.list.currentRowChanged.connect(lambda _r: self._state())
        self.fill()

    def candidates(self):
        import langdata
        have = set(region.installed())
        out = []
        try:
            for e in langdata.supported():
                b = region.base(e.name)
                if b not in have and (e.name.endswith("UTF-8") or "." not in e.name):
                    out.append((b, region.format_name(b)))
        except Exception:
            pass
        return sorted(set(out), key=lambda c: c[1].lower())

    def fill(self, *_a):
        text = self.search.text().strip().lower()
        self.list.clear()
        for value, name in self.candidates():
            if not text or text in name.lower() or text in value.lower():
                it = QListWidgetItem(name)
                it.setData(Qt.ItemDataRole.UserRole, value)
                self.list.addItem(it)
        self._state()

    def _state(self):
        import formathelper
        why = formathelper.why_not()
        self.add.setEnabled(why is None and not self.busy and self.list.currentItem() is not None)
        if why:
            _say(self.msg, why, True)

    def do_add(self):
        import formathelper
        it = self.list.currentItem()
        if it is None or self.busy:
            return
        # the item's words and value are copied now: the list is filled again while the helper works (a search,
        # the answer itself), and the item would be gone by the time the answer comes
        name, text = it.data(Qt.ItemDataRole.UserRole), it.text()
        self.busy = True
        self._state()
        _say(self.msg, "Adding %s…" % text, True)

        def shown(err):                   # only while this dialog still exists (the page may have been left)
            self.busy = False
            if err:
                _say(self.msg, "Not added: %s" % err, False)
                self._state()
                return
            _say(self.msg, "Added %s. It is in the Regional format list now." % text, True)
            self.fill()
            self.added.emit(name)
        shown = controls.if_alive(self, shown)

        def done(err):
            if not err:
                region.rescan()           # the next list (this dialog's, the page's, the sub-page's) sees the new one
            shown(err)
        formathelper.add(name, done)
