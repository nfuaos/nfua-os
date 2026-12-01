/* fakegame - a stand-in "game" for nfua-cad's tests (hidden screens only).
 *
 * Opens a window (full screen by default), claims _NET_WM_PING and WM_DELETE_WINDOW, and then,
 * depending on the options:
 *   --grab none|kbd|ptr|both|sync   take the grabs (sync = both, GrabModeSync, never thawed:
 *                                   the devices stay frozen)
 *   --hang                          never read an event again (no pong, no close) = "not responding"
 *   --answer                        read events: answer pings, close on WM_DELETE_WINDOW
 *   --override                      an override-redirect window (popup / menu style)
 *   --size WxH+X+Y                  geometry (default: the whole screen)
 *   --title TEXT                    window title (default "Fake Game")
 *   --class NAME                    WM_CLASS (default "fakegame")
 *   --ignore-term                   SIGTERM is ignored (only SIGKILL / XKillClient ends it)
 *   --child PATH                    Wine-like: fork a child that ignores SIGTERM and runs PATH (a
 *                                   python stand-in) as `Z:\\games\\GTAIV.exe -c <sleep>`; the window's
 *                                   _NET_WM_PID names the child, XRes names this process
 *   --answer-every N                answer only every Nth ping (a stuck game pumping messages rarely)
 *   --passive-cad                   a passive grab of Ctrl+Alt+Delete on the root (what xfsettingsd
 *                                   holds for an Xfce shortcut); implies --grab none --answer
 * Prints "READY <window id> <grab status>" on stdout when the window is mapped and the grabs
 * are taken. Refuses :0 (and any display below :100).
 */
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>

