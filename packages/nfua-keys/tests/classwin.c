/* classwin NAME - test tool: a normal window with WM_CLASS NAME that asks to be active.
 * Prints its window id, stays until killed. Hidden X servers only. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int c, char **v)
{
    const char *dn = getenv("DISPLAY");
    if (c < 2 || !dn || !strcmp(dn, ":0") || !strncmp(dn, ":0.", 3)) return 3;
    Display *d = XOpenDisplay(NULL);
    if (!d) return 3;
    Window root = DefaultRootWindow(d);
    Window w = XCreateSimpleWindow(d, root, 100, 100, 400, 300, 0, 0, 0xffffff);
    XClassHint ch = {v[1], v[1]};
    XSetClassHint(d, w, &ch);
    XStoreName(d, w, v[1]);
    XSelectInput(d, w, StructureNotifyMask);
    XMapRaised(d, w);
    XSync(d, False);
    XEvent e = {0};
    e.xclient.type = ClientMessage; e.xclient.window = w; e.xclient.format = 32;
    e.xclient.message_type = XInternAtom(d, "_NET_ACTIVE_WINDOW", False);
    e.xclient.data.l[0] = 2;
    XSendEvent(d, root, False, SubstructureNotifyMask | SubstructureRedirectMask, &e);
    XSync(d, False);
    printf("%lu\n", w); fflush(stdout);
    for (;;) XNextEvent(d, &e);
}
