"""System -> Performance & Gaming Latency async widgets (M-106 CPU Mitigations, Memory/ZRAM, Performance Index)."""
import glob
import json
import os
import re
import shlex
import subprocess

from PyQt6 import sip
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QLabel, QMessageBox, QPushButton, QRadioButton, QVBoxLayout, QWidget,
)

from nfua_common import fmt
import store

_threads = set()


def _root_path(path):
    r = os.environ.get("NFUA_SETTINGS_ROOT") or ""
    return os.path.join(r, path.lstrip("/")) if r else path


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _is_regular(path):
    try:
        return (os.lstat(path).st_mode & 0o170000) == 0o100000
    except OSError:
        return False


def _strip_sh_comment(line):
    in_sq = in_dq = esc = False
    for i, ch in enumerate(line):
        if esc:
            esc = False
            continue
        if not in_sq and ch == "\\":
            esc = True
            continue
        if not in_dq and ch == "'":
            in_sq = not in_sq
            continue
        if not in_sq and ch == '"':
            in_dq = not in_dq
            continue
        if not in_sq and not in_dq and ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def _split_tokens(text):
    try:
        return shlex.split(text or "", comments=False)
    except ValueError:
        return (text or "").split()


def _parse_mitigations_cmdline(text):
    """Last-token-wins parser for mitigations=... in kernel/GRUB cmdlines."""
    tok = None
    for part in _split_tokens(text):
        if part.startswith("mitigations="):
            tok = part
    val = tok.split("=", 1)[1].strip().lower() if tok else ""
    return val != "off", tok


def _parse_grub_file(text):
    vals = {}
    for raw in text.splitlines():
        line = _strip_sh_comment(raw)
        m = re.match(r"^\s*(GRUB_[A-Z0-9_]+)=(.*)$", line)
        if not m:
            continue
        w = _split_tokens(m.group(2))
        vals[m.group(1)] = w[0] if w else ""
    return vals


def _source_grub_cmdlines(default_grub_path, grub_d_dir, exclude_path=None):
    env = {"GRUB_CMDLINE_LINUX": "", "GRUB_CMDLINE_LINUX_DEFAULT": ""}
    off_sources = []
    files = []
    if _is_regular(default_grub_path):
        files.append(default_grub_path)
    if os.path.isdir(grub_d_dir):
        for f in sorted(glob.glob(os.path.join(grub_d_dir, "*.cfg"))):
            if exclude_path and os.path.abspath(f) == os.path.abspath(exclude_path):
                continue
            if _is_regular(f):
                files.append(f)
    for fp in files:
        vals = _parse_grub_file(_read_text(fp))
        for key in ("GRUB_CMDLINE_LINUX", "GRUB_CMDLINE_LINUX_DEFAULT"):
            if key in vals:
                expanded = re.sub(
                    r"\$\{(GRUB_[A-Z0-9_]+)\}|\$(GRUB_[A-Z0-9_]+)\b",
                    lambda m: env.get(m.group(1) or m.group(2), ""),
                    vals[key],
                )
                env[key] = expanded
                if not _parse_mitigations_cmdline(expanded)[0] and fp not in off_sources:
                    off_sources.append(fp)
    combined = " ".join(p for p in (env["GRUB_CMDLINE_LINUX"], env["GRUB_CMDLINE_LINUX_DEFAULT"]) if p.strip())
    return combined, off_sources


