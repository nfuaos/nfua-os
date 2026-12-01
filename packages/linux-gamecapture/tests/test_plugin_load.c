#define _GNU_SOURCE

#include "protocol.h"

#include <assert.h>
#include <errno.h>
#include <obs.h>
#include <poll.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

static int connect_client_socket(const char *sockpath)
{
    int fd = socket(AF_LOCAL, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) {
        return -1;
    }
    struct sockaddr_un addr = {0};
    addr.sun_family = AF_LOCAL;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", sockpath);
    socklen_t addrlen = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + strlen(addr.sun_path) + 1);
    if (connect(fd, (const struct sockaddr *)&addr, addrlen) != 0) {
        close(fd);
        return -1;
    }
    return fd;
}

static bool wait_for_socket(const char *sockpath, int timeout_ms)
{
    for (int elapsed = 0; elapsed < timeout_ms; elapsed += 20) {
        struct stat st;
        if (lstat(sockpath, &st) == 0 && S_ISSOCK(st.st_mode)) {
            return true;
        }
        usleep(20000);
    }
    return false;
}

static bool wait_for_eof(int fd, int timeout_ms)
{
    struct pollfd pfd = {.fd = fd, .events = POLLIN | POLLHUP | POLLERR};
    int pr = poll(&pfd, 1, timeout_ms);
    if (pr <= 0) {
        return false;
    }
    char buf[16];
    ssize_t n = recv(fd, buf, sizeof(buf), MSG_DONTWAIT);
    return n == 0;
}

int main(int argc, char **argv)
{
    bool reject_peercred = false;
    const char *plugin_path = "./build/linux-gamecapture.so";
    const char *data_path = "./data";

    int pos = 0;
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--reject-peercred")) {
            reject_peercred = true;
        } else if (pos == 0) {
            plugin_path = argv[i];
            ++pos;
        } else if (pos == 1) {
            data_path = argv[i];
            ++pos;
        }
    }

    char sockpath[sizeof(((struct sockaddr_un *)0)->sun_path)];
    assert(gc_get_socket_path(sockpath, sizeof(sockpath)));
    assert(sockpath[0] == '/');

    assert(obs_startup("en-US", NULL, NULL));

    obs_module_t *mod = NULL;
    int rc = obs_open_module(&mod, plugin_path, data_path);
    if (rc != MODULE_SUCCESS || !mod) {
        fprintf(stderr, "obs_open_module failed: rc=%d path=%s\n", rc, plugin_path);
        obs_shutdown();
        return 1;
    }

    if (!obs_init_module(mod)) {
        fprintf(stderr, "obs_init_module failed for %s\n", plugin_path);
        obs_shutdown();
        return 1;
    }

    assert(wait_for_socket(sockpath, 2000));
    struct stat sock_st;
    assert(lstat(sockpath, &sock_st) == 0);
    assert(S_ISSOCK(sock_st.st_mode));
    assert((sock_st.st_mode & 0777) == 0600);

    if (reject_peercred) {
        int cfd = connect_client_socket(sockpath);
        assert(cfd >= 0);
        assert(wait_for_eof(cfd, 1500));
        close(cfd);
        obs_shutdown();
        printf("test_plugin_load --reject-peercred: PASSED (%s)\n", plugin_path);
        return 0;
    }

    const char *id = NULL;
    bool found_gc = false;
    bool found_legacy = false;
    for (size_t i = 0; obs_enum_input_types(i, &id); ++i) {
        if (!strcmp(id, "gamecapture-source")) found_gc = true;
        if (!strcmp(id, "vkcapture-source")) found_legacy = true;
    }
    assert(found_gc);
    assert(found_legacy);

    obs_source_t *src = obs_source_create_private("gamecapture-source", "test-gc", NULL);
    assert(src != NULL);

    obs_properties_t *props = obs_source_properties(src);
    assert(props != NULL);
    assert(obs_properties_get(props, "capture_mode") != NULL);
    assert(obs_properties_get(props, "window_spec") != NULL);
    assert(obs_properties_get(props, "match_priority") != NULL);
    assert(obs_properties_get(props, "allow_xcomposite_fallback") != NULL);
    assert(obs_properties_get(props, "show_cursor") != NULL);
    assert(obs_properties_get(props, "allow_transparency") != NULL);
    obs_properties_destroy(props);

    // Verify 64-client cap (GC_MAX_CLIENTS == 64)
    int clients[GC_MAX_CLIENTS];
    for (int i = 0; i < GC_MAX_CLIENTS; ++i) {
        clients[i] = connect_client_socket(sockpath);
        assert(clients[i] >= 0);
        struct gc_client_info info = {
            .type = GC_MSG_CLIENT_INFO,
            .has_swapchain = 0,
        };
        snprintf(info.exe, sizeof(info.exe), "cap_client_%d", i);
        assert(send(clients[i], &info, sizeof(info), 0) == (ssize_t)sizeof(info));
    }
    // Wait briefly to ensure server processed all 64 accepts before checking cap
    usleep(100000);
    for (int i = 0; i < GC_MAX_CLIENTS; ++i) {
        assert(!wait_for_eof(clients[i], 0));
    }

    int extra = connect_client_socket(sockpath);
    assert(extra >= 0);
    assert(wait_for_eof(extra, 1500));
    close(extra);

    // Closing one slot frees capacity for a new client
    close(clients[0]);
    clients[0] = -1;
    usleep(100000);
    clients[0] = connect_client_socket(sockpath);
    assert(clients[0] >= 0);
    struct gc_client_info info0 = {.type = GC_MSG_CLIENT_INFO};
    snprintf(info0.exe, sizeof(info0.exe), "cap_replacement");
    assert(send(clients[0], &info0, sizeof(info0), 0) == (ssize_t)sizeof(info0));
    assert(!wait_for_eof(clients[0], 100));

    for (int i = 0; i < GC_MAX_CLIENTS; ++i) {
        if (clients[i] >= 0) {
            close(clients[i]);
        }
    }

    obs_source_release(src);
    obs_shutdown();

    // Server cleans up socket on unload
    assert(lstat(sockpath, &sock_st) != 0 && errno == ENOENT);
    printf("test_plugin_load: PASSED (%s)\n", plugin_path);
    return 0;
}
