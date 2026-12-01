"""PASS / FAIL counting with one result line that `nfua-shell --test` can read.

    from nfua_common.testing.check import Checks
    t = Checks("nfua-calc gui")
    t.ok(value == 8, "5 + 3 = 8", detail=value)
    t.eq(got, want, "status has the pid")
    sys.exit(t.finish())            # prints "12 passed, 0 failed"; exit code 0 / 1

Inside the hidden harness the lines are also appended to $W/results, where a wrapping bash
script can count them.
"""

import os
import sys
import traceback


class Checks:
    def __init__(self, name="", out=None):
        self.name, self.out = name, out or sys.stdout
        self.passed = self.failed = 0
        self.failures = []
        w = os.environ.get("W")
        self._file = os.path.join(w, "results") if w and os.path.isdir(w) else None

    def _line(self, text):
        print(text, file=self.out, flush=True)
        if self._file:
            try:
                with open(self._file, "a") as f:
                    f.write(text + "\n")
            except OSError:
                pass

    def ok(self, cond, what, detail=None):
        if cond:
            self.passed += 1
            self._line("PASS %s" % what)
        else:
            self.failed += 1
            self.failures.append(what)
            self._line("FAIL %s%s" % (what, "" if detail is None else "  (%s)" % (str(detail)[:300],)))
        return bool(cond)

    def eq(self, got, want, what, detail=None):
        return self.ok(got == want, what, "got %r, wanted %r%s" % (got, want, "" if detail is None else "; %s" % (detail,)))

    def raises(self, exc, fn, what):
        try:
            fn()
        except exc:
            return self.ok(True, what)
        except Exception as e:
            return self.ok(False, what, "raised %r instead" % e)
        return self.ok(False, what, "nothing raised")

    def section(self, fn, what=None):
        """Run a test function; an exception in it is one failure, not the end of the suite."""
        try:
            fn()
        except Exception:
            self.ok(False, what or getattr(fn, "__name__", "section"),
                    traceback.format_exc().strip().splitlines()[-1])
            traceback.print_exc()

    def finish(self):
        label = (self.name + ": ") if self.name else ""
        print("%s%d passed, %d failed" % (label, self.passed, self.failed), file=self.out, flush=True)
        return 0 if self.failed == 0 else 1