def read_mitigations_local():
    """Read-only fallback when nfua-sysprop is not installed or unavailable."""
    cmdline = _read_text(_root_path("/proc/cmdline")).strip()
    current_on, _ = _parse_mitigations_cmdline(cmdline)
    dg = _root_path("/etc/default/grub")
    gd = _root_path("/etc/default/grub.d")
    managed = os.path.join(gd, "60-nfua-mitigations.cfg")
    combined_all, _ = _source_grub_cmdlines(dg, gd)
    next_on, _ = _parse_mitigations_cmdline(combined_all)
    combined_no_m, ext_sources = _source_grub_cmdlines(dg, gd, exclude_path=managed)
    ext_on, _ = _parse_mitigations_cmdline(combined_no_m)
    ext = ext_sources if not ext_on else []
    vulns = []
    counts = {"total": 0, "mitigated": 0, "vulnerable": 0, "not_affected": 0, "unknown": 0}
    vdir = _root_path("/sys/devices/system/cpu/vulnerabilities")
    if os.path.isdir(vdir):
        for n in sorted(os.listdir(vdir)):
            p = os.path.join(vdir, n)
            if not _is_regular(p):
                continue
            txt = _read_text(p).strip()
            low = txt.lower()
            st = ("vulnerable" if low.startswith("vulnerable")
                  else "not_affected" if low.startswith("not affected")
                  else "mitigated" if low.startswith("mitigation:") else "unknown")
            counts["total"] += 1
            counts[st] += 1
            vulns.append({"name": n, "status": txt, "state": st})
    return {
        "current_boot": current_on,
        "current_label": "On — Safe Default" if current_on else "Off — Max Performance",
        "next_boot": next_on,
        "next_label": "On — Safe Default" if next_on else "Off — Max Performance",
        "pending_reboot": current_on != next_on,
        "external_off": ext,
        "summary": counts,
        "vulnerabilities": vulns,
        "helper_installed": False,
        "read_only": True,
        "gate": "nfua-sysprop is not installed",
    }


def query_mitigations():
    """Query nfua-sysprop --mitigations --json, falling back gracefully to sysfs/proc."""
    exe = store.tool("nfua-sysprop")
    if exe:
        rc, out, _err = store.run_split([exe, "--mitigations", "--json"], timeout=8)
        if rc == 0 and out.strip():
            try:
                data = json.loads(out)
                if isinstance(data, dict) and "current_boot" in data:
                    return data
            except ValueError:
                pass
    return read_mitigations_local()


class _FnWorker(QThread):
    finished_fn = pyqtSignal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.finished_fn.emit(self.fn())
        except Exception as e:
            self.finished_fn.emit({"error": str(e)})


class _MitigationsWorker(QThread):
    finished_with = pyqtSignal(int, str, str)

    def __init__(self, argv, parent=None):
        super().__init__(parent)
        self.argv = argv

    def run(self):
        try:
            r = subprocess.run(self.argv, capture_output=True, text=True, timeout=720)
            self.finished_with.emit(r.returncode, r.stdout or "", r.stderr or "")
        except Exception as e:
            self.finished_with.emit(1, "", str(e))


