/* nfua-overlay-x: the resident part of NFUA Overlay.
 *
 * - Hotkeys over full-screen games: XI2 RAW key events on the root window. They arrive even
 *   while a game holds the keyboard grab (not when a program froze the devices). Passive: the
 *   key also reaches the game. Modifiers come from XQueryKeymap at the press (never stuck).
 *   A match starts `<run...> --hotkey ACTION` (own session, reaped automatically).
 * - The status dot: a tiny round override-redirect window in a corner (red = recording,
 *   grey = instant replay on), raised again whenever something covers it.
 * - Toasts: one line of text under the dot for 3 s (daemon events from state.json, or the
 *   `toast` file the command line writes).
 * - While the panel is open (the file `panel.open` exists), navigation keys go to the panel's
 *   socket as `KEY <name>` lines, so it works even when a game holds the keyboard.
 * - The settings file changed: exec the reload command (new hotkeys, colours, corner).
 * Nothing runs while idle: poll() on the X connection and one inotify descriptor.
 *
 * Build: build.sh (cc ... -lX11 -lXi -lXext -lXrandr -lXft -lfontconfig)
 */
#define _GNU_SOURCE
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/Xatom.h>
#include <X11/XKBlib.h>
#include <X11/extensions/XInput2.h>
#include <X11/extensions/shape.h>
#include <X11/extensions/Xrandr.h>
#include <X11/Xft/Xft.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/file.h>
#include <sys/inotify.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define MAXB 32
#define MAXRUN 16

static struct { char action[32]; unsigned mods; char key[64]; } binds[MAXB];
static int nbinds;
static char *run_argv[MAXRUN + 4];
static int nrun;
static char *reload_argv[MAXRUN + 4];
static int nreload;
static const char *state_file, *toast_file, *settings_file, *panel_flag, *panel_sock, *lock_file;
static const char *corner = "top-right", *font_family = "sans", *col_bg = "#2b2b2b", *col_fg = "#ffffff",
                  *col_rec = "#e81123", *col_replay = "#8a8a8a", *col_mic_on = "#4cd37a", *col_mic_off = "#8a8a8a";
static int dot_px = 14, margin_px = 12, font_px = 14, verbose = 0, dry = 0;

static Display *d;
static Window root, dotw, toastw;
static int scr, sw, sh, xi_opcode = -1;
static int dot_state = 0;                 /* 0 none, 1 replay, 2 recording */
static double rec_since = 0;              /* wall clock start of the recording (state.json) */
static int mic_open = 0;                  /* the microphone track is open: the pill says MIC */
static int mic_muted = 0;                 /* ... switched off: MIC OFF */
static char toast_act[32];                /* what a click on the toast runs (open_last, replay_off) */
static long last_seq = -1;
static char toast_text[512];
static int toast_action = 0;              /* the toast opens the last clip when clicked */
static const char *open_key = "";
static struct timespec toast_until;
static XftFont *xfont;
static XftDraw *xdraw, *pdraw;
static XftColor xfg, xrec, xrep, xmicon, xmicoff;
static GC pgc;
static int toast_w, toast_h, pill_w, pill_h;
static char pill_text[64];
static Time last_press[256];              /* raw key time of the last press, per key code */
static unsigned char key_down[256];
static struct { char action[32]; double t; } last_fire[MAXB];

static void logf_(const char *fmt, const char *a, const char *b) {
    if (!verbose) return;
    fprintf(stderr, "nfua-overlay-x: ");
    fprintf(stderr, fmt, a ? a : "", b ? b : "");
    fputc('\n', stderr);
    fflush(stderr);
}

