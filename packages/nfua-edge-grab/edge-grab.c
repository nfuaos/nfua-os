#define _GNU_SOURCE
/* edge-grab (v6): invisible resize zone outside window borders for xfwm4 (X11), sized like the reference desktop.
 *
 * xfwm4 only resizes on the visible frame border. This daemon watches the pointer
 * (XInput2 raw motion, sampled at most every 8 ms) and, when it is within OUT px outside
 * a resizable window's frame and nothing higher is under it, maps one InputOnly window
 * (override-redirect, resize cursor) over that piece of the zone, stacked directly below
 * the frame. A left press there is handed to the window manager as _NET_WM_MOVERESIZE,
 * so xfwm4 does the actual resize (snapping, limits, everything as usual).
 *
 * Vertical maximize (v2): dragging a window's top (or bottom) edge until the pointer
 * touches the top of the work area (or the taskbar) shows an outline of the full-height
 * window and, on release, maximizes it vertically (_NET_WM_STATE_MAXIMIZED_VERT; xfwm4
 * restores the old height when the window is dragged by its title bar). Double-clicking a
 * top/bottom edge toggles it. Watched with XInput2 raw button events, so it works on
 * xfwm4's own border as well as on this zone.
 *
 * Zones (v6, 2026-11-16), sized like the reference desktop's sizing frame (SM_CYSIZEFRAME + SM_CXPADDEDBORDER,
 * measured with GetSystemMetricsForDpi on the reference system, build 19045: 8 / 11 / 13 / 16 px at 96 / 144 / 192 /
 * 240 dpi) for the shell scale S (EDGE_GRAB_SCALE, else ~/.config/nfua/shell/scale.json, else the screen's own scale):
 *   FRAME = round(4 S) + round(3 + S) px, reached from the window's VISIBLE edge: outside it on all
 *   four sides (xfwm4's own border inside it resizes as well) and inside it at the top (the reference has no top
 *   border outside the window either: the top FRAME px of the title bar resize). CORNER = 12 S px.
 *   The visible edge of a client-side decorated window (Chrome, GTK CSD) is its frame minus
 *   _GTK_FRAME_EXTENTS, so its invisible shadow is part of the zone (Chrome resizes from part of it
 *   only; inside its top it does not resize at all when it has no top shadow).
 * Compositor switch (v8, 2026-11-20): keeps the visible size and place of client-side decorated
 *   windows when the compositor turns on / off (see "Keep the visible size" below).
 * Idle cost (2026-11-26): no timer and no question to the X server while nothing happens; a window
 *   event far from the pointer costs only its own read (see "Idle cost" below).
 * Env: EDGE_GRAB_SCALE, EDGE_GRAB_FRAME (zone depth px), EDGE_GRAB_CORNER, EDGE_GRAB_IN_TOP
 *   (inner top depth px, default FRAME), EDGE_GRAB_OUT (outside depth px, default FRAME).
 * Start without an answering X display (2026-11-26, xwait.h): NFUA_DISPLAY_WAIT (s, 8),
 *   NFUA_EDGE_GRAB_DISPLAY_TRIES (5), NFUA_EDGE_GRAB_DISPLAY_PAUSE (s, 2). X gone while running:
 *   Xlib's own IO error handler ends it with exit 1 (no core).
 * Build: ./build.sh
 */
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/cursorfont.h>
#include <X11/extensions/XInput2.h>
#include <X11/extensions/Xrandr.h>
#include <X11/extensions/Xfixes.h>
#include <sys/select.h>
#include <sys/time.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <fcntl.h>
#include <dirent.h>
#include "xwait.h"

static Display *dpy;
static Window root, strip, preview[4];
static int FRAMEPX = 13, CORNER = 24, IN_TOP = 13, OUT_FIXED = -1;   /* device px, see the top comment */
static Atom A_CLIENT_LIST, A_ALLOWED, A_RESIZE, A_STATE, A_FULL, A_MAXV, A_MAXH, A_HIDDEN,
            A_TYPE, A_NORMAL, A_TOUCH, A_WORKAREA, A_DIALOG, A_UTILITY, A_MOVERESIZE,
            A_CM, A_GTK_EXT, A_NET_FE, A_ACTIVE_WINDOW, A_TYPE_DESKTOP, A_TYPE_DOCK, A_MOTIF_HINTS;
static Cursor cursors[8];
static volatile sig_atomic_t quit_flag;

/* direction numbers are _NET_WM_MOVERESIZE's */
enum { TL, T, TR, R, BR, B, BL, L, NONE = -1 };

typedef struct { Window frame, client; int x, y, w, h;      /* frame rectangle */
                 int csd, border, vx, vy, vw, vh; } Frame;           /* visible rectangle (see zone_at) */
static Frame *frames; static int nframes;        /* managed, mapped, bottom -> top */
static XRectangle *others;
static Window *stack; static int nstack;         /* all mapped InputOutput root children, bottom->top */
static int dirty = 1, pending = 0, debug;
static int gated = -1;                           /* 1 = active window fullscreen/monitor-covering (Perf P0-2) */

/* ---- Idle cost (2026-11-26) ----
 * Every X round trip (a question the program waits for) is one wake-up. Before, any window event
 * anywhere (a tooltip shown far away, a hidden window moved) re-read the whole window tree: one
 * attribute question per root child (about 100 on a real desktop), every client's frame and extents,
 * the work area and the pointer. Now edge-grab keeps what it knows from the events themselves:
 *   - the root children's rectangle, map state and class (Kid, from SubstructureNotify; the server is
 *     asked once per new window, and an event older than that answer is ignored by its serial);
 *   - every client's frame, _NET_FRAME_EXTENTS and _GTK_FRAME_EXTENTS (Track, from ReparentNotify and
 *     the client's PropertyNotify);
 *   - the pointer position of the last sample.
 * A window event re-samples the pointer only when it can change what sample() finds there: the
 * window's old or new rectangle, grown by the zone depth, holds the last known pointer position, or
 * the strip is shown, or the position is not known. A rebuild is then one XQueryTree (stacking order).
 * Idle = no events = no wake-up at all (no timer exists unless the pointer just moved, a resize was
 * just handed over, a frame just landed in a tile, or a compositor switch is being followed). */
typedef struct { int x, y, w, h; } Rect;
typedef struct { Window win; int x, y, w, h;        /* rectangle incl. border, root coordinates */
                 int mapped, cls, need, norect;     /* cls: InputOutput / InputOnly, 0 = not known yet;
                                                     * need: ask the server before using it; norect:
                                                     * its rectangle is not known either */
                 unsigned long serial; int seen; } Kid;
static Kid *kidc; static int nkidc, capkidc;
static int ptr_known, ptr_x, ptr_y;                 /* the pointer at the last XQueryPointer */
typedef struct { Window client, frame; int x, y, w, h; long ext[4];     /* frame rect + extents, from events */
                 int pending; Rect vis; long old_ext[4]; double check_ms, quiet_until;
                 long fe[4]; int have_fe; } Track;  /* fe: _NET_FRAME_EXTENTS (xfwm4 draws the frame) */
static Track *tracks; static int ntracks;
static Track *track_of(Window client, Window frame);
static Window *clist; static unsigned long nclist;  /* _NET_CLIENT_LIST as last read */
static int track_retry;                             /* a client without a Track / frame: look again */

static int xerr(Display *d, XErrorEvent *e) { (void)d; (void)e; return 0; }
/* XQueryPointer on the root that also remembers where the pointer was (see "Idle cost") */
static Bool query_ptr(Window *r, Window *c, int *px, int *py, int *wx, int *wy, unsigned int *mask) {
    Bool on = XQueryPointer(dpy, root, r, c, px, py, wx, wy, mask);
    ptr_known = on; ptr_x = *px; ptr_y = *py;
    return on;
}
static void on_sig(int s) { (void)s; quit_flag = 1; }

static double now_ms(void) {
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000.0 + ts.tv_nsec / 1e6;
}

static int has_atom(Window w, Atom prop, Atom want) {
    Atom type; int fmt; unsigned long n, after; unsigned char *data = NULL; int found = 0;
    if (XGetWindowProperty(dpy, w, prop, 0, 64, False, XA_ATOM, &type, &fmt, &n, &after, &data) == Success && data) {
        Atom *a = (Atom *)data;
        for (unsigned long i = 0; i < n; i++) if (a[i] == want) found = 1;
        XFree(data);
    }
    return found;
}

/* ---- resizable(win) cache (Perf P0-2) ---- */
#define RES_CACHE_CAP 128
typedef struct { Window win; int val; unsigned long stamp; } ResEntry;
static ResEntry res_cache[RES_CACHE_CAP];
static unsigned long res_stamp;

static void res_drop(Window w) {
    if (!w) return;
    for (int i = 0; i < RES_CACHE_CAP; i++)
        if (res_cache[i].win == w) { res_cache[i].win = 0; return; }
}

/* resizable, normal-ish, not maximized/fullscreen/minimized */
static int resizable_uncached(Window c) {
    if (!has_atom(c, A_ALLOWED, A_RESIZE)) return 0;
    Atom type; int fmt; unsigned long n, after; unsigned char *data = NULL; int ok = 1;
    if (XGetWindowProperty(dpy, c, A_TYPE, 0, 16, False, XA_ATOM, &type, &fmt, &n, &after, &data) == Success && data) {
        if (n) { Atom t = ((Atom *)data)[0]; ok = (t == A_NORMAL || t == A_DIALOG || t == A_UTILITY); }
        XFree(data);
    }
    if (!ok) return 0;
    if (has_atom(c, A_STATE, A_FULL) || has_atom(c, A_STATE, A_HIDDEN)) return 0;
    if (has_atom(c, A_STATE, A_MAXV) && has_atom(c, A_STATE, A_MAXH)) return 0;
    XSizeHints sh; long sup = 0;
    if (XGetWMNormalHints(dpy, c, &sh, &sup) && (sh.flags & (PMinSize | PMaxSize)) == (PMinSize | PMaxSize) &&
        sh.min_width > 0 && sh.min_height > 0 && sh.min_width == sh.max_width && sh.min_height == sh.max_height)
        return 0;
    return 1;
}

static int resizable(Window c) {
    for (int i = 0; i < RES_CACHE_CAP; i++) {
        if (res_cache[i].win == c) {
            res_cache[i].stamp = ++res_stamp;
            return res_cache[i].val;
        }
    }
    int val = resizable_uncached(c);
    if (debug > 1) fprintf(stderr, "resizable miss 0x%lx -> %d\n", c, val);
    if (track_of(c, 0)) {
        int slot = 0;
        for (int i = 0; i < RES_CACHE_CAP; i++) {
            if (!res_cache[i].win) { slot = i; break; }
            if (res_cache[i].stamp < res_cache[slot].stamp) slot = i;
        }
        res_cache[slot] = (ResEntry){ .win = c, .val = val, .stamp = ++res_stamp };
    }
    return val;
}

static int inside(int px, int py, int x, int y, int w, int h) {
    return px >= x && py >= y && px < x + w && py < y + h;
}

/* ---- root children cache (see "Idle cost" above) ---- */
static Kid *kid_find(Window w) {
    for (int i = 0; i < nkidc; i++) if (kidc[i].win == w) return &kidc[i];
    return NULL;
}
static Kid *kid_add(Window w) {                  /* the entry of w, a new one (to be asked) if none */
    Kid *k = kid_find(w);
    if (k) return k;
    if (nkidc == capkidc) { capkidc = capkidc ? 2 * capkidc : 128; kidc = realloc(kidc, capkidc * sizeof(Kid)); }
    k = &kidc[nkidc++];
    *k = (Kid){ .win = w, .mapped = 1, .need = 1, .norect = 1 };
    return k;
}
static void kid_drop(Window w) {
    for (int i = 0; i < nkidc; i++) if (kidc[i].win == w) { kidc[i] = kidc[--nkidc]; return; }
}
/* the cached entry of root child w; the server is asked only for what is not known (a window seen
 * for the first time, or a mapped one whose class is not known). NULL = gone. */
