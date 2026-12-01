#define _GNU_SOURCE

#include "protocol.h"

#include <xcb/xcb.h>
#include <assert.h>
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
#include <vulkan/vulkan.h>
#include <vulkan/vulkan_xcb.h>

static int start_mock_server(char *sockpath_out, size_t sockpath_sz)
{
    assert(gc_get_socket_path(sockpath_out, sockpath_sz));
    struct stat st;
    if (lstat(sockpath_out, &st) == 0) {
        assert(S_ISSOCK(st.st_mode));
        assert(unlink(sockpath_out) == 0);
    }

    struct sockaddr_un addr = {0};
    addr.sun_family = AF_LOCAL;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", sockpath_out);

    int fd = socket(PF_LOCAL, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    assert(fd >= 0);
    socklen_t len = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + strlen(addr.sun_path) + 1);
    mode_t old_umask = umask(0177);
    int rc = bind(fd, (const struct sockaddr *)&addr, len);
    umask(old_umask);
    assert(rc == 0);
    assert(chmod(sockpath_out, 0600) == 0);
    assert(lstat(sockpath_out, &st) == 0 && S_ISSOCK(st.st_mode) && (st.st_mode & 0777) == 0600);
    rc = listen(fd, 4);
    assert(rc == 0);
    return fd;
}