static double wall(void) {
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static double mono(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static long mono_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* ------------------------------------------------------------------ session lock (fail closed) */
static void logind_session_path(char *out, size_t n) {
    const char *sid = getenv("XDG_SESSION_ID");
    if (!sid || !*sid) {
        const char *sp = getenv("NFUA_LOCKSCREEN_SESSION_PATH");
        if (sp && !strncmp(sp, "/org/freedesktop/login1/session/", 32) && sp[32]) {
            snprintf(out, n, "%s", sp);
            return;
        }
        snprintf(out, n, "/org/freedesktop/login1/session/auto");
        return;
    }
    size_t pos = (size_t)snprintf(out, n, "/org/freedesktop/login1/session/");
    for (size_t i = 0; sid[i] && pos + 4 < n; i++) {
        unsigned char c = (unsigned char)sid[i];
        if (isalnum(c) && !(i == 0 && isdigit(c)))
            out[pos++] = (char)c;
        else
            pos += (size_t)snprintf(out + pos, n - pos, "_%02x", c);
    }
    out[pos] = 0;
}

static int lockscreen_marker_dir_up(const char *dir, uid_t uid) {
    int dfd = open(dir, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (dfd < 0) return 0;
    struct stat dst;
    if (fstat(dfd, &dst) != 0 || !S_ISDIR(dst.st_mode) || dst.st_uid != uid) {
        close(dfd);
        return 0;
    }
    DIR *dp = fdopendir(dfd);
    if (!dp) { close(dfd); return 0; }
    struct dirent *de;
    int hit = 0;
    while (!hit && (de = readdir(dp)) != NULL) {
        if (strncmp(de->d_name, "locked-", 7) != 0 || !de->d_name[7]) continue;
        char *end = NULL;
        long pid = strtol(de->d_name + 7, &end, 10);
        if (!end || *end != 0 || pid <= 0) continue;
        struct stat mst;
        if (fstatat(dfd, de->d_name, &mst, AT_SYMLINK_NOFOLLOW) != 0 ||
            !S_ISREG(mst.st_mode) || mst.st_uid != uid) continue;
        char p[256];
        struct stat pst;
        snprintf(p, sizeof p, "/proc/%ld", pid);
        if (stat(p, &pst) != 0 || pst.st_uid != uid) continue;
        snprintf(p, sizeof p, "/proc/%ld/stat", pid);
        FILE *f = fopen(p, "r");
        if (!f) continue;
        char line[512];
        size_t nr = fread(line, 1, sizeof line - 1, f);
        fclose(f);
        line[nr] = 0;
        char *rp = strrchr(line, ')');
        if (!rp) continue;
        rp++;
        while (*rp == ' ') rp++;
        if (*rp && *rp != 'Z' && *rp != 'X') hit = 1;
    }
    closedir(dp);
    return hit;
}

static int lockscreen_marker_up(void) {
    uid_t uid = getuid();
    const char *over = getenv("NFUA_LOCKSCREEN_RUNTIME_DIR");
    if (over && *over) return lockscreen_marker_dir_up(over, uid);
    char dir[1100];
    const char *xdg = getenv("XDG_RUNTIME_DIR");
    if (xdg && *xdg) {
        snprintf(dir, sizeof dir, "%s/nfua/lockscreen", xdg);
        if (lockscreen_marker_dir_up(dir, uid)) return 1;
    }
    snprintf(dir, sizeof dir, "/tmp/nfua-lockscreen-%d", (int)uid);
    return lockscreen_marker_dir_up(dir, uid);
}

static int run_locked_query(char *const argv[], long deadline, int *timed_out) {
    int pfd[2];
    if (pipe2(pfd, O_CLOEXEC) != 0) return -1;
    if (fcntl(pfd[0], F_SETFL, O_NONBLOCK) != 0) {
        close(pfd[0]);
        close(pfd[1]);
        return -1;
    }
    pid_t pid = fork();
    if (pid < 0) {
        close(pfd[0]);
        close(pfd[1]);
        return -1;
    }
    if (pid == 0) {
        if (pfd[1] != 1) dup2(pfd[1], 1);
        close(pfd[0]);
        if (pfd[1] > 2) close(pfd[1]);
        else fcntl(pfd[1], F_SETFD, 0);
        int nul = open("/dev/null", O_RDWR | O_CLOEXEC);
        if (nul >= 0) {
            if (nul != 0) dup2(nul, 0);
            if (nul != 2) dup2(nul, 2);
            if (nul > 2) close(nul);
            else fcntl(nul, F_SETFD, 0);
        }
        for (int fd = 3; fd < 256; fd++) close(fd);
        signal(SIGPIPE, SIG_DFL);
        sigset_t none;
        sigemptyset(&none);
        sigprocmask(SIG_SETMASK, &none, NULL);
        execvp(argv[0], argv);
        _exit(127);
    }
    close(pfd[1]);
    char buf[128];
    size_t n = 0;
    struct pollfd pf = { pfd[0], POLLIN, 0 };
    *timed_out = 0;
    for (;;) {
        long left = deadline - mono_ms();
        if (left <= 0) { *timed_out = 1; break; }
        int pr = poll(&pf, 1, (int)left);
        if (pr < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (pr == 0) { *timed_out = 1; break; }
        ssize_t r = read(pfd[0], buf + n, sizeof buf - 1 - n);
        if (r > 0) {
            n += (size_t)r;
            if (n >= sizeof buf - 1) break;
        } else if (r == 0) {
            break;
        } else if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
            break;
        }
    }
    close(pfd[0]);
    if (*timed_out) kill(pid, SIGKILL);
    int st = 0;
    while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    if (*timed_out || !WIFEXITED(st) || WEXITSTATUS(st) != 0) return -1;
    buf[n] = 0;
    if (strstr(buf, "true")) return 1;
    if (strstr(buf, "false")) return 0;
    return -1;
}

/* 1 = session is locked or unknown (fail closed), 0 = unlocked.
 * Checks $NFUA_OVERLAY_LOCKED first ONLY when $NFUA_OVERLAY_TEST=1 ("1"/"true" -> 1,
 * "0"/"false" -> 0), then nfua-lockscreen live marker files immediately, else queries
 * logind LockedHint via busctl (with gdbus fallback) within a bounded 120 ms timeout,
 * caching an explicit unlocked (0) result for 150 ms so rapid X events don't fork-spam. */
static int session_locked(void) {
    static int cached_unlocked = 0;
    static long cached_until = 0;
    const char *test_mode = getenv("NFUA_OVERLAY_TEST");
    const char *over = (test_mode && !strcmp(test_mode, "1")) ? getenv("NFUA_OVERLAY_LOCKED") : NULL;
    if (over && *over) {
        if (!strcmp(over, "1") || !strcasecmp(over, "true")) {
            cached_unlocked = 0;
            cached_until = 0;
            return 1;
        }
        if (!strcmp(over, "0") || !strcasecmp(over, "false")) return 0;
    }
    if (lockscreen_marker_up()) {
        cached_unlocked = 0;
        cached_until = 0;
        return 1;
    }
    long now = mono_ms();
    if (cached_unlocked && now < cached_until) return 0;
    cached_unlocked = 0;
    cached_until = 0;
    char obj[256];
    logind_session_path(obj, sizeof obj);
    long deadline = now + 120;
    int timed_out = 0;
    int rc = -1;
    const char *bus_addr = getenv("NFUA_LOGIND_BUS");
    if (bus_addr && *bus_addr) {
        char *gdbus_addr_argv[] = { "gdbus", "call", "--address", (char *)bus_addr,
                                    "--dest", "org.freedesktop.login1",
                                    "--object-path", obj,
                                    "--method", "org.freedesktop.DBus.Properties.Get",
                                    "org.freedesktop.login1.Session", "LockedHint", NULL };
        rc = run_locked_query(gdbus_addr_argv, deadline, &timed_out);
    } else {
        char *busctl_argv[] = { "busctl", "get-property", "org.freedesktop.login1", obj,
                                "org.freedesktop.login1.Session", "LockedHint", NULL };
        rc = run_locked_query(busctl_argv, deadline, &timed_out);
        if (rc < 0 && !timed_out && mono_ms() < deadline) {
            char *gdbus_argv[] = { "gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                                   "--object-path", obj, "--method", "org.freedesktop.DBus.Properties.Get",
                                   "org.freedesktop.login1.Session", "LockedHint", NULL };
            rc = run_locked_query(gdbus_argv, deadline, &timed_out);
        }
    }
    if (rc == 0) {
        cached_unlocked = 1;
        cached_until = mono_ms() + 150;
        return 0;
    }
    return 1;
}

static unsigned long pixel(const char *hex) {
    XColor c;
    Colormap cm = DefaultColormap(d, scr);
    if (!XParseColor(d, cm, hex, &c) || !XAllocColor(d, cm, &c)) return WhitePixel(d, scr);
    return c.pixel;
}

/* ------------------------------------------------------------------ files */
static char *slurp(const char *path, size_t *len) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    char *buf = malloc(65536);
    size_t n = fread(buf, 1, 65535, f);
    fclose(f);
    buf[n] = 0;
    if (len) *len = n;
    return buf;
}

static int json_bool(const char *js, const char *key) {
    char pat[64];
    snprintf(pat, sizeof pat, "\"%s\": true", key);
    return strstr(js, pat) != NULL;
}

static double json_double(const char *js, const char *key) {
    char pat[64];
    snprintf(pat, sizeof pat, "\"%s\": ", key);
    const char *p = strstr(js, pat);
    return p ? strtod(p + strlen(pat), NULL) : 0;
}

static long json_long(const char *js, const char *key) {
    char pat[64];
    snprintf(pat, sizeof pat, "\"%s\": ", key);
    const char *p = strstr(js, pat);
    return p ? strtol(p + strlen(pat), NULL, 10) : -1;
}

/* the value of the LAST "text": "..." in js (json.dumps with ensure_ascii=False) */
static int json_text(const char *js, char *out, size_t cap) {
    const char *p = NULL, *q = js;
    while ((q = strstr(q, "\"text\": \""))) { p = q; q++; }
    if (!p) return 0;
    p += 9;
    size_t n = 0;
    while (*p && *p != '"' && n + 1 < cap) {
        if (*p == '\\' && p[1]) {
            p++;
            out[n++] = *p == 'n' ? ' ' : *p;
            p++;
            continue;
        }
        out[n++] = *p++;
    }
    out[n] = 0;
    return 1;
}

/* ------------------------------------------------------------------ the game's monitor */
/* The pill and the toast go to the corner of the monitor holding the largest part of the window in
   front (_NET_ACTIVE_WINDOW): RandR 1.5 monitors, read only. One monitor, no RandR, no window in
   front or no overlap: the whole root window as before. */
static int x_failed;
static int quiet_errors(Display *dd, XErrorEvent *e) { (void)dd; (void)e; x_failed = 1; return 0; }

static int active_rect(int *ax, int *ay, int *aw, int *ah) {
    Atom prop = XInternAtom(d, "_NET_ACTIVE_WINDOW", False), type;
    int fmt;
    unsigned long n, after;
    unsigned char *data = NULL;
    Window w = 0;
    if (XGetWindowProperty(d, root, prop, 0, 1, False, XA_WINDOW, &type, &fmt, &n, &after, &data) == Success
        && data && n == 1 && fmt == 32)
        w = (Window)((unsigned long *)data)[0];
    if (data) XFree(data);
    if (!w) return 0;
    XSync(d, False);
    XErrorHandler old = XSetErrorHandler(quiet_errors);
    x_failed = 0;
    XWindowAttributes wa;
    Window child;
    int ok = XGetWindowAttributes(d, w, &wa) && !x_failed;
    if (ok) ok = XTranslateCoordinates(d, w, root, 0, 0, ax, ay, &child) && !x_failed;
    XSync(d, False);
    ok = ok && !x_failed;
    XSetErrorHandler(old);
    if (!ok) return 0;
    *aw = wa.width;
    *ah = wa.height;
    return 1;
}

/* $NFUA_OVERLAY_MONITORS="WxH+X+Y,..." stands in for RandR in tests (a hidden screen has one monitor). */
static XRRMonitorInfo *standin_monitors(const char *spec, int *n) {
    static XRRMonitorInfo m[8];
    *n = 0;
    while (spec && *spec && *n < 8) {
        int w, h, x, y, used = 0;
        if (sscanf(spec, "%dx%d+%d+%d%n", &w, &h, &x, &y, &used) != 4) break;
        memset(&m[*n], 0, sizeof m[0]);
        m[*n].x = x; m[*n].y = y; m[*n].width = w; m[*n].height = h;
        (*n)++;
        spec += used;
        if (*spec == ',') spec++;
    }
    return m;
}

static void area_of_game(int *mx, int *my, int *mw, int *mh) {
    *mx = 0; *my = 0; *mw = sw; *mh = sh;
    int ev, er, n = 0;
    const char *spec = getenv("NFUA_OVERLAY_MONITORS");
    XRRMonitorInfo *m;
    if (spec) {
        m = standin_monitors(spec, &n);
    } else {
        if (!XRRQueryExtension(d, &ev, &er)) return;
        int major = 0, minor = 0;
        if (!XRRQueryVersion(d, &major, &minor) || major < 1 || (major == 1 && minor < 5)) return;
        m = XRRGetMonitors(d, root, True, &n);
    }
    if (!m) return;
    int ax, ay, aw, ah;
    if (n >= 2 && active_rect(&ax, &ay, &aw, &ah)) {
        long best = 0;
        for (int i = 0; i < n; i++) {
            int x0 = ax > m[i].x ? ax : m[i].x, y0 = ay > m[i].y ? ay : m[i].y;
            int x1 = ax + aw < m[i].x + m[i].width ? ax + aw : m[i].x + m[i].width;
            int y1 = ay + ah < m[i].y + m[i].height ? ay + ah : m[i].y + m[i].height;
            long a = (x1 > x0 && y1 > y0) ? (long)(x1 - x0) * (y1 - y0) : 0;
            if (a > best) { best = a; *mx = m[i].x; *my = m[i].y; *mw = m[i].width; *mh = m[i].height; }
        }
    }
    if (!spec) XRRFreeMonitors(m);
}

/* ------------------------------------------------------------------ windows */
/* The status pill: a coloured dot + "REPLAY" (grey) or "REC m:ss" (red), shaped with round ends
   (no compositor), clicks pass through. Hidden while nothing is captured. */
static void place_pill(void) {
    int mx, my, mw, mh;
    area_of_game(&mx, &my, &mw, &mh);
    int x = mx + (strstr(corner, "left") ? margin_px : mw - margin_px - pill_w);
    int y = my + (strstr(corner, "bottom") ? mh - margin_px - pill_h : margin_px);
    XMoveResizeWindow(d, dotw, x, y, pill_w, pill_h);
}

static void shape_round(Window w, int width, int height) {
    Pixmap m = XCreatePixmap(d, w, width, height, 1);
    GC g = XCreateGC(d, m, 0, NULL);
    XSetForeground(d, g, 0);
    XFillRectangle(d, m, g, 0, 0, width, height);
    XSetForeground(d, g, 1);
    int r = height;
    XFillArc(d, m, g, 0, 0, r, r, 0, 360 * 64);
    XFillArc(d, m, g, width - r, 0, r, r, 0, 360 * 64);
    XFillRectangle(d, m, g, r / 2, 0, width - r, height);
    XShapeCombineMask(d, w, ShapeBounding, 0, 0, m, ShapeSet);
    XFreeGC(d, g);
    XFreePixmap(d, m);
}

static void make_windows(void) {
    XSetWindowAttributes a;
    a.override_redirect = True;
    a.background_pixel = pixel(col_bg);
    a.event_mask = VisibilityChangeMask | ExposureMask;
    dotw = XCreateWindow(d, root, 0, 0, 10, 10, 0, CopyFromParent, InputOutput, CopyFromParent,
                         CWOverrideRedirect | CWBackPixel | CWEventMask, &a);
    XStoreName(d, dotw, "nfua-overlay dot");
    XClassHint ch = {"nfua-overlay", "nfua-overlay"};
    XSetClassHint(d, dotw, &ch);
    XShapeCombineRectangles(d, dotw, ShapeInput, 0, 0, NULL, 0, ShapeSet, Unsorted);   /* clicks pass through */
    pgc = XCreateGC(d, dotw, 0, NULL);

    a.event_mask = VisibilityChangeMask | ExposureMask | ButtonPressMask;
    toastw = XCreateWindow(d, root, 0, 0, 10, 10, 0, CopyFromParent, InputOutput, CopyFromParent,
                           CWOverrideRedirect | CWBackPixel | CWEventMask, &a);
    XStoreName(d, toastw, "nfua-overlay toast");
    XSetClassHint(d, toastw, &ch);
    XShapeCombineRectangles(d, toastw, ShapeInput, 0, 0, NULL, 0, ShapeSet, Unsorted);
    char pat[256];
    snprintf(pat, sizeof pat, "%s:pixelsize=%d:antialias=false:hinting=true", font_family, font_px);
    xfont = XftFontOpenName(d, scr, pat);
    xdraw = XftDrawCreate(d, toastw, DefaultVisual(d, scr), DefaultColormap(d, scr));
    pdraw = XftDrawCreate(d, dotw, DefaultVisual(d, scr), DefaultColormap(d, scr));
    XftColorAllocName(d, DefaultVisual(d, scr), DefaultColormap(d, scr), col_fg, &xfg);
    XftColorAllocName(d, DefaultVisual(d, scr), DefaultColormap(d, scr), col_rec, &xrec);
    XftColorAllocName(d, DefaultVisual(d, scr), DefaultColormap(d, scr), col_replay, &xrep);
    XftColorAllocName(d, DefaultVisual(d, scr), DefaultColormap(d, scr), col_mic_on, &xmicon);
    XftColorAllocName(d, DefaultVisual(d, scr), DefaultColormap(d, scr), col_mic_off, &xmicoff);
}

static const char *mic_tag(void) {
    if (!mic_open) return "";
    return mic_muted ? " \xc2\xb7 MIC OFF" : " \xc2\xb7 MIC";
}

/* the status part: "REC m:ss" or "REPLAY" */
static void status_label(char *out, size_t cap) {
    if (dot_state == 2) {
        long sec = rec_since > 0 ? (long)(wall() - rec_since) : 0;
        if (sec < 0) sec = 0;
        if (sec >= 3600) snprintf(out, cap, "REC %ld:%02ld:%02ld", sec / 3600, sec / 60 % 60, sec % 60);
        else snprintf(out, cap, "REC %ld:%02ld", sec / 60, sec % 60);
    } else {
        snprintf(out, cap, "REPLAY");
    }
}

static void pill_label(char *out, size_t cap) {
    char st[32];
    status_label(st, sizeof st);
    snprintf(out, cap, "%s%s", st, mic_tag());
}

static int text_w(const char *t) {
    XGlyphInfo gi;
    XftTextExtentsUtf8(d, xfont, (const FcChar8 *)t, strlen(t), &gi);
    return gi.xOff;
}

/* A microphone from X primitives: a rounded capsule, the stand's U and foot. Muted: grey with a
   red slash, so it reads as "off" without the word. Returns its width. */
static int draw_mic_icon(int x, int top, int size, int off) {
    int lw = size / 9 > 1 ? size / 9 : 1;
    int cw = size * 4 / 9, ch = size * 5 / 9;
    int cx = x + size / 4;                                  /* capsule's left */
    int iw = cw + size / 2;                                 /* icon width (the U is wider) */
    unsigned long col = pixel(off ? col_mic_off : col_mic_on);
    XSetForeground(d, pgc, col);
    XSetLineAttributes(d, pgc, lw, LineSolid, CapRound, JoinRound);
    XFillArc(d, dotw, pgc, cx, top, cw, cw, 0, 180 * 64);
    XFillRectangle(d, dotw, pgc, cx, top + cw / 2, cw, ch - cw / 2);
    XFillArc(d, dotw, pgc, cx, top + ch - cw / 2 - 1, cw, cw, 180 * 64, 180 * 64);
    int ux = x + lw, uw = iw - 2 * lw, uy = top + ch / 3, uh = ch * 5 / 6;
    XDrawArc(d, dotw, pgc, ux, uy, uw, uh, 180 * 64, 180 * 64);         /* the U under the capsule */
    int mx = x + iw / 2, stem_top = uy + uh, stem_bot = top + size;
    XDrawLine(d, dotw, pgc, mx, stem_top, mx, stem_bot);
    XDrawLine(d, dotw, pgc, mx - cw / 2, stem_bot, mx + cw / 2, stem_bot);
    if (off) {
        XSetForeground(d, pgc, pixel(col_rec));
        XSetLineAttributes(d, pgc, lw + 1, LineSolid, CapRound, JoinRound);
        XDrawLine(d, dotw, pgc, x, top, x + iw, top + size);
    }
    XSetLineAttributes(d, pgc, 0, LineSolid, CapButt, JoinMiter);
    return iw;
}

static void draw_pill(int force) {
    if (!dot_state || !xfont || session_locked()) return;
    char text[64], st[32];
    pill_label(text, sizeof text);
    if (!force && !strcmp(text, pill_text)) return;
    int resize = strlen(text) != strlen(pill_text) || !pill_w;
    snprintf(pill_text, sizeof pill_text, "%s", text);
    printf("PILL %s\n", pill_text);
    fflush(stdout);
    status_label(st, sizeof st);
    const char *sep = " \xc2\xb7 ", *word = mic_muted ? "MIC OFF" : "MIC";
    int h = xfont->ascent + xfont->descent + font_px / 2;
    int icon = xfont->ascent;                               /* the mic icon is as tall as the capitals */
    int gap = font_px / 4 > 1 ? font_px / 4 : 1;
    int w = h / 2 + dot_px + font_px / 2 + text_w(st) + h / 2;
    if (mic_open) w += text_w(sep) + icon * 4 / 9 + icon / 2 + gap + text_w(word);
    if (resize || w != pill_w || h != pill_h || force) {
        pill_w = w;
        pill_h = h;
        place_pill();
        shape_round(dotw, pill_w, pill_h);
    }
    XClearWindow(d, dotw);
    XSetForeground(d, pgc, pixel(dot_state == 2 ? col_rec : col_replay));
    XFillArc(d, dotw, pgc, h / 2, (h - dot_px) / 2, dot_px, dot_px, 0, 360 * 64);
    int base = (h + xfont->ascent - xfont->descent) / 2, x = h / 2 + dot_px + font_px / 2;
    XftDrawStringUtf8(pdraw, dot_state == 2 ? &xrec : &xrep, xfont, x, base, (const FcChar8 *)st, strlen(st));
    x += text_w(st);
    if (mic_open) {
        XftDrawStringUtf8(pdraw, &xrep, xfont, x, base, (const FcChar8 *)sep, strlen(sep));
        x += text_w(sep);
        x += draw_mic_icon(x, base - xfont->ascent, icon, mic_muted) + gap;
        XftDrawStringUtf8(pdraw, mic_muted ? &xmicoff : &xmicon, xfont, x, base, (const FcChar8 *)word, strlen(word));
    }
    XFlush(d);
}

static void show_dot(int st) {
    if (!strcmp(corner, "off")) st = 0;
    if (session_locked()) {
        if (dot_state || st) {
            dot_state = 0;
            pill_text[0] = 0;
            printf("DOT off\n");
            fflush(stdout);
        }
        XUnmapWindow(d, dotw);
        XUnmapWindow(d, toastw);
        XFlush(d);
        return;
    }
    if (st == dot_state) {
        if (st) {
            if (pill_w) place_pill();       /* the game may be on another monitor now */
            XRaiseWindow(d, dotw);
        }
        return;
    }
    dot_state = st;
    pill_text[0] = 0;
    if (!st) {
        XUnmapWindow(d, dotw);
    } else {
        draw_pill(1);
        XMapRaised(d, dotw);
        draw_pill(1);
    }
    XFlush(d);
    printf("DOT %s\n", st == 2 ? "recording" : st == 1 ? "replay" : "off");
    fflush(stdout);
}

static int pill_tick_ms(void) {
    if (dot_state != 2) return -1;
    double w = wall();
    return (int)((1.0 - (w - (long)w)) * 1000) + 5;
}

static void draw_toast(void) {
    if (!xfont || !toast_text[0]) return;
    XClearWindow(d, toastw);
    int x = font_px * 2 / 3, base = (toast_h + xfont->ascent - xfont->descent) / 2;
    const char *head = "Microphone ";
    size_t hn = strlen(head);
    if (!strncmp(toast_text, head, hn) && (!strcmp(toast_text + hn, "ON") || !strcmp(toast_text + hn, "OFF"))) {
        XftDrawStringUtf8(xdraw, &xfg, xfont, x, base, (const FcChar8 *)head, hn);    /* the state word in its colour */
        XGlyphInfo gi;
        XftTextExtentsUtf8(d, xfont, (const FcChar8 *)head, hn, &gi);
        const char *word = toast_text + hn;
        XftDrawStringUtf8(xdraw, !strcmp(word, "ON") ? &xmicon : &xmicoff, xfont, x + gi.xOff, base,
                          (const FcChar8 *)word, strlen(word));
    } else {
        XftDrawStringUtf8(xdraw, &xfg, xfont, x, base, (const FcChar8 *)toast_text, strlen(toast_text));
    }
    XFlush(d);
}

/* One toast at a time (a new one replaces the old), under the pill, away from the crosshair.
   A toast with an action (a saved clip) takes a click: it opens the clip. */
static void show_toast(const char *text, int action) {
    if (!xfont) return;
    if (session_locked()) {
        toast_text[0] = 0;
        toast_action = 0;
        XUnmapWindow(d, dotw);
        XUnmapWindow(d, toastw);
        XFlush(d);
        return;
    }
    int opening = action && !strcmp(toast_act, "open_last");
    if (opening && open_key[0]) snprintf(toast_text, sizeof toast_text, "%s  \xc2\xb7  click or %s: open", text, open_key);
    else if (opening) snprintf(toast_text, sizeof toast_text, "%s  \xc2\xb7  click: open", text);
    else snprintf(toast_text, sizeof toast_text, "%s", text);
    toast_action = action;
    XGlyphInfo gi;
    XftTextExtentsUtf8(d, xfont, (const FcChar8 *)toast_text, strlen(toast_text), &gi);
    toast_w = gi.xOff + font_px * 4 / 3;
    toast_h = xfont->ascent + xfont->descent + font_px * 2 / 3;
    int mx, my, mw, mh;
    area_of_game(&mx, &my, &mw, &mh);
    int x = mx + (strstr(corner, "left") ? margin_px : mw - margin_px - toast_w);
    int below = (strcmp(corner, "off") ? (pill_h ? pill_h : font_px * 2) + margin_px / 2 : 0);
    int y = my + (strstr(corner, "bottom") ? mh - margin_px - below - toast_h : margin_px + below);
    XMoveResizeWindow(d, toastw, x, y, toast_w, toast_h);
    if (action) XShapeCombineMask(d, toastw, ShapeInput, 0, 0, None, ShapeSet);          /* clickable */
    else XShapeCombineRectangles(d, toastw, ShapeInput, 0, 0, NULL, 0, ShapeSet, Unsorted);
    XMapRaised(d, toastw);
    draw_toast();
    clock_gettime(CLOCK_MONOTONIC, &toast_until);
    toast_until.tv_sec += action ? (opening ? 6 : 15) : 3;
    printf("TOAST %s\n", toast_text);
    fflush(stdout);
}

static int toast_left_ms(void) {
    if (!toast_text[0]) return -1;
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    long ms = (toast_until.tv_sec - t.tv_sec) * 1000 + (toast_until.tv_nsec - t.tv_nsec) / 1000000;
    return ms < 0 ? 0 : (int)ms;
}

static void hide_toast(void) {
    toast_text[0] = 0;
    toast_action = 0;
    XUnmapWindow(d, toastw);
    XFlush(d);
}

static void read_state(int first) {
    char *js = state_file ? slurp(state_file, NULL) : NULL;
    if (!js) {
        show_dot(0);
        return;
    }
    rec_since = json_double(js, "rec_since");
    int was_mic = mic_open, was_muted = mic_muted;
    mic_open = json_bool(js, "mic_open");
    mic_muted = json_bool(js, "mic_muted");
    /* the sign shows what is really captured (an armed replay waiting for a game shows nothing) */
    int capturing = strstr(js, "\"capturing\"") ? json_bool(js, "capturing") : json_bool(js, "replay");
    int st = json_bool(js, "recording") ? 2 : (json_bool(js, "replay") && capturing) ? 1 : 0;
    if (st && st == dot_state && (was_mic != mic_open || was_muted != mic_muted)) draw_pill(1);
    show_dot(st);
    long seq = json_long(js, "seq");
    char text[512];
    if (seq > last_seq && !first && json_text(js, text, sizeof text)) {
        toast_act[0] = 0;
        const char *a = strstr(js, "\"action\": \"");
        if (a) {
            a += 11;
            size_t n = 0;
            while (a[n] && a[n] != '"' && n + 1 < sizeof toast_act) { toast_act[n] = a[n]; n++; }
            toast_act[n] = 0;
        } else if (strstr(js, "\"path\": \"")) {
            snprintf(toast_act, sizeof toast_act, "open_last");
        }
        show_toast(text, toast_act[0] != 0);
    }
    if (seq >= 0) last_seq = seq;
    free(js);
}

static void read_toast_file(void) {
    if (!toast_file) return;
    char *t = slurp(toast_file, NULL);
    if (!t) return;
    unlink(toast_file);
    char *nl = strchr(t, '\n');
    toast_act[0] = 0;
    if (nl) {                                            /* a second line: what a click on it runs */
        *nl = 0;
        char *act = nl + 1, *end = strchr(act, '\n');
        if (end) *end = 0;
        snprintf(toast_act, sizeof toast_act, "%s", act);
    }
    if (*t) show_toast(t, toast_act[0] != 0);
    free(t);
}

/* ------------------------------------------------------------------ actions */
static int too_soon(const char *action) {
    /* the same action within 400 ms again (a bounce, a double press): once only */
    double now = mono();
    for (int i = 0; i < MAXB; i++) {
        if (!strcmp(last_fire[i].action, action)) {
            int soon = now - last_fire[i].t < 0.4;
            if (!soon) last_fire[i].t = now;
            return soon;
        }
    }
    for (int i = 0; i < MAXB; i++) {
        if (!last_fire[i].action[0]) {
            snprintf(last_fire[i].action, sizeof last_fire[i].action, "%s", action);
            last_fire[i].t = now;
            break;
        }
    }
    return 0;
}

static void run_action(const char *action) {
    if (too_soon(action)) {
        printf("IGNORED %s\n", action);
        fflush(stdout);
        return;
    }
    printf("ACTION %s\n", action);
    fflush(stdout);
    if (dry || !nrun) return;
    pid_t p = fork();
    if (p == 0) {
        setsid();
        pid_t g = fork();
        if (g == 0) {
            for (int fd = 3; fd < 256; fd++) close(fd);     /* the lock and the X connection stay ours */
            char *argv[MAXRUN + 4];
            int i;
            for (i = 0; i < nrun; i++) argv[i] = run_argv[i];
            argv[i++] = "--hotkey";
            argv[i++] = (char *)action;
            argv[i] = NULL;
            int fd = open("/dev/null", O_RDWR);
            if (fd >= 0) { dup2(fd, 0); dup2(fd, 1); }
            execvp(argv[0], argv);
            _exit(127);
        }
        _exit(g < 0 ? 1 : 0);
    }
    if (p > 0) while (waitpid(p, NULL, 0) < 0 && errno == EINTR) {}
}

static void to_panel(const char *name) {
    if (!panel_sock) return;
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (s < 0) return;
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s", panel_sock);
    if (connect(s, (struct sockaddr *)&a, sizeof a) == 0) {
        char line[96];
        int n = snprintf(line, sizeof line, "KEY %s\n", name);
        if (write(s, line, n) < 0) {}
        printf("PANELKEY %s\n", name);
        fflush(stdout);
    }
    close(s);
}

static unsigned mods_now(void) {
    char km[32];
    XQueryKeymap(d, km);
    unsigned m = 0;
    static const struct { KeySym ks; unsigned bit; } mk[] = {
        {XK_Shift_L, 1}, {XK_Shift_R, 1}, {XK_Control_L, 4}, {XK_Control_R, 4},
        {XK_Alt_L, 8}, {XK_Alt_R, 8}, {XK_Meta_L, 8}, {XK_Super_L, 64}, {XK_Super_R, 64}};
    for (size_t i = 0; i < sizeof mk / sizeof mk[0]; i++) {
        KeyCode kc = XKeysymToKeycode(d, mk[i].ks);
        if (kc && (km[kc / 8] & (1 << (kc % 8)))) m |= mk[i].bit;
    }
    return m;
}

static int is_modifier(KeySym ks) {
    return ks == XK_Shift_L || ks == XK_Shift_R || ks == XK_Control_L || ks == XK_Control_R || ks == XK_Alt_L ||
           ks == XK_Alt_R || ks == XK_Meta_L || ks == XK_Meta_R || ks == XK_Super_L || ks == XK_Super_R ||
           ks == XK_ISO_Level3_Shift || ks == XK_Caps_Lock || ks == XK_Num_Lock || ks == XK_Multi_key;
}

static void on_raw_release(XIRawEvent *ev) {
    if (ev->detail > 0 && ev->detail < 256) key_down[ev->detail] = 0;
}

static void on_raw_press(XIRawEvent *ev) {
    if (ev->flags & XIKeyRepeat) return;
    if (ev->detail <= 0 || ev->detail >= 256) return;
    /* a held key repeats as more presses without releases: only the first counts (a release
       missed during a grab cannot block the key: a press 1 s after the last one counts again) */
    int repeat = key_down[ev->detail] && ev->time - last_press[ev->detail] < 1000;
    key_down[ev->detail] = 1;
    last_press[ev->detail] = ev->time;
    if (repeat) return;
    if (session_locked()) return;
    KeySym ks = XkbKeycodeToKeysym(d, ev->detail, 0, 0);
    if (!ks || is_modifier(ks)) return;
    const char *name = XKeysymToString(ks);
    if (!name) return;
    unsigned m = mods_now();
    for (int i = 0; i < nbinds; i++) {
        if (binds[i].mods == m && !strcmp(binds[i].key, name)) {
            run_action(binds[i].action);
            return;
        }
    }
    if (panel_flag && access(panel_flag, F_OK) == 0 && !m) {
        static const char *nav[] = {"Left", "Right", "Up", "Down", "Return", "KP_Enter", "Escape", "Tab", "space"};
        for (size_t i = 0; i < sizeof nav / sizeof nav[0]; i++)
            if (!strcmp(name, nav[i])) { to_panel(name); return; }
    }
}

/* ------------------------------------------------------------------ main */
static void usage(void) {
    fprintf(stderr, "usage: nfua-overlay-x [--bind ACTION=MODS:KEYSYM]... [--run ARG]... [--reload ARG]...\n"
                    "       [--state FILE] [--toast FILE] [--settings FILE] [--panel-flag FILE] [--panel-sock PATH]\n"
                    "       [--lock FILE] [--corner C] [--dot PX] [--margin PX] [--font FAMILY] [--font-px N]\n"
                    "       [--bg #rgb] [--fg #rgb] [--rec #rgb] [--replay #rgb] [--open-key TEXT] [--dry] [-v]\n");
    exit(2);
}

int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(a, "-v")) { verbose = 1; continue; }
        if (!strcmp(a, "--dry")) { dry = 1; continue; }
        if (!v) usage();
        i++;
        if (!strcmp(a, "--bind") && nbinds < MAXB) {
            const char *eq = strchr(v, '='), *co = eq ? strchr(eq, ':') : NULL;
            if (!eq || !co) usage();
            snprintf(binds[nbinds].action, sizeof binds[0].action, "%.*s", (int)(eq - v), v);
            binds[nbinds].mods = (unsigned)strtoul(eq + 1, NULL, 10);
            snprintf(binds[nbinds].key, sizeof binds[0].key, "%s", co + 1);
            nbinds++;
        } else if (!strcmp(a, "--run") && nrun < MAXRUN) run_argv[nrun++] = (char *)v;
        else if (!strcmp(a, "--reload") && nreload < MAXRUN) reload_argv[nreload++] = (char *)v;
        else if (!strcmp(a, "--state")) state_file = v;
        else if (!strcmp(a, "--toast")) toast_file = v;
        else if (!strcmp(a, "--settings")) settings_file = v;
        else if (!strcmp(a, "--panel-flag")) panel_flag = v;
        else if (!strcmp(a, "--panel-sock")) panel_sock = v;
        else if (!strcmp(a, "--lock")) lock_file = v;
        else if (!strcmp(a, "--corner")) corner = v;
        else if (!strcmp(a, "--dot")) dot_px = atoi(v);
        else if (!strcmp(a, "--margin")) margin_px = atoi(v);
        else if (!strcmp(a, "--font")) font_family = v;
        else if (!strcmp(a, "--font-px")) font_px = atoi(v);
        else if (!strcmp(a, "--bg")) col_bg = v;
        else if (!strcmp(a, "--fg")) col_fg = v;
        else if (!strcmp(a, "--rec")) col_rec = v;
        else if (!strcmp(a, "--replay")) col_replay = v;
        else if (!strcmp(a, "--open-key")) open_key = v;
        else if (!strcmp(a, "--mic-on")) col_mic_on = v;
        else if (!strcmp(a, "--mic-off")) col_mic_off = v;
        else usage();
    }
    const char *held = getenv("NFUA_OVERLAY_X_LOCKFD");
    int lockfd = held ? atoi(held) : -1;
    if (lockfd >= 0 && fcntl(lockfd, F_GETFD) < 0) lockfd = -1;
    unsetenv("NFUA_OVERLAY_X_LOCKFD");
    if (lock_file && lockfd < 0) {   /* one copy per user and screen; kept across a reload exec */
        lockfd = open(lock_file, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
        if (lockfd < 0 || flock(lockfd, LOCK_EX | LOCK_NB) != 0) {
            fprintf(stderr, "nfua-overlay-x: already running\n");
            return 0;
        }
    }
    if (lockfd >= 0) {
        int fl = fcntl(lockfd, F_GETFD);
        if (fl >= 0) fcntl(lockfd, F_SETFD, fl | FD_CLOEXEC);
    }
    d = XOpenDisplay(NULL);
    if (!d) { fprintf(stderr, "nfua-overlay-x: cannot open the display\n"); return 1; }
    scr = DefaultScreen(d);
    root = RootWindow(d, scr);
    sw = DisplayWidth(d, scr);
    sh = DisplayHeight(d, scr);
    if (nbinds > 0) {
        int ev, er, major = 2, minor = 2; /* 2.1+: raw events also during another client's grab */
        if (!XQueryExtension(d, "XInputExtension", &xi_opcode, &ev, &er) || XIQueryVersion(d, &major, &minor) != Success) {
            fprintf(stderr, "nfua-overlay-x: no XInput 2\n");
            return 1;
        }
        unsigned char mask[XIMaskLen(XI_LASTEVENT)] = {0};
        XIEventMask em = {XIAllMasterDevices, sizeof mask, mask};
        XISetMask(mask, XI_RawKeyPress);
        XISetMask(mask, XI_RawKeyRelease);
        XISelectEvents(d, root, &em, 1);
    }
    XSelectInput(d, root, StructureNotifyMask);
    make_windows();

    int in = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    char dirs[3][4096];
    const char *files[3] = {state_file, toast_file, settings_file};
    for (int k = 0; k < 3; k++) {
        if (!files[k]) continue;
        snprintf(dirs[k], sizeof dirs[k], "%s", files[k]);
        char *slash = strrchr(dirs[k], '/');
        if (slash) *slash = 0;
        mkdir(dirs[k], 0700);
        inotify_add_watch(in, dirs[k], IN_CLOSE_WRITE | IN_MOVED_TO | IN_DELETE | IN_CREATE);
    }
    read_state(1);
    read_toast_file();
    XFlush(d);
    printf("READY %d\n", (int)getpid());
    fflush(stdout);

    struct pollfd pf[2] = {{ConnectionNumber(d), POLLIN, 0}, {in, POLLIN, 0}};
    for (;;) {
        while (XPending(d)) {
            XEvent e;
            XNextEvent(d, &e);
            if (xi_opcode >= 0 && e.type == GenericEvent && e.xcookie.extension == xi_opcode && XGetEventData(d, &e.xcookie)) {
                if (e.xcookie.evtype == XI_RawKeyPress) on_raw_press(e.xcookie.data);
                else if (e.xcookie.evtype == XI_RawKeyRelease) on_raw_release(e.xcookie.data);
                XFreeEventData(d, &e.xcookie);
            } else if (e.type == VisibilityNotify && e.xvisibility.state != VisibilityUnobscured) {
                if (session_locked()) {
                    dot_state = 0;
                    pill_text[0] = 0;
                    toast_text[0] = 0;
                    toast_action = 0;
                    XUnmapWindow(d, dotw);
                    XUnmapWindow(d, toastw);
                    XFlush(d);
                } else {
                    XRaiseWindow(d, e.xvisibility.window);          /* something covered it: back on top */
                }
            } else if (e.type == Expose && e.xexpose.window == toastw && e.xexpose.count == 0) {
                draw_toast();
            } else if (e.type == Expose && e.xexpose.window == dotw && e.xexpose.count == 0) {
                draw_pill(1);
            } else if (e.type == ButtonPress && e.xbutton.window == toastw && toast_action) {
                if (session_locked()) {
                    hide_toast();
                    XUnmapWindow(d, dotw);
                    XFlush(d);
                } else {
                    char act[32];
                    snprintf(act, sizeof act, "%s", toast_act[0] ? toast_act : "open_last");
                    hide_toast();
                    run_action(act);
                }
            } else if (e.type == ConfigureNotify && e.xconfigure.window == root) {
                sw = e.xconfigure.width;
                sh = e.xconfigure.height;
                if (dot_state) place_pill();
            }
        }
        int left = toast_left_ms();
        if (left == 0) { hide_toast(); left = -1; }
        int tick = pill_tick_ms();                       /* only while recording: the REC timer */
        if (tick >= 0 && (left < 0 || tick < left)) left = tick;
        int r = poll(pf, 2, left);
        if (dot_state == 2) draw_pill(0);
        if (r < 0 && errno != EINTR) break;
        if (pf[1].revents & POLLIN) {
            char buf[4096] __attribute__((aligned(__alignof__(struct inotify_event))));
            ssize_t n;
            int st = 0, to = 0, se = 0;
            while ((n = read(in, buf, sizeof buf)) > 0) {
                for (char *p = buf; p < buf + n;) {
                    struct inotify_event *ie = (struct inotify_event *)p;
                    if (ie->len) {
                        if (state_file && !strcmp(ie->name, strrchr(state_file, '/') + 1)) st = 1;
                        if (toast_file && !strcmp(ie->name, strrchr(toast_file, '/') + 1)) to = 1;
                        if (settings_file && !strcmp(ie->name, strrchr(settings_file, '/') + 1)) se = 1;
                    }
                    p += sizeof *ie + ie->len;
                }
            }
            if (st) read_state(0);
            if (to) read_toast_file();
            if (se && nreload) {
                logf_("settings changed: reload%s%s", NULL, NULL);
                reload_argv[nreload] = NULL;
                if (lockfd >= 0) {
                    int fl = fcntl(lockfd, F_GETFD);
                    if (fl >= 0) fcntl(lockfd, F_SETFD, fl & ~FD_CLOEXEC);
                    char fdtext[16];
                    snprintf(fdtext, sizeof fdtext, "%d", lockfd);
                    setenv("NFUA_OVERLAY_X_LOCKFD", fdtext, 1);
                }
                XCloseDisplay(d);
                execvp(reload_argv[0], reload_argv);
                _exit(127);
            }
        }
        if (pf[0].revents & (POLLHUP | POLLERR)) break;
        XFlush(d);
    }
    return 0;
}
