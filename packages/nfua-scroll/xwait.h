/* xwait.h: wait for the X display at a start, never a crash or a core (2026-11-26).
 *
 * The C form of nfua_common.x11.wait_for_display / require_display (library 0.2.38), for the small
 * Xlib residents. A resident started while X is slow (sign-in) or restarting tries XOpenDisplay every
 * 0.25 s until the server answers or $NFUA_DISPLAY_WAIT seconds run out (default 8; 0 = one try).
 * Nothing is added once the display answers: the connection of the first good try is the program's
 * own, so a normal start costs exactly what it did before. No wait at all (trying again cannot help)
 * when DISPLAY is not set, is not a display name, or, inside a test harness ($NFUA_HARNESS set),
 * names a display below :100 (the real screens and the login screen's are never tried from a test).
 *
 *   xwait_open(secs, why, n, &fatal, stop)   one bounded wait: the display, or NULL + the reason
 *   xwait_start(app, tries, pause)           the start path of a resident (see below)
 *
 * xwait_start: when the wait fails, one line on stderr naming the program and the display, then
 *   - $<tries> (default 5) further waits, $<pause> seconds apart (default 2: the taskbar launcher's
 *     numbers), and after the last one a give-up line and exit 0, so neither systemd's
 *     Restart=on-failure nor anything else takes it for a crash or starts it in a loop;
 *   - with $<tries> = 0, or when no retry can help: exit 75 (EX_TEMPFAIL, "try again later") at once,
 *     for an outside restarter.
 * Library candidate: these few lines as a C header shipped with nfua_common (each C repo has a copy).
 */
#ifndef XWAIT_H
#define XWAIT_H
#include <X11/Xlib.h>
#include <ctype.h>
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define XWAIT_EX_TEMPFAIL 75
#define XWAIT_DEFAULT_SECS 8.0
#define XWAIT_FIRST_TEST_DISPLAY 100
#define XWAIT_FN static __attribute__((unused))      /* a program may use only part of this file */

XWAIT_FN double xwait_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

/* seconds (>= 0) from an environment variable; DEF when it is unset, empty or not a number */
XWAIT_FN double xwait_env_seconds(const char *name, double def)
{
    const char *v = getenv(name);
    if (!v || !*v) return def;
    char *end;
    errno = 0;
    double s = strtod(v, &end);
    if (errno || end == v || *end) return def;
    return s < 0 ? 0 : s > 86400 ? 86400 : s;
}

XWAIT_FN int xwait_env_count(const char *name, int def)
{
    const char *v = getenv(name);
    if (!v || !*v) return def;
    char *end;
    long n = strtol(v, &end, 10);
    if (end == v || *end || n < 0) return def;
    return n > 1000 ? 1000 : (int)n;
}

XWAIT_FN void xwait_sleep(double s, volatile sig_atomic_t *stop)
{
    if (s <= 0) return;
    struct timespec ts = { (time_t)s, (long)((s - (time_t)s) * 1e9) };
    while (nanosleep(&ts, &ts) < 0 && errno == EINTR && !(stop && *stop)) {}
}

/* why a wait cannot help (1, reason in WHY), else 0 */
XWAIT_FN int xwait_fatal(char *why, size_t n)
{
    const char *name = getenv("DISPLAY");
    if (!name || !*name) { snprintf(why, n, "no DISPLAY"); return 1; }
    if (name[0] == '/') return 0;                            /* a socket path: tried as it is */
    const char *c = strrchr(name, ':');
    if (!c || !isdigit((unsigned char)c[1]) || (c > name && c[-1] == ':')) {
        snprintf(why, n, "cannot read DISPLAY %.200s", name);
        return 1;
    }
    const char *h = getenv("NFUA_HARNESS");
    if (h && *h && atoi(c + 1) < XWAIT_FIRST_TEST_DISPLAY) {
        snprintf(why, n, "a test never connects to %.200s (only :%d and up)", name, XWAIT_FIRST_TEST_DISPLAY);
        return 1;
    }
    return 0;
}

/* One bounded wait for $DISPLAY: tries XOpenDisplay until it answers or SECS run out (0 = one try),
 * 0.25 s apart. NULL when it never answered (WHY says why; *FATAL = 1 when no retry can help).
 * STOP (may be NULL): a flag a signal handler sets; the wait then ends at once. */
XWAIT_FN Display *xwait_open(double secs, char *why, size_t n, int *fatal, volatile sig_atomic_t *stop)
{
    *fatal = xwait_fatal(why, n);
    if (*fatal) return NULL;
    double end = xwait_now() + secs;
    int tries = 0;
    for (;;) {
        Display *d = XOpenDisplay(NULL);
        tries++;
        if (d) return d;
        double left = end - xwait_now();
        if (left <= 0 || (stop && *stop)) break;
        xwait_sleep(left < 0.25 ? left : 0.25, stop);
        if (stop && *stop) break;
    }
    snprintf(why, n, "%d connection attempt%s, none accepted", tries, tries == 1 ? "" : "s");
    return NULL;
}

/* The start path of a resident: the display, or the program ends here (see the top of the file).
 * TRIES_ENV / PAUSE_ENV: the program's own variable names (NFUA_<APP>_DISPLAY_TRIES / _PAUSE). */
XWAIT_FN Display *xwait_start(const char *app, const char *tries_env, const char *pause_env)
{
    double secs = xwait_env_seconds("NFUA_DISPLAY_WAIT", XWAIT_DEFAULT_SECS);
    int tries = xwait_env_count(tries_env, 5);
    double pause = xwait_env_seconds(pause_env, 2.0);
    const char *name = getenv("DISPLAY");
    char why[300];
    for (int n = 0;; n++) {
        int fatal;
        Display *d = xwait_open(secs, why, sizeof why, &fatal, NULL);
        if (d) {
            if (n) fprintf(stderr, "%s: display %s answered at try %d\n", app, name, n + 1);
            return d;
        }
        if (fatal) {
            fprintf(stderr, "%s: no X display (%s); exit %d\n", app, why, XWAIT_EX_TEMPFAIL);
            exit(XWAIT_EX_TEMPFAIL);
        }
        if (tries == 0) {
            fprintf(stderr, "%s: no X display %s after %g s (%s); exit %d so it can be started again\n",
                    app, name, secs, why, XWAIT_EX_TEMPFAIL);
            exit(XWAIT_EX_TEMPFAIL);
        }
        if (n >= tries) {
            fprintf(stderr, "%s: no X display %s after %g s (%s); %d tries in a row, giving up (exit 0, no restart)\n",
                    app, name, secs, why, n + 1);
            exit(0);
        }
        fprintf(stderr, "%s: no X display %s after %g s (%s); try %d of %d in %g s\n",
                app, name, secs, why, n + 2, tries + 1, pause);
        xwait_sleep(pause, NULL);
    }
}
#endif
