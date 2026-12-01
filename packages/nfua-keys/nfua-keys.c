/* nfua-keys-watch - a lone tap of the Win key opens the Start menu (replaces xcape).
 *
 * xcape turned a lone Super tap into a fake Alt+F1 (XTest), which the Xfce shortcut then
 * turned into the menu. The fake key press was the unreliable part: a visible Alt press in
 * the focused program, a stuck Alt when xcape died in between, nothing while a grab was
 * active. This helper sends no key at all. It listens to XInput2 RAW key and button events
 * on the root window (they also arrive while a menu, a popup or a game holds a grab) and,
 * when Super_L / Super_R went down and up alone within the time limit, asks the Start menu
 * directly (its own command socket, one line "t" = toggle), or runs the configured command.
 *
 * It holds no grab of any kind and changes nothing in the X server: when it is not running
 * the Win combinations work as before and only the lone tap does nothing.
 * Idle cost is nothing: blocked in poll() on the X connection and an inotify fd (settings).
 * One copy per display (flock on $XDG_RUNTIME_DIR/nfua-keys_<display>.lock, pid inside).
 *
 * Ctrl+Alt+Del (raw events too, so it works while a game holds the keyboard): asks the
 * Ctrl+Alt+Del screen (nfua-cad) over its socket ("SHOW keys mono=<ms> wait=<ms>"); when no "OK" comes within
 * cad_ack_ms (300), it opens its own bare fallback menu (cadmenu.c, Xlib + Xft, no grab, no new
 * process) and, when nobody listened at all, starts `nfua-cad --restart` detached.
 * Not subject to enabled / exclude (an emergency key); its own setting cad_enabled.
 *
 *   build.sh: cc ... nfua-keys.c cadmenu.c -lX11 -lXi -lXft -lXrandr -lXRes
 *
 * Settings: ~/.config/nfua/keys/config.json (read again when the file changes):
 *   "enabled": true, "timeout_ms": 400, "exclude": ["cs2", "steam_app"], "action": []
 *   exclude = regular expressions (extended, no case) tried on the active window's class and
 *   instance name: no menu there. action = [] the Start menu; else a command line as a list.
 * Status: $XDG_RUNTIME_DIR/nfua-keys_<display>.status.json, rewritten after each tap.
 * Start without an answering X display (2026-11-26, xwait.h): NFUA_DISPLAY_WAIT (s, 8),
 * NFUA_KEYS_DISPLAY_TRIES (5), NFUA_KEYS_DISPLAY_PAUSE (s, 2); then exit 0 (TRIES 0: exit 75).
 * X gone while running: Xlib's own IO error handler ends it with exit 1 (no core).
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pwd.h>
#include <regex.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>
#include <sys/inotify.h>
#include <sys/stat.h>
#include <sys/wait.h>

/* ---------------------------------------------------------------- tap state machine
 * Free of X calls so tests/test-tap.c can drive it. */
enum { TAP_NONE = 0, TAP_FIRE, TAP_SPOILED, TAP_LONG };
static void find_exe(const char *name, char *out, size_t n);
static unsigned char is_super[256];   /* keycodes that carry Super_L / Super_R */
static unsigned char sdown[256];      /* Super keys we believe are held */
static unsigned char kdown[256];      /* other keys we saw go down and not yet up */
static unsigned char bdown[32];       /* pointer buttons, the same */
static int armed, spoiled;
static unsigned long t0;
static unsigned long limit_ms = 400;
/* Ctrl+Alt+Del: keycodes that carry Control_L/R, Alt_L/R or Meta_L/R, Delete / KP_Delete (and the
 * keypad key with KP_Decimal / KP_Separator on another level). deldown = Delete keys we saw go
 * down (a second press without a release = auto-repeat). */
static unsigned char is_ctrl[256], is_alt[256], is_del[256], deldown[256];

/* A raw key press: 1 = the Ctrl+Alt+Del chord fires now. Fires on a Delete press only, when a
 * Ctrl and an Alt key are held in OUR view (kdown, from raw events) OR the server's (`km`, may be
 * NULL), never on an auto-repeat (`repeat` = the event's repeat flag, or that Delete key is
 * already down). Any other key press ends a Delete auto-repeat, so it also clears deldown: a
 * missed Delete release costs at most nothing. */
static int cad_press(int code, const char *km, int repeat)
{
    if (code <= 0 || code >= 256) return 0;
    if (!is_del[code]) { memset(deldown, 0, sizeof deldown); return 0; }
    int again = deldown[code] || repeat;
    deldown[code] = 1;
    if (again) return 0;
    int ctrl = 0, alt = 0;
    for (int k = 8; k < 256; k++) {
        int held = kdown[k] || (km && ((km[k >> 3] >> (k & 7)) & 1));
        if (!held) continue;
        if (is_ctrl[k]) ctrl = 1;
        if (is_alt[k]) alt = 1;
    }
    return ctrl && alt;
}

static void cad_release(int code)
{
    if (code > 0 && code < 256) deldown[code] = 0;
}

static int supers_down(void)
{
    int n = 0;
    for (int k = 0; k < 256; k++) n += sdown[k];
    return n;
}

/* other_held: another key or a pointer button is down at this moment (asked from the server
 * only when a Super key goes down). */
static void tap_press(int code, unsigned long time, int other_held)
{
    if (code <= 0 || code >= 256) return;
    if (!is_super[code]) {                 /* Win+key: a combination, never a tap */
        kdown[code] = 1;
        if (supers_down()) spoiled = 1;
        return;
    }
    if (sdown[code]) return;               /* auto-repeat of a held Win key */
    sdown[code] = 1;
    if (supers_down() == 1) { armed = 1; spoiled = other_held ? 1 : 0; t0 = time; }
    else spoiled = 1;                      /* both Win keys */
}

static void tap_button(int button, int press)
{
    if (button > 0 && button < 32) bdown[button] = press ? 1 : 0;
    if (press && supers_down()) spoiled = 1;
}

static int tap_release(int code, unsigned long time)
{
    if (code <= 0 || code >= 256) return TAP_NONE;
    if (!is_super[code]) { kdown[code] = 0; return TAP_NONE; }
    if (!sdown[code]) return TAP_NONE;
    sdown[code] = 0;
    if (supers_down() || !armed) return TAP_NONE;
    armed = 0;
    if (spoiled) return TAP_SPOILED;
    if (((time - t0) & 0xffffffffUL) > limit_ms) return TAP_LONG;
    return TAP_FIRE;
}

/* A Win key goes down: is anything else held? `km` is the server's key map and `mask` its
 * pointer button mask, asked just now. The answer of the server can be AHEAD of the event we
 * are handling (events still queued), so both views count:
 *   down in the server's view                          -> held;
 *   down in our view only (its release is still queued, or we missed a release long ago)
 *                                                      -> held for this tap, and forgotten,
 *     so a missed release costs one tap and never blocks the key for good.
 * It errs towards "held": a lone tap is never invented. */
static int tap_other_held(int code, const char *km, unsigned mask)
{
    int other = 0;
    for (int k = 8; k < 256; k++) {
        if (k == code) continue;
        int dn = (km[k >> 3] >> (k & 7)) & 1;
        unsigned char *ours = is_super[k] ? &sdown[k] : &kdown[k];
        if (dn) other = 1;
        else if (*ours) { other = 1; *ours = 0; }
    }
    if (!supers_down()) armed = 0;
    for (int b = 1; b <= 5; b++) {
        int dn = (mask >> (7 + b)) & 1;        /* Button1Mask = 1 << 8 */
        if (dn) other = 1;
        else if (bdown[b]) { other = 1; bdown[b] = 0; }
    }
    return other;
}

static void tap_reset(void)
{
    memset(sdown, 0, sizeof sdown);
    memset(kdown, 0, sizeof kdown);
    memset(bdown, 0, sizeof bdown);
    memset(deldown, 0, sizeof deldown);
    armed = 0; spoiled = 0;
}

/* ---------------------------------------------------------------- tiny JSON reader
 * Enough for a flat settings object: numbers, true / false, strings, lists of strings.
 * Anything else is skipped. Returns 0 when the text is not one JSON object. */
#define MAXLIST 32
struct settings {
    int enabled;
    long timeout_ms;
    int nexclude; char *exclude[MAXLIST];
    int naction;  char *action[MAXLIST];
    int cad_enabled;
    long cad_ack_ms;
};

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

static void settings_free(struct settings *s)
{
    for (int i = 0; i < s->nexclude; i++) free(s->exclude[i]);
    for (int i = 0; i < s->naction; i++) free(s->action[i]);
    s->nexclude = s->naction = 0;
}

static void settings_defaults(struct settings *s)
{
    memset(s, 0, sizeof *s);
    s->enabled = 1; s->timeout_ms = 400;
    s->cad_enabled = 1; s->cad_ack_ms = 300;
    s->exclude[0] = strdup("cs2"); s->exclude[1] = strdup("steam_app"); s->nexclude = 2;
}

