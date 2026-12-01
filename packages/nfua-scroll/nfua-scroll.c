/* nfua-scroll-watch - mouse wheel "lines per notch" for the whole desktop (replaces imwheel).
 *
 * The scaling itself is done inside the X input driver by the local patch
 * driver/scroll-wheel-factor.patch: the device property "libinput Scroll Wheel Factor".
 * This helper only SETS that property. It never grabs anything, never sends an input event
 * and is not in the path of motion, clicks or wheel events:
 *   - the factor of the rule that matches the ACTIVE window's class (default "lines"),
 *   - 1 while Ctrl, Shift, Alt or Win is held (zoom / sideways scroll: once per notch),
 *   - set again when a mouse is plugged in or anything else changes the property.
 * It sleeps in poll() on the X connection and an inotify descriptor (settings): no polling.
 *
 * Fail-safe: a supervisor process (the parent) only waits for the worker. When the worker
 * dies it puts the factor back to 1 (plain wheel) and starts a new worker after 2 s, at most
 * 5 times in 10 minutes. Stopped cleanly (SIGTERM) the worker itself sets 1. A driver without
 * the property (stock file) = plain wheel, reported in the status.
 *
 *   cc -O2 -Wall -Wextra -o nfua-scroll-watch nfua-scroll.c -lX11 -lXi     (build.sh)
 *   nfua-scroll-watch [-v] [-f]      -f = no supervisor (tests, debugging)
 *   nfua-scroll-watch --reset        set the factor to 1 on every device and leave
 *
 * No answering X display at the start (2026-11-26, xwait.h): the worker waits up to NFUA_DISPLAY_WAIT s (8)
 * and leaves with 75; the supervisor starts it again NFUA_SCROLL_DISPLAY_PAUSE s later (2), at most
 * NFUA_SCROLL_DISPLAY_TRIES times in a row (5), then exits 0 (not counted as worker deaths); -f and TRIES 0
 * exit 75. X gone while running: xioerr, worker exit 3, supervisor exit 1 (no core).
 *
 * Settings ~/.config/nfua/scroll/config.json (read again when the file changes):
 *   "enabled": true, "lines": 3, "modifier_once": true,
 *   "rules": ["^nfua-explorer$=2", "cs2|steam_app=leave", "mpv=leave"]
 *   rule = EXPRESSION=LINES or EXPRESSION=leave (leave = 1, the plain wheel); expressions are
 *   extended regular expressions, no case, tried on class and instance name; first match wins.
 * Status: $XDG_RUNTIME_DIR/nfua-scroll_<display>.status.json (written at startup and on SIGUSR1).
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <pwd.h>
#include <regex.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define MAXLIST 32
#define MAXLINES 10

/* ---------------------------------------------------------------- tiny JSON reader
 * Enough for a flat settings object: numbers, true / false, strings, lists of strings.
 * Anything else is skipped. Returns 0 when the text is not one JSON object. */
static const char *js_ws(const char *p) { while (*p && isspace((unsigned char)*p)) p++; return p; }

static const char *js_string(const char *p, char **out)   /* p at the opening quote */
{
    size_t cap = strlen(p) + 1, n = 0;
    char *s = malloc(cap);
    if (!s) return NULL;
    for (p++; *p && *p != '"'; p++) {
        unsigned c = (unsigned char)*p;
        if (c == '\\') {
            p++;
            switch (*p) {
            case 'n': c = '\n'; break; case 't': c = '\t'; break; case 'r': c = '\r'; break;
            case 'b': c = '\b'; break; case 'f': c = '\f'; break;
            case 'u': {
                unsigned v = 0;
                for (int i = 1; i <= 4; i++) {
                    if (!isxdigit((unsigned char)p[i])) { free(s); return NULL; }
                    v = v * 16 + (unsigned)(isdigit((unsigned char)p[i]) ? p[i] - '0' : (tolower(p[i]) - 'a' + 10));
                }
                p += 4;
                if (v < 0x80) s[n++] = (char)v;
                else if (v < 0x800) { s[n++] = (char)(0xc0 | (v >> 6)); s[n++] = (char)(0x80 | (v & 0x3f)); }
                else { s[n++] = (char)(0xe0 | (v >> 12)); s[n++] = (char)(0x80 | ((v >> 6) & 0x3f)); s[n++] = (char)(0x80 | (v & 0x3f)); }
                continue;
            }
            case 0: free(s); return NULL;
            default: c = (unsigned char)*p;
            }
        }
        s[n++] = (char)c;
    }
    if (*p != '"') { free(s); return NULL; }
    s[n] = 0;
    if (out) *out = s; else free(s);
    return p + 1;
}

static const char *js_skip(const char *p, int depth);

static const char *js_list(const char *p, char **items, int *count, int depth)   /* p at '[' */
{
    int n = 0, strings_only = 1;
    p = js_ws(p + 1);
    if (*p == ']') { if (count) *count = 0; return p + 1; }
    for (;;) {
        p = js_ws(p);
        if (*p == '"' && items && n < MAXLIST) { p = js_string(p, &items[n]); if (p) n++; }
        else { if (*p != '"') strings_only = 0; p = js_skip(p, depth + 1); }
        if (!p) break;
        p = js_ws(p);
        if (*p == ',') { p++; continue; }
        if (*p == ']') { p++; break; }
        p = NULL; break;
    }
    if (!p || !strings_only) {
        if (items) for (int i = 0; i < n; i++) free(items[i]);
        if (p && count) *count = -1;           /* a list, but not of strings: not usable */
        return p;
    }
    if (count) *count = n;
    return p;
}

static const char *js_skip(const char *p, int depth)
{
    if (!p || depth > 32) return NULL;
    p = js_ws(p);
    if (*p == '"') return js_string(p, NULL);
    if (*p == '[') return js_list(p, NULL, NULL, depth);
    if (*p == '{') {
        p = js_ws(p + 1);
        if (*p == '}') return p + 1;
        for (;;) {
            p = js_ws(p);
            if (*p != '"' || !(p = js_string(p, NULL))) return NULL;
            p = js_ws(p);
            if (*p != ':' || !(p = js_skip(p + 1, depth + 1))) return NULL;
            p = js_ws(p);
            if (*p == ',') { p++; continue; }
            return *p == '}' ? p + 1 : NULL;
        }
    }
    const char *q = p;
    while (*q && (isalnum((unsigned char)*q) || strchr("+-.", *q))) q++;
    return q > p ? q : NULL;
}

