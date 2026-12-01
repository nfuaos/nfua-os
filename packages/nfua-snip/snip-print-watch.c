/* snip-print-watch - start Snip on Print from any app.
 *
 * A desktop Print shortcut is an X11 key grab, and X never delivers it
 * while another app holds the keyboard: an open right-click menu, a game, a VM or
 * remote-desktop window. XInput2 *raw* key events still reach a client listening on
 * the root window during such grabs, so this daemon listens for RawKeyPress of any
 * key that carries the Print keysym and starts ~/.local/bin/snip.
 *
 * If a desktop shortcut starts Snip too, Snip's lock keeps one and the other exits
 * at once (before importing Qt). Only key events are selected, so it costs nothing
 * while idle (blocked in XNextEvent).
 *
 * The XInput2 dev headers aren't installed, so the few stable ABI pieces are
 * declared here and libXi.so.6 is linked directly:
 *   gcc -O2 -Wall -o snip-print-watch snip-print-watch.c -lX11 -l:libXi.so.6
 */
#define _GNU_SOURCE
#include <X11/Xlib.h>
#include <X11/keysym.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

/* from X11/extensions/XI2.h and XInput2.h */
#define XIAllMasterDevices 1
#define XI_RawKeyPress 13
#define XI_RawKeyRelease 14
typedef struct { int deviceid; int mask_len; unsigned char *mask; } XIEventMask;
typedef struct {               /* leading fields of XIRawEvent */
    int type; unsigned long serial; Bool send_event; Display *display;
    int extension; int evtype; Time time; int deviceid; int sourceid; int detail;
} XIRawEventHead;
extern int XISelectEvents(Display *, Window, XIEventMask *, int);
extern Status XIQueryVersion(Display *, int *, int *);

static unsigned char is_print[256], down[256];

static void load_print_keys(Display *d)
{
    int lo, hi, per;
    XDisplayKeycodes(d, &lo, &hi);
    KeySym *map = XGetKeyboardMapping(d, (KeyCode)lo, hi - lo + 1, &per);
    memset(is_print, 0, sizeof is_print);
    for (int k = lo; k <= hi && k < 256; k++)
        for (int i = 0; i < per; i++)
            if (map[(k - lo) * per + i] == XK_Print) is_print[k] = 1;
    XFree(map);
}

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

static char sock_path[108];

/* Hand the press to the resident snip (`snip --daemon`) over its socket: no
 * Python start-up, overlay in a few ms. Waits for its "ok" (= overlay painted).
 * No daemon, or no answer within 3 s: run snip, which works on its own. */
static int ask_daemon(void)
{
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (s < 0) return 0;
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    memcpy(a.sun_path, sock_path, sizeof a.sun_path - 1);
    struct timeval tv = {3, 0};
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    char buf[16] = {0};
    int ok = connect(s, (struct sockaddr *)&a, sizeof a) == 0 &&
             write(s, "snip watcher -\n", 15) == 15 &&
             read(s, buf, sizeof buf - 1) >= 2 && strncmp(buf, "ok", 2) == 0;
    close(s);
    return ok;
}

static void start_snip(const char *snip)
{
    pid_t p = fork();
    if (p == 0) {
        pid_t g = fork();
        if (g == 0) {
            if (ask_daemon()) _exit(0);
            setsid();
            int n = open("/dev/null", O_RDWR);
            if (n >= 0) { dup2(n, 0); dup2(n, 1); dup2(n, 2); if (n > 2) close(n); }
            setenv("SNIP_LAUNCHER", "watcher", 1);
            execl(snip, snip, (char *)NULL);
            _exit(127);
        }
        _exit(0);
    }
    if (p > 0) waitpid(p, NULL, 0);
}

static int parse_bool_word(const char *s, const char *word)
{
    size_t wlen = strlen(word);
    const char *p = s;
    while ((p = strcasestr(p, word)) != NULL) {
        int left_ok = (p == s) || !(isalnum((unsigned char)p[-1]) || p[-1] == '_');
        int right_ok = !p[wlen] || !(isalnum((unsigned char)p[wlen]) || p[wlen] == '_');
        if (left_ok && right_ok) return 1;
        p += wlen;
    }
    return 0;
}

