/* Fast Unix-socket volume-key dispatcher for nfua-osd (Perf P1-3).
 * Sends `KEY up|down|mute` to the resident OSD daemon without spawning Python or wpctl;
 * falls back cleanly to execv(python3, run.py, ...) for cold start or any other subcommand.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/un.h>
#include <unistd.h>

#ifndef RUN_PY
#error "RUN_PY must be defined"
#endif

static int resolve_socket_path(char *buf, size_t cap) {
    const char *rt = getenv("XDG_RUNTIME_DIR");
    if (!rt || !rt[0])
        rt = "/tmp";
    const char *srv = getenv("NFUA_OSD_SERVER");
    int n;
    if (srv && srv[0]) {
        if (srv[0] == '/')
            n = snprintf(buf, cap, "%s", srv);
        else
            n = snprintf(buf, cap, "%s/%s.sock", rt, srv);
    } else {
        n = snprintf(buf, cap, "%s/nfua-osd-%u.sock", rt, (unsigned)getuid());
    }
    return (n > 0 && (size_t)n < cap) ? 0 : -1;
}

static int connect_unix_socket(const char *path) {
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;

    int dfd = -1;
    size_t plen = strlen(path);
    if (plen < sizeof(addr.sun_path)) {
        memcpy(addr.sun_path, path, plen + 1);
    } else {
        const char *slash = strrchr(path, '/');
        if (!slash || slash == path)
            return -1;
        size_t dlen = (size_t)(slash - path);
        char dir[PATH_MAX];
        if (dlen >= sizeof(dir))
            return -1;
        memcpy(dir, path, dlen);
        dir[dlen] = '\0';
        dfd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (dfd < 0)
            return -1;
        int n = snprintf(addr.sun_path, sizeof(addr.sun_path), "/proc/self/fd/%d/%s", dfd, slash + 1);
        if (n <= 0 || (size_t)n >= sizeof(addr.sun_path)) {
            close(dfd);
            return -1;
        }
    }

    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) {
        if (dfd >= 0)
            close(dfd);
        return -1;
    }

    struct timeval tv = {.tv_sec = 2, .tv_usec = 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));

    int rc = connect(fd, (const struct sockaddr *)&addr, sizeof(addr));
    int saved_errno = errno;
    if (dfd >= 0)
        close(dfd);
    if (rc < 0) {
        errno = saved_errno;
        close(fd);
        return -1;
    }

    struct ucred cred;
    socklen_t clen = sizeof(cred);
    if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &clen) < 0 || cred.uid != getuid()) {
        close(fd);
        return -1;
    }
    return fd;
}

static int try_socket_key(const char *action) {
    char sock_path[PATH_MAX];
    if (resolve_socket_path(sock_path, sizeof(sock_path)) < 0)
        return -1;

    int fd = connect_unix_socket(sock_path);
    if (fd < 0)
        return -1;

    char msg[32];
    int mlen = snprintf(msg, sizeof(msg), "KEY %s\n", action);
    if (mlen <= 0 || (size_t)mlen >= sizeof(msg)) {
        close(fd);
        return -1;
    }

    ssize_t off = 0;
    while (off < mlen) {
        ssize_t w = send(fd, msg + off, (size_t)(mlen - off), MSG_NOSIGNAL);
        if (w <= 0) {
            if (w < 0 && errno == EINTR)
                continue;
            close(fd);
            return -1;
        }
        off += w;
    }

    char reply[128];
    size_t rlen = 0;
    while (rlen + 1 < sizeof(reply)) {
        ssize_t r = recv(fd, reply + rlen, sizeof(reply) - 1 - rlen, 0);
        if (r < 0 && errno == EINTR)
            continue;
        if (r <= 0)
            break;
        rlen += (size_t)r;
        if (memchr(reply, '\n', rlen) != NULL)
            break;
    }
    close(fd);
    reply[rlen] = '\0';

    if (strncmp(reply, "OK", 2) == 0 || strncmp(reply, "OFF", 3) == 0)
        return 0;
    return -1;
}

int main(int argc, char **argv) {
    if (argc == 3 && strcmp(argv[1], "volume") == 0 &&
        (strcmp(argv[2], "up") == 0 || strcmp(argv[2], "down") == 0 || strcmp(argv[2], "mute") == 0)) {
        if (try_socket_key(argv[2]) == 0)
            return 0;
    }

#ifdef NFUA_COMMON_DIR
    setenv("NFUA_COMMON", NFUA_COMMON_DIR, 0);
#endif

    char **nargv = calloc((size_t)argc + 2, sizeof(char *));
    if (!nargv) {
        perror("nfua-osd");
        return 1;
    }
    nargv[0] = "/usr/bin/python3";
    nargv[1] = RUN_PY;
    for (int i = 1; i < argc; i++)
        nargv[i + 1] = argv[i];
    nargv[argc + 1] = NULL;

    execv("/usr/bin/python3", nargv);
    perror("nfua-osd: execv python3");
    free(nargv);
    return 1;
}
