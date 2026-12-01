/* nfua-actioncenter: the Meta+A launcher.  Sends TOGGLE (or SHOW with --show) to the
 * resident daemon over its unix socket ($XDG_RUNTIME_DIR/nfua-actioncenter-<uid>.sock, or $NFUA_AC_SERVER)
 * and exits; when no daemon answers it execs `python3 run.py`, which becomes the daemon and opens the panel.
 * Other options (--status, --get KEY, --set KEY VALUE, --keys [--json], --stats, --quit, --restart,
 * --daemon, --help) are passed on to run.py unchanged; any other argument is an error (exit 2) and
 * never opens the panel.  This is the one command other apps call.
 * Build (install.sh does this): cc -O2 -DRUN_PY='"<repo>/run.py"' -o ~/.local/bin/nfua-actioncenter client.c
 * (the folder is resolved at install: install.sh builds it from the repo it runs in)
 * NFUA_AC_RUN overrides the run.py path at run time (tests). */
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#ifndef RUN_PY
#define RUN_PY ""                  /* not built by install.sh: NFUA_AC_RUN must be set */
#endif

static const char *PASS[] = {"--status", "--get", "--set", "--do", "--keys", "--stats", "--quit", "--restart",
                              "--daemon", "--toggle-dnd", "--toggle-focus-assist", "--help", "-h", NULL};

static const char *run_py(void) {
    const char *py = getenv("NFUA_AC_RUN");
    if (py && *py) return py;
    if (!*RUN_PY) {
        fprintf(stderr, "nfua-actioncenter: built without -DRUN_PY and NFUA_AC_RUN is not set\n");
        exit(1);
    }
    return RUN_PY;
}

int main(int argc, char **argv) {
    if (argc > 1 && strcmp(argv[1], "--show") && strcmp(argv[1], "--toggle")) {
        for (const char **p = PASS; *p; p++)
            if (strcmp(argv[1], *p) == 0) {
                char **v = calloc(argc + 2, sizeof *v);
                v[0] = "python3";
                v[1] = (char *)run_py();
                for (int i = 1; i < argc; i++) v[i + 1] = argv[i];
                execvp("python3", v);
                perror("nfua-actioncenter: python3");
                return 1;
            }
        fprintf(stderr, "nfua-actioncenter: unknown option '%s' (use --toggle, --show, --status, "
                        "--get KEY, --set KEY VALUE, --keys, --stats, --quit, --restart, --help)\n", argv[1]);
        return 2;
    }
    if (argc > 2) {
        fprintf(stderr, "nfua-actioncenter: %s takes no arguments\n", argv[1]);
        return 2;
    }
    int show = argc > 1 && strcmp(argv[1], "--show") == 0;
    const char *cmd = show ? "SHOW\n" : "TOGGLE\n";
    const char *rt = getenv("XDG_RUNTIME_DIR");
    const char *srv = getenv("NFUA_AC_SERVER");
    static const char *NAMES[] = {"nfua-actioncenter", NULL};
    for (int i = 0; NAMES[i]; i++) {
        struct sockaddr_un a = {.sun_family = AF_UNIX};
        if (srv && *srv) {
            if (i) break;                  /* an explicit socket: that one only */
            snprintf(a.sun_path, sizeof a.sun_path, "%s", srv);
        } else
            snprintf(a.sun_path, sizeof a.sun_path, "%s/%s-%u.sock", rt && *rt ? rt : "/tmp", NAMES[i],
                     (unsigned)getuid());
        int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        if (fd >= 0 && connect(fd, (struct sockaddr *)&a, sizeof a) == 0 &&
            write(fd, cmd, strlen(cmd)) == (ssize_t)strlen(cmd)) {
            struct pollfd p = {.fd = fd, .events = POLLIN};
            char buf[16];
            if (poll(&p, 1, 2500) > 0 && read(fd, buf, sizeof buf) >= 2 && buf[0] == 'O' && buf[1] == 'K')
                return 0;
        }
        if (fd >= 0) close(fd);
    }
    execlp("python3", "python3", run_py(), show ? "--show" : "--toggle", (char *)NULL);
    perror("nfua-actioncenter: python3");
    return 1;
}