static int dir_has_live_marker(const char *rdir, uid_t uid)
{
    struct stat st_dir;
    if (lstat(rdir, &st_dir) != 0 || !S_ISDIR(st_dir.st_mode) || st_dir.st_uid != uid) return 0;
    DIR *d = opendir(rdir);
    if (!d) return 0;
    int found = 0;
    struct dirent *ent;
    while ((ent = readdir(d)) != NULL) {
        if (strncmp(ent->d_name, "locked-", 7) != 0) continue;
        char *end = NULL;
        errno = 0;
        long pid_l = strtol(ent->d_name + 7, &end, 10);
        if (errno != 0 || !end || *end != '\0' || pid_l <= 0 || pid_l > 2147483647L) continue;
        pid_t pid = (pid_t)pid_l;
        char path[512];
        int pn = snprintf(path, sizeof path, "%s/%s", rdir, ent->d_name);
        if (pn < 0 || (size_t)pn >= sizeof path) continue;
        struct stat st_file;
        if (lstat(path, &st_file) != 0 || !S_ISREG(st_file.st_mode) || st_file.st_uid != uid) continue;
        if (kill(pid, 0) != 0) continue;
        char proc_dir[64], proc_stat[64];
        snprintf(proc_dir, sizeof proc_dir, "/proc/%ld", (long)pid);
        struct stat st_proc;
        if (stat(proc_dir, &st_proc) != 0 || st_proc.st_uid != uid) continue;
        snprintf(proc_stat, sizeof proc_stat, "/proc/%ld/stat", (long)pid);
        int fd = open(proc_stat, O_RDONLY | O_CLOEXEC);
        if (fd < 0) continue;
        char sbuf[1024];
        ssize_t n = read(fd, sbuf, sizeof sbuf - 1);
        close(fd);
        if (n <= 0) continue;
        sbuf[n] = '\0';
        char *rparen = strrchr(sbuf, ')');
        if (!rparen) continue;
        char *q = rparen + 1;
        while (*q == ' ' || *q == '\t') q++;
        if (*q && *q != 'Z' && *q != 'X') { found = 1; break; }
    }
    closedir(d);
    return found;
}

static void session_object_path(char *out, size_t outsz)
{
    const char *sid = getenv("XDG_SESSION_ID");
    const char *prefix = "/org/freedesktop/login1/session/";
    if (!sid || !*sid) {
        snprintf(out, outsz, "%sauto", prefix);
        return;
    }
    size_t pos = (size_t)snprintf(out, outsz, "%s", prefix);
    for (size_t i = 0; sid[i] && pos + 4 < outsz; i++) {
        unsigned char c = (unsigned char)sid[i];
        if (isalnum(c) && isascii(c) && !(i == 0 && isdigit(c))) {
            out[pos++] = (char)c;
        } else {
            pos += (size_t)snprintf(out + pos, outsz - pos, "_%02x", c);
        }
    }
    if (pos < outsz) out[pos] = '\0';
    else out[outsz - 1] = '\0';
}

