"""Password hashes made in this process with libxcrypt (ctypes), yescrypt like /etc/login.defs
(ENCRYPT_METHOD YESCRYPT). Python 3.14 has no `crypt` module.

The plain password goes into a ctypes buffer that is overwritten right after hashing; it is never
put in an argv, the environment, a file or a log. Honest limit: Python keeps its own str copy
(a QLineEdit's text) until the garbage collector frees it; the dialogs clear their fields at once.

    h = make_hash("secret")          # "$y$j9T$…"
    verify("secret", h)              # True (tests only)
"""

import ctypes
import ctypes.util
import threading

_LIB = None
_LOCK = threading.Lock()
CRYPT_DATA_SIZE = 32768          # sizeof(struct crypt_data) in libxcrypt
PREFIX = b"$y$"


class HashError(Exception):
    pass


def _lib():
    global _LIB
    if _LIB is None:
        name = ctypes.util.find_library("crypt") or "libcrypt.so.1"
        lib = ctypes.CDLL(name, use_errno=True)
        lib.crypt_gensalt_rn.restype = ctypes.c_char_p
        lib.crypt_gensalt_rn.argtypes = [ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p, ctypes.c_int,
                                         ctypes.c_char_p, ctypes.c_int]
        lib.crypt_rn.restype = ctypes.c_char_p
        lib.crypt_rn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int]
        _LIB = lib
    return _LIB


def _wipe(buf):
    ctypes.memset(ctypes.addressof(buf), 0, ctypes.sizeof(buf))


def make_hash(password, prefix=PREFIX):
    if password is None or password == "":
        raise HashError("an empty password has no hash: use 'no password' instead")
    raw = password.encode("utf-8") if isinstance(password, str) else bytes(password)
    if b"\0" in raw:
        raise HashError("a password can't contain a NUL character")
    lib = _lib()
    phrase = ctypes.create_string_buffer(raw, len(raw) + 1)
    salt = ctypes.create_string_buffer(256)
    data = ctypes.create_string_buffer(CRYPT_DATA_SIZE)
    try:
        with _LOCK:
            s = lib.crypt_gensalt_rn(prefix, 0, None, 0, salt, ctypes.sizeof(salt))
            if not s:
                raise HashError("libxcrypt could not make a salt (errno %d)" % ctypes.get_errno())
            h = lib.crypt_rn(phrase, salt, data, CRYPT_DATA_SIZE)
            if not h or not h.startswith(prefix):
                raise HashError("libxcrypt could not hash the password (errno %d)" % ctypes.get_errno())
            return h.decode("ascii")
    finally:
        _wipe(phrase)
        _wipe(data)
        raw = None


def verify(password, hashed):
    """Tests only: does `password` give `hashed`?"""
    lib = _lib()
    raw = password.encode("utf-8")
    phrase = ctypes.create_string_buffer(raw, len(raw) + 1)
    data = ctypes.create_string_buffer(CRYPT_DATA_SIZE)
    try:
        h = lib.crypt_rn(phrase, hashed.encode("ascii"), data, CRYPT_DATA_SIZE)
        return bool(h) and h.decode("ascii") == hashed
    finally:
        _wipe(phrase)
        _wipe(data)


def describe(hashed):
    """For logs and test records: never the hash itself, only its method."""
    if not hashed:
        return "(none)"
    return {"$y$": "yescrypt", "$6$": "sha512crypt", "$5$": "sha256crypt"}.get(hashed[:3], "hash") + " hash"
