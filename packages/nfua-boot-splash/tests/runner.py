"""unittest with the harness's lines: "PASS <test>" / "FAIL <test>  (why)" per test, then "N passed, M failed"."""
import sys
import unittest


class Result(unittest.TestResult):
    def addSuccess(self, test):
        super().addSuccess(test)
        print("PASS " + test.id().split(".", 1)[-1])

    def _fail(self, test, err):
        why = self._exc_info_to_string(err, test).strip().splitlines()
        print("FAIL %s  (%s)" % (test.id().split(".", 1)[-1], why[-1][:400] if why else ""))
        print("\n".join("    " + l for l in why[-12:]))

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._fail(test, err)

    def addError(self, test, err):
        super().addError(test, err)
        self._fail(test, err)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        print("SKIP %s  (%s)" % (test.id().split(".", 1)[-1], reason))


def run():
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"])
    res = Result()
    suite.run(res)
    bad = len(res.failures) + len(res.errors)
    print("%d passed, %d failed" % (res.testsRun - bad - len(res.skipped), bad))
    return 1 if bad else 0