static Kid *kid_get(Window w) {
    Kid *k = kid_find(w);
    if (k && !k->need && (k->cls || !k->mapped)) return k;
    unsigned long s = NextRequest(dpy);
    XWindowAttributes wa;
    if (!XGetWindowAttributes(dpy, w, &wa)) { kid_drop(w); return NULL; }
    k = kid_add(w);
    k->x = wa.x; k->y = wa.y; k->w = wa.width + 2 * wa.border_width; k->h = wa.height + 2 * wa.border_width;
    k->mapped = wa.map_state == IsViewable; k->cls = wa.class; k->need = 0; k->norect = 0; k->serial = s;
    return k;
}
/* can a change of rectangle k (mapped) change what sample() finds at the last known pointer
 * position? Only if the rectangle grown by the outside zone depth holds it. */
static int near_ptr(const Kid *k) {
    if (!ptr_known || k->norect) return 1;
    if (!k->mapped) return 0;
    int m = (OUT_FIXED >= 0 ? OUT_FIXED : FRAMEPX) + 2;
    return inside(ptr_x, ptr_y, k->x - m, k->y - m, k->w + 2 * m, k->h + 2 * m);
}
static void track_reparent(Window w, Window parent);
/* a SubstructureNotify event of the root: keep the cache; 1 = it can change what is under the pointer */
static int kid_event(XEvent *x) {
    Kid *k; int was;
    unsigned long serial = x->xany.serial;
    switch (x->type) {
    case CreateNotify:
        if (x->xcreatewindow.parent != root) return 0;
        k = kid_add(x->xcreatewindow.window);
        k->x = x->xcreatewindow.x; k->y = x->xcreatewindow.y;
        k->w = x->xcreatewindow.width + 2 * x->xcreatewindow.border_width;
        k->h = x->xcreatewindow.height + 2 * x->xcreatewindow.border_width;
        k->mapped = 0; k->cls = 0; k->need = 0; k->norect = 0; k->serial = serial;
        return 0;                                    /* not mapped: nothing to find there yet */
    case DestroyNotify:
        if (x->xdestroywindow.event != root) return 0;
        k = kid_find(x->xdestroywindow.window);
        was = !k || near_ptr(k);
        kid_drop(x->xdestroywindow.window);
        return was;
    case MapNotify:
        if (x->xmap.event != root) return 0;
        if (!(k = kid_find(x->xmap.window))) { kid_add(x->xmap.window); return 1; }
        if (serial >= k->serial) k->mapped = 1;
        return near_ptr(k);
    case UnmapNotify:
        if (x->xunmap.event != root) return 0;
        if (!(k = kid_find(x->xunmap.window))) { kid_add(x->xunmap.window); return 1; }
        was = near_ptr(k);
        if (serial >= k->serial) k->mapped = 0;
        return was;
    case ConfigureNotify:
        if (x->xconfigure.event != root) return 0;
        k = kid_find(x->xconfigure.window);
        was = !k || near_ptr(k);
        if (!k) k = kid_add(x->xconfigure.window);   /* map state and class asked at the next rebuild */
        if (!k->serial || serial >= k->serial) {
            k->x = x->xconfigure.x; k->y = x->xconfigure.y;
            k->w = x->xconfigure.width + 2 * x->xconfigure.border_width;
            k->h = x->xconfigure.height + 2 * x->xconfigure.border_width; k->norect = 0;
        }
        return was || near_ptr(k);                    /* also a restack: only matters there */
    case GravityNotify:
        if (x->xgravity.event != root) return 0;
        if (!(k = kid_find(x->xgravity.window))) { kid_add(x->xgravity.window); return 1; }
        was = near_ptr(k);
        if (serial >= k->serial) { k->x = x->xgravity.x; k->y = x->xgravity.y; }
        return was || near_ptr(k);
    case CirculateNotify:
        if (x->xcirculate.event != root) return 0;
        k = kid_find(x->xcirculate.window);
        return !k || near_ptr(k);
    case ReparentNotify:
        if (x->xreparent.event != root) return 0;
        track_reparent(x->xreparent.window, x->xreparent.parent);
        if (x->xreparent.parent == root) { k = kid_add(x->xreparent.window); k->need = 1; k->mapped = 1; return 1; }
        k = kid_find(x->xreparent.window);           /* it left the root */
        was = !k || near_ptr(k);
        kid_drop(x->xreparent.window);
        return was;
    }
    return 0;
}

/* ---- clients: frame and extents, kept from events ---- */
static Track *track_of(Window client, Window frame) {
    for (int i = 0; i < ntracks; i++)
        if ((client && tracks[i].client == client) || (frame && tracks[i].frame == frame)) return &tracks[i];
    return NULL;
}
static void read_ext(Window c, long e[4]) {
    Atom type; int fmt; unsigned long n, after; unsigned char *data = NULL;
    e[0] = e[1] = e[2] = e[3] = 0;
    if (XGetWindowProperty(dpy, c, A_GTK_EXT, 0, 4, False, XA_CARDINAL, &type, &fmt, &n, &after, &data) == Success && data) {
        if (n >= 4) for (int i = 0; i < 4; i++) e[i] = ((long *)data)[i] < 0 ? 0 : ((long *)data)[i];
        XFree(data);
    }
}
static void read_fe(Track *t) {
    Atom type; int fmt; unsigned long n, after; unsigned char *data = NULL;
    for (int i = 0; i < 4; i++) t->fe[i] = 0;
    if (XGetWindowProperty(dpy, t->client, A_NET_FE, 0, 4, False, XA_CARDINAL, &type, &fmt, &n, &after, &data) == Success && data) {
        if (n >= 4) for (int i = 0; i < 4; i++) t->fe[i] = ((long *)data)[i];
        XFree(data);
    }
    t->have_fe = 1;
}
static Window frame_of(Window c) {               /* the root child holding client c, 0 if none */
    Window w = c, r, par = 0, *ch = NULL; unsigned int n;
    for (int depth = 0; depth < 8; depth++) {
        if (!XQueryTree(dpy, w, &r, &par, &ch, &n)) { par = 0; break; }
        if (ch) XFree(ch);
        if (par == root || !par) break;
        w = par;
    }
    return par == root ? w : 0;
}
/* a client went into another parent (xfwm4 framing it, or an xfwm4 restart giving it back to the
 * root): its frame is the new parent when that is a root child, the client itself on the root, else
 * found again at the next rebuild */
static void track_reparent(Window w, Window parent) {
    Track *t = track_of(w, 0);
    if (!t) return;
    Kid *k = parent == root ? kid_find(w) : kid_find(parent);
    t->frame = parent == root ? w : k ? parent : 0;
    if (!t->frame) track_retry = 1;
    if (t->frame && k && !k->need) { t->x = k->x; t->y = k->y; t->w = k->w; t->h = k->h; }
}
static int frame_geo(Window f, int *x, int *y, int *w, int *h);
static int track_add(Window c) {                 /* 1 = tracked (its frame is a root child) */
    Window f = frame_of(c);
    if (!f) return 0;
    Track t = { .client = c, .frame = f };
    if (!frame_geo(f, &t.x, &t.y, &t.w, &t.h)) return 0;
    read_ext(c, t.ext);
    read_fe(&t);
    tracks = realloc(tracks, (ntracks + 1) * sizeof(Track));
    tracks[ntracks++] = t;
    return 1;
}

/* visible rectangle of a frame: the frame minus _GTK_FRAME_EXTENTS for a client-side decorated
 * client (no _NET_FRAME_EXTENTS), both from the client's Track (kept from its PropertyNotify events) */
static void frame_info(Frame *f, Track *t) {
    long g[4] = { 0, 0, 0, 0 };
    if (!t->have_fe) read_fe(t);
    f->csd = !(t->fe[0] || t->fe[1] || t->fe[2] || t->fe[3]);
    if (f->csd) for (int i = 0; i < 4; i++) g[i] = t->ext[i];
    f->border = (int)t->fe[0];
    f->vx = f->x + g[0]; f->vy = f->y + g[2];
    f->vw = f->w - g[0] - g[1]; f->vh = f->h - g[2] - g[3];
    if (f->vw < 1 || f->vh < 1) { f->vx = f->x; f->vy = f->y; f->vw = f->w; f->vh = f->h; }
}

/* the stacking order (one XQueryTree) with the cached rectangles; frames = root children that hold a
 * client of _NET_CLIENT_LIST */
static void rebuild(void) {
    Window r, p, *kids = NULL; unsigned int nk = 0;
    if (track_retry) {                               /* a client whose frame was not there yet / moved */
        track_retry = 0;
        for (unsigned long j = 0; j < nclist; j++) {
            Track *t = track_of(clist[j], 0);
            if (!t) track_add(clist[j]);
            else if (!t->frame) t->frame = frame_of(t->client);
        }
    }
    nframes = 0; nstack = 0;
    if (XQueryTree(dpy, root, &r, &p, &kids, &nk)) {
        frames = realloc(frames, (nk + 1) * sizeof(Frame));
        stack = realloc(stack, (nk + 1) * sizeof(Window));
        others = realloc(others, (nk + 1) * sizeof(XRectangle));
        for (int i = 0; i < nkidc; i++) kidc[i].seen = 0;
        for (unsigned int i = 0; i < nk; i++) {
            if (kids[i] == strip || kids[i] == preview[0] || kids[i] == preview[1] || kids[i] == preview[2] || kids[i] == preview[3]) continue;
            Kid *k = kid_get(kids[i]);
            if (!k) continue;
            k->seen = 1;
            if (!k->mapped || k->cls != InputOutput) continue;
            others[nstack] = (XRectangle){ k->x, k->y, k->w, k->h };
            stack[nstack++] = kids[i];
            Track *t = track_of(0, kids[i]);
            if (t) {
                Frame *f = &frames[nframes++];
                *f = (Frame){ kids[i], t->client, k->x, k->y, k->w, k->h, 0, 0, 0, 0, 0, 0 };
                frame_info(f, t);
            }
        }
        for (int i = 0; i < nkidc; ) if (kidc[i].seen) i++; else kidc[i] = kidc[--nkidc];   /* gone */
        if (kids) XFree(kids);
    }
    dirty = 0;
}

/* Which resize zone of frame f is (px,py) in (NONE if none) and the piece of it to cover with the
 * strip: the largest rectangle of that zone around the point that holds nothing but zone, so the
 * strip never covers the window's own content (tab strip, title bar below the band, page). */
static int zone_at(const Frame *f, int px, int py, XRectangle *piece) {
    int vx = f->vx, vy = f->vy, vw = f->vw, vh = f->vh, x1 = vx + vw, y1 = vy + vh;
    int ro = OUT_FIXED >= 0 ? OUT_FIXED : FRAMEPX;     /* outside the visible edge, every window */
    if (ro < 1) ro = 1;
    int rt = IN_TOP, c = CORNER;
    if (rt > vh / 2) rt = vh / 2;
    if (c > vw / 2) c = vw / 2;
    if (c > vh / 2) c = vh / 2;
    if (c < rt) c = rt;
    if (!inside(px, py, vx - ro, vy - ro, vw + 2 * ro, vh + 2 * ro)) return NONE;
    int top = py < vy + rt, bottom = py >= y1, left = px < vx, right = px >= x1;
    if (!(top || bottom || left || right)) return NONE;                   /* inside, below the band */
    int nl = px < vx + c, nr = px >= x1 - c, nt = py < vy + c, nb = py >= y1 - c;
    if ((top && nl) || (left && nt)) {
        *piece = top ? (XRectangle){ vx - ro, vy - ro, c + ro, ro + rt } : (XRectangle){ vx - ro, vy + rt, ro, c - rt };
        return TL;
    }
    if ((top && nr) || (right && nt)) {
        *piece = top ? (XRectangle){ x1 - c, vy - ro, c + ro, ro + rt } : (XRectangle){ x1, vy + rt, ro, c - rt };
        return TR;
    }
    if ((bottom && nl) || (left && nb)) {
        *piece = bottom ? (XRectangle){ vx - ro, y1, c + ro, ro } : (XRectangle){ vx - ro, y1 - c, ro, c };
        return BL;
    }
    if ((bottom && nr) || (right && nb)) {
        *piece = bottom ? (XRectangle){ x1 - c, y1, c + ro, ro } : (XRectangle){ x1, y1 - c, ro, c };
        return BR;
    }
    if (top)    { *piece = (XRectangle){ vx + c, vy - ro, vw - 2 * c, ro + rt }; return T; }
    if (bottom) { *piece = (XRectangle){ vx + c, y1, vw - 2 * c, ro }; return B; }
    if (left)   { *piece = (XRectangle){ vx - ro, vy + c, ro, vh - 2 * c }; return L; }
    *piece = (XRectangle){ x1, vy + c, ro, vh - 2 * c }; return R;
}

