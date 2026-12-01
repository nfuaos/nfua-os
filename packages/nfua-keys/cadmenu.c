/* cadmenu.c - the bare Ctrl+Alt+Del fallback menu (see cadmenu.h).
 *
 * One override-redirect window the size of the primary monitor, black, white text (Xft, the shell's
 * ui font role at 16 px x scale, no antialiasing; core font fallback). Scale = Xft.dpi / 96 from the root's
 * RESOURCE_MANAGER (read again at each opening), else 1. Never grabs: keys and clicks come from
 * the raw events of nfua-keys-watch, so no X request here can block on another client.
 */
#define _GNU_SOURCE
#include "cadmenu.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <X11/Xatom.h>
#include <X11/XKBlib.h>
#include <X11/keysym.h>
#include <X11/Xft/Xft.h>
#include <X11/extensions/Xrandr.h>

#define NROWS 6                     /* 1-5 and the Esc row */

static Window win;
static int up, sel = 1, pressed_row;
static int mx, my, mw, mh;          /* the monitor */
static double scale = 1;
static struct cadmenu_info info;
static XftFont *font;
static XFontStruct *core;
static XftDraw *draw;
static XftColor white, black, grey;
static GC gc;
static int colors_ok;
/* layout */
static int title_max = 60;          /* characters of the title shown; shrunk until the row fits */
static int lx, ly_head, ly_rows[NROWS + 1], ly_foot, lh, keycol, labelw, blockw, pad;

static const char *HEAD = "Ctrl+Alt+Del window is not answering.";
static const char *FOOT = "Frozen screen: Ctrl+Alt+F3 opens a text console.";
static const char *KEYS[NROWS + 1] = {"", "1", "2", "3", "4", "5", "Esc"};
static const char *LABELS[NROWS + 1] = {"", "Task Manager", "Force-kill the focused app", "Restart the window manager",
                                        "Restart the Ctrl+Alt+Del window", "Sign out", "Close this menu"};

int cadmenu_up(void) { return up; }
Window cadmenu_window(void) { return up ? win : None; }
int cadmenu_selected(void) { return sel; }

static double read_scale(Display *d)
{
    double s = 1;
    Atom type; int fmt; unsigned long n, left; unsigned char *data = NULL;
    if (XGetWindowProperty(d, DefaultRootWindow(d), XA_RESOURCE_MANAGER, 0, 100000, False, XA_STRING,
                           &type, &fmt, &n, &left, &data) == Success && data) {
        const char *p = (const char *)data;
        while (p && *p) {
            if (!strncmp(p, "Xft.dpi:", 8)) {
                double dpi = atof(p + 8);
                if (dpi >= 48 && dpi <= 960) s = dpi / 96.0;
                break;
            }
            p = strchr(p, '\n');
            if (p) p++;
        }
        XFree(data);
    }
    return s < 1 ? 1 : s;
}

static void monitor(Display *d)
{
    int scr = DefaultScreen(d);
    mx = my = 0; mw = DisplayWidth(d, scr); mh = DisplayHeight(d, scr);
    int ev, er;
    if (!XRRQueryExtension(d, &ev, &er)) return;
    Window root = DefaultRootWindow(d);
    XRRScreenResources *res = XRRGetScreenResourcesCurrent(d, root);
    if (!res) return;
    RROutput prim = XRRGetOutputPrimary(d, root);
    if (prim) {
        XRROutputInfo *oi = XRRGetOutputInfo(d, res, prim);
        if (oi && oi->crtc) {
            XRRCrtcInfo *ci = XRRGetCrtcInfo(d, res, oi->crtc);
            if (ci && ci->width && ci->height) { mx = ci->x; my = ci->y; mw = (int)ci->width; mh = (int)ci->height; }
            if (ci) XRRFreeCrtcInfo(ci);
        }
        if (oi) XRRFreeOutputInfo(oi);
    }
    XRRFreeScreenResources(res);
}

