/*
 * Copyright (C) 2021 David Rosca
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#define _GNU_SOURCE

#include <EGL/egl.h>
#include <errno.h>
#include <inttypes.h>
#include <linux/dma-buf.h>
#include <obs-module.h>
#include <obs-nix-platform.h>
#include <poll.h>
#include <pthread.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "proc_info.h"
#include "protocol.h"
#include "x11_watch.h"
#include "xcursor.h"

#define VK_COLOR_SPACE_SRGB_NONLINEAR_KHR 0
#define VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT 1000104002
#define VK_COLOR_SPACE_HDR10_ST2084_EXT 1000104008

#define X11_SNAPSHOT_INTERVAL_NS INT64_C(250000000)
#define XCOMP_GRACE_NS INT64_C(750000000)
#define CLIENT_TIMEOUT_NS INT64_C(30000000000)

enum gc_import_attempt {
    IMPORT_DEFAULT = 0,
    IMPORT_NO_MODIFIERS = 1,
    IMPORT_LINEAR = 2,
    IMPORT_LINEAR_HOST_MAPPED = 3,
    IMPORT_FAILURES_MAX = IMPORT_LINEAR_HOST_MAPPED,
};

enum gc_capture_mode {
    MODE_ANY_FULLSCREEN = 0,
    MODE_WINDOW = 1,
    MODE_HOTKEY = 2,
};

typedef struct {
    int id;
    int sockfd;
    pid_t peer_pid;
    int activated;
    int buf_id;
    int buf_fds[4];
    int import_failures;
    size_t map_size;
    void *map_memory;
    int64_t timeout;
    bool unresponsive;
    struct gc_client_info cdata;
    struct gc_texture_msg tdata;
} gc_client_t;

static struct {
    bool quit;
    int eventfd;
    pthread_t thread;
    pthread_mutex_t mutex;
    DARRAY(struct pollfd) fds;
    DARRAY(gc_client_t) clients;

    gc_x11_watch_t *xwatch;
    struct gc_x11_snapshot snap;
    int64_t last_snap_ns;
    bool has_snap;
} server;

static int source_instances = 0;
static xcb_connection_t *cursor_xcb = NULL;
static uint8_t gl_device_uuid[16];
static void (*p_glGetUnsignedBytei_vEXT)(unsigned int target, unsigned int index, unsigned char *data) = NULL;

typedef struct {
    obs_source_t *source;
    obs_hotkey_id hotkey_id;

    enum gc_capture_mode mode;
    char window_spec[512];
    char legacy_window[128];
    enum gc_match_priority match_priority;
    bool allow_xcomposite;
    bool show_cursor;
    bool allow_transparency;

    bool is_showing;
    bool is_active;

    uint32_t sticky_winid;
    uint32_t hotkey_winid;
    bool hotkey_requested;

    // Tier 1: Vulkan client capture
    int client_id;
    int buf_id;
    gs_texture_t *texture;
    struct gc_texture_msg tdata;
    gc_xcursor_t *xcursor;
    uint32_t root_winid;

    // Tier 2: XComposite child fallback
    obs_source_t *xcomp_source;
    uint32_t xcomp_winid;
    uint32_t pending_xcomp_winid;
    int64_t pending_xcomp_since_ns;
} gc_source_t;

static int64_t clock_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * INT64_C(1000000000) + (int64_t)t.tv_nsec;
}

static bool server_wakeup(void)
{
    uint64_t q = 1;
    return write(server.eventfd, &q, sizeof(q)) == sizeof(q);
}

static const struct {
    int32_t drm;
    enum gs_color_format gs;
} gs_format_table[] = {
    {DRM_FORMAT_ARGB8888, GS_BGRA},
    {DRM_FORMAT_XRGB8888, GS_BGRX},
    {DRM_FORMAT_ABGR8888, GS_RGBA},
    {DRM_FORMAT_XBGR8888, GS_RGBA},
    {DRM_FORMAT_ARGB2101010, GS_R10G10B10A2},
    {DRM_FORMAT_XRGB2101010, GS_R10G10B10A2},
    {DRM_FORMAT_ABGR2101010, GS_R10G10B10A2},
    {DRM_FORMAT_XBGR2101010, GS_R10G10B10A2},
    {DRM_FORMAT_ABGR16161616, GS_RGBA16},
    {DRM_FORMAT_XBGR16161616, GS_RGBA16},
    {DRM_FORMAT_ABGR16161616F, GS_RGBA16F},
    {DRM_FORMAT_XBGR16161616F, GS_RGBA16F},
};

static enum gs_color_format drm_format_to_gs(int32_t drm)
{
    for (size_t i = 0; i < sizeof(gs_format_table) / sizeof(gs_format_table[0]); ++i) {
        if (gs_format_table[i].drm == drm) {
            return gs_format_table[i].gs;
        }
    }
    return GS_UNKNOWN;
}

static const char *import_attempt_str(enum gc_import_attempt a)
{
    switch (a) {
    case IMPORT_DEFAULT: return "default";
    case IMPORT_NO_MODIFIERS: return "no modifiers";
    case IMPORT_LINEAR: return "linear";
    case IMPORT_LINEAR_HOST_MAPPED: return "linear host mapped";
    default: return "unknown";
    }
}

static gc_client_t *find_client_by_id_locked(int id)
{
    if (id <= 0) return NULL;
    for (size_t i = 0; i < server.clients.num; ++i) {
        if (server.clients.array[i].id == id) {
            return &server.clients.array[i];
        }
    }
    return NULL;
}

static void refresh_x11_snapshot_if_needed(bool force)
{
    if (!server.xwatch) return;
    int64_t now = clock_ns();
    if (!force && server.has_snap && (now - server.last_snap_ns) < X11_SNAPSHOT_INTERVAL_NS) {
        return;
    }
    if (gc_x11_watch_snapshot(server.xwatch, &server.snap)) {
        server.last_snap_ns = now;
        server.has_snap = true;
    }
}

static const struct gc_x11_window *find_window_by_id(const struct gc_x11_snapshot *snap, uint32_t winid)
{
    if (!snap || !winid) return NULL;
    for (size_t i = 0; i < snap->window_count; ++i) {
        if (snap->windows[i].winid == winid) {
            return &snap->windows[i];
        }
    }
    return NULL;
}

static uint32_t resolve_client_winid_locked(const gc_client_t *c, const struct gc_x11_snapshot *snap)
{
    if (!c || !c->cdata.winid) return 0;
    if (server.xwatch) {
        return gc_x11_watch_resolve_toplevel(server.xwatch, c->cdata.winid, snap);
    }
    return c->cdata.winid;
}

static gc_client_t *find_vulkan_client_for_window_locked(const struct gc_x11_window *win,
                                                         const struct gc_x11_snapshot *snap)
{
    if (!win) return NULL;

    // 1. Exact top-level window match (including nested Wine/Proton child surfaces resolved upward)
    for (size_t i = server.clients.num; i > 0; --i) {
        gc_client_t *c = &server.clients.array[i - 1];
        if (!c->cdata.has_swapchain) continue;
        if (c->cdata.winid == win->winid || resolve_client_winid_locked(c, snap) == win->winid) {
            return c;
        }
    }

    // 2. Host PID match via SO_PEERCRED <-> _NET_WM_PID
    if (win->pid > 0) {
        for (size_t i = server.clients.num; i > 0; --i) {
            gc_client_t *c = &server.clients.array[i - 1];
            if (!c->cdata.has_swapchain) continue;
            if (c->peer_pid == win->pid) {
                return c;
            }
        }
    }

    // 3. Executable name match when window is uniquely identified by exe (e.g. Wine launcher + child)
    if (win->exe[0] != '\0') {
        for (size_t i = server.clients.num; i > 0; --i) {
            gc_client_t *c = &server.clients.array[i - 1];
            if (!c->cdata.has_swapchain) continue;
            if (!strcmp(c->cdata.exe, win->exe)) {
                return c;
            }
        }
    }

    return NULL;
}

static gc_client_t *find_vulkan_client_by_exe_locked(const char *exe)
{
    if (!exe || !exe[0]) return NULL;
    for (size_t i = server.clients.num; i > 0; --i) {
        gc_client_t *c = &server.clients.array[i - 1];
        if (c->cdata.has_swapchain && !strcmp(c->cdata.exe, exe)) {
            return c;
        }
    }
    return NULL;
}

static void destroy_texture(gc_source_t *ctx)
{
    if (!ctx->texture) return;
    obs_enter_graphics();
    gs_texture_destroy(ctx->texture);
    obs_leave_graphics();
    ctx->texture = NULL;
    ctx->buf_id = 0;
    ctx->root_winid = 0;
    memset(&ctx->tdata, 0, sizeof(ctx->tdata));
}

static void destroy_xcomp_source(gc_source_t *ctx)
{
    if (!ctx->xcomp_source) return;
    if (ctx->is_active) {
        obs_source_dec_active(ctx->xcomp_source);
    }
    if (ctx->is_showing) {
        obs_source_dec_showing(ctx->xcomp_source);
    }
    obs_source_release(ctx->xcomp_source);
    ctx->xcomp_source = NULL;
    ctx->xcomp_winid = 0;
}

static void ensure_xcomp_source(gc_source_t *ctx, const struct gc_x11_window *win)
{
    char cap_win[512];
    snprintf(cap_win, sizeof(cap_win), "%u\r\n%s\r\n%s",
             win->winid, win->title, win->wm_class);

    obs_data_t *s = obs_data_create();
    obs_data_set_string(s, "capture_window", cap_win);
    obs_data_set_bool(s, "show_cursor", ctx->show_cursor);
    obs_data_set_bool(s, "exclude_alpha", !ctx->allow_transparency);
    obs_data_set_int(s, "cut_top", 0);
    obs_data_set_int(s, "cut_left", 0);
    obs_data_set_int(s, "cut_right", 0);
    obs_data_set_int(s, "cut_bot", 0);

    if (!ctx->xcomp_source) {
        ctx->xcomp_source = obs_source_create_private("xcomposite_input", "gamecapture-xcomposite", s);
        if (ctx->xcomp_source) {
            if (ctx->is_showing) obs_source_inc_showing(ctx->xcomp_source);
            if (ctx->is_active) obs_source_inc_active(ctx->xcomp_source);
            blog(LOG_INFO, "[linux-gamecapture] Tier 2 XComposite attached to 0x%x ('%s')",
                 win->winid, win->title);
        }
    } else {
        obs_source_update(ctx->xcomp_source, s);
    }
    obs_data_release(s);
    ctx->xcomp_winid = win->winid;
}

static void fill_control_msg(struct gc_control_msg *msg, gc_client_t *client)
{
    if (!p_glGetUnsignedBytei_vEXT) {
        obs_enter_graphics();
        p_glGetUnsignedBytei_vEXT =
            (typeof(p_glGetUnsignedBytei_vEXT))eglGetProcAddress("glGetUnsignedBytei_vEXT");
        if (p_glGetUnsignedBytei_vEXT) {
            p_glGetUnsignedBytei_vEXT(0x9597, 0, gl_device_uuid);
        }
        obs_leave_graphics();
    }

    msg->type = GC_MSG_CONTROL;
    msg->no_modifiers = (client->import_failures == IMPORT_NO_MODIFIERS) ? 1 : 0;
    msg->linear = (client->import_failures == IMPORT_LINEAR ||
                   client->import_failures == IMPORT_LINEAR_HOST_MAPPED) ? 1 : 0;
    msg->map_host = (client->import_failures == IMPORT_LINEAR_HOST_MAPPED) ? 1 : 0;
    memcpy(msg->device_uuid, gl_device_uuid, 16);

    struct obs_video_info ovi = {0};
    if (obs_get_video_info(&ovi) && ovi.fps_num > 0 && ovi.fps_den > 0) {
        msg->frame_interval_ns =
            ((uint64_t)ovi.fps_den * UINT64_C(1000000000)) / (uint64_t)ovi.fps_num;
    } else {
        msg->frame_interval_ns = 0;
    }
}

static void activate_client_locked(gc_client_t *client, bool activate)
{
    struct gc_control_msg msg = {0};
    if (activate) {
        if (client->activated++ > 0) return;
        msg.capturing = 1;
    } else {
        if (client->activated <= 0 || --client->activated > 0) return;
        msg.capturing = 0;
    }

    fill_control_msg(&msg, client);
    client->buf_id = 0;
    if (client->map_memory) {
        munmap(client->map_memory, client->map_size);
        client->map_memory = NULL;
        client->map_size = 0;
    }
    for (int i = 0; i < 4; ++i) {
        if (client->buf_fds[i] >= 0) {
            close(client->buf_fds[i]);
            client->buf_fds[i] = -1;
        }
    }
    memset(&client->tdata, 0, sizeof(client->tdata));

    ssize_t ret = write(client->sockfd, &msg, sizeof(msg));
    if (ret != (ssize_t)sizeof(msg)) {
        blog(LOG_WARNING, "[linux-gamecapture] Socket write error: %s", strerror(errno));
    }
    client->timeout = activate ? (clock_ns() + CLIENT_TIMEOUT_NS) : 0;
}

static void deactivate_current_vulkan_locked(gc_source_t *ctx)
{
    if (ctx->client_id) {
        gc_client_t *old = find_client_by_id_locked(ctx->client_id);
        if (old) {
            activate_client_locked(old, false);
        }
        ctx->client_id = 0;
    }
    destroy_texture(ctx);
}

static void cursor_create(gc_source_t *ctx)
{
    if (!cursor_xcb) {
        cursor_xcb = xcb_connect(NULL, NULL);
        if (!cursor_xcb || xcb_connection_has_error(cursor_xcb)) {
            if (cursor_xcb) xcb_disconnect(cursor_xcb);
            cursor_xcb = NULL;
            return;
        }
    }
    ctx->xcursor = gc_xcursor_init(cursor_xcb);
}

static void cursor_destroy(gc_source_t *ctx)
{
    if (ctx->xcursor) {
        obs_enter_graphics();
        gc_xcursor_destroy(ctx->xcursor);
        obs_leave_graphics();
        ctx->xcursor = NULL;
    }
    if (source_instances == 0 && cursor_xcb) {
        xcb_disconnect(cursor_xcb);
        cursor_xcb = NULL;
    }
}

static void cursor_update(gc_source_t *ctx)
{
    if (!ctx->xcursor || !cursor_xcb) return;

    if (!ctx->root_winid && ctx->tdata.winid) {
        xcb_query_tree_cookie_t tc = xcb_query_tree_unchecked(cursor_xcb, ctx->tdata.winid);
        xcb_query_tree_reply_t *tr = xcb_query_tree_reply(cursor_xcb, tc, NULL);
        if (tr) {
            ctx->root_winid = tr->root;
            free(tr);
        }
    }

    xcb_translate_coordinates_cookie_t trc = {0};
    if (ctx->root_winid && ctx->tdata.winid) {
        trc = xcb_translate_coordinates_unchecked(cursor_xcb, ctx->tdata.winid, ctx->root_winid, 0, 0);
    }
    xcb_xfixes_get_cursor_image_cookie_t cc = xcb_xfixes_get_cursor_image_unchecked(cursor_xcb);
    xcb_xfixes_get_cursor_image_reply_t *cr = xcb_xfixes_get_cursor_image_reply(cursor_xcb, cc, NULL);

    if (ctx->root_winid && ctx->tdata.winid) {
        xcb_translate_coordinates_reply_t *trr = xcb_translate_coordinates_reply(cursor_xcb, trc, NULL);
        if (trr) {
            gc_xcursor_offset(ctx->xcursor, trr->dst_x, trr->dst_y);
            free(trr);
        }
    }
    gc_xcursor_update(ctx->xcursor, cr);
    free(cr);
}

static void gc_source_show(void *data)
{
    gc_source_t *ctx = data;
    ctx->is_showing = true;
    if (ctx->xcomp_source) {
        obs_source_inc_showing(ctx->xcomp_source);
    }
}

static void gc_source_hide(void *data)
{
    gc_source_t *ctx = data;
    ctx->is_showing = false;
    if (ctx->xcomp_source) {
        obs_source_dec_showing(ctx->xcomp_source);
    }
}

static void gc_source_activate(void *data)
{
    gc_source_t *ctx = data;
    ctx->is_active = true;
    if (ctx->xcomp_source) {
        obs_source_inc_active(ctx->xcomp_source);
    }
}

static void gc_source_deactivate(void *data)
{
    gc_source_t *ctx = data;
    ctx->is_active = false;
    if (ctx->xcomp_source) {
        obs_source_dec_active(ctx->xcomp_source);
    }
}

static void gc_source_enum_active(void *data, obs_source_enum_proc_t enum_callback, void *param)
{
    gc_source_t *ctx = data;
    if (ctx->xcomp_source) {
        enum_callback(ctx->source, ctx->xcomp_source, param);
    }
}

static void gc_hotkey_cb(void *data, obs_hotkey_id id, obs_hotkey_t *hotkey, bool pressed)
{
    (void)id;
    (void)hotkey;
    if (!pressed) return;
    gc_source_t *ctx = data;
    ctx->hotkey_requested = true;
}

static void gc_source_update(void *data, obs_data_t *settings)
{
    gc_source_t *ctx = data;

    const char *mode_str = obs_data_get_string(settings, "capture_mode");
    if (!strcmp(mode_str, "window")) {
        ctx->mode = MODE_WINDOW;
    } else if (!strcmp(mode_str, "hotkey")) {
        ctx->mode = MODE_HOTKEY;
    } else {
        ctx->mode = MODE_ANY_FULLSCREEN;
    }

    const char *wspec = obs_data_get_string(settings, "window_spec");
    const char *legacy = obs_data_get_string(settings, "window");

    if (wspec && wspec[0]) {
        snprintf(ctx->window_spec, sizeof(ctx->window_spec), "%s", wspec);
    } else if (legacy && legacy[0] && strncmp(legacy, "exclude=", 8) != 0) {
        // Migrate legacy vkcapture-source "window" exe setting into specific-window mode
        snprintf(ctx->window_spec, sizeof(ctx->window_spec), "\r\n\r\n%s", legacy);
        ctx->mode = MODE_WINDOW;
    } else {
        ctx->window_spec[0] = '\0';
    }
    snprintf(ctx->legacy_window, sizeof(ctx->legacy_window), "%s", legacy ? legacy : "");

    ctx->match_priority = (enum gc_match_priority)obs_data_get_int(settings, "match_priority");
    ctx->allow_xcomposite = obs_data_get_bool(settings, "allow_xcomposite_fallback");
    ctx->show_cursor = obs_data_get_bool(settings, "show_cursor");
    ctx->allow_transparency = obs_data_get_bool(settings, "allow_transparency");

    if (ctx->xcomp_source) {
        obs_data_t *xs = obs_data_create();
        obs_data_set_bool(xs, "show_cursor", ctx->show_cursor);
        obs_data_set_bool(xs, "exclude_alpha", !ctx->allow_transparency);
        obs_source_update(ctx->xcomp_source, xs);
        obs_data_release(xs);
    }
}

static void *gc_source_create(obs_data_t *settings, obs_source_t *source)
{
    ++source_instances;
    gc_source_t *ctx = bzalloc(sizeof(gc_source_t));
    ctx->source = source;
    ctx->hotkey_id = obs_hotkey_register_source(
        source, "capture_foreground", obs_module_text("CaptureHotkey"), gc_hotkey_cb, ctx);

    gc_source_update(ctx, settings);
    cursor_create(ctx);
    return ctx;
}

static void gc_source_destroy(void *data)
{
    --source_instances;
    gc_source_t *ctx = data;

    pthread_mutex_lock(&server.mutex);
    deactivate_current_vulkan_locked(ctx);
    pthread_mutex_unlock(&server.mutex);

    destroy_xcomp_source(ctx);
    cursor_destroy(ctx);
    bfree(ctx);
}

static void import_client_texture_locked(gc_source_t *ctx, gc_client_t *client)
{
    destroy_texture(ctx);
    memcpy(&ctx->tdata, &client->tdata, sizeof(client->tdata));

    uint32_t strides[4] = {0};
    uint32_t offsets[4] = {0};
    uint64_t modifiers[4] = {0};
    for (uint8_t i = 0; i < ctx->tdata.nfd && i < 4; ++i) {
        strides[i] = (uint32_t)ctx->tdata.strides[i];
        offsets[i] = (uint32_t)ctx->tdata.offsets[i];
        modifiers[i] = ctx->tdata.modifier;
    }

    if (client->import_failures == IMPORT_LINEAR_HOST_MAPPED) {
        lseek(client->buf_fds[0], 0, SEEK_SET);
        off_t end = lseek(client->buf_fds[0], 0, SEEK_END);
        if (end > 0) {
            client->map_size = (size_t)end;
            client->map_memory = mmap(NULL, client->map_size, PROT_READ, MAP_SHARED, client->buf_fds[0], 0);
            if (client->map_memory == MAP_FAILED) {
                client->map_memory = NULL;
                client->map_size = 0;
            } else {
                obs_enter_graphics();
                ctx->texture = gs_texture_create(
                    (uint32_t)ctx->tdata.width, (uint32_t)ctx->tdata.height,
                    drm_format_to_gs(ctx->tdata.format), 1, NULL, GS_DYNAMIC);
                obs_leave_graphics();
            }
        }
    } else {
        obs_enter_graphics();
        ctx->texture = gs_texture_create_from_dmabuf(
            (uint32_t)ctx->tdata.width, (uint32_t)ctx->tdata.height,
            (uint32_t)ctx->tdata.format, drm_format_to_gs(ctx->tdata.format),
            ctx->tdata.nfd, client->buf_fds, strides, offsets,
            ctx->tdata.modifier != DRM_FORMAT_MOD_INVALID ? modifiers : NULL);
        obs_leave_graphics();
    }

    if (!ctx->texture) {
        if (client->import_failures < IMPORT_FAILURES_MAX) {
            client->import_failures++;
            blog(LOG_WARNING, "[linux-gamecapture] Retrying DMA-BUF import as %s",
                 import_attempt_str(client->import_failures));
            struct gc_control_msg msg = {0};
            msg.capturing = client->activated ? 1 : 0;
            fill_control_msg(&msg, client);
            ssize_t r = write(client->sockfd, &msg, sizeof(msg));
            (void)r;
        } else {
            blog(LOG_ERROR, "[linux-gamecapture] Failed to create texture from DMA-BUF");
        }
    }

    ctx->buf_id = client->buf_id;
    client->timeout = 0;
}

static void gc_source_video_tick(void *data, float seconds)
{
    (void)seconds;
    gc_source_t *ctx = data;

    if (!obs_source_showing(ctx->source)) {
        pthread_mutex_lock(&server.mutex);
        deactivate_current_vulkan_locked(ctx);
        pthread_mutex_unlock(&server.mutex);
        destroy_xcomp_source(ctx);
        ctx->pending_xcomp_winid = 0;
        return;
    }

    pthread_mutex_lock(&server.mutex);

    bool force_snap = ctx->hotkey_requested;
    refresh_x11_snapshot_if_needed(force_snap);
    const struct gc_x11_snapshot *snap = server.has_snap ? &server.snap : NULL;

    if (ctx->hotkey_requested) {
        ctx->hotkey_requested = false;
        if (snap && snap->active_winid) {
            const struct gc_x11_window *aw = find_window_by_id(snap, snap->active_winid);
            if (aw && !aw->is_ignored) {
                ctx->hotkey_winid = aw->winid;
            }
        }
    }

    const struct gc_x11_window *target_win = NULL;
    gc_client_t *target_vk = NULL;

    if (ctx->mode == MODE_ANY_FULLSCREEN) {
        if (snap) {
            const struct gc_x11_window *active_win = find_window_by_id(snap, snap->active_winid);
            if (active_win && active_win->is_fullscreen && !active_win->is_ignored) {
                ctx->sticky_winid = active_win->winid;
                target_win = active_win;
            } else if (ctx->sticky_winid) {
                target_win = find_window_by_id(snap, ctx->sticky_winid);
                if (!target_win) {
                    ctx->sticky_winid = 0;
                }
            }
            if (target_win) {
                target_vk = find_vulkan_client_for_window_locked(target_win, snap);
            }
        }
        // Fallback when X11 snapshot has no matching window (e.g. headless test without EWMH WM)
        if (!target_win && !target_vk && !snap && server.clients.num > 0) {
            for (size_t i = server.clients.num; i > 0; --i) {
                if (server.clients.array[i - 1].cdata.has_swapchain) {
                    target_vk = &server.clients.array[i - 1];
                    break;
                }
            }
        }
    } else if (ctx->mode == MODE_WINDOW) {
        char title[256], wclass[128], exe[128];
        if (gc_parse_window_spec(ctx->window_spec, title, sizeof(title),
                                 wclass, sizeof(wclass), exe, sizeof(exe))) {
            if (snap) {
                target_win = gc_match_window_in_snapshot(snap, title, wclass, exe, ctx->match_priority);
                if (target_win) {
                    target_vk = find_vulkan_client_for_window_locked(target_win, snap);
                }
            }
            if (!target_vk && exe[0]) {
                target_vk = find_vulkan_client_by_exe_locked(exe);
            }
        }
    } else if (ctx->mode == MODE_HOTKEY) {
        if (ctx->hotkey_winid && snap) {
            target_win = find_window_by_id(snap, ctx->hotkey_winid);
            if (!target_win) {
                ctx->hotkey_winid = 0;
            } else {
                target_vk = find_vulkan_client_for_window_locked(target_win, snap);
            }
        }
    }

    if (target_vk) {
        // Tier 1: Vulkan zero-copy capture
        destroy_xcomp_source(ctx);
        ctx->pending_xcomp_winid = 0;

        if (ctx->client_id != target_vk->id) {
            deactivate_current_vulkan_locked(ctx);
            activate_client_locked(target_vk, true);
            ctx->client_id = target_vk->id;
        } else if (ctx->buf_id != target_vk->buf_id && target_vk->buf_id > 0) {
            import_client_texture_locked(ctx, target_vk);
        } else if (target_vk->timeout && clock_ns() > target_vk->timeout) {
            blog(LOG_INFO, "[linux-gamecapture] Client %d timed out", target_vk->id);
            target_vk->unresponsive = true;
            server_wakeup();
            ctx->client_id = 0;
            destroy_texture(ctx);
        }
    } else {
        deactivate_current_vulkan_locked(ctx);

        if (target_win && ctx->allow_xcomposite) {
            int64_t now = clock_ns();
            if (!(ctx->xcomp_source && ctx->xcomp_winid == target_win->winid)) {
                if (ctx->pending_xcomp_winid != target_win->winid) {
                    ctx->pending_xcomp_winid = target_win->winid;
                    ctx->pending_xcomp_since_ns = now;
                }
                if ((now - ctx->pending_xcomp_since_ns) >= XCOMP_GRACE_NS) {
                    ensure_xcomp_source(ctx, target_win);
                }
            }
        } else {
            destroy_xcomp_source(ctx);
            ctx->pending_xcomp_winid = 0;
        }
    }

    pthread_mutex_unlock(&server.mutex);
}

static void gc_source_video_render(void *data, gs_effect_t *effect)
{
    gc_source_t *ctx = data;

    if (ctx->xcomp_source) {
        obs_source_video_render(ctx->xcomp_source);
        return;
    }

    if (!ctx->texture) {
        return;
    }

    if (ctx->show_cursor) {
        cursor_update(ctx);
    }

    pthread_mutex_lock(&server.mutex);
    gc_client_t *client = find_client_by_id_locked(ctx->client_id);
    if (!client) {
        pthread_mutex_unlock(&server.mutex);
        return;
    }
    void *memory = client->map_memory;
    int stride = client->tdata.strides[0];
    int fd = client->buf_fds[0];
    pthread_mutex_unlock(&server.mutex);

    if (memory && fd >= 0) {
        struct dma_buf_sync sync = {.flags = DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ};
        ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync);
        obs_enter_graphics();
        gs_texture_set_image(ctx->texture, memory, (uint32_t)stride, false);
        obs_leave_graphics();
        sync.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ;
        ioctl(fd, DMA_BUF_IOCTL_SYNC, &sync);
    }

    enum gs_color_space source_space = GS_CS_SRGB;
    const bool is_pq = ctx->tdata.color_space == VK_COLOR_SPACE_HDR10_ST2084_EXT;
    if (is_pq)
        source_space = GS_CS_709_EXTENDED;
    else if (ctx->tdata.color_space == VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT)
        source_space = GS_CS_709_SCRGB;

    const enum gs_color_space current_space = gs_get_color_space();
    bool linear_sample = !gs_get_linear_srgb();
    const char *tech_name = "Draw";
    float multiplier = 1.f;

    switch (source_space) {
    case GS_CS_SRGB:
        if (current_space == GS_CS_SRGB) {
            if (ctx->allow_transparency && !linear_sample)
                tech_name = "DrawSrgbDecompress";
        } else if (current_space == GS_CS_SRGB_16F || current_space == GS_CS_709_EXTENDED) {
            if (!linear_sample)
                tech_name = "DrawSrgbDecompress";
        } else if (current_space == GS_CS_709_SCRGB) {
            tech_name = linear_sample ? "DrawMultiply" : "DrawSrgbDecompressMultiply";
            multiplier = obs_get_video_sdr_white_level() / 80.f;
        }
        break;
    case GS_CS_SRGB_16F:
        linear_sample = true;
        if (current_space == GS_CS_709_SCRGB) {
            tech_name = "DrawMultiply";
            multiplier = obs_get_video_sdr_white_level() / 80.f;
        }
        break;
    case GS_CS_709_EXTENDED:
        linear_sample = true;
        if (is_pq) {
            if (current_space == GS_CS_SRGB || current_space == GS_CS_SRGB_16F) {
                tech_name = "DrawTonemapPQ";
                multiplier = 10000.f / obs_get_video_sdr_white_level();
            } else if (current_space == GS_CS_709_EXTENDED) {
                tech_name = "DrawPQ";
                multiplier = 10000.f / obs_get_video_sdr_white_level();
            } else if (current_space == GS_CS_709_SCRGB) {
                tech_name = "DrawPQ";
                multiplier = 10000.f / 80.f;
            }
        } else if (current_space == GS_CS_SRGB || current_space == GS_CS_SRGB_16F) {
            tech_name = "DrawTonemap";
        } else if (current_space == GS_CS_709_SCRGB) {
            tech_name = "DrawMultiply";
            multiplier = obs_get_video_sdr_white_level() / 80.f;
        }
        break;
    case GS_CS_709_SCRGB:
        linear_sample = true;
        if (current_space == GS_CS_SRGB || current_space == GS_CS_SRGB_16F) {
            tech_name = "DrawMultiplyTonemap";
            multiplier = 80.f / obs_get_video_sdr_white_level();
        } else if (current_space == GS_CS_709_EXTENDED) {
            tech_name = "DrawMultiply";
            multiplier = 80.f / obs_get_video_sdr_white_level();
        }
        break;
    }

    effect = obs_get_base_effect(ctx->allow_transparency ? OBS_EFFECT_DEFAULT : OBS_EFFECT_OPAQUE);
    const bool previous = gs_framebuffer_srgb_enabled();
    gs_enable_framebuffer_srgb(ctx->allow_transparency || linear_sample);

    gs_eparam_t *image = gs_effect_get_param_by_name(effect, "image");
    if (linear_sample)
        gs_effect_set_texture_srgb(image, ctx->texture);
    else
        gs_effect_set_texture(image, ctx->texture);

    while (gs_effect_loop(effect, tech_name)) {
        gs_effect_set_float(gs_effect_get_param_by_name(effect, "multiplier"), multiplier);
        gs_draw_sprite(ctx->texture, ctx->tdata.flip ? GS_FLIP_V : 0, 0, 0);
        if (ctx->allow_transparency && ctx->show_cursor) {
            gc_xcursor_render(ctx->xcursor);
        }
    }

    gs_enable_framebuffer_srgb(previous);

    if (!ctx->allow_transparency && ctx->show_cursor) {
        effect = obs_get_base_effect(OBS_EFFECT_DEFAULT);
        tech_name = "Draw";
        multiplier = 1.f;
        if (current_space == GS_CS_709_SCRGB) {
            tech_name = "DrawMultiply";
            multiplier = obs_get_video_sdr_white_level() / 80.f;
        }
        while (gs_effect_loop(effect, tech_name)) {
            gs_effect_set_float(gs_effect_get_param_by_name(effect, "multiplier"), multiplier);
            gc_xcursor_render(ctx->xcursor);
        }
        gs_set_linear_srgb(previous);
    }
}

static uint32_t gc_source_get_width(void *data)
{
    gc_source_t *ctx = data;
    if (ctx->xcomp_source) {
        return obs_source_get_width(ctx->xcomp_source);
    }
    return (uint32_t)ctx->tdata.width;
}

static uint32_t gc_source_get_height(void *data)
{
    gc_source_t *ctx = data;
    if (ctx->xcomp_source) {
        return obs_source_get_height(ctx->xcomp_source);
    }
    return (uint32_t)ctx->tdata.height;
}

static enum gs_color_space gc_source_get_color_space(void *data, size_t count,
                                                     const enum gs_color_space *preferred_spaces)
{
    gc_source_t *ctx = data;
    if (ctx->xcomp_source) {
        return GS_CS_SRGB;
    }

    enum gs_color_space capture_space = GS_CS_SRGB;
    uint32_t color_space = ctx->tdata.color_space;
    if (color_space == VK_COLOR_SPACE_HDR10_ST2084_EXT ||
        color_space == VK_COLOR_SPACE_EXTENDED_SRGB_LINEAR_EXT) {
        for (size_t i = 0; i < count; ++i) {
            if (preferred_spaces[i] == GS_CS_709_SCRGB) {
                return GS_CS_709_SCRGB;
            }
        }
        capture_space = GS_CS_709_EXTENDED;
    }

    enum gs_color_space space = capture_space;
    for (size_t i = 0; i < count; ++i) {
        space = preferred_spaces[i];
        if (space == capture_space) {
            break;
        }
    }
    return space;
}

static void gc_source_get_defaults(obs_data_t *defaults)
{
    obs_data_set_default_string(defaults, "capture_mode", "any_fullscreen");
    obs_data_set_default_string(defaults, "window_spec", "");
    obs_data_set_default_int(defaults, "match_priority", GC_MATCH_TITLE_CLASS);
    obs_data_set_default_bool(defaults, "allow_xcomposite_fallback", true);
    obs_data_set_default_bool(defaults, "show_cursor", true);
    obs_data_set_default_bool(defaults, "allow_transparency", false);
}

static bool mode_modified_cb(obs_properties_t *props, obs_property_t *p, obs_data_t *settings)
{
    (void)p;
    const char *mode = obs_data_get_string(settings, "capture_mode");
    bool is_window = (mode && !strcmp(mode, "window"));

    obs_property_t *pw = obs_properties_get(props, "window_spec");
    obs_property_t *pp = obs_properties_get(props, "match_priority");
    if (pw) obs_property_set_visible(pw, is_window);
    if (pp) obs_property_set_visible(pp, is_window);
    return true;
}

static obs_properties_t *gc_source_get_properties(void *data)
{
    gc_source_t *ctx = data;
    obs_properties_t *props = obs_properties_create();

    obs_property_t *mode_prop = obs_properties_add_list(
        props, "capture_mode", obs_module_text("CaptureMode"),
        OBS_COMBO_TYPE_LIST, OBS_COMBO_FORMAT_STRING);
    obs_property_list_add_string(mode_prop, obs_module_text("ModeAnyFullscreen"), "any_fullscreen");
    obs_property_list_add_string(mode_prop, obs_module_text("ModeWindow"), "window");
    obs_property_list_add_string(mode_prop, obs_module_text("ModeHotkey"), "hotkey");
    obs_property_set_modified_callback(mode_prop, mode_modified_cb);

    obs_property_t *win_prop = obs_properties_add_list(
        props, "window_spec", obs_module_text("Window"),
        OBS_COMBO_TYPE_LIST, OBS_COMBO_FORMAT_STRING);

    obs_property_t *prio_prop = obs_properties_add_list(
        props, "match_priority", obs_module_text("MatchPriority"),
        OBS_COMBO_TYPE_LIST, OBS_COMBO_FORMAT_INT);
    obs_property_list_add_int(prio_prop, obs_module_text("MatchTitleClass"), GC_MATCH_TITLE_CLASS);
    obs_property_list_add_int(prio_prop, obs_module_text("MatchTitleExe"), GC_MATCH_TITLE_EXE);
    obs_property_list_add_int(prio_prop, obs_module_text("MatchExe"), GC_MATCH_EXE_ONLY);

    bool cur_found = false;
    const char *cur_spec = ctx ? ctx->window_spec : "";

    pthread_mutex_lock(&server.mutex);
    refresh_x11_snapshot_if_needed(true);
    if (server.has_snap) {
        for (size_t i = 0; i < server.snap.window_count; ++i) {
            const struct gc_x11_window *w = &server.snap.windows[i];
            if (w->is_ignored) continue;

            gc_client_t *vkc = find_vulkan_client_for_window_locked(w, &server.snap);
            const char *exe_label = (w->exe[0] ? w->exe : (vkc ? vkc->cdata.exe : "unknown"));
            const char *title_label = (w->title[0] ? w->title : w->wm_class);
            const char *tag = vkc ? "Vulkan" : "X11/OpenGL";

            char label[512];
            char value[512];
            snprintf(label, sizeof(label), "[%s]: %s (%s)", exe_label, title_label, tag);
            snprintf(value, sizeof(value), "%s\r\n%s\r\n%s", w->title, w->wm_class, exe_label);

            obs_property_list_add_string(win_prop, label, value);
            if (cur_spec[0] && !strcmp(cur_spec, value)) {
                cur_found = true;
            }
        }
    }
    for (size_t i = 0; i < server.clients.num; ++i) {
        gc_client_t *c = &server.clients.array[i];
        if (!c->cdata.exe[0]) continue;
        char value[512];
        snprintf(value, sizeof(value), "\r\n\r\n%s", c->cdata.exe);
        bool dup = false;
        for (size_t j = 0; j < obs_property_list_item_count(win_prop); ++j) {
            const char *iv = obs_property_list_item_string(win_prop, j);
            if (iv && !strcmp(iv, value)) {
                dup = true;
                break;
            }
        }
        if (!dup) {
            char label[256];
            snprintf(label, sizeof(label), "[%s] (Vulkan)", c->cdata.exe);
            obs_property_list_add_string(win_prop, label, value);
            if (cur_spec[0] && !strcmp(cur_spec, value)) {
                cur_found = true;
            }
        }
    }
    pthread_mutex_unlock(&server.mutex);

    if (cur_spec[0] && !cur_found) {
        char t[256], c[128], e[128], label[512];
        gc_parse_window_spec(cur_spec, t, sizeof(t), c, sizeof(c), e, sizeof(e));
        snprintf(label, sizeof(label), "[%s]: %s (Not running)", e[0] ? e : "?", t[0] ? t : (c[0] ? c : "?"));
        obs_property_list_add_string(win_prop, label, cur_spec);
    }

    obs_properties_add_bool(props, "allow_xcomposite_fallback", obs_module_text("AllowXComposite"));
    obs_properties_add_bool(props, "show_cursor", obs_module_text("CaptureCursor"));
    obs_properties_add_bool(props, "allow_transparency", obs_module_text("AllowTransparency"));

    bool is_window = (ctx && ctx->mode == MODE_WINDOW);
    obs_property_set_visible(win_prop, is_window);
    obs_property_set_visible(prio_prop, is_window);
    return props;
}

static const char *gc_source_get_name(void *data)
{
    (void)data;
    return obs_module_text("GameCapture");
}

static const char *gc_legacy_get_name(void *data)
{
    (void)data;
    return obs_module_text("LegacyGameCapture");
}

static struct obs_source_info gamecapture_input = {
    .id = "gamecapture-source",
    .type = OBS_SOURCE_TYPE_INPUT,
    .output_flags = OBS_SOURCE_VIDEO | OBS_SOURCE_CUSTOM_DRAW | OBS_SOURCE_DO_NOT_DUPLICATE | OBS_SOURCE_SRGB,
    .get_name = gc_source_get_name,
    .create = gc_source_create,
    .destroy = gc_source_destroy,
    .update = gc_source_update,
    .show = gc_source_show,
    .hide = gc_source_hide,
    .activate = gc_source_activate,
    .deactivate = gc_source_deactivate,
    .enum_active_sources = gc_source_enum_active,
    .video_tick = gc_source_video_tick,
    .video_render = gc_source_video_render,
    .get_width = gc_source_get_width,
    .get_height = gc_source_get_height,
    .get_defaults = gc_source_get_defaults,
    .get_properties = gc_source_get_properties,
    .icon_type = OBS_ICON_TYPE_GAME_CAPTURE,
    .video_get_color_space = gc_source_get_color_space,
};

static struct obs_source_info legacy_vkcapture_alias = {
    .id = "vkcapture-source",
    .type = OBS_SOURCE_TYPE_INPUT,
    .output_flags = OBS_SOURCE_VIDEO | OBS_SOURCE_CUSTOM_DRAW | OBS_SOURCE_DO_NOT_DUPLICATE |
                    OBS_SOURCE_SRGB | OBS_SOURCE_DEPRECATED,
    .get_name = gc_legacy_get_name,
    .create = gc_source_create,
    .destroy = gc_source_destroy,
    .update = gc_source_update,
    .show = gc_source_show,
    .hide = gc_source_hide,
    .activate = gc_source_activate,
    .deactivate = gc_source_deactivate,
    .enum_active_sources = gc_source_enum_active,
    .video_tick = gc_source_video_tick,
    .video_render = gc_source_video_render,
    .get_width = gc_source_get_width,
    .get_height = gc_source_get_height,
    .get_defaults = gc_source_get_defaults,
    .get_properties = gc_source_get_properties,
    .icon_type = OBS_ICON_TYPE_GAME_CAPTURE,
    .video_get_color_space = gc_source_get_color_space,
};

static void server_add_fd(int fd, short events)
{
    struct pollfd p = {.fd = fd, .events = events};
    da_push_back(server.fds, &p);
}

static void server_remove_fd(int fd)
{
    for (size_t i = 0; i < server.fds.num; ++i) {
        if (server.fds.array[i].fd == fd) {
            da_erase(server.fds, i);
            break;
        }
    }
}

static bool server_has_event(int fd)
{
    for (size_t i = 0; i < server.fds.num; ++i) {
        if (server.fds.array[i].fd == fd && server.fds.array[i].revents) {
            return true;
        }
    }
    return false;
}

static void server_cleanup_client_locked(size_t idx)
{
    gc_client_t *client = &server.clients.array[idx];
    blog(LOG_INFO, "[linux-gamecapture] Client %d disconnected (%s)", client->id, client->cdata.exe);

    close(client->sockfd);
    server_remove_fd(client->sockfd);

    if (client->map_memory) {
        munmap(client->map_memory, client->map_size);
        client->map_memory = NULL;
    }
    for (int i = 0; i < 4; ++i) {
        if (client->buf_fds[i] >= 0) {
            close(client->buf_fds[i]);
            client->buf_fds[i] = -1;
        }
    }
    da_erase(server.clients, idx);
}

static void *server_thread_run(void *arg)
{
    (void)arg;
    int bufid = 0;
    int clientid = 0;

    da_init(server.fds);
    da_init(server.clients);

    char sockpath[sizeof(((struct sockaddr_un *)0)->sun_path)];
    if (!gc_get_socket_path(sockpath, sizeof(sockpath))) {
        blog(LOG_ERROR, "[linux-gamecapture] Missing or unsafe XDG_RUNTIME_DIR; IPC socket disabled");
        da_free(server.clients);
        da_free(server.fds);
        return NULL;
    }

    int sockfd = socket(PF_LOCAL, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (sockfd < 0) {
        blog(LOG_ERROR, "[linux-gamecapture] Cannot create unix socket: %s", strerror(errno));
        da_free(server.clients);
        da_free(server.fds);
        return NULL;
    }

    struct stat sock_st;
    if (lstat(sockpath, &sock_st) == 0) {
        if (!S_ISSOCK(sock_st.st_mode)) {
            blog(LOG_ERROR, "[linux-gamecapture] Refusing to unlink non-socket path %s", sockpath);
            close(sockfd);
            da_free(server.clients);
            da_free(server.fds);
            return NULL;
        }
        if (unlink(sockpath) != 0) {
            blog(LOG_ERROR, "[linux-gamecapture] Cannot unlink stale unix socket %s: %s", sockpath, strerror(errno));
            close(sockfd);
            da_free(server.clients);
            da_free(server.fds);
            return NULL;
        }
    } else if (errno != ENOENT) {
        blog(LOG_ERROR, "[linux-gamecapture] Cannot stat unix socket %s: %s", sockpath, strerror(errno));
        close(sockfd);
        da_free(server.clients);
        da_free(server.fds);
        return NULL;
    }

    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = PF_LOCAL;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", sockpath);
    socklen_t addrlen = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + strlen(addr.sun_path) + 1);

    mode_t old_umask = umask(0177);
    int bind_rc = bind(sockfd, (const struct sockaddr *)&addr, addrlen);
    int bind_errno = errno;
    umask(old_umask);
    if (bind_rc < 0) {
        errno = bind_errno;
        blog(LOG_ERROR, "[linux-gamecapture] Cannot bind unix socket %s: %s", sockpath, strerror(errno));
        close(sockfd);
        da_free(server.clients);
        da_free(server.fds);
        return NULL;
    }
    if (chmod(sockpath, 0600) < 0) {
        blog(LOG_ERROR, "[linux-gamecapture] Cannot chmod unix socket %s: %s", sockpath, strerror(errno));
        close(sockfd);
        unlink(sockpath);
        da_free(server.clients);
        da_free(server.fds);
        return NULL;
    }
    if (listen(sockfd, 64) < 0) {
        blog(LOG_ERROR, "[linux-gamecapture] Cannot listen on unix socket %s: %s", sockpath, strerror(errno));
        close(sockfd);
        unlink(sockpath);
        da_free(server.clients);
        da_free(server.fds);
        return NULL;
    }

    server_add_fd(sockfd, POLLIN);
    server_add_fd(server.eventfd, POLLIN);

    while (true) {
        int pr = poll(server.fds.array, (nfds_t)server.fds.num, -1);
        if (pr <= 0) continue;

        if (server_has_event(server.eventfd)) {
            uint64_t q;
            ssize_t r = read(server.eventfd, &q, sizeof(q));
            (void)r;
            if (server.quit) {
                break;
            }
        }

        if (server_has_event(sockfd)) {
            while (true) {
                int cfd = accept4(sockfd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
                if (cfd < 0) break;

                pthread_mutex_lock(&server.mutex);
                bool at_cap = (server.clients.num >= GC_MAX_CLIENTS);
                pthread_mutex_unlock(&server.mutex);
                if (at_cap) {
                    blog(LOG_WARNING, "[linux-gamecapture] Client cap (%d) reached; rejecting connection",
                         GC_MAX_CLIENTS);
                    close(cfd);
                    continue;
                }

                struct ucred cred = {0};
                socklen_t cred_len = sizeof(cred);
                if (getsockopt(cfd, SOL_SOCKET, SO_PEERCRED, &cred, &cred_len) != 0 ||
                    cred_len != sizeof(cred) ||
                    cred.uid != geteuid()) {
                    blog(LOG_WARNING, "[linux-gamecapture] Rejected IPC client (SO_PEERCRED check failed)");
                    close(cfd);
                    continue;
                }

                gc_client_t client = {0};
                memset(client.buf_fds, -1, sizeof(client.buf_fds));
                client.id = ++clientid;
                client.sockfd = cfd;
                client.peer_pid = cred.pid;
                gc_get_pid_exe(cred.pid, client.cdata.exe, sizeof(client.cdata.exe));

                pthread_mutex_lock(&server.mutex);
                da_push_back(server.clients, &client);
                pthread_mutex_unlock(&server.mutex);
                server_add_fd(cfd, POLLIN);

                blog(LOG_INFO, "[linux-gamecapture] Client %d connected (pid=%d, exe=%s)",
                     client.id, (int)client.peer_pid, client.cdata.exe);
            }
        }

        for (size_t i = 0; i < server.clients.num; ++i) {
            gc_client_t *client = &server.clients.array[i];
            if (client->unresponsive) {
                pthread_mutex_lock(&server.mutex);
                server_cleanup_client_locked(i);
                pthread_mutex_unlock(&server.mutex);
                --i;
                continue;
            }
            if (!server_has_event(client->sockfd)) {
                continue;
            }

            bool dropped = false;
            while (true) {
                uint8_t buf[GC_CLIENT_INFO_SIZE];
                struct msghdr msg = {0};
                struct iovec io = {.iov_base = buf, .iov_len = sizeof(buf)};
                msg.msg_iov = &io;
                msg.msg_iovlen = 1;

                char cmsg_buf[CMSG_SPACE(sizeof(int)) * 4];
                msg.msg_control = cmsg_buf;
                msg.msg_controllen = sizeof(cmsg_buf);

                ssize_t n = recvmsg(client->sockfd, &msg, MSG_NOSIGNAL);
                if (n < 0) {
                    if (errno == EAGAIN || errno == EWOULDBLOCK) {
                        break;
                    }
                }
                if (n <= 0) {
                    pthread_mutex_lock(&server.mutex);
                    server_cleanup_client_locked(i);
                    pthread_mutex_unlock(&server.mutex);
                    --i;
                    dropped = true;
                    break;
                }

                if (buf[0] == GC_MSG_CLIENT_INFO && n == GC_CLIENT_INFO_SIZE) {
                    pthread_mutex_lock(&server.mutex);
                    memcpy(&client->cdata, buf, GC_CLIENT_INFO_SIZE);
                    client->cdata.exe[sizeof(client->cdata.exe) - 1] = '\0';
                    if (client->timeout) {
                        client->timeout = clock_ns() + CLIENT_TIMEOUT_NS;
                    }
                    pthread_mutex_unlock(&server.mutex);
                } else if (buf[0] == GC_MSG_TEXTURE && n == GC_TEXTURE_MSG_SIZE) {
                    struct cmsghdr *cmsgh = CMSG_FIRSTHDR(&msg);
                    if (!cmsgh || cmsgh->cmsg_level != SOL_SOCKET || cmsgh->cmsg_type != SCM_RIGHTS) {
                        pthread_mutex_lock(&server.mutex);
                        server_cleanup_client_locked(i);
                        pthread_mutex_unlock(&server.mutex);
                        --i;
                        dropped = true;
                        break;
                    }
                    const size_t nfd = (cmsgh->cmsg_len - sizeof(struct cmsghdr)) / sizeof(int);
                    int buf_fds[4] = {-1, -1, -1, -1};
                    for (size_t k = 0; k < nfd && k < 4; ++k) {
                        buf_fds[k] = ((int *)CMSG_DATA(cmsgh))[k];
                    }

                    struct gc_texture_msg td;
                    memcpy(&td, buf, GC_TEXTURE_MSG_SIZE);
                    if (td.nfd == 0 || td.nfd > 4 || td.nfd != nfd) {
                        for (size_t k = 0; k < nfd && k < 4; ++k) {
                            if (buf_fds[k] >= 0) close(buf_fds[k]);
                        }
                        pthread_mutex_lock(&server.mutex);
                        server_cleanup_client_locked(i);
                        pthread_mutex_unlock(&server.mutex);
                        --i;
                        dropped = true;
                        break;
                    }

                    pthread_mutex_lock(&server.mutex);
                    memcpy(&client->tdata, &td, GC_TEXTURE_MSG_SIZE);
                    for (int k = 0; k < 4; ++k) {
                        if (client->buf_fds[k] >= 0) {
                            close(client->buf_fds[k]);
                        }
                        client->buf_fds[k] = buf_fds[k];
                    }
                    client->buf_id = ++bufid;
                    pthread_mutex_unlock(&server.mutex);
                }
            }
            (void)dropped;
        }
    }

    pthread_mutex_lock(&server.mutex);
    while (server.clients.num > 0) {
        server_cleanup_client_locked(0);
    }
    pthread_mutex_unlock(&server.mutex);

    close(sockfd);
    unlink(sockpath);
    da_free(server.clients);
    da_free(server.fds);
    return NULL;
}

bool obs_module_load(void)
{
    enum obs_nix_platform_type platform = obs_get_nix_platform();
    if (platform != OBS_NIX_PLATFORM_X11_EGL) {
        blog(LOG_ERROR, "[linux-gamecapture] Requires X11/EGL platform");
        return false;
    }

    server.eventfd = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
    if (server.eventfd < 0) {
        blog(LOG_ERROR, "[linux-gamecapture] Failed to create eventfd: %s", strerror(errno));
        return false;
    }

    pthread_mutex_init(&server.mutex, NULL);
    server.xwatch = gc_x11_watch_create();
    if (!server.xwatch) {
        blog(LOG_WARNING, "[linux-gamecapture] X11 watcher unavailable; window matching limited");
    }

    if (pthread_create(&server.thread, NULL, server_thread_run, NULL) != 0) {
        blog(LOG_ERROR, "[linux-gamecapture] Failed to start server thread");
        gc_x11_watch_destroy(server.xwatch);
        server.xwatch = NULL;
        close(server.eventfd);
        return false;
    }
    pthread_setname_np(server.thread, GC_PLUGIN_NAME);

    obs_register_source(&gamecapture_input);
    obs_register_source(&legacy_vkcapture_alias);
    blog(LOG_INFO, "[linux-gamecapture] loaded (version %s)", GC_VERSION);
    return true;
}

void obs_module_unload(void)
{
    server.quit = true;
    if (server.eventfd >= 0 && server_wakeup()) {
        pthread_join(server.thread, NULL);
    }
    if (server.eventfd >= 0) {
        close(server.eventfd);
        server.eventfd = -1;
    }
    gc_x11_watch_destroy(server.xwatch);
    server.xwatch = NULL;
    pthread_mutex_destroy(&server.mutex);
    blog(LOG_INFO, "[linux-gamecapture] unloaded");
}

OBS_DECLARE_MODULE()
OBS_MODULE_AUTHOR("linux-gamecapture contributors")
OBS_MODULE_USE_DEFAULT_LOCALE(GC_PLUGIN_NAME, "en-US")

MODULE_EXPORT const char *obs_module_name(void)
{
    return GC_PLUGIN_NAME;
}

MODULE_EXPORT const char *obs_module_description(void)
{
    return obs_module_text("Description");
}