static int shown = 0, cur_dir = NONE;
static Window cur_client, cur_frame;
static struct { int active, x, y, dir; Window client; } pend;   /* a zone press not yet handed over */
static XRectangle cur_piece;

static void hide(void) {
    if (shown) { XUnmapWindow(dpy, strip); shown = 0; cur_dir = NONE; XFlush(dpy); }
}

static void sample(void) {
    if (gated) { hide(); return; }
    Window r, c; int px, py, wx, wy; unsigned int mask;
    if (!query_ptr(&r, &c, &px, &py, &wx, &wy, &mask)) { hide(); return; }
    if (pend.active) return;                                  /* our own press: keep the strip (and the grab) */
    if (mask & (Button1Mask | Button2Mask | Button3Mask)) {   /* dragging something else */
        if (!(shown && c == strip)) hide();
        return;
    }
    if (dirty) rebuild();
    if (debug > 1) fprintf(stderr, "sample %d,%d frames=%d stack=%d\n", px, py, nframes, nstack);
    /* top-down: the first window that contains the point or whose zone does wins */
    for (int i = nstack - 1; i >= 0; i--) {
        XRectangle *o = &others[i];
        const Frame *f = NULL;
        for (int j = 0; j < nframes; j++) if (frames[j].frame == stack[i]) { f = &frames[j]; break; }
        XRectangle piece; int d = NONE;
        int over = inside(px, py, o->x, o->y, o->width, o->height);   /* over a real window */
        if (f) d = zone_at(f, px, py, &piece);
        if (d == NONE) { if (over) break; continue; }
        int above = over;
        if (!resizable(f->client)) {
            if (debug > 1) fprintf(stderr, "  0x%lx dir %d not resizable\n", f->client, d);
            if (above) break;
            continue;
        }
        if (debug > 1) fprintf(stderr, "  0x%lx dir %d\n", f->client, d);
        if (!shown || d != cur_dir || f->frame != cur_frame || memcmp(&piece, &cur_piece, sizeof piece)) {
            /* the piece holds only zone, so it sits just above the frame (covering the title-bar band
             * or a CSD shadow); windows stacked higher stay above it */
            XWindowChanges ch = { .x = piece.x, .y = piece.y, .width = piece.width ? piece.width : 1,
                                  .height = piece.height ? piece.height : 1, .sibling = f->frame,
                                  .stack_mode = Above };
            XConfigureWindow(dpy, strip, CWX | CWY | CWWidth | CWHeight | CWSibling | CWStackMode, &ch);
            XDefineCursor(dpy, strip, cursors[d]);
            if (!shown) XMapWindow(dpy, strip);
            shown = 1; cur_dir = d; cur_client = f->client; cur_frame = f->frame; cur_piece = piece;
            XFlush(dpy);
        }
        return;
    }
    hide();
}

/* A press in the zone. Two things xfwm4 does for a press on a real border and not for
 * _NET_WM_MOVERESIZE: it raises + focuses the window, and it copes with a plain click.
 * A resize handed over for a click whose release xfwm4 never sees leaves it resizing with no
 * button down (the window then follows the pointer until the next click). So: activate at once,
 * keep the press ourselves, and hand the resize to xfwm4 only once the pointer has really moved. */
#define DRAG_START 3            /* px of movement that turn a press into a resize */
static double handed_ms;        /* when the last resize was handed to xfwm4 */
static Window handed_client;

static void send_root(Window client, Atom type, long a, long b, long c, long d, long e) {
    XEvent ev = {0};
    ev.xclient.type = ClientMessage; ev.xclient.window = client;
    ev.xclient.message_type = type; ev.xclient.format = 32;
    ev.xclient.data.l[0] = a; ev.xclient.data.l[1] = b; ev.xclient.data.l[2] = c;
    ev.xclient.data.l[3] = d; ev.xclient.data.l[4] = e;
    XSendEvent(dpy, root, False, SubstructureRedirectMask | SubstructureNotifyMask, &ev);
}

static void zone_press(int x, int y, Time t) {
    if (debug) fprintf(stderr, "press at %d,%d dir %d client 0x%lx\n", x, y, cur_dir, cur_client);
    if (cur_dir == NONE) { XUngrabPointer(dpy, CurrentTime); hide(); return; }
    pend.active = 1; pend.x = x; pend.y = y; pend.dir = cur_dir; pend.client = cur_client;
    /* source 2 = a pager, so focus-stealing rules don't apply; xfwm4 raises on activation */
    send_root(pend.client, A_ACTIVE_WINDOW, 2, t, 0, 0, 0);
    XFlush(dpy);
}

static void zone_release(void) {            /* a click: the window is raised, nothing to resize */
    if (!pend.active) return;
    pend.active = 0;
    if (debug) fprintf(stderr, "click only (no drag), no resize\n");
}

/* The press on the strip ended without its ButtonRelease reaching the strip: the strip's implicit
 * grab ended early (the strip was unmapped or became unviewable while the button was down) or went
 * to another client. A pending press left behind kept sample() returning early for good: the zones
 * no longer followed the pointer until the next press on the strip (which could not come when the
 * strip was gone). The raw release (XInput2 2.2: delivered whatever grab is active) and a crossing
 * event of a grab change end it, as a click. */
static void zone_lost(const char *why) {
    if (!pend.active) return;
    pend.active = 0;
    if (debug) fprintf(stderr, "pending zone press ended (%s), no resize\n", why);
}

static void start_resize(void) {
    pend.active = 0;
    XUngrabPointer(dpy, CurrentTime);
    hide();
    /* xfwm4 grabs the pointer with the time of the last event it saw; a ClientMessage has
     * no time, and our press (which xfwm4 never saw) set a newer grab time, so its grab
     * would fail. A property change on the root gives it a fresh PropertyNotify time first. */
    long one = 1;
    XChangeProperty(dpy, root, A_TOUCH, XA_CARDINAL, 32, PropModeReplace, (unsigned char *)&one, 1);
    send_root(pend.client, A_MOVERESIZE, pend.x, pend.y, pend.dir, 1, 1);
    XFlush(dpy);
    handed_ms = now_ms(); handed_client = pend.client;
    if (debug) fprintf(stderr, "resize handed to the window manager, dir %d client 0x%lx\n", pend.dir, pend.client);
}

/* The button came up after a hand-over. Normally xfwm4 saw that release itself and has ended
 * the resize. If the release came before its pointer grab started (a very short drag), it is
 * still resizing with no button down: tell it to stop. */
static double stuck_check_ms;   /* 0 = nothing to check */
static void stuck_check(void) {
    stuck_check_ms = 0;
    Window r, c; int px, py, wx, wy; unsigned int mask;
    if (!handed_client || !query_ptr(&r, &c, &px, &py, &wx, &wy, &mask)) return;
    if (mask & (Button1Mask | Button2Mask | Button3Mask)) return;          /* a new press: leave it */
    int g = XGrabPointer(dpy, root, False, 0, GrabModeAsync, GrabModeAsync, None, None, CurrentTime);
    if (g == GrabSuccess) { XUngrabPointer(dpy, CurrentTime); XFlush(dpy); handed_client = 0; return; }
    if (debug) fprintf(stderr, "window manager still resizing with no button down: cancel\n");
    send_root(handed_client, A_MOVERESIZE, px, py, 11 /* _NET_WM_MOVERESIZE_CANCEL */, 1, 1);
    XFlush(dpy);
    handed_client = 0;
}

static void zone_motion(int x, int y) {
    if (!pend.active) return;
    if (abs(x - pend.x) < DRAG_START && abs(y - pend.y) < DRAG_START) return;
    start_resize();
}


/* ---- Vertical maximize on top/bottom edge drag ---- */

static int preview_shown;
static int OUTLINE = 8;   /* vertical maximize preview outline, device px: 4 S (8 at 200 %; set by zone_sizes) */
static struct { int active, edge; Window client, frame; int px, py, fx, fw, fy, fh; Time t; } drag;
static struct { Window client; int edge, x, y; Time t; } lastclick;

static int frame_geo(Window f, int *x, int *y, int *w, int *h) {
    XWindowAttributes wa;
    if (!XGetWindowAttributes(dpy, f, &wa)) return 0;
    *x = wa.x; *y = wa.y; *w = wa.width + 2 * wa.border_width; *h = wa.height + 2 * wa.border_width;
    return 1;
}

/* Work area of ONE monitor (2026-11-19, NFUA hardware portability): _NET_WORKAREA spans every
 * monitor, so on a second / differently sized monitor the vertical maximize trigger, its preview and
 * the Snap Assist tile match were wrong. Like xfwm4 (placement.c clientMaxSpace + clientNewTileSize):
 * the RandR monitor at a point (else the nearest by centre), minus the strut rectangles of the docks
 * (_NET_WM_STRUT_PARTIAL / _NET_WM_STRUT, screen coordinates) that cut into it, applied left, right,
 * top, bottom in turn. With one monitor (or no RandR 1.5) it is _NET_WORKAREA, exactly as before.
 * Cached; refreshed after any window map / unmap / configure, _NET_WORKAREA change or RandR change. */
static int rr_ok, rr_event, wa_valid;
static Rect net_wa, mons[16], mon_wa[16];
static int nmons;
static Atom A_STRUT, A_STRUT_PARTIAL;

static int rect_cut(Rect a, Rect b, Rect *o) {   /* intersection of a and b; 0 when empty */
    int x1 = a.x > b.x ? a.x : b.x, y1 = a.y > b.y ? a.y : b.y;
    int x2 = a.x + a.w < b.x + b.w ? a.x + a.w : b.x + b.w, y2 = a.y + a.h < b.y + b.h ? a.y + a.h : b.y + b.h;
    if (x2 <= x1 || y2 <= y1) return 0;
    o->x = x1; o->y = y1; o->w = x2 - x1; o->h = y2 - y1;
    return 1;
}