static int text_w(Display *d, const char *s)
{
    if (font) { XGlyphInfo g; XftTextExtentsUtf8(d, font, (const FcChar8 *)s, (int)strlen(s), &g); return g.xOff; }
    if (core) return XTextWidth(core, s, (int)strlen(s));
    return (int)strlen(s) * 9;
}

/* the free defaults after the chosen family (nfua_common.fonts.FREE["ui"], then the generic name) */
static const char *FREE_UI[] = { "Selawik", "Liberation Sans", "sans-serif", NULL };
static char used_family[128];

const char *cadmenu_font(void) { return used_family; }

static XftFont *open_ui_font(Display *d, int scr)
{
    FcPattern *p = FcPatternCreate();
    if (!p) return NULL;
    if (info.font[0]) FcPatternAddString(p, FC_FAMILY, (const FcChar8 *)info.font);   /* a pattern, not a name: */
    for (int i = 0; FREE_UI[i]; i++) FcPatternAddString(p, FC_FAMILY, (const FcChar8 *)FREE_UI[i]);  /* no escaping */
    FcPatternAddDouble(p, FC_PIXEL_SIZE, (double)lround(16 * scale));
    FcPatternAddBool(p, FC_ANTIALIAS, FcFalse);
    FcResult r;
    FcPattern *m = XftFontMatch(d, scr, p, &r);           /* config + default substitution, as XftFontOpenName */
    FcPatternDestroy(p);
    if (!m) return NULL;
    XftFont *f = XftFontOpenPattern(d, m);                 /* takes m */
    if (!f) { FcPatternDestroy(m); return NULL; }
    FcChar8 *fam = NULL;
    if (FcPatternGetString(f->pattern, FC_FAMILY, 0, &fam) == FcResultMatch && fam)
        snprintf(used_family, sizeof used_family, "%s", (const char *)fam);
    return f;
}

static void fonts(Display *d)
{
    int scr = DefaultScreen(d);
    used_family[0] = 0;
    font = getenv("NFUA_KEYS_CAD_NO_XFT") ? NULL : open_ui_font(d, scr);
    if (!font) core = XLoadQueryFont(d, "-misc-fixed-bold-r-normal--18-*");
    if (!font && !core) core = XLoadQueryFont(d, "fixed");
    Visual *v = DefaultVisual(d, scr); Colormap cm = DefaultColormap(d, scr);
    colors_ok = XftColorAllocName(d, v, cm, "#ffffff", &white) && XftColorAllocName(d, v, cm, "#000000", &black) &&
                XftColorAllocName(d, v, cm, "#808080", &grey);
}

static void detail(char *out, size_t n)
{
    if (!info.title[0] && !info.pid) { snprintf(out, n, "(no focused window)"); return; }
    char t[100];
    size_t len = strlen(info.title), max = (size_t)title_max;
    if (len > max) {                             /* cut on a UTF-8 boundary */
        size_t c = max > 3 ? max - 3 : 0;
        while (c > 0 && ((unsigned char)info.title[c] & 0xc0) == 0x80) c--;
        snprintf(t, sizeof t, "%.*s...", (int)(c < 90 ? c : 90), info.title);
    } else snprintf(t, sizeof t, "%.90s", info.title);
    if (info.pid) snprintf(out, n, "%s, %d%s%s", t, info.pid, info.kill_ok ? "" : "  - ", info.kill_ok ? "" : info.why);
    else snprintf(out, n, "%s  - %s", t, info.why);
}

