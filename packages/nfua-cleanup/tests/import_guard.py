"""H-31 guard: the library folder ($NFUA_COMMON, put on sys.path by install.py and run.py) must hold no importable
`install` module, and `import install` must give this repo's own install.py even with the library FIRST on
sys.path (library 0.2.31 and older had an install.py at its root that shadowed it; 0.2.32 renamed it
install-library.py). Run with python3 -I: argv[1] = the library folder."""
import importlib.machinery
import os
import sys

lib = os.path.realpath(sys.argv[1])
repo = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
bad = 0
spec = importlib.machinery.PathFinder.find_spec("install", [lib])
if spec is not None:
    print("FAIL the library folder %s has an importable install module: %s" % (lib, spec.origin))
    bad += 1
sys.path[:0] = [lib, repo]
import install  # noqa: E402
if os.path.realpath(install.__file__) != os.path.join(repo, "install.py"):
    print("FAIL import install with the library first gives %s, not this repo's install.py" % install.__file__)
    bad += 1
if not hasattr(install, "helper") or install.APP != "nfua-cleanup":
    print("FAIL the imported install module is not Disk Cleanup's")
    bad += 1
sys.exit(1 if bad else 0)