static void wa_refresh(void) {
    Atom type; int fmt; unsigned long n, after; unsigned char *data = NULL;
    int sw = DisplayWidth(dpy, DefaultScreen(dpy)), sh = DisplayHeight(dpy, DefaultScreen(dpy));
    net_wa = (Rect){ 0, 0, sw, sh };
    if (XGetWindowProperty(dpy, root, A_WORKAREA, 0, 4, False, XA_CARDINAL, &type, &fmt, &n, &after, &data) == Success && data) {
        if (n >= 4) { long *v = (long *)data; net_wa = (Rect){ v[0], v[1], v[2], v[3] }; }
        XFree(data);
    }
    wa_valid = 1; nmons = 0;
    if (rr_ok) {
        int c = 0; XRRMonitorInfo *m = XRRGetMonitors(dpy, root, True, &c);
        for (int i = 0; m && i < c && nmons < 16; i++)
            if (m[i].width > 0 && m[i].height > 0) mons[nmons++] = (Rect){ m[i].x, m[i].y, m[i].width, m[i].height };
        if (m) XRRFreeMonitors(m);
    }
    if (nmons <= 1) return;
    for (int i = 0; i < nmons; i++) mon_wa[i] = mons[i];
    Window *cl = NULL; unsigned long ncl = 0;
    if (XGetWindowProperty(dpy, root, A_CLIENT_LIST, 0, 4096, False, XA_WINDOW, &type, &fmt, &ncl, &after,
                           (unsigned char **)&cl) != Success || !cl) return;
    for (unsigned long k = 0; k < ncl; k++) {
        long s[12] = {0}; int have = 0;
        data = NULL;
        if (XGetWindowProperty(dpy, cl[k], A_STRUT_PARTIAL, 0, 12, False, XA_CARDINAL, &type, &fmt, &n, &after, &data) == Success && data) {
            if (n >= 12) { for (int i = 0; i < 12; i++) s[i] = ((long *)data)[i]; have = 1; }
            XFree(data); data = NULL;
        }
        if (!have && XGetWindowProperty(dpy, cl[k], A_STRUT, 0, 4, False, XA_CARDINAL, &type, &fmt, &n, &after, &data) == Success && data) {
            if (n >= 4) {
                for (int i = 0; i < 4; i++) s[i] = ((long *)data)[i];
                s[5] = s[7] = sh - 1; s[9] = s[11] = sw - 1; have = 1;
            }
            XFree(data); data = NULL;
        }
        if (!have || has_atom(cl[k], A_STATE, A_HIDDEN)) continue;
        Rect cut[4] = {   /* left, right, top, bottom strut rectangles, screen coordinates */
            { 0, s[4], s[0], s[5] - s[4] + 1 }, { sw - s[1], s[6], s[1], s[7] - s[6] + 1 },
            { s[8], 0, s[9] - s[8] + 1, s[2] }, { s[10], sh - s[3], s[11] - s[10] + 1, s[3] } };
        for (int i = 0; i < nmons; i++) {
            Rect *a = &mon_wa[i], o;
            if (cut[0].w > 0 && rect_cut(cut[0], *a, &o)) { a->x += o.w; a->w -= o.w; }
            if (cut[1].w > 0 && rect_cut(cut[1], *a, &o)) { a->w -= o.w; }
            if (cut[2].h > 0 && rect_cut(cut[2], *a, &o)) { a->y += o.h; a->h -= o.h; }
            if (cut[3].h > 0 && rect_cut(cut[3], *a, &o)) { a->h -= o.h; }
        }
    }
    XFree(cl);
}

/* the work area of the monitor at (px, py): the one containing it, else the nearest by centre */
static void workarea(int px, int py, int *x, int *y, int *w, int *h) {
    if (!wa_valid) wa_refresh();
    Rect r = net_wa;
    if (nmons > 1) {
        int best = 0; long bd = -1;
        for (int i = 0; i < nmons; i++) {
            if (px >= mons[i].x && px < mons[i].x + mons[i].w && py >= mons[i].y && py < mons[i].y + mons[i].h) { best = i; break; }
            long dx = px - (mons[i].x + mons[i].w / 2), dy = py - (mons[i].y + mons[i].h / 2), d = dx * dx + dy * dy;
            if (bd < 0 || d < bd) { bd = d; best = i; }
        }
        r = mon_wa[best];
    }
    *x = r.x; *y = r.y; *w = r.w; *h = r.h;
}

/* top (T) or bottom (B) resize handle of the topmost window at the point, or NONE: the zone (as
 * zone_at) plus xfwm4's own bottom border */
static int edge_at(int px, int py, const Frame **out) {
    for (int i = nstack - 1; i >= 0; i--) {
        XRectangle *o = &others[i];
        const Frame *f = NULL;
        for (int j = 0; j < nframes; j++) if (frames[j].frame == stack[i]) { f = &frames[j]; break; }
        int over = inside(px, py, o->x, o->y, o->width, o->height);
        XRectangle piece; int d = f ? zone_at(f, px, py, &piece) : NONE;
        if (d != NONE) { *out = f; return (d == T || d == B) ? d : NONE; }
        if (over) {
            if (!f || f->csd) return NONE;
            if (px < f->x + CORNER || px >= f->x + f->w - CORNER) return NONE;   /* corners: no */
            *out = f;
            if (py >= f->y + f->h - f->border) return B;                       /* xfwm4's own border */
            return NONE;
        }
    }
    return NONE;
}

static void show_preview(int x, int y, int w, int h) {
    int t = OUTLINE;   /* outline thickness, device px (scaled; was a fixed 8) */
    XRectangle r[4] = { { x, y, w, t }, { x, y + h - t, w, t }, { x, y, t, h }, { x + w - t, y, t, h } };
    for (int i = 0; i < 4; i++) {
        XMoveResizeWindow(dpy, preview[i], r[i].x, r[i].y, r[i].width, r[i].height);
        XMapRaised(dpy, preview[i]);
    }
    preview_shown = 1;
    XFlush(dpy);
}

static void hide_preview(void) {
    if (!preview_shown) return;
    for (int i = 0; i < 4; i++) XUnmapWindow(dpy, preview[i]);
    preview_shown = 0;
    XFlush(dpy);
}

static int at_trigger(int edge, int py) {   /* work area of the monitor the dragged window was on */
    int wx, wy, ww, wh; workarea(drag.fx + drag.fw / 2, drag.fy + drag.fh / 2, &wx, &wy, &ww, &wh);
    return edge == T ? py <= wy + 1 : py >= wy + wh - 1;
}

static void set_vert(Window client, long action) {   /* 0 remove, 1 add, 2 toggle */
    XEvent ev = {0};
    ev.xclient.type = ClientMessage; ev.xclient.window = client;
    ev.xclient.message_type = A_STATE; ev.xclient.format = 32;
    ev.xclient.data.l[0] = action; ev.xclient.data.l[1] = A_MAXV; ev.xclient.data.l[3] = 1;
    XSendEvent(dpy, root, False, SubstructureRedirectMask | SubstructureNotifyMask, &ev);
    XFlush(dpy);
    if (debug) fprintf(stderr, "vertical maximize %ld on 0x%lx\n", action, client);
}


static void restore_height(Window client, int frame_y, int frame_h) {
    Atom type; int fmt; unsigned long n, after; unsigned char *data = NULL;
    long top = 0, bottom = 0;
    if (XGetWindowProperty(dpy, client, XInternAtom(dpy, "_NET_FRAME_EXTENTS", False), 0, 4, False,
                           XA_CARDINAL, &type, &fmt, &n, &after, &data) == Success && data) {
        if (n >= 4) { top = ((long *)data)[2]; bottom = ((long *)data)[3]; }
        XFree(data);
    }
    XEvent ev = {0};
    ev.xclient.type = ClientMessage; ev.xclient.window = client;
    ev.xclient.message_type = XInternAtom(dpy, "_NET_MOVERESIZE_WINDOW", False); ev.xclient.format = 32;
    ev.xclient.data.l[0] = NorthWestGravity | (1 << 9) | (1 << 11) | (2 << 12);   /* y + height, from a pager */
    ev.xclient.data.l[2] = frame_y;
    ev.xclient.data.l[4] = frame_h - top - bottom;
    XSendEvent(dpy, root, False, SubstructureRedirectMask | SubstructureNotifyMask, &ev);
    XSync(dpy, False);
}

static void raw_press(Time t) {
    if (gated) return;
    Window r, c; int px, py, wx, wy; unsigned int mask;
    drag.active = 0;
    if (!query_ptr(&r, &c, &px, &py, &wx, &wy, &mask)) return;
    if (dirty) rebuild();
    const Frame *f = NULL;
    int e = edge_at(px, py, &f);
    if (debug && f) fprintf(stderr, "press %d,%d near 0x%lx frame %d,%d %dx%d edge %d\n", px, py, f->client, f->x, f->y, f->w, f->h, e);
    if (e == NONE || !f) return;
    if (!(shown && f->client == cur_client) && !resizable(f->client) && !has_atom(f->client, A_STATE, A_MAXV)) return;
    int fx, fy, fw, fh;
    if (!frame_geo(f->frame, &fx, &fy, &fw, &fh)) return;
    drag.active = 1; drag.edge = e; drag.client = f->client; drag.frame = f->frame;
    drag.px = px; drag.py = py; drag.fx = fx; drag.fw = fw; drag.fy = fy; drag.fh = fh; drag.t = t;
    if (debug) fprintf(stderr, "edge press %s on 0x%lx\n", e == T ? "top" : "bottom", f->client);
}

/* Run at most once per sampling interval (8 ms, with sample()), not once per raw motion event: a
 * 1000 Hz mouse used to cost one XQueryPointer round trip (and near the trigger two more) per event
 * for the whole drag of a top / bottom edge. */
static int drag_moved;          /* raw motion while drag.active, not looked at yet */
static void drag_motion(void) {
    if (gated) { drag_moved = 0; hide_preview(); return; }
    Window r, c; int px, py, wx, wy; unsigned int mask;
    drag_moved = 0;
    if (!query_ptr(&r, &c, &px, &py, &wx, &wy, &mask)) return;
    if (!(mask & Button1Mask)) return;
    if (abs(py - drag.py) > 4 && at_trigger(drag.edge, py)) {
        int fx, fy, fw, fh, ax, ay, aw, ah;
        if (frame_geo(drag.frame, &fx, &fy, &fw, &fh)) {
            workarea(drag.fx + drag.fw / 2, drag.fy + drag.fh / 2, &ax, &ay, &aw, &ah);
            show_preview(fx, ay, fw, ah);
        }
    } else hide_preview();
}

static void raw_release(Time t) {
    if (!drag.active) return;
    drag.active = 0;
    int was_preview = preview_shown;
    hide_preview();
    Window r, c; int px, py, wx, wy; unsigned int mask;
    if (!query_ptr(&r, &c, &px, &py, &wx, &wy, &mask)) return;
    struct timespec ts = { 0, 80 * 1000 * 1000 };   /* let xfwm4 finish its resize first */
    nanosleep(&ts, NULL);
    int fx, fy, fw, fh;
    if (!frame_geo(drag.frame, &fx, &fy, &fw, &fh)) return;
    int moved = abs(px - drag.px) > 4 || abs(py - drag.py) > 4;
    if (debug) fprintf(stderr, "release %d,%d (press %d,%d) preview %d trigger %d frame y %d->%d h %d->%d\n",
                       px, py, drag.px, drag.py, was_preview, at_trigger(drag.edge, py), drag.fy, fy, drag.fh, fh);
    if (moved) {
        /* a real edge resize: the opposite edge stayed where it was */
        /* the dragged edge moved, the opposite one stayed (within a few px: xfwm4 may snap or round
         * it, an exact-equality test made the maximize miss now and then). A move (title bar, tab
         * strip) shifts both edges and never counts. */
        int resized = fh != drag.fh &&
                      (drag.edge == T ? abs((fy + fh) - (drag.fy + drag.fh)) <= 24 : abs(fy - drag.fy) <= 24);
        if ((was_preview || at_trigger(drag.edge, py)) && resized) {
            /* as on the reference desktop: the size to come back to is the one from before the edge drag,
             * so put it back first (xfwm4 saves the restore size when maximizing) */
            restore_height(drag.client, drag.fy, drag.fh);
            set_vert(drag.client, 1);
        }
        lastclick.client = 0;
        return;
    }
    /* double-click on a top/bottom edge toggles vertical maximize */
    if (lastclick.client == drag.client && lastclick.edge == drag.edge && t - lastclick.t < 500 &&
        abs(px - lastclick.x) < 6 && abs(py - lastclick.y) < 6) {
        set_vert(drag.client, 2);
        lastclick.client = 0;
        return;
    }
    lastclick.client = drag.client; lastclick.edge = drag.edge; lastclick.x = px; lastclick.y = py; lastclick.t = t;
}

/* ---- Fullscreen / monitor-covering active window gate (Perf P0-2) ---- */
static Window active_win, active_frame;
static int xi_selected = -1;