/* text -> settings over the defaults. 1 = fine, 0 = not a JSON object (s is left as defaults). */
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
        if (!strcmp(key, "enabled") && (!strncmp(p, "true", 4) || !strncmp(p, "false", 5))) {
            d.enabled = *p == 't'; p = js_skip(p, 0);
        } else if (!strcmp(key, "timeout_ms") && (isdigit((unsigned char)*p))) {
            long v = strtol(p, NULL, 10);
            if (v >= 50 && v <= 5000) d.timeout_ms = v;
            p = js_skip(p, 0);
        } else if (!strcmp(key, "cad_enabled") && (!strncmp(p, "true", 4) || !strncmp(p, "false", 5))) {
            d.cad_enabled = *p == 't'; p = js_skip(p, 0);
        } else if (!strcmp(key, "cad_ack_ms") && (isdigit((unsigned char)*p))) {
            long v = strtol(p, NULL, 10);
            if (v >= 100 && v <= 2000) d.cad_ack_ms = v;
            p = js_skip(p, 0);
        } else if ((!strcmp(key, "exclude") || !strcmp(key, "action")) && *p == '[') {
            char *items[MAXLIST]; int n = 0;
            p = js_list(p, items, &n, 0);
            if (p && n >= 0) {
                int ex = key[0] == 'e';
                char **dst = ex ? d.exclude : d.action; int *cnt = ex ? &d.nexclude : &d.naction;
                for (int i = 0; i < *cnt; i++) free(dst[i]);
                for (int i = 0; i < n; i++) dst[i] = items[i];
                *cnt = n;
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

/* ---------------------------------------------------------------- protected processes (Force-kill row)
 * Here, before the resident part, so the logic tests reach them too. */
static const char *home_dir(void)
{
    const char *h = getenv("HOME");
    if (h && *h) return h;
    struct passwd *pw = getpwuid(getuid());
    return pw ? pw->pw_dir : "/";
}

static char prot_source[1100];         /* the protected list in use at the last check, or "built-in" */

/* Names never offered for Force-kill: the shell-wide list nfua_common/data/protected.txt
 * (the library's; also read by Task Manager and the Ctrl+Alt+Del screen). Its format: the first word of a line,
 * up to '#' or white space; names compare on their first 15 bytes (the kernel cuts comm there).
 * When that file cannot be read, a small built-in copy of the session-critical names is used. */
static const char *PROTECTED_BUILTIN[] = {
    "Xorg", "X", "lightdm", "xfce4-session", "xfwm4", "dbus-daemon", "systemd", "systemd-logind", "init",
    "nfua-lockscreen", "xsecurelock", "nfua-power", "nfua-keys", "nfua-keys-watch", "nfua-cad", NULL
};

static int same_name(const char *a, const char *b) { return strncmp(a, b, 15) == 0; }

/* 1 = listed, 0 = not, -1 = the file cannot be read */
static int name_in_file(const char *path, const char *name)
{
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    char line[512]; int hit = 0;
    while (!hit && fgets(line, sizeof line, f)) {
        char *p = line;
        while (*p == ' ' || *p == '\t') p++;
        size_t n = strcspn(p, " \t\r\n#");
        if (!n) continue;                  /* empty line or comment */
        p[n] = 0;
        if (same_name(p, name)) hit = 1;
    }
    fclose(f);
    return hit;
}

static int protected_name(const char *name)
{
    if (!name || !*name) return 0;
    char paths[5][1100]; int np = 0;
    const char *o = getenv("NFUA_KEYS_PROTECTED");          /* a stand-in list: tests only, */
    const char *t = getenv("NFUA_KEYS_TEST");               /* honoured with NFUA_KEYS_TEST=1 */
    if (o && *o && t && !strcmp(t, "1")) snprintf(paths[np++], sizeof paths[0], "%s", o);
    else {
        const char *lib = getenv("NFUA_COMMON");
        if (lib && *lib) snprintf(paths[np++], sizeof paths[0], "%s/nfua_common/data/protected.txt", lib);
#ifdef NFUA_KEYS_PROTECTED_FILE
        /* the package build (install.py --system): the installed library's list */
        snprintf(paths[np++], sizeof paths[0], "%s", NFUA_KEYS_PROTECTED_FILE);
#endif
        char exe[1024];
        ssize_t el = readlink("/proc/self/exe", exe, sizeof exe - 1);
        if (el > 0) {
            exe[el] = 0;
            for (int up = 0; up < 2; up++) {
                char *sl = strrchr(exe, '/');
                if (sl) *sl = 0;
            }
            if (exe[0]) snprintf(paths[np++], sizeof paths[0], "%s/nfua-common/nfua_common/data/protected.txt", exe);
        }
        snprintf(paths[np++], sizeof paths[0], "/usr/lib/python3/dist-packages/nfua_common/data/protected.txt");
    }
    for (int i = 0; i < np; i++) {
        int r = name_in_file(paths[i], name);
        if (r >= 0) { memcpy(prot_source, paths[i], sizeof prot_source); return r; }
    }
    snprintf(prot_source, sizeof prot_source, "built-in");
    for (int i = 0; PROTECTED_BUILTIN[i]; i++) if (same_name(PROTECTED_BUILTIN[i], name)) return 1;
    return 0;
}

/* The script an interpreter runs, from its command line (cl: len bytes of nul-separated words,
 * cl[len] == 0): the first word after argv[0] that is neither an option of that interpreter nor an
 * option's value. NULL when argv[0] is not python*, perl*, sh or bash, or when it runs no file
 * (code from -c / -e, a module from -m, the standard input). Options are read as the interpreter's
 * own parser does: clusters (-Bu), values glued on (-Wignore) or in the next word (-W ignore),
 * "--" ends the options. Without this, "python3 -I .../nfua-cad/run.py" was checked as "-I". */
static const char *interp_script(const char *cl, size_t len)
{
    const char *end = cl + len, *a0 = cl;
    const char *b0 = strrchr(a0, '/'); b0 = b0 ? b0 + 1 : a0;
    char kind = !strncmp(b0, "python", 6) ? 'p' : !strncmp(b0, "perl", 4) ? 'l' :
                (!strcmp(b0, "sh") || !strcmp(b0, "bash")) ? 's' : 0;
    if (!kind) return NULL;
    const char *t = a0 + strlen(a0) + 1;
    while (t < end) {
        const char *next = t + strlen(t) + 1;
        if (!strcmp(t, "--")) return next < end && *next ? next : NULL;
        if (!strcmp(t, "-")) return NULL;                              /* the script comes on stdin */
        if (t[0] == '-' && t[1] == '-') {                              /* a long option */
            static const char *with_value[] = { "--check-hash-based-pycs", "--rcfile", "--init-file", NULL };
            int skip = 0;
            if (!strchr(t, '='))
                for (int i = 0; with_value[i]; i++) if (!strcmp(t, with_value[i])) skip = 1;
            t = next;
            if (skip && t < end) t += strlen(t) + 1;
            continue;
        }
        if (t[0] != '-' && !(kind == 's' && t[0] == '+')) return *t ? t : NULL;
        int skip = 0;
        for (const char *c = t + 1; *c; c++) {
            if (kind == 'p') {
                if (*c == 'c' || *c == 'm') return NULL;              /* code or a module, no file */
                if (*c == 'W' || *c == 'X') { skip = !c[1]; break; }  /* value glued on or the next word */
            } else if (kind == 'l') {
                if (*c == 'e' || *c == 'E') return NULL;
                if (*c == 'I') { skip = !c[1]; break; }
                if (strchr("0CDFilMmdx", *c)) break;                  /* the rest of the word is its value */
            } else {
                if (*c == 'c' || *c == 's') return NULL;
                if (*c == 'o' || *c == 'O') { skip = !c[1]; break; }
            }
        }
        t = next;
        if (skip && t < end) t += strlen(t) + 1;
    }
    return NULL;
}

/* /proc, or a stand-in folder in the logic tests (tests/test-tap.c); never changed by the helper */
static const char *proc_root = "/proc";

/* Is the process protected? comm, and for scripts run by an interpreter (python3 [options] .../nfua-cad/run.py)
 * the script's project folder name and file name. */
static int protected_pid(int pid, char *why, size_t n)
{
    char p[1200], comm[64] = "";
    if (pid <= 1) { snprintf(why, n, "protected: pid %d", pid); return 1; }
    if (pid == (int)getpid()) { snprintf(why, n, "protected: the Start key helper itself"); return 1; }
    snprintf(p, sizeof p, "%s/%d", proc_root, pid);
    struct stat st;
    if (stat(p, &st) != 0) { snprintf(why, n, "the process is gone"); return 1; }
    if (st.st_uid != getuid()) { snprintf(why, n, "another user's process"); return 1; }
    snprintf(p, sizeof p, "%s/%d/comm", proc_root, pid);
    FILE *f = fopen(p, "r");
    if (f) { if (fgets(comm, sizeof comm, f)) comm[strcspn(comm, "\n")] = 0; fclose(f); }
    if (protected_name(comm)) { snprintf(why, n, "protected: %s", comm); return 1; }
    snprintf(p, sizeof p, "%s/%d/cmdline", proc_root, pid);
    f = fopen(p, "r");
    if (f) {
        char cl[4096]; size_t len = fread(cl, 1, sizeof cl - 1, f); fclose(f); cl[len] = 0;
        const char *script = interp_script(cl, len);
        if (script) {
            char d[1024]; snprintf(d, sizeof d, "%s", script);
            char *slash = strrchr(d, '/');
            char file[1024]; snprintf(file, sizeof file, "%s", slash ? slash + 1 : d);
            char *dot = strrchr(file, '.'); if (dot && !strcmp(dot, ".py")) *dot = 0;
            if (protected_name(file)) { snprintf(why, n, "protected: %.100s", file); return 1; }
            if (slash) {
                *slash = 0;
                char *up = strrchr(d, '/');
                if (protected_name(up ? up + 1 : d)) { snprintf(why, n, "protected: %.100s", up ? up + 1 : d); return 1; }
            }
        }
    }
    return 0;
}

/* ---- the shell's "ui" font role for the fallback menu (no family is named in the code)
 * The choice as nfua_common.fonts.choices() makes it: font-roles.json in the shell folder
 * ($NFUA_SHELL_FONT_ROLES_FILE, else $XDG_CONFIG_HOME/nfua/shell/font-roles.json; "ui": "Family" or
 * {"family": "Family", ...}), else the desktop's own font (xsettings Gtk/FontName in its xfconf file,
 * size and style words cut off). "" = no choice. The menu then asks fontconfig for that family, then the
 * free defaults (fonts.FREE["ui"]) and sans-serif, so an uninstalled choice ends on a free font. */
static char *slurp(const char *path, size_t max)
{
    FILE *f = fopen(path, "r");
    if (!f) return NULL;
    char *t = malloc(max + 1);
    size_t n = t ? fread(t, 1, max, f) : 0;
    fclose(f);
    if (t) t[n] = 0;
    return t;
}

static int roles_ui(const char *text, char *out, size_t n)       /* 1 = a "ui" family found */
{
    const char *p = js_ws(text);
    if (*p != '{') return 0;
    p = js_ws(p + 1);
    while (*p == '"') {
        char *key = NULL;
        if (!(p = js_string(p, &key))) return 0;
        p = js_ws(p);
        if (*p != ':') { free(key); return 0; }
        p = js_ws(p + 1);
        int ui = !strcmp(key, "ui");
        free(key);
        if (ui && *p == '"') {
            char *v = NULL;
            if (js_string(p, &v) && v) { snprintf(out, n, "%s", v); free(v); }
            return out[0] != 0;
        }
        if (ui && *p == '{') {                   /* {"family": "Family", "size": N} */
            const char *q = js_ws(p + 1);
            while (*q == '"') {
                char *k = NULL;
                if (!(q = js_string(q, &k))) return 0;
                q = js_ws(q);
                if (*q != ':') { free(k); return 0; }
                q = js_ws(q + 1);
                if (!strcmp(k, "family") && *q == '"') {
                    char *v = NULL;
                    free(k);
                    if (js_string(q, &v) && v) { snprintf(out, n, "%s", v); free(v); }
                    return out[0] != 0;
                }
                free(k);
                if (!(q = js_skip(q, 1))) return 0;
                q = js_ws(q);
                if (*q == ',') q = js_ws(q + 1);
            }
            return 0;
        }
        if (!(p = js_skip(p, 0))) return 0;
        p = js_ws(p);
        if (*p == ',') p = js_ws(p + 1);
    }
    return 0;
}

static const char *STYLE_WORDS[] = {     /* as nfua_common.fonts.STYLE_WORDS, compared without '-' and case */
    "thin", "ultralight", "extralight", "light", "semilight", "demilight", "book", "regular", "normal", "medium",
    "semibold", "demibold", "bold", "ultrabold", "extrabold", "heavy", "black", "ultraheavy", "ultrablack",
    "extrablack", "roman", "oblique", "italic", "smallcaps", "allsmallcaps", "petitecaps", "allpetitecaps",
    "unicase", "titlecaps", "ultracondensed", "extracondensed", "condensed", "semicondensed", "semiexpanded",
    "expanded", "extraexpanded", "ultraexpanded", "notrotated", "south", "upsidedown", "north", "rotatedleft",
    "east", "rotatedright", "west", NULL
};

static int style_word(const char *w, size_t len)
{
    char b[40]; size_t k = 0;
    for (size_t i = 0; i < len && k < sizeof b - 1; i++) if (w[i] != '-') b[k++] = (char)tolower((unsigned char)w[i]);
    b[k] = 0;
    for (int i = 0; STYLE_WORDS[i]; i++) if (!strcmp(b, STYLE_WORDS[i])) return 1;
    return 0;
}

/* "Family [STYLE...] [SIZE]" -> "Family" (nfua_common.fonts.parse_font_name) */
static void font_family_of(const char *desc, char *out, size_t n)
{
    char t[256]; snprintf(t, sizeof t, "%s", desc);
    char *e = t + strlen(t);
    while (e > t && isspace((unsigned char)e[-1])) *--e = 0;
    char *s = t; while (isspace((unsigned char)*s)) s++;
    char *sp = strrchr(s, ' ');                                   /* a trailing size: digits[.digits][px] */
    if (sp && sp > s) {
        char *q = sp + 1; int digits = 0, ok = 1, dot = 0;
        while (*q) {
            if (isdigit((unsigned char)*q)) digits++;
            else if (*q == '.' && !dot && digits) dot = 1;
            else if (!strcmp(q, "px") && digits) break;
            else { ok = 0; break; }
            q++;
        }
        if (ok && digits) { *sp = 0; while (sp > s && isspace((unsigned char)sp[-1])) *--sp = 0; }
    }
    char *comma = strchr(s, ',');
    if (comma) {
        *comma = 0;
        e = s + strlen(s); while (e > s && isspace((unsigned char)e[-1])) *--e = 0;
        snprintf(out, n, "%s", s);
        return;
    }
    for (;;) {                                                     /* style words at the end */
        char *last = strrchr(s, ' ');
        if (!last) break;
        if (!style_word(last + 1, strlen(last + 1))) break;
        *last = 0;
        while (last > s && isspace((unsigned char)last[-1])) *--last = 0;
    }
    snprintf(out, n, "%s", s);
}

static void xml_unescape(char *s)
{
    static const struct { const char *e; char c; } E[] = { {"&amp;", '&'}, {"&lt;", '<'}, {"&gt;", '>'}, {"&quot;", '"'}, {"&apos;", '\''} };
    char *w = s;
    for (const char *r = s; *r;) {
        int hit = 0;
        if (*r == '&') for (unsigned i = 0; i < sizeof E / sizeof *E; i++) {
            size_t l = strlen(E[i].e);
            if (!strncmp(r, E[i].e, l)) { *w++ = E[i].c; r += l; hit = 1; break; }
        }
        if (!hit) *w++ = *r++;
    }
    *w = 0;
}

/* the value of Gtk/FontName in the xsettings channel file, "" when missing / typed empty */
static void desktop_ui_font(const char *xml, char *out, size_t n)
{
    out[0] = 0;
    const char *g = strstr(xml, "<property name=\"Gtk\"");
    if (!g) return;
    const char *end = strstr(g, "</property>");       /* the first nested close: Gtk's children come before */
    const char *f = strstr(g, "<property name=\"FontName\"");
    if (!f || (end && f > end)) return;
    const char *close = strchr(f, '>');
    const char *v = strstr(f, " value=\"");
    if (!close || !v || v > close) return;
    if (strstr(f, "type=\"empty\"") && strstr(f, "type=\"empty\"") < close) return;
    v += 8;
    const char *q = strchr(v, '"');
    if (!q || q > close) return;
    char raw[256]; snprintf(raw, sizeof raw, "%.*s", (int)(q - v < 255 ? q - v : 255), v);
    xml_unescape(raw);
    font_family_of(raw, out, n);
}

/* the chosen family of the ui role into out ("" = none); src = "file", "desktop" or "" */
static void ui_font_choice(char *out, size_t n, const char **src)
{
    char path[1100];
    const char *o = getenv("NFUA_SHELL_FONT_ROLES_FILE"), *xc = getenv("XDG_CONFIG_HOME");
    char base[1024];
    if (xc && *xc) snprintf(base, sizeof base, "%s", xc); else snprintf(base, sizeof base, "%s/.config", home_dir());
    out[0] = 0; *src = "";
    if (o && *o) snprintf(path, sizeof path, "%s", o);
    else snprintf(path, sizeof path, "%s/nfua/shell/font-roles.json", base);
    char *t = slurp(path, 65536);
    if (t) { int ok = roles_ui(t, out, n); free(t); if (ok) { *src = "file"; return; } out[0] = 0; }
    snprintf(path, sizeof path, "%s/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml", base);
    t = slurp(path, 1 << 20);
    if (t) { desktop_ui_font(t, out, n); free(t); if (out[0]) *src = "desktop"; }
}

static long mono_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void logind_session_path(char *out, size_t n)
{
    const char *sid = getenv("XDG_SESSION_ID");
    if (!sid || !*sid) {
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

static int lockscreen_marker_dir_up(const char *dir, uid_t uid)
{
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
        snprintf(p, sizeof p, "%s/%ld", proc_root, pid);
        if (stat(p, &pst) != 0 || pst.st_uid != uid) continue;
        snprintf(p, sizeof p, "%s/%ld/stat", proc_root, pid);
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

static int lockscreen_marker_up(void)
{
    uid_t uid = getuid();
    char dir[1100];
    const char *xdg = getenv("XDG_RUNTIME_DIR");
    if (xdg && *xdg) {
        snprintf(dir, sizeof dir, "%s/nfua/lockscreen", xdg);
        if (lockscreen_marker_dir_up(dir, uid)) return 1;
    }
    snprintf(dir, sizeof dir, "/tmp/nfua-lockscreen-%d", (int)uid);
    return lockscreen_marker_dir_up(dir, uid);
}

static int run_locked_query(char *const argv[], long deadline, int *timed_out)
{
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

/* 1 = session is locked, 0 = unlocked or unknown (fail open when no lock-screen marker exists).
 * Checks $NFUA_KEYS_LOCKED first ONLY when $NFUA_KEYS_TEST=1 ("1"/"true" -> 1,
 * "0"/"false" -> 0), then nfua-lockscreen live marker files, else queries
 * logind LockedHint via busctl (with gdbus fallback) within a bounded 120 ms
 * timeout and clean waitpid. Used by one-shot CLI helpers (--toggle-top / --check-locked);
 * the resident daemon uses resident_locked() backed by inotify (zero busctl forks). */
static int session_locked(void)
{
    const char *test_mode = getenv("NFUA_KEYS_TEST");
    const char *over = (test_mode && !strcmp(test_mode, "1")) ? getenv("NFUA_KEYS_LOCKED") : NULL;
    if (over && *over) {
        if (!strcmp(over, "1") || !strcasecmp(over, "true")) return 1;
        if (!strcmp(over, "0") || !strcasecmp(over, "false")) return 0;
    }
    if (lockscreen_marker_up()) return 1;
    char obj[256];
    logind_session_path(obj, sizeof obj);
    long deadline = mono_ms() + 120;
    int timed_out = 0;
    char *busctl_argv[] = { "busctl", "get-property", "org.freedesktop.login1", obj,
                            "org.freedesktop.login1.Session", "LockedHint", NULL };
    int rc = run_locked_query(busctl_argv, deadline, &timed_out);
    if (rc >= 0) return rc;
    if (!timed_out && mono_ms() < deadline) {
        char *gdbus_argv[] = { "gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                               "--object-path", obj, "--method", "org.freedesktop.DBus.Properties.Get",
                               "org.freedesktop.login1.Session", "LockedHint", NULL };
        rc = run_locked_query(gdbus_argv, deadline, &timed_out);
        if (rc >= 0) return rc;
    }
    return 0;
}

/* ---------------------------------------------------------------- inotify lock-marker watcher
 * Watches the lock screen's marker directories via inotify so the resident hot path
 * (Ctrl+Alt+Del, fallback menu loop, Win tap) never forks busctl. */
struct lock_watch {
    int ino;
    int owns_ino;
    int wd_xdg;
    int wd_nfua;
    int wd_lock_xdg;
    int wd_tmp;
    int wd_lock_tmp;
    char xdg_dir[1024];
    char nfua_dir[1050];
    char lock_xdg_dir[1080];
    char lock_tmp_dir[128];
    char lock_tmp_name[64];
    int cached_locked;
};

static void lock_watch_sync(struct lock_watch *lw)
{
    if (!lw) return;
    if (lw->ino >= 0) {
        if (lw->xdg_dir[0]) {
            if (lw->wd_xdg < 0)
                lw->wd_xdg = inotify_add_watch(lw->ino, lw->xdg_dir, IN_CREATE | IN_MOVED_TO | IN_DELETE_SELF);
            if (lw->wd_nfua < 0)
                lw->wd_nfua = inotify_add_watch(lw->ino, lw->nfua_dir, IN_CREATE | IN_MOVED_TO | IN_DELETE_SELF);
            if (lw->wd_lock_xdg < 0)
                lw->wd_lock_xdg = inotify_add_watch(
                    lw->ino, lw->lock_xdg_dir,
                    IN_CREATE | IN_MOVED_TO | IN_DELETE | IN_MOVED_FROM | IN_CLOSE_WRITE | IN_ATTRIB | IN_DELETE_SELF);
        } else if (lw->wd_tmp < 0) {
            lw->wd_tmp = inotify_add_watch(lw->ino, "/tmp", IN_CREATE | IN_MOVED_TO);
        }
        if (lw->wd_lock_tmp < 0)
            lw->wd_lock_tmp = inotify_add_watch(
                lw->ino, lw->lock_tmp_dir,
                IN_CREATE | IN_MOVED_TO | IN_DELETE | IN_MOVED_FROM | IN_CLOSE_WRITE | IN_ATTRIB | IN_DELETE_SELF);
    }
    lw->cached_locked = lockscreen_marker_up();
}

static void lock_watch_init(struct lock_watch *lw, int shared_ino)
{
    if (!lw) return;
    memset(lw, 0, sizeof *lw);
    lw->wd_xdg = lw->wd_nfua = lw->wd_lock_xdg = lw->wd_tmp = lw->wd_lock_tmp = -1;
    if (shared_ino >= 0) {
        lw->ino = shared_ino;
        lw->owns_ino = 0;
    } else {
        lw->ino = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
        lw->owns_ino = (lw->ino >= 0);
    }
    const char *xdg = getenv("XDG_RUNTIME_DIR");
    if (xdg && *xdg) {
        snprintf(lw->xdg_dir, sizeof lw->xdg_dir, "%s", xdg);
        snprintf(lw->nfua_dir, sizeof lw->nfua_dir, "%s/nfua", xdg);
        snprintf(lw->lock_xdg_dir, sizeof lw->lock_xdg_dir, "%s/nfua/lockscreen", xdg);
    }
    uid_t uid = getuid();
    snprintf(lw->lock_tmp_name, sizeof lw->lock_tmp_name, "nfua-lockscreen-%d", (int)uid);
    snprintf(lw->lock_tmp_dir, sizeof lw->lock_tmp_dir, "/tmp/%s", lw->lock_tmp_name);
    lock_watch_sync(lw);
}

static void lock_watch_close(struct lock_watch *lw)
{
    if (!lw) return;
    if (lw->owns_ino && lw->ino >= 0) close(lw->ino);
    lw->ino = -1;
    lw->owns_ino = 0;
    lw->wd_xdg = lw->wd_nfua = lw->wd_lock_xdg = lw->wd_tmp = lw->wd_lock_tmp = -1;
}

/* Returns 0 = unrelated wd, 1 = matched no-op, 2 = matched and should re-sync lock state/watches. */
static int lock_watch_event(struct lock_watch *lw, const struct inotify_event *ie)
{
    if (!lw || !ie) return 0;
    int matched = 0, dirty = 0;
    if (ie->wd == lw->wd_lock_xdg) {
        matched = 1;
        dirty = 1;
        if (ie->mask & (IN_DELETE_SELF | IN_IGNORED)) lw->wd_lock_xdg = -1;
    } else if (ie->wd == lw->wd_lock_tmp) {
        matched = 1;
        dirty = 1;
        if (ie->mask & (IN_DELETE_SELF | IN_IGNORED)) lw->wd_lock_tmp = -1;
    } else if (ie->wd == lw->wd_nfua) {
        matched = 1;
        if (ie->mask & (IN_DELETE_SELF | IN_IGNORED)) {
            lw->wd_nfua = -1;
            lw->wd_lock_xdg = -1;
            dirty = 1;
        } else if (ie->len && !strcmp(ie->name, "lockscreen")) {
            dirty = 1;
        }
    } else if (ie->wd == lw->wd_xdg) {
        matched = 1;
        if (ie->mask & (IN_DELETE_SELF | IN_IGNORED)) {
            lw->wd_xdg = -1;
            lw->wd_nfua = -1;
            lw->wd_lock_xdg = -1;
            dirty = 1;
        } else if (ie->len && !strcmp(ie->name, "nfua")) {
            dirty = 1;
        }
    } else if (ie->wd == lw->wd_tmp) {
        matched = 1;
        if (ie->mask & IN_IGNORED) lw->wd_tmp = -1;
        if (ie->len && !strcmp(ie->name, lw->lock_tmp_name)) dirty = 1;
    }
    if (!matched) return 0;
    return dirty ? 2 : 1;
}

static void lock_watch_drain(struct lock_watch *lw, int cfg_wd, const char *cfg_base, int *cfg_dirty)
{
    if (!lw || lw->ino < 0) return;
    char buf[4096] __attribute__((aligned(8)));
    int lock_dirty = 0;
    ssize_t n;
    while ((n = read(lw->ino, buf, sizeof buf)) > 0) {
        for (char *q = buf; q < buf + n;) {
            struct inotify_event *ie = (struct inotify_event *)q;
            if (cfg_wd >= 0 && cfg_base && ie->wd == cfg_wd && ie->len && !strcmp(ie->name, cfg_base)) {
                if (cfg_dirty) *cfg_dirty = 1;
            } else if (lock_watch_event(lw, ie) == 2) {
                lock_dirty = 1;
            }
            q += sizeof *ie + ie->len;
        }
    }
    if (lock_dirty) lock_watch_sync(lw);
}

static int lock_watch_is_locked(struct lock_watch *lw, int cfg_wd, const char *cfg_base, int *cfg_dirty)
{
    const char *test_mode = getenv("NFUA_KEYS_TEST");
    const char *over = (test_mode && !strcmp(test_mode, "1")) ? getenv("NFUA_KEYS_LOCKED") : NULL;
    if (over && *over) {
        if (!strcmp(over, "1") || !strcasecmp(over, "true")) return 1;
        if (!strcmp(over, "0") || !strcasecmp(over, "false")) return 0;
    }
    if (!lw || lw->ino < 0) return lockscreen_marker_up();
    lock_watch_drain(lw, cfg_wd, cfg_base, cfg_dirty);
    if (lw->cached_locked) {
        lw->cached_locked = lockscreen_marker_up();
        return lw->cached_locked;
    }
    if (lw->wd_lock_tmp < 0 && lw->lock_tmp_dir[0] && access(lw->lock_tmp_dir, F_OK) == 0) {
        lock_watch_sync(lw);
        return lw->cached_locked;
    }
    return 0;
}

#ifndef TEST
/* ---------------------------------------------------------------- the resident program */
#include <math.h>
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/XKBlib.h>
#include <X11/keysym.h>
#include <X11/extensions/XInput2.h>
#include <X11/extensions/XRes.h>
#include <X11/extensions/Xrandr.h>
#include <X11/Xft/Xft.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/un.h>
#include "cadmenu.h"
#include "xwait.h"

static struct settings cfg;
static regex_t exre[MAXLIST];
static int nexre;
static char cfg_path[1024], status_path[1024], disp_id[32] = "none";
static long n_seen, n_fired, n_spoiled, n_long, n_excluded, n_failed, n_off;
/* Ctrl+Alt+Del */
static long n_cad_shown, n_cad_fallback, n_cad_off, n_cad_ignored, n_cad_restart, n_cad_menu, n_cad_resend;
static long cad_last_ms = -1, cad_last_wait_ms = -1, cad_menu_ms = -1;
static char cad_last_reply[200], cad_last_row[64];
static long cad_resend_at;                 /* monotonic ms; 0 = none */
static unsigned long cad_last_time;
static Window last_active;                 /* the last _NET_ACTIVE_WINDOW seen (PropertyNotify) */
static struct cadmenu_info cad_info;
static Window cad_info_win;
static char last_error[400];
static time_t last_error_at, started_at;
static int verbose, cfg_ok = 1;
static volatile sig_atomic_t quit_flag;
static struct lock_watch g_lockwatch;
static int g_cfg_wd = -1, g_cfg_dirty;
static const char *g_cfg_base;

static int resident_locked(void)
{
    return lock_watch_is_locked(&g_lockwatch, g_cfg_wd, g_cfg_base, &g_cfg_dirty);
}

static void note(const char *fmt, ...)
{
    if (!verbose) return;
    va_list ap; va_start(ap, fmt);
    fputs("nfua-keys: ", stderr); vfprintf(stderr, fmt, ap); fputc('\n', stderr);
    va_end(ap);
}

static void set_error(const char *fmt, ...)
{
    va_list ap; va_start(ap, fmt);
    vsnprintf(last_error, sizeof last_error, fmt, ap);
    va_end(ap);
    last_error_at = time(NULL);
    fprintf(stderr, "nfua-keys: %s\n", last_error);
}

static const char *runtime_dir(void)
{
    const char *r = getenv("XDG_RUNTIME_DIR");
    return r && *r ? r : "/tmp";
}

static void write_status(void)
{
    char tmp[1100];
    snprintf(tmp, sizeof tmp, "%s.tmp", status_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    fprintf(f, "{\"pid\": %d, \"display\": ", (int)getpid());
    js_out(f, getenv("DISPLAY") ? getenv("DISPLAY") : "");
    fprintf(f, ", \"since\": %ld, \"taps_seen\": %ld, \"fired\": %ld, \"spoiled\": %ld, \"too_long\": %ld,"
               " \"excluded\": %ld, \"switched_off\": %ld, \"action_failed\": %ld, \"last_error\": ",
            (long)started_at, n_seen, n_fired, n_spoiled, n_long, n_excluded, n_off, n_failed);
    js_out(f, last_error);
    fprintf(f, ", \"last_error_at\": %ld, \"settings_file_ok\": %s, \"enabled\": %s, \"timeout_ms\": %ld, \"exclude\": [",
            (long)last_error_at, cfg_ok ? "true" : "false", cfg.enabled ? "true" : "false", cfg.timeout_ms);
    for (int i = 0; i < cfg.nexclude; i++) { if (i) fputs(", ", f); js_out(f, cfg.exclude[i]); }
    fputs("], \"action\": [", f);
    for (int i = 0; i < cfg.naction; i++) { if (i) fputs(", ", f); js_out(f, cfg.action[i]); }
    fputs("], \"win_keycodes\": [", f);
    for (int k = 0, n = 0; k < 256; k++) if (is_super[k]) fprintf(f, "%s%d", n++ ? ", " : "", k);
    fprintf(f, "], \"cad_enabled\": %s, \"cad_ack_ms\": %ld, \"cad_shown\": %ld, \"cad_fallback\": %ld,"
               " \"cad_switched_off\": %ld, \"cad_ignored\": %ld, \"cad_restarts\": %ld, \"cad_resends\": %ld,"
               " \"cad_last_ms\": %ld, \"cad_last_wait_ms\": %ld, \"cad_last_reply\": ",
            cfg.cad_enabled ? "true" : "false", cfg.cad_ack_ms, n_cad_shown, n_cad_fallback, n_cad_off, n_cad_ignored,
            n_cad_restart, n_cad_resend, cad_last_ms, cad_last_wait_ms);
    js_out(f, cad_last_reply);
    fprintf(f, ", \"cad_menu_up\": %s, \"cad_menu_opened\": %ld, \"cad_menu_ms\": %ld, \"cad_menu_last_row\": ",
            cadmenu_up() ? "true" : "false", n_cad_menu, cad_menu_ms);
    js_out(f, cad_last_row);
    if (cadmenu_up()) {
        int x, y, w, h, xft, sel = cadmenu_selected(); double sc;
        cadmenu_describe(&x, &y, &w, &h, &sc, &xft);
        fprintf(f, ", \"cad_menu\": {\"x\": %d, \"y\": %d, \"w\": %d, \"h\": %d, \"scale\": %.3g, \"xft\": %s,"
                   " \"window\": %lu, \"selected\": %d, \"pid\": %d, \"kill_ok\": %s, \"title\": ",
                x, y, w, h, sc, xft ? "true" : "false", (unsigned long)cadmenu_window(), sel, cad_info.pid,
                cad_info.kill_ok ? "true" : "false");
        js_out(f, cad_info.title);
        fputs(", \"why\": ", f); js_out(f, cad_info.why);
        fputs(", \"protected_list\": ", f); js_out(f, prot_source);
        fputs(", \"font\": ", f); js_out(f, cadmenu_font());
        fputs(", \"font_choice\": ", f); js_out(f, cad_info.font);
        fputs(", \"font_source\": ", f); js_out(f, cad_info.font_source);
        fputs(", \"rows\": [", f);
        for (int r = 1; r <= 6; r++) {
            int rx, ry, rw, rh;
            if (cadmenu_row_rect(r, &rx, &ry, &rw, &rh)) fprintf(f, "%s[%d, %d, %d, %d]", r > 1 ? ", " : "", rx, ry, rw, rh);
        }
        fputs("]}", f);
    }
    fputs(", \"del_keycodes\": [", f);
    for (int k = 0, n = 0; k < 256; k++) if (is_del[k]) fprintf(f, "%s%d", n++ ? ", " : "", k);
    fputs("], \"ctrl_keycodes\": [", f);
    for (int k = 0, n = 0; k < 256; k++) if (is_ctrl[k]) fprintf(f, "%s%d", n++ ? ", " : "", k);
    fputs("], \"alt_keycodes\": [", f);
    for (int k = 0, n = 0; k < 256; k++) if (is_alt[k]) fprintf(f, "%s%d", n++ ? ", " : "", k);
    fputs("]}\n", f);
    if (fclose(f) == 0) rename(tmp, status_path); else unlink(tmp);
}

static void load_settings(void)
{
    struct settings s;
    char *text = NULL;
    FILE *f = fopen(cfg_path, "r");
    int ok = 1;
    if (f) {
        size_t n = 0, cap = 0;
        for (;;) {
            if (n + 4096 > cap) { cap += 8192; text = realloc(text, cap); if (!text) break; }
            size_t r = fread(text + n, 1, 4096, f);
            n += r;
            if (r == 0) break;
        }
        fclose(f);
        if (text) {
            /* fread does not terminate */
            text[n] = 0;
            ok = settings_parse(text, &s);
        } else { settings_defaults(&s); ok = 0; }
        free(text);
    } else settings_defaults(&s);      /* no file: the defaults */
    if (!ok) {
        settings_free(&s);
        if (cfg_ok) set_error("settings file %s is not valid JSON: the settings in use stay", cfg_path);
        cfg_ok = 0;
        return;                        /* a broken file changes nothing */
    }
    cfg_ok = 1;
    for (int i = 0; i < nexre; i++) regfree(&exre[i]);
    nexre = 0;
    settings_free(&cfg);
    cfg = s;
    limit_ms = (unsigned long)cfg.timeout_ms;
    for (int i = 0; i < cfg.nexclude; i++) {
        if (!cfg.exclude[i][0]) continue;
        if (regcomp(&exre[nexre], cfg.exclude[i], REG_EXTENDED | REG_ICASE | REG_NOSUB) == 0) nexre++;
        else set_error("exclude entry \"%s\" is not a valid expression: skipped", cfg.exclude[i]);
    }
    note("settings: enabled=%d timeout=%ld exclude=%d action=%d", cfg.enabled, cfg.timeout_ms, nexre, cfg.naction);
}

/* ---- X side */
static int xerr(Display *d, XErrorEvent *e) { (void)d; (void)e; return 0; }   /* a window that just went away */

static void load_keys(Display *d)
{
    int lo, hi, per;
    XDisplayKeycodes(d, &lo, &hi);
    KeySym *map = XGetKeyboardMapping(d, (KeyCode)lo, hi - lo + 1, &per);
    unsigned char now[256];
    memset(now, 0, sizeof now);
    memset(is_ctrl, 0, sizeof is_ctrl); memset(is_alt, 0, sizeof is_alt); memset(is_del, 0, sizeof is_del);
    if (map) {
        for (int k = lo; k <= hi && k < 256; k++)
            for (int i = 0; i < per; i++) {
                KeySym s = map[(k - lo) * per + i];
                if (s == XK_Super_L || s == XK_Super_R) now[k] = 1;
                if (s == XK_Control_L || s == XK_Control_R) is_ctrl[k] = 1;
                if (s == XK_Alt_L || s == XK_Alt_R || s == XK_Meta_L || s == XK_Meta_R) is_alt[k] = 1;
                if (s == XK_Delete || s == XK_KP_Delete || s == XK_KP_Decimal || s == XK_KP_Separator) is_del[k] = 1;
            }
        XFree(map);
    }
    memset(deldown, 0, sizeof deldown);
    if (memcmp(now, is_super, sizeof now)) {
        memcpy(is_super, now, sizeof now);
        tap_reset();                   /* the keys moved: forget a half-seen tap */
    }
}

static int other_held(Display *d, int code)
{
    char km[32];
    Window r, c; int rx, ry, wx, wy; unsigned mask = 0;
    XQueryKeymap(d, km);
    XQueryPointer(d, DefaultRootWindow(d), &r, &c, &rx, &ry, &wx, &wy, &mask);
    return tap_other_held(code, km, mask);
}

static int active_excluded(Display *d)
{
    if (!nexre) return 0;
    Atom type; int fmt; unsigned long n, left; unsigned char *data = NULL;
    Window w = None;
    if (XGetWindowProperty(d, DefaultRootWindow(d), XInternAtom(d, "_NET_ACTIVE_WINDOW", False), 0, 1, False,
                           XA_WINDOW, &type, &fmt, &n, &left, &data) == Success && data) {
        if (n == 1 && fmt == 32) w = (Window)*(unsigned long *)data;
        XFree(data);
    }
    if (!w) return 0;
    XClassHint ch = {0};
    int hit = 0;
    if (XGetClassHint(d, w, &ch)) {
        for (int i = 0; i < nexre && !hit; i++)
            hit = (ch.res_class && regexec(&exre[i], ch.res_class, 0, NULL, 0) == 0) ||
                  (ch.res_name && regexec(&exre[i], ch.res_name, 0, NULL, 0) == 0);
        if (hit) note("active window %s / %s is on the exclude list", ch.res_name ? ch.res_name : "", ch.res_class ? ch.res_class : "");
        if (ch.res_name) XFree(ch.res_name);
        if (ch.res_class) XFree(ch.res_class);
    }
    return hit;
}

/* ---- the action */
static int run_command(char **argv)
{
    int pfd[2];
    if (pipe2(pfd, O_CLOEXEC) != 0) { set_error("pipe: %s", strerror(errno)); return 0; }
    pid_t pid = fork();
    if (pid < 0) { close(pfd[0]); close(pfd[1]); set_error("fork: %s", strerror(errno)); return 0; }
    if (pid == 0) {                    /* child: a grandchild runs the command, so nothing stays a zombie */
        pid_t g = fork();
        if (g != 0) _exit(g < 0 ? 1 : 0);
        setsid();
        /* the command gets exactly 0, 1 and 2: the spare /dev/null descriptor is closed (O_CLOEXEC, and
         * closed at once when it is not one of the three; it stayed open in every command before), and
         * the helper's own signal setup is not passed on (SIGPIPE ignored, the quit handlers) */
        int nul = open("/dev/null", O_RDWR | O_CLOEXEC);
        if (nul >= 0) {
            if (nul != 0) dup2(nul, 0);
            if (!verbose) { if (nul != 1) dup2(nul, 1); if (nul != 2) dup2(nul, 2); }
            if (nul > 2) close(nul);
            else fcntl(nul, F_SETFD, 0);       /* it is 0, 1 or 2 itself: keep it across exec */
        }
        signal(SIGPIPE, SIG_DFL);
        sigset_t none; sigemptyset(&none); sigprocmask(SIG_SETMASK, &none, NULL);
        execvp(argv[0], argv);
        int e = errno;
        if (write(pfd[1], &e, sizeof e) < 0) {}
        _exit(127);
    }
    close(pfd[1]);
    int st, e = 0;
    waitpid(pid, &st, 0);              /* the middle process ends at once */
    ssize_t r = read(pfd[0], &e, sizeof e);   /* 0 bytes = exec worked (pipe closed by exec) */
    close(pfd[0]);
    if (r > 0) { set_error("cannot run %s: %s", argv[0], strerror(e)); return 0; }
    return 1;
}

static int ask_menu_at(const char *path)
{
    struct sockaddr_un a = {0};
    if (strlen(path) >= sizeof a.sun_path) return -1;
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (s < 0) return -1;
    a.sun_family = AF_UNIX;
    strcpy(a.sun_path, path);
    if (connect(s, (struct sockaddr *)&a, sizeof a) != 0) { close(s); return -1; }   /* nobody listens */
    if (send(s, "t\n", 2, MSG_NOSIGNAL) != 2) { close(s); return -1; }
    char buf[64]; size_t n = 0;
    struct pollfd p = {s, POLLIN, 0};
    int answered = 0;
    while (n < sizeof buf - 1 && poll(&p, 1, 400) > 0) {
        ssize_t r = recv(s, buf + n, sizeof buf - 1 - n, 0);
        if (r <= 0) break;
        n += (size_t)r;
        if (memchr(buf, '\n', n)) { answered = 1; break; }
    }
    close(s);
    if (!answered) { set_error("the Start menu took the request but did not answer in 0.4 s"); return 0; }
    buf[n] = 0;
    if (strncmp(buf, "OK", 2) != 0) { buf[strcspn(buf, "\n")] = 0; set_error("the Start menu answered: %s", buf); return 0; }
    return 1;
}

static int fire(void)
{
    if (cfg.naction > 0) {
        char *argv[MAXLIST + 1];
        for (int i = 0; i < cfg.naction; i++) argv[i] = cfg.action[i];
        argv[cfg.naction] = NULL;
        return run_command(argv);
    }
    /* the Start menu's own socket: $NFUA_STARTMENU_SERVER, else its runtime sockets */
    char p[1024];
    const char *over = getenv("NFUA_STARTMENU_SERVER");
    int r = -1;
    if (over && *over) r = ask_menu_at(over);
    else {
        const char *fmt[] = {"%s/nfua-startmenu_%s.0.sock", "%s/nfua-startmenu-%d-%s.sock", NULL};
        for (int i = 0; fmt[i] && r < 0; i++) {
            if (strstr(fmt[i], "%d")) snprintf(p, sizeof p, fmt[i], runtime_dir(), (int)getuid(), disp_id);
            else snprintf(p, sizeof p, fmt[i], runtime_dir(), disp_id);
            r = ask_menu_at(p);
        }
    }
    if (r >= 0) return r;
    /* no resident menu: start it the way the Alt+F1 shortcut does */
    /* $NFUA_KEYS_MENU = the menu's Python script; else the command nfua-startmenu */
    const char *menu = getenv("NFUA_KEYS_MENU");
    if (menu && *menu) {
        char *argv[] = {"/usr/bin/python3", (char *)menu, NULL};
        note("no resident Start menu: starting %s", menu);
        return run_command(argv);
    }
    char exe[1100];
    find_exe("nfua-startmenu", exe, sizeof exe);
    if (!strchr(exe, '/')) { note("no resident Start menu and no nfua-startmenu command (set NFUA_KEYS_MENU)"); return -1; }
    char *argv[] = {exe, NULL};
    note("no resident Start menu: starting %s", exe);
    return run_command(argv);
}

/* ---------------------------------------------------------------- Ctrl+Alt+Del */
/* Other apps are found by their new name first, then by the name they had before the NFUA
 * rename (accepted until each of them has moved): sockets and commands below. */

/* A bare command name: found on PATH, else in ~/.local/bin (a user unit's PATH may lack it).
 * "a|b": the first of the names that is found (out = the first name when none is). */
static int find_one(const char *name, char *out, size_t n)
{
    const char *path = getenv("PATH");
    char buf[4096];
    snprintf(buf, sizeof buf, "%s", path ? path : "/usr/local/bin:/usr/bin:/bin");
    for (char *save = NULL, *dir = strtok_r(buf, ":", &save); dir; dir = strtok_r(NULL, ":", &save)) {
        char c[1100];
        snprintf(c, sizeof c, "%s/%s", *dir ? dir : ".", name);
        if (access(c, X_OK) == 0) { snprintf(out, n, "%s", c); return 1; }
    }
    char c[1100];
    snprintf(c, sizeof c, "%s/.local/bin/%s", home_dir(), name);
    if (access(c, X_OK) == 0) { snprintf(out, n, "%s", c); return 1; }
    return 0;
}

static void find_exe(const char *names, char *out, size_t n)
{
    char buf[512];
    snprintf(buf, sizeof buf, "%s", names);
    char *first = NULL;
    for (char *save = NULL, *w = strtok_r(buf, "|", &save); w; w = strtok_r(NULL, "|", &save)) {
        if (!first) first = w;
        if (strchr(w, '/')) { snprintf(out, n, "%s", w); return; }
        if (find_one(w, out, n)) return;
    }
    snprintf(out, n, "%s", first ? first : names);
}

/* The command of a menu row / the restart: the default, or in tests (NFUA_KEYS_TEST=1)
 * $NFUA_KEYS_CAD_<NAME> (words split on blanks). Runs detached (run_command: setsid, the helper's own = the session's environment). */
static int cad_run(const char *envname, const char *dflt)
{
    const char *o = getenv(envname), *t = getenv("NFUA_KEYS_TEST");
    if (!t || strcmp(t, "1")) o = NULL;    /* stand-in commands: tests only, with NFUA_KEYS_TEST=1 */
    char line[1024], exe[1100];
    snprintf(line, sizeof line, "%s", o && *o ? o : dflt);
    char *argv[MAXLIST + 1]; int n = 0;
    for (char *save = NULL, *w = strtok_r(line, " \t", &save); w && n < MAXLIST; w = strtok_r(NULL, " \t", &save)) argv[n++] = w;
    if (!n) return 0;
    argv[n] = NULL;
    find_exe(argv[0], exe, sizeof exe);
    argv[0] = exe;
    note("Ctrl+Alt+Del: run %s", exe);
    return run_command(argv);
}

static Window active_window(Display *d)
{
    Atom type; int fmt; unsigned long n, left; unsigned char *data = NULL;
    Window w = None;
    if (XGetWindowProperty(d, DefaultRootWindow(d), XInternAtom(d, "_NET_ACTIVE_WINDOW", False), 0, 1, False,
                           XA_WINDOW, &type, &fmt, &n, &left, &data) == Success && data) {
        if (n == 1 && fmt == 32) w = (Window)*(unsigned long *)data;
        XFree(data);
    }
    return w;
}

static int window_pid(Display *d, Window w)
{
    int pid = 0, ev, er;
    if (XResQueryExtension(d, &ev, &er)) {
        XResClientIdSpec spec = {w, XRES_CLIENT_ID_PID_MASK};
        long nids = 0; XResClientIdValue *ids = NULL;
        if (XResQueryClientIds(d, 1, &spec, &nids, &ids) == Success) {
            for (long i = 0; i < nids && pid <= 0; i++)
                if (XResGetClientIdType(&ids[i]) == XRES_CLIENT_ID_PID) pid = XResGetClientPid(&ids[i]);
            XResClientIdsDestroy(nids, ids);
        }
    }
    if (pid > 0) return pid;
    Atom type; int fmt; unsigned long n, left; unsigned char *data = NULL;
    if (XGetWindowProperty(d, w, XInternAtom(d, "_NET_WM_PID", False), 0, 1, False, XA_CARDINAL,
                           &type, &fmt, &n, &left, &data) == Success && data) {
        if (n == 1 && fmt == 32) pid = (int)*(unsigned long *)data;
        XFree(data);
    }
    return pid > 0 ? pid : 0;
}

static void window_title(Display *d, Window w, char *out, size_t n)
{
    out[0] = 0;
    Atom type; int fmt; unsigned long cnt, left; unsigned char *data = NULL;
    if (XGetWindowProperty(d, w, XInternAtom(d, "_NET_WM_NAME", False), 0, 256, False,
                           XInternAtom(d, "UTF8_STRING", False), &type, &fmt, &cnt, &left, &data) == Success && data) {
        if (fmt == 8 && cnt) snprintf(out, n, "%.*s", (int)cnt, (char *)data);
        XFree(data);
    }
    if (out[0]) return;
    char *name = NULL;
    if (XFetchName(d, w, &name) && name) { snprintf(out, n, "%s", name); XFree(name); }
}

static void focused_info(Display *d)
{
    memset(&cad_info, 0, sizeof cad_info);
    Window w = active_window(d);
    if (!w || w == cadmenu_window()) w = last_active;
    cad_info_win = w;
    if (!w) { snprintf(cad_info.why, sizeof cad_info.why, "no focused window"); return; }
    window_title(d, w, cad_info.title, sizeof cad_info.title);
    if (!cad_info.title[0]) snprintf(cad_info.title, sizeof cad_info.title, "window 0x%lx", (unsigned long)w);
    cad_info.pid = window_pid(d, w);
    if (!cad_info.pid) { snprintf(cad_info.why, sizeof cad_info.why, "no process id"); return; }
    cad_info.kill_ok = !protected_pid(cad_info.pid, cad_info.why, sizeof cad_info.why);
}

static int cad_menu_open(Display *d, long t_start)
{
    if (resident_locked()) {
        cadmenu_close(d);
        n_cad_ignored++;
        note("Ctrl+Alt+Del: fallback menu blocked (session locked)");
        return 0;
    }
    focused_info(d);
    const char *src = "";
    ui_font_choice(cad_info.font, sizeof cad_info.font, &src);     /* read again at each opening */
    snprintf(cad_info.font_source, sizeof cad_info.font_source, "%s", src);
    if (cadmenu_open(d, &cad_info)) {
        n_cad_menu++;
        cad_menu_ms = mono_ms() - t_start;
        note("Ctrl+Alt+Del: fallback menu open (%ld ms)", cad_menu_ms);
        return 1;
    } else set_error("Ctrl+Alt+Del: the fallback menu could not be opened");
    return 0;
}

/* Ask the Ctrl+Alt+Del screen. 1 = it answered OK in time. On no answer: the fallback menu (when
 * `fallback`), and `nfua-cad --restart` when nobody listened at all. */
static int cad_show(Display *d, unsigned long xtime, int fallback)
{
    if (resident_locked()) {
        cadmenu_close(d);
        n_cad_ignored++;
        note("Ctrl+Alt+Del: SHOW blocked (session locked)");
        return 0;
    }
    if (cadmenu_up()) { n_cad_ignored++; return 0; }
    long t0 = mono_ms(), ack = cfg.cad_ack_ms;
    char path[1024];
    const char *over = getenv("NFUA_CAD_SERVER");
    if (over && *over && over[0] == '/') snprintf(path, sizeof path, "%s", over);
    else if (over && *over) snprintf(path, sizeof path, "%s/%s.sock", runtime_dir(), over);   /* as instance.socket_path */
    else snprintf(path, sizeof path, "%s/nfua-cad-%d-%s.sock", runtime_dir(), (int)getuid(), disp_id);
    struct sockaddr_un a = {0};
    char buf[200]; size_t n = 0;
    int listened = 0, ok = 0;
    const char *why = NULL;
    a.sun_family = AF_UNIX;
    int s = -1;
    if (strlen(path) >= sizeof a.sun_path) why = "socket path too long";
    else { memcpy(a.sun_path, path, strlen(path) + 1); s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0); }
    if (why) {}
    else if (s < 0) why = "no socket";
    else if (connect(s, (struct sockaddr *)&a, sizeof a) != 0) {
        if (errno == EAGAIN || errno == EINPROGRESS) { listened = 1; why = "its socket is full (busy)"; }
        else why = errno == ENOENT ? "not running (no socket)" : "not running (connection refused)";
    } else {
        listened = 1;
        /* the shared clock lets the Ctrl+Alt+Del screen cancel a show it could not paint by mono + wait - 10 ms
         * (it then hides again and answers LATE); xtime is not sent any more */
        char line[96];
        (void)xtime;
        int len = snprintf(line, sizeof line, "SHOW keys mono=%ld wait=%ld\n", mono_ms(), ack);
        if (send(s, line, (size_t)len, MSG_NOSIGNAL) != len) why = "the request could not be sent";
        else {
            struct pollfd p = {s, POLLIN, 0};
            for (;;) {
                long left = t0 + ack - mono_ms();
                if (left <= 0 || poll(&p, 1, (int)left) <= 0) { why = "no answer in time"; break; }
                ssize_t r = recv(s, buf + n, sizeof buf - 1 - n, 0);
                if (r <= 0) { why = "it closed the connection without an answer"; break; }
                n += (size_t)r;
                if (memchr(buf, '\n', n) || n >= sizeof buf - 1) break;
            }
        }
    }
    if (s >= 0) close(s);                  /* a late OK then fails to write: the screen hides again */
    buf[n] = 0;
    buf[strcspn(buf, "\n")] = 0;
    cad_last_wait_ms = mono_ms() - t0;
    if (!why && !strncmp(buf, "OK", 2)) ok = 1;
    else if (!why) why = "it did not say OK";
    snprintf(cad_last_reply, sizeof cad_last_reply, "%s", ok || n ? buf : why);
    if (ok) {
        n_cad_shown++;
        long ms = -1;
        if (sscanf(buf, "OK shown %ld", &ms) == 1) cad_last_ms = ms;
        else cad_last_ms = 0;
        note("Ctrl+Alt+Del: the Ctrl+Alt+Del screen answered \"%s\" in %ld ms", buf, cad_last_wait_ms);
        return 1;
    }
    if (!strncmp(buf, "REFUSED locked", 14)) {
        cadmenu_close(d);
        n_cad_ignored++;
        note("Ctrl+Alt+Del: SHOW refused (session locked)");
        return 0;
    }
    n_cad_fallback++;
    set_error("Ctrl+Alt+Del: the Ctrl+Alt+Del window %s%s%s%s", why, n ? " (\"" : "", n ? buf : "", n ? "\")" : "");
    if (fallback) {
        if (resident_locked()) {
            cadmenu_close(d);
            n_cad_ignored++;
            note("Ctrl+Alt+Del: fallback and restart blocked (session locked)");
            return 0;
        }
        cad_menu_open(d, t0);
        if (!listened && !resident_locked()) {
            n_cad_restart++;
            cad_run("NFUA_KEYS_CAD_RESTART", "nfua-cad --restart");
        }
    }
    return 0;
}

static void cad_kill(Display *d)
{
    char why[128] = "";
    /* checked again now: the process may have changed since the menu opened */
    if (!cad_info.pid || !cad_info.kill_ok || protected_pid(cad_info.pid, why, sizeof why)) {
        set_error("Ctrl+Alt+Del: not killed: %s", why[0] ? why : cad_info.why);
        return;
    }
    if (kill(cad_info.pid, SIGKILL) != 0) set_error("Ctrl+Alt+Del: kill %d: %s", cad_info.pid, strerror(errno));
    if (cad_info_win) XKillClient(d, cad_info_win);
    XSync(d, False);
    note("Ctrl+Alt+Del: force-killed pid %d (%s)", cad_info.pid, cad_info.title);
}

static int cad_row(Display *d, int row)
{
    if (resident_locked()) {
        cadmenu_close(d);
        n_cad_ignored++;
        note("Ctrl+Alt+Del: row action blocked (session locked)");
        return 0;
    }
    static const char *names[] = {"", "task manager", "force-kill", "restart window manager",
                                  "restart ctrl+alt+del window", "sign out", "close"};
    if (row <= CADROW_NONE || row > CADROW_CLOSE) return 0;
    snprintf(cad_last_row, sizeof cad_last_row, "%s", names[row]);
    cadmenu_close(d);
    switch (row) {
    case CADROW_TASKMGR: cad_run("NFUA_KEYS_CAD_TASKMGR", "nfua-taskmgr --show"); break;
    case CADROW_KILL: cad_kill(d); break;
    case CADROW_WM: cad_run("NFUA_KEYS_CAD_WM", "xfwm4 --replace"); break;
    case CADROW_CAD:
        cad_run("NFUA_KEYS_CAD_RESTART", "nfua-cad --restart");
        n_cad_restart++;
        cad_resend_at = mono_ms() + 1500;  /* then SHOW once more, without a second fallback */
        break;
    case CADROW_SIGNOUT: cad_run("NFUA_KEYS_CAD_SIGNOUT", "xfce4-session-logout --logout"); break;
    }
    return 1;
}

/* Self-pipe: the handler also writes one byte, so a signal that comes after the loop's last look at
 * quit_flag but before poll() still ends the wait at once (it used to sleep in poll() until the next X
 * event: on a quiet desktop a SIGTERM could wait for ever). Both ends O_CLOEXEC | O_NONBLOCK. */
static int sig_pipe[2] = {-1, -1};
static void on_sig(int s)
{
    (void)s;
    quit_flag = 1;
    int e = errno;
    if (sig_pipe[1] >= 0 && write(sig_pipe[1], "q", 1) < 0) {}
    errno = e;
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

static int has_wm_state(Display *d, Window w, Atom state_atom, Atom target)
{
    Atom type; int fmt; unsigned long n = 0, left = 0; unsigned char *data = NULL;
    if (XGetWindowProperty(d, w, state_atom, 0, 64, False, XA_ATOM, &type, &fmt, &n, &left, &data) != Success || !data)
        return 0;
    int hit = 0;
    if (fmt == 32) {
        unsigned long *atoms = (unsigned long *)data;
        for (unsigned long i = 0; i < n; i++)
            if ((Atom)atoms[i] == target) { hit = 1; break; }
    }
    XFree(data);
    return hit;
}

static int window_is_desktop_or_dock(Display *d, Window w)
{
    Atom wtype = XInternAtom(d, "_NET_WM_WINDOW_TYPE", False);
    Atom desk = XInternAtom(d, "_NET_WM_WINDOW_TYPE_DESKTOP", False);
    Atom dock = XInternAtom(d, "_NET_WM_WINDOW_TYPE_DOCK", False);
    Atom type; int fmt; unsigned long n = 0, left = 0; unsigned char *data = NULL;
    if (XGetWindowProperty(d, w, wtype, 0, 16, False, XA_ATOM, &type, &fmt, &n, &left, &data) != Success || !data)
        return 0;
    int skip = 0;
    if (fmt == 32) {
        unsigned long *atoms = (unsigned long *)data;
        for (unsigned long i = 0; i < n; i++)
            if ((Atom)atoms[i] == desk || (Atom)atoms[i] == dock) { skip = 1; break; }
    }
    XFree(data);
    return skip;
}

static int is_light_shell(void)
{
    const char *env_t = getenv("NFUA_SHELL_THEME");
    if (env_t && *env_t) return !strcasecmp(env_t, "light");
    char p[1024];
    const char *f = getenv("NFUA_SHELL_THEME_FILE");
    if (f && *f) snprintf(p, sizeof p, "%s", f);
    else {
        const char *xc = getenv("XDG_CONFIG_HOME");
        if (xc && *xc) snprintf(p, sizeof p, "%s/nfua/shell/theme.json", xc);
        else snprintf(p, sizeof p, "%s/.config/nfua/shell/theme.json", home_dir());
    }
    char *txt = slurp(p, 65536);
    if (!txt) return 0;
    int light = (strstr(txt, "\"shell\"") && strstr(txt, "\"light\"")) ? 1 : 0;
    free(txt);
    return light;
}

static void show_pin_toast(int pinned)
{
    const char *dis = getenv("NFUA_KEYS_TOAST");
    if (dis && !strcmp(dis, "0")) return;
    long dur_ms = 1100;
    const char *ms_s = getenv("NFUA_KEYS_TOAST_MS");
    if (ms_s && atol(ms_s) > 0) dur_ms = atol(ms_s);

    pid_t p = fork();
    if (p != 0) return;
    pid_t g = fork();
    if (g != 0) _exit(0);
    setsid();
    Display *d = XOpenDisplay(NULL);
    if (!d) _exit(0);
    int scr = DefaultScreen(d);
    Window root = DefaultRootWindow(d);
    double sc = 1.0;
    {
        Atom type; int fmt; unsigned long n, left; unsigned char *data = NULL;
        if (XGetWindowProperty(d, root, XA_RESOURCE_MANAGER, 0, 100000, False, XA_STRING,
                               &type, &fmt, &n, &left, &data) == Success && data) {
            const char *q = (const char *)data;
            while (q && *q) {
                if (!strncmp(q, "Xft.dpi:", 8)) { double dpi = atof(q + 8); if (dpi >= 48 && dpi <= 960) sc = dpi / 96.0; break; }
                q = strchr(q, '\n'); if (q) q++;
            }
            XFree(data);
        }
        if (sc < 1.0) sc = 1.0;
    }
    int mx = 0, my = 0, mw = DisplayWidth(d, scr);
    int ev, er;
    if (XRRQueryExtension(d, &ev, &er)) {
        XRRScreenResources *res = XRRGetScreenResourcesCurrent(d, root);
        if (res) {
            RROutput prim = XRRGetOutputPrimary(d, root);
            if (prim) {
                XRROutputInfo *oi = XRRGetOutputInfo(d, res, prim);
                if (oi && oi->crtc) {
                    XRRCrtcInfo *ci = XRRGetCrtcInfo(d, res, oi->crtc);
                    if (ci && ci->width) { mx = ci->x; my = ci->y; mw = (int)ci->width; }
                    if (ci) XRRFreeCrtcInfo(ci);
                }
                if (oi) XRRFreeOutputInfo(oi);
            }
            XRRFreeScreenResources(res);
        }
    }
    char font_fam[128] = "";
    const char *font_src = "";
    ui_font_choice(font_fam, sizeof font_fam, &font_src);
    FcPattern *pat = FcPatternCreate();
    XftFont *font = NULL;
    if (pat) {
        if (font_fam[0]) FcPatternAddString(pat, FC_FAMILY, (const FcChar8 *)font_fam);
        FcPatternAddString(pat, FC_FAMILY, (const FcChar8 *)"Liberation Sans");
        FcPatternAddString(pat, FC_FAMILY, (const FcChar8 *)"sans-serif");
        FcPatternAddDouble(pat, FC_PIXEL_SIZE, (double)lround(14 * sc));
        FcResult r;
        FcPattern *m = XftFontMatch(d, scr, pat, &r);
        FcPatternDestroy(pat);
        if (m) { font = XftFontOpenPattern(d, m); if (!font) FcPatternDestroy(m); }
    }
    const char *msg = pinned ? "Pinned on top" : "Unpinned";
    int tw = (int)(strlen(msg) * 8 * sc);
    if (font) { XGlyphInfo gi; XftTextExtentsUtf8(d, font, (const FcChar8 *)msg, (int)strlen(msg), &gi); tw = gi.xOff; }
    int pad_x = (int)lround(14 * sc), pad_y = (int)lround(10 * sc);
    int bar_w = (int)lround(4 * sc);
    int w = tw + 2 * pad_x + bar_w + (int)lround(6 * sc);
    int h = (font ? (font->ascent + font->descent) : (int)lround(16 * sc)) + 2 * pad_y;
    int x = mx + mw - w - (int)lround(18 * sc);
    int y = my + (int)lround(18 * sc);

    int light = is_light_shell();
    unsigned long bg_px = light ? 0xf5f5f5UL : 0x202020UL;
    unsigned long bd_px = light ? 0xbdbdbdUL : 0x454545UL;
    unsigned long ac_px = pinned ? 0x0078d4UL : 0x7a7a7aUL;
    XSetWindowAttributes swa;
    swa.override_redirect = True;
    swa.background_pixel = bg_px;
    swa.border_pixel = bd_px;
    swa.save_under = True;
    Window win = XCreateWindow(d, root, x, y, (unsigned)w, (unsigned)h, 1, CopyFromParent, InputOutput,
                               CopyFromParent, CWOverrideRedirect | CWBackPixel | CWBorderPixel | CWSaveUnder, &swa);
    XClassHint ch = {"nfua-keys-toast", "nfua-keys-toast"};
    XSetClassHint(d, win, &ch);
    XSelectInput(d, win, ExposureMask);
    XMapRaised(d, win);
    GC gc = XCreateGC(d, win, 0, NULL);
    XftDraw *xftd = XftDrawCreate(d, win, DefaultVisual(d, scr), DefaultColormap(d, scr));
    XftColor fg = {0};
    XRenderColor rc = light ? (XRenderColor){0x1a1a, 0x1a1a, 0x1a1a, 0xffff}
                            : (XRenderColor){0xffff, 0xffff, 0xffff, 0xffff};
    int have_fg = XftColorAllocValue(d, DefaultVisual(d, scr), DefaultColormap(d, scr), &rc, &fg);

    long end_ms = mono_ms() + dur_ms;
    struct pollfd pf = { ConnectionNumber(d), POLLIN, 0 };
    for (;;) {
        while (XPending(d)) {
            XEvent ev2;
            XNextEvent(d, &ev2);
            if (ev2.type == Expose && ev2.xexpose.count == 0) {
                XSetForeground(d, gc, bg_px);
                XFillRectangle(d, win, gc, 0, 0, (unsigned)w, (unsigned)h);
                XSetForeground(d, gc, ac_px);
                XFillRectangle(d, win, gc, 0, 0, (unsigned)bar_w, (unsigned)h);
                if (font && xftd && have_fg) {
                    int ty = (h + font->ascent - font->descent) / 2;
                    XftDrawStringUtf8(xftd, &fg, font, bar_w + pad_x, ty, (const FcChar8 *)msg, (int)strlen(msg));
                }
                XFlush(d);
            }
        }
        long left = end_ms - mono_ms();
        if (left <= 0) break;
        poll(&pf, 1, (int)left);
    }
    if (have_fg) XftColorFree(d, DefaultVisual(d, scr), DefaultColormap(d, scr), &fg);
    if (xftd) XftDrawDestroy(xftd);
    if (font) XftFontClose(d, font);
    XFreeGC(d, gc);
    XDestroyWindow(d, win);
    XCloseDisplay(d);
    _exit(0);
}

static int do_toggle_top(int toast)
{
    if (session_locked()) {
        fprintf(stderr, "nfua-keys: ignored (session locked)\n");
        return 1;
    }
    Display *d = XOpenDisplay(NULL);
    if (!d) {
        fprintf(stderr, "nfua-keys: cannot open display\n");
        return 1;
    }
    XSetErrorHandler(xerr);
    Window root = DefaultRootWindow(d);
    Window w = active_window(d);
    if (!w || w == root || window_is_desktop_or_dock(d, w)) {
        fprintf(stderr, "nfua-keys: no eligible active window\n");
        XCloseDisplay(d);
        return 1;
    }
    Atom wm_state = XInternAtom(d, "_NET_WM_STATE", False);
    Atom above = XInternAtom(d, "_NET_WM_STATE_ABOVE", False);
    int was_above = has_wm_state(d, w, wm_state, above);
    XEvent ev;
    memset(&ev, 0, sizeof ev);
    ev.xclient.type = ClientMessage;
    ev.xclient.send_event = True;
    ev.xclient.window = w;
    ev.xclient.message_type = wm_state;
    ev.xclient.format = 32;
    ev.xclient.data.l[0] = 2; /* _NET_WM_STATE_TOGGLE */
    ev.xclient.data.l[1] = (long)above;
    ev.xclient.data.l[2] = 0;
    ev.xclient.data.l[3] = 2; /* source: pager */
    ev.xclient.data.l[4] = 0;
    XSendEvent(d, root, False, SubstructureRedirectMask | SubstructureNotifyMask, &ev);
    XSync(d, False);
    int now_above = was_above;
    long deadline = mono_ms() + 80;
    do {
        now_above = has_wm_state(d, w, wm_state, above);
        if (now_above != was_above) break;
        struct timespec ts = {0, 10000000L};
        nanosleep(&ts, NULL);
    } while (mono_ms() < deadline);
    if (now_above == was_above) now_above = !was_above;
    printf("%s\n", now_above ? "pinned" : "unpinned");
    fflush(stdout);
    if (toast) show_pin_toast(now_above);
    XCloseDisplay(d);
    return 0;
}

int main(int argc, char **argv)
{
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-v")) verbose = 1;
        else if (!strcmp(argv[i], "--check-locked")) return session_locked() ? 1 : 0;
        else if (!strcmp(argv[i], "--toggle-top")) {
            int toast = 1;
            for (int j = 1; j < argc; j++) if (!strcmp(argv[j], "--no-toast")) toast = 0;
            return do_toggle_top(toast);
        }
        else if (!strcmp(argv[i], "--no-toast")) continue;
        else { fprintf(stderr, "usage: nfua-keys-watch [-v]   (settings and status: see nfua-keys --help)\n"); return 2; }
    }
    const char *disp = getenv("DISPLAY");
    if (!disp || !*disp) { fprintf(stderr, "nfua-keys: need DISPLAY\n"); return 1; }
    const char *c = strrchr(disp, ':');
    if (c && isdigit((unsigned char)c[1])) { size_t n = strspn(c + 1, "0123456789"); if (n < sizeof disp_id) { memcpy(disp_id, c + 1, n); disp_id[n] = 0; } }

    const char *o = getenv("NFUA_KEYS_CONFIG");
    const char *xc = getenv("XDG_CONFIG_HOME");
    if (o && *o) snprintf(cfg_path, sizeof cfg_path, "%s", o);
    else if (xc && *xc) snprintf(cfg_path, sizeof cfg_path, "%s/nfua/keys/config.json", xc);
    else snprintf(cfg_path, sizeof cfg_path, "%s/.config/nfua/keys/config.json", home_dir());
    snprintf(status_path, sizeof status_path, "%s/nfua-keys_%s.status.json", runtime_dir(), disp_id);

    char lock[1024];
    snprintf(lock, sizeof lock, "%s/nfua-keys_%s.lock", runtime_dir(), disp_id);
    int lfd = open(lock, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    if (lfd < 0 || flock(lfd, LOCK_EX | LOCK_NB) != 0) { note("another copy runs on this display"); return 0; }
    char pidtext[32];
    int pl = snprintf(pidtext, sizeof pidtext, "%d\n", (int)getpid());
    if (ftruncate(lfd, 0) != 0 || pwrite(lfd, pidtext, (size_t)pl, 0) != pl) {}

    /* X slow or restarting: wait for it, a few tries, then end cleanly (exit 0, or 75 for an outside
     * restarter) instead of "cannot open display" + exit 1, which the unit's Restart= ran in a loop (xwait.h) */
    Display *d = xwait_start("nfua-keys", "NFUA_KEYS_DISPLAY_TRIES", "NFUA_KEYS_DISPLAY_PAUSE");
    int opcode, ev, err, major = 2, minor = 2;
    if (!XQueryExtension(d, "XInputExtension", &opcode, &ev, &err) ||
        XIQueryVersion(d, &major, &minor) != Success || major * 10 + minor < 21) {
        fprintf(stderr, "nfua-keys: XInput 2.1+ needed\n");
        return 1;
    }
    XSetErrorHandler(xerr);
    Window root = DefaultRootWindow(d);
    unsigned char raw[XIMaskLen(XI_LASTEVENT)] = {0}, hier[XIMaskLen(XI_LASTEVENT)] = {0};
    XISetMask(raw, XI_RawKeyPress); XISetMask(raw, XI_RawKeyRelease);
    XISetMask(raw, XI_RawButtonPress); XISetMask(raw, XI_RawButtonRelease);
    XISetMask(hier, XI_HierarchyChanged);
    XIEventMask m[2] = {{XIAllMasterDevices, sizeof raw, raw}, {XIAllDevices, sizeof hier, hier}};
    XISelectEvents(d, root, m, 2);
    XSelectInput(d, root, PropertyChangeMask);         /* _NET_ACTIVE_WINDOW, for the fallback menu */
    Atom net_active = XInternAtom(d, "_NET_ACTIVE_WINDOW", False);
    int xkb_op, xkb_ev = -1, xkb_err, kmaj = XkbMajorVersion, kmin = XkbMinorVersion;
    if (XkbQueryExtension(d, &xkb_op, &xkb_ev, &xkb_err, &kmaj, &kmin))
        XkbSelectEvents(d, XkbUseCoreKbd, XkbNewKeyboardNotifyMask | XkbMapNotifyMask,
                        XkbNewKeyboardNotifyMask | XkbMapNotifyMask);
    else xkb_ev = -1;

    started_at = time(NULL);
    settings_defaults(&cfg);
    load_settings();
    load_keys(d);
    last_active = active_window(d);
    XSync(d, False);

    /* settings + lockscreen marker dirs: watch via shared inotify fd */
    char dir[1024];
    snprintf(dir, sizeof dir, "%s", cfg_path);
    char *slash = strrchr(dir, '/');
    const char *base = cfg_path;
    if (slash) { *slash = 0; base = cfg_path + (slash - dir) + 1; mkdirs(dir); }
    int ino = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
    if (ino >= 0) {
        g_cfg_base = base;
        g_cfg_wd = inotify_add_watch(ino, slash ? dir : ".", IN_CLOSE_WRITE | IN_MOVED_TO | IN_DELETE | IN_CREATE);
        if (g_cfg_wd < 0) set_error("cannot watch %s: settings are read at start only", dir);
    }
    lock_watch_init(&g_lockwatch, ino);
    if (pipe2(sig_pipe, O_CLOEXEC | O_NONBLOCK) != 0) { sig_pipe[0] = sig_pipe[1] = -1; set_error("pipe: %s", strerror(errno)); }
    struct sigaction sa = {0};
    sa.sa_handler = on_sig;
    sigaction(SIGTERM, &sa, NULL); sigaction(SIGINT, &sa, NULL); sigaction(SIGHUP, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    write_status();
    note("watching display %s, settings %s", disp, cfg_path);
    /* tests only (NFUA_KEYS_TEST=1): a pause between the last look at quit_flag and poll(), so a test can
     * send its signal exactly there; announced on stderr */
    long wait_delay = 0;
    { const char *t = getenv("NFUA_KEYS_TEST"), *v = getenv("NFUA_KEYS_TEST_WAIT_DELAY_MS");
      if (t && !strcmp(t, "1") && v) wait_delay = atol(v); }

    /* pf[1] = the self-pipe (fd -1 = none: poll skips it), pf[2] = the settings folder */
    struct pollfd pf[3] = {{ConnectionNumber(d), POLLIN, 0}, {sig_pipe[0], POLLIN, 0}, {ino, POLLIN, 0}};
    while (!quit_flag) {
        while (XPending(d)) {
            XEvent e;
            XNextEvent(d, &e);         /* Xlib's IO error handler ends the program if X goes away */
            if (e.type == MappingNotify) {
                if (e.xmapping.request != MappingPointer) { XRefreshKeyboardMapping(&e.xmapping); load_keys(d); write_status(); }
                continue;
            }
            if (e.type == Expose) {
                if (e.xexpose.window == cadmenu_window() && e.xexpose.count == 0) cadmenu_paint(d);
                continue;
            }
            if (e.type == PropertyNotify) {
                if (e.xproperty.atom == net_active && e.xproperty.window == root) {
                    Window w = active_window(d);
                    if (w && w != cadmenu_window()) last_active = w;
                }
                continue;
            }
            if (xkb_ev >= 0 && e.type == xkb_ev) { XkbRefreshKeyboardMapping((XkbMapNotifyEvent *)&e); load_keys(d); write_status(); continue; }
            XGenericEventCookie *ck = &e.xcookie;
            if (ck->type != GenericEvent || ck->extension != opcode || !XGetEventData(d, ck)) continue;
            int evtype = ck->evtype;
            if (evtype == XI_HierarchyChanged) {       /* a keyboard came or went */
                XFreeEventData(d, ck);
                load_keys(d);
                continue;
            }
            XIRawEvent *re = ck->data;
            int code = re->detail;
            unsigned long when = re->time;
            int repeat = (re->flags & XIKeyRepeat) != 0;
            XFreeEventData(d, ck);
            if (evtype == XI_RawButtonPress || evtype == XI_RawButtonRelease) {
                tap_button(code, evtype == XI_RawButtonPress);
                if (cadmenu_up()) {
                    int row = cadmenu_button(d, code, evtype == XI_RawButtonPress);
                    if (row) { cad_row(d, row); write_status(); }
                }
                continue;
            }
            if (evtype == XI_RawKeyPress) {
                /* Ctrl+Alt+Del first: not subject to enabled / exclude (an emergency key) */
                if (code > 0 && code < 256 && is_del[code]) {
                    char km[32];
                    XQueryKeymap(d, km);
                    if (cad_press(code, km, repeat)) {
                        cad_last_time = when;
                        if (!cfg.cad_enabled) n_cad_off++;
                        else cad_show(d, when, 1);
                        write_status();
                    }
                } else cad_press(code, NULL, repeat);
                if (cadmenu_up() && !repeat) {
                    int row = cadmenu_key(d, code);
                    if (row) cad_row(d, row);
                    write_status();            /* the selection may have moved */
                }
                int oh = 0;
                if (code > 0 && code < 256 && is_super[code] && !sdown[code]) oh = other_held(d, code);
                tap_press(code, when, oh);
                continue;
            }
            if (evtype != XI_RawKeyRelease) continue;
            cad_release(code);
            int r = tap_release(code, when);
            if (r == TAP_NONE) continue;
            n_seen++;
            if (r == TAP_SPOILED) n_spoiled++;
            else if (r == TAP_LONG) n_long++;
            else if (!cfg.enabled) n_off++;
            else if (active_excluded(d)) n_excluded++;
            else if (resident_locked()) note("tap ignored (session locked)");
            else if (fire()) n_fired++;
            else n_failed++;
            note("tap %s (seen %ld fired %ld spoiled %ld long %ld excluded %ld failed %ld)",
                 r == TAP_FIRE ? "alone" : r == TAP_SPOILED ? "spoiled" : "too long",
                 n_seen, n_fired, n_spoiled, n_long, n_excluded, n_failed);
            write_status();
        }
        if (quit_flag) break;
        XFlush(d);
        /* asleep until an event, except: the fallback menu is re-raised every 250 ms while up, and
         * a SHOW is re-sent 1.5 s after "Restart the Ctrl+Alt+Del window" */
        int tmo = cadmenu_up() ? 250 : -1;
        if (cad_resend_at) { long left = cad_resend_at - mono_ms(); if (left < 0) left = 0; if (tmo < 0 || left < tmo) tmo = (int)left; }
        if (wait_delay > 0) {
            fprintf(stderr, "nfua-keys: test: waiting %ld ms before poll()\n", wait_delay);
            struct timespec ts = {wait_delay / 1000, (wait_delay % 1000) * 1000000L};
            nanosleep(&ts, NULL);
        }
        int pr = poll(pf, ino >= 0 ? 3 : 2, tmo);
        if (pr > 0 && (pf[1].revents & POLLIN)) { char b[64]; while (read(sig_pipe[0], b, sizeof b) > 0) {} }
        if (ino >= 0 && pr > 0 && (pf[2].revents & POLLIN)) {
            lock_watch_drain(&g_lockwatch, g_cfg_wd, g_cfg_base, &g_cfg_dirty);
        }
        if (g_cfg_dirty) { g_cfg_dirty = 0; load_settings(); write_status(); }
        if (cadmenu_up()) {
            if (resident_locked()) { cadmenu_close(d); write_status(); }
            else cadmenu_raise(d);
        }
        if (cad_resend_at && mono_ms() >= cad_resend_at) {
            cad_resend_at = 0;
            n_cad_resend++;
            cad_show(d, cad_last_time, 0);     /* no second fallback: the next press opens the menu again */
            write_status();
        }
        if (pr <= 0) continue;                 /* a signal, or a timer */
        if (pf[0].revents & (POLLERR | POLLHUP)) break;
    }
    lock_watch_close(&g_lockwatch);
    if (ino >= 0) close(ino);
    unlink(status_path);
    cadmenu_close(d);
    XCloseDisplay(d);
    return 0;
}
#endif
