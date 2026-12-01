"""Boot the ISO in QEMU with no display at all (README section 10).

The VM's screen is read with QMP `screendump` into the run's folder, the serial console goes
to a file, the network is off (or user-mode only), disks are throwaway files in build/vm, and
the VM is stopped by its own pid. Nothing reaches the host's screen or input.
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import time

from . import config, live, paths, runner

OVMF = {
    "uefi": ("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_VARS_4M.fd"),
    "secureboot": ("/usr/share/OVMF/OVMF_CODE_4M.secboot.fd", "/usr/share/OVMF/OVMF_VARS_4M.ms.fd"),
}
GPU = {"std": ["-vga", "std"], "virtio": ["-vga", "none", "-device", "virtio-vga"],
       "qxl": ["-vga", "qxl"]}


class QMP:
    def __init__(self, path, timeout=30, proc=None):
        end = time.time() + timeout
        while True:
            if proc is not None and proc.poll() is not None:
                raise runner.BuildError("QEMU exited at start (exit %s): see its log" % proc.returncode)
            try:
                self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.s.connect(path)
                break
            except OSError:
                if time.time() > end:
                    raise runner.BuildError("QMP socket did not come up")
                time.sleep(0.2)
        self.f = self.s.makefile("rwb")
        self._read()                                   # greeting
        self.cmd("qmp_capabilities")

    def _read(self):
        while True:
            line = self.f.readline()
            if not line:
                raise runner.BuildError("QMP closed")
            msg = json.loads(line)
            if "event" not in msg:
                return msg

    def cmd(self, name, **args):
        self.f.write(json.dumps({"execute": name, "arguments": args}).encode() + b"\n")
        self.f.flush()
        return self._read()

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


def _run_dir(name, fresh=True):
    d = paths.sub("vm", name)
    if fresh:
        runner.remove_tree(d)
    os.makedirs(d, exist_ok=True)
    return d


def boot(v, firmware="uefi", seconds=150, gpu="std", size="1920x1080", direct=False, name=None,
         shots=None, memory=4096, extra_args=(), keys=(), clicks=(), disk_gb=0, from_disk=False,
         reuse_disk=False, iso=None, net="none"):
    """DISK_GB > 0 adds a fresh throwaway disk (build/vm/<name>/disk.qcow2); FROM_DISK boots that
    disk of an earlier run (same NAME, firmware variables kept) without the ISO; REUSE_DISK boots
    the ISO with that disk attached (inspection runs). ISO overrides the default build/out ISO path;
    NET is 'none' (default) or 'user' (slirp user-mode networking)."""
    iso = iso or paths.sub("out", config.iso_name(v))
    if not from_disk and not os.path.isfile(iso):
        raise runner.BuildError("no ISO yet: %s" % iso)
    if net not in ("none", "user"):
        raise runner.BuildError("unknown qemu net mode: %r" % net)
    name = name or "%s-%s-%s%s" % (v["variant"], firmware, gpu, "-direct" if direct else "")
    d = _run_dir(name, fresh=not (from_disk or reuse_disk))
    disk = os.path.join(d, "disk.qcow2")
    if disk_gb and not from_disk:
        runner.run(["qemu-img", "create", "-q", "-f", "qcow2", disk, "%dG" % disk_gb],
                   runner.log_path("qemu-" + name))
    if from_disk and not os.path.isfile(disk):
        raise runner.BuildError("no installed disk in %s" % d)
    qmp_path = os.path.join(d, "qmp.sock")
    if os.path.lexists(qmp_path):
        os.unlink(qmp_path)                            # a stale socket from an earlier run
    tag = "disk-" if from_disk else ("inspect-" if reuse_disk else "")
    serial = os.path.join(d, tag + "serial.log")
    w, h = (int(x) for x in size.split("x"))
    nic_args = ["-nic", "none"] if net == "none" else ["-nic", "user,model=virtio-net-pci"]
    args = ["qemu-system-x86_64", "-name", "nfua-iso-test", "-nodefaults",
            "-machine", "q35,accel=kvm" + (",smm=on" if firmware == "secureboot" else ""),
            "-cpu", "host", "-smp", "4", "-m", str(memory),
            "-display", "none", "-qmp", "unix:%s,server=on,wait=off" % qmp_path,
            "-serial", "file:%s" % serial] + nic_args + [
            "-device", "qemu-xhci", "-device", "usb-tablet", "-device", "usb-kbd"] + GPU[gpu]
    if not from_disk:
        args += ["-drive", "file=%s,media=cdrom,readonly=on,if=none,id=cd0" % iso,
                 "-device", "ide-cd,drive=cd0,bootindex=0"]
    if os.path.isfile(disk):
        args += ["-drive", "file=%s,if=none,id=hd0,discard=unmap" % disk,
                 "-device", "virtio-blk-pci,drive=hd0,bootindex=%d" % (0 if from_disk else 1)]
    if gpu == "std":
        args += ["-global", "VGA.xres=%d" % w, "-global", "VGA.yres=%d" % h]
    if firmware in OVMF:
        code, vars_src = OVMF[firmware]
        vars_copy = os.path.join(d, "vars.fd")
        if not ((from_disk or reuse_disk) and os.path.isfile(vars_copy)):
            shutil.copyfile(vars_src, vars_copy)
        args += ["-drive", "if=pflash,format=raw,readonly=on,file=%s" % code,
                 "-drive", "if=pflash,format=raw,file=%s" % vars_copy]
        if firmware == "secureboot":
            args += ["-global", "driver=cfi.pflash01,property=secure,value=on"]
    if direct:
        b = live.boot_dir(v)
        ver = sorted(n[8:] for n in os.listdir(b) if n.startswith("vmlinuz-"))[-1]
        args += ["-kernel", os.path.join(b, "vmlinuz-" + ver), "-initrd", os.path.join(b, "initrd.img-" + ver),
                 "-append", "boot=casper console=ttyS0,115200 systemd.show_status=1 ---"]
    args += list(extra_args)
    shots = sorted(shots or {10, 30, 60, 100, seconds})
    log = runner.log_path("qemu-" + name)
    with open(log, "w") as lf:
        lf.write("$ %s\n" % " ".join(args))
        lf.flush()
        proc = subprocess.Popen(args, env=runner.clean_env(), stdin=subprocess.DEVNULL, stdout=lf,
                                stderr=lf, start_new_session=True)
    res = {"name": name, "folder": d, "shots": [], "ok": False}
    qmp = None
    try:
        qmp = QMP(qmp_path, proc=proc)
        t0 = time.time()
        # one timeline: a screenshot between two keys/clicks is taken at its own time (inputs first at a tie)
        events = sorted([(at, 0, combo) for at, combo in keys] +
                        [(at, 0.5, pos) for at, pos in clicks] +
                        [(at, 1, None) for at in shots],
                        key=lambda e: (e[0], e[1]))
        for at, kind, combo in events:
            _wait_until(t0 + at, proc)
            if kind == 0:                              # (seconds, [qcodes]) into the VM only
                qmp.cmd("send-key", keys=[{"type": "qcode", "data": k} for k in combo])
                continue
            if kind == 0.5:                            # (seconds, (x, y)) absolute usb-tablet left click
                px, py = combo
                ax = max(0, min(32767, round(px * 32767 / max(1, w - 1))))
                ay = max(0, min(32767, round(py * 32767 / max(1, h - 1))))
                qmp.cmd("input-send-event", events=[
                    {"type": "abs", "data": {"axis": "x", "value": ax}},
                    {"type": "abs", "data": {"axis": "y", "value": ay}},
                ])
                qmp.cmd("input-send-event", events=[{"type": "btn", "data": {"down": True, "button": "left"}}])
                time.sleep(0.05)
                qmp.cmd("input-send-event", events=[{"type": "btn", "data": {"down": False, "button": "left"}}])
                continue
            if proc.poll() is not None:
                break
            png = os.path.join(d, "%sshot-%03d.png" % (tag, at))
            r = qmp.cmd("screendump", filename=png, format="png")
            if "error" in r:
                res.setdefault("errors", []).append(r["error"].get("desc"))
            elif os.path.exists(png):
                res["shots"].append(png)
        res["ok"] = proc.poll() is None and bool(res["shots"])
        res["exit"] = proc.poll()
    finally:
        if qmp:
            try:
                qmp.cmd("quit")
            except runner.BuildError:
                pass
            qmp.close()
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            os.kill(proc.pid, signal.SIGKILL)          # by pid, never by name
            proc.wait(5)
    with open(serial, "rb") as f:
        res["serial_tail"] = f.read()[-3000:].decode("utf-8", "replace")
    return res


QCODE = {" ": "spc", "=": "equal", "-": "minus", ".": "dot", ",": "comma", "/": "slash", "_": ("shift", "minus"),
         # the rest of a US keyboard (the VM's layout): commands typed into a terminal in the tests
         "'": "apostrophe", '"': ("shift", "apostrophe"), ";": "semicolon", ":": ("shift", "semicolon"),
         ">": ("shift", "dot"), "<": ("shift", "comma"), "|": ("shift", "backslash"), "\\": "backslash",
         "[": "bracket_left", "]": "bracket_right", "{": ("shift", "bracket_left"), "}": ("shift", "bracket_right"),
         "`": "grave_accent", "~": ("shift", "grave_accent"), "!": ("shift", "1"), "@": ("shift", "2"),
         "#": ("shift", "3"), "$": ("shift", "4"), "%": ("shift", "5"), "^": ("shift", "6"), "&": ("shift", "7"),
         "*": ("shift", "8"), "(": ("shift", "9"), ")": ("shift", "0"), "+": ("shift", "equal"),
         "?": ("shift", "slash")}


def text_keys(text):
    """QMP key lists that type TEXT (letters, digits, a few signs)."""
    out = []
    for ch in text:
        if ch.isalpha() and ch.isupper():
            out.append(["shift", ch.lower()])
        elif ch.isalnum():
            out.append([ch])
        else:
            q = QCODE[ch]
            out.append(list(q) if isinstance(q, tuple) else [q])
    return out


def grub_serial_edit(at=4.0, extra=""):
    """Keys that open the first boot entry in GRUB's editor, append a serial console (and EXTRA
    kernel arguments) to its linux line and boot it: (seconds, [qcodes]) pairs, into the VM only."""
    # the editor shows: setparams line, a blank line, set gfxpayload, linux, initrd
    seq = [["e"], ["down"], ["down"], ["down"], ["end"]] + \
        text_keys(" console=ttyS0,115200 loglevel=6" + extra) + [["ctrl", "x"]]
    return [(at + 0.4 * i, k) for i, k in enumerate(seq)]


def _wait_until(t, proc):
    while time.time() < t and proc.poll() is None:
        time.sleep(0.2)