static int run_vulkan_client(void)
{
    xcb_connection_t *xcb = xcb_connect(NULL, NULL);
    if (!xcb || xcb_connection_has_error(xcb)) {
        fprintf(stderr, "client: xcb_connect failed\n");
        return 2;
    }
    const xcb_setup_t *setup = xcb_get_setup(xcb);
    xcb_screen_t *screen = xcb_setup_roots_iterator(setup).data;
    xcb_window_t win = xcb_generate_id(xcb);
    uint32_t vals[] = {1};
    xcb_create_window(xcb, XCB_COPY_FROM_PARENT, win, screen->root,
                      0, 0, 256, 256, 0, XCB_WINDOW_CLASS_INPUT_OUTPUT,
                      screen->root_visual, XCB_CW_OVERRIDE_REDIRECT, vals);
    xcb_map_window(xcb, win);
    xcb_flush(xcb);

    const char *inst_exts[] = {
        VK_KHR_SURFACE_EXTENSION_NAME,
        VK_KHR_XCB_SURFACE_EXTENSION_NAME,
    };
    VkApplicationInfo app = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .apiVersion = VK_API_VERSION_1_1,
    };
    VkInstanceCreateInfo ici = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
        .pApplicationInfo = &app,
        .enabledExtensionCount = 2,
        .ppEnabledExtensionNames = inst_exts,
    };
    VkInstance inst = VK_NULL_HANDLE;
    if (vkCreateInstance(&ici, NULL, &inst) != VK_SUCCESS) {
        fprintf(stderr, "client: vkCreateInstance failed\n");
        return 3;
    }

    VkXcbSurfaceCreateInfoKHR sci = {
        .sType = VK_STRUCTURE_TYPE_XCB_SURFACE_CREATE_INFO_KHR,
        .connection = xcb,
        .window = win,
    };
    VkSurfaceKHR surf = VK_NULL_HANDLE;
    if (vkCreateXcbSurfaceKHR(inst, &sci, NULL, &surf) != VK_SUCCESS) {
        fprintf(stderr, "client: vkCreateXcbSurfaceKHR failed\n");
        return 4;
    }

    uint32_t pcount = 0;
    vkEnumeratePhysicalDevices(inst, &pcount, NULL);
    assert(pcount > 0);
    VkPhysicalDevice phys[8];
    if (pcount > 8) pcount = 8;
    vkEnumeratePhysicalDevices(inst, &pcount, phys);
    VkPhysicalDevice phy = phys[0];

    uint32_t qfc = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(phy, &qfc, NULL);
    VkQueueFamilyProperties qfp[16];
    if (qfc > 16) qfc = 16;
    vkGetPhysicalDeviceQueueFamilyProperties(phy, &qfc, qfp);
    uint32_t qfi = 0;
    for (uint32_t i = 0; i < qfc; ++i) {
        VkBool32 sup = VK_FALSE;
        vkGetPhysicalDeviceSurfaceSupportKHR(phy, i, surf, &sup);
        if (sup && (qfp[i].queueFlags & VK_QUEUE_GRAPHICS_BIT)) {
            qfi = i;
            break;
        }
    }

    float prio = 1.0f;
    VkDeviceQueueCreateInfo qci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
        .queueFamilyIndex = qfi,
        .queueCount = 1,
        .pQueuePriorities = &prio,
    };
    const char *dev_exts[] = {VK_KHR_SWAPCHAIN_EXTENSION_NAME};
    VkDeviceCreateInfo dci = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
        .queueCreateInfoCount = 1,
        .pQueueCreateInfos = &qci,
        .enabledExtensionCount = 1,
        .ppEnabledExtensionNames = dev_exts,
    };
    VkDevice dev = VK_NULL_HANDLE;
    if (vkCreateDevice(phy, &dci, NULL, &dev) != VK_SUCCESS) {
        fprintf(stderr, "client: vkCreateDevice failed\n");
        return 5;
    }

    VkQueue queue = VK_NULL_HANDLE;
    vkGetDeviceQueue(dev, qfi, 0, &queue);

    VkSurfaceCapabilitiesKHR caps;
    vkGetPhysicalDeviceSurfaceCapabilitiesKHR(phy, surf, &caps);
    uint32_t fcount = 0;
    vkGetPhysicalDeviceSurfaceFormatsKHR(phy, surf, &fcount, NULL);
    VkSurfaceFormatKHR fmts[16];
    if (fcount > 16) fcount = 16;
    vkGetPhysicalDeviceSurfaceFormatsKHR(phy, surf, &fcount, fmts);

    VkSwapchainCreateInfoKHR swci = {
        .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
        .surface = surf,
        .minImageCount = caps.minImageCount < 2 ? 2 : caps.minImageCount,
        .imageFormat = fmts[0].format,
        .imageColorSpace = fmts[0].colorSpace,
        .imageExtent = {256, 256},
        .imageArrayLayers = 1,
        .imageUsage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT,
        .imageSharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .preTransform = caps.currentTransform,
        .compositeAlpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR,
        .presentMode = VK_PRESENT_MODE_FIFO_KHR,
        .clipped = VK_TRUE,
    };
    VkSwapchainKHR sc = VK_NULL_HANDLE;
    if (vkCreateSwapchainKHR(dev, &swci, NULL, &sc) != VK_SUCCESS) {
        fprintf(stderr, "client: vkCreateSwapchainKHR failed\n");
        return 6;
    }

    uint32_t icount = 0;
    vkGetSwapchainImagesKHR(dev, sc, &icount, NULL);
    VkImage imgs[8];
    if (icount > 8) icount = 8;
    vkGetSwapchainImagesKHR(dev, sc, &icount, imgs);

    VkCommandPoolCreateInfo cpci = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .queueFamilyIndex = qfi,
    };
    VkCommandPool pool = VK_NULL_HANDLE;
    vkCreateCommandPool(dev, &cpci, NULL, &pool);

    VkCommandBuffer cmd = VK_NULL_HANDLE;
    VkCommandBufferAllocateInfo cbai = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool = pool,
        .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
        .commandBufferCount = 1,
    };
    vkAllocateCommandBuffers(dev, &cbai, &cmd);

    VkSemaphoreCreateInfo semci = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    VkSemaphore img_sem = VK_NULL_HANDLE;
    VkSemaphore rnd_sem = VK_NULL_HANDLE;
    vkCreateSemaphore(dev, &semci, NULL, &img_sem);
    vkCreateSemaphore(dev, &semci, NULL, &rnd_sem);

    for (int frame = 0; frame < 60; ++frame) {
        uint32_t idx = 0;
        if (vkAcquireNextImageKHR(dev, sc, ~0ull, img_sem, VK_NULL_HANDLE, &idx) != VK_SUCCESS) {
            break;
        }

        vkResetCommandPool(dev, pool, 0);
        VkCommandBufferBeginInfo bi = {
            .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
            .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
        };
        vkBeginCommandBuffer(cmd, &bi);
        VkImageMemoryBarrier mb = {
            .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
            .oldLayout = VK_IMAGE_LAYOUT_UNDEFINED,
            .newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,
            .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .image = imgs[idx],
            .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1},
        };
        vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                             VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,
                             0, 0, NULL, 0, NULL, 1, &mb);
        vkEndCommandBuffer(cmd);

        VkPipelineStageFlags stage = VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT;
        VkSubmitInfo si = {
            .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
            .waitSemaphoreCount = 1,
            .pWaitSemaphores = &img_sem,
            .pWaitDstStageMask = &stage,
            .commandBufferCount = 1,
            .pCommandBuffers = &cmd,
            .signalSemaphoreCount = 1,
            .pSignalSemaphores = &rnd_sem,
        };
        vkQueueSubmit(queue, 1, &si, VK_NULL_HANDLE);

        VkPresentInfoKHR pi = {
            .sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
            .waitSemaphoreCount = 1,
            .pWaitSemaphores = &rnd_sem,
            .swapchainCount = 1,
            .pSwapchains = &sc,
            .pImageIndices = &idx,
        };
        vkQueuePresentKHR(queue, &pi);
        vkQueueWaitIdle(queue);
        usleep(15000);
    }

    vkDeviceWaitIdle(dev);
    vkDestroySemaphore(dev, rnd_sem, NULL);
    vkDestroySemaphore(dev, img_sem, NULL);
    vkDestroyCommandPool(dev, pool, NULL);
    vkDestroySwapchainKHR(dev, sc, NULL);
    vkDestroyDevice(dev, NULL);
    vkDestroySurfaceKHR(inst, surf, NULL);
    vkDestroyInstance(inst, NULL);
    xcb_destroy_window(xcb, win);
    xcb_disconnect(xcb);
    return 0;
}

