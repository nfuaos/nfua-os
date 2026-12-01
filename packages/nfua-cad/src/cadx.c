/* cadx - the X side of nfua-cad (loaded by ctypes into the resident Python program).
 *
 * One OWN X connection, separate from Qt's, used from one thread (the input thread) plus
 * short calls guarded by the caller's lock. It does what Qt cannot do while another client
 * holds a keyboard / pointer grab:
 *   - XInput2 RAW key / button / motion events on the root window: they reach every client
 *     that asked for them, also during another client's grab (XI 2.1+);
 *   - our own XGrabKeyboard / XGrabPointer attempts (result per device);
 *   - _NET_WM_PING to client windows, pongs read from the root (SubstructureNotify);
 *   - window -> process through the X-Resource extension (XResQueryClientIds, PID mask):
 *     right also for Proton / Wine and for override-redirect popups without _NET_WM_PID;
 *   - XKillClient (closes the owner's X connection: its grabs end at once);
 *   - stacking: the top-level window under a point, our window kept on top.
 *
 *   cc -O2 -fPIC -shared -Wall -Wextra -o libnfuacadx.so cadx.c -lX11 -lXi -lXRes   (build.sh)
 *
 * No toolkit, no D-Bus. Every function returns plain ints / longs; strings go through
 * caller-provided buffers.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/XKBlib.h>
#include <X11/keysym.h>
#include <X11/extensions/XInput2.h>
#include <X11/extensions/XRes.h>

#define EXPORT __attribute__((visibility("default")))

struct cad {
    Display *d;
    Window root;
    int xi_op;
    int have_res;
    Atom wm_protocols, net_wm_ping, net_client_list, net_client_list_stacking, net_active_window,
         wm_state, net_wm_pid, net_wm_name, utf8, wm_delete, net_wm_window_type, wt[8];
    unsigned long last_error;      /* error code of the last X error (0 = none) */
    int wake_fd;                   /* readable = the owner wants the thread back (EV_WAKE) */
};

static unsigned long g_last_error;
static int on_xerror(Display *d, XErrorEvent *e) { (void)d; g_last_error = e->error_code; return 0; }
static int on_xioerror(Display *d) { (void)d; fprintf(stderr, "cadx: X connection lost\n"); _exit(3); return 0; }

EXPORT void *cad_open(const char *name)
{
    static int inited;
    if (!inited) { XInitThreads(); inited = 1; }
    Display *d = XOpenDisplay(name && *name ? name : NULL);
    if (!d) return NULL;
    XSetErrorHandler(on_xerror);
    XSetIOErrorHandler(on_xioerror);
    struct cad *c = calloc(1, sizeof *c);
    c->d = d;
    c->root = DefaultRootWindow(d);
    c->wake_fd = -1;
    int ev, err, maj = 2, min = 2;
    if (!XQueryExtension(d, "XInputExtension", &c->xi_op, &ev, &err) ||
        XIQueryVersion(d, &maj, &min) != Success || maj * 10 + min < 21) c->xi_op = -1;
    int rev, rerr;
    c->have_res = XResQueryExtension(d, &rev, &rerr) ? 1 : 0;
    if (c->have_res) { int a = 0, b = 0; XResQueryVersion(d, &a, &b); if (a * 10 + b < 12) c->have_res = 0; }
    c->wm_protocols = XInternAtom(d, "WM_PROTOCOLS", False);
    c->net_wm_ping = XInternAtom(d, "_NET_WM_PING", False);
    c->net_client_list = XInternAtom(d, "_NET_CLIENT_LIST", False);
    c->net_client_list_stacking = XInternAtom(d, "_NET_CLIENT_LIST_STACKING", False);
    c->net_active_window = XInternAtom(d, "_NET_ACTIVE_WINDOW", False);
    c->wm_state = XInternAtom(d, "WM_STATE", False);
    c->net_wm_pid = XInternAtom(d, "_NET_WM_PID", False);
    c->net_wm_name = XInternAtom(d, "_NET_WM_NAME", False);
    c->utf8 = XInternAtom(d, "UTF8_STRING", False);
    c->wm_delete = XInternAtom(d, "WM_DELETE_WINDOW", False);
    c->net_wm_window_type = XInternAtom(d, "_NET_WM_WINDOW_TYPE", False);
    static const char *types[8] = {"_NET_WM_WINDOW_TYPE_NORMAL", "_NET_WM_WINDOW_TYPE_DIALOG", "_NET_WM_WINDOW_TYPE_DESKTOP",
        "_NET_WM_WINDOW_TYPE_DOCK", "_NET_WM_WINDOW_TYPE_SPLASH", "_NET_WM_WINDOW_TYPE_NOTIFICATION",
        "_NET_WM_WINDOW_TYPE_UTILITY", "_NET_WM_WINDOW_TYPE_TOOLBAR"};
    for (int i = 0; i < 8; i++) c->wt[i] = XInternAtom(d, types[i], False);
    return c;
}

