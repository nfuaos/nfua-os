/* keyinject - test tool: fake key / button events on a HIDDEN X server (never :0).
 * Words: dN key N down, uN key N up, mX,Y move the pointer to X,Y, BN button N down, bN button N up, sMS sleep, xN repeat
 * the rest N times, kNAME=CODE put keysym NAME on keycode CODE (keyboard mapping change),
 * h add and remove a master device pair (hierarchy change), g hold a keyboard+pointer grab
 * for the rest of the words. Every event is synced before the next. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/extensions/XInput2.h>
#include <X11/extensions/XTest.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static void nap(long ms) { struct timespec t = {ms / 1000, (ms % 1000) * 1000000L}; nanosleep(&t, NULL); }
static void run(Display *d, char **w, int n)
{
    for (int i = 0; i < n; i++) {
        char *a = w[i]; long v = atol(a + 1);
        switch (a[0]) {
        case 'd': XTestFakeKeyEvent(d, (unsigned)v, True, CurrentTime); break;
        case 'u': XTestFakeKeyEvent(d, (unsigned)v, False, CurrentTime); break;
        case 'm': { int x = 0, y = 0; if (sscanf(a + 1, "%d,%d", &x, &y) != 2) exit(2); XTestFakeMotionEvent(d, -1, x, y, CurrentTime); break; }
        case 'B': XTestFakeButtonEvent(d, (unsigned)v, True, CurrentTime); break;
        case 'b': XTestFakeButtonEvent(d, (unsigned)v, False, CurrentTime); break;
        case 's': XSync(d, False); nap(v); break;
        case 'x': for (long r = 0; r < v; r++) run(d, w + i + 1, n - i - 1); return;
        case 'k': { char *eq = strchr(a, '='); if (!eq) exit(2); *eq = 0; KeySym ks = XStringToKeysym(a + 1);
                    KeySym pair[2] = {ks, ks}; XChangeKeyboardMapping(d, atoi(eq + 1), 2, pair, 1); *eq = '='; break; }
        case 'h': { XIAddMasterInfo add = {XIAddMaster, "nfuakeys-test", False, True};
                    XIChangeHierarchy(d, (XIAnyHierarchyChangeInfo *)&add, 1); XSync(d, False);
                    int nd; XIDeviceInfo *di = XIQueryDevice(d, XIAllMasterDevices, &nd);
                    for (int j = 0; j < nd; j++) if (di[j].use == XIMasterPointer && !strncmp(di[j].name, "nfuakeys-test", 13)) {
                        XIRemoveMasterInfo rm = {XIRemoveMaster, di[j].deviceid, XIFloating, 0, 0};
                        XIChangeHierarchy(d, (XIAnyHierarchyChangeInfo *)&rm, 1); }
                    XIFreeDeviceInfo(di); break; }
        case 'g': { Window win = XCreateSimpleWindow(d, DefaultRootWindow(d), 0, 0, 50, 50, 0, 0, 0);
                    XSetWindowAttributes at; at.override_redirect = True; XChangeWindowAttributes(d, win, CWOverrideRedirect, &at);
                    XMapWindow(d, win); XSync(d, False);
                    int a1 = XGrabKeyboard(d, win, False, GrabModeAsync, GrabModeAsync, CurrentTime);
                    int a2 = XGrabPointer(d, win, False, ButtonPressMask, GrabModeAsync, GrabModeAsync, None, None, CurrentTime);
                    printf("grab %d %d\n", a1, a2); break; }
        default: fprintf(stderr, "keyinject: unknown word %s\n", a); exit(2);
        }
        XSync(d, False);
    }
}
int main(int c, char **v)
{
    const char *dn = getenv("DISPLAY");
    if (!dn || !strcmp(dn, ":0") || !strncmp(dn, ":0.", 3)) { fprintf(stderr, "keyinject: refusing display %s\n", dn ? dn : "(none)"); return 3; }
    Display *d = XOpenDisplay(NULL);
    if (!d) return 3;
    if (!strstr(ServerVendor(d), "X.Org") || XKeysymToKeycode(d, 0) != 0) {}
    int nd; XIDeviceInfo *di = XIQueryDevice(d, XIAllDevices, &nd); int xvfb = 0;
    for (int j = 0; j < nd; j++) if (!strncmp(di[j].name, "Xvfb", 4)) xvfb = 1;
    XIFreeDeviceInfo(di);
    if (!xvfb) { fprintf(stderr, "keyinject: this X server is not Xvfb: refused\n"); return 3; }
    run(d, v + 1, c - 1);
    XSync(d, False);
    return 0;
}