#include <time.h>

static int64_t now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static int accept_for_pid(int srv, pid_t target_pid, int timeout_ms)
{
    int64_t deadline = now_ms() + timeout_ms;
    for (;;) {
        int64_t rem = deadline - now_ms();
        if (rem <= 0) return -1;
        struct pollfd pfd = {.fd = srv, .events = POLLIN};
        int pr = poll(&pfd, 1, (int)(rem > 50 ? 50 : rem));
        if (pr < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (pr == 0) continue;
        int cfd = accept4(srv, NULL, NULL, SOCK_CLOEXEC);
        if (cfd < 0) continue;
        struct ucred cred = {0};
        socklen_t clen = sizeof(cred);
        if (getsockopt(cfd, SOL_SOCKET, SO_PEERCRED, &cred, &clen) == 0 &&
            cred.pid == target_pid) {
            return cfd;
        }
        // Ignore unrelated running Vulkan apps on the host desktop
        close(cfd);
    }
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "--client")) {
        return run_vulkan_client();
    }

    char sockpath[sizeof(((struct sockaddr_un *)0)->sun_path)];
    int srv = start_mock_server(sockpath, sizeof(sockpath));
    pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        close(srv);
        // Ensure NO OBS_VKCAPTURE env var is set
        unsetenv("OBS_VKCAPTURE");
        unsetenv("DISABLE_GAME_CAPTURE");
        execl(argv[0], argv[0], "--client", NULL);
        _exit(127);
    }

    int cfd = accept_for_pid(srv, pid, 5000);
    assert(cfd >= 0);

    struct gc_client_info cinfo = {0};
    ssize_t n = recv(cfd, &cinfo, sizeof(cinfo), 0);
    assert(n == GC_CLIENT_INFO_SIZE);
    assert(cinfo.type == GC_MSG_CLIENT_INFO);
    assert(cinfo.has_swapchain == 1);
    assert(cinfo.winid != 0);
    assert(cinfo.width == 256 && cinfo.height == 256);
    assert(cinfo.exe[0] != '\0');
    printf("test_vklayer: got client_info exe=%s winid=0x%x %ux%u\n",
           cinfo.exe, cinfo.winid, cinfo.width, cinfo.height);

    struct gc_control_msg ctrl = {
        .type = GC_MSG_CONTROL,
        .capturing = 1,
    };
    ssize_t wr = write(cfd, &ctrl, sizeof(ctrl));
    assert(wr == sizeof(ctrl));

    uint8_t rbuf[GC_CLIENT_INFO_SIZE];
    char cmsg_buf[CMSG_SPACE(sizeof(int)) * 4];
    bool got_texture = false;
    for (int attempt = 0; attempt < 20 && !got_texture; ++attempt) {
        struct pollfd cp = {.fd = cfd, .events = POLLIN};
        if (poll(&cp, 1, 2000) <= 0) break;

        struct iovec io = {.iov_base = rbuf, .iov_len = sizeof(rbuf)};
        struct msghdr msg = {
            .msg_iov = &io,
            .msg_iovlen = 1,
            .msg_control = cmsg_buf,
            .msg_controllen = sizeof(cmsg_buf),
        };
        ssize_t rn = recvmsg(cfd, &msg, 0);
        if (rn == GC_TEXTURE_MSG_SIZE && rbuf[0] == GC_MSG_TEXTURE) {
            struct gc_texture_msg td;
            memcpy(&td, rbuf, sizeof(td));
            struct cmsghdr *cm = CMSG_FIRSTHDR(&msg);
            assert(cm && cm->cmsg_level == SOL_SOCKET && cm->cmsg_type == SCM_RIGHTS);
            size_t nfd = (cm->cmsg_len - sizeof(struct cmsghdr)) / sizeof(int);
            assert(nfd == td.nfd && td.nfd >= 1);
            int *fds = (int *)CMSG_DATA(cm);
            for (size_t k = 0; k < nfd; ++k) {
                assert(fds[k] >= 0);
                close(fds[k]);
            }
            assert(td.width == 256 && td.height == 256);
            printf("test_vklayer: got texture msg %dx%d nfd=%d mod=%llu\n",
                   td.width, td.height, td.nfd, (unsigned long long)td.modifier);
            got_texture = true;
        }
    }
    assert(got_texture);

    ctrl.capturing = 0;
    wr = write(cfd, &ctrl, sizeof(ctrl));
    assert(wr == sizeof(ctrl));

    int status = 0;
    waitpid(pid, &status, 0);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    close(cfd);
    close(srv);
    unlink(sockpath);

    // Verify DISABLE_GAME_CAPTURE=1 skips connection completely
    srv = start_mock_server(sockpath, sizeof(sockpath));
    pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        close(srv);
        setenv("DISABLE_GAME_CAPTURE", "1", 1);
        execl(argv[0], argv[0], "--client", NULL);
        _exit(127);
    }
    int dcfd = accept_for_pid(srv, pid, 500);
    assert(dcfd < 0);
    waitpid(pid, &status, 0);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    close(srv);
    unlink(sockpath);

    // Verify lazy inotify connection: start client BEFORE socket exists, then create socket
    assert(gc_get_socket_path(sockpath, sizeof(sockpath)));
    unlink(sockpath);
    pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        unsetenv("OBS_VKCAPTURE");
        unsetenv("DISABLE_GAME_CAPTURE");
        execl(argv[0], argv[0], "--client", NULL);
        _exit(127);
    }
    usleep(200000);
    srv = start_mock_server(sockpath, sizeof(sockpath));
    cfd = accept_for_pid(srv, pid, 2000);
    assert(cfd >= 0);
    memset(&cinfo, 0, sizeof(cinfo));
    assert(recv(cfd, &cinfo, sizeof(cinfo), 0) == GC_CLIENT_INFO_SIZE);
    assert(cinfo.has_swapchain == 1);
    struct gc_control_msg ctrl_paced = {
        .type = GC_MSG_CONTROL,
        .capturing = 1,
        .frame_interval_ns = UINT64_C(100000000),
    };
    assert(write(cfd, &ctrl_paced, sizeof(ctrl_paced)) == (ssize_t)sizeof(ctrl_paced));
    int tex_count = 0;
    for (int attempt = 0; attempt < 20; ++attempt) {
        struct pollfd cp = {.fd = cfd, .events = POLLIN};
        if (poll(&cp, 1, 200) <= 0) continue;
        struct iovec io = {.iov_base = rbuf, .iov_len = sizeof(rbuf)};
        struct msghdr msg = {
            .msg_iov = &io,
            .msg_iovlen = 1,
            .msg_control = cmsg_buf,
            .msg_controllen = sizeof(cmsg_buf),
        };
        ssize_t rn = recvmsg(cfd, &msg, 0);
        if (rn == GC_TEXTURE_MSG_SIZE && rbuf[0] == GC_MSG_TEXTURE) {
            struct cmsghdr *cm = CMSG_FIRSTHDR(&msg);
            if (cm && cm->cmsg_level == SOL_SOCKET && cm->cmsg_type == SCM_RIGHTS) {
                size_t nfd = (cm->cmsg_len - sizeof(struct cmsghdr)) / sizeof(int);
                int *fds = (int *)CMSG_DATA(cm);
                for (size_t k = 0; k < nfd; ++k) close(fds[k]);
            }
            tex_count++;
            break;
        }
    }
    assert(tex_count >= 1);
    ctrl_paced.capturing = 0;
    assert(write(cfd, &ctrl_paced, sizeof(ctrl_paced)) == (ssize_t)sizeof(ctrl_paced));
    waitpid(pid, &status, 0);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    close(cfd);
    close(srv);
    unlink(sockpath);

    printf("test_vklayer: ALL PASSED\n");
    return 0;
}