EXPORT int cad_fd(struct cad *c) { return ConnectionNumber(c->d); }
EXPORT int cad_has_xi2(struct cad *c) { return c->xi_op >= 0; }
EXPORT int cad_has_res(struct cad *c) { return c->have_res; }
EXPORT unsigned long cad_root(struct cad *c) { return c->root; }
EXPORT void cad_sync(struct cad *c) { XSync(c->d, False); }
EXPORT unsigned long cad_last_error(void) { unsigned long e = g_last_error; g_last_error = 0; return e; }

/* What we listen to. shown = 0 (hidden, idle): only root property changes (the active window
 * history; no wake-up for anything else). shown = 1: raw keys + buttons + motion of all master
 * devices (they arrive during other clients' grabs), pongs (SubstructureNotify on the root) and
 * property changes. */
EXPORT int cad_select(struct cad *c, int shown)
{
    if (c->xi_op < 0) return 0;
    unsigned char m[XIMaskLen(XI_LASTEVENT)] = {0};
    if (shown) {
        XISetMask(m, XI_RawKeyPress); XISetMask(m, XI_RawKeyRelease);
        XISetMask(m, XI_RawButtonPress); XISetMask(m, XI_RawButtonRelease);
        XISetMask(m, XI_RawMotion);
    }
    XIEventMask em = {XIAllMasterDevices, sizeof m, m};
    XISelectEvents(c->d, c->root, &em, 1);
    /* Pongs: GTK / Xlib clients answer with SubstructureNotify|SubstructureRedirect, Qt 6 with
     * StructureNotify|SubstructureRedirect (qxcbwindow.cpp): a non-WM client sees Qt's answer
     * only with StructureNotify selected on the root. Both while shown. */
    XSelectInput(c->d, c->root, (shown ? SubstructureNotifyMask | StructureNotifyMask : 0) | PropertyChangeMask);
    XSync(c->d, False);
    return 1;
}

EXPORT void cad_set_wake(struct cad *c, int fd) { c->wake_fd = fd; }

/* Kinds returned by cad_next: */
enum { EV_NONE = 0, EV_KEY_DOWN = 1, EV_KEY_UP = 2, EV_BTN_DOWN = 3, EV_BTN_UP = 4, EV_MOTION = 5,
       EV_PONG = 6, EV_ACTIVE = 7, EV_KEYMAP = 8, EV_CORE_KEY = 9, EV_WAKE = 10, EV_LOST = -1 };

/* Next event, waiting up to timeout_ms (-1 = for ever). out[0..5]:
 *   key:    detail (keycode), server time, keysym (group 0, level 0)
 *   button: detail, time, pointer x, pointer y (root coordinates, asked now)
 *   motion: time, x, y (coalesced: only the last of a burst is returned)
 *   pong:   window, token
 *   active: window (the _NET_ACTIVE_WINDOW now)
 * Core events that come to us only because WE hold a grab are dropped (raw events carry the
 * same input), except they are counted (EV_CORE_KEY) so a test can see who got the key. */
