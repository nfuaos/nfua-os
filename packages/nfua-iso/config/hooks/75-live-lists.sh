#!/bin/sh
# The exact packages the installer removes: the live-only list plus what only they needed
# (computed here once, never a blind autoremove on the user's machine). Fails if the list
# would touch any package of the system lists.
. "$NFUA_ISO_CONFIG/hooks/guard.inc"
lists="$NFUA_ISO_CONFIG/packages"
live="$(sed -e 's/#.*//' "$lists/live-only.list" | xargs)"
out="$root/usr/share/nfua-live/remove-packages.list"
# shellcheck disable=SC2086
chroot "$root" apt-get -s -o Debug::NoLocking=1 --autoremove purge $live | sed -nE 's/^Purg ([^ ]+).*/\1/p' | sed 's/:amd64$//' | sort > "$out"
for p in $live; do grep -qx "$p" "$out" || { echo "75-live-lists: $p missing from the removal list" >&2; exit 1; }; done
for f in "$lists"/*.list; do
    case "$(basename "$f")" in live-only.list|never.list|m1-placeholder.list) continue ;; esac
    for p in $(sed -e 's/#.*//' "$f"); do
        if grep -qx "$p" "$out"; then echo "75-live-lists: would remove system package $p" >&2; exit 1; fi
    done
done
echo "75-live-lists: $(wc -l < "$out") packages leave with the live session"