class MitigationsWidget(QWidget):
    """M-106 CPU Security Mitigations async status + full-disclosure toggle via nfua-sysprop."""

    def __init__(self, win=None):
        super().__init__()
        self.win = win
        self.state = None
        self._workers = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(8)
        self.cur_lbl = QLabel("Current boot: reading...")
        self.next_lbl = QLabel("Next boot: reading...")
        self.ext_lbl = QLabel("")
        self.ext_lbl.setObjectName("warn")
        self.ext_lbl.setWordWrap(True)
        self.ext_lbl.hide()
        self.vuln_lbl = QLabel("")
        self.vuln_lbl.setObjectName("dim")
        self.vuln_lbl.setWordWrap(True)
        for w in (self.cur_lbl, self.next_lbl, self.ext_lbl, self.vuln_lbl):
            lay.addWidget(w)

        self.group = QButtonGroup(self)
        self.rad_on = QRadioButton("On — Safe Default (recommended)")
        self.rad_off = QRadioButton("Off — Max Performance (mitigations=off)")
        self.rad_on.setObjectName("mitSafe")
        self.rad_off.setObjectName("mitPerf")
        for b in (self.rad_on, self.rad_off):
            self.group.addButton(b)
            b.setEnabled(False)
            lay.addWidget(b)
            b.clicked.connect(self._update_btn)

        self.disclosure = QLabel(
            "Trade-off disclosure: Speculative-execution mitigations guard against side-channel data leaks "
            "(Spectre, Meltdown, MDS/Retbleed). Keeping mitigations On protects untrusted workloads and browsers; "
            "switching Off writes /etc/default/grub.d/60-nfua-mitigations.cfg (with an atomic backup in "
            "/var/backups/nfua-sysprop/ and update-grub rollback) and requires a reboot and administrator password."
        )
        self.disclosure.setObjectName("dim")
        self.disclosure.setWordWrap(True)
        lay.addWidget(self.disclosure)

        row = QHBoxLayout()
        self.apply_btn = QPushButton("Apply change")
        self.apply_btn.setObjectName("mitApply")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self._apply)
        self.open_btn = QPushButton("Open in System Properties")
        self.open_btn.clicked.connect(self._open_sysprop)
        row.addWidget(self.apply_btn)
        row.addWidget(self.open_btn)
        row.addStretch(1)
        lay.addLayout(row)

        self.msg = QLabel("")
        self.msg.setObjectName("dim")
        self.msg.setWordWrap(True)
        self.msg.hide()
        lay.addWidget(self.msg)
        self.destroyed.connect(self._cleanup_workers)
        self.reload()

    def _cleanup_workers(self):
        for w in list(self._workers):
            if not sip.isdeleted(w) and w.isRunning():
                w.wait(200)
            _threads.discard(w)
        self._workers.clear()

    def reload(self):
        worker = _FnWorker(query_mitigations, self)
        _threads.add(worker)
        self._workers.append(worker)
        worker.finished_fn.connect(lambda data, w=worker: self._query_done(w, data))
        worker.start()

    def _query_done(self, worker, data):
        _threads.discard(worker)
        if worker in self._workers:
            self._workers.remove(worker)
        if sip.isdeleted(self):
            return
        self._apply_state(data)

    def _apply_state(self, s):
        self.state = s
        self.cur_lbl.setText("Current boot: %s" % s.get("current_label", "Unknown"))
        nxt = s.get("next_label", "Unknown")
        if s.get("pending_reboot"):
            nxt += " (pending reboot)"
        self.next_lbl.setText("Next boot: %s" % nxt)
        ext = s.get("external_off") or []
        if ext:
            self.ext_lbl.setText(
                "External override: %s currently forces mitigations=off even if 60-nfua-mitigations.cfg is removed."
                % ", ".join(ext)
            )
            self.ext_lbl.show()
        else:
            self.ext_lbl.hide()
        sm = s.get("summary") or {}
        self.vuln_lbl.setText(
            "Kernel vulnerability report: %d entries (%d mitigated, %d vulnerable, %d not affected)"
            % (sm.get("total", 0), sm.get("mitigated", 0), sm.get("vulnerable", 0), sm.get("not_affected", 0))
        )
        self.group.setExclusive(False)
        want_on = bool(s.get("next_boot", True))
        self.rad_on.setChecked(want_on)
        self.rad_off.setChecked(not want_on)
        self.group.setExclusive(True)
        ro = bool(s.get("read_only")) or not bool(store.tool("nfua-sysprop"))
        for b in (self.rad_on, self.rad_off):
            b.setEnabled(not ro)
            b.setToolTip(s.get("gate") or "" if ro else "")
        if s.get("gate"):
            self.msg.setText(str(s["gate"]))
            self.msg.show()
        self._update_btn()

    def _update_btn(self):
        if not self.state:
            self.apply_btn.setEnabled(False)
            return
        ro = bool(self.state.get("read_only")) or not bool(store.tool("nfua-sysprop"))
        changed = self.rad_on.isChecked() != bool(self.state.get("next_boot", True))
        self.apply_btn.setEnabled(not ro and changed)

    def _apply(self):
        exe = store.tool("nfua-sysprop")
        if not exe or not self.state:
            return
        want_on = self.rad_on.isChecked()
        prompt = ("Enable CPU security mitigations (Safe Default)?" if want_on
                  else "Disable CPU security mitigations (mitigations=off)?\n\n"
                       "This removes hardware/kernel speculative-execution protections to maximize CPU speed. "
                       "An atomic backup will be created under /var/backups/nfua-sysprop/ before running update-grub.")
        ans = QMessageBox.warning(self, "CPU Security Mitigations", prompt,
                                  QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                  QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.apply_btn.setEnabled(False)
        self.msg.setText("Waiting for authorization and update-grub...")
        self.msg.setObjectName("dim")
        self.msg.show()
        worker = _MitigationsWorker([exe, "--set-mitigations", "on" if want_on else "off"], self)
        _threads.add(worker)
        self._workers.append(worker)
        worker.finished_with.connect(lambda rc, out, err, w=worker: self._done(w, rc, out, err))
        worker.start()

    def _done(self, worker, rc, out, err):
        _threads.discard(worker)
        if worker in self._workers:
            self._workers.remove(worker)
        if sip.isdeleted(self):
            return
        if rc == 0:
            self.msg.setObjectName("ok")
            self.msg.setText((out.strip() or "Saved. Reboot required for the change to take effect."))
        else:
            self.msg.setObjectName("err")
            self.msg.setText((err or out).strip() or "Failed to update mitigations.")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)
        self.msg.show()
        self.reload()

    def _open_sysprop(self):
        exe = store.tool("nfua-sysprop")
        if exe:
            from nfua_common import scale
            subprocess.Popen([exe, "--performance"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, env=scale.child_env())


class LatencyReadoutWidget(QWidget):
    """Async readout for Gaming > Performance & Latency (Display Link + CPU Mitigations, zero UI-thread blocking)."""

    def __init__(self, win=None):
        super().__init__()
        self.win = win
        self._workers = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(4)
        self.link_lbl = QLabel("Display cable link health: reading...")
        self.mit_lbl = QLabel("CPU security mitigations: reading...")
        for w in (self.link_lbl, self.mit_lbl):
            w.setObjectName("dim")
            w.setWordWrap(True)
            lay.addWidget(w)
        self.destroyed.connect(self._cleanup)
        self.reload()

    def _cleanup(self):
        for w in list(self._workers):
            if not sip.isdeleted(w) and w.isRunning():
                w.wait(200)
            _threads.discard(w)
        self._workers.clear()

    def reload(self):
        def probe():
            import displaylink
            return {"link": displaylink.inspect(), "mit": query_mitigations()}

        w = _FnWorker(probe, self)
        _threads.add(w)
        self._workers.append(w)
        w.finished_fn.connect(lambda data, wrk=w: self._done(wrk, data))
        w.start()

    def _done(self, worker, data):
        _threads.discard(worker)
        if worker in self._workers:
            self._workers.remove(worker)
        if sip.isdeleted(self):
            return
        lk = data.get("link") or {}
        mit = data.get("mit") or {}
        self.link_lbl.setText("Display cable link health: %s (%s)" % (lk.get("badge", "Unknown"), lk.get("summary", "")))
        self.mit_lbl.setText("CPU security mitigations: Current boot %s · Next boot %s" % (
            mit.get("current_label", "?"), mit.get("next_label", "?")))


def read_memory_zram():
    """Read live RAM, ZRAM compressed swap stats, and vm sysctl tunables cleanly."""
    mem = {}
    for line in _read_text(_root_path("/proc/meminfo")).splitlines():
        m = re.match(r"^([A-Za-z0-9_()]+):\s+(\d+)\s*kB", line)
        if m:
            mem[m.group(1)] = int(m.group(2)) * 1024
    total = mem.get("MemTotal", 0)
    avail = mem.get("MemAvailable", 0)
    used = max(0, total - avail)
    swap_total = mem.get("SwapTotal", 0)
    swap_free = mem.get("SwapFree", 0)
    swap_used = max(0, swap_total - swap_free)

    zram_rows = []
    for stat_p in sorted(glob.glob(_root_path("/sys/block/zram*/mm_stat"))):
        dev = os.path.basename(os.path.dirname(stat_p))
        parts = _read_text(stat_p).split()
        alg_raw = _read_text(_root_path("/sys/block/%s/comp_algorithm" % dev))
        alg_m = re.search(r"\[(\w+)\]", alg_raw)
        alg = alg_m.group(1) if alg_m else (alg_raw.split()[0] if alg_raw else "?")
        disk_b = int(_read_text(_root_path("/sys/block/%s/disksize" % dev)) or 0)
        orig_b = int(parts[0]) if len(parts) >= 1 else 0
        comp_b = int(parts[1]) if len(parts) >= 2 else 0
        mem_used = int(parts[2]) if len(parts) >= 3 else 0
        ratio = (orig_b / comp_b) if comp_b > 0 else None
        zram_rows.append({"dev": dev, "alg": alg, "disk": disk_b, "orig": orig_b, "comp": comp_b,
                          "mem_used": mem_used, "ratio": ratio})

    swappiness = _read_text(_root_path("/proc/sys/vm/swappiness")).strip() or "?"
    page_cluster = _read_text(_root_path("/proc/sys/vm/page-cluster")).strip() or "?"
    return {
        "ram_total": total, "ram_used": used, "ram_avail": avail,
        "swap_total": swap_total, "swap_used": swap_used,
        "zram": zram_rows, "swappiness": swappiness, "page_cluster": page_cluster,
    }


class MemoryZramWidget(QWidget):
    """Live Memory & ZRAM status card on System -> Performance."""

    def __init__(self, win=None):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(6)
        self.ram_lbl = QLabel("")
        self.zram_lbl = QLabel("")
        self.vm_lbl = QLabel("")
        self.vm_lbl.setObjectName("dim")
        for w in (self.ram_lbl, self.zram_lbl, self.vm_lbl):
            w.setWordWrap(True)
            lay.addWidget(w)
        row = QHBoxLayout()
        btn = QPushButton("Refresh")
        btn.clicked.connect(self.reload)
        row.addWidget(btn)
        if store.tool("nfua-sysprop"):
            vm_btn = QPushButton("Virtual Memory & Performance Options")
            from nfua_common import scale
            vm_btn.clicked.connect(lambda: subprocess.Popen(
                [store.tool("nfua-sysprop"), "--performance"], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                env=scale.child_env()))
            row.addWidget(vm_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.reload()

    def reload(self):
        d = read_memory_zram()
        self.ram_lbl.setText("Physical RAM: %s used of %s (%s available)" % (
            fmt.size(d["ram_used"]), fmt.size(d["ram_total"]), fmt.size(d["ram_avail"])))
        if d["zram"]:
            parts = []
            for z in d["zram"]:
                r_txt = "%.2fx" % z["ratio"] if z["ratio"] else "idle"
                parts.append("%s (%s, %s cap): %s data -> %s compressed (%s)" % (
                    z["dev"], z["alg"], fmt.size(z["disk"]), fmt.size(z["orig"]), fmt.size(z["comp"]), r_txt))
            self.zram_lbl.setText("ZRAM compressed swap: " + " | ".join(parts))
        else:
            self.zram_lbl.setText("Swap total: %s used of %s (no active ZRAM device)" % (
                fmt.size(d["swap_used"]), fmt.size(d["swap_total"])))
        self.vm_lbl.setText("Kernel VM tunables: vm.swappiness=%s · vm.page-cluster=%s" % (
            d["swappiness"], d["page_cluster"]))
