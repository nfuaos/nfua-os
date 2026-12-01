/* tests/gatewin.c: X11 test client for tests/fullscreen.sh (Perf P0-2).
 * Commands on stdin, answering "ok" (or "win <id>") after each:
 *   create X Y W H [normal|borderless|desktop|dock]
 *   fullscreen WID 0|1
 *   maximize WID 0|1
 *   activate WID
 *   moveresize WID X Y W H
 *   fixed WID 0|1 [W H]
 *   motif WID 0|1
 *   destroy WID
 *   quit
 * Build: cc -O2 -o gatewin tests/gatewin.c -lX11 */
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static Display *dpy;
static Window root;
static Atom A_STATE, A_FULL, A_MAXH, A_MAXV, A_ACTIVE, A_TYPE, A_DESKTOP, A_DOCK, A_MOTIF, A_MR;

static void send_root(Window w, Atom msg, long a, long b, long c, long d, long e) {
    XEvent ev = {0};
    ev.xclient.type = ClientMessage; ev.xclient.window = w;
    ev.xclient.message_type = msg; ev.xclient.format = 32;
    ev.xclient.data.l[0] = a; ev.xclient.data.l[1] = b; ev.xclient.data.l[2] = c;
    ev.xclient.data.l[3] = d; ev.xclient.data.l[4] = e;
    XSendEvent(dpy, root, False, SubstructureRedirectMask | SubstructureNotifyMask, &ev);
}

static void set_motif(Window w, long dec) {
    unsigned long m[5] = { 2, 0, (unsigned long)dec, 0, 0 };
    XChangeProperty(dpy, w, A_MOTIF, A_MOTIF, 32, PropModeReplace, (unsigned char *)m, 5);
}

int main(void) {
    const char *dn = getenv("DISPLAY"), *c = dn ? strrchr(dn, ':') : NULL;
    if (!c || atoi(c + 1) < 100) { fprintf(stderr, "gatewin: refusing display %s\n", dn ? dn : "(none)"); return 2; }
    dpy = XOpenDisplay(NULL);
    if (!dpy) { fprintf(stderr, "gatewin: no display\n"); return 1; }
    root = DefaultRootWindow(dpy);
    A_STATE = XInternAtom(dpy, "_NET_WM_STATE", False);
    A_FULL = XInternAtom(dpy, "_NET_WM_STATE_FULLSCREEN", False);
    A_MAXH = XInternAtom(dpy, "_NET_WM_STATE_MAXIMIZED_HORZ", False);
    A_MAXV = XInternAtom(dpy, "_NET_WM_STATE_MAXIMIZED_VERT", False);
    A_ACTIVE = XInternAtom(dpy, "_NET_ACTIVE_WINDOW", False);
    A_TYPE = XInternAtom(dpy, "_NET_WM_WINDOW_TYPE", False);
    A_DESKTOP = XInternAtom(dpy, "_NET_WM_WINDOW_TYPE_DESKTOP", False);
    A_DOCK = XInternAtom(dpy, "_NET_WM_WINDOW_TYPE_DOCK", False);
    A_MOTIF = XInternAtom(dpy, "_MOTIF_WM_HINTS", False);
    A_MR = XInternAtom(dpy, "_NET_MOVERESIZE_WINDOW", False);
    printf("ready\n"); fflush(stdout);

    char line[256];
    while (fgets(line, sizeof line, stdin)) {
        int x, y, w, h, v;
        unsigned long wid;
        char kind[32] = "normal";
        if (sscanf(line, "create %d %d %d %d %31s", &x, &y, &w, &h, kind) >= 4) {
            Window win = XCreateSimpleWindow(dpy, root, x, y, w, h, 0, 0, WhitePixel(dpy, DefaultScreen(dpy)));
            XStoreName(dpy, win, kind);
            XClassHint ch = { kind, kind }; XSetClassHint(dpy, win, &ch);
            XSizeHints sh = { .flags = PPosition | PSize, .x = x, .y = y, .width = w, .height = h };
            XSetWMNormalHints(dpy, win, &sh);
            if (!strcmp(kind, "borderless")) set_motif(win, 0);
            else if (!strcmp(kind, "desktop")) XChangeProperty(dpy, win, A_TYPE, XA_ATOM, 32, PropModeReplace, (unsigned char *)&A_DESKTOP, 1);
            else if (!strcmp(kind, "dock")) XChangeProperty(dpy, win, A_TYPE, XA_ATOM, 32, PropModeReplace, (unsigned char *)&A_DOCK, 1);
            XMapWindow(dpy, win);
            XSync(dpy, False);
            printf("win %lu\n", win); fflush(stdout);
            continue;
        } else if (sscanf(line, "fullscreen %lu %d", &wid, &v) == 2) {
            send_root((Window)wid, A_STATE, v ? 1 : 0, (long)A_FULL, 0, 1, 0);
        } else if (sscanf(line, "maximize %lu %d", &wid, &v) == 2) {
            send_root((Window)wid, A_STATE, v ? 1 : 0, (long)A_MAXH, (long)A_MAXV, 1, 0);
        } else if (sscanf(line, "activate %lu", &wid) == 1) {
            send_root((Window)wid, A_ACTIVE, 2, CurrentTime, 0, 0, 0);
        } else if (sscanf(line, "moveresize %lu %d %d %d %d", &wid, &x, &y, &w, &h) == 5) {
            send_root((Window)wid, A_MR, NorthWestGravity | (0xf << 8) | (2 << 12), x, y, w, h);
        } else if (sscanf(line, "fixed %lu %d %d %d", &wid, &v, &w, &h) >= 2) {
            XSizeHints sh = {0};
            if (v) { sh.flags = PMinSize | PMaxSize; sh.min_width = sh.max_width = w; sh.min_height = sh.max_height = h; }
            else { sh.flags = PMinSize | PMaxSize; sh.min_width = 100; sh.min_height = 100; sh.max_width = 8000; sh.max_height = 8000; }
            XSetWMNormalHints(dpy, (Window)wid, &sh);
        } else if (sscanf(line, "motif %lu %d", &wid, &v) == 2) {
            set_motif((Window)wid, v);
        } else if (sscanf(line, "destroy %lu", &wid) == 1) {
            XDestroyWindow(dpy, (Window)wid);
        } else if (!strncmp(line, "quit", 4)) {
            break;
        }
        XSync(dpy, False);
        printf("ok\n"); fflush(stdout);
    }
    XCloseDisplay(dpy);
    return 0;
}
