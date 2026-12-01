/* tests/winpix WINDOW row|col N [FROM TO]: the window's own pixels (XGetImage on the window, so a
 * 32-bit window's alpha byte is kept) along row / column N, run-length coded as
 * "from-to:AARRGGBB". Hidden test displays :100 and up only. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    const char *d = getenv("DISPLAY");
    if (!d || d[0] != ':' || atoi(d + 1) < 100) { fprintf(stderr, "winpix: hidden displays :100 and up only\n"); return 2; }
    if (argc < 4) { fprintf(stderr, "usage: winpix WINDOW row|col N [FROM TO]\n"); return 2; }
    Display *dpy = XOpenDisplay(NULL); if (!dpy) return 1;
    Window w = strtoul(argv[1], NULL, 0); int row = !strcmp(argv[2], "row"), n = atoi(argv[3]);
    XWindowAttributes wa; if (!XGetWindowAttributes(dpy, w, &wa)) return 1;
    int len = row ? wa.width : wa.height, from = argc > 4 ? atoi(argv[4]) : 0, to = argc > 5 ? atoi(argv[5]) : len;
    if (to > len) to = len;
    XImage *im = row ? XGetImage(dpy, w, 0, n, wa.width, 1, AllPlanes, ZPixmap)
                     : XGetImage(dpy, w, n, 0, 1, wa.height, AllPlanes, ZPixmap);
    if (!im) { fprintf(stderr, "no image\n"); return 1; }
    unsigned long prev = 0; int start = from;
    for (int i = from; i <= to; i++) {
        unsigned long p = i < to ? XGetPixel(im, row ? i : 0, row ? 0 : i) : ~0UL;
        if (wa.depth != 32 && i < to) p |= 0xff000000UL;
        if (i == from) { prev = p; continue; }
        if (p != prev) { printf("%d-%d:%08lx ", start, i - 1, prev & 0xffffffffUL); start = i; prev = p; }
    }
    printf("\n");
    return 0;
}