static int is_own_win(Window w) {
    return w == strip || w == preview[0] || w == preview[1] || w == preview[2] || w == preview[3];
}

static Window read_active(void) {
    Atom type; int fmt; unsigned long n, after; unsigned char *data = NULL; Window w = 0;
    if (XGetWindowProperty(dpy, root, A_ACTIVE_WINDOW, 0, 1, False, XA_WINDOW,
                           &type, &fmt, &n, &after, &data) == Success && data) {
        if (n) w = ((Window *)data)[0];
        XFree(data);
    }
    return w;
}

static void set_xi_mask(int on) {
    if (xi_selected == on) return;
    unsigned char m[XIMaskLen(XI_LASTEVENT)] = {0};
    if (on) {
        XISetMask(m, XI_RawMotion);
        XISetMask(m, XI_RawButtonPress);
        XISetMask(m, XI_RawButtonRelease);
    }
    XIEventMask em = { XIAllMasterDevices, sizeof m, m };
    XISelectEvents(dpy, root, &em, 1);
    XFlush(dpy);
    xi_selected = on;
}

static int active_is_gated(void) {
    if (!active_win || active_win == root || is_own_win(active_win)) return 0;
    XWindowAttributes ca;
    if (!XGetWindowAttributes(dpy, active_win, &ca) || ca.map_state != IsViewable) return 0;
    if (has_atom(active_win, A_TYPE, A_TYPE_DESKTOP) || has_atom(active_win, A_TYPE, A_TYPE_DOCK)) return 0;
    if (has_atom(active_win, A_STATE, A_HIDDEN)) return 0;
    if (has_atom(active_win, A_STATE, A_FULL)) return 1;

    int fx, fy, fw, fh;
    if (active_frame && active_frame != active_win) {
        if (!frame_geo(active_frame, &fx, &fy, &fw, &fh)) return 0;
    } else {
        fx = ca.x; fy = ca.y;
        fw = ca.width + 2 * ca.border_width;
        fh = ca.height + 2 * ca.border_width;
    }

    int vx = fx, vy = fy, vw = fw, vh = fh;
    Track *t = track_of(active_win, 0);
    long fe[4] = {0}, ext[4] = {0};
    if (t) {
        if (!t->have_fe) read_fe(t);
        memcpy(fe, t->fe, sizeof fe);
        memcpy(ext, t->ext, sizeof ext);
    } else if (!active_frame || active_frame == active_win) {
        read_ext(active_win, ext);
    }
    if (!(fe[0] || fe[1] || fe[2] || fe[3])) {
        int tx = fx + (int)ext[0], ty = fy + (int)ext[2];
        int tw = fw - (int)ext[0] - (int)ext[1], th = fh - (int)ext[2] - (int)ext[3];
        if (tw >= 1 && th >= 1) { vx = tx; vy = ty; vw = tw; vh = th; }
    }

    if (!wa_valid) wa_refresh();
    if (nmons > 0) {
        for (int i = 0; i < nmons; i++) {
            if (vx <= mons[i].x && vy <= mons[i].y &&
                vx + vw >= mons[i].x + mons[i].w && vy + vh >= mons[i].y + mons[i].h)
                return 1;
        }
    } else {
        int sw = DisplayWidth(dpy, DefaultScreen(dpy)), sh = DisplayHeight(dpy, DefaultScreen(dpy));
        if (vx <= 0 && vy <= 0 && vx + vw >= sw && vy + vh >= sh) return 1;
    }
    return 0;
}

static void active_update(void) {
    Window prev = active_win;
    Window w = read_active();
    if (w != prev) {
        res_drop(prev);
        res_drop(w);
        active_win = w;
        if (active_win && active_win != root && !is_own_win(active_win) && !track_of(active_win, 0))
            XSelectInput(dpy, active_win, PropertyChangeMask);
    }
    if (active_win && active_win != root && !is_own_win(active_win)) {
        Track *t = track_of(active_win, 0);
        active_frame = (t && t->frame) ? t->frame : frame_of(active_win);
        if (!active_frame) active_frame = active_win;
    } else {
        active_frame = 0;
    }
    int want = active_is_gated();
    if (want != gated) {
        int was = gated;
        gated = want;
        if (gated) {
            pending = 0; drag_moved = 0; drag.active = 0;
            hide_preview();
            zone_lost("fullscreen");
            hide();
            set_xi_mask(0);
            if (debug) fprintf(stderr, "fullscreen gate on: 0x%lx, raw motion unselected\n", active_win);
        } else {
            set_xi_mask(1);
            if (was == 1) { dirty = 1; pending = 1; }
            if (debug) fprintf(stderr, "fullscreen gate off: 0x%lx, raw motion selected\n", active_win);
        }
    }
}

/* ---- Snap Assist (2026-11-15): tell the task switcher (nfua-alttab) when a window landed in a half / quarter ----
 * xfwm4 does the snapping itself (tile_on_move, Super+arrows) and sets no property for it, so a
 * snap is seen as a frame ConfigureNotify whose new rectangle is exactly one of xfwm4's tile
 * rectangles of the work area (and the old one was not). 150 ms later (button up, rectangle
 * still the same, the window is the active one) one line goes to the task switcher's socket:
 *   "snap <client> <area> <wx> <wy> <ww> <wh>"   area = left right topleft topright bottomleft bottomright
 * Nothing runs while nothing is configured. EDGE_GRAB_SNAP=0 turns it off. */
static int snap_on = 1;
static char snap_sock[256];                       /* the task switcher's socket */
static struct { Window frame; int area; } seen[128];
static int seen_next;
static Window snap_cand;
static double snap_check_ms;
static const char *AREAS[] = { "", "left", "right", "topleft", "topright", "bottomleft", "bottomright" };

/* xfwm4's tile rectangles (frame px): halves and quarters of the work area of the monitor the frame
 * is on (client.c clientNewTileSize: left / top = full / 2, right / bottom = the rest) */
static int tile_area(int x, int y, int w, int h) {
    int ax, ay, aw, ah; workarea(x + w / 2, y + h / 2, &ax, &ay, &aw, &ah);
    int hw = aw / 2, hh = ah / 2;
    int col = x == ax && w == hw ? 0 : x == ax + hw && w == aw - hw ? 1 : -1;
    if (col < 0) return 0;
    if (y == ay && h == ah) return 1 + col;
    if (y == ay && h == hh) return 3 + col;
    if (y == ay + hh && h == ah - hh) return 5 + col;
    return 0;
}

static int seen_area(Window f, int area, int store) {
    for (int i = 0; i < 128; i++) if (seen[i].frame == f) { int a = seen[i].area; if (store) seen[i].area = area; return a; }
    if (store) { seen[seen_next].frame = f; seen[seen_next].area = area; seen_next = (seen_next + 1) % 128; }
    return 0;
}

static int keep_quiet(Window frame);
static void snap_configure(Window f, int x, int y, int w, int h) {
    if (!snap_on || f == strip) return;
    int a = tile_area(x, y, w, h);
    if (keep_quiet(f)) { seen_area(f, a, 1); return; }   /* our own size keeping, not a snap */
    int was = seen_area(f, a, 1);
    if (a && a != was) { snap_cand = f; snap_check_ms = now_ms() + 150; }
    else if (f == snap_cand && !a) { snap_cand = 0; snap_check_ms = 0; }
}

static int snap_send_to(const char *snap_sock, const char *line) {   /* 1 = delivered */
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (s < 0) return 0;
    struct sockaddr_un sa = { .sun_family = AF_UNIX };
    int dfd = -1;
    if (strlen(snap_sock) < sizeof sa.sun_path) memcpy(sa.sun_path, snap_sock, strlen(snap_sock) + 1);
    else {                          /* too long for sun_path (tests in deep folders): through the folder */
        char dir[256]; snprintf(dir, sizeof dir, "%s", snap_sock);
        char *slash = strrchr(dir, '/');
        if (!slash) { close(s); return 0; }
        *slash = 0;
        dfd = open(dir, O_PATH | O_CLOEXEC);
        if (dfd < 0 || snprintf(sa.sun_path, sizeof sa.sun_path, "/proc/self/fd/%d/%.60s", dfd, slash + 1) >= (int)sizeof sa.sun_path) {
            if (dfd >= 0) close(dfd);
            close(s); return 0;
        }
    }
    int ok = connect(s, (struct sockaddr *)&sa, sizeof sa) == 0;
    if (dfd >= 0) close(dfd);
    if (ok) {
        ssize_t n = write(s, line, strlen(line)); (void)n;
        shutdown(s, SHUT_WR);
    } else if (debug) fprintf(stderr, "snap assist: nobody on %s\n", snap_sock);
    close(s);
    return ok;
}

static void snap_send(const char *line) {
    snap_send_to(snap_sock, line);
}

static void snap_check(void) {
    snap_check_ms = 0;
    Window f = snap_cand, r, c; int px, py, wx, wy; unsigned int mask;
    if (!f) return;
    if (query_ptr(&r, &c, &px, &py, &wx, &wy, &mask) && (mask & (Button1Mask | Button2Mask | Button3Mask))) {
        snap_check_ms = now_ms() + 100;                   /* still dragging: look again later */
        return;
    }
    snap_cand = 0;
    int x, y, w, h;
    if (!frame_geo(f, &x, &y, &w, &h)) return;
    int a = tile_area(x, y, w, h);
    if (!a) return;
    if (dirty) rebuild();
    Window client = 0;
    for (int j = 0; j < nframes; j++) if (frames[j].frame == f) client = frames[j].client;
    if (!client) return;
    Window active = read_active();
    if (client != active || has_atom(client, A_STATE, A_FULL)) return;
    int ax, ay, aw, ah; workarea(x + w / 2, y + h / 2, &ax, &ay, &aw, &ah);
    char line[160];
    snprintf(line, sizeof line, "snap %lu %s %d %d %d %d\n", client, AREAS[a], ax, ay, aw, ah);
    if (debug) fprintf(stderr, "snap assist: %s", line);
    snap_send(line);
}

static void snap_init(void) {
    const char *e = getenv("EDGE_GRAB_SNAP");
    if (e && !atoi(e)) { snap_on = 0; return; }
    if ((e = getenv("EDGE_GRAB_SNAP_SOCKET")) && *e) { snprintf(snap_sock, sizeof snap_sock, "%s", e); return; }
    /* the task switcher's socket (nfua-alttab): <runtime>/nfua-alttab<host>:<n>.sock (screen number dropped) */
    char d[128]; snprintf(d, sizeof d, "%s", DisplayString(dpy));
    char *colon = strrchr(d, ':');
    if (colon) { char *dot = strchr(colon, '.'); if (dot) *dot = 0; }
    for (char *p = d; *p; p++) if (*p == '/') *p = '_';
    const char *rt = getenv("XDG_RUNTIME_DIR");
    snprintf(snap_sock, sizeof snap_sock, "%s/nfua-alttab%s.sock", rt && *rt ? rt : "/tmp", d);
}

/* shell scale: EDGE_GRAB_SCALE, else $NFUA_SHELL_SCALE_FILE / $XDG_CONFIG_HOME/nfua/shell/scale.json
 * ({"scale": S}). No (valid) file: a fresh user's scale, as
 * nfua_common.scale.default_shell_scale(): $NFUA_SHELL_SCALE_DEFAULT (the harnesses), else 0 = "from the
 * screen" (screen_scale() once the display is open). Until Wave B2 this was a fixed 2, so a fresh 1366x768
 * or 1080p laptop got the zones of a 200 % screen. */
static double scale_default(void) {
    const char *e = getenv("NFUA_SHELL_SCALE_DEFAULT");
    double v = e && *e ? atof(e) : 0;
    if (!(v > 0)) return 0;
    v = (int)(v * 4 + 0.5) / 4.0;
    return v < 1 ? 1 : v > 4 ? 4 : v;
}