static void js_out(FILE *f, const char *s)
{
    fputc('"', f);
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') fprintf(f, "\\%c", c);
        else if (c < 0x20) fprintf(f, "\\u%04x", c);
        else fputc(c, f);
    }
    fputc('"', f);
}


/* ---------------------------------------------------------------- settings and rules
 * Free of X calls so tests/test-rules.c can drive them. */
struct rule { char *text; regex_t re; int lines; int ok; };
struct settings {
    int enabled, lines, modifier_once;
    int nrules; struct rule rules[MAXLIST];
    int nbad; char bad[200];              /* rule entries that were not usable */
};

static void settings_free(struct settings *s)
{
    for (int i = 0; i < s->nrules; i++) { if (s->rules[i].ok) regfree(&s->rules[i].re); free(s->rules[i].text); }
    s->nrules = 0;
}

/* "EXPRESSION=3" / "EXPRESSION=leave": split at the LAST '='. 0 = not usable. */
static int rule_parse(const char *text, struct rule *r)
{
    const char *eq = strrchr(text, '=');
    if (!eq || eq == text) return 0;
    int lines;
    if (!strcmp(eq + 1, "leave")) lines = 1;
    else {
        char *end;
        long v = strtol(eq + 1, &end, 10);
        if (end == eq + 1 || *end || v < 1 || v > MAXLINES) return 0;
        lines = (int)v;
    }
    char *expr = strndup(text, (size_t)(eq - text));
    if (!expr) return 0;
    int rc = regcomp(&r->re, expr, REG_EXTENDED | REG_ICASE | REG_NOSUB);
    free(expr);
    if (rc != 0) return 0;
    r->text = strdup(text); r->lines = lines; r->ok = 1;
    return 1;
}

#define EXPLORER_RULE "^nfua-explorer$=2"

static void settings_add_rule(struct settings *s, const char *text)
{
    if (s->nrules >= MAXLIST) return;
    if (rule_parse(text, &s->rules[s->nrules])) s->nrules++;
    else { s->nbad++; if (!s->bad[0]) snprintf(s->bad, sizeof s->bad, "%s", text); }
}

static void settings_defaults(struct settings *s)
{
    memset(s, 0, sizeof *s);
    s->enabled = 1; s->lines = 3; s->modifier_once = 1;
    settings_add_rule(s, EXPLORER_RULE);
    settings_add_rule(s, "cs2|steam_app=leave");
    settings_add_rule(s, "mpv=leave");
}

/* text -> settings over the defaults. 1 = fine, 0 = not a JSON object (defaults returned). */
static int settings_parse(const char *text, struct settings *s)
{
    struct settings d;
    settings_defaults(&d);
    const char *p = js_ws(text);
    int ok = 0;
    if (*p != '{') goto done;
    p = js_ws(p + 1);
    if (*p == '}') { ok = *js_ws(p + 1) == 0; goto done; }
    for (;;) {
        char *key = NULL;
        p = js_ws(p);
        if (*p != '"' || !(p = js_string(p, &key))) { free(key); goto done; }
        p = js_ws(p);
        if (*p != ':') { free(key); goto done; }
        p = js_ws(p + 1);
        int isbool = !strncmp(p, "true", 4) || !strncmp(p, "false", 5);
        if (!strcmp(key, "enabled") && isbool) { d.enabled = *p == 't'; p = js_skip(p, 0); }
        else if (!strcmp(key, "modifier_once") && isbool) { d.modifier_once = *p == 't'; p = js_skip(p, 0); }
        else if (!strcmp(key, "lines") && isdigit((unsigned char)*p)) {
            char *end; long v = strtol(p, &end, 10);
            if (v >= 1 && v <= MAXLINES && *end != '.' && *end != 'e' && *end != 'E') d.lines = (int)v;
            p = js_skip(p, 0);
        } else if (!strcmp(key, "rules") && *p == '[') {
            char *items[MAXLIST]; int n = 0;
            p = js_list(p, items, &n, 0);
            if (p && n >= 0) {
                settings_free(&d); d.nbad = 0; d.bad[0] = 0;
                for (int i = 0; i < n; i++) { settings_add_rule(&d, items[i]); free(items[i]); }
            }
        } else p = js_skip(p, 0);
        free(key);
        if (!p) goto done;
        p = js_ws(p);
        if (*p == ',') { p++; continue; }
        if (*p == '}') { ok = *js_ws(p + 1) == 0; goto done; }
        goto done;
    }
done:
    if (!ok) { settings_free(&d); settings_defaults(&d); }
    *s = d;
    return ok;
}

#define MOD_NONE 0
/* The factor for this moment. *rule = index of the matching rule, -1 default, -2 modifier, -3 off. */
static int pick_lines(const struct settings *s, int modifier_held, const char *cls, const char *inst, int *rule)
{
    int r = -1, lines = s->lines;
    if (!s->enabled) { if (rule) *rule = -3; return 1; }
    for (int i = 0; i < s->nrules; i++) {
        if ((cls && *cls && regexec(&s->rules[i].re, cls, 0, NULL, 0) == 0) ||
            (inst && *inst && regexec(&s->rules[i].re, inst, 0, NULL, 0) == 0)) { r = i; lines = s->rules[i].lines; break; }
    }
    if (modifier_held && s->modifier_once && lines != 1) { r = -2; lines = 1; }
    if (rule) *rule = r;
    return lines;
}

#ifndef TEST
/* ---------------------------------------------------------------- the resident program */
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/XKBlib.h>
#include <X11/extensions/XInput2.h>
#include <sys/file.h>
#include <sys/inotify.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include "xwait.h"

#define PROP_NAME "libinput Scroll Wheel Factor"
#define MAXDEV 16

