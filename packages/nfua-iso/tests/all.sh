#!/bin/bash
# Fast suite (no downloads, no VMs): pipeline checks + the leak gate's self-check.
# Everything is written into a throwaway build folder inside the test's own temp folder.
set -u
here="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d "${TMPDIR:-/tmp}/nfua-iso-test.XXXXXX")" || exit 1
cleanup() { python3 -I -c 'import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)' "$work"; }
trap cleanup EXIT
NFUA_ISO_BUILD="$work" python3 -I "$here/tests/unit.py" 2>&1
