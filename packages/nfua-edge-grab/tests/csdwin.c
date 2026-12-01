/* tests/csdwin: a stand-in client-side decorated window for the compositor-switch tests (hidden
 * displays :100 and up only).
 *   csdwin MODE X Y W H L R T B [DELAY_MS] [NAME]
 * MODE chrome: like Chromium's BrowserDesktopWindowTreeHostLinux::UpdateFrameHints. The X window
 *   keeps its geometry; while a compositor owns _NET_WM_CM_S<screen> the outer L R T B px are a
 *   transparent shadow margin and _GTK_FRAME_EXTENTS = L R T B, else the property is 0 0 0 0. Also
 *   0 while maximized (both axes) or fullscreen, as Chromium does.
 * MODE chromedel: the same, but the property is deleted instead of set to zeros.
 * MODE gtk: like a GTK3 CSD window: the CONTENT keeps its size, the X window grows / shrinks by the
 *   margin (resize request, north-west gravity: the window manager keeps x, y), extents follow.
 * X Y W H = the visible (content) rectangle wanted at start; the window is created with the margin
 *   around it when a compositor runs. DELAY_MS: wait that long after a compositor change before
 *   reacting (Chromium reacts from its own event loop, a little later). Painting: margin transparent
 *   (ARGB visual) or dark, content solid; nothing else. Prints "ready <window id>" on stdout. */
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/extensions/Xfixes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/select.h>

static Display *dpy; static Window win, root; static Atom CM, EXT, STATE, MAXV, MAXH, FULL;
static int mode_gtk, mode_del, L, R, T, B, comp, maxed, cw, ch; static Visual *vis; static int depth;
static GC gc;

static int has_state(Atom a) {
    Atom type; int fmt; unsigned long n, after; unsigned char *d = NULL; int f = 0;
    if (XGetWindowProperty(dpy, win, STATE, 0, 32, False, XA_ATOM, &type, &fmt, &n, &after, &d) == Success && d) {
        for (unsigned long i = 0; i < n; i++) if (((Atom *)d)[i] == a) f = 1;
        XFree(d);
    }
    return f;
}

static void cur_ext(long e[4]) {
    int on = comp && !maxed;
    e[0] = on ? L : 0; e[1] = on ? R : 0; e[2] = on ? T : 0; e[3] = on ? B : 0;
}

static void paint(void) {
    XWindowAttributes wa; if (!XGetWindowAttributes(dpy, win, &wa)) return;
    long e[4]; cur_ext(e);
    XSetForeground(dpy, gc, depth == 32 ? 0x00000000 : 0x202020);
    XFillRectangle(dpy, win, gc, 0, 0, wa.width, wa.height);
    XSetForeground(dpy, gc, depth == 32 ? 0xff3070c0 : 0x3070c0);
    XFillRectangle(dpy, win, gc, e[0], e[2], wa.width - e[0] - e[1], wa.height - e[2] - e[3]);
    XFlush(dpy);
}

static void apply(void) {
    long e[4]; cur_ext(e);
    if (mode_del && !e[0] && !e[1] && !e[2] && !e[3]) XDeleteProperty(dpy, win, EXT);
    else XChangeProperty(dpy, win, EXT, XA_CARDINAL, 32, PropModeReplace, (unsigned char *)e, 4);
    if (mode_gtk && !maxed) XResizeWindow(dpy, win, cw + e[0] + e[1], ch + e[2] + e[3]);
    paint();
}

