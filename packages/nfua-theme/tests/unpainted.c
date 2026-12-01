/* tests/unpainted MODE X Y W H: an unpainted Xlib test window (background_pixmap = None,
 * bit_gravity = NorthWestGravity) for zero-compositor fullscreen clear regression tests
 * (hidden test displays :100 and up only). MODE: "normal" or "fullscreen". Prints "ready <wid>". */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/Xatom.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    const char *d = getenv("DISPLAY");
    if (!d || d[0] != ':' || atoi(d + 1) < 100) {
        fprintf(stderr, "unpainted: hidden displays :100 and up only\n");
        return 2;
    }
    if (argc < 6) {
        fprintf(stderr, "usage: unpainted normal|fullscreen X Y W H\n");
        return 2;
    }
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy) return 1;
    Window root = DefaultRootWindow(dpy);
    XSetWindowAttributes swa;
    swa.bit_gravity = NorthWestGravity;
    Window w = XCreateWindow(dpy, root, atoi(argv[2]), atoi(argv[3]),
                             (unsigned int)atoi(argv[4]), (unsigned int)atoi(argv[5]),
                             0, CopyFromParent, InputOutput, CopyFromParent,
                             CWBitGravity, &swa);
    XStoreName(dpy, w, argv[1]);
    XClassHint ch = { argv[1], "unpainted" };
    XSetClassHint(dpy, w, &ch);
    XSizeHints sh = { .flags = USPosition | USSize, .x = atoi(argv[2]), .y = atoi(argv[3]),
                      .width = atoi(argv[4]), .height = atoi(argv[5]) };
    XSetWMNormalHints(dpy, w, &sh);
    if (strcmp(argv[1], "fullscreen") == 0) {
        Atom state = XInternAtom(dpy, "_NET_WM_STATE", False);
        Atom fs = XInternAtom(dpy, "_NET_WM_STATE_FULLSCREEN", False);
        XChangeProperty(dpy, w, state, XA_ATOM, 32, PropModeReplace, (unsigned char *)&fs, 1);
    }
    XMapWindow(dpy, w);
    XSync(dpy, False);
    printf("ready %lu\n", w);
    fflush(stdout);
    XEvent ev;
    for (;;) XNextEvent(dpy, &ev);
}