/* the scale a monitor of W x H px and WMM x HMM mm asks for: nfua_common.scale.fit_scale() (0.2.33): density
 * / 96 dpi in 0.25 steps (a step from 0.05 below it), 1 .. 3, never fewer than 720 logical pixels in height;
 * no believable size (none, a placeholder, width / height densities > 20 % apart): 2 from 2000 px high, else 1 */
static double fit_scale(int w, int h, int wmm, int hmm) {
    if (w <= 0 || h <= 0) return 1.0;
    double d = 0, s;
    if (wmm > 0 && hmm > 0) {
        double dh = w * 25.4 / wmm, dv = h * 25.4 / hmm, diff = dh > dv ? dh - dv : dv - dh;
        if (dh >= 50 && dh <= 600 && diff <= 0.2 * dh) d = dh;
    }
    s = d > 0 ? (int)((d / 96.0 + 0.05) * 4) / 4.0 : (h >= 2000 ? 2.0 : 1.0);
    if (s < 1) s = 1;
    if (s > 3) s = 3;
    while (s > 1.0 && h / s < 720) s -= 0.25;
    return s;
}

/* (w, h, wmm, hmm) of an EDID block's preferred mode: nfua_common.scale.edid_size(); 0 = none */
static int edid_size(const unsigned char *d, size_t n, int *w, int *h, int *wmm, int *hmm) {
    static const unsigned char head[8] = { 0, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0 };
    if (n < 128 || memcmp(d, head, 8)) return 0;
    const unsigned char *t = d + 54;
    if (t[0] == 0 && t[1] == 0) return 0;                       /* not a timing descriptor */
    *w = t[2] | ((t[4] & 0xF0) << 4); *h = t[5] | ((t[7] & 0xF0) << 4);
    *wmm = t[12] | ((t[14] & 0xF0) << 4); *hmm = t[13] | ((t[14] & 0x0F) << 8);
    if (!*wmm || !*hmm) { *wmm = d[21] * 10; *hmm = d[22] * 10; }   /* some write only the cm fields */
    return *w && *h;
}

/* the widest connected monitor from the kernel's EDID copies ($NFUA_SYSROOT/sys/class/drm/<connector>/edid,
 * as nfua_common.scale.screens()); 0 = none found */
static int drm_widest(int *bw, int *bh, int *bwmm, int *bhmm) {
    const char *sr = getenv("NFUA_SYSROOT");
    char base[400], p[700]; snprintf(base, sizeof base, "%s/sys/class/drm", sr && *sr ? sr : "");
    struct dirent **names = NULL; int n = scandir(base, &names, NULL, alphasort), found = 0;
    for (int i = 0; i < n; i++) {
        char st[32] = {0}; unsigned char ed[512]; size_t len = 0; FILE *f;
        snprintf(p, sizeof p, "%s/%s/status", base, names[i]->d_name);
        if ((f = fopen(p, "r"))) { if (!fgets(st, sizeof st, f)) st[0] = 0; fclose(f); }
        snprintf(p, sizeof p, "%s/%s/edid", base, names[i]->d_name);
        if (!strncmp(st, "connected", 9) && (st[9] == '\n' || !st[9]) && (f = fopen(p, "rb"))) { len = fread(ed, 1, sizeof ed, f); fclose(f); }
        int w, h, wmm, hmm;
        if (len && edid_size(ed, len, &w, &h, &wmm, &hmm) && w > *bw) { *bw = w; *bh = h; *bwmm = wmm; *bhmm = hmm; found = 1; }
        free(names[i]);
    }
    free(names);
    return found;
}

/* the screen's scale: fit_scale() of the widest connected monitor (its EDID; else RandR 1.5 monitors; else the
 * X screen itself); 1 with no size at all (the library's DEFAULT_SHELL_SCALE) */
static double screen_scale(void) {
    int best = -1, bw = 0, bh = 0, bwmm = 0, bhmm = 0;
    const char *how = "EDID";
    if (drm_widest(&bw, &bh, &bwmm, &bhmm)) best = 0;
    else if (rr_ok) {
        how = "RandR monitor";
        int c = 0; XRRMonitorInfo *m = XRRGetMonitors(dpy, DefaultRootWindow(dpy), True, &c);
        for (int i = 0; m && i < c; i++)
            if (m[i].width > bw) { best = i; bw = m[i].width; bh = m[i].height; bwmm = m[i].mwidth; bhmm = m[i].mheight; }
        if (m) XRRFreeMonitors(m);
    }
    if (best < 0) {
        int sn = DefaultScreen(dpy);
        how = "X screen";
        bw = DisplayWidth(dpy, sn); bh = DisplayHeight(dpy, sn); bwmm = DisplayWidthMM(dpy, sn); bhmm = DisplayHeightMM(dpy, sn);
    }
    double s = fit_scale(bw, bh, bwmm, bhmm);
    if (debug) fprintf(stderr, "scale from the screen (%s): %dx%d px, %dx%d mm -> %.2f\n", how, bw, bh, bwmm, bhmm, s);
    return s;
}

static double shell_scale(void) {
    const char *e = getenv("EDGE_GRAB_SCALE");
    if (e && atof(e) >= 1 && atof(e) <= 4) return atof(e);
    char path[512], base[400]; const char *f = getenv("NFUA_SHELL_SCALE_FILE"), *cfg = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
    if (cfg && *cfg) snprintf(base, sizeof base, "%s", cfg);
    else snprintf(base, sizeof base, "%s/.config", home ? home : "");
    FILE *fp = NULL;
    if (f && *f) { snprintf(path, sizeof path, "%s", f); fp = fopen(path, "r"); }
    else {
        snprintf(path, sizeof path, "%s/nfua/shell/scale.json", base); fp = fopen(path, "r");
    }
    if (!fp) return scale_default();
    char buf[256] = {0}; size_t n = fread(buf, 1, sizeof buf - 1, fp); fclose(fp); buf[n] = 0;
    char *k = strstr(buf, "\"scale\"");
    if (!k || !(k = strchr(k, ':'))) return scale_default();
    double v = atof(k + 1);
    return v >= 1 && v <= 4 ? v : scale_default();
}

static void zone_sizes(double sc) {
    OUTLINE = (int)(4 * sc + 0.5);
    FRAMEPX = (int)(4 * sc + 0.5) + (int)(3 + sc + 0.5);       /* 8 / 11 / 13 / 16 at 1 / 1.5 / 2 / 2.5 */
    const char *e;
    if ((e = getenv("EDGE_GRAB_FRAME")) && atoi(e) > 0) FRAMEPX = atoi(e);
    IN_TOP = FRAMEPX;
    CORNER = (int)(12 * sc + 0.5);
    if ((e = getenv("EDGE_GRAB_CORNER")) && atoi(e) > 0) CORNER = atoi(e);
    if (debug) fprintf(stderr, "scale %.2f: zone %d px, inner top %d px, corner %d px, outline %d px\n", sc, FRAMEPX, IN_TOP, CORNER, OUTLINE);
}

/* ---- Keep the visible size over a compositor switch (2026-11-20) ----
 * Client-side decorated windows (Chrome, Electron, GTK CSD) keep an invisible shadow margin inside
 * their X window while a compositor runs (_GTK_FRAME_EXTENTS) and drop it when none does: Chromium
 * changes the extents and keeps the X geometry (the visible window shrinks / grows by the margin),
 * GTK resizes its X window by the margin (the visible window shifts). xfwm4 turns its compositor on
 * or off by taking / releasing the _NET_WM_CM_S<screen> selection (Presets' Max beauty, F12, Settings,
 * xfconf all end there), so that selection is watched with XFixes. On a switch, every tracked client
 * that is not maximized (both ways) or fullscreen remembers its visible rectangle = X geometry minus
 * its extents, as known from the events BEFORE the switch (a live read could already hold the app's
 * reaction). When its extents then change within KEEP_WINDOW_MS, the geometry is set back to that
 * visible rectangle plus the new extents, once, after KEEP_SETTLE_MS without further changes (GTK
 * resizes in steps). One correction per window per switch, then nothing; extents changes outside a
 * switch window (Chrome drops its extents on maximize / unmaximize) are never touched. Maximized
 * windows (either way: xfwm4's tiles, the vertical maximize) stay xfwm4's: it ends that state on any
 * configure request, even one with only x / width, and its restore size would be lost. Setting: "keep_size_on_compositor_switch" in
 * $XDG_CONFIG_HOME/nfua/edge-grab/settings.json (true by default; read at every switch, no restart),
 * env EDGE_GRAB_KEEP_SIZE=0 turns it off for the process. */
#define KEEP_WINDOW_MS 3000
#define KEEP_SETTLE_MS 120
static int xf_ok, xf_event, cm_on = -1;
static double keep_until;                      /* end of the current switch window, 0 = none */

static int keep_quiet(Window frame) {
    Track *t = track_of(0, frame);
    return t && (t->pending || now_ms() < t->quiet_until);
}

/* a bool from $XDG_CONFIG_HOME/nfua/edge-grab/settings.json (read each time: no restart needed);
 * env = 0 turns it off for the process; no file / no key = def */
static int setting_bool(const char *key, const char *env, int def) {
    const char *e = getenv(env);
    if (e && *e && !atoi(e)) return 0;
    char path[512]; const char *cfg = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
    if (cfg && *cfg) snprintf(path, sizeof path, "%s/nfua/edge-grab/settings.json", cfg);
    else snprintf(path, sizeof path, "%s/.config/nfua/edge-grab/settings.json", home ? home : "");
    FILE *fp = fopen(path, "r");
    if (!fp) return def;
    char buf[2048] = {0}; size_t n = fread(buf, 1, sizeof buf - 1, fp); fclose(fp); buf[n] = 0;
    char q[96]; snprintf(q, sizeof q, "\"%s\"", key);
    char *k = strstr(buf, q);
    if (!k || !(k = strchr(k + strlen(q), ':'))) return def;
    for (k++; *k == ' ' || *k == '\t' || *k == '\n' || *k == '\r'; k++) ;
    if (!strncmp(k, "false", 5) || *k == '0') return 0;
    if (!strncmp(k, "true", 4) || *k == '1') return 1;
    return def;
}
static int keep_enabled(void) { return setting_bool("keep_size_on_compositor_switch", "EDGE_GRAB_KEEP_SIZE", 1); }

/* ---- No invisible borders (2026-11-20) ----
 * Chromium (Chrome, Electron) and GTK only draw the invisible shadow margin of their own window frame
 * when the window manager lists _GTK_FRAME_EXTENTS in the root _NET_SUPPORTED (Chromium
 * X11Window::CanSetDecorationInsets -> WmSupportsHint; GTK gdk_x11_screen_supports_net_wm_hint).
 * Without it they draw a plain frame that touches the X window's edge, compositor on or off, so the
 * window keeps its size over a compositor switch and there is no transparent rim to show black or get
 * xfwm4's shadow drawn around it. xfwm4 writes _NET_SUPPORTED only at its start, so edge-grab takes
 * the atom out at its own start and again whenever the property changes (an xfwm4 restart), and puts
 * it back when it quits or the setting is turned off. A window created before keeps its margin until
 * their next frame update (maximize / unmaximize) or until they are reopened. xfwm4 itself still reads
 * the extents of every client. Setting "no_invisible_borders" in settings.json (true by default),
 * env EDGE_GRAB_NO_INVISIBLE_BORDERS=0. */
static Atom A_SUPPORTED;
static int hint_stripped;                       /* we removed it and it is still out */

static int supported_list(Atom **out, unsigned long *n) {
    Atom type; int fmt; unsigned long after; unsigned char *data = NULL;
    *out = NULL; *n = 0;
    if (XGetWindowProperty(dpy, root, A_SUPPORTED, 0, 4096, False, XA_ATOM, &type, &fmt, n, &after, &data) != Success || !data) return 0;
    if (type != XA_ATOM || fmt != 32) { XFree(data); *n = 0; return 0; }
    *out = (Atom *)data;
    return 1;
}

