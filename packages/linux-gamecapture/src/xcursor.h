/*
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <graphics/graphics.h>
#include <xcb/xcb.h>
#include <xcb/xfixes.h>

typedef struct gc_xcursor {
    gs_texture_t *tex;
    uint32_t last_serial;
    uint16_t last_width;
    uint16_t last_height;
    int x_org;
    int y_org;
    int x_render;
    int y_render;
} gc_xcursor_t;

gc_xcursor_t *gc_xcursor_init(xcb_connection_t *xcb);
void gc_xcursor_destroy(gc_xcursor_t *data);
void gc_xcursor_update(gc_xcursor_t *data, xcb_xfixes_get_cursor_image_reply_t *xc);
void gc_xcursor_render(gc_xcursor_t *data);
void gc_xcursor_offset(gc_xcursor_t *data, int x_org, int y_org);
