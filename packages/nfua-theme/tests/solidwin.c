/* tests/solidwin NAME X Y W H #RRGGBB: a plain decorated Xlib test window filled with one colour
 * (hidden test displays :100 and up only). Prints "ready <window id>". */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    const char *d = getenv("DISPLAY");
    if (!d || d[0] != ':' || atoi(d + 1) < 100) { fprintf(stderr, "solidwin: hidden displays :100 and up only\n"); return 2; }
    if (argc < 7) { fprintf(stderr, "usage: solidwin NAME X Y W H #RRGGBB\n"); return 2; }
    Display *dpy = XOpenDisplay(NULL); if (!dpy) return 1;
    XColor c; Colormap cm = DefaultColormap(dpy, DefaultScreen(dpy));
    unsigned long px = WhitePixel(dpy, DefaultScreen(dpy));
    if (XParseColor(dpy, cm, argv[6], &c) && XAllocColor(dpy, cm, &c)) px = c.pixel;
    Window w = XCreateSimpleWindow(dpy, DefaultRootWindow(dpy), atoi(argv[2]), atoi(argv[3]),
                                   atoi(argv[4]), atoi(argv[5]), 0, 0, px);
    XStoreName(dpy, w, argv[1]);
    XClassHint ch = { argv[1], "solidwin" }; XSetClassHint(dpy, w, &ch);
    XSizeHints sh = { .flags = USPosition | USSize, .x = atoi(argv[2]), .y = atoi(argv[3]),
                      .width = atoi(argv[4]), .height = atoi(argv[5]) };
    XSetWMNormalHints(dpy, w, &sh);
    XMapWindow(dpy, w); XSync(dpy, False);
    printf("ready %lu\n", w); fflush(stdout);
    XEvent ev; for (;;) XNextEvent(dpy, &ev);
}