static struct settings cfg;
static char cfg_path[1024], status_path[1024], watch_path[1024], run_dir[512], disp_id[32] = "none";
static int run_fixed;               /* run_dir given by the environment (tests) */
static int verbose, cfg_ok = 1;
static volatile sig_atomic_t quit_flag, usr1_flag;
static char last_error[400];
static time_t last_error_at, started_at;

static Display *dpy;
static int xi_opcode, xkb_event = -1;
static Atom a_prop, a_float, a_active, a_wmclass;
static struct { int id; float value; char name[96]; } dev[MAXDEV];
static int ndev;
static int xtest_ids[8], nxtest;
static Window active_win;
static char active_class[128], active_inst[128];
static int mods_held, cur_lines = 1, cur_rule = -1;
static long n_sets, n_external, n_up, n_down, n_replug, n_restarts;
static int replug_pending;      /* a mouse came, not counted yet: scan_devices() counts it once the property is there */
static double notches_up, notches_down;
static int confirm_pending, seen_key, seen_button, status_watch;
static long countdown;                  /* the guard's countdown we are in (its deadline), 0 = none */
static long reported;                   /* the countdown we already reported input for and offered the prompt */
static pid_t sup_pid;

static void note(const char *fmt, ...)
{
    if (!verbose) return;
    va_list ap; va_start(ap, fmt);
    fputs("nfua-scroll: ", stderr); vfprintf(stderr, fmt, ap); fputc('\n', stderr);
    va_end(ap);
}

static void set_error(const char *fmt, ...)
{
    va_list ap; va_start(ap, fmt);
    vsnprintf(last_error, sizeof last_error, fmt, ap);
    va_end(ap);
    last_error_at = time(NULL);
    fprintf(stderr, "nfua-scroll: %s\n", last_error);
}

static const char *home_dir(void)
{
    const char *h = getenv("HOME");
    if (h && *h) return h;
    struct passwd *pw = getpwuid(getuid());
    return pw ? pw->pw_dir : "/";
}

static const char *runtime_dir(void)
{
    const char *r = getenv("XDG_RUNTIME_DIR");
    return r && *r ? r : "/tmp";
}

static void paths(void)
{
    const char *disp = getenv("DISPLAY");
    const char *c = disp ? strrchr(disp, ':') : NULL;
    if (c && isdigit((unsigned char)c[1])) { size_t n = strspn(c + 1, "0123456789"); if (n < sizeof disp_id) { memcpy(disp_id, c + 1, n); disp_id[n] = 0; } }
    const char *o = getenv("NFUA_SCROLL_CONFIG"), *xc = getenv("XDG_CONFIG_HOME"), *rd = getenv("NFUA_SCROLL_RUN");
    if (o && *o) snprintf(cfg_path, sizeof cfg_path, "%s", o);
    else if (xc && *xc) snprintf(cfg_path, sizeof cfg_path, "%s/nfua/scroll/config.json", xc);
    else snprintf(cfg_path, sizeof cfg_path, "%s/.config/nfua/scroll/config.json", home_dir());
    snprintf(status_path, sizeof status_path, "%s/nfua-scroll_%s.status.json", runtime_dir(), disp_id);
    snprintf(watch_path, sizeof watch_path, "%s/nfua-scroll_%s.watch", runtime_dir(), disp_id);
    run_fixed = rd && *rd;
    snprintf(run_dir, sizeof run_dir, "%s", run_fixed ? rd : "/run/nfua-scroll");
}