static int run_cmd_timeout(char *const argv[], char *buf, size_t bufsz, int timeout_ms)
{
    int pfd[2];
    if (pipe2(pfd, O_CLOEXEC) != 0) return -1;
    pid_t pid = fork();
    if (pid < 0) { close(pfd[0]); close(pfd[1]); return -1; }
    if (pid == 0) {
        dup2(pfd[1], STDOUT_FILENO);
        int devnull = open("/dev/null", O_RDWR);
        if (devnull >= 0) {
            dup2(devnull, STDIN_FILENO);
            dup2(devnull, STDERR_FILENO);
            if (devnull > 2) close(devnull);
        }
        close(pfd[0]);
        close(pfd[1]);
        execvp(argv[0], argv);
        _exit(127);
    }
    close(pfd[1]);
    double deadline = now() + timeout_ms / 1000.0;
    size_t total = 0;
    int timed_out = 0;
    for (;;) {
        double rem_ms = (deadline - now()) * 1000.0;
        if (rem_ms <= 0) { timed_out = 1; break; }
        struct pollfd fds = {.fd = pfd[0], .events = POLLIN};
        int pr = poll(&fds, 1, (int)(rem_ms + 0.999));
        if (pr < 0) {
            if (errno == EINTR) continue;
            timed_out = 1;
            break;
        }
        if (pr == 0) { timed_out = 1; break; }
        if (fds.revents & (POLLIN | POLLHUP)) {
            char tmp[256];
            ssize_t r = read(pfd[0], tmp, sizeof tmp);
            if (r == 0) break;
            if (r < 0) {
                if (errno == EINTR) continue;
                break;
            }
            if (total + 1 < bufsz) {
                size_t copy = (size_t)r;
                if (total + copy >= bufsz) copy = bufsz - 1 - total;
                memcpy(buf + total, tmp, copy);
                total += copy;
            }
        } else if (fds.revents & (POLLERR | POLLNVAL)) {
            break;
        }
    }
    close(pfd[0]);
    if (timed_out) kill(pid, SIGKILL);
    int st = 0;
    while (waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    if (timed_out || !WIFEXITED(st) || WEXITSTATUS(st) != 0) return -1;
    buf[total] = '\0';
    return 0;
}

static int parse_locked_hint_output(const char *out)
{
    if (!out) return -1;
    int has_true = parse_bool_word(out, "true");
    int has_false = parse_bool_word(out, "false");
    if (has_true && !has_false) return 1;
    if (has_false && !has_true) return 0;
    return -1;
}

/* Fail-closed session lock check (1 = locked or unknown/error, 0 = definitely unlocked). */
static int session_locked(void)
{
    const char *test_mode = getenv("SNIP_TEST");
    if (test_mode && strcmp(test_mode, "1") == 0) {
        const char *ovr = getenv("SNIP_LOCKED");
        if (ovr && *ovr) {
            if (strcasecmp(ovr, "1") == 0 || strcasecmp(ovr, "true") == 0 ||
                strcasecmp(ovr, "yes") == 0 || strcasecmp(ovr, "locked") == 0) return 1;
            if (strcasecmp(ovr, "0") == 0 || strcasecmp(ovr, "false") == 0 ||
                strcasecmp(ovr, "no") == 0 || strcasecmp(ovr, "unlocked") == 0) return 0;
        }
    }

    uid_t uid = geteuid();
    const char *rt = getenv("XDG_RUNTIME_DIR");
    if (rt && *rt) {
        char d1[512];
        int n = snprintf(d1, sizeof d1, "%s/nfua/lockscreen", rt);
        if (n > 0 && (size_t)n < sizeof d1 && dir_has_live_marker(d1, uid)) return 1;
    }
    char d2[128];
    snprintf(d2, sizeof d2, "/tmp/nfua-lockscreen-%lu", (unsigned long)uid);
    if (dir_has_live_marker(d2, uid)) return 1;

    char obj[256];
    session_object_path(obj, sizeof obj);
    char out[512];
    const char *addr = getenv("NFUA_LOGIND_BUS");
    if (addr && *addr) {
        char *const g_addr[] = {
            "gdbus", "call", "--address", (char *)addr, "--dest", "org.freedesktop.login1",
            "--object-path", obj, "--method", "org.freedesktop.DBus.Properties.Get",
            "org.freedesktop.login1.Session", "LockedHint", NULL
        };
        if (run_cmd_timeout(g_addr, out, sizeof out, 120) == 0) {
            int p = parse_locked_hint_output(out);
            if (p >= 0) return p;
        }
        return 1;
    }

    char *const b_cmd[] = {
        "busctl", "get-property", "org.freedesktop.login1", obj,
        "org.freedesktop.login1.Session", "LockedHint", NULL
    };
    if (run_cmd_timeout(b_cmd, out, sizeof out, 120) == 0) {
        int p = parse_locked_hint_output(out);
        if (p >= 0) return p;
    }

    char *const g_cmd[] = {
        "gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
        "--object-path", obj, "--method", "org.freedesktop.DBus.Properties.Get",
        "org.freedesktop.login1.Session", "LockedHint", NULL
    };
    if (run_cmd_timeout(g_cmd, out, sizeof out, 120) == 0) {
        int p = parse_locked_hint_output(out);
        if (p >= 0) return p;
    }

    return 1;
}

int main(int argc, char **argv)
{
    const char *home = getenv("HOME"), *disp = getenv("DISPLAY");
    /* --which: print the command a Print press starts and exit (no X needed; the package test) */
    int which = argc > 1 && strcmp(argv[1], "--which") == 0;
    int check_locked = argc > 1 && strcmp(argv[1], "--check-locked") == 0;
    if (check_locked) {
        int locked = session_locked();
        printf("%d\n", locked);
        return locked ? 1 : 0;
    }
    if (!home || (!disp && !which)) { fprintf(stderr, "snip-print-watch: need HOME and DISPLAY\n"); return 1; }
    char snip[512], lock[512];
#ifdef SNIP_COMMAND
    snprintf(snip, sizeof snip, "%s", SNIP_COMMAND);       /* the package build (install.py --system) */
#else
    snprintf(snip, sizeof snip, "%s/.local/bin/snip", home);
#endif
    if (getenv("SNIP_BIN")) snprintf(snip, sizeof snip, "%s", getenv("SNIP_BIN"));   /* tests */
    if (which) { printf("%s\n", snip); return 0; }
    const char *rt = getenv("XDG_RUNTIME_DIR");
    /* ":0.0" (XFCE) and plain ":0" are one display: same names as snip.py uses */
    static char dtag[128];
    snprintf(dtag, sizeof dtag, "%s", disp);
    char *colon = strrchr(dtag, ':'), *dot = colon ? strchr(colon, '.') : NULL;
    if (dot) *dot = 0;
    disp = dtag;
    const char *base = rt ? rt : "/tmp";
    int ln = snprintf(lock, sizeof lock, "%s/snip-print-watch%s.lock", base, disp);
    if (ln < 0 || (size_t)ln >= sizeof lock) {
        fprintf(stderr, "snip-print-watch: lock path too long\n");
        return 1;
    }
    int n = snprintf(sock_path, sizeof sock_path, "%s/snip%s.sock", base, disp);
    if (n < 0 || (size_t)n >= sizeof sock_path) {
        fprintf(stderr, "snip-print-watch: socket path too long\n");
        return 1;
    }
    size_t start = strlen(base) + 1;
    if (start < (size_t)n) {
        for (size_t i = start; i < (size_t)n; i++) {
            if (sock_path[i] == '/') sock_path[i] = '_';
        }
    }
    int lfd = open(lock, O_RDWR | O_CREAT | O_CLOEXEC, 0600);   /* one watcher per display */
    if (lfd < 0 || flock(lfd, LOCK_EX | LOCK_NB) != 0) return 0;

    Display *d = XOpenDisplay(NULL);
    if (!d) { fprintf(stderr, "snip-print-watch: cannot open display %s\n", disp); return 1; }
    int opcode, ev, err, major = 2, minor = 2;
    if (!XQueryExtension(d, "XInputExtension", &opcode, &ev, &err) ||
        XIQueryVersion(d, &major, &minor) != Success || major * 10 + minor < 21) {
        fprintf(stderr, "snip-print-watch: XInput 2.1+ needed\n");   /* raw events during grabs */
        return 1;
    }
    unsigned char bits[4] = {0};
    bits[XI_RawKeyPress >> 3] |= 1 << (XI_RawKeyPress & 7);
    bits[XI_RawKeyRelease >> 3] |= 1 << (XI_RawKeyRelease & 7);
    XIEventMask m = {XIAllMasterDevices, sizeof bits, bits};
    XISelectEvents(d, DefaultRootWindow(d), &m, 1);
    XSelectInput(d, DefaultRootWindow(d), 0);
    load_print_keys(d);
    XSync(d, False);

    double last = 0;
    for (;;) {
        XEvent e;
        XNextEvent(d, &e);                   /* exits via Xlib's IO error if X goes away */
        if (e.type == MappingNotify) { XRefreshKeyboardMapping(&e.xmapping); load_print_keys(d); continue; }
        XGenericEventCookie *c = &e.xcookie;
        if (c->type != GenericEvent || c->extension != opcode || !XGetEventData(d, c)) continue;
        int code = ((XIRawEventHead *)c->data)->detail;
        if (code > 0 && code < 256 && is_print[code]) {
            if (c->evtype == XI_RawKeyPress && !down[code]) {
                down[code] = 1;
                if (!session_locked()) {
                    double t = now();
                    if (t - last > 0.08) { last = t; start_snip(snip); }  /* key bounce only: a quick Esc-then-Print must count */
                }
            } else if (c->evtype == XI_RawKeyRelease) {
                down[code] = 0;
            }
        }
        XFreeEventData(d, c);
    }
}
