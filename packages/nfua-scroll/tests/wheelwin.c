/* wheelwin - test tool for HIDDEN X servers.
 *   wheelwin count          a window over the whole screen (above everything, not managed) that
 *                           counts wheel clicks; a line of stdin -> prints the counts and zeroes them
 *   wheelwin class NAME     a normal window with WM_CLASS NAME that asks to be the active window */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(int c, char **v)
{
    const char *dn = getenv("DISPLAY");
    if (c < 2 || !dn || !strcmp(dn, ":0") || !strncmp(dn, ":0.", 3)) return 3;
    Display *d = XOpenDisplay(NULL);
    if (!d) return 3;
    Window root = DefaultRootWindow(d);
    if (!strcmp(v[1], "class") && c > 2) {
        Window w = XCreateSimpleWindow(d, root, 100, 100, 300, 200, 0, 0, 0xffffff);
        XClassHint ch = {v[2], v[2]};
        XSetClassHint(d, w, &ch); XStoreName(d, w, v[2]);
        XMapRaised(d, w); XSync(d, False);
        XEvent e = {0};
        e.xclient.type = ClientMessage; e.xclient.window = w; e.xclient.format = 32;
        e.xclient.message_type = XInternAtom(d, "_NET_ACTIVE_WINDOW", False); e.xclient.data.l[0] = 2;
        XSendEvent(d, root, False, SubstructureNotifyMask | SubstructureRedirectMask, &e);
        XSync(d, False);
        printf("%lu\n", w); fflush(stdout);
        for (;;) XNextEvent(d, &e);
    }
    XSetWindowAttributes a; a.override_redirect = True; a.event_mask = ButtonPressMask | ButtonReleaseMask;
    Window w = XCreateWindow(d, root, 0, 0, DisplayWidth(d, 0), DisplayHeight(d, 0), 0, CopyFromParent, InputOutput, CopyFromParent,
                             CWOverrideRedirect | CWEventMask, &a);
    XMapRaised(d, w); XSync(d, False);
    long up = 0, dn_ = 0, rel = 0, ctrl = 0, shift = 0, other = 0;
    printf("ready\n"); fflush(stdout);
    struct pollfd p[2] = {{ConnectionNumber(d), POLLIN, 0}, {0, POLLIN, 0}};
    for (;;) {
        while (XPending(d)) { XEvent e; XNextEvent(d, &e);
            if (e.type == ButtonPress) { if (e.xbutton.button == 4) up++; else if (e.xbutton.button == 5) dn_++; else other++;
                if (e.xbutton.state & ControlMask) ctrl++;
                if (e.xbutton.state & ShiftMask) shift++; }
            else if (e.type == ButtonRelease) rel++; }
        poll(p, 2, -1);
        if (p[1].revents & (POLLIN | POLLHUP)) {
            char buf[64]; ssize_t n = read(0, buf, sizeof buf);
            XSync(d, False);
            while (XPending(d)) { XEvent e; XNextEvent(d, &e);
                if (e.type == ButtonPress) { if (e.xbutton.button == 4) up++; else if (e.xbutton.button == 5) dn_++; else other++;
                    if (e.xbutton.state & ControlMask) ctrl++;
                if (e.xbutton.state & ShiftMask) shift++; }
                else if (e.type == ButtonRelease) rel++; }
            printf("%ld %ld %ld %ld %ld %ld\n", up, dn_, rel, ctrl, shift, other); fflush(stdout);
            up = dn_ = rel = ctrl = shift = other = 0;
            if (n <= 0) return 0;
        }
    }
}
