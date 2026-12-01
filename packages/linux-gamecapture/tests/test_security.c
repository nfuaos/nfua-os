#define _GNU_SOURCE

#include "ipc_client.h"
#include "protocol.h"

#include <assert.h>
#include <dlfcn.h>
#include <errno.h>
#include <poll.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vulkan/vk_layer.h>

static int cmd_negotiate(const char *layer_path)
{
    void *h = dlopen(layer_path, RTLD_NOW);
    if (!h) {
        fprintf(stderr, "dlopen(%s) failed: %s\n", layer_path, dlerror());
        return 2;
    }

    PFN_vkNegotiateLoaderLayerInterfaceVersion fn_gc =
        (PFN_vkNegotiateLoaderLayerInterfaceVersion)dlsym(h, "GameCapture_Negotiate");
    PFN_vkNegotiateLoaderLayerInterfaceVersion fn_vk =
        (PFN_vkNegotiateLoaderLayerInterfaceVersion)dlsym(h, "vkNegotiateLoaderLayerInterfaceVersion");
    if (!fn_gc || !fn_vk) {
        fprintf(stderr, "dlsym negotiate symbols failed\n");
        dlclose(h);
        return 3;
    }

    VkNegotiateLayerInterface nli1 = {
        .sType = LAYER_NEGOTIATE_INTERFACE_STRUCT,
        .loaderLayerInterfaceVersion = 2,
    };
    VkResult rc1 = fn_gc(&nli1);

    VkNegotiateLayerInterface nli2 = {
        .sType = LAYER_NEGOTIATE_INTERFACE_STRUCT,
        .loaderLayerInterfaceVersion = 2,
    };
    VkResult rc2 = fn_vk(&nli2);
    dlclose(h);

    if (rc1 != rc2) {
        fprintf(stderr, "mismatch between GameCapture_Negotiate (%d) and vkNegotiate (%d)\n", rc1, rc2);
        return 4;
    }
    if (rc1 == VK_ERROR_INITIALIZATION_FAILED) {
        return 10;
    }
    if (rc1 == VK_SUCCESS) {
        return 0;
    }
    return 5;
}

static int cmd_uid_dir(void)
{
    char out[sizeof(((struct sockaddr_un *)0)->sun_path)];
    if (gc_get_socket_path(out, sizeof(out))) {
        fprintf(stderr, "ERROR: gc_get_socket_path unexpectedly accepted dir with foreign uid: %s\n", out);
        return 1;
    }
    return 0;
}

static int cmd_client_connect(bool expect_capture)
{
    gc_ipc_ensure_started();
    gc_ipc_update_swapchain(0x1234, 1280, 720, true);
    for (int i = 0; i < 40; ++i) {
        if (expect_capture && gc_ipc_want_capture()) {
            return 0;
        }
        usleep(25000);
    }
    return expect_capture ? 1 : 0;
}

static void run_peercred_case(const char *self_bin, const char *mock_so,
                              const char *env_key, const char *env_val,
                              bool expect_accept)
{
    char tmpl[] = "/tmp/gc-peercred-XXXXXX";
    char *rt = mkdtemp(tmpl);
    assert(rt != NULL);
    assert(chmod(rt, 0700) == 0);

    char sockpath[sizeof(((struct sockaddr_un *)0)->sun_path)];
    assert(gc_validate_runtime_socket_path(rt, sockpath, sizeof(sockpath)));

    int srv = socket(AF_LOCAL, SOCK_STREAM | SOCK_CLOEXEC, 0);
    assert(srv >= 0);
    struct sockaddr_un addr = {0};
    addr.sun_family = AF_LOCAL;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", sockpath);
    socklen_t len = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + strlen(addr.sun_path) + 1);
    mode_t old_umask = umask(0177);
    assert(bind(srv, (const struct sockaddr *)&addr, len) == 0);
    umask(old_umask);
    assert(chmod(sockpath, 0600) == 0);
    assert(listen(srv, 4) == 0);

    pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        close(srv);
        setenv("XDG_RUNTIME_DIR", rt, 1);
        if (mock_so && env_key && env_val) {
            setenv("LD_PRELOAD", mock_so, 1);
            setenv(env_key, env_val, 1);
        } else {
            unsetenv("LD_PRELOAD");
            unsetenv("GC_TEST_PEERCRED_UID");
            unsetenv("GC_TEST_PEERCRED_FAIL");
        }
        execl(self_bin, self_bin,
              expect_accept ? "--client-connect-accept" : "--client-connect-reject",
              NULL);
        _exit(127);
    }

    struct pollfd pfd = {.fd = srv, .events = POLLIN};
    assert(poll(&pfd, 1, 3000) == 1);
    int cfd = accept4(srv, NULL, NULL, SOCK_CLOEXEC);
    assert(cfd >= 0);

    struct pollfd cpfd = {.fd = cfd, .events = POLLIN | POLLHUP | POLLERR};
    assert(poll(&cpfd, 1, 2000) == 1);

    uint8_t buf[GC_CLIENT_INFO_SIZE];
    ssize_t n = recv(cfd, buf, sizeof(buf), 0);
    if (expect_accept) {
        assert(n == GC_CLIENT_INFO_SIZE);
        assert(buf[0] == GC_MSG_CLIENT_INFO);
        struct gc_control_msg ctrl = {.type = GC_MSG_CONTROL, .capturing = 1};
        assert(write(cfd, &ctrl, sizeof(ctrl)) == (ssize_t)sizeof(ctrl));
    } else {
        // Client must immediately close socket on SO_PEERCRED failure without sending info
        assert(n == 0);
    }

    int status = 0;
    waitpid(pid, &status, 0);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    close(cfd);
    close(srv);
    unlink(sockpath);
    rmdir(rt);
}

int main(int argc, char **argv)
{
    if (argc >= 3 && !strcmp(argv[1], "--negotiate")) {
        return cmd_negotiate(argv[2]);
    }
    if (argc >= 2 && !strcmp(argv[1], "--uid-dir")) {
        return cmd_uid_dir();
    }
    if (argc >= 2 && !strcmp(argv[1], "--client-connect-accept")) {
        return cmd_client_connect(true);
    }
    if (argc >= 2 && !strcmp(argv[1], "--client-connect-reject")) {
        return cmd_client_connect(false);
    }
    if (argc >= 3 && !strcmp(argv[1], "--client-peercred")) {
        const char *mock_so = argv[2];
        run_peercred_case(argv[0], NULL, NULL, NULL, true);
        run_peercred_case(argv[0], mock_so, "GC_TEST_PEERCRED_UID", "65534", false);
        run_peercred_case(argv[0], mock_so, "GC_TEST_PEERCRED_FAIL", "1", false);
        printf("test_security --client-peercred: ALL PASSED\n");
        return 0;
    }

    fprintf(stderr, "usage: %s --negotiate <so> | --uid-dir | --client-peercred <mock_so>\n", argv[0]);
    return 2;
}
