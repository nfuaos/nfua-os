"""Exit 1 when a PNG screenshot is one flat colour (a VM that shows nothing). Standard library
only: decodes the PNG's rows with zlib and counts distinct pixel values in a sample."""
import struct
import sys
import zlib


def pixels(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, w = 8, b"", 0
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + n
    raw = zlib.decompress(idat)
    bpp = {2: 3, 6: 4}.get(ctype, 3)
    stride = w * bpp + 1
    return raw, stride, bpp


def main(path):
    raw, stride, bpp = pixels(path)
    seen = set()
    for row in range(0, len(raw) // stride, 7):
        line = raw[row * stride + 1:(row + 1) * stride]      # filtered bytes are enough to tell
        seen.update(line[i:i + bpp] for i in range(0, len(line), bpp * 13))
        if len(seen) > 8:
            return 0
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else 1)