static void borders_apply(void) {
    int want = setting_bool("no_invisible_borders", "EDGE_GRAB_NO_INVISIBLE_BORDERS", 1);
    Atom *a; unsigned long n;
    if (!supported_list(&a, &n)) return;                       /* no window manager list (yet) */
    unsigned long k = 0; int there = 0;
    for (unsigned long i = 0; i < n; i++) if (a[i] == A_GTK_EXT) there = 1;
    if (want && there) {
        for (unsigned long i = 0; i < n; i++) if (a[i] != A_GTK_EXT) a[k++] = a[i];
        XChangeProperty(dpy, root, A_SUPPORTED, XA_ATOM, 32, PropModeReplace, (unsigned char *)a, (int)k);
        hint_stripped = 1;
        if (debug) fprintf(stderr, "no invisible borders: _GTK_FRAME_EXTENTS taken out of _NET_SUPPORTED\n");
    } else if (!want && !there && hint_stripped) {
        XChangeProperty(dpy, root, A_SUPPORTED, XA_ATOM, 32, PropModeAppend, (unsigned char *)&A_GTK_EXT, 1);
        hint_stripped = 0;
        if (debug) fprintf(stderr, "no invisible borders off: _GTK_FRAME_EXTENTS back in _NET_SUPPORTED\n");
    }
    XFree(a);
    XFlush(dpy);
}

static void borders_restore(void) {             /* at quit: leave the list as xfwm4 wrote it */
    if (!hint_stripped) return;
    Atom *a; unsigned long n; int there = 0;
    if (!supported_list(&a, &n)) return;
    for (unsigned long i = 0; i < n; i++) if (a[i] == A_GTK_EXT) there = 1;
    XFree(a);
    if (!there) XChangeProperty(dpy, root, A_SUPPORTED, XA_ATOM, 32, PropModeAppend, (unsigned char *)&A_GTK_EXT, 1);
    hint_stripped = 0;
    XSync(dpy, False);
}

/* the tracked clients follow _NET_CLIENT_LIST (also hidden ones); property events on each client */
static void tracks_sync(void) {
    Atom type; int fmt; unsigned long nc = 0, after; unsigned char *data = NULL;
    Window *cl = NULL;
    if (XGetWindowProperty(dpy, root, A_CLIENT_LIST, 0, 4096, False, XA_WINDOW, &type, &fmt, &nc, &after, &data) == Success && data)
        cl = (Window *)data;
    for (int i = 0; i < ntracks; ) {                 /* drop the ones that left */
        int there = 0;
        for (unsigned long j = 0; j < nc; j++) if (cl[j] == tracks[i].client) { there = 1; break; }
        if (there) { i++; continue; }
        res_drop(tracks[i].client);
        tracks[i] = tracks[--ntracks];
    }
    for (unsigned long j = 0; j < nc; j++) {
        if (track_of(cl[j], 0)) continue;
        XSelectInput(dpy, cl[j], PropertyChangeMask);    /* before reading, so no change is missed */
        if (!track_add(cl[j])) track_retry = 1;
    }
    clist = realloc(clist, (nc ? nc : 1) * sizeof(Window)); nclist = nc;
    if (nc) memcpy(clist, cl, nc * sizeof(Window));
    if (cl) XFree(cl);
}

static int normal_type(Window c) {
    Atom type; int fmt; unsigned long n, after; unsigned char *data = NULL; int ok = 1;
    if (XGetWindowProperty(dpy, c, A_TYPE, 0, 16, False, XA_ATOM, &type, &fmt, &n, &after, &data) == Success && data) {
        if (n) { Atom t = ((Atom *)data)[0]; ok = (t == A_NORMAL || t == A_DIALOG || t == A_UTILITY); }
        XFree(data);
    }
    return ok;
}

static int xfwm_framed(Window c) {               /* xfwm4 draws its frame: nothing of ours to keep */
    Atom type; int fmt; unsigned long n, after; unsigned char *data = NULL; int framed = 0;
    if (XGetWindowProperty(dpy, c, A_NET_FE, 0, 4, False, XA_CARDINAL, &type, &fmt, &n, &after, &data) == Success && data) {
        if (n >= 4) for (int i = 0; i < 4; i++) if (((long *)data)[i]) framed = 1;
        XFree(data);
    }
    return framed;
}

static void cm_changed(int on) {
    int was = cm_on; cm_on = on;
    borders_apply();
    if (was < 0 || was == on) return;
    if (!keep_enabled()) { if (debug) fprintf(stderr, "compositor %s: size keeping off\n", on ? "on" : "off"); return; }
    double t = now_ms(); int n = 0;
    keep_until = t + KEEP_WINDOW_MS;
    for (int i = 0; i < ntracks; i++) {
        Track *k = &tracks[i];
        k->pending = 0; k->check_ms = 0;
        if (!normal_type(k->client) || xfwm_framed(k->client) || has_atom(k->client, A_STATE, A_FULL) ||
            has_atom(k->client, A_STATE, A_MAXV) || has_atom(k->client, A_STATE, A_MAXH)) continue;
        k->vis = (Rect){ k->x + k->ext[0], k->y + k->ext[2], k->w - k->ext[0] - k->ext[1], k->h - k->ext[2] - k->ext[3] };
        if (k->vis.w < 1 || k->vis.h < 1) continue;
        memcpy(k->old_ext, k->ext, sizeof k->ext);
        k->pending = 1; n++;
    }
    if (debug) fprintf(stderr, "compositor %s: keeping the visible size of %d windows for %d ms\n", on ? "on" : "off", n, KEEP_WINDOW_MS);
}

static void keep_check(Track *k) {
    k->check_ms = 0;
    if (!k->pending) return;
    if (now_ms() > keep_until) { k->pending = 0; return; }
    long e[4]; read_ext(k->client, e);
    if (!memcmp(e, k->old_ext, sizeof e)) return;   /* extents not changed (yet): nothing of ours */
    k->pending = 0;                                   /* one correction per window per switch */
    if (has_atom(k->client, A_STATE, A_MAXV) || has_atom(k->client, A_STATE, A_MAXH) || has_atom(k->client, A_STATE, A_FULL)) return;
    int x, y, w, h;
    if (!frame_geo(k->frame, &x, &y, &w, &h)) return;
    int tx = k->vis.x - e[0], ty = k->vis.y - e[2], tw = k->vis.w + e[0] + e[1], th = k->vis.h + e[2] + e[3];

    if (debug) fprintf(stderr, "keep 0x%lx: extents %ld,%ld,%ld,%ld -> %ld,%ld,%ld,%ld, frame %d,%d %dx%d -> %d,%d %dx%d\n",
                       k->client, k->old_ext[0], k->old_ext[1], k->old_ext[2], k->old_ext[3], e[0], e[1], e[2], e[3],
                       x, y, w, h, tx, ty, tw, th);
    if (tx == x && ty == y && tw == w && th == h) return;
    k->quiet_until = now_ms() + 1000;                /* the ConfigureNotify that follows is no snap */
    XEvent ev = {0};
    ev.xclient.type = ClientMessage; ev.xclient.window = k->client;
    ev.xclient.message_type = XInternAtom(dpy, "_NET_MOVERESIZE_WINDOW", False); ev.xclient.format = 32;
    /* north-west gravity (no xfwm4 frame, so client = frame), x y w h, source 2 (pager) */
    ev.xclient.data.l[0] = NorthWestGravity | (0xf << 8) | (2 << 12);
    ev.xclient.data.l[1] = tx; ev.xclient.data.l[2] = ty; ev.xclient.data.l[3] = tw; ev.xclient.data.l[4] = th;
    XSendEvent(dpy, root, False, SubstructureRedirectMask | SubstructureNotifyMask, &ev);
    XFlush(dpy);
}

static void keep_touch(Track *k) {                   /* an extents / geometry event of a pending window */
    if (k && k->pending) k->check_ms = now_ms() + KEEP_SETTLE_MS;
}

static void keep_init(void) {
    char cm[32]; snprintf(cm, sizeof cm, "_NET_WM_CM_S%d", DefaultScreen(dpy));
    A_CM = XInternAtom(dpy, cm, False);
    A_GTK_EXT = XInternAtom(dpy, "_GTK_FRAME_EXTENTS", False);
    A_NET_FE = XInternAtom(dpy, "_NET_FRAME_EXTENTS", False);
    A_SUPPORTED = XInternAtom(dpy, "_NET_SUPPORTED", False);
    borders_apply();
    int er;
    if (!XFixesQueryExtension(dpy, &xf_event, &er)) { fprintf(stderr, "edge-grab: no XFixes, size keeping off\n"); return; }
    xf_ok = 1;
    XFixesSelectSelectionInput(dpy, root, A_CM, XFixesSetSelectionOwnerNotifyMask |
                               XFixesSelectionWindowDestroyNotifyMask | XFixesSelectionClientCloseNotifyMask);
    cm_on = XGetSelectionOwner(dpy, A_CM) != None;
}

