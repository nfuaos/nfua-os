/*
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#define _GNU_SOURCE

#include "ipc_client.h"
#include "log.h"
#include "proc_info.h"
#include "protocol.h"

#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <stdalign.h>
#include <stdatomic.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/inotify.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

static struct {
    pthread_mutex_t mutex;
    pthread_t thread;
    pid_t start_pid;
    bool started;
    bool quit;
    int eventfd;
    int connfd;

    bool info_dirty;
    struct gc_client_info cinfo;

    bool no_modifiers;
    bool linear;
    bool map_host;
    uint8_t device_uuid[16];
} ipc = {
    .mutex = PTHREAD_MUTEX_INITIALIZER,
    .eventfd = -1,
    .connfd = -1,
};

static atomic_bool g_want_capture = false;
static atomic_uint_least32_t g_control_gen = 1;
static atomic_uint_least64_t g_frame_interval_ns = 0;

static void wakeup_thread_locked(void)
{
    if (ipc.eventfd >= 0) {
        uint64_t val = 1;
        ssize_t r = write(ipc.eventfd, &val, sizeof(val));
        (void)r;
    }
}

static int try_connect_socket(void)
{
    char sockpath[sizeof(((struct sockaddr_un *)0)->sun_path)];
    if (!gc_get_socket_path(sockpath, sizeof(sockpath))) {
        return -1;
    }

    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_LOCAL;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", sockpath);

    int sock = socket(PF_LOCAL, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (sock < 0) {
        return -1;
    }

    socklen_t addrlen = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + strlen(addr.sun_path) + 1);
    if (connect(sock, (const struct sockaddr *)&addr, addrlen) == -1) {
        close(sock);
        return -1;
    }

    struct ucred cred = {0};
    socklen_t cred_len = sizeof(cred);
    if (getsockopt(sock, SOL_SOCKET, SO_PEERCRED, &cred, &cred_len) != 0 ||
        cred_len != sizeof(cred) ||
        cred.uid != geteuid()) {
        gc_log("Rejected IPC server (SO_PEERCRED uid mismatch)");
        close(sock);
        return -1;
    }

    return sock;
}

static bool send_client_info_fd(int fd, const struct gc_client_info *info)
{
    struct msghdr msg = {0};
    struct iovec io = {
        .iov_base = (void *)info,
        .iov_len = sizeof(*info),
    };
    msg.msg_iov = &io;
    msg.msg_iovlen = 1;

    ssize_t sent = sendmsg(fd, &msg, MSG_NOSIGNAL);
    if (sent < 0) {
        gc_log("send_client_info error: %s", strerror(errno));
        return false;
    }
    return sent == (ssize_t)sizeof(*info);
}

static void handle_control_msg(const struct gc_control_msg *ctrl)
{
    if (ctrl->type != GC_MSG_CONTROL) {
        return;
    }

    pthread_mutex_lock(&ipc.mutex);
    ipc.no_modifiers = (ctrl->no_modifiers == 1);
    ipc.linear = (ctrl->linear == 1);
    ipc.map_host = (ctrl->map_host == 1);
    memcpy(ipc.device_uuid, ctrl->device_uuid, 16);
    pthread_mutex_unlock(&ipc.mutex);

    atomic_store_explicit(&g_frame_interval_ns,
                          (ctrl->capturing == 1) ? ctrl->frame_interval_ns : 0,
                          memory_order_release);
    atomic_store_explicit(&g_want_capture, ctrl->capturing == 1, memory_order_release);
    atomic_fetch_add_explicit(&g_control_gen, 1, memory_order_acq_rel);
}

static int setup_runtime_inotify(void)
{
    char dir_buf[sizeof(((struct sockaddr_un *)0)->sun_path)];
    if (!gc_validate_runtime_dir(getenv("XDG_RUNTIME_DIR"), dir_buf, sizeof(dir_buf))) {
        return -1;
    }
    int ifd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    if (ifd < 0) {
        return -1;
    }
    int wd = inotify_add_watch(ifd, dir_buf, IN_CREATE | IN_MOVED_TO | IN_ATTRIB);
    if (wd < 0) {
        close(ifd);
        return -1;
    }
    return ifd;
}

static bool drain_inotify_for_socket(int ifd, bool *watch_lost)
{
    alignas(struct inotify_event) char buf[4096];
    bool socket_event = false;
    *watch_lost = false;

    for (;;) {
        ssize_t n = read(ifd, buf, sizeof(buf));
        if (n <= 0) {
            break;
        }
        const char *p = buf;
        while (p < buf + n) {
            const struct inotify_event *ev = (const struct inotify_event *)p;
            if (ev->mask & IN_IGNORED) {
                *watch_lost = true;
            }
            if (ev->mask & IN_Q_OVERFLOW) {
                socket_event = true;
            }
            if (ev->len > 0 && strcmp(ev->name, GC_SOCKET_FILENAME) == 0) {
                socket_event = true;
            }
            p += sizeof(struct inotify_event) + ev->len;
        }
    }
    return socket_event;
}

static int wait_for_socket_or_quit(int efd)
{
    int ifd = setup_runtime_inotify();
    int fd = try_connect_socket();
    if (fd >= 0) {
        if (ifd >= 0) close(ifd);
        return fd;
    }

    for (;;) {
        pthread_mutex_lock(&ipc.mutex);
        bool should_quit = ipc.quit;
        pthread_mutex_unlock(&ipc.mutex);
        if (should_quit) {
            break;
        }

        struct pollfd pfds[2] = {
            {.fd = efd, .events = POLLIN},
            {.fd = ifd, .events = POLLIN},
        };
        nfds_t nfds = (ifd >= 0) ? 2 : 1;
        int pr = poll(pfds, nfds, -1);
        if (pr < 0) {
            if (errno == EINTR) continue;
            break;
        }

        if (pfds[0].revents & POLLIN) {
            uint64_t val;
            ssize_t r = read(efd, &val, sizeof(val));
            (void)r;
            pthread_mutex_lock(&ipc.mutex);
            should_quit = ipc.quit;
            pthread_mutex_unlock(&ipc.mutex);
            if (should_quit) {
                break;
            }
            if (ifd < 0) {
                ifd = setup_runtime_inotify();
                fd = try_connect_socket();
                if (fd >= 0) {
                    break;
                }
            }
        }

        if (ifd >= 0 && (pfds[1].revents & (POLLIN | POLLERR | POLLHUP))) {
            bool watch_lost = false;
            bool sock_ev = drain_inotify_for_socket(ifd, &watch_lost);
            if (sock_ev) {
                fd = try_connect_socket();
                if (fd >= 0) {
                    break;
                }
            }
            if (watch_lost) {
                close(ifd);
                ifd = setup_runtime_inotify();
                fd = try_connect_socket();
                if (fd >= 0) {
                    break;
                }
            }
        }
    }

    if (ifd >= 0) {
        close(ifd);
    }
    return fd;
}

static void *ipc_thread_main(void *arg)
{
    (void)arg;

    while (true) {
        pthread_mutex_lock(&ipc.mutex);
        bool should_quit = ipc.quit;
        int fd = ipc.connfd;
        int efd = ipc.eventfd;
        struct gc_client_info cinfo_copy = ipc.cinfo;
        bool info_dirty = ipc.info_dirty;
        pthread_mutex_unlock(&ipc.mutex);

        if (should_quit) {
            break;
        }

        if (fd < 0) {
            fd = wait_for_socket_or_quit(efd);
            if (fd >= 0) {
                pthread_mutex_lock(&ipc.mutex);
                ipc.connfd = fd;
                cinfo_copy = ipc.cinfo;
                ipc.info_dirty = false;
                pthread_mutex_unlock(&ipc.mutex);

                gc_log("Connected to OBS server (exe=%s, winid=0x%x)", cinfo_copy.exe, cinfo_copy.winid);
                send_client_info_fd(fd, &cinfo_copy);
            } else {
                continue;
            }
        } else if (info_dirty) {
            pthread_mutex_lock(&ipc.mutex);
            cinfo_copy = ipc.cinfo;
            ipc.info_dirty = false;
            pthread_mutex_unlock(&ipc.mutex);
            send_client_info_fd(fd, &cinfo_copy);
        }

        struct pollfd pfds[2] = {
            {.fd = efd, .events = POLLIN},
            {.fd = fd, .events = POLLIN},
        };
        int pr = poll(pfds, 2, -1);
        if (pr <= 0) {
            continue;
        }

        if (pfds[0].revents & POLLIN) {
            uint64_t val;
            ssize_t r = read(efd, &val, sizeof(val));
            (void)r;
        }

        if (pfds[1].revents & (POLLIN | POLLERR | POLLHUP)) {
            while (true) {
                struct gc_control_msg ctrl;
                ssize_t n = recv(fd, &ctrl, sizeof(ctrl), 0);
                if (n == (ssize_t)sizeof(ctrl)) {
                    handle_control_msg(&ctrl);
                    continue;
                }
                if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                    break;
                }
                pthread_mutex_lock(&ipc.mutex);
                if (ipc.connfd == fd) {
                    close(ipc.connfd);
                    ipc.connfd = -1;
                }
                pthread_mutex_unlock(&ipc.mutex);
                atomic_store_explicit(&g_frame_interval_ns, 0, memory_order_release);
                atomic_store_explicit(&g_want_capture, false, memory_order_release);
                atomic_fetch_add_explicit(&g_control_gen, 1, memory_order_acq_rel);
                gc_log("Disconnected from OBS server");
                break;
            }
        }
    }

    pthread_mutex_lock(&ipc.mutex);
    if (ipc.connfd >= 0) {
        close(ipc.connfd);
        ipc.connfd = -1;
    }
    if (ipc.eventfd >= 0) {
        close(ipc.eventfd);
        ipc.eventfd = -1;
    }
    pthread_mutex_unlock(&ipc.mutex);
    return NULL;
}

__attribute__((destructor))
static void gc_ipc_shutdown(void)
{
    pthread_mutex_lock(&ipc.mutex);
    if (!ipc.started || ipc.start_pid != getpid()) {
        pthread_mutex_unlock(&ipc.mutex);
        return;
    }
    ipc.quit = true;
    wakeup_thread_locked();
    pthread_t t = ipc.thread;
    ipc.started = false;
    pthread_mutex_unlock(&ipc.mutex);

    pthread_join(t, NULL);
}

void gc_ipc_ensure_started(void)
{
    pthread_mutex_lock(&ipc.mutex);
    if (ipc.started && ipc.start_pid == getpid()) {
        pthread_mutex_unlock(&ipc.mutex);
        return;
    }

    if (ipc.started && ipc.start_pid != getpid()) {
        // Post-fork child process: reset stale descriptors without joining parent's thread
        ipc.connfd = -1;
        ipc.eventfd = -1;
        ipc.started = false;
        ipc.quit = false;
        atomic_store_explicit(&g_want_capture, false, memory_order_release);
    }

    ipc.eventfd = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
    if (ipc.eventfd < 0) {
        pthread_mutex_unlock(&ipc.mutex);
        return;
    }

    ipc.quit = false;
    ipc.cinfo.type = GC_MSG_CLIENT_INFO;
    gc_get_pid_exe(0, ipc.cinfo.exe, sizeof(ipc.cinfo.exe));

    if (pthread_create(&ipc.thread, NULL, ipc_thread_main, NULL) == 0) {
        ipc.started = true;
        ipc.start_pid = getpid();
    } else {
        close(ipc.eventfd);
        ipc.eventfd = -1;
    }
    pthread_mutex_unlock(&ipc.mutex);
}

void gc_ipc_update_swapchain(uint32_t winid, uint32_t width, uint32_t height, bool active)
{
    pthread_mutex_lock(&ipc.mutex);
    uint8_t new_active = active ? 1 : 0;
    bool changed = (ipc.cinfo.has_swapchain != new_active ||
                    ipc.cinfo.winid != winid ||
                    ipc.cinfo.width != width ||
                    ipc.cinfo.height != height);
    if (changed) {
        ipc.cinfo.type = GC_MSG_CLIENT_INFO;
        ipc.cinfo.has_swapchain = new_active;
        ipc.cinfo.winid = winid;
        ipc.cinfo.width = width;
        ipc.cinfo.height = height;
        if (ipc.cinfo.exe[0] == '\0') {
            gc_get_pid_exe(0, ipc.cinfo.exe, sizeof(ipc.cinfo.exe));
        }
        ipc.info_dirty = true;
        wakeup_thread_locked();
    }
    pthread_mutex_unlock(&ipc.mutex);
}

bool gc_ipc_want_capture(void)
{
    return atomic_load_explicit(&g_want_capture, memory_order_acquire);
}

uint64_t gc_ipc_frame_interval_ns(void)
{
    return atomic_load_explicit(&g_frame_interval_ns, memory_order_acquire);
}

uint32_t gc_ipc_control_gen(void)
{
    return atomic_load_explicit(&g_control_gen, memory_order_acquire);
}

void gc_ipc_get_alloc_flags(bool *no_modifiers, bool *linear, bool *map_host,
                            uint8_t device_uuid[16], uint32_t *gen_out)
{
    pthread_mutex_lock(&ipc.mutex);
    if (no_modifiers) *no_modifiers = ipc.no_modifiers;
    if (linear) *linear = ipc.linear;
    if (map_host) *map_host = ipc.map_host;
    if (device_uuid) memcpy(device_uuid, ipc.device_uuid, 16);
    pthread_mutex_unlock(&ipc.mutex);

    if (gen_out) {
        *gen_out = gc_ipc_control_gen();
    }
}

bool gc_ipc_compare_device_uuid(const uint8_t uuid[16])
{
    pthread_mutex_lock(&ipc.mutex);
    bool eq = (memcmp(ipc.device_uuid, uuid, 16) == 0);
    pthread_mutex_unlock(&ipc.mutex);
    return eq;
}

bool gc_ipc_send_shtex(int width, int height, int format,
                       const int strides[4], const int offsets[4],
                       uint64_t modifier, uint32_t winid,
                       bool flip, uint32_t color_space,
                       int nfd, const int fds[4])
{
    if (nfd <= 0 || nfd > 4) {
        return false;
    }

    pthread_mutex_lock(&ipc.mutex);
    int fd = ipc.connfd;
    if (fd < 0) {
        pthread_mutex_unlock(&ipc.mutex);
        return false;
    }

    struct gc_texture_msg td;
    memset(&td, 0, sizeof(td));
    td.type = GC_MSG_TEXTURE;
    td.nfd = (uint8_t)nfd;
    td.flip = flip ? 1 : 0;
    td.width = width;
    td.height = height;
    td.format = format;
    memcpy(td.strides, strides, sizeof(int) * (size_t)nfd);
    memcpy(td.offsets, offsets, sizeof(int) * (size_t)nfd);
    td.modifier = modifier;
    td.winid = winid;
    td.color_space = color_space;

    struct msghdr msg = {0};
    struct iovec io = {
        .iov_base = &td,
        .iov_len = sizeof(td),
    };
    msg.msg_iov = &io;
    msg.msg_iovlen = 1;

    char cmsg_buf[CMSG_SPACE(sizeof(int) * 4)];
    memset(cmsg_buf, 0, sizeof(cmsg_buf));
    msg.msg_control = cmsg_buf;
    msg.msg_controllen = CMSG_SPACE(sizeof(int) * (size_t)nfd);
    struct cmsghdr *cmsg = CMSG_FIRSTHDR(&msg);
    cmsg->cmsg_level = SOL_SOCKET;
    cmsg->cmsg_type = SCM_RIGHTS;
    cmsg->cmsg_len = CMSG_LEN(sizeof(int) * (size_t)nfd);
    memcpy(CMSG_DATA(cmsg), fds, sizeof(int) * (size_t)nfd);

    ssize_t sent = sendmsg(fd, &msg, MSG_NOSIGNAL);
    pthread_mutex_unlock(&ipc.mutex);

    if (sent < 0) {
        gc_log("sendmsg texture error: %s", strerror(errno));
        return false;
    }
    return sent == (ssize_t)sizeof(td);
}
