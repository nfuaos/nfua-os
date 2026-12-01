/* nfua-search: the Win+S launcher.  Sends TOGGLE (SHOW with --show, QUERY <text> with --query)
 * to the resident flyout over its unix socket ($XDG_RUNTIME_DIR/nfua-search-flyout-<uid>.sock, or
 * $NFUA_SEARCH_FLYOUT_SOCKET) and exits; when no flyout answers it execs `python3 run.py`, which
 * becomes the flyout daemon and opens it.
 * Build: cc -O2 -o ~/.local/bin/nfua-search client.c   (install.py does it)
 * Only these command lines reach the flyout: none / --toggle (TOGGLE), --show (SHOW), --query TEXT...
 * (QUERY). --daemon, --quit, --stats, --help / -h and the settings words --keys [--json], --get KEY,
 * --set KEY VALUE, --status go to run.py, which checks them again (never the flyout). Anything else is a usage error: exit 2, a message, NOTHING is sent to the flyout and no
 * run.py starts (2026-11-26: `nfua-search --keys` toggled the flyout on the real screen). */
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

/* $NFUA_SEARCH_<key> (empty counts as unset) */
static const char *env(const char *key) {
    char name[64];
    snprintf(name, sizeof name, "NFUA_SEARCH_%s", key);
    const char *v = getenv(name);
    return v && *v ? v : NULL;
}

/* send CMD to the flyout at PATH; 1 when it answered OK */
static int ask(const char *path, const char *cmd) {
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s", path);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    int ok = 0;
    if (fd >= 0 && connect(fd, (struct sockaddr *)&a, sizeof a) == 0 &&
        write(fd, cmd, strlen(cmd)) == (ssize_t)strlen(cmd)) {
        struct pollfd p = {.fd = fd, .events = POLLIN};
        char buf[16];
        if (poll(&p, 1, 2500) > 0 && read(fd, buf, sizeof buf) >= 2 && buf[0] == 'O' && buf[1] == 'K')
            ok = 1;
    }
    if (fd >= 0) close(fd);
    return ok;
}

#ifndef RUN_PY
#define RUN_PY "run.py"   /* install.py always passes -DRUN_PY="<this folder>/run.py" */
#endif

static int usage(const char *what, const char *arg) {
    fprintf(stderr, "nfua-search: %s %s (see nfua-search --help)\n", what, arg);
    return 2;
}

static int is(const char *a, const char *b) { return strcmp(a, b) == 0; }

int main(int argc, char **argv) {
    char cmd[512] = "TOGGLE\n";
    const char *mode = "--toggle";
    const char *py0 = env("RUN");
    const char *runpy = py0 && *py0 ? py0 : RUN_PY;
    if (argc > 1 && (is(argv[1], "--help") || is(argv[1], "-h") || is(argv[1], "--keys") ||
                     is(argv[1], "--get") || is(argv[1], "--set") || is(argv[1], "--status"))) {
        /* run.py prints them (and checks the rest of the line); never the flyout */
        char *args[8] = {"python3", (char *)runpy};
        int n = 2;
        for (int i = 1; i < argc && n < 7; i++) args[n++] = argv[i];
        if (argc > 6) return usage("too many arguments after", argv[1]);
        args[n] = NULL;
        execvp("python3", args);
        perror("nfua-search: python3");
        return 1;
    }
    if (argc > 1 && !is(argv[1], "--query")) {      /* every other mode takes nothing after it */
        static const char *known[] = {"--toggle", "--show", "--daemon", "--quit", "--stats", NULL};
        int ok = 0;
        for (int k = 0; known[k]; k++) ok |= is(argv[1], known[k]);
        if (!ok) return usage(argv[1][0] == '-' ? "unknown option" : "unexpected argument", argv[1]);
        if (argc > 2) return usage(argv[2][0] == '-' ? "unknown option" : "unexpected argument", argv[2]);
    }
    if (argc > 1 && is(argv[1], "--toggle")) {
        /* the default: TOGGLE */
    } else if (argc > 1 && is(argv[1], "--show")) {
        strcpy(cmd, "SHOW\n");
        mode = "--show";
    } else if (argc > 1 && is(argv[1], "--query")) {    /* everything after it is the text (may be empty) */
        size_t n = (size_t)snprintf(cmd, sizeof cmd - 2, "QUERY ");
        for (int i = 2; i < argc && n < sizeof cmd - 3; i++)
            n += (size_t)snprintf(cmd + n, sizeof cmd - 2 - n, "%s%s", i > 2 ? " " : "", argv[i]);
        if (n > sizeof cmd - 2) n = sizeof cmd - 2;
        cmd[n] = '\n';
        cmd[n + 1] = 0;
        mode = "--query";
    } else if (argc > 1 && (strcmp(argv[1], "--quit") == 0 || strcmp(argv[1], "--stats") == 0 ||
                            strcmp(argv[1], "--daemon") == 0)) {
        execvp("python3", (char *[]){"python3", (char *)runpy, argv[1], NULL});
        perror("nfua-search: python3");
        return 1;
    }
    const char *rt = env("RUNTIME_DIR");
    if (!rt) rt = getenv("XDG_RUNTIME_DIR");
    if (!rt || !*rt) rt = "/tmp";
    const char *srv = env("FLYOUT_SOCKET");
    char path[sizeof ((struct sockaddr_un *)0)->sun_path];
    if (srv) {
        if (ask(srv, cmd)) return 0;
    } else {
        snprintf(path, sizeof path, "%s/nfua-search-flyout-%u.sock", rt, (unsigned)getuid());
        if (ask(path, cmd)) return 0;
    }
    const char *py = env("RUN");
    if (strcmp(mode, "--query") == 0) {
        char *args[64] = {"python3", (char *)(py && *py ? py : RUN_PY), "--query"};
        int n = 3;
        for (int i = 2; i < argc && n < 62; i++) args[n++] = argv[i];
        args[n] = NULL;
        execvp("python3", args);
    } else {
        execlp("python3", "python3", py && *py ? py : RUN_PY, mode, (char *)NULL);
    }
    perror("nfua-search: python3");
    return 1;
}
