"""Startup and Recovery: Default operating system (GRUB_DEFAULT), Time to display list of operating
systems (GRUB_TIMEOUT / GRUB_TIMEOUT_STYLE), Time to display recovery options when needed
(GRUB_RECORDFAIL_TIMEOUT), Show other operating systems at startup (GRUB_DISABLE_OS_PROBER, with
what os-prober put into the menu and a "look now" probe through the helper). The boot menu is read
through the helper (grub.cfg is root-only); the change is a red warning, the diff on request,
polkit, then update-grub with a rollback.

Dual boot clock sync: keep the hardware clock in local time (timedated
SetLocalRTC, polkit by timedated) or in UTC plus a .reg file (RealTimeIsUniversal=1)
saved for the other OS."""

import os

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLineEdit,
                             QPushButton, QRadioButton, QSpinBox)

import sysbus
import ui
from nfua_common.qt import filedialog     # Save: the shell's own dialog (portal), Qt's as fallback
from sysbus import sp

OSPROBER_HELPER = "1.1"            # the helper version that knows GRUB_DISABLE_OS_PROBER and ProbeOtherSystems
REG_NAME = "RealTimeIsUniversal.reg"
REG_TEXT = ("REGEDIT4\r\n\r\n"
            "; Dual boot with Linux: keep the hardware clock in UTC, as Linux does.\r\n"
            "; Import this file on the other OS (double-click, Yes), then restart it.\r\n"
            "; To undo: delete the value RealTimeIsUniversal under the key below.\r\n"
            "[HKEY_LOCAL_MACHINE\\SYSTEM\\CurrentControlSet\\Control\\TimeZoneInformation]\r\n"
            "\"RealTimeIsUniversal\"=dword:00000001\r\n")
CLOCK_WHY = ("Some operating systems read the hardware clock as local time, Linux as UTC (world time). "
             "When they disagree, the clock is off by your time zone's hours after switching systems.")
CLOCK_SHORT = ("Dual-boot systems may keep the hardware clock in local time while Linux uses UTC; when they "
               "differ, the clock is hours off after switching. For UTC, import the saved file and restart.")
LOCAL_WHY = ("Local time: nothing changes in the other OS; around a daylight-saving change the clock can be an hour "
             "off until one system sets it again.")
UTC_WHY = ("UTC: the cleaner way. Save the registry file, open it in the other OS (double-click, Yes, as an "
           "administrator) and restart.")


def reg_bytes():
    """The .reg file in REGEDIT4 ASCII format with CRLF lines."""
    return REG_TEXT.encode("ascii")


def version_at_least(v, want):
    try:
        return tuple(int(x) for x in str(v).split(".")) >= tuple(int(x) for x in want.split("."))
    except ValueError:
        return False


NOT_ASKED = "Nothing was changed: the password window was closed."
UTC_NOW = ("The hardware clock keeps UTC now. Save the registry file with \"Save registry file...\" "
           "below; OK closes this window.")

FAILURE_WHY = "kdump is not installed, so Linux keeps no crash dumps here; after a kernel panic the PC restarts as " \
              "the kernel decides."