EXPORT int cad_next(struct cad *c, int timeout_ms, long *out)
{
    memset(out, 0, 6 * sizeof(long));
    for (;;) {
        if (!XPending(c->d)) {
            XFlush(c->d);
            struct pollfd p[2] = {{ConnectionNumber(c->d), POLLIN, 0}, {c->wake_fd, POLLIN, 0}};
            int r = poll(p, c->wake_fd >= 0 ? 2 : 1, timeout_ms);
            if (r == 0) return EV_NONE;
            if (r < 0) { if (errno == EINTR) return EV_NONE; return EV_LOST; }
            if (p[0].revents & (POLLERR | POLLHUP)) return EV_LOST;
            if (c->wake_fd >= 0 && (p[1].revents & POLLIN) && !(p[0].revents & POLLIN)) return EV_WAKE;
            if (!XPending(c->d)) return EV_NONE;     /* XPending reads; a dead link ends in the IO handler */
        }
        XEvent e;
        XNextEvent(c->d, &e);
        if (e.type == MappingNotify) { XRefreshKeyboardMapping(&e.xmapping); return EV_KEYMAP; }
        if (e.type == ClientMessage && e.xclient.message_type == c->wm_protocols &&
            (Atom)e.xclient.data.l[0] == c->net_wm_ping) {
            out[0] = e.xclient.data.l[2];            /* the client window (spec: data.l[2]) */
            out[1] = e.xclient.data.l[1];            /* our token, echoed */
            return EV_PONG;
        }
        if (e.type == PropertyNotify && e.xproperty.window == c->root && e.xproperty.atom == c->net_active_window) {
            Atom t; int f; unsigned long n, left; unsigned char *data = NULL;
            if (XGetWindowProperty(c->d, c->root, c->net_active_window, 0, 1, False, XA_WINDOW, &t, &f, &n, &left, &data) == Success && data) {
                if (n == 1 && f == 32) out[0] = (long)*(unsigned long *)data;
                XFree(data);
            }
            return EV_ACTIVE;
        }
        if (e.type == KeyPress) { out[0] = e.xkey.keycode; return EV_CORE_KEY; }
        if (e.type != GenericEvent) continue;     /* map / configure / button core events: not ours */
        XGenericEventCookie *ck = &e.xcookie;
        if (ck->type != GenericEvent || ck->extension != c->xi_op || !XGetEventData(c->d, ck)) continue;
        int t = ck->evtype;
        XIRawEvent *re = ck->data;
        long detail = re->detail, tm = (long)re->time;
        XFreeEventData(c->d, ck);
        if (t == XI_RawKeyPress || t == XI_RawKeyRelease) {
            out[0] = detail; out[1] = tm;
            out[2] = (long)XkbKeycodeToKeysym(c->d, (KeyCode)detail, 0, 0);
            return t == XI_RawKeyPress ? EV_KEY_DOWN : EV_KEY_UP;
        }
        if (t == XI_RawButtonPress || t == XI_RawButtonRelease || t == XI_RawMotion) {
            if (t == XI_RawMotion) {              /* coalesce a burst of motion */
                XEvent n;
                int more = 0;
                while (XPending(c->d)) {
                    XPeekEvent(c->d, &n);
                    if (n.type == GenericEvent && n.xcookie.extension == c->xi_op && n.xcookie.evtype == XI_RawMotion) {
                        XNextEvent(c->d, &n); more++;
                    } else break;
                }
                (void)more;
            }
            Window r, ch; int rx = 0, ry = 0, wx, wy; unsigned mask;
            XQueryPointer(c->d, c->root, &r, &ch, &rx, &ry, &wx, &wy, &mask);
            if (t == XI_RawMotion) { out[0] = tm; out[1] = rx; out[2] = ry; return EV_MOTION; }
            out[0] = detail; out[1] = tm; out[2] = rx; out[3] = ry;
            return t == XI_RawButtonPress ? EV_BTN_DOWN : EV_BTN_UP;
        }
    }
}