int main(int argc, char **argv)
{
    const char *grab = "both", *title = "Fake Game", *cls = "fakegame", *size = NULL;
    int hang = 1, override = 0, ignore_term = 0, passive = 0, every = 1;
    const char *child = NULL;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--grab") && i + 1 < argc) grab = argv[++i];
        else if (!strcmp(argv[i], "--hang")) hang = 1;
        else if (!strcmp(argv[i], "--answer")) hang = 0;
        else if (!strcmp(argv[i], "--override")) override = 1;
        else if (!strcmp(argv[i], "--size") && i + 1 < argc) size = argv[++i];
        else if (!strcmp(argv[i], "--title") && i + 1 < argc) title = argv[++i];
        else if (!strcmp(argv[i], "--class") && i + 1 < argc) cls = argv[++i];
        else if (!strcmp(argv[i], "--ignore-term")) ignore_term = 1;
        else if (!strcmp(argv[i], "--child") && i + 1 < argc) child = argv[++i];
        else if (!strcmp(argv[i], "--answer-every") && i + 1 < argc) { every = atoi(argv[++i]); hang = 0; if (every < 1) every = 1; }
        else if (!strcmp(argv[i], "--passive-cad")) { passive = 1; grab = "none"; hang = 0; }
        else { fprintf(stderr, "fakegame: unknown option %s\n", argv[i]); return 2; }
    }
    const char *dn = getenv("DISPLAY");
    const char *colon = dn ? strrchr(dn, ':') : NULL;
    if (!colon || atoi(colon + 1) < 100) { fprintf(stderr, "fakegame: refuses display %s (hidden screens :100+ only)\n", dn ? dn : "(none)"); return 2; }
    long cpid = 0;
    if (child) {
        fflush(stdout);
        pid_t k = fork();
        if (k == 0) {
            signal(SIGTERM, SIG_IGN);              /* stays ignored across exec */
            execl(child, "Z:\\games\\GTAIV.exe", "-c", "import time; time.sleep(600)", (char *)NULL);
            _exit(127);
        }
        cpid = k;
    }
    if (ignore_term) signal(SIGTERM, SIG_IGN);
    Display *d = XOpenDisplay(NULL);
    if (!d) return 1;
    int s = DefaultScreen(d);
    int x = 0, y = 0;
    unsigned w = (unsigned)DisplayWidth(d, s), h = (unsigned)DisplayHeight(d, s);
    if (size) sscanf(size, "%ux%u+%d+%d", &w, &h, &x, &y);
    XSetWindowAttributes a = {0};
    a.override_redirect = override;
    a.background_pixel = 0x206020;                 /* dark green: easy to find in a picture */
    a.event_mask = KeyPressMask | ButtonPressMask | StructureNotifyMask | ExposureMask;
    Window win = XCreateWindow(d, RootWindow(d, s), x, y, w, h, 0, CopyFromParent, InputOutput, CopyFromParent,
                               CWOverrideRedirect | CWBackPixel | CWEventMask, &a);
    XStoreName(d, win, title);
    XClassHint ch = {(char *)cls, (char *)cls};
    XSetClassHint(d, win, &ch);
    Atom prot[2] = {XInternAtom(d, "_NET_WM_PING", False), XInternAtom(d, "WM_DELETE_WINDOW", False)};
    XSetWMProtocols(d, win, prot, 2);
    long pid = cpid ? cpid : getpid();
    XChangeProperty(d, win, XInternAtom(d, "_NET_WM_PID", False), XA_CARDINAL, 32, PropModeReplace, (unsigned char *)&pid, 1);
    if (!override && !size) {
        Atom fs = XInternAtom(d, "_NET_WM_STATE_FULLSCREEN", False);
        XChangeProperty(d, win, XInternAtom(d, "_NET_WM_STATE", False), XA_ATOM, 32, PropModeReplace, (unsigned char *)&fs, 1);
    }
    XMapRaised(d, win);
    for (;;) { XEvent e; XNextEvent(d, &e); if (e.type == MapNotify) break; }
    XSync(d, False);
    int k = -1, p = -1;
    int mode = !strcmp(grab, "sync") ? GrabModeSync : GrabModeAsync;
    for (int tries = 0; tries < 50; tries++) {     /* the window manager may still be placing it */
        if (strcmp(grab, "none") && strcmp(grab, "ptr") && k != GrabSuccess)
            k = XGrabKeyboard(d, win, False, mode, mode, CurrentTime);
        if (strcmp(grab, "none") && strcmp(grab, "kbd") && p != GrabSuccess)
            p = XGrabPointer(d, win, False, ButtonPressMask, mode, mode, win, None, CurrentTime);
        if ((k == -1 || k == GrabSuccess) && (p == -1 || p == GrabSuccess)) break;
        usleep(20000);
    }
    if (passive) {
        KeyCode del = XKeysymToKeycode(d, XStringToKeysym("Delete"));
        unsigned mods[4] = {0, LockMask, Mod2Mask, LockMask | Mod2Mask};
        for (int i = 0; i < 4; i++)
            XGrabKey(d, del, ControlMask | Mod1Mask | mods[i], RootWindow(d, s), False, GrabModeAsync, GrabModeAsync);
    }
    XSync(d, False);
    printf("READY 0x%lx kbd=%d ptr=%d pid=%ld child=%ld\n", (unsigned long)win, k, p, (long)getpid(), cpid);
    fflush(stdout);
    if (hang) for (;;) pause();                     /* never reads the connection again */
    Atom wmp = XInternAtom(d, "WM_PROTOCOLS", False);
    long pings = 0;
    for (;;) {
        XEvent e;
        XNextEvent(d, &e);
        if (e.type == ClientMessage && e.xclient.message_type == wmp) {
            if ((Atom)e.xclient.data.l[0] == prot[0] && ++pings % every) {
                /* a missed ping (--answer-every) */
            } else if ((Atom)e.xclient.data.l[0] == prot[0]) {        /* ping: answer to the root */
                e.xclient.window = RootWindow(d, s);
                XSendEvent(d, RootWindow(d, s), False, SubstructureNotifyMask | SubstructureRedirectMask, &e);
                XFlush(d);
            } else if ((Atom)e.xclient.data.l[0] == prot[1]) {
                printf("CLOSED\n"); fflush(stdout);
                return 0;
            }
        }
    }
}
