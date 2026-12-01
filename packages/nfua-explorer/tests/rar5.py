"""A stored-method RAR5 writer from bytes (no rar program exists on this system and none is
installed for tests).  Format: https://www.rarlab.com/technote.htm (RAR 5.0 archive format)."""
import struct, zlib
SIG = b'Rar!\x1a\x07\x01\x00'
def vint(n):
    out = bytearray()
    while True:
        b = n & 0x7f; n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n: return bytes(out)
def block(body, data=b''):
    """header CRC32, header size, body (type, flags, ...); CRC covers size + body"""
    head = vint(len(body)) + body
    return struct.pack('<I', zlib.crc32(head)) + head + data
def file_block(name, data=b'', is_dir=False, mtime=1700000000, method=0, extra=b'', crc=None):
    nm = name.encode('utf-8')
    flags = 0x02 | (0x01 if extra else 0)                  # data area present (+ extra area)
    fflags = (0x01 if is_dir else 0) | 0x02 | (0 if is_dir else 0x04)      # dir, unix mtime, CRC32
    body = vint(2) + vint(flags) + (vint(len(extra)) if extra else b'') + vint(len(data))
    body += vint(fflags) + vint(len(data)) + vint(0o40755 if is_dir else 0o100644) + struct.pack('<I', mtime)
    if not is_dir: body += struct.pack('<I', zlib.crc32(data) if crc is None else crc)
    body += vint(method << 7) + vint(1) + vint(len(nm)) + nm + extra      # compression info, host OS unix, name
    return block(body, data)
def archive(items, **kw):
    """items: [(name, bytes or None for a folder)]"""
    out = SIG + block(vint(1) + vint(0) + vint(0))                         # main archive header
    for name, data in items:
        out += file_block(name, data or b'', is_dir=data is None, **kw)
    return out + block(vint(5) + vint(0) + vint(0))                       # end of archive
