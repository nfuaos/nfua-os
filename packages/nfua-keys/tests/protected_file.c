/* The package build's protected list (NFUA_KEYS_PROTECTED_FILE, set by install.py --system): built by
 * tests/system_stage.py with that define naming a stand-in list, run with no NFUA_COMMON and a HOME
 * without the library. Prints "<protected_name() result> <list in use>". No X server. */
#define TEST
#include <X11/X.h>
#include "../nfua-keys.c"

int main(int argc, char **argv)
{
    int r = protected_name(argc > 1 ? argv[1] : "");
    printf("%d %s\n", r, prot_source);
    return 0;
}