/* Grab attempts on `win` (our mapped window). Returns kbd_status + 16 * ptr_status, each the X
 * status (0 GrabSuccess, 1 AlreadyGrabbed, 2 GrabInvalidTime, 3 GrabNotViewable, 4 GrabFrozen),
 * 15 = not tried. */
EXPORT int cad_grab(struct cad *c, unsigned long win, int kbd, int ptr, unsigned long cursor)
{
    int k = 15, p = 15;
    if (kbd) k = XGrabKeyboard(c->d, win, False, GrabModeAsync, GrabModeAsync, CurrentTime);
    if (ptr) p = XGrabPointer(c->d, win, False, ButtonPressMask | ButtonReleaseMask | PointerMotionMask,
                              GrabModeAsync, GrabModeAsync, None, cursor, CurrentTime);
    XSync(c->d, False);
    return k + 16 * p;
}

EXPORT void cad_ungrab(struct cad *c, int kbd, int ptr)
{
    if (kbd) XUngrabKeyboard(c->d, CurrentTime);
    if (ptr) XUngrabPointer(c->d, CurrentTime);
    XSync(c->d, False);
}

/* Who owns the window: the pid through XRes (0 = unknown). */
EXPORT long cad_window_pid(struct cad *c, unsigned long win)
{
    long pid = 0;
    if (c->have_res && win) {
        XResClientIdSpec spec = {win, XRES_CLIENT_ID_PID_MASK};
        long n = 0; XResClientIdValue *ids = NULL;
        if (XResQueryClientIds(c->d, 1, &spec, &n, &ids) == Success) {
            for (long i = 0; i < n; i++) {
                pid_t p = XResGetClientPid(&ids[i]);
                if (p > 0) { pid = p; break; }
            }
            XResClientIdsDestroy(n, ids);
        }
    }
    if (!pid && win) {                       /* fallback: the client's own word */
        Atom t; int f; unsigned long n, left; unsigned char *data = NULL;
        if (XGetWindowProperty(c->d, win, c->net_wm_pid, 0, 1, False, XA_CARDINAL, &t, &f, &n, &left, &data) == Success && data) {
            if (n == 1 && f == 32) pid = -(long)*(unsigned long *)data;   /* negative: only claimed */
            XFree(data);
        }
    }
    return pid;
}

/* The window's own _NET_WM_PID claim (0 = none). Wine / wrappers: may name a child of the X client. */
EXPORT long cad_wm_pid(struct cad *c, unsigned long win)
{
    long pid = 0;
    Atom t; int f; unsigned long n, left; unsigned char *data = NULL;
    if (win && XGetWindowProperty(c->d, win, c->net_wm_pid, 0, 1, False, XA_CARDINAL, &t, &f, &n, &left, &data) == Success && data) {
        if (n == 1 && f == 32) pid = (long)*(unsigned long *)data;
        XFree(data);
    }
    return pid;
}

static Window *get_windows(struct cad *c, Window w, Atom prop, unsigned long *count)
{
    Atom t; int f; unsigned long n = 0, left; unsigned char *data = NULL;
    *count = 0;
    if (XGetWindowProperty(c->d, w, prop, 0, 65536, False, XA_WINDOW, &t, &f, &n, &left, &data) != Success || !data) return NULL;
    if (f != 32) { XFree(data); return NULL; }
    *count = n;
    return (Window *)data;
}

static int has_wm_state(struct cad *c, Window w)
{
    Atom t; int f; unsigned long n, left; unsigned char *data = NULL;
    if (XGetWindowProperty(c->d, w, c->wm_state, 0, 2, False, AnyPropertyType, &t, &f, &n, &left, &data) != Success) return 0;
    if (data) XFree(data);
    return t != None;
}

