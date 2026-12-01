/* tests/jiggle.c: pointer motion for tests/pressgrab.sh. jiggle N [US]: N relative pointer moves
 * through XTest, +1 / -1 px in turn (the pointer ends where it started), US microseconds apart
 * (default 1000 = a 1000 Hz mouse). Refuses a display below :100 (tests never touch the real one).
 * Build: cc -O2 -o jiggle tests/jiggle.c -lX11 -lXtst */
#include <X11/Xlib.h>
#include <X11/extensions/XTest.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {
    const char *d = getenv("DISPLAY"), *c = d ? strrchr(d, ':') : NULL;
    if (!c || atoi(c + 1) < 100) { fprintf(stderr, "jiggle: refusing display %s (tests use :100 and up)\n", d ? d : "(none)"); return 2; }
    int n = argc > 1 ? atoi(argv[1]) : 1000, us = argc > 2 ? atoi(argv[2]) : 1000;
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy) { fprintf(stderr, "jiggle: no display\n"); return 1; }
    for (int i = 0; i < n; i++) {
        XTestFakeRelativeMotionEvent(dpy, i % 2 ? -1 : 1, 0, CurrentTime);
        XFlush(dpy);
        if (us > 0) usleep((useconds_t)us);
    }
    XSync(dpy, False);
    XCloseDisplay(dpy);
    return 0;
}
