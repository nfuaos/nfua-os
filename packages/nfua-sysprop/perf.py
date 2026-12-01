"""Performance Options: Visual Effects (only the switches that exist on this desktop; the rest
greyed with the reason; the window compositor is never switched on), Advanced (processor
scheduling greyed, Virtual memory read-only), Data Execution Prevention (read-only)."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QListWidget, QListWidgetItem, QRadioButton,
                             QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QGridLayout, QLineEdit)

from nfua_common import brand
from nfua_common import fmt

import sysbus
import sysinfo
import ui

COMPOSITOR = "Needs the window compositor, which stays off on this PC."
NO_ANIM = "The shell apps have no animation to switch."
EFFECTS = (
    ("anim_controls", "Animate controls and elements inside windows", NO_ANIM),
    ("anim_windows", "Animate windows when minimizing and maximizing", COMPOSITOR),
    ("anim_taskbar", "Animations in the taskbar", NO_ANIM),
    ("peek", "Enable Peek", COMPOSITOR),
    ("fade_menus", "Fade or slide menus into view", NO_ANIM),
    ("fade_tips", "Fade or slide ToolTips into view", NO_ANIM),
    ("fade_items", "Fade out menu items after clicking", NO_ANIM),
    ("taskbar_thumbs", "Save taskbar thumbnail previews", "The taskbar shows no thumbnail previews to save."),
    ("pointer_shadow", "Show shadows under mouse pointer", COMPOSITOR),
    ("window_shadow", "Show shadows under windows", COMPOSITOR),
    ("thumbnails", "Show thumbnails instead of icons", None),
    ("rubber_band", "Show translucent selection rectangle", "The Explorer and the desktop always draw it the same way."),
    ("drag_contents", "Show window contents while dragging", None),
    ("combo_slide", "Slide open combo boxes", NO_ANIM),
    ("font_smoothing", "Smooth edges of screen fonts", None),
    ("smooth_scroll", "Smooth-scroll list boxes", "Scrolling is set by the shell's scroll driver (Mouse settings)."),
    ("icon_shadows", "Use drop shadows for icon labels on the desktop", None),
)
REAL_WHERE = {"thumbnails": "the desktop (nfua-desktop thumbnails)",
              "drag_contents": "the window manager (xfwm4 box_move / box_resize)",
              "font_smoothing": "the shell-wide font smoothing (nfua-fonts); off is your own choice",
              "icon_shadows": "the desktop (nfua-desktop label.shadow)"}
PRESETS = {"appearance": {"thumbnails": True, "drag_contents": True, "font_smoothing": True, "icon_shadows": True},
           "performance": {"thumbnails": False, "drag_contents": False, "font_smoothing": False, "icon_shadows": False},
           "auto": {"thumbnails": True, "drag_contents": True, "icon_shadows": True}}


class Performance(ui.Base):
    def __init__(self, look, parent, app):
        super().__init__(look, parent, "Performance Options", "performance",
                         (("ok", "OK"), ("cancel", "Cancel"), ("apply", "&Apply")))
        self.app = app
        self.gate = sysbus.gate()
        self.mit_state = None
        self.tabs = QTabWidget()
        self.tabs.setObjectName("perfTabs")
        self.bl.addWidget(self.tabs, 1)
        self.tabs.addTab(self.build_effects(), "Visual Effects")
        self.tabs.addTab(self.build_advanced(), "Advanced")
        self.tabs.addTab(self.build_dep(), "Data Execution Prevention")
        self.tabs.addTab(self.build_mitigations(), "CPU Mitigations")
        self.strip.buttons["ok"].clicked.connect(lambda: self.apply(close=True))
        self.strip.buttons["apply"].clicked.connect(lambda: self.apply(close=False))
        self.setMinimumWidth(look.px(420))
        self.load()

    def build_effects(self):
        px = self.look.px
        w = QWidget()
        w.setObjectName("tabPage")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(5))
        lay.addWidget(ui.label("Select the settings you want to use for the appearance and performance of " + brand.OS_NAME + " on "
                               "this computer.", wrap=True))
        self.radios = QButtonGroup(self)
        for key, text in (("auto", "&Let " + brand.OS_NAME + " choose what's best for my computer"),
                          ("appearance", "Adjust for &best appearance"),
                          ("performance", "Adjust for best &performance"), ("custom", "&Custom:")):
            r = QRadioButton(text)
            r.setObjectName("preset_" + key)
            r.setProperty("key", key)
            self.radios.addButton(r)
            lay.addWidget(r)
            r.clicked.connect(lambda _c=False, k=key: self.preset(k))
        self.list = QListWidget()
        self.list.setObjectName("effects")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.setMinimumHeight(px(17) * len(EFFECTS) + px(8))
        self.items = {}
        for key, text, why in EFFECTS:
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, key)
            it.setFlags(Qt.ItemFlag.ItemIsUserCheckable | (Qt.ItemFlag.ItemIsEnabled if why is None
                                                           else Qt.ItemFlag.NoItemFlags))
            it.setCheckState(Qt.CheckState.Unchecked)
            it.setToolTip(why or ("Changes " + REAL_WHERE[key]))
            self.list.addItem(it)
            self.items[key] = it
        self.list.itemChanged.connect(self.item_changed)
        lay.addWidget(self.list, 1)
        self.effects_note = ui.label("Greyed: there is nothing on this desktop for it to switch (point at one to see "
                                     "why). The window compositor stays off.", "dim", wrap=True)
        lay.addWidget(self.effects_note)
        return w

    def build_advanced(self):
        px = self.look.px
        w = QWidget()
        w.setObjectName("tabPage")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        g, gl = ui.group(self.look, "Processor scheduling")
        gl.addWidget(ui.label("Choose how to allocate processor resources.", wrap=True))
        gl.addWidget(ui.label("Adjust for best performance of:"))
        why = "Linux has no such switch: its scheduler treats programs and services the same way."
        a = ui.greyed(QRadioButton("P&rograms"), why)
        a.setChecked(True)
        gl.addWidget(a)
        gl.addWidget(ui.greyed(QRadioButton("Bac&kground services"), why))
        lay.addWidget(g)
        g, gl = ui.group(self.look, "Virtual memory")
        gl.addWidget(ui.label("A paging file is an area on the hard disk that " + brand.OS_NAME + " uses as if it were RAM.",
                              wrap=True))
        self.vm_total = ui.label("", "vmTotal")
        gl.addWidget(self.vm_total)
        b = ui.button(self.look, "&Change...", "btn_vm")
        b.clicked.connect(self.open_vm)
        gl.addWidget(b, 0, Qt.AlignmentFlag.AlignRight)
        lay.addWidget(g)
        lay.addStretch(1)
        return w

    def build_dep(self):
        px = self.look.px
        w = QWidget()
        w.setObjectName("tabPage")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.addWidget(ui.label("Data Execution Prevention (DEP) helps protect against damage from viruses and other "
                               "security threats.", wrap=True))
        why = "Linux always enforces it for every program; there is nothing to choose."
        a = ui.greyed(QRadioButton("&Turn on DEP for essential " + brand.OS_NAME + " programs and services only"), why)
        gl = a
        lay.addWidget(gl)
        b = ui.greyed(QRadioButton("Turn on DEP for all programs and services e&xcept those I select:"), why)
        b.setChecked(True)
        lay.addWidget(b)
        lay.addStretch(1)
        nx = "nx" in (sysinfo.read("/proc/cpuinfo").split("flags", 1)[-1].split("\n", 1)[0].split())
        lay.addWidget(ui.label("Your computer's processor supports hardware-based DEP (the NX bit), and Linux uses "
                               "it for all programs." if nx else "The NX bit was not found in /proc/cpuinfo.",
                               "dim", wrap=True))
        return w

    def build_mitigations(self):
        px = self.look.px
        w = QWidget()
        w.setObjectName("tabPage")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(px(10), px(10), px(10), px(10))
        lay.setSpacing(px(6))
        g, gl = ui.group(self.look, "CPU security mitigations status")
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(10))
        self.mit_cur = ui.label("", "mitCurrent", select=True)
        self.mit_next = ui.label("", "mitNext", select=True)
        grid.addWidget(ui.label("Current boot:"), 0, 0)
        grid.addWidget(self.mit_cur, 0, 1)
        grid.addWidget(ui.label("Next boot:"), 1, 0)
        grid.addWidget(self.mit_next, 1, 1)
        grid.setColumnStretch(1, 1)
        gl.addLayout(grid)
        self.mit_ext_note = ui.label("", "dim", wrap=True)
        self.mit_ext_note.setObjectName("mitExtNote")
        gl.addWidget(self.mit_ext_note)
        lay.addWidget(g)

        g2, gl2 = ui.group(self.look, "Boot policy (/etc/default/grub.d/60-nfua-mitigations.cfg)")
        self.mit_group = QButtonGroup(self)
        self.mit_on = QRadioButton("On — Safe &Default (recommended)")
        self.mit_on.setObjectName("mit_on")
        self.mit_off = QRadioButton("Off — &Max Performance (mitigations=off)")
        self.mit_off.setObjectName("mit_off")
        for b in (self.mit_on, self.mit_off):
            self.mit_group.addButton(b)
            gl2.addWidget(b)
            b.clicked.connect(self.update_apply)
        self.mit_disclosure = ui.label(
            "Trade-off disclosure: Disabling CPU mitigations stops hardware and kernel protections against "
            "speculative-execution and side-channel leaks (such as Spectre and Meltdown). Keep On for everyday use "
            "and untrusted code; Off can improve CPU throughput in offline games and benchmarks. Changes require a "
            "reboot and an administrator password, and write/remove only 60-nfua-mitigations.cfg with an automatic "
            "backup in /var/backups/nfua-sysprop/.", "dim", wrap=True)
        gl2.addWidget(self.mit_disclosure)
        lay.addWidget(g2)

        self.mit_summary = ui.label("", "dim", wrap=True)
        self.mit_summary.setObjectName("mitSummary")
        lay.addWidget(self.mit_summary)
        self.mit_tree = QTreeWidget()
        self.mit_tree.setObjectName("mitVulns")
        self.mit_tree.setColumnCount(2)
        self.mit_tree.setHeaderLabels(["Vulnerability", "Status"])
        self.mit_tree.setRootIsDecorated(False)
        self.mit_tree.setFixedHeight(px(76))
        self.mit_tree.setColumnWidth(0, px(130))
        lay.addWidget(self.mit_tree)
        lay.addStretch(1)
        return w

    # ---- state
    def load(self):
        self.swap = sysinfo.swaps()
        self.vm_total.setText("Total paging file size for all drives:   %s" % fmt.size(self.swap["total"]))
        self.state0 = sysinfo.effects()
        self.list.blockSignals(True)
        for key, it in self.items.items():
            v = self.state0.get(key)
            if key in REAL_WHERE:
                if v is None:
                    it.setFlags(Qt.ItemFlag.ItemIsUserCheckable)
                    it.setToolTip("Not readable now (%s is not installed or did not answer)." % REAL_WHERE[key])
                elif self.gate:
                    it.setFlags(Qt.ItemFlag.ItemIsUserCheckable)
                    it.setToolTip(self.gate)
                it.setCheckState(Qt.CheckState.Checked if v else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self.pick_radio()
        if self.gate:
            for b in self.radios.buttons():
                b.setEnabled(False)
                b.setToolTip(self.gate)
        self._load_mitigations()
        self.update_apply()

    def _load_mitigations(self):
        self.mit_state = sysinfo.mitigations()
        ms = self.mit_state
        self.mit_cur.setText(ms.get("current_label", "Unknown"))
        nxt = ms.get("next_label", "Unknown")
        if ms.get("pending_reboot"):
            nxt += " (pending reboot)"
        self.mit_next.setText(nxt)
        ext = ms.get("external_off") or []
        if ext:
            self.mit_ext_note.setText("Note: mitigations=off is also set outside NFUA in: " + ", ".join(ext))
            self.mit_ext_note.setVisible(True)
        else:
            self.mit_ext_note.setVisible(False)
        self.mit_group.setExclusive(False)
        want_on = bool(ms.get("next_boot", True))
        self.mit_on.setChecked(want_on)
        self.mit_off.setChecked(not want_on)
        self.mit_group.setExclusive(True)
        reason = self.gate or (None if ms.get("helper_installed") else ms.get("gate") or sysbus.INSTALL_HINT)
        for b in (self.mit_on, self.mit_off):
            ui.gate(b, reason)
        s = ms.get("summary") or {}
        self.mit_summary.setText("Kernel CPU status (/sys/devices/system/cpu/vulnerabilities): %d entries "
                                 "(%d mitigated, %d vulnerable, %d not affected)" % (
                                     s.get("total", 0), s.get("mitigated", 0), s.get("vulnerable", 0),
                                     s.get("not_affected", 0)))
        self.mit_tree.clear()
        for row in ms.get("vulnerabilities") or []:
            it = QTreeWidgetItem([row["name"], row["status"]])
            it.setToolTip(1, row["status"])
            self.mit_tree.addTopLevelItem(it)

    def mitigations_changed(self):
        if not self.mit_state:
            return False
        want_on = self.mit_on.isChecked()
        return want_on != bool(self.mit_state.get("next_boot", True))

    def now(self):
        return {k: self.items[k].checkState() == Qt.CheckState.Checked for k in REAL_WHERE
                if self.state0.get(k) is not None}

    def pick_radio(self):
        now = self.now()
        key = "custom"
        for k in ("auto", "appearance", "performance"):
            if all(now.get(n) == v for n, v in PRESETS[k].items() if n in now):
                key = k
                break
        for b in self.radios.buttons():
            b.setChecked(b.property("key") == key)

    def preset(self, key):
        if key == "custom":
            return
        self.list.blockSignals(True)
        for n, v in PRESETS[key].items():
            if self.state0.get(n) is not None:
                self.items[n].setCheckState(Qt.CheckState.Checked if v else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self.update_apply()

    def item_changed(self, *_):
        for b in self.radios.buttons():
            b.setChecked(b.property("key") == "custom")
        self.update_apply()

    def changes(self):
        return {k: v for k, v in self.now().items() if v != self.state0.get(k)}

    def update_apply(self):
        self.strip.buttons["apply"].setEnabled((bool(self.changes()) or self.mitigations_changed()) and not self.gate)

    def apply(self, close):
        ch = self.changes()
        mit_ch = self.mitigations_changed()
        if (not ch and not mit_ch) or self.gate:
            if close:
                self.accept()
            return
        bad = []
        if ch:
            res = sysinfo.set_effects(ch)
            bad = [(k, e) for k, e in res if e]
            self.app.log_change("effects", sorted(ch), [], [])
            if bad:
                self.app.message("Performance Options", "Some settings were not changed:\n\n" + "\n".join(
                    "%s: %s" % (dict((k, t) for k, t, _w in EFFECTS)[k], e) for k, e in bad), "error", parent=self)
        mit_ok = True
        need_reboot = False
        if mit_ch:
            want_on = self.mit_on.isChecked()
            head = "Enable CPU security mitigations (Safe Default)?" if want_on else "Disable CPU security mitigations (mitigations=off)?"
            msg = ("CPU speculative-execution mitigations will be restored to their safe defaults at the next boot."
                   if want_on else
                   "Disabling mitigations removes speculative-execution protections (Spectre, Meltdown, side-channel flaws) "
                   "to maximize CPU speed. Never run untrusted code in this mode.")
            pts = [
                ("Writes /etc/default/grub.d/60-nfua-mitigations.cfg" if not want_on
                 else "Removes /etc/default/grub.d/60-nfua-mitigations.cfg")
                + " (never edits /etc/default/grub directly).",
                "Creates an atomic backup under /var/backups/nfua-sysprop/ and runs update-grub (auto-rollback on error).",
                "Requires administrator authentication and a computer restart to take effect.",
            ]
            w = ui.Warning(self.look, self, "CPU Security Mitigations", head, msg, points=pts,
                           go="Change", name="mitigationsWarning")
            if self.app.run(w, modal=True):
                try:
                    out = self.app.helper.set_mitigations(want_on, self.mit_state["base"])
                    self.app.log_change("mitigations", [], ["60-nfua-mitigations.cfg"] if not want_on else [],
                                        ["60-nfua-mitigations.cfg"] if want_on else [])
                    need_reboot = bool(out.get("changed"))
                except sysbus.ServiceError as e:
                    mit_ok = False
                    self.app.service_error("CPU Security Mitigations", "Could not change CPU mitigations.", e, parent=self)
            else:
                mit_ok = False
        self.load()
        if need_reboot:
            self.app.ask_restart(self)
        if close and not bad and mit_ok:
            self.accept()

    def open_vm(self):
        d = VirtualMemory(self.look, self, self.swap)
        self.app.run(d, modal=True)


class VirtualMemory(ui.Base):
    """Virtual Memory dialog, read-only: the swap areas as paging files."""

    def __init__(self, look, parent, swap):
        super().__init__(look, parent, "Virtual Memory", "virtualMemory")
        px = look.px
        why = "Swap is tuned by hand (zram 16 GB + /swapfile 512 MB, notes/system-tuning.md); it is shown here, not " \
              "changed."
        c = ui.greyed(QCheckBox("&Automatically manage paging file size for all drives"), why)
        self.bl.addWidget(c)
        g, gl = ui.group(look, "Paging file size for each drive")
        t = QTreeWidget()
        t.setObjectName("swapTable")
        t.setColumnCount(2)
        t.setHeaderLabels(["Drive [Volume Label]", "Paging File Size (MB)"])
        t.setRootIsDecorated(False)
        t.setFixedHeight(px(80))
        t.setColumnWidth(0, px(240))
        for a in swap["areas"]:
            it = QTreeWidgetItem([a["label"], "%d (priority %d)" % (a["size"] // (1024 * 1024), a["priority"])])
            it.setToolTip(0, a.get("detail", ""))
            t.addTopLevelItem(it)
        gl.addWidget(t)
        grid = QGridLayout()
        grid.addWidget(ui.label("Selected drive:"), 0, 0)
        grid.addWidget(ui.label(swap["areas"][0]["label"] if swap["areas"] else "-"), 0, 1)
        gl.addLayout(grid)
        for text in ("&Custom size:", "&System managed size", "&No paging file"):
            gl.addWidget(ui.greyed(QRadioButton(text), why))
        row = QGridLayout()
        for i, text in enumerate(("I&nitial size (MB):", "Ma&ximum size (MB):")):
            field = ui.greyed(QLineEdit(""), why)
            row.addWidget(ui.buddy(ui.label(text), field), i, 0)
            row.addWidget(field, i, 1)
        gl.addLayout(row)
        gl.addWidget(ui.greyed(ui.button(look, "&Set", "btn_set"), why), 0, Qt.AlignmentFlag.AlignRight)
        self.bl.addWidget(g)
        g, gl = ui.group(look, "Total paging file size for all drives")
        sc = swap["sysctl"]
        for a, b in (("Minimum allowed:", "0 MB"), ("Recommended:", "%d MB" % (swap["ram"] // (1024 * 1024) // 4)),
                     ("Currently allocated:", "%d MB" % (swap["total"] // (1024 * 1024))),
                     ("Swappiness / page-cluster:", "%s / %s" % (sc.get("swappiness"), sc.get("page-cluster")))):
            r = QGridLayout()
            r.addWidget(ui.label(a), 0, 0)
            r.addWidget(ui.label(b, select=True), 0, 1)
            r.setColumnStretch(1, 1)
            gl.addLayout(r)
        self.bl.addWidget(g)
        self.bl.addWidget(ui.label(why, "dim", wrap=True))
        self.strip.buttons["ok"].clicked.connect(self.accept)
        self.setMinimumWidth(px(400))
