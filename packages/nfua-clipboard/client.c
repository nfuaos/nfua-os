/* nfua-clipboard: the Meta+V launcher.  Sends SHOW to the resident daemon over its unix
 * socket ($XDG_RUNTIME_DIR/nfua-clipboard-<uid>.sock) and exits; when no daemon answers it
 * execs `python3 run.py` (which becomes the daemon and opens the flyout).
 * Only the bare launch, --show, --toggle, --emoji and --emoji --toggle take that fast path; every other command
 * line (--keys, --status, --get, --set, --daemon, --quit, ...) goes to run.py unchanged, so the launcher
 * answers the same words as run.py and never opens the flyout for them.
 * Build: ./build-client.sh [OUTPUT]  (passes -DRUN_PY from its own folder; a bare cc fails) */
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#ifndef RUN_PY
#error "build with -DRUN_PY=\"<absolute path of run.py>\" (or set NFUA_CLIPBOARD_RUN at run time)"
#endif

/* The command lines of the fast path: none or --show (SHOW), --toggle, --emoji, --emoji --toggle. */
static int fast_path(int argc, char **argv) {
    if (argc == 1)
        return 1;
    if (argc == 2)
        return strcmp(argv[1], "--show") == 0 || strcmp(argv[1], "--toggle") == 0 || strcmp(argv[1], "--emoji") == 0;
    return argc == 3 && strcmp(argv[1], "--emoji") == 0 && strcmp(argv[2], "--toggle") == 0;
}

int main(int argc, char **argv) {
    const char *py = getenv("NFUA_CLIPBOARD_RUN");
    if (!fast_path(argc, argv)) {                    /* run.py's own words: handed over as they are */
        char **av = calloc((size_t)argc + 2, sizeof *av);
        if (!av) {
            perror("nfua-clipboard");
            return 1;
        }
        av[0] = "python3";
        av[1] = (char *)(py && *py ? py : RUN_PY);
        for (int i = 1; i < argc; i++)
            av[i + 1] = argv[i];
        execvp("python3", av);
        perror("nfua-clipboard: python3");
        return 1;
    }
    int emoji = argc > 1 && strcmp(argv[1], "--emoji") == 0;
    int toggle = argc > 1 && (strcmp(argv[1], "--toggle") == 0 || (emoji && argc > 2 && strcmp(argv[2], "--toggle") == 0));
    const char *cmd = emoji ? (toggle ? "EMOJI_TOGGLE\n" : "EMOJI\n") : (toggle ? "TOGGLE\n" : "SHOW\n");
    const char *rt = getenv("XDG_RUNTIME_DIR");
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s/%s-%u.sock", rt && *rt ? rt : "/tmp", "nfua-clipboard",
             (unsigned)getuid());
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd >= 0 && connect(fd, (struct sockaddr *)&a, sizeof a) == 0 &&
        write(fd, cmd, strlen(cmd)) == (ssize_t)strlen(cmd)) {
        struct pollfd p = {.fd = fd, .events = POLLIN};
        char buf[16];
        if (poll(&p, 1, 2500) > 0 && read(fd, buf, sizeof buf) >= 2 && buf[0] == 'O' && buf[1] == 'K') {
            close(fd);
            return 0;
        }
    }
    if (fd >= 0) close(fd);
    if (emoji)
        execlp("python3", "python3", py && *py ? py : RUN_PY, "--emoji", (char *)NULL);
    execlp("python3", "python3", py && *py ? py : RUN_PY, (char *)NULL);
    perror("nfua-clipboard: python3");
    return 1;
}