/* The client window inside a frame (depth-first search for WM_STATE), else the frame itself. */
static Window client_of(struct cad *c, Window w, int depth)
{
    if (has_wm_state(c, w)) return w;
    if (depth > 4) return 0;
    Window r, p, *kids = NULL; unsigned nk = 0;
    if (!XQueryTree(c->d, w, &r, &p, &kids, &nk)) return 0;
    Window found = 0;
    for (unsigned i = nk; i-- > 0 && !found;) found = client_of(c, kids[i], depth + 1);
    if (kids) XFree(kids);
    return found;
}

EXPORT unsigned long cad_client_of(struct cad *c, unsigned long w)
{
    Window f = client_of(c, w, 0);
    return f ? f : w;
}

/* Managed client windows, bottom to top (_NET_CLIENT_LIST_STACKING, else _NET_CLIENT_LIST, else
 * the root's mapped children that carry WM_STATE: right also when the window manager is gone). */
EXPORT int cad_clients(struct cad *c, unsigned long *out, int max)
{
    unsigned long n = 0;
    Window *w = get_windows(c, c->root, c->net_client_list_stacking, &n);
    if (!w) w = get_windows(c, c->root, c->net_client_list, &n);
    int k = 0;
    if (w) {
        for (unsigned long i = 0; i < n && k < max; i++) out[k++] = w[i];
        XFree(w);
        return k;
    }
    Window r, p, *kids = NULL; unsigned nk = 0;
    if (!XQueryTree(c->d, c->root, &r, &p, &kids, &nk)) return 0;
    for (unsigned i = 0; i < nk && k < max; i++) {
        XWindowAttributes a;
        if (!XGetWindowAttributes(c->d, kids[i], &a) || a.map_state != IsViewable) continue;
        Window cl = client_of(c, kids[i], 0);
        if (cl) out[k++] = cl;
    }
    if (kids) XFree(kids);
    return k;
}

/* What kind of client window: out[0] = WM_STATE (0 withdrawn, 1 normal, 3 iconic, -1 none),
 * out[1] = type (0 normal, 1 dialog, 2 desktop, 3 dock, 4 splash, 5 notification, 6 utility,
 * 7 toolbar, 8 another type (menus, tooltips…); the FIRST type the window lists that we know;
 * no type: 1 when WM_TRANSIENT_FOR is set, else 0), out[2] = viewable (the window, or its frame,
 * is mapped and all its ancestors too). 0 = gone. */
EXPORT int cad_window_info(struct cad *c, unsigned long w, long *out)
{
    out[0] = -1; out[1] = 0; out[2] = 0;
    XWindowAttributes a;
    if (!XGetWindowAttributes(c->d, w, &a)) return 0;
    out[2] = a.map_state == IsViewable;
    Atom t; int f; unsigned long n, left; unsigned char *data = NULL;
    if (XGetWindowProperty(c->d, w, c->wm_state, 0, 2, False, c->wm_state, &t, &f, &n, &left, &data) == Success && data) {
        if (n >= 1 && f == 32) out[0] = (long)((unsigned long *)data)[0];
        XFree(data);
    }
    data = NULL;
    if (XGetWindowProperty(c->d, w, c->net_wm_window_type, 0, 16, False, XA_ATOM, &t, &f, &n, &left, &data) == Success && data && f == 32 && n > 0) {
        Atom *types = (Atom *)data;
        int found = -1;
        for (unsigned long i = 0; i < n && found < 0; i++) {
            for (int k = 0; k < 8; k++) if (types[i] == c->wt[k]) { found = k; break; }
            /* a type we don't know (KDE override, menus, tooltips…): keep looking for a known one */
        }
        out[1] = found >= 0 ? found : 8;
    } else {
        Window tr = 0;
        out[1] = XGetTransientForHint(c->d, w, &tr) && tr ? 1 : 0;
    }
    if (data) XFree(data);
    return 1;
}

