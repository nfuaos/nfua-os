/*
 * Copyright (C) 2021 David Rosca
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#ifndef DRM_FORMAT_XRGB8888
#define fourcc_code(a, b, c, d) ((uint32_t)(a) | ((uint32_t)(b) << 8) | \
        ((uint32_t)(c) << 16) | ((uint32_t)(d) << 24))
#define DRM_FORMAT_XRGB8888 fourcc_code('X', 'R', '2', '4')
#define DRM_FORMAT_ARGB8888 fourcc_code('A', 'R', '2', '4')
#define DRM_FORMAT_XBGR8888 fourcc_code('X', 'B', '2', '4')
#define DRM_FORMAT_ABGR8888 fourcc_code('A', 'B', '2', '4')
#define DRM_FORMAT_XRGB2101010 fourcc_code('X', 'R', '3', '0')
#define DRM_FORMAT_ARGB2101010 fourcc_code('A', 'R', '3', '0')
#define DRM_FORMAT_XBGR2101010 fourcc_code('X', 'B', '3', '0')
#define DRM_FORMAT_ABGR2101010 fourcc_code('A', 'B', '3', '0')
#define DRM_FORMAT_XBGR16161616 fourcc_code('X', 'B', '4', '8')
#define DRM_FORMAT_ABGR16161616 fourcc_code('A', 'B', '4', '8')
#define DRM_FORMAT_XBGR16161616F fourcc_code('X', 'B', '4', 'H')
#define DRM_FORMAT_ABGR16161616F fourcc_code('A', 'B', '4', 'H')
#define fourcc_mod_code(vendor, val) ((((uint64_t)vendor) << 56) | ((val) & 0x00ffffffffffffffULL))
#define DRM_FORMAT_MOD_INVALID fourcc_mod_code(0, ((1ULL << 56) - 1))
#define DRM_FORMAT_MOD_LINEAR fourcc_mod_code(0, 0)
#define DRM_FORMAT_MOD_VENDOR_AMD 0x02
#define AMD_FMT_MOD_DCC_SHIFT 13
#define AMD_FMT_MOD_DCC_MASK 0x1
#define IS_AMD_FMT_MOD(val) (((val) >> 56) == DRM_FORMAT_MOD_VENDOR_AMD)
#define AMD_FMT_MOD_GET(field, value) (((value) >> AMD_FMT_MOD_##field##_SHIFT) & AMD_FMT_MOD_##field##_MASK)
#endif

#define GC_SOCKET_FILENAME "gamecapture.sock"
#define GC_MAX_CLIENTS 64

static inline bool gc_validate_runtime_dir(const char *runtime_dir,
                                           char *dir_out, size_t dir_out_size)
{
    if (!runtime_dir || runtime_dir[0] != '/' || !dir_out || dir_out_size == 0) {
        return false;
    }

    size_t dir_len = strlen(runtime_dir);
    while (dir_len > 1 && runtime_dir[dir_len - 1] == '/') {
        --dir_len;
    }
    if (dir_len >= dir_out_size) {
        return false;
    }
    memcpy(dir_out, runtime_dir, dir_len);
    dir_out[dir_len] = '\0';

    struct stat st;
    if (lstat(dir_out, &st) != 0) {
        dir_out[0] = '\0';
        return false;
    }
    if (!S_ISDIR(st.st_mode)) {
        dir_out[0] = '\0';
        return false;
    }
    if (st.st_uid != geteuid()) {
        dir_out[0] = '\0';
        return false;
    }
    if ((st.st_mode & 0777) != 0700) {
        dir_out[0] = '\0';
        return false;
    }
    return true;
}

static inline bool gc_validate_runtime_socket_path(const char *runtime_dir,
                                                   char *out, size_t out_size)
{
    if (!out || out_size == 0) {
        return false;
    }

    struct sockaddr_un dummy;
    char dir_buf[sizeof(dummy.sun_path)];
    if (!gc_validate_runtime_dir(runtime_dir, dir_buf, sizeof(dir_buf))) {
        return false;
    }

    int n = snprintf(out, out_size, "%s/%s", dir_buf, GC_SOCKET_FILENAME);
    if (n < 0 || (size_t)n >= out_size || (size_t)n >= sizeof(dummy.sun_path)) {
        out[0] = '\0';
        return false;
    }
    return true;
}

static inline bool gc_get_socket_path(char *out, size_t out_size)
{
    return gc_validate_runtime_socket_path(getenv("XDG_RUNTIME_DIR"), out, out_size);
}

#define GC_MSG_CLIENT_INFO 1
#define GC_MSG_CONTROL 2
#define GC_MSG_TEXTURE 3

struct gc_client_info {
    uint8_t type;
    uint8_t has_swapchain;
    uint8_t reserved[2];
    uint32_t winid;
    uint32_t width;
    uint32_t height;
    char exe[128];
    uint8_t padding[112];
} __attribute__((packed));

#define GC_CLIENT_INFO_SIZE 256
static_assert(sizeof(struct gc_client_info) == GC_CLIENT_INFO_SIZE, "gc_client_info size mismatch");

struct gc_control_msg {
    uint8_t type;
    uint8_t capturing;
    uint8_t no_modifiers;
    uint8_t linear;
    uint8_t map_host;
    uint8_t device_uuid[16];
    uint64_t frame_interval_ns;
    uint8_t padding[3];
} __attribute__((packed));

#define GC_CONTROL_MSG_SIZE 32
static_assert(sizeof(struct gc_control_msg) == GC_CONTROL_MSG_SIZE, "gc_control_msg size mismatch");

struct gc_texture_msg {
    uint8_t type;
    uint8_t nfd;
    uint8_t flip;
    uint8_t reserved;
    int32_t width;
    int32_t height;
    int32_t format;
    int32_t strides[4];
    int32_t offsets[4];
    uint64_t modifier;
    uint32_t winid;
    uint32_t color_space;
    uint8_t padding[64];
} __attribute__((packed));

#define GC_TEXTURE_MSG_SIZE 128
static_assert(sizeof(struct gc_texture_msg) == GC_TEXTURE_MSG_SIZE, "gc_texture_msg size mismatch");