static void layout(Display *d)
{
    int asc = font ? font->ascent : core ? core->ascent : 12, desc = font ? font->descent : core ? core->descent : 4;
    pad = (int)lround(8 * scale);
    lh = asc + desc + (int)lround(10 * scale);
    keycol = text_w(d, "Esc") + text_w(d, "    ");
    labelw = 0;
    for (int r = 1; r <= NROWS; r++) { int w = text_w(d, LABELS[r]); if (w > labelw) labelw = w; }
    char det[512];
    int roww;
    for (title_max = 60;; title_max -= 4) {      /* the row must fit on the monitor */
        detail(det, sizeof det);
        roww = keycol + labelw + (int)lround(40 * scale) + text_w(d, det);
        if (roww <= mw - 4 * pad || title_max <= 8) break;
    }
    blockw = roww;
    if (text_w(d, HEAD) > blockw) blockw = text_w(d, HEAD);
    if (text_w(d, FOOT) > blockw) blockw = text_w(d, FOOT);
    int lines = 1 + 1 + NROWS + 1 + 1;          /* head, blank, rows, blank, foot */
    int blockh = lines * lh;
    lx = mx + (mw - blockw) / 2; if (lx < mx + pad) lx = mx + pad;
    int top = my + (mh - blockh) / 2; if (top < my) top = my;
    ly_head = top;
    for (int r = 1; r <= NROWS; r++) ly_rows[r] = top + (1 + r) * lh;
    ly_foot = top + (lines - 1) * lh;
}

static void put(Display *d, int x, int y, const char *s, XftColor *c)
{
    int asc = font ? font->ascent : core ? core->ascent : 12;
    int base = y + (lh - (asc + (font ? font->descent : core ? core->descent : 4))) / 2 + asc;
    if (font && draw) XftDrawStringUtf8(draw, c, font, x - mx, base - my, (const FcChar8 *)s, (int)strlen(s));
    else {
        XSetForeground(d, gc, c->pixel);
        if (core) XSetFont(d, gc, core->fid);
        XDrawString(d, win, gc, x - mx, base - my, s, (int)strlen(s));
    }
}

void cadmenu_paint(Display *d)
{
    if (!up) return;
    XClearWindow(d, win);
    put(d, lx, ly_head, HEAD, &white);
    char det[512]; detail(det, sizeof det);
    for (int r = 1; r <= NROWS; r++) {
        int on = r == sel, off = r == CADROW_KILL && !info.kill_ok;
        if (on) {
            XSetForeground(d, gc, white.pixel);
            XFillRectangle(d, win, gc, lx - pad - mx, ly_rows[r] - my, (unsigned)(blockw + 2 * pad), (unsigned)lh);
        }
        XftColor *c = on ? &black : off ? &grey : &white;
        put(d, lx, ly_rows[r], KEYS[r], c);
        put(d, lx + keycol, ly_rows[r], LABELS[r], c);
        if (r == CADROW_KILL) put(d, lx + keycol + labelw + (int)lround(40 * scale), ly_rows[r], det, on ? &black : &grey);
    }
    put(d, lx, ly_foot, FOOT, &white);
    XFlush(d);
}

int cadmenu_open(Display *d, const struct cadmenu_info *in)
{
    if (up) return 1;
    info = *in;
    scale = read_scale(d);
    monitor(d);
    fonts(d);
    int scr = DefaultScreen(d);
    XSetWindowAttributes a = {0};
    a.override_redirect = True;
    a.background_pixel = BlackPixel(d, scr);
    a.event_mask = ExposureMask;
    win = XCreateWindow(d, DefaultRootWindow(d), mx, my, (unsigned)mw, (unsigned)mh, 0, CopyFromParent, InputOutput,
                        CopyFromParent, CWOverrideRedirect | CWBackPixel | CWEventMask, &a);
    if (!win) return 0;
    XStoreName(d, win, "nfua-keys: Ctrl+Alt+Del menu");
    XClassHint ch = {"nfua-keys-cadmenu", "nfua-keys-cadmenu"};
    XSetClassHint(d, win, &ch);
    gc = XCreateGC(d, win, 0, NULL);
    if (font) draw = XftDrawCreate(d, win, DefaultVisual(d, scr), DefaultColormap(d, scr));
    if (!colors_ok) { white.pixel = WhitePixel(d, scr); black.pixel = BlackPixel(d, scr); grey.pixel = WhitePixel(d, scr); }
    sel = CADROW_TASKMGR; pressed_row = 0;
    layout(d);
    XMapRaised(d, win);
    up = 1;
    cadmenu_paint(d);
    XSync(d, False);
    return 1;
}