/* Mapped override-redirect children of the root (popups, menus, OSDs, some games), bottom to top,
 * skipping `skip` (ours). */
EXPORT int cad_overrides(struct cad *c, unsigned long skip, unsigned long *out, int max)
{
    Window r, p, *kids = NULL; unsigned nk = 0;
    int k = 0;
    if (!XQueryTree(c->d, c->root, &r, &p, &kids, &nk)) return 0;
    for (unsigned i = 0; i < nk && k < max; i++) {
        if (kids[i] == skip) continue;
        XWindowAttributes a;
        if (!XGetWindowAttributes(c->d, kids[i], &a) || a.map_state != IsViewable || !a.override_redirect) continue;
        if (a.class == InputOnly) continue;
        out[k++] = kids[i];
    }
    if (kids) XFree(kids);
    return k;
}

/* Geometry of a window in root coordinates: out[0..3] = x, y, w, h; out[4] = override_redirect,
 * out[5] = viewable. 0 = gone. */
EXPORT int cad_geometry(struct cad *c, unsigned long w, long *out)
{
    XWindowAttributes a;
    if (!XGetWindowAttributes(c->d, w, &a)) return 0;
    Window ch; int x = 0, y = 0;
    XTranslateCoordinates(c->d, w, c->root, 0, 0, &x, &y, &ch);
    out[0] = x; out[1] = y; out[2] = a.width; out[3] = a.height;
    out[4] = a.override_redirect; out[5] = a.map_state == IsViewable;
    return 1;
}

/* The top-level window under (x, y), topmost first, skipping the windows in `skip`. Returns the
 * client window (inside the frame) or the override-redirect window itself; 0 = the desktop root. */
EXPORT unsigned long cad_window_at(struct cad *c, int x, int y, const unsigned long *skip, int nskip)
{
    Window r, p, *kids = NULL; unsigned nk = 0;
    if (!XQueryTree(c->d, c->root, &r, &p, &kids, &nk)) return 0;
    Window hit = 0;
    for (unsigned i = nk; i-- > 0 && !hit;) {
        int s = 0;
        for (int j = 0; j < nskip; j++) if (skip[j] == kids[i]) s = 1;
        if (s) continue;
        XWindowAttributes a;
        if (!XGetWindowAttributes(c->d, kids[i], &a) || a.map_state != IsViewable || a.class == InputOnly) continue;
        if (x < a.x || y < a.y || x >= a.x + a.width + 2 * a.border_width || y >= a.y + a.height + 2 * a.border_width) continue;
        if (a.override_redirect) { hit = kids[i]; break; }
        Window cl = client_of(c, kids[i], 0);
        hit = cl ? cl : kids[i];
    }
    if (kids) XFree(kids);
    return hit;
}

/* The topmost viewable child of the root (to keep ours on top). */
EXPORT unsigned long cad_top(struct cad *c)
{
    Window r, p, *kids = NULL; unsigned nk = 0;
    if (!XQueryTree(c->d, c->root, &r, &p, &kids, &nk)) return 0;
    Window top = 0;
    for (unsigned i = nk; i-- > 0 && !top;) {
        XWindowAttributes a;
        if (XGetWindowAttributes(c->d, kids[i], &a) && a.map_state == IsViewable && a.class != InputOnly) top = kids[i];
    }
    if (kids) XFree(kids);
    return top;
}

EXPORT void cad_raise(struct cad *c, unsigned long w) { XRaiseWindow(c->d, w); XFlush(c->d); }

/* Does the client list _NET_WM_PING in WM_PROTOCOLS? */
static int supports(struct cad *c, Window w, Atom what)
{
    Atom *prot = NULL; int n = 0, yes = 0;
    if (XGetWMProtocols(c->d, w, &prot, &n)) {
        for (int i = 0; i < n; i++) if (prot[i] == what) yes = 1;
        XFree(prot);
    }
    return yes;
}