int main(void) {
    const char *e;
    debug = getenv("EDGE_GRAB_DEBUG") ? atoi(getenv("EDGE_GRAB_DEBUG")) : 0;
    double scale = shell_scale();
    if (scale > 0) zone_sizes(scale);
    else if (debug) fprintf(stderr, "scale: no scale file, taken from the screen once the display is open\n");
    if ((e = getenv("EDGE_GRAB_OUT")) && atoi(e) > 0) OUT_FIXED = atoi(e);
    debug = getenv("EDGE_GRAB_DEBUG") ? atoi(getenv("EDGE_GRAB_DEBUG")) : 0;
    /* X slow or restarting: wait for it, a few tries, then end cleanly (exit 0, or 75 for an
     * outside restarter): no "no display" exit 1 that systemd's Restart= would run in a loop (xwait.h) */
    dpy = xwait_start("edge-grab", "NFUA_EDGE_GRAB_DISPLAY_TRIES", "NFUA_EDGE_GRAB_DISPLAY_PAUSE");
    XSetErrorHandler(xerr);
    root = DefaultRootWindow(dpy);
    int op, ev, er, maj = 2, min = 2;
    if (!XQueryExtension(dpy, "XInputExtension", &op, &ev, &er) || XIQueryVersion(dpy, &maj, &min) != Success) {
        fprintf(stderr, "edge-grab: no XInput2\n"); return 1;
    }
#define ATOM(v, n) v = XInternAtom(dpy, n, False)
    ATOM(A_CLIENT_LIST, "_NET_CLIENT_LIST"); ATOM(A_ALLOWED, "_NET_WM_ALLOWED_ACTIONS");
    ATOM(A_RESIZE, "_NET_WM_ACTION_RESIZE"); ATOM(A_STATE, "_NET_WM_STATE");
    ATOM(A_FULL, "_NET_WM_STATE_FULLSCREEN"); ATOM(A_MAXV, "_NET_WM_STATE_MAXIMIZED_VERT");
    ATOM(A_MAXH, "_NET_WM_STATE_MAXIMIZED_HORZ"); ATOM(A_HIDDEN, "_NET_WM_STATE_HIDDEN");
    ATOM(A_TYPE, "_NET_WM_WINDOW_TYPE"); ATOM(A_NORMAL, "_NET_WM_WINDOW_TYPE_NORMAL");
    ATOM(A_DIALOG, "_NET_WM_WINDOW_TYPE_DIALOG"); ATOM(A_UTILITY, "_NET_WM_WINDOW_TYPE_UTILITY");
    ATOM(A_MOVERESIZE, "_NET_WM_MOVERESIZE"); ATOM(A_TOUCH, "_EDGE_GRAB_TIME"); ATOM(A_WORKAREA, "_NET_WORKAREA");
    ATOM(A_STRUT, "_NET_WM_STRUT"); ATOM(A_STRUT_PARTIAL, "_NET_WM_STRUT_PARTIAL");
    ATOM(A_ACTIVE_WINDOW, "_NET_ACTIVE_WINDOW"); ATOM(A_TYPE_DESKTOP, "_NET_WM_WINDOW_TYPE_DESKTOP");
    ATOM(A_TYPE_DOCK, "_NET_WM_WINDOW_TYPE_DOCK"); ATOM(A_MOTIF_HINTS, "_MOTIF_WM_HINTS");
    { int rerr, rmaj = 0, rmin = 0;
      if (XRRQueryExtension(dpy, &rr_event, &rerr) && XRRQueryVersion(dpy, &rmaj, &rmin) && (rmaj > 1 || (rmaj == 1 && rmin >= 5))) {
          rr_ok = 1; XRRSelectInput(dpy, root, RRScreenChangeNotifyMask | RRCrtcChangeNotifyMask |
                                    RROutputChangeNotifyMask | RRResourceChangeNotifyMask);
      } }
    if (scale <= 0) zone_sizes(screen_scale());
    unsigned int shapes[8] = { XC_top_left_corner, XC_top_side, XC_top_right_corner, XC_right_side,
                               XC_bottom_right_corner, XC_bottom_side, XC_bottom_left_corner, XC_left_side };
    for (int i = 0; i < 8; i++) cursors[i] = XCreateFontCursor(dpy, shapes[i]);

    XSetWindowAttributes sa = { .override_redirect = True,
                                .event_mask = ButtonPressMask | ButtonReleaseMask | ButtonMotionMask | LeaveWindowMask };
    strip = XCreateWindow(dpy, root, 0, 0, 1, 1, 0, 0, InputOnly, CopyFromParent,
                          CWOverrideRedirect | CWEventMask, &sa);
    XStoreName(dpy, strip, "edge-grab");
    {
        XColor col; Colormap cm = DefaultColormap(dpy, DefaultScreen(dpy));
        unsigned long px = WhitePixel(dpy, DefaultScreen(dpy));
        if (XParseColor(dpy, cm, "#9ec9f0", &col) && XAllocColor(dpy, cm, &col)) px = col.pixel;
        XSetWindowAttributes pa = { .override_redirect = True, .background_pixel = px };
        for (int i = 0; i < 4; i++) {
            preview[i] = XCreateWindow(dpy, root, 0, 0, 1, 1, 0, CopyFromParent, InputOutput, CopyFromParent,
                                       CWOverrideRedirect | CWBackPixel, &pa);
            XStoreName(dpy, preview[i], "edge-grab-preview");
        }
    }
    if ((e = getenv("EDGE_GRAB_IN_TOP")) && atoi(e) >= 0) IN_TOP = atoi(e);
    XClassHint ch = { "edge-grab", "edge-grab" }; XSetClassHint(dpy, strip, &ch);

    snap_init();
    keep_init();
    XSelectInput(dpy, root, SubstructureNotifyMask | PropertyChangeMask);
    tracks_sync();                      /* after the root's events are on: no client change is missed */
    wa_refresh();                       /* now, not at the first window event (Snap Assist asks for it there) */
    active_update();                    /* selects XI_RawMotion unless a fullscreen/monitor-covering window is active */
    XFlush(dpy);

    struct sigaction sg = { .sa_handler = on_sig }; sigaction(SIGTERM, &sg, 0); sigaction(SIGINT, &sg, 0); sigaction(SIGHUP, &sg, 0);
    /* the signals stay blocked except inside pselect(): one that came while busy ends the wait at
     * once instead of being lost before a wait with no timeout (it then never quit on SIGTERM) */
    sigset_t blocked, waitmask;
    sigemptyset(&blocked); sigaddset(&blocked, SIGTERM); sigaddset(&blocked, SIGINT); sigaddset(&blocked, SIGHUP);
    sigprocmask(SIG_BLOCK, &blocked, &waitmask);
    int fd = ConnectionNumber(dpy);
    pending = 0;
    double last = 0;
    while (!quit_flag) {
        while (XPending(dpy)) {
            XEvent x; XNextEvent(dpy, &x);
            if (x.type == GenericEvent && x.xcookie.extension == op) {
                if (XGetEventData(dpy, &x.xcookie)) {
                    XIRawEvent *re = x.xcookie.data;
                    if (x.xcookie.evtype == XI_RawButtonPress && re->detail == 1) raw_press(re->time);
                    else if (x.xcookie.evtype == XI_RawButtonRelease && re->detail == 1) {
                        zone_lost("button up");     /* the strip's own release (later in the queue) needs nothing more */
                        raw_release(re->time);
                        if (handed_client) stuck_check_ms = now_ms() + 40;
                    }
                    else if (x.xcookie.evtype == XI_RawMotion) { if (!gated) { pending = 1; if (drag.active) drag_moved = 1; } }
                    XFreeEventData(dpy, &x.xcookie);
                }
            } else if (x.type == ButtonPress && x.xbutton.window == strip) {
                if (x.xbutton.button == Button1) zone_press(x.xbutton.x_root, x.xbutton.y_root, x.xbutton.time);
            } else if (x.type == ButtonRelease && x.xbutton.window == strip) {
                if (x.xbutton.button == Button1) zone_release();
            } else if (x.type == MotionNotify && x.xmotion.window == strip) {
                zone_motion(x.xmotion.x_root, x.xmotion.y_root);
            } else if (x.type == LeaveNotify && x.xcrossing.window == strip) {
                if (x.xcrossing.mode == NotifyGrab || x.xcrossing.mode == NotifyUngrab) zone_lost("grab changed");
            } else if (x.type == ConfigureNotify || x.type == MapNotify || x.type == UnmapNotify ||
                       x.type == CreateNotify || x.type == DestroyNotify || x.type == ReparentNotify ||
                       x.type == GravityNotify || x.type == CirculateNotify) {
                Window w = x.type == ConfigureNotify ? x.xconfigure.window : x.type == MapNotify ? x.xmap.window :
                           x.type == UnmapNotify ? x.xunmap.window : x.type == CreateNotify ? x.xcreatewindow.window :
                           x.type == DestroyNotify ? x.xdestroywindow.window : x.type == ReparentNotify ? x.xreparent.window :
                           x.type == GravityNotify ? x.xgravity.window : x.xcirculate.window;
                if (w == strip) continue;                     /* our own strip: nothing changed for us */
                if (x.type == DestroyNotify) {
                    res_drop(w);
                    Track *tk = track_of(0, w);
                    if (tk) res_drop(tk->client);
                } else if (x.type == ReparentNotify) {
                    Track *tk = track_of(x.xreparent.window, 0);
                    if (tk) res_drop(tk->client);
                }
                if (x.type == ConfigureNotify && x.xconfigure.event == root)
                    snap_configure(x.xconfigure.window, x.xconfigure.x, x.xconfigure.y,
                                   x.xconfigure.width + 2 * x.xconfigure.border_width,
                                   x.xconfigure.height + 2 * x.xconfigure.border_width);
                if (x.type == ConfigureNotify && x.xconfigure.event == root) {
                    Track *k = track_of(0, x.xconfigure.window);
                    if (k) { k->x = x.xconfigure.x; k->y = x.xconfigure.y;
                             k->w = x.xconfigure.width + 2 * x.xconfigure.border_width;
                             k->h = x.xconfigure.height + 2 * x.xconfigure.border_width; keep_touch(k); }
                }
                int ours = w == preview[0] || w == preview[1] || w == preview[2] || w == preview[3];
                int here = ours || kid_event(&x);             /* can it change what is under the pointer? */
                dirty = 1;
                if (!gated && (here || shown)) pending = 1;
                if (nmons > 1) wa_valid = 0;                  /* one monitor: _NET_WORKAREA + RandR only */
                if (active_win && (w == active_win || w == active_frame) && x.type != CreateNotify)
                    active_update();
            } else if (x.type == PropertyNotify && x.xproperty.window == root) {
                if (x.xproperty.atom == A_CLIENT_LIST) { dirty = 1; tracks_sync(); wa_valid = 0; active_update(); }
                else if (x.xproperty.atom == A_WORKAREA) { wa_valid = 0; }
                else if (x.xproperty.atom == A_SUPPORTED) { borders_apply(); }                /* xfwm4 (re)started: take it out again */
                else if (x.xproperty.atom == A_ACTIVE_WINDOW) { active_update(); }
            } else if (x.type == PropertyNotify && x.xproperty.window != root) {
                Atom pa = x.xproperty.atom;
                Window pw = x.xproperty.window;
                if (pa == A_ALLOWED || pa == A_TYPE || pa == A_STATE ||
                    pa == XA_WM_NORMAL_HINTS || pa == A_MOTIF_HINTS) {
                    res_drop(pw);
                    if (!gated && shown && pw == cur_client) pending = 1;
                }
                if (pa == A_GTK_EXT || pa == A_NET_FE) {
                    Track *k = track_of(pw, 0);
                    if (k && pa == A_GTK_EXT) { read_ext(k->client, k->ext); keep_touch(k); }
                    if (k && pa == A_NET_FE) read_fe(k);
                    dirty = 1;                      /* the visible edge moved: zones follow */
                    Kid *f = k && k->frame ? kid_find(k->frame) : NULL;
                    if (!gated && k && (shown || !f || near_ptr(f))) pending = 1;
                }
                if (pa == A_STRUT || pa == A_STRUT_PARTIAL || pa == A_STATE) {
                    if (nmons > 1) wa_valid = 0;    /* a dock's strut, or a hidden one: per-monitor work areas */
                }
                if (pw == active_win && (pa == A_STATE || pa == A_TYPE || pa == A_GTK_EXT || pa == A_NET_FE))
                    active_update();
            } else if (xf_ok && x.type == xf_event + XFixesSelectionNotify) {
                XFixesSelectionNotifyEvent *se = (XFixesSelectionNotifyEvent *)&x;
                if (se->selection == A_CM)
                    cm_changed(se->subtype == XFixesSetSelectionOwnerNotify && se->owner != None);
            } else if (rr_ok && (x.type == rr_event + RRScreenChangeNotify || x.type == rr_event + RRNotify)) {
                XRRUpdateConfiguration(&x); wa_valid = 0; active_update();
            }
        }
        double t = now_ms();
        if (!gated && pending && t - last >= 8) {
            sample(); last = t; pending = 0;
            if (drag_moved && drag.active) drag_motion();
        }
        if (stuck_check_ms && t >= stuck_check_ms) stuck_check();
        if (snap_check_ms && t >= snap_check_ms) snap_check();
        double keep_ms = -1;
        if (keep_until) {
            if (t > keep_until) { keep_until = 0; for (int i = 0; i < ntracks; i++) tracks[i].pending = 0; }
            for (int i = 0; i < ntracks; i++)
                if (tracks[i].check_ms) {
                    if (t >= tracks[i].check_ms) keep_check(&tracks[i]);
                    else if (keep_ms < 0 || tracks[i].check_ms < keep_ms) keep_ms = tracks[i].check_ms;
                }
        }
        fd_set fds; FD_ZERO(&fds); FD_SET(fd, &fds);
        double wait = (!gated && pending) ? 8 - (t - last) : -1;
        if (stuck_check_ms && (wait < 0 || stuck_check_ms - t < wait)) wait = stuck_check_ms - t;
        if (snap_check_ms && (wait < 0 || snap_check_ms - t < wait)) wait = snap_check_ms - t;
        if (keep_ms >= 0 && (wait < 0 || keep_ms - t < wait)) wait = keep_ms - t;
        if (keep_until && (wait < 0 || keep_until + 1 - t < wait)) wait = keep_until + 1 - t;   /* end of the window */
        if (wait > 999) wait = 999;                                                         /* tv_nsec < 1 s */
        struct timespec tv = { 0, wait > 0 ? (long)(wait * 1000000) : 0 };
        pselect(fd + 1, &fds, NULL, NULL, wait >= 0 ? &tv : NULL, &waitmask);
    }
    borders_restore();
    XDestroyWindow(dpy, strip);
    for (int i = 0; i < 4; i++) XDestroyWindow(dpy, preview[i]);
    XCloseDisplay(dpy);
    return 0;
}