void cadmenu_close(Display *d)
{
    if (!up) return;
    up = 0;
    if (draw) { XftDrawDestroy(draw); draw = NULL; }
    if (font) { XftFontClose(d, font); font = NULL; }
    if (core) { XFreeFont(d, core); core = NULL; }
    if (colors_ok) {
        int scr = DefaultScreen(d);
        Visual *v = DefaultVisual(d, scr); Colormap cm = DefaultColormap(d, scr);
        XftColorFree(d, v, cm, &white); XftColorFree(d, v, cm, &black); XftColorFree(d, v, cm, &grey);
        colors_ok = 0;
    }
    if (gc) { XFreeGC(d, gc); gc = NULL; }
    XDestroyWindow(d, win);
    win = None;
    XSync(d, False);
}

void cadmenu_raise(Display *d)
{
    if (up) XRaiseWindow(d, win);
}

static int usable(int r) { return r >= 1 && r <= NROWS && !(r == CADROW_KILL && !info.kill_ok); }

static void move(Display *d, int step)
{
    int r = sel;
    for (int i = 0; i < NROWS; i++) {
        r += step;
        if (r < 1) r = NROWS;
        if (r > NROWS) r = 1;
        if (usable(r)) break;
    }
    sel = r;
    cadmenu_paint(d);
}

static int activate(int r)
{
    if (!usable(r)) return CADROW_NONE;          /* the greyed row does nothing */
    return r;
}

int cadmenu_key(Display *d, int code)
{
    if (!up || code <= 0 || code > 255) return CADROW_NONE;
    KeySym k0 = XkbKeycodeToKeysym(d, (KeyCode)code, 0, 0), k1 = XkbKeycodeToKeysym(d, (KeyCode)code, 0, 1);
    if (k0 >= XK_1 && k0 <= XK_5) return activate((int)(k0 - XK_1) + 1);
    if (k0 >= XK_KP_1 && k0 <= XK_KP_5) return activate((int)(k0 - XK_KP_1) + 1);
    if (k1 >= XK_KP_1 && k1 <= XK_KP_5) return activate((int)(k1 - XK_KP_1) + 1);   /* NumLock off */
    switch (k0) {
    case XK_Up: case XK_KP_Up: move(d, -1); return CADROW_NONE;
    case XK_Down: case XK_KP_Down: case XK_Tab: move(d, 1); return CADROW_NONE;
    case XK_Return: case XK_KP_Enter: return activate(sel);
    case XK_Escape: return CADROW_CLOSE;
    }
    return CADROW_NONE;
}

static int row_at(Display *d)
{
    Window r, c; int rx, ry, wx, wy; unsigned m;
    if (!XQueryPointer(d, DefaultRootWindow(d), &r, &c, &rx, &ry, &wx, &wy, &m)) return 0;
    if (rx < lx - pad || rx >= lx - pad + blockw + 2 * pad) return 0;
    for (int i = 1; i <= NROWS; i++) if (ry >= ly_rows[i] && ry < ly_rows[i] + lh) return i;
    return 0;
}

int cadmenu_button(Display *d, int button, int press)
{
    if (!up || button != 1) return CADROW_NONE;
    if (press) { pressed_row = row_at(d); return CADROW_NONE; }
    int r = row_at(d), was = pressed_row;
    pressed_row = 0;
    if (!r || r != was) return CADROW_NONE;
    return activate(r);
}

void cadmenu_describe(int *x, int *y, int *w, int *h, double *s, int *xft)
{
    *x = mx; *y = my; *w = mw; *h = mh; *s = scale; *xft = font != NULL;
}

int cadmenu_row_rect(int row, int *x, int *y, int *w, int *h)
{
    if (!up || row < 1 || row > NROWS) return 0;
    *x = lx - pad; *y = ly_rows[row]; *w = blockw + 2 * pad; *h = lh;
    return 1;
}
