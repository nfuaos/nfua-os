/*
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <stdbool.h>
#include <stdint.h>

void gc_ipc_ensure_started(void);

void gc_ipc_update_swapchain(uint32_t winid, uint32_t width, uint32_t height, bool active);

bool gc_ipc_want_capture(void);

uint64_t gc_ipc_frame_interval_ns(void);

uint32_t gc_ipc_control_gen(void);

void gc_ipc_get_alloc_flags(bool *no_modifiers, bool *linear, bool *map_host,
                            uint8_t device_uuid[16], uint32_t *gen_out);

bool gc_ipc_compare_device_uuid(const uint8_t uuid[16]);

bool gc_ipc_send_shtex(int width, int height, int format,
                       const int strides[4], const int offsets[4],
                       uint64_t modifier, uint32_t winid,
                       bool flip, uint32_t color_space,
                       int nfd, const int fds[4]);
