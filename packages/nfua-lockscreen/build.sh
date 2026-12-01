#!/bin/sh
# Builds auth/auth_nfua (needs only gcc + libc). Each build writes its own temp file
# (auth/auth_nfua.new.<pid>) and renames it over auth/auth_nfua only after a good build: the rename
# is atomic, so builds that run at the same time (the daemon's rebuild-if-stale at its start, a
# lock's, the test suite's) never leave a partial or broken module; a failed build keeps the old one.
set -e
cd "$(dirname "$(realpath "$0")")"
tmp="auth/auth_nfua.new.$$"
trap 'rm -f "$tmp"' EXIT
trap 'exit 1' HUP INT TERM
gcc -std=c11 -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fPIE -pie \
    -Wl,-z,relro,-z,now -o "$tmp" auth/auth_nfua.c
mv -f "$tmp" auth/auth_nfua
echo "built auth/auth_nfua"
