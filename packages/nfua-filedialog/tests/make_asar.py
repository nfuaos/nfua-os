#!/usr/bin/env python3
"""Pack a folder into an Electron .asar (the plain format: size pickle, header pickle with the
JSON file table, then the files). argv: FOLDER OUT.asar. Used to run tests/electron_app in a
COPY of an Electron runtime whose fuse OnlyLoadAppFromAsar is on."""
import json, os, struct, sys

src, out = sys.argv[1], sys.argv[2]
files, blobs, offset = {}, [], 0
for name in sorted(os.listdir(src)):
    data = open(os.path.join(src, name), "rb").read()
    files[name] = {"size": len(data), "offset": str(offset)}
    blobs.append(data)
    offset += len(data)
header = json.dumps({"files": files}, separators=(",", ":")).encode()
pad = (4 - len(header) % 4) % 4
header_pickle = struct.pack("<II", 4 + len(header) + pad, len(header)) + header + b"\0" * pad
size_pickle = struct.pack("<II", 4, len(header_pickle))
with open(out, "wb") as f:
    f.write(size_pickle + header_pickle + b"".join(blobs))
print(out, os.path.getsize(out))
