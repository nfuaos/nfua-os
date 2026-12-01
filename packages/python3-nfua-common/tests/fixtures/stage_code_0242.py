"""Frozen copy of `installer.Stage.code()` of nfua_common 0.2.42 (installer.py at 381a573), test data of
tests/test_packaging.py: 0.2.43 must stage the same files except a worktree's .git file and the
top-level packaging/ folder. Takes the Stage as its first argument."""
import os

CODE_SKIP = (".git", "__pycache__", "tests", ".claude", "scratch", "node_modules", ".pytest_cache")
CODE_SKIP_GLOBS = ("*.md", "*.orig", "*.rej", "*~", ".gitignore", ".gitattributes")


def code(self, source=None, name=None, skip=CODE_SKIP, skip_suffix=("-dev",), skip_globs=CODE_SKIP_GLOBS,
         extra_skip=()):
    import fnmatch
    src = os.path.realpath(source or self.here)
    dest = self.app_dir(name)
    skip_all = tuple(skip) + tuple(x for x in extra_skip if "/" not in x)
    skip_rel = {os.path.normpath(x) for x in extra_skip if "/" in x}
    for d, dirs, names in os.walk(src):
        rel_d = os.path.relpath(d, src)
        dirs[:] = sorted(x for x in dirs if x not in skip_all and not x.endswith(skip_suffix)
                         and os.path.normpath(os.path.join(rel_d, x)) not in skip_rel)
        for n in sorted(names):
            if n.endswith((".pyc", ".pyo")) or any(fnmatch.fnmatch(n, g) for g in skip_globs):
                continue
            p = os.path.join(d, n)
            if not os.path.isfile(p):
                continue
            rel = os.path.relpath(p, src)
            if os.path.normpath(rel) in skip_rel:
                continue
            mode = 0o755 if os.access(p, os.X_OK) else 0o644
            self.file(os.path.join(dest, rel), p, mode)
    return dest