static void write_status(void)
{
    char tmp[1100];
    snprintf(tmp, sizeof tmp, "%s.tmp", status_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    fprintf(f, "{\"pid\": %d, \"worker_pid\": %d, \"display\": ", (int)sup_pid, (int)getpid());
    js_out(f, getenv("DISPLAY") ? getenv("DISPLAY") : "");
    fprintf(f, ", \"since\": %ld, \"driver\": \"%s\", \"devices\": [", (long)started_at, ndev ? "patched" : "without the property");
    for (int i = 0; i < ndev; i++) { fprintf(f, "%s{\"id\": %d, \"name\": ", i ? ", " : "", dev[i].id); js_out(f, dev[i].name); fprintf(f, ", \"factor\": %g}", dev[i].value); }
    fprintf(f, "], \"factor\": %d, \"wheel\": \"%s\", \"active_class\": ", ndev ? cur_lines : 1,
            ndev ? (cur_lines == 1 ? "plain (1 step per notch)" : "scaled") : "plain wheel: driver without the property");
    js_out(f, active_class);
    fputs(", \"active_instance\": ", f); js_out(f, active_inst);
    fputs(", \"active_rule\": ", f);
    js_out(f, cur_rule >= 0 && cur_rule < cfg.nrules ? cfg.rules[cur_rule].text
              : cur_rule == -2 ? "modifier held: once per notch" : cur_rule == -3 ? "switched off" : "default lines");
    fprintf(f, ", \"modifier_held\": %s, \"steps_out_up\": %ld, \"steps_out_down\": %ld, \"notches_in_up\": %ld, \"notches_in_down\": %ld,"
               " \"factor_changes\": %ld, \"changed_by_others\": %ld, \"replugs\": %ld, \"worker_restarts\": %ld, \"confirm_pending\": %s,"
               " \"prompt_offered\": %s, \"settings_file_ok\": %s, \"last_error\": ",
            mods_held ? "true" : "false", n_up, n_down, lround(notches_up), lround(notches_down), n_sets, n_external, n_replug, n_restarts,
            confirm_pending ? "true" : "false", reported && reported == countdown ? "true" : "false", cfg_ok ? "true" : "false");
    js_out(f, last_error);
    fprintf(f, ", \"last_error_at\": %ld, \"enabled\": %s, \"lines\": %d, \"modifier_once\": %s, \"rules\": [", (long)last_error_at,
            cfg.enabled ? "true" : "false", cfg.lines, cfg.modifier_once ? "true" : "false");
    for (int i = 0; i < cfg.nrules; i++) { if (i) fputs(", ", f); js_out(f, cfg.rules[i].text); }
    fputs("]}\n", f);
    if (fclose(f) == 0) rename(tmp, status_path); else unlink(tmp);
}

static void load_settings(void)
{
    struct settings s;
    FILE *f = fopen(cfg_path, "r");
    int ok = 1;
    if (f) {
        char *text = NULL; size_t n = 0, cap = 0;
        for (;;) {
            if (n + 4097 > cap) { cap += 8192; char *t = realloc(text, cap); if (!t) { free(text); text = NULL; break; } text = t; }
            size_t r = fread(text + n, 1, 4096, f);
            n += r;
            if (r == 0) break;
        }
        fclose(f);
        if (text) { text[n] = 0; ok = settings_parse(text, &s); free(text); }
        else { settings_defaults(&s); ok = 0; }
    } else settings_defaults(&s);
    if (!ok) {
        settings_free(&s);
        if (cfg_ok) set_error("settings file %s is not valid JSON: the settings in use stay", cfg_path);
        cfg_ok = 0;
        return;
    }
    cfg_ok = 1;
    settings_free(&cfg);
    cfg = s;
    if (cfg.nbad) set_error("%d rule(s) not usable and skipped, first: \"%s\"", cfg.nbad, cfg.bad);
    note("settings: enabled=%d lines=%d rules=%d", cfg.enabled, cfg.lines, cfg.nrules);
}

/* ---- X side */
static int xerr(Display *d, XErrorEvent *e) { (void)d; (void)e; return 0; }   /* a window or device that just went away */
static int xioerr(Display *d) { (void)d; _exit(3); }                          /* the X server is gone: nothing to reset */

/* current value of our property on a device; 0 = the device does not have it */
static int read_factor(int id, float *out)
{
    Atom type; int fmt; unsigned long n, left; unsigned char *data = NULL;
    if (XIGetProperty(dpy, id, a_prop, 0, 1, False, AnyPropertyType, &type, &fmt, &n, &left, &data) != Success || !data) return 0;
    int ok = type == a_float && fmt == 32 && n == 1;
    if (ok) memcpy(out, data, sizeof *out);
    XFree(data);
    return ok;
}

static void scan_devices(void)
{
    int n, had = ndev;
    XIDeviceInfo *di = XIQueryDevice(dpy, XIAllDevices, &n);
    ndev = nxtest = 0;
    for (int i = 0; di && i < n; i++) {
        if (strstr(di[i].name, "XTEST")) { if (nxtest < 8) xtest_ids[nxtest++] = di[i].deviceid; continue; }
        if (di[i].use != XISlavePointer && di[i].use != XIFloatingSlave) continue;
        float v;
        if (ndev < MAXDEV && read_factor(di[i].deviceid, &v)) {
            dev[ndev].id = di[i].deviceid; dev[ndev].value = v;
            snprintf(dev[ndev].name, sizeof dev[ndev].name, "%s", di[i].name);
            ndev++;
        }
    }
    if (di) XIFreeDeviceInfo(di);
    /* a mouse came (hierarchy event): one re-plug, counted at the first scan that finds the property,
       whichever event led to it (before 2026-11-27 only a property event of an unknown device counted it,
       so a scan of a later hierarchy event that already found the property left it uncounted) */
    if (replug_pending && ndev) { n_replug++; replug_pending = 0; }
    if (!ndev && (had || !last_error[0])) set_error("driver without the property (\"%s\"): plain wheel", PROP_NAME);
    if (ndev && !had && strstr(last_error, "driver without the property")) last_error[0] = 0;
    note("devices with the property: %d", ndev);
}

static void apply(void)
{
    int rule;
    int lines = pick_lines(&cfg, mods_held, active_class, active_inst, &rule);
    int changed = lines != cur_lines || rule != cur_rule;
    cur_lines = lines; cur_rule = rule;
    for (int i = 0; i < ndev; i++) {
        if (dev[i].value == (float)lines) continue;
        float v = (float)lines;
        XIChangeProperty(dpy, dev[i].id, a_prop, a_float, 32, PropModeReplace, (unsigned char *)&v, 1);
        dev[i].value = v;
        n_sets++;
        changed = 1;
    }
    XFlush(dpy);
    if (changed) note("factor %d (%s / %s)", lines, active_class, active_inst);
}

static void reset_all(Display *d)
{
    Atom prop = XInternAtom(d, PROP_NAME, False), flt = XInternAtom(d, "FLOAT", False);
    int n;
    XIDeviceInfo *di = XIQueryDevice(d, XIAllDevices, &n);
    for (int i = 0; di && i < n; i++) {
        Atom type; int fmt; unsigned long cnt, left; unsigned char *data = NULL;
        if (strstr(di[i].name, "XTEST") || (di[i].use != XISlavePointer && di[i].use != XIFloatingSlave)) continue;
        if (XIGetProperty(d, di[i].deviceid, prop, 0, 1, False, AnyPropertyType, &type, &fmt, &cnt, &left, &data) != Success || !data) continue;
        if (type == flt && fmt == 32 && cnt == 1) {
            float one = 1.0f;
            if (memcmp(data, &one, sizeof one))
                XIChangeProperty(d, di[i].deviceid, prop, flt, 32, PropModeReplace, (unsigned char *)&one, 1);
        }
        XFree(data);
    }
    if (di) XIFreeDeviceInfo(di);
    XSync(d, False);
}

/* THE one place that says which window's rule counts: the active window (what imwheel's rules
 * meant in practice). "The window under the pointer" would be a change here only. */
static Window rule_window(void)
{
    Atom type; int fmt; unsigned long n, left; unsigned char *data = NULL;
    Window w = None;
    if (XGetWindowProperty(dpy, DefaultRootWindow(dpy), a_active, 0, 1, False, XA_WINDOW, &type, &fmt, &n, &left, &data) == Success && data) {
        if (n == 1 && fmt == 32) w = (Window)*(unsigned long *)data;
        XFree(data);
    }
    return w;
}

static void read_active(void)
{
    Window w = rule_window();
    if (w != active_win) {
        if (active_win) XSelectInput(dpy, active_win, NoEventMask);
        active_win = w;
        if (w) XSelectInput(dpy, w, PropertyChangeMask);       /* a class that is set late */
    }
    active_class[0] = active_inst[0] = 0;
    XClassHint ch = {0};
    if (w && XGetClassHint(dpy, w, &ch)) {
        if (ch.res_class) { snprintf(active_class, sizeof active_class, "%s", ch.res_class); XFree(ch.res_class); }
        if (ch.res_name) { snprintf(active_inst, sizeof active_inst, "%s", ch.res_name); XFree(ch.res_name); }
    }
}

static int is_xtest(int id)
{
    for (int i = 0; i < nxtest; i++) if (xtest_ids[i] == id) return 1;
    return 0;
}

static int status_watch_open(void)
{
    int fd = open(watch_path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    int open_now = flock(fd, LOCK_EX | LOCK_NB) != 0 && (errno == EWOULDBLOCK || errno == EAGAIN);
    if (!open_now) flock(fd, LOCK_UN);
    close(fd);
    return open_now;
}

static void check_status_watch(void)
{
    status_watch = status_watch_open();
}

static void select_events(void)
{
    unsigned char all[XIMaskLen(XI_LASTEVENT)] = {0}, master[XIMaskLen(XI_LASTEVENT)] = {0};
    XISetMask(all, XI_HierarchyChanged); XISetMask(all, XI_PropertyEvent);
    if ((confirm_pending && !(seen_key && seen_button)) || status_watch || verbose)
        XISetMask(master, XI_RawButtonPress);                       /* counters while status view open, or driver confirm */
    if (confirm_pending && !(seen_key && seen_button))
        XISetMask(master, XI_RawKeyPress);
    XIEventMask m[2] = {{XIAllDevices, sizeof all, all}, {XIAllMasterDevices, sizeof master, master}};
    XISelectEvents(dpy, DefaultRootWindow(dpy), m, 2);
}

/* The switch armed its guard and waits for a confirmation (system/nfua-scroll-driver).
 * The guard's countdown: the deadline written in /run/nfua-scroll/pending, 0 when nothing is pending. */
static long read_countdown(void)
{
    char p[600], buf[256];
    if (!run_fixed)
        snprintf(run_dir, sizeof run_dir, "/run/nfua-scroll");
    snprintf(p, sizeof p, "%s/pending", run_dir);
    int fd = open(p, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    ssize_t n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n <= 0) return 0;
    buf[n] = 0;
    const char *k = strstr(buf, "\"deadline\"");
    long dl = 0;
    if (k && (k = strchr(k, ':'))) dl = strtol(k + 1, NULL, 10);
    return dl > 0 ? dl : 1;              /* pending without a readable deadline: one countdown "1" */
}

/* Remembered across worker restarts in the log-on's runtime folder: the countdown for which
 * the prompt was offered already. */
static void offered_path(char *p, size_t n)
{
    snprintf(p, n, "%s/nfua-scroll_%s.offered", runtime_dir(), disp_id);
}

static long read_offered(void)
{
    char p[1024], buf[64];
    offered_path(p, sizeof p);
    int fd = open(p, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    ssize_t n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n <= 0) return 0;
    buf[n] = 0;
    return strtol(buf, NULL, 10);
}

/* The switch armed its guard and waits for a confirmation (system/nfua-scroll-driver).
 * Input is reported and the prompt offered ONCE per countdown: not again after a status
 * request (SIGUSR1), a device change or a restart of the worker. */
static void check_pending(void)
{
    long dl = read_countdown();
    if (dl != countdown) { countdown = dl; seen_key = seen_button = 0; }
    if (dl && !reported && read_offered() == dl) reported = dl;
    confirm_pending = dl != 0 && ndev > 0 && dl != reported;
}

static void input_seen(void)
{
    char p[1024];
    snprintf(p, sizeof p, "%s/drop/input-seen", run_dir);
    int fd = open(p, O_WRONLY | O_CREAT | O_CLOEXEC, 0644);
    if (fd >= 0) close(fd); else set_error("cannot write %s: %s", p, strerror(errno));
    reported = countdown;
    offered_path(p, sizeof p);
    FILE *f = fopen(p, "w");
    if (f) { fprintf(f, "%ld\n", countdown); fclose(f); }
    note("real keyboard and mouse events seen through the patched driver (countdown %ld)", countdown);
    const char *front = getenv("NFUA_SCROLL_FRONT");
    char def[1024];
    if (!front || !*front) {
        snprintf(def, sizeof def, "%s/.local/bin/nfua-scroll", home_dir());
        front = access(def, X_OK) == 0 ? def : "/usr/bin/nfua-scroll";
    }
    pid_t pid = fork();                                         /* offer the confirmation (a notification with a button) */
    if (pid == 0) {
        if (fork() == 0) { setsid(); execl(front, front, "--offer-confirm", (char *)NULL); _exit(127); }
        _exit(0);
    }
    if (pid > 0) waitpid(pid, NULL, 0);
}

/* Self-pipe of the worker: the handler also writes one byte, so a signal that comes after the loop's
 * last look at its flags but before poll() still ends the wait at once (a SIGTERM used to wait in
 * poll() for the next X event, on a quiet desktop for ever; a SIGUSR1 = "read the pending file" too).
 * Both ends O_CLOEXEC | O_NONBLOCK, made by the worker before its loop. */
static int sig_pipe[2] = {-1, -1};
static void on_sig(int s)
{
    if (s == SIGUSR1) usr1_flag = 1; else quit_flag = 1;
    int e = errno;
    if (sig_pipe[1] >= 0 && write(sig_pipe[1], "s", 1) < 0) {}
    errno = e;
}

/* tests only (NFUA_SCROLL_TEST=1): a pause of NAME ms at a race window, announced on stderr */
static void test_pause(const char *name, const char *where)
{
    const char *t = getenv("NFUA_SCROLL_TEST"), *v = getenv(name);
    long ms = t && !strcmp(t, "1") && v ? atol(v) : 0;
    if (ms <= 0) return;
    fprintf(stderr, "nfua-scroll: test: waiting %ld ms %s\n", ms, where);
    struct timespec ts = {ms / 1000, (ms % 1000) * 1000000L};
    nanosleep(&ts, NULL);
}

/* mkdir -p (0700): the settings folder ~/.config/nfua/<app> may be two levels new */
static void mkdirs(const char *path)
{
    char p[1024];
    snprintf(p, sizeof p, "%s", path);
    for (char *q = p + 1; *q; q++)
        if (*q == '/') { *q = 0; mkdir(p, 0700); *q = '/'; }
    mkdir(p, 0700);
}

static int worker(void)
{
    const char *disp = getenv("DISPLAY");
    /* X slow or restarting: wait for it (xwait.h); never answered = 75, which the supervisor tries
     * again a few times (not a worker death); -f passes it on as the exit code */
    char why[300]; int fatal;
    dpy = xwait_open(xwait_env_seconds("NFUA_DISPLAY_WAIT", XWAIT_DEFAULT_SECS), why, sizeof why, &fatal, &quit_flag);
    if (!dpy && quit_flag) return 0;
    if (!dpy) {
        const char *tail = sup_pid == getpid() ? "; exit 75 so it can be started again" : "";
        if (fatal) fprintf(stderr, "nfua-scroll: no X display (%s)%s\n", why, tail);
        else fprintf(stderr, "nfua-scroll: no X display %s after %g s (%s)%s\n", disp ? disp : "",
                     xwait_env_seconds("NFUA_DISPLAY_WAIT", XWAIT_DEFAULT_SECS), why, tail);
        return XWAIT_EX_TEMPFAIL;
    }
    XSetErrorHandler(xerr);
    XSetIOErrorHandler(xioerr);
    int ev, err, major = 2, minor = 2;
    if (!XQueryExtension(dpy, "XInputExtension", &xi_opcode, &ev, &err) ||
        XIQueryVersion(dpy, &major, &minor) != Success || major * 10 + minor < 21) {
        fprintf(stderr, "nfua-scroll: XInput 2.1+ needed\n");
        return 3;
    }
    Window root = DefaultRootWindow(dpy);
    a_prop = XInternAtom(dpy, PROP_NAME, False);
    a_float = XInternAtom(dpy, "FLOAT", False);
    a_active = XInternAtom(dpy, "_NET_ACTIVE_WINDOW", False);
    a_wmclass = XA_WM_CLASS;
    XSelectInput(dpy, root, PropertyChangeMask);
    int xkb_op, xkb_err, kmaj = XkbMajorVersion, kmin = XkbMinorVersion;
    if (XkbQueryExtension(dpy, &xkb_op, &xkb_event, &xkb_err, &kmaj, &kmin)) {
        XkbSelectEventDetails(dpy, XkbUseCoreKbd, XkbStateNotify, XkbModifierStateMask, XkbModifierStateMask);
        XkbStateRec st;
        if (XkbGetState(dpy, XkbUseCoreKbd, &st) == Success) mods_held = (st.mods & (ShiftMask | ControlMask | Mod1Mask | Mod4Mask)) != 0;
    } else xkb_event = -1;

    started_at = time(NULL);
    settings_defaults(&cfg);
    load_settings();
    scan_devices();
    check_pending();
    check_status_watch();
    select_events();
    read_active();
    cur_lines = -1;
    apply();

    char dir[1024];
    snprintf(dir, sizeof dir, "%s", cfg_path);
    char *slash = strrchr(dir, '/');
    const char *base = cfg_path;
    if (slash) { *slash = 0; base = cfg_path + (slash - dir) + 1; mkdirs(dir); }
    int ino = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
    if (ino >= 0 && inotify_add_watch(ino, slash ? dir : ".", IN_CLOSE_WRITE | IN_MOVED_TO | IN_DELETE | IN_CREATE) < 0) {
        set_error("cannot watch %s: settings are read at start only", dir);
        close(ino); ino = -1;
    }
    write_status();
    note("watching display %s, settings %s", disp, cfg_path);
    if (pipe2(sig_pipe, O_CLOEXEC | O_NONBLOCK) != 0) { sig_pipe[0] = sig_pipe[1] = -1; set_error("pipe: %s", strerror(errno)); }

    /* pf[1] = the self-pipe (fd -1 = none: poll skips it), pf[2] = the settings folder */
    struct pollfd pf[3] = {{ConnectionNumber(dpy), POLLIN, 0}, {sig_pipe[0], POLLIN, 0}, {ino, POLLIN, 0}};
    while (!quit_flag) {
        int dirty = 0;
        while (XPending(dpy)) {
            XEvent e;
            XNextEvent(dpy, &e);
            if (e.type == PropertyNotify) {
                if (e.xproperty.window == root && e.xproperty.atom == a_active) { read_active(); dirty = 1; }
                else if (e.xproperty.window == active_win && e.xproperty.atom == a_wmclass) { read_active(); dirty = 1; }
                continue;
            }
            if (xkb_event >= 0 && e.type == xkb_event) {
                XkbEvent *xe = (XkbEvent *)&e;
                if (xe->any.xkb_type == XkbStateNotify) {
                    int held = (xe->state.mods & (ShiftMask | ControlMask | Mod1Mask | Mod4Mask)) != 0;
                    if (held != mods_held) { mods_held = held; dirty = 1; }
                }
                continue;
            }
            XGenericEventCookie *ck = &e.xcookie;
            if (ck->type != GenericEvent || ck->extension != xi_opcode || !XGetEventData(dpy, ck)) continue;
            if (ck->evtype == XI_HierarchyChanged) {            /* a mouse came or went: the new one starts at 1 */
                XIHierarchyEvent *he = ck->data;
                int relevant = he->flags & (XISlaveAdded | XISlaveRemoved | XIDeviceEnabled | XIDeviceDisabled | XIMasterAdded | XIMasterRemoved);
                XFreeEventData(dpy, ck);
                if (relevant) {
                    int before = ndev;
                    /* counted by scan_devices() once a device carries the property: now, or at a later scan
                       (the driver sets its property a moment later, and that scan may come from another event) */
                    if (he->flags & (XISlaveAdded | XIDeviceEnabled)) replug_pending = 1;
                    scan_devices();
                    if (before != ndev) { check_pending(); select_events(); }
                    dirty = 1;
                }
                continue;
            }
            if (ck->evtype == XI_PropertyEvent) {
                XIPropertyEvent *pe = ck->data;
                int id = pe->deviceid, mine = pe->property == a_prop;
                XFreeEventData(dpy, ck);
                if (!mine) continue;
                int known = 0;
                for (int i = 0; i < ndev; i++) if (dev[i].id == id) {
                    float v; known = 1;
                    if (!read_factor(id, &v)) { scan_devices(); break; }
                    if (v != dev[i].value) { dev[i].value = v; n_external++; dirty = 1; }   /* somebody else set it */
                }
                if (!known) { scan_devices(); dirty = 1; }    /* the property appeared on a device */
                continue;
            }
            XIRawEvent *re = ck->data;
            int detail = re->detail, src = re->sourceid, evtype = ck->evtype;
            XFreeEventData(dpy, ck);
            if (evtype == XI_RawButtonPress) {
                if (status_watch || verbose) {
                    double per = 1.0 / (ndev && cur_lines > 0 ? cur_lines : 1);
                    if (detail == 4) { n_up++; notches_up += per; }
                    else if (detail == 5) { n_down++; notches_down += per; }
                }
                if (confirm_pending && !seen_button && !is_xtest(src)) seen_button = 1;
                if (!confirm_pending && !verbose && status_watch && !status_watch_open()) {
                    status_watch = 0;
                    select_events();
                }
            } else if (evtype == XI_RawKeyPress) {
                if (confirm_pending && !seen_key && !is_xtest(src)) seen_key = 1;
            } else continue;
            if (confirm_pending && seen_key && seen_button) {
                input_seen();
                confirm_pending = 0;
                select_events();                                 /* no more key/button confirm events needed */
            }
        }
        if (dirty) apply();
        if (usr1_flag) {
            usr1_flag = 0;
            check_pending();
            check_status_watch();
            select_events();
            write_status();
        }
        if (quit_flag) break;
        XFlush(dpy);
        test_pause("NFUA_SCROLL_TEST_WAIT_DELAY_MS", "before poll()");
        if (poll(pf, ino >= 0 ? 3 : 2, -1) < 0) continue;
        if (pf[1].revents & POLLIN) { char b[64]; while (read(sig_pipe[0], b, sizeof b) > 0) {} }
        if (ino >= 0 && (pf[2].revents & POLLIN)) {
            char buf[4096] __attribute__((aligned(8)));
            int mine = 0;
            ssize_t n;
            while ((n = read(ino, buf, sizeof buf)) > 0)
                for (char *q = buf; q < buf + n;) {
                    struct inotify_event *ie = (struct inotify_event *)q;
                    if (ie->len && !strcmp(ie->name, base)) mine = 1;
                    q += sizeof *ie + ie->len;
                }
            if (mine) { load_settings(); apply(); }
        }
        if (pf[0].revents & (POLLERR | POLLHUP)) _exit(3);
    }
    reset_all(dpy);                     /* stopped cleanly: the plain wheel stays behind */
    unlink(status_path);
    XCloseDisplay(dpy);
    return 0;
}

/* ---------------------------------------------------------------- supervisor */
static volatile pid_t child_pid;
static void sup_sig(int s)
{
    if (s == SIGUSR1) { if (child_pid > 0) kill(child_pid, SIGUSR1); return; }
    quit_flag = 1;
    if (child_pid > 0) kill(child_pid, SIGTERM);
}

static void plain_wheel_now(void)
{
    Display *d = XOpenDisplay(NULL);
    if (!d) return;
    XSetErrorHandler(xerr);
    reset_all(d);
    XCloseDisplay(d);
}

static void sup_status(const char *text)
{
    char tmp[1100];
    snprintf(tmp, sizeof tmp, "%s.tmp", status_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    fprintf(f, "{\"pid\": %d, \"worker_pid\": 0, \"factor\": 1, \"wheel\": \"plain (1 step per notch)\", \"worker_restarts\": %ld, \"last_error\": ", (int)getpid(), n_restarts);
    js_out(f, text);
    fprintf(f, ", \"last_error_at\": %ld}\n", (long)time(NULL));
    if (fclose(f) == 0) rename(tmp, status_path); else unlink(tmp);
}

int main(int argc, char **argv)
{
    int foreground = 0, reset = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-v")) verbose = 1;
        else if (!strcmp(argv[i], "-f")) foreground = 1;
        else if (!strcmp(argv[i], "--reset")) reset = 1;
        else { fprintf(stderr, "usage: nfua-scroll-watch [-v] [-f] | --reset   (settings and status: nfua-scroll --help)\n"); return 2; }
    }
    const char *disp = getenv("DISPLAY");
    if (!disp || !*disp) { fprintf(stderr, "nfua-scroll: need DISPLAY\n"); return 1; }
    paths();
    if (reset) {
        Display *d = XOpenDisplay(NULL);
        if (!d) { fprintf(stderr, "nfua-scroll: cannot open display %s\n", disp); return 1; }
        XSetErrorHandler(xerr);
        reset_all(d);
        XCloseDisplay(d);
        return 0;
    }
    char lock[1024];
    snprintf(lock, sizeof lock, "%s/nfua-scroll_%s.lock", runtime_dir(), disp_id);
    int lfd = open(lock, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    if (lfd < 0 || flock(lfd, LOCK_EX | LOCK_NB) != 0) { note("another copy runs on this display"); return 0; }
    char pidtext[32];
    int pl = snprintf(pidtext, sizeof pidtext, "%d\n", (int)getpid());
    if (ftruncate(lfd, 0) != 0 || pwrite(lfd, pidtext, (size_t)pl, 0) != pl) {}

    struct sigaction sa = {0};
    signal(SIGPIPE, SIG_IGN);
    sup_pid = getpid();
    if (foreground) {
        sa.sa_handler = on_sig;
        sigaction(SIGTERM, &sa, NULL); sigaction(SIGINT, &sa, NULL); sigaction(SIGHUP, &sa, NULL); sigaction(SIGUSR1, &sa, NULL);
        return worker();
    }
    sa.sa_handler = sup_sig;
    sigaction(SIGTERM, &sa, NULL); sigaction(SIGINT, &sa, NULL); sigaction(SIGHUP, &sa, NULL); sigaction(SIGUSR1, &sa, NULL);
    time_t deaths[5] = {0};
    long backoff = getenv("NFUA_SCROLL_BACKOFF_MS") ? atol(getenv("NFUA_SCROLL_BACKOFF_MS")) : 2000;
    /* worker exit 75 = the X display did not answer within its wait: not a death. Started again
     * NFUA_SCROLL_DISPLAY_PAUSE s later (2), at most NFUA_SCROLL_DISPLAY_TRIES times in a row (5), then
     * exit 0 with a line; TRIES 0 = exit 75 at once (an outside restarter decides) */
    int tries = xwait_env_count("NFUA_SCROLL_DISPLAY_TRIES", 5), waits = 0;
    double pause = xwait_env_seconds("NFUA_SCROLL_DISPLAY_PAUSE", 2.0);
    {
        char why[300];
        if (xwait_fatal(why, sizeof why)) {                     /* no try can help: not even one worker */
            fprintf(stderr, "nfua-scroll: no X display (%s); exit %d\n", why, XWAIT_EX_TEMPFAIL);
            unlink(status_path);
            return XWAIT_EX_TEMPFAIL;
        }
    }
    /* The signals stay blocked from just before fork() until child_pid is set: one that came in between
     * found child_pid 0, so it was not passed on, and the supervisor then waited for ever for a worker
     * that never got it. Blocked, it waits and is handled (and passed on) right after. The new worker
     * starts with them blocked too (pending ones are not inherited) and unblocks once its own handlers
     * are in place. */
    sigset_t relay, before;
    sigemptyset(&relay);
    sigaddset(&relay, SIGTERM); sigaddset(&relay, SIGINT); sigaddset(&relay, SIGHUP); sigaddset(&relay, SIGUSR1);
    for (;;) {
        sigprocmask(SIG_BLOCK, &relay, &before);
        if (quit_flag) { sigprocmask(SIG_SETMASK, &before, NULL); unlink(status_path); return 0; }
        pid_t pid = fork();
        if (pid < 0) { sigprocmask(SIG_SETMASK, &before, NULL); perror("nfua-scroll: fork"); return 1; }
        if (pid == 0) {
            prctl(PR_SET_PDEATHSIG, SIGTERM);                    /* supervisor gone: stop cleanly (factor 1) */
            if (getppid() == 1) _exit(0);
            struct sigaction ws = {0};
            ws.sa_handler = on_sig;
            sigaction(SIGTERM, &ws, NULL); sigaction(SIGINT, &ws, NULL); sigaction(SIGHUP, &ws, NULL); sigaction(SIGUSR1, &ws, NULL);
            sigprocmask(SIG_SETMASK, &before, NULL);
            _exit(worker());
        }
        test_pause("NFUA_SCROLL_TEST_FORK_DELAY_MS", "between fork() and noting the worker");
        child_pid = pid;
        sigprocmask(SIG_SETMASK, &before, NULL);                 /* a signal held back is handled now */
        int st;
        while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
        child_pid = 0;
        if (WIFEXITED(st) && WEXITSTATUS(st) == 0) return 0;         /* stopped on purpose */
        if (WIFEXITED(st) && WEXITSTATUS(st) == XWAIT_EX_TEMPFAIL && !quit_flag) {   /* no display yet */
            char msg[300];
            if (tries == 0) { unlink(status_path); return XWAIT_EX_TEMPFAIL; }
            if (waits >= tries) {
                snprintf(msg, sizeof msg, "display %s did not answer, %d tries in a row: gave up (exit 0, no restart)", disp, waits + 1);
                fprintf(stderr, "nfua-scroll: %s\n", msg);
                unlink(status_path);
                return 0;
            }
            waits++;
            snprintf(msg, sizeof msg, "display %s not there yet, try %d of %d in %g s", disp, waits + 1, tries + 1, pause);
            fprintf(stderr, "nfua-scroll: %s\n", msg);
            sup_status(msg);
            xwait_sleep(pause, &quit_flag);
            if (quit_flag) { unlink(status_path); return 0; }
            continue;
        }
        waits = 0;
        if (WIFEXITED(st) && WEXITSTATUS(st) == 3) return 1;         /* no X server: nothing to do */
        if (quit_flag) { plain_wheel_now(); unlink(status_path); return 0; }
        /* the worker died: plain wheel first, then a new worker, never in a tight loop */
        plain_wheel_now();
        n_restarts++;
        time_t now = time(NULL);
        memmove(deaths, deaths + 1, sizeof deaths - sizeof *deaths);
        deaths[4] = now;
        char why[200];
        if (WIFSIGNALED(st)) snprintf(why, sizeof why, "the worker was ended by signal %d", WTERMSIG(st));
        else snprintf(why, sizeof why, "the worker left with code %d", WEXITSTATUS(st));
        if (deaths[0] && now - deaths[0] < 600) {
            char msg[300];
            snprintf(msg, sizeof msg, "%s; 5 failures in 10 minutes: gave up, plain wheel (nfua-scroll --restart starts it again)", why);
            fprintf(stderr, "nfua-scroll: %s\n", msg);
            sup_status(msg);
            return 1;
        }
        char msg[300];
        snprintf(msg, sizeof msg, "%s; plain wheel, new worker in %.1f s", why, backoff / 1000.0);
        fprintf(stderr, "nfua-scroll: %s\n", msg);
        sup_status(msg);
        snprintf(last_error, sizeof last_error, "%s", msg);    /* the next worker inherits it for its status */
        last_error_at = now;
        struct timespec ts = {backoff / 1000, (backoff % 1000) * 1000000L};
        while (nanosleep(&ts, &ts) < 0 && errno == EINTR && !quit_flag) {}
        if (quit_flag) { unlink(status_path); return 0; }
    }
}
#endif