/* Send _NET_WM_PING with our token. 1 = sent, 0 = the window does not support it (or is gone). */
EXPORT int cad_ping(struct cad *c, unsigned long w, long token)
{
    if (!supports(c, w, c->net_wm_ping)) return 0;
    XEvent e = {0};
    e.xclient.type = ClientMessage;
    e.xclient.window = w;
    e.xclient.message_type = c->wm_protocols;
    e.xclient.format = 32;
    e.xclient.data.l[0] = (long)c->net_wm_ping;
    e.xclient.data.l[1] = token;
    e.xclient.data.l[2] = (long)w;
    XSendEvent(c->d, w, False, NoEventMask, &e);
    XFlush(c->d);
    return 1;
}

/* Polite close (WM_DELETE_WINDOW). 1 = sent, 0 = not supported. */
EXPORT int cad_close(struct cad *c, unsigned long w)
{
    if (!supports(c, w, c->wm_delete)) return 0;
    XEvent e = {0};
    e.xclient.type = ClientMessage;
    e.xclient.window = w;
    e.xclient.message_type = c->wm_protocols;
    e.xclient.format = 32;
    e.xclient.data.l[0] = (long)c->wm_delete;
    e.xclient.data.l[1] = CurrentTime;
    XSendEvent(c->d, w, False, NoEventMask, &e);
    XFlush(c->d);
    return 1;
}

/* XKillClient: the server closes the owner's connection (its grabs end with it). */
EXPORT int cad_kill_client(struct cad *c, unsigned long w)
{
    g_last_error = 0;
    XKillClient(c->d, w);
    XSync(c->d, False);
    return g_last_error == 0;
}

/* Title (UTF-8 _NET_WM_NAME, else WM_NAME) and class into buffers. */
EXPORT int cad_window_text(struct cad *c, unsigned long w, char *title, int tlen, char *cls, int clen)
{
    title[0] = 0; cls[0] = 0;
    Atom t; int f; unsigned long n, left; unsigned char *data = NULL;
    if (XGetWindowProperty(c->d, w, c->net_wm_name, 0, 1024, False, c->utf8, &t, &f, &n, &left, &data) == Success && data) {
        snprintf(title, (size_t)tlen, "%s", (char *)data);
        XFree(data);
    }
    if (!title[0]) {
        char *nm = NULL;
        if (XFetchName(c->d, w, &nm) && nm) { snprintf(title, (size_t)tlen, "%s", nm); XFree(nm); }
    }
    XClassHint ch = {0};
    if (XGetClassHint(c->d, w, &ch)) {
        snprintf(cls, (size_t)clen, "%s\t%s", ch.res_name ? ch.res_name : "", ch.res_class ? ch.res_class : "");
        if (ch.res_name) XFree(ch.res_name);
        if (ch.res_class) XFree(ch.res_class);
    }
    return 1;
}

EXPORT unsigned long cad_active(struct cad *c)
{
    unsigned long n = 0;
    Window *w = get_windows(c, c->root, c->net_active_window, &n);
    Window a = (w && n) ? w[0] : 0;
    if (w) XFree(w);
    return a;
}

EXPORT int cad_pointer(struct cad *c, int *x, int *y)
{
    Window r, ch; int wx, wy; unsigned mask;
    return XQueryPointer(c->d, c->root, &r, &ch, x, y, &wx, &wy, &mask);
}

/* The 32-byte key map (physical keys down now, also during other clients' grabs). */
EXPORT void cad_keymap(struct cad *c, char *km) { XQueryKeymap(c->d, km); }

/* A crosshair cursor for pick mode. */
EXPORT unsigned long cad_cursor(struct cad *c, int shape) { return XCreateFontCursor(c->d, (unsigned)shape); }
