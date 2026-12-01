/*
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include "xcursor.h"

#include <stdlib.h>
#include <util/bmem.h>

static void gc_xcursor_create(gc_xcursor_t *data, xcb_xfixes_get_cursor_image_reply_t *xc)
{
    uint32_t *pixels = xcb_xfixes_get_cursor_image_cursor_image(xc);
    if (!pixels) {
        return;
    }

    if (data->tex && data->last_width == xc->width && data->last_height == xc->height) {
        gs_texture_set_image(data->tex, (const uint8_t *)pixels, xc->width * sizeof(uint32_t), false);
    } else {
        if (data->tex) {
            gs_texture_destroy(data->tex);
        }
        data->tex = gs_texture_create(xc->width, xc->height, GS_BGRA, 1,
                                      (const uint8_t **)&pixels, GS_DYNAMIC);
    }

    data->last_serial = xc->cursor_serial;
    data->last_width = xc->width;
    data->last_height = xc->height;
}

gc_xcursor_t *gc_xcursor_init(xcb_connection_t *xcb)
{
    gc_xcursor_t *data = bzalloc(sizeof(gc_xcursor_t));
    xcb_xfixes_query_version_cookie_t c =
        xcb_xfixes_query_version_unchecked(xcb, XCB_XFIXES_MAJOR_VERSION, XCB_XFIXES_MINOR_VERSION);
    free(xcb_xfixes_query_version_reply(xcb, c, NULL));
    return data;
}

void gc_xcursor_destroy(gc_xcursor_t *data)
{
    if (!data) return;
    if (data->tex) {
        gs_texture_destroy(data->tex);
    }
    bfree(data);
}

void gc_xcursor_update(gc_xcursor_t *data, xcb_xfixes_get_cursor_image_reply_t *xc)
{
    if (!data || !xc) return;

    if (!data->tex || data->last_serial != xc->cursor_serial) {
        gc_xcursor_create(data, xc);
    }

    int x = (int)xc->x - data->x_org;
    int y = (int)xc->y - data->y_org;
    data->x_render = x - (int)xc->xhot;
    data->y_render = y - (int)xc->yhot;
}

void gc_xcursor_render(gc_xcursor_t *data)
{
    if (!data || !data->tex) return;

    gs_effect_t *effect = gs_get_effect();
    gs_eparam_t *image = gs_effect_get_param_by_name(effect, "image");
    if (gs_get_linear_srgb())
        gs_effect_set_texture_srgb(image, data->tex);
    else
        gs_effect_set_texture(image, data->tex);

    gs_blend_state_push();
    gs_blend_function(GS_BLEND_SRCALPHA, GS_BLEND_INVSRCALPHA);
    gs_enable_color(true, true, true, false);

    gs_matrix_push();
    gs_matrix_translate3f((float)data->x_render, (float)data->y_render, 0.0f);
    gs_draw_sprite(data->tex, 0, 0, 0);
    gs_matrix_pop();

    gs_enable_color(true, true, true, true);
    gs_blend_state_pop();
}

void gc_xcursor_offset(gc_xcursor_t *data, int x_org, int y_org)
{
    if (!data) return;
    data->x_org = x_org;
    data->y_org = y_org;
}
