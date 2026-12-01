/* fakedriver - test stand-in for the patched X driver, for HIDDEN X servers only (never :0).
 * Xvfb has no libinput driver, so this plays its part: it keeps the property
 * "libinput Scroll Wheel Factor" on the "Xvfb mouse" device and, for every notch, reads the
 * property (as the driver reads its own value at the moment of the event) and sends that many
 * wheel clicks. Words (run in order):
 *   init            create the property with 1.0          remove   delete it (stock driver)
 *   replug          device gone and back: property deleted, hierarchy change, new property 1.0
 *   replug-held=MS  the same, the part after the first hierarchy change MS ms later under a server grab
 *   set=V           somebody else sets the property       get      print the value
 *   notch=N[,RATE[,BTN]]  N notches (BTN 4 up / 5 down), RATE per second (0 = as fast as possible)
 *   kd=CODE ku=CODE key down / up     move=X,Y pointer     sleep=MS */
#include <X11/Xlib.h>
#include <X11/extensions/XInput.h>
#include <X11/extensions/XInput2.h>
#include <X11/extensions/XTest.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static Display *d; static int mouse = -1; static Atom prop, flt;
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
static void nap(double s) { if (s <= 0) return; struct timespec t = {(time_t)s, (long)((s - (long)s) * 1e9)}; nanosleep(&t, NULL); }
static int xerr(Display *dd, XErrorEvent *e) { (void)dd; (void)e; return 0; }
static int get(float *v)
{
    Atom type; int fmt; unsigned long n, left; unsigned char *data = NULL;
    if (XIGetProperty(d, mouse, prop, 0, 1, False, AnyPropertyType, &type, &fmt, &n, &left, &data) != Success || !data) return 0;
    int ok = type == flt && fmt == 32 && n == 1;
    if (ok) memcpy(v, data, 4);
    XFree(data);
    return ok;
}
static void set(float v) { XIChangeProperty(d, mouse, prop, flt, 32, PropModeReplace, (unsigned char *)&v, 1); XSync(d, False); }
int main(int c, char **v)
{
    const char *dn = getenv("DISPLAY");
    if (!dn || !strcmp(dn, ":0") || !strncmp(dn, ":0.", 3)) { fprintf(stderr, "fakedriver: refusing display %s\n", dn ? dn : "(none)"); return 3; }
    d = XOpenDisplay(NULL);
    if (!d) return 3;
    XSetErrorHandler(xerr);
    int nd; XIDeviceInfo *di = XIQueryDevice(d, XIAllDevices, &nd);
    for (int j = 0; j < nd; j++) if (!strcmp(di[j].name, "Xvfb mouse")) mouse = di[j].deviceid;
    XIFreeDeviceInfo(di);
    if (mouse < 0) { fprintf(stderr, "fakedriver: this X server is not Xvfb: refused\n"); return 3; }
    prop = XInternAtom(d, "libinput Scroll Wheel Factor", False); flt = XInternAtom(d, "FLOAT", False);
    for (int i = 1; i < c; i++) {
        char *a = v[i], *eq = strchr(a, '='); const char *arg = eq ? eq + 1 : "";
        if (!strcmp(a, "init")) set(1.0f);
        else if (!strcmp(a, "remove")) { XIDeleteProperty(d, mouse, prop); XSync(d, False); }
        else if (!strcmp(a, "replug") || !strncmp(a, "replug-held=", 12)) {
            /* replug-held=MS: MS ms after the hierarchy change, the rest (device gone again, property back)
               under a server grab, so another client handles the first change while the property is
               missing and everything after it only once the property is back (the order that left a
               re-plug uncounted, 2026-11-27) */
            int held = !strncmp(a, "replug-held=", 12);
            XIDeleteProperty(d, mouse, prop); XSync(d, False);
            XIAddMasterInfo add = {XIAddMaster, "nfuascroll-test", False, True};
            XIChangeHierarchy(d, (XIAnyHierarchyChangeInfo *)&add, 1); XSync(d, False);
            if (held) { nap(atof(arg) / 1000.0); XGrabServer(d); }
            int n2; XIDeviceInfo *d2 = XIQueryDevice(d, XIAllMasterDevices, &n2);
            for (int j = 0; j < n2; j++) if (d2[j].use == XIMasterPointer && !strncmp(d2[j].name, "nfuascroll-test", 15)) {
                XIRemoveMasterInfo rm = {XIRemoveMaster, d2[j].deviceid, XIFloating, 0, 0};
                XIChangeHierarchy(d, (XIAnyHierarchyChangeInfo *)&rm, 1); }
            XIFreeDeviceInfo(d2);
            set(1.0f);
            if (held) { XUngrabServer(d); XSync(d, False); }
        }
        else if (!strncmp(a, "set=", 4)) set((float)atof(arg));
        else if (!strcmp(a, "get")) { float f; if (get(&f)) printf("%g\n", f); else printf("none\n"); fflush(stdout); }
        else if (!strncmp(a, "notch=", 6)) {
            long n = atol(arg); double rate = 0; int btn = 4;
            const char *c1 = strchr(arg, ','); if (c1) { rate = atof(c1 + 1); const char *c2 = strchr(c1 + 1, ','); if (c2) btn = atoi(c2 + 1); }
            double t0 = now();
            for (long k = 0; k < n; k++) {
                float f = 1.0f;
                if (!get(&f)) f = 1.0f;                         /* stock driver: no property, plain wheel */
                int steps = (int)lround(f);
                for (int s = 0; s < steps; s++) { XTestFakeButtonEvent(d, btn, True, CurrentTime); XTestFakeButtonEvent(d, btn, False, CurrentTime); }
                XFlush(d);
                if (rate > 0) nap(t0 + (k + 1) / rate - now());
            }
            XSync(d, False);
        }
        else if (!strncmp(a, "kd=", 3)) { XTestFakeKeyEvent(d, atoi(arg), True, CurrentTime); XSync(d, False); }
        else if (!strncmp(a, "ku=", 3)) { XTestFakeKeyEvent(d, atoi(arg), False, CurrentTime); XSync(d, False); }
        else if (!strncmp(a, "move=", 5)) { int x = atoi(arg); const char *cm = strchr(arg, ','); XTestFakeMotionEvent(d, 0, x, cm ? atoi(cm + 1) : 0, CurrentTime); XSync(d, False); }
        else if (!strncmp(a, "sleep=", 6)) { XSync(d, False); nap(atof(arg) / 1000.0); }
        else if (!strncmp(a, "devbtn=", 7) || !strncmp(a, "devkey=", 7)) {      /* an event from the DEVICE itself, not from XTEST */
            int key = a[3] == 'k';
            int nd2, id = -1; XIDeviceInfo *d2 = XIQueryDevice(d, XIAllDevices, &nd2);
            for (int j = 0; j < nd2; j++) if (!strcmp(d2[j].name, key ? "Xvfb keyboard" : "Xvfb mouse")) id = d2[j].deviceid;
            XIFreeDeviceInfo(d2);
            XDevice *xd = id >= 0 ? XOpenDevice(d, (XID)id) : NULL;
            if (!xd) { printf("nodevice\n"); fflush(stdout); continue; }
            if (key) { XTestFakeDeviceKeyEvent(d, xd, atoi(arg), True, NULL, 0, CurrentTime); XTestFakeDeviceKeyEvent(d, xd, atoi(arg), False, NULL, 0, CurrentTime); }
            else { XTestFakeDeviceButtonEvent(d, xd, atoi(arg), True, NULL, 0, CurrentTime); XTestFakeDeviceButtonEvent(d, xd, atoi(arg), False, NULL, 0, CurrentTime); }
            XSync(d, False); XCloseDevice(d, xd);
        }
        else if (!strncmp(a, "motion=", 7)) { for (long k = 0; k < atol(arg); k++) { XTestFakeRelativeMotionEvent(d, (k & 1) ? 3 : -3, 0, CurrentTime); XFlush(d); } XSync(d, False); }
        else if (!strcmp(a, "grabcheck")) {
            Window win = XCreateSimpleWindow(d, DefaultRootWindow(d), 0, 0, 20, 20, 0, 0, 0);
            XSetWindowAttributes at; at.override_redirect = True; XChangeWindowAttributes(d, win, CWOverrideRedirect, &at);
            XMapWindow(d, win); XSync(d, False);
            int g1 = XGrabKeyboard(d, win, False, GrabModeAsync, GrabModeAsync, CurrentTime);
            int g2 = XGrabPointer(d, win, False, ButtonPressMask, GrabModeAsync, GrabModeAsync, None, None, CurrentTime);
            printf("grab %d %d\n", g1, g2); fflush(stdout);
            XUngrabKeyboard(d, CurrentTime); XUngrabPointer(d, CurrentTime); XDestroyWindow(d, win); XSync(d, False);
        }
        else { fprintf(stderr, "fakedriver: unknown word %s\n", a); return 2; }
    }
    XSync(d, False);
    return 0;
}
