"""Corpus test: every file opens with the right encoding/EOL and saves back byte for byte,
in the core and through the real window (offscreen).  Also runs on an NTFS drive.

    QT_QPA_PLATFORM=offscreen python3 tests/test_corpus.py [--no-big] [--no-ntfs]
"""

import glob, os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C
import textio as T

FAIL = []


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
        print("FAIL:", msg)


def core_roundtrip(files, label):
    t0 = time.perf_counter()
    for path, enc, eol in files:
        data = open(path, "rb").read()
        r = T.load_file(path)
        name = os.path.basename(path)
        if enc is not None:
            check(r.enc.key == enc, f"{label} {name}: detected {r.enc.key}, expected {enc}")
        else:
            check(r.detection.binary, f"{label} {name}: binary file not flagged ({r.detection})")
        if eol is not None:
            check(r.buffer.default_eol == eol, f"{label} {name}: EOL {r.buffer.default_eol!r}, expected {eol!r}")
        check(r.lossless and not r.fallback, f"{label} {name}: not lossless")
        out = b"".join(T.encoded_pieces(r.buffer, r.enc))
        check(out == data, f"{label} {name}: encoded bytes differ")
        copy = C.fenced(path + ".saved")
        T.save_file(copy, r.buffer, r.enc)
        check(open(copy, "rb").read() == data, f"{label} {name}: saved file differs")
        os.unlink(copy)
        # every forced encoding must also round-trip
        if len(data) < 100000:
            for e in T.ENCODINGS:
                r2 = T.load_file(path, key=e.key)
                out2 = b"".join(T.encoded_pieces(r2.buffer, r2.enc))
                check(out2 == data, f"{label} {name}: forced {e.key} doesn't round-trip")
    print(f"{label}: core round trip of {len(files)} files OK in {time.perf_counter() - t0:.1f}s")


def gui_roundtrip(files, label):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.pop("DISPLAY", None)
    os.environ["NFUA_NOTEPAD_SETTINGS"] = os.path.join(C.SANDBOX, "settings-corpus.json")
    import notepad as N
    import dialogs as D
    from PyQt6.QtWidgets import QApplication
    qa = QApplication.instance() or QApplication(["np"])
    app = N.NotepadApp(qa)
    app.set_style(False)
    # binary prompt: answer "Open Anyway"; everything else must not prompt
    prompts = []
    D.Prompt.ask = lambda self: (prompts.append(self.windowTitle()), 0)[1]
    D.message = lambda *a, **k: prompts.append(("message",) + a[1:])
    t0 = time.perf_counter()
    for path, enc, eol in files:
        data = open(path, "rb").read()
        w = app.new_window(show=False)
        w.resize(800, 500)
        w.show()
        prompts.clear()
        w.open_path(path, confirmed=True)
        while w.loader is not None:
            qa.processEvents()
        qa.processEvents()
        name = os.path.basename(path)
        if enc is None:
            check(len(prompts) == 1, f"{label} {name}: binary prompt count {prompts}")
        else:
            check(not prompts, f"{label} {name}: unexpected prompt {prompts}")
        is_log = name == "dot_log.txt"
        check(w.ed.is_modified() == is_log, f"{label} {name}: modified={w.ed.is_modified()} after open")
        check(w.windowTitle() == ("*" if is_log else "") + name + " - Notepad", f"{label} {name}: title {w.windowTitle()}")
        if not is_log:
            w.ed.viewport().repaint()
            w.ed.set_cursor(w.ed.doc_end())
            w.ed.viewport().repaint()
            ok = w.file_save()
            check(ok, f"{label} {name}: save failed")
            check(open(path, "rb").read() == data, f"{label} {name}: GUI save changed the bytes")
        else:
            text = w.ed.buf.full_text()
            check(text.startswith(".LOG\r\nentry one\r\n") and text.endswith("\r\n") and text.count("\r\n") == 4,
                  f"{label} .LOG entry wrong: {text!r}")
            w.ed.undo()
            check(not w.ed.is_modified(), f"{label} .LOG undo not clean")
        w.ed.clean_idx = w.ed.undo_idx
        w.close()
        qa.processEvents()
    print(f"{label}: window open/save of {len(files)} files OK in {time.perf_counter() - t0:.1f}s")


def main():
    big = "--no-big" not in sys.argv
    d = C.fresh_dir("corpus")
    files = C.corpus(d, big=big)
    print(f"corpus: {len(files)} files in {d}")
    core_roundtrip(files, "local")
    gui_roundtrip([f for f in files if os.path.getsize(f[0]) < 50 << 20 or True], "local-gui")
    if "--no-ntfs" not in sys.argv:
        ntfs = None
        for m in sorted(glob.glob(os.path.join("/run/media", os.environ.get("USER", ""), "*"))):
            if os.path.ismount(m) and os.access(m, os.W_OK):
                ntfs = m
                break
        if ntfs:
            nd = os.path.join(ntfs, f".nfua-notepad-test-{os.getpid()}")
            C.add_root(nd)
            os.makedirs(C.fenced(nd))
            try:
                nfiles = C.corpus(nd, big=False)
                core_roundtrip(nfiles, "ntfs")
                gui_roundtrip(nfiles, "ntfs-gui")
                # read-only folder on NTFS (the read-only attribute): save in place
                p = os.path.join(nd, "ro-folder")
                os.makedirs(p)
                f = C.write(os.path.join(p, "a.txt"), b"one\r\ntwo\r\n")
                os.chmod(p, 0o555)
                try:
                    r = T.load_file(f)
                    r.buffer.replace((0, 0), (0, 3), "ONE")
                    T.save_file(f, r.buffer, r.enc)
                    check(open(f, "rb").read() == b"ONE\r\ntwo\r\n", "ntfs read-only folder save")
                finally:
                    os.chmod(p, 0o755)
                print("ntfs: read-only folder save OK")
            finally:
                shutil.rmtree(C.fenced(nd))
        else:
            print("ntfs: no writable NTFS drive mounted, skipped")
    shutil.rmtree(C.fenced(d))
    print("FAILURES:" if FAIL else "ALL CORPUS TESTS PASSED", len(FAIL) if FAIL else "")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
