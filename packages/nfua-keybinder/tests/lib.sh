# Sourced by the suite's bash files: finds the library like nfua_keybinder/lib.py ($NFUA_COMMON,
# else <home>/Claude/nfua-common, else the folder next to this repo that holds nfua_common; until
# the live switch renames the library folder, the last one is what a run finds) and loads the
# harness functions. Exports NFUA_COMMON so every step uses the same copy.
_kb_repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
if [ -z "${NFUA_COMMON:-}" ] || [ ! -f "$NFUA_COMMON/nfua_common/testing/hidden.sh" ]; then
    NFUA_COMMON=$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common
    if [ ! -f "$NFUA_COMMON/nfua_common/testing/hidden.sh" ]; then
        NFUA_COMMON=""
        for _kb_d in "$(dirname "$_kb_repo")"/*/; do
            case "$_kb_d" in *-dev/) continue;; esac
            [ -f "$_kb_d/nfua_common/testing/hidden.sh" ] && { NFUA_COMMON=${_kb_d%/}; break; }
        done
    fi
fi
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh" || { echo "FAIL harness not found (NFUA_COMMON=$NFUA_COMMON)"; echo "0 passed, 1 failed"; exit 1; }
