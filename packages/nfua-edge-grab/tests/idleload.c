/* tests/idleload.c: stand-in for the X traffic of a desktop nobody touches (tests/idlewake.sh).
 * idleload N: on $DISPLAY, N hidden (never mapped) root windows, as toolkits keep them; one
 * override-redirect window like a tooltip or a notification (unmapped); one normal window
 * "idle-client" (managed by the window manager). Prints "ready <client> <tip>", then reads commands
 * on stdin, answering "ok" after each:
 *   tip X Y    map the tooltip at X,Y (300x60)      untip   unmap it
 *   hidden K   move the first K hidden windows by one px (all without K)
 *   title T    set the client's title
 *   quit
 * Build: cc -O2 -o idleload tests/idleload.c -lX11 */
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    int n = argc > 1 ? atoi(argv[1]) : 90;
    Display *d = XOpenDisplay(NULL);
    if (!d) { fprintf(stderr, "idleload: no display\n"); return 1; }
    Window root = DefaultRootWindow(d);
    Window *hid = calloc(n > 0 ? n : 1, sizeof(Window));
    for (int i = 0; i < n; i++) hid[i] = XCreateSimpleWindow(d, root, 10 + i, 10, 50, 50, 0, 0, 0);
    XSetWindowAttributes a = { .override_redirect = True, .background_pixel = WhitePixel(d, DefaultScreen(d)) };
    Window tip = XCreateWindow(d, root, 0, 0, 300, 60, 0, CopyFromParent, InputOutput, CopyFromParent,
                               CWOverrideRedirect | CWBackPixel, &a);
    Window c = XCreateSimpleWindow(d, root, 2400, 1200, 800, 500, 0, 0, WhitePixel(d, DefaultScreen(d)));
    XStoreName(d, c, "idle-client");
    XClassHint ch = { "idle-client", "idle-client" }; XSetClassHint(d, c, &ch);
    XMapWindow(d, c);
    XSync(d, False);
    printf("ready %lu %lu\n", c, tip); fflush(stdout);
    char line[256]; int moved = 0;
    while (fgets(line, sizeof line, stdin)) {
        int x, y;
        if (sscanf(line, "tip %d %d", &x, &y) == 2) { XMoveWindow(d, tip, x, y); XMapRaised(d, tip); }
        else if (!strncmp(line, "untip", 5)) XUnmapWindow(d, tip);
        else if (!strncmp(line, "hidden", 6)) {
            int k = atoi(line + 6); if (k <= 0 || k > n) k = n;
            moved ^= 1; for (int i = 0; i < k; i++) XMoveWindow(d, hid[i], 10 + i + moved, 10);
        }
        else if (!strncmp(line, "title ", 6)) { line[strcspn(line, "\n")] = 0; XStoreName(d, c, line + 6); }
        else if (!strncmp(line, "quit", 4)) break;
        XSync(d, False);
        printf("ok\n"); fflush(stdout);
    }
    XCloseDisplay(d);
    return 0;
}
