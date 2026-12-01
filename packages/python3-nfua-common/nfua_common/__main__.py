"""`python3 -m nfua_common` / the `nfua_common` launcher: what is installed and where.

    nfua_common                 version, folder, modules
    nfua_common --version
    nfua_common --where         the folder apps put on sys.path
    nfua_common --test [part]   run tests/all.sh (hidden screen / offscreen only)
    nfua_common --hidden ...    same as testing/hidden.py ...
    nfua_common --region [NAME] the regional format in force (or of locale NAME) as JSON, with samples
"""
import os
import subprocess
import sys

import nfua_common
from nfua_common import legacy

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(nfua_common.__file__)))


def main(argv):
    if argv[:1] == ["--version"]:
        print(nfua_common.__version__)
    elif argv[:1] == ["--where"]:
        print(ROOT)
    elif argv[:1] == ["--test"]:
        return subprocess.call(["bash", os.path.join(ROOT, "tests", "all.sh")] + argv[1:])
    elif argv[:1] == ["--hidden"]:
        return subprocess.call([sys.executable, os.path.join(ROOT, "nfua_common", "testing", "hidden.py")] + argv[1:])
    elif argv[:1] == ["--region"]:
        import json
        from nfua_common import fmt
        r = fmt.Region(argv[1], argv[1]) if len(argv) > 1 else fmt.current()
        d = r.describe()
        if len(argv) == 1:
            d.update(file=fmt.region_file(), pinned=bool(legacy.getenv(fmt.ENV_PIN)))
        t = 1794665109 if len(argv) > 2 and argv[2] == "--fixed" else None
        d["samples"] = {"num": r.num(1234567.891), "size": r.size(1213486160), "percent": r.percent(45.25, 1),
                        "date": r.date(t), "date_long": r.date(t, True), "time": r.time(t), "time_long": r.time(t, True)}
        print(json.dumps(d, ensure_ascii=False, indent=1))
    elif not argv:
        print("nfua_common %s (API %d)\n%s" % (nfua_common.__version__, nfua_common.API, ROOT))
        pkg = os.path.join(ROOT, "nfua_common")
        for sub in ("", "qt", "gtk", "testing"):
            names = sorted(f[:-3] for f in os.listdir(os.path.join(pkg, sub)) if f.endswith(".py") and not f.startswith("__"))
            print("  %-9s %s" % ((sub or "neutral") + ":", ", ".join(names)))
    else:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
