"""GObject Introspection setup: locate Vte 2.91 typelib (system or user-local fallback)."""
import os
import pwd

import gi


def _prepend_search_path(repo, directory):
    if hasattr(repo, "prepend_search_path"):
        repo.prepend_search_path(directory)
        return True
    return False


def _extra_gi_dirs():
    dirs = [os.path.join(os.path.expanduser("~"), ".local", "lib", "nfua-terminal", "girepository-1.0")]
    try:
        pw_home = pwd.getpwuid(os.getuid()).pw_dir
        alt = os.path.join(pw_home, ".local", "lib", "nfua-terminal", "girepository-1.0")
        if alt not in dirs:
            dirs.append(alt)
    except KeyError:
        pass
    return [d for d in dirs if os.path.isdir(d)]


def ensure_vte_typelib():
    """Ensure `gi.require_version('Vte', '2.91')` succeeds, falling back to user-local typelib dir."""
    try:
        gi.require_version("Vte", "2.91")
        return True
    except ValueError:
        pass

    extra = _extra_gi_dirs()
    if not extra:
        gi.require_version("Vte", "2.91")
        return True

    for ver in ("3.0", "2.0"):
        try:
            gi.require_version("GIRepository", ver)
            from gi.repository import GIRepository
            repo_cls = GIRepository.Repository
            repo = repo_cls.dup_default() if hasattr(repo_cls, "dup_default") else repo_cls.get_default()
            for d in extra:
                _prepend_search_path(repo, d)
            break
        except (ValueError, ImportError, AttributeError):
            continue

    gi.require_version("Vte", "2.91")
    return True