int main(int argc, char **argv) {
    if (argc < 10) { fprintf(stderr, "usage: csdwin chrome|chromedel|gtk X Y W H L R T B [DELAY_MS] [NAME]\n"); return 2; }
    const char *d = getenv("DISPLAY");
    if (!d || d[0] != ':' || atoi(d + 1) < 100) { fprintf(stderr, "csdwin: hidden displays :100 and up only\n"); return 2; }
    mode_gtk = !strcmp(argv[1], "gtk"); mode_del = !strcmp(argv[1], "chromedel");
    int x = atoi(argv[2]), y = atoi(argv[3]); cw = atoi(argv[4]); ch = atoi(argv[5]);
    L = atoi(argv[6]); R = atoi(argv[7]); T = atoi(argv[8]); B = atoi(argv[9]);
    int delay = argc > 10 ? atoi(argv[10]) : 0;
    const char *name = argc > 11 ? argv[11] : "csdwin";
    if (!(dpy = XOpenDisplay(NULL))) return 1;
    root = DefaultRootWindow(dpy);
    int fev, fer; if (!XFixesQueryExtension(dpy, &fev, &fer)) { fprintf(stderr, "no XFixes\n"); return 1; }
    char cmn[32]; snprintf(cmn, sizeof cmn, "_NET_WM_CM_S%d", DefaultScreen(dpy));
    CM = XInternAtom(dpy, cmn, False); EXT = XInternAtom(dpy, "_GTK_FRAME_EXTENTS", False);
    STATE = XInternAtom(dpy, "_NET_WM_STATE", False); MAXV = XInternAtom(dpy, "_NET_WM_STATE_MAXIMIZED_VERT", False);
    MAXH = XInternAtom(dpy, "_NET_WM_STATE_MAXIMIZED_HORZ", False); FULL = XInternAtom(dpy, "_NET_WM_STATE_FULLSCREEN", False);
    XFixesSelectSelectionInput(dpy, root, CM, XFixesSetSelectionOwnerNotifyMask |
                               XFixesSelectionWindowDestroyNotifyMask | XFixesSelectionClientCloseNotifyMask);
    comp = XGetSelectionOwner(dpy, CM) != None;
    XVisualInfo vi; Colormap cm;
    if (XMatchVisualInfo(dpy, DefaultScreen(dpy), 32, TrueColor, &vi)) { vis = vi.visual; depth = 32; }
    else { vis = DefaultVisual(dpy, DefaultScreen(dpy)); depth = DefaultDepth(dpy, DefaultScreen(dpy)); }
    cm = XCreateColormap(dpy, root, vis, AllocNone);
    XSetWindowAttributes sa = { .colormap = cm, .border_pixel = 0, .background_pixel = 0,
                                .event_mask = ExposureMask | PropertyChangeMask | StructureNotifyMask };
    long e[4]; cur_ext(e);
    win = XCreateWindow(dpy, root, x - e[0], y - e[2], cw + e[0] + e[1], ch + e[2] + e[3], 0, depth, InputOutput, vis,
                        CWColormap | CWBorderPixel | CWBackPixel | CWEventMask, &sa);
    gc = XCreateGC(dpy, win, 0, NULL);
    XStoreName(dpy, win, name);
    XClassHint chint = { (char *)name, "csdwin" }; XSetClassHint(dpy, win, &chint);
    XSizeHints sh = { .flags = USPosition | PPosition, .x = x - e[0], .y = y - e[2] }; XSetWMNormalHints(dpy, win, &sh);
    long motif[5] = { 2, 0, 0, 0, 0 };   /* flags = decorations, decorations = none */
    Atom MH = XInternAtom(dpy, "_MOTIF_WM_HINTS", False);
    XChangeProperty(dpy, win, MH, MH, 32, PropModeReplace, (unsigned char *)motif, 5);
    Atom TY = XInternAtom(dpy, "_NET_WM_WINDOW_TYPE", False), NO = XInternAtom(dpy, "_NET_WM_WINDOW_TYPE_NORMAL", False);
    XChangeProperty(dpy, win, TY, XA_ATOM, 32, PropModeReplace, (unsigned char *)&NO, 1);
    if (!(mode_del && !e[0] && !e[1] && !e[2] && !e[3]))
        XChangeProperty(dpy, win, EXT, XA_CARDINAL, 32, PropModeReplace, (unsigned char *)e, 4);
    XMapWindow(dpy, win);
    XSync(dpy, False);
    printf("ready %lu\n", win); fflush(stdout);
    int fd = ConnectionNumber(dpy); struct timespec due = {0}; int pending = 0;
    for (;;) {
        while (XPending(dpy)) {
            XEvent ev; XNextEvent(dpy, &ev);
            if (ev.type == fev + XFixesSelectionNotify) { pending = 1; clock_gettime(CLOCK_MONOTONIC, &due);
                due.tv_nsec += (long)delay * 1000000; due.tv_sec += due.tv_nsec / 1000000000; due.tv_nsec %= 1000000000; }
            else if (ev.type == PropertyNotify && ev.xproperty.atom == STATE) {
                int m = (has_state(MAXV) && has_state(MAXH)) || has_state(FULL);
                if (m != maxed) { maxed = m; long z[4]; cur_ext(z);
                    if (mode_del && !z[0] && !z[1] && !z[2] && !z[3]) XDeleteProperty(dpy, win, EXT);
                    else XChangeProperty(dpy, win, EXT, XA_CARDINAL, 32, PropModeReplace, (unsigned char *)z, 4);
                    paint(); }
            } else if (ev.type == Expose && ev.xexpose.count == 0) paint();
            else if (ev.type == ConfigureNotify) paint();
        }
        struct timeval tv, *tvp = NULL;
        if (pending) {
            struct timespec now; clock_gettime(CLOCK_MONOTONIC, &now);
            long left = (due.tv_sec - now.tv_sec) * 1000 + (due.tv_nsec - now.tv_nsec) / 1000000;
            if (left <= 0) { pending = 0; int c = XGetSelectionOwner(dpy, CM) != None;
                if (c != comp) { comp = c; apply(); } continue; }
            tv.tv_sec = left / 1000; tv.tv_usec = (left % 1000) * 1000; tvp = &tv;
        }
        fd_set fds; FD_ZERO(&fds); FD_SET(fd, &fds);
        select(fd + 1, &fds, NULL, NULL, tvp);
    }
}