class Startup(ui.Base):
    def __init__(self, look, parent, app):
        super().__init__(look, parent, "Startup and Recovery", "startup",
                         (("preview", "&Show changes..."), ("ok", "OK"), ("cancel", "Cancel")))
        self.app = app
        self.state = None
        self.gate = sysbus.gate()
        px = look.px
        g, gl = ui.group(look, "System startup")
        self.default = QComboBox()
        gl.addWidget(ui.buddy(ui.label("&Default operating system:"), self.default))
        self.default.setObjectName("defaultOs")
        self.default.addItem("Reading the boot menu...")
        self.default.setEnabled(False)
        gl.addWidget(self.default)
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(6))
        self.list_on = QCheckBox("&Time to display list of operating systems:")
        self.list_on.setObjectName("listOn")
        self.list_time = QSpinBox()
        self.list_time.setObjectName("listTime")
        self.list_time.setRange(0, 999)
        self.rec_on = QCheckBox("T&ime to display recovery options when needed:")
        self.rec_on.setObjectName("recoveryOn")
        self.rec_time = QSpinBox()
        self.rec_time.setObjectName("recoveryTime")
        self.rec_time.setRange(0, 999)
        for r, (c, s) in enumerate(((self.list_on, self.list_time), (self.rec_on, self.rec_time))):
            grid.addWidget(c, r, 0)
            grid.addWidget(s, r, 1)
            grid.addWidget(ui.label("seconds"), r, 2)
        grid.setColumnStretch(0, 1)
        gl.addLayout(grid)
        self.forced = ui.label("", "dim", wrap=True)
        self.forced.setObjectName("forcedNote")
        gl.addWidget(self.forced)
        self.osp = QCheckBox("Show &other operating systems at startup")
        self.osp.setObjectName("osProber")
        gl.addWidget(self.osp)
        row = QHBoxLayout()
        self.osp_found = ui.label("", "dim", wrap=True, select=True)
        self.osp_found.setObjectName("osProberFound")
        row.addWidget(self.osp_found, 1)
        self.probe_btn = QPushButton("Look for them &now...")
        self.probe_btn.setObjectName("probeNow")
        row.addWidget(self.probe_btn, 0, Qt.AlignmentFlag.AlignTop)
        gl.addLayout(row)
        self.bl.addWidget(g)
        g, gl = ui.group(look, "Dual boot: keep the clock in step")
        self.rtc_now = ui.label("Reading the clock mode...", wrap=True)
        self.rtc_now.setObjectName("rtcNow")
        gl.addWidget(self.rtc_now)
        self.rtc_local = QRadioButton("Hardware clock in &local time")
        self.rtc_local.setObjectName("rtcLocal")
        self.rtc_utc = QRadioButton("Hardware clock in &UTC (requires RealTimeIsUniversal on the other OS)")
        self.rtc_utc.setObjectName("rtcUtc")
        self.rtc_group = QButtonGroup(self)
        for r in (self.rtc_local, self.rtc_utc):
            self.rtc_group.addButton(r)
            r.setEnabled(False)
            gl.addWidget(r)
        self.rtc_local.setToolTip(LOCAL_WHY)
        self.rtc_utc.setToolTip(UTC_WHY)
        self.rtc_why = ui.label(CLOCK_SHORT, "dim", wrap=True)
        self.rtc_why.setToolTip(CLOCK_WHY + "\n\n" + LOCAL_WHY + "\n\n" + UTC_WHY)
        self.rtc_why.setObjectName("rtcWhy")
        row = QHBoxLayout()
        row.addWidget(self.rtc_why, 1)
        self.reg_btn = QPushButton("Save registry &file...")
        self.reg_btn.setObjectName("saveReg")
        self.reg_btn.setToolTip("Saves %s (RealTimeIsUniversal=1) for the other OS; it changes nothing here."
                                % REG_NAME)
        row.addWidget(self.reg_btn, 0, Qt.AlignmentFlag.AlignTop)
        gl.addLayout(row)
        self.bl.addWidget(g)
        g, gl = ui.group(look, "System failure")
        for text in ("Write an event to the system &log", "Automatically &restart"):
            c = ui.greyed(QCheckBox(text), FAILURE_WHY)
            c.setChecked(True)
            gl.addWidget(c)
        g2, gl2 = ui.group(look, "Write debugging information")
        combo = ui.greyed(QComboBox(), FAILURE_WHY)
        combo.addItem("Automatic memory dump")
        gl2.addWidget(combo)
        gl2.addWidget(ui.label("Dump file:"))
        gl2.addWidget(ui.greyed(QLineEdit("/var/crash"), FAILURE_WHY))
        c = ui.greyed(QCheckBox("&Overwrite any existing file"), FAILURE_WHY)
        c.setChecked(True)
        gl2.addWidget(c)
        gl2.addWidget(ui.greyed(QCheckBox("Disable automatic deletion of memory dumps when disk space is low"),
                                FAILURE_WHY))
        gl.addWidget(g2)
        gl.addWidget(ui.label(FAILURE_WHY, "dim", wrap=True))
        self.bl.addWidget(g)
        self.status = ui.label("", "dim", wrap=True)
        self.status.setObjectName("startupStatus")
        self.bl.addWidget(self.status)
        self.list_on.toggled.connect(self.sync)
        self.rec_on.toggled.connect(self.sync)
        self.list_time.valueChanged.connect(self.sync)
        self.default.currentIndexChanged.connect(self.sync)
        self.osp.toggled.connect(self.sync)
        self.rtc_local.toggled.connect(self.sync)
        self.probe_btn.clicked.connect(self.probe)
        self.reg_btn.clicked.connect(self.save_reg_dialog)
        self.strip.buttons["ok"].clicked.connect(self.ok)
        self.strip.buttons["preview"].clicked.connect(self.preview)
        self.setMinimumWidth(px(430))
        for w in (self.list_on, self.list_time, self.rec_on, self.rec_time, self.osp, self.probe_btn,
                  self.strip.buttons["preview"]):
            w.setEnabled(False)
        self.osp_state = None          # the helper's os-prober part of GetBootEntries (1.1+)
        self.osp_reason = "Reading the boot menu..."
        self.last_probe = None
        self.clock = None              # timedated's state, None until read
        self.clock_reason = "Reading the clock mode..."
        self.stay = False              # the last clock change went to UTC: keep the window (its .reg button) open
        ui.Job(app.timedated.state, self.clock_loaded, "clock")
        self.reason = self.gate
        if not app.helper_installed():
            self.reason = sysbus.INSTALL_HINT + " (it reads " \
                          "the boot menu, which only root may read, and changes it)."
            self.show_without_helper()
        else:
            self.status.setText("Reading the boot menu...")
            ui.Job(app.helper.boot_state, self.loaded, "boot")

    def show_without_helper(self):
        vals = sp.parse_default_grub(sp.read_text(sysbus.real_path("/etc/default/grub")))
        self.default.clear()
        self.default.addItem("(GRUB_DEFAULT=%s)" % vals.get("GRUB_DEFAULT", "0"))
        self.list_on.setChecked(vals.get("GRUB_TIMEOUT_STYLE", "menu") != "hidden")
        self.list_time.setValue(int(vals.get("GRUB_TIMEOUT", "5") or 5))
        self.rec_on.setChecked(True)
        self.rec_time.setValue(int(vals.get("GRUB_RECORDFAIL_TIMEOUT") or 30))
        self.osp.setChecked(sp.os_prober_on(vals.get("GRUB_DISABLE_OS_PROBER"), ""))
        self.osp_found.setText("What os-prober put into the boot menu shows once the helper can read it.")
        for w in (self.osp, self.probe_btn):
            ui.gate(w, self.reason)
        self.status.setText(self.reason)
        self.sync_ok()

    def loaded(self, st, e):
        if e is not None:
            self.reason = "The boot menu could not be read: %s" % getattr(e, "message", e)
            self.show_without_helper()
            return
        self.state = st
        v = st["values"]
        self.default.clear()
        cur = st.get("default_entry")
        sel = -1
        for e_ in st["entries"]:
            if not e_["os"]:
                continue
            label = e_["path"].replace(" > ", "  ›  ")
            self.default.addItem(label, e_["value"])
            if e_["value"] == cur:
                sel = self.default.count() - 1
        if sel < 0:
            self.default.insertItem(0, "(current: %s)" % (v.get("GRUB_DEFAULT") or "0"), v.get("GRUB_DEFAULT") or "0")
            sel = 0
        self.default.setCurrentIndex(sel)
        hidden = (v.get("GRUB_TIMEOUT_STYLE") or "menu") == "hidden"
        self.list_on.setChecked(not hidden)
        self.list_time.setValue(int(v.get("GRUB_TIMEOUT") or 5) if not hidden else 5)
        rf = v.get("GRUB_RECORDFAIL_TIMEOUT")
        rf = int(rf) if (rf or "").isdigit() else None
        self.rec_on.setChecked(rf is None or rf > 0)
        self.rec_time.setValue(rf if rf else 30)
        self.osp_state = st.get("os_prober")
        osp = self.osp_state or {}
        self.osp.setChecked(bool(osp.get("on")))
        self.start = self.request()
        overrides = st.get("overrides") or {}
        if overrides:
            self.reason = self.reason or "These settings are also set in %s, which wins: change them there." % \
                ", ".join(sorted(set(overrides.values())))
        for w in (self.default, self.list_on, self.list_time, self.rec_on, self.rec_time):
            ui.gate(w, self.reason, keep_tip=True)
        self.osp_reason = self.reason or self.os_prober_reason()
        ui.gate(self.osp, self.osp_reason)
        ui.gate(self.probe_btn, self.osp_reason)
        self.show_found()
        ui.gate(self.strip.buttons["preview"], None)
        self.status.setText(self.reason or (UTC_NOW if self.stay else ""))
        self.sync()

    def os_prober_reason(self):
        """Why the os-prober box and the probe stay greyed, or None."""
        st = self.state or {}
        if self.osp_state is None or not version_at_least(st.get("service"), OSPROBER_HELPER):
            return ("The installed System Properties helper is older than this window: run %s to switch os-prober "
                    "here." % os.path.join(sysbus.HERE, "install.py"))
        if not self.osp_state.get("installed"):
            return "os-prober is not installed (package os-prober), so update-grub cannot look for other systems."
        if "GRUB_DISABLE_OS_PROBER" in ((st.get("overrides")) or {}):
            return "GRUB_DISABLE_OS_PROBER is also set in %s, which wins: change it there." % \
                st["overrides"]["GRUB_DISABLE_OS_PROBER"]
        return None

    def show_found(self):
        osp = self.osp_state
        if osp is None:
            self.osp_found.setText("")
            return
        found = osp.get("in_menu") or []
        if found:
            text = "In the boot menu now: " + "; ".join(found) + "."
        elif osp.get("on"):
            text = "os-prober found no other system the last time the boot menu was made."
        else:
            text = "Off: other systems are not added to the boot menu."
        if osp.get("setting") in (None, "", "auto"):
            text += " (Set to automatic: on while the menu already lists other systems.)"
        self.osp_found.setText(text)

    def probe(self):
        self.probe_btn.setEnabled(False)
        self.status.setText("Waiting for your permission, then os-prober looks at the other partitions (read-only)...")

        def done(found, e):
            self.status.setText(self.reason or "")
            ui.gate(self.probe_btn, self.osp_reason)
            if e is not None:
                if getattr(e, "kind", "") == "Dismissed":
                    self.status.setText(NOT_ASKED)
                    return
                self.app.message("Startup and Recovery", "os-prober could not look for other systems.", "error",
                                 parent=self, detail=getattr(e, "message", str(e)))
                return
            self.last_probe = found
            if not found:
                text = "os-prober found no other operating system on this PC's drives."
            else:
                lines = ["%s on %s%s" % (f["name"], f["device"], " (%s)" % f["kind"] if f.get("kind") else "")
                         for f in found]
                text = "os-prober found:\n\n" + "\n".join(lines)
                if not self.osp.isChecked():
                    text += "\n\nTick \"Show other operating systems at startup\" and press OK to add them to the boot menu."
                else:
                    text += "\n\nupdate-grub adds them to the boot menu the next time it runs."
            self.app.message("Startup and Recovery", text, "info", parent=self)
        ui.Job(self.app.helper.probe_others, done, "probe", owner=self)

    # ---------------------------------------------------------------- the clock
    def clock_loaded(self, st, e):
        if e is not None or not isinstance(st, dict) or st.get("LocalRTC") is None:
            self.clock = None
            self.clock_reason = "The clock mode could not be read (timedated): %s" % getattr(e, "message", e)
            self.rtc_now.setText(self.clock_reason)
            for r in (self.rtc_local, self.rtc_utc):
                ui.gate(r, self.clock_reason)
            self.sync_ok()
            return
        self.clock = st
        self.clock_reason = self.gate
        (self.rtc_local if st["LocalRTC"] else self.rtc_utc).setChecked(True)
        self.show_clock()
        for r in (self.rtc_local, self.rtc_utc):
            ui.gate(r, self.clock_reason)
        self.sync()

    def show_clock(self):
        st = self.clock or {}
        now = ("Now: local time (%s)." % (st.get("Timezone") or "?")
               if st.get("LocalRTC") else "Now: UTC, as Linux keeps it; dual-boot OS needs RealTimeIsUniversal=1 to agree.")
        if st.get("NTP") is False:
            now += " Network time is off, so neither system corrects the clock on its own."
        self.rtc_now.setText(now)

    def clock_change(self):
        """None, or the new LocalRTC (True / False) the radios ask for."""
        if self.clock is None or self.clock_reason:
            return None
        want = self.rtc_local.isChecked()
        return None if want == bool(self.clock.get("LocalRTC")) else want

    def save_reg(self, path):
        with open(path, "wb") as f:
            f.write(reg_bytes())
        return path

    def save_reg_dialog(self):
        path = filedialog.save(self, "Save registry file", folder=os.path.expanduser("~"), name=REG_NAME,
                               filters="Registry files (*.reg)")
        if not path:
            return
        if not path.lower().endswith(".reg"):
            path += ".reg"
        try:
            self.save_reg(path)
        except OSError as e:
            self.app.message("Startup and Recovery", "The file was not saved.", "error", parent=self, detail=str(e))
            return
        self.app.message("Startup and Recovery", "Saved %s.\n\nIn the other OS: open it (double-click, Yes), then "
                         "restart. From then on it keeps the hardware clock in UTC, as Linux does." % path,
                         "info", parent=self)

    def request(self):
        if self.state is None:
            return {}
        r = {"default": self.default.currentData(), "menu": self.list_on.isChecked(), "timeout": self.list_time.value()}
        r["recordfail_timeout"] = self.rec_time.value() if self.rec_on.isChecked() else 0
        if getattr(self, "osp_state", None) is not None and not self.os_prober_reason():
            r["os_prober"] = self.osp.isChecked()
        if not r["menu"]:
            r["timeout"] = 0
        return r

    def changed(self):
        if self.state is None:
            return {}
        now, start = self.request(), self.start
        out = {}
        if now["default"] != start["default"]:
            out["default"] = now["default"]
        if (now["menu"], now["timeout"]) != (start["menu"], start["timeout"]):
            out["menu"] = now["menu"]
            out["timeout"] = now["timeout"]
        if now["recordfail_timeout"] != start["recordfail_timeout"]:
            out["recordfail_timeout"] = now["recordfail_timeout"]
        if "os_prober" in now and now["os_prober"] != start.get("os_prober"):
            out["os_prober"] = now["os_prober"]
        return out

    def sync(self, *_):
        self.list_time.setEnabled(self.list_on.isChecked() and self.state is not None and not self.reason)
        self.rec_time.setEnabled(self.rec_on.isChecked() and self.state is not None and not self.reason)
        st = self.state or {}
        note = ""
        if st.get("menu_forced") and (not self.list_on.isChecked() or self.list_time.value() == 0):
            note = ("On this PC the list still shows for %d seconds: the boot loader always shows it when the time "
                    "is 0 and another system is found." % (st.get("forced_timeout") or 10))
        elif not self.list_on.isChecked():
            note = "The list then shows only while you hold Esc as the PC starts."
        self.forced.setText(note)
        self.forced.setVisible(bool(note))
        self.sync_ok()

    def sync_ok(self):
        """OK works when the boot part or the clock part can be changed."""
        boot = self.state is not None and not self.reason
        clock = self.clock is not None and not self.clock_reason
        ok = self.strip.buttons["ok"]
        ok.setEnabled(boot or clock)
        ok.setToolTip("" if (boot or clock) else (self.reason or self.clock_reason or ""))

    def preview(self):
        ch = self.changed()
        req = ch or {"timeout": self.list_time.value(), "menu": self.list_on.isChecked()}
        self.strip.buttons["preview"].setEnabled(False)

        def done(diff, e):
            self.strip.buttons["preview"].setEnabled(True)
            if e is not None:
                self.app.message("Startup and Recovery", getattr(e, "message", str(e)), "error", parent=self)
                return
            d = ui.Diff(self.look, self, "Startup and Recovery", "What OK would write to /etc/default/grub (then "
                        "update-grub rebuilds the boot menu; it also looks for other systems with os-prober):",
                        diff if ch else "", name="bootDiff")
            self.app.run(d)
        ui.Job(lambda: self.app.helper.preview_boot(req), done, "preview", owner=self)

    def ok(self):
        self.stay = False
        ch = self.changed() if (self.state is not None and not self.reason) else {}
        clock = self.clock_change()
        if not ch and clock is None:
            self.accept()
            return
        if not ch:
            return self.ask_clock(clock)
        names = []
        if "default" in ch:
            names.append("Default operating system: " + self.default.currentText().replace("  ›  ", " > "))
        if "timeout" in ch:
            names.append("List of operating systems: " + ("%d seconds" % ch["timeout"] if ch["menu"] else "not shown"))
        if "recordfail_timeout" in ch:
            names.append("Recovery options: %d seconds" % ch["recordfail_timeout"])
        if "os_prober" in ch:
            names.append("Other operating systems: " + ("looked for with os-prober and shown at startup" if ch["os_prober"]
                                                         else "not looked for; they leave the boot menu"))
        if clock is not None:
            names.append("Hardware clock: " + ("local time" if clock else "UTC") + " (asked for separately)")
        w = ui.Warning(self.look, self, "Startup and Recovery", "Change how this PC starts?",
                       "A wrong default can start another system instead of this one.", points=names + [
                           "/etc/default/grub is copied first; update-grub then rebuilds the boot menu, and if it "
                           "fails both files are put back.", "You are asked for your password every time."],
                       go="Change", name="bootWarning")
        if not self.app.run(w, modal=True):
            return
        req = dict(ch, base=self.state["base"])
        if clock is not None:
            self.set_clock(clock, then=lambda: self.set_boot(req))
        else:
            self.set_boot(req)

    def ask_clock(self, clock):
        w = ui.Warning(self.look, self, "Startup and Recovery", "Change how the hardware clock keeps time?",
                       CLOCK_WHY, points=[
                           ("Hardware clock in local time: another OS then shows the right time with no change there."
                            if clock else "Hardware clock in UTC: another OS needs the registry file "
                            "(RealTimeIsUniversal=1), or its clock is off by your time zone's hours."),
                           "Linux shows the same time either way; the hardware clock is written from it now.",
                           "You are asked for your password (timedated)."],
                       go="Change", name="clockWarning")
        if not self.app.run(w, modal=True):
            return
        self.set_clock(clock, then=self.finish)

    def set_clock(self, local, then):
        self.busy(True, "Waiting for your permission to change the hardware clock mode...")

        def done(_r, e):
            self.busy(False)
            if e is not None:
                if getattr(e, "kind", "") == "Dismissed":
                    self.status.setText(NOT_ASKED)
                    return
                self.app.message("Startup and Recovery", "The clock mode was not changed.", "error", parent=self,
                                 detail=getattr(e, "message", str(e)))
                return
            self.clock = dict(self.clock or {}, LocalRTC=bool(local))
            self.show_clock()
            self.app.log_change("clock", [], [], [])
            if not local:
                # UTC: the window stays open, its "Save registry file..." button is the next step (it closed
                # here before, with the reminder pointing at a button that was gone)
                self.stay = True
                self.app.message("Startup and Recovery", "The hardware clock now keeps UTC.\n\nSave the "
                                 "registry file (the button in this dialog) and import it in the other OS, or its clock "
                                 "is off after the next switch.", "info", parent=self)
            then()
        ui.Job(lambda: self.app.timedated.set_local_rtc(local), done, "clock", owner=self)

    def finish(self, reread=False):
        """After a change: close, or (the clock went to UTC) stay open with the .reg button ready (OK then
        closes); reread: the boot menu changed too, so it is read again as the new starting point."""
        if not self.stay:
            self.accept()
            return
        self.status.setText(UTC_NOW)
        self.reg_btn.setFocus()
        if reread and self.state is not None:
            ui.Job(self.app.helper.boot_state, self.loaded, "boot", owner=self)

    def set_boot(self, req):
        self.busy(True)

        def done(r, e):
            self.busy(False)
            if e is not None:
                if getattr(e, "kind", "") == "Dismissed":
                    self.status.setText(NOT_ASKED)
                    return
                self.app.message("Startup and Recovery", "The boot menu was not changed.",
                                 "error", parent=self, detail=getattr(e, "message", str(e)))
                return
            gone = [x for x in r["entries_before"] if x not in r["entries_after"]]
            new = [x for x in r["entries_after"] if x not in r["entries_before"]]
            text = "The boot menu was rebuilt."
            if gone or new:
                text += "\n\n" + "\n".join(["Now in the menu: " + x for x in new] + ["No longer in the menu: " + x
                                                                                     for x in gone])
            self.app.log_change("boot", [], [], [])
            self.app.message("Startup and Recovery", text, "info", parent=self if self.stay else self.parent(),
                             mono=r.get("diff") or None)
            self.finish(reread=True)
        ui.Job(lambda: self.app.helper.set_boot(req), done, "set-boot", owner=self)

    def busy(self, on, text="Waiting for your permission, then update-grub runs (it can take a minute)..."):
        for b in self.strip.buttons.values():
            b.setEnabled(not on)
        if not on:
            self.sync_ok()
            ui.gate(self.strip.buttons["preview"], None if self.state is not None else "")
        self.status.setText(text if on else (self.reason or ""))
