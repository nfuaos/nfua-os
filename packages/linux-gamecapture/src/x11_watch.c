/*
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#define _GNU_SOURCE

#include "x11_watch.h"
#include "proc_info.h"

#include <X11/Xlib.h>
#include <X11/extensions/Xrandr.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>

enum {
    ATOM_NET_ACTIVE_WINDOW = 0,
    ATOM_NET_CLIENT_LIST,
    ATOM_NET_WM_STATE,
    ATOM_NET_WM_STATE_FULLSCREEN,
    ATOM_NET_WM_STATE_MAXIMIZED_VERT,
    ATOM_NET_WM_STATE_MAXIMIZED_HORZ,
    ATOM_NET_WM_PID,
    ATOM_NET_WM_NAME,
    ATOM_UTF8_STRING,
    ATOM_NET_WM_WINDOW_TYPE,
    ATOM_TYPE_DESKTOP,
    ATOM_TYPE_DOCK,
    ATOM_TYPE_NOTIFICATION,
    ATOM_TYPE_SPLASH,
    ATOM_TYPE_TOOLTIP,
    ATOM_TYPE_POPUP_MENU,
    ATOM_TYPE_COMBO,
    ATOM_TYPE_DND,
    ATOM_WM_CLASS,
    ATOM_WM_NAME,
    ATOM_COUNT
};

static const char *k_atom_names[ATOM_COUNT] = {
    "_NET_ACTIVE_WINDOW",
    "_NET_CLIENT_LIST",
    "_NET_WM_STATE",
    "_NET_WM_STATE_FULLSCREEN",
    "_NET_WM_STATE_MAXIMIZED_VERT",
    "_NET_WM_STATE_MAXIMIZED_HORZ",
    "_NET_WM_PID",
    "_NET_WM_NAME",
    "UTF8_STRING",
    "_NET_WM_WINDOW_TYPE",
    "_NET_WM_WINDOW_TYPE_DESKTOP",
    "_NET_WM_WINDOW_TYPE_DOCK",
    "_NET_WM_WINDOW_TYPE_NOTIFICATION",
    "_NET_WM_WINDOW_TYPE_SPLASH",
    "_NET_WM_WINDOW_TYPE_TOOLTIP",
    "_NET_WM_WINDOW_TYPE_POPUP_MENU",
    "_NET_WM_WINDOW_TYPE_COMBO",
    "_NET_WM_WINDOW_TYPE_DND",
    "WM_CLASS",
    "WM_NAME",
};

struct gc_x11_watch {
    pthread_mutex_t mutex;
    Display *dpy;
    xcb_connection_t *xcb;
    xcb_window_t root;
    int root_width;
    int root_height;
    xcb_atom_t atoms[ATOM_COUNT];
    struct gc_monitor_rect monitors[GC_MAX_MONITORS];
    size_t monitor_count;
    int monitor_refresh_counter;
};

static xcb_atom_t intern_atom_sync(xcb_connection_t *xcb, const char *name)
{
    xcb_intern_atom_cookie_t c = xcb_intern_atom(xcb, 0, (uint16_t)strlen(name), name);
    xcb_intern_atom_reply_t *r = xcb_intern_atom_reply(xcb, c, NULL);
    xcb_atom_t atom = r ? r->atom : XCB_ATOM_NONE;
    free(r);
    return atom;
}

static void refresh_monitors_locked(gc_x11_watch_t *w)
{
    w->monitor_count = 0;
    int nmon = 0;
    if (w->dpy) {
        XRRMonitorInfo *mons = XRRGetMonitors(w->dpy, (Window)w->root, True, &nmon);
        if (mons && nmon > 0) {
            for (int i = 0; i < nmon && w->monitor_count < GC_MAX_MONITORS; ++i) {
                if (mons[i].width > 0 && mons[i].height > 0) {
                    w->monitors[w->monitor_count++] = (struct gc_monitor_rect){
                        .x = mons[i].x,
                        .y = mons[i].y,
                        .width = mons[i].width,
                        .height = mons[i].height,
                    };
                }
            }
        }
        if (mons) {
            XRRFreeMonitors(mons);
        }
    }

    if (w->monitor_count == 0 && w->root_width > 0 && w->root_height > 0) {
        w->monitors[0] = (struct gc_monitor_rect){
            .x = 0,
            .y = 0,
            .width = w->root_width,
            .height = w->root_height,
        };
        w->monitor_count = 1;
    }
}

gc_x11_watch_t *gc_x11_watch_create(void)
{
    xcb_connection_t *xcb = xcb_connect(NULL, NULL);
    if (!xcb || xcb_connection_has_error(xcb)) {
        if (xcb) xcb_disconnect(xcb);
        return NULL;
    }

    gc_x11_watch_t *w = calloc(1, sizeof(*w));
    if (!w) {
        xcb_disconnect(xcb);
        return NULL;
    }

    pthread_mutex_init(&w->mutex, NULL);
    w->xcb = xcb;
    w->dpy = XOpenDisplay(NULL);

    const xcb_setup_t *setup = xcb_get_setup(w->xcb);
    xcb_screen_iterator_t it = xcb_setup_roots_iterator(setup);
    if (it.data) {
        w->root = it.data->root;
        w->root_width = it.data->width_in_pixels;
        w->root_height = it.data->height_in_pixels;
    }

    for (size_t i = 0; i < ATOM_COUNT; ++i) {
        w->atoms[i] = intern_atom_sync(w->xcb, k_atom_names[i]);
    }
    refresh_monitors_locked(w);
    return w;
}

void gc_x11_watch_destroy(gc_x11_watch_t *w)
{
    if (!w) return;
    pthread_mutex_destroy(&w->mutex);
    if (w->dpy) {
        XCloseDisplay(w->dpy);
    }
    if (w->xcb) {
        xcb_disconnect(w->xcb);
    }
    free(w);
}

static bool get_prop_u32(xcb_connection_t *xcb, xcb_window_t win,
                         xcb_atom_t prop, xcb_atom_t type, uint32_t *out)
{
    if (prop == XCB_ATOM_NONE) return false;
    xcb_get_property_cookie_t c = xcb_get_property(xcb, 0, win, prop, type, 0, 1);
    xcb_get_property_reply_t *r = xcb_get_property_reply(xcb, c, NULL);
    bool ok = false;
    if (r && xcb_get_property_value_length(r) >= (int)sizeof(uint32_t)) {
        *out = *(uint32_t *)xcb_get_property_value(r);
        ok = true;
    }
    free(r);
    return ok;
}

static bool get_prop_str(xcb_connection_t *xcb, xcb_window_t win,
                         xcb_atom_t prop, xcb_atom_t type, char *out, size_t out_sz)
{
    out[0] = '\0';
    if (prop == XCB_ATOM_NONE || out_sz == 0) return false;
    xcb_get_property_cookie_t c = xcb_get_property(xcb, 0, win, prop, type, 0, 1024);
    xcb_get_property_reply_t *r = xcb_get_property_reply(xcb, c, NULL);
    bool ok = false;
    if (r) {
        int len = xcb_get_property_value_length(r);
        if (len > 0) {
            const char *val = (const char *)xcb_get_property_value(r);
            size_t cp = (size_t)len < (out_sz - 1) ? (size_t)len : (out_sz - 1);
            memcpy(out, val, cp);
            out[cp] = '\0';
            ok = true;
        }
        free(r);
    }
    return ok;
}

static void get_wm_class_second(xcb_connection_t *xcb, xcb_window_t win,
                                xcb_atom_t wm_class_atom, char *out, size_t out_sz)
{
    out[0] = '\0';
    if (wm_class_atom == XCB_ATOM_NONE || out_sz == 0) return;
    xcb_get_property_cookie_t c = xcb_get_property(xcb, 0, win, wm_class_atom, XCB_ATOM_STRING, 0, 256);
    xcb_get_property_reply_t *r = xcb_get_property_reply(xcb, c, NULL);
    if (r) {
        int len = xcb_get_property_value_length(r);
        if (len > 0) {
            const char *val = (const char *)xcb_get_property_value(r);
            // WM_CLASS is two NUL-terminated strings: instance\0Class\0
            size_t first_len = strnlen(val, (size_t)len);
            if (first_len + 1 < (size_t)len) {
                const char *second = val + first_len + 1;
                size_t rem = (size_t)len - (first_len + 1);
                size_t second_len = strnlen(second, rem);
                size_t cp = second_len < (out_sz - 1) ? second_len : (out_sz - 1);
                memcpy(out, second, cp);
                out[cp] = '\0';
            } else {
                size_t cp = first_len < (out_sz - 1) ? first_len : (out_sz - 1);
                memcpy(out, val, cp);
                out[cp] = '\0';
            }
        }
        free(r);
    }
}

static bool prop_atoms_contain_any(xcb_connection_t *xcb, xcb_window_t win,
                                   xcb_atom_t prop, const xcb_atom_t *targets, size_t n_targets)
{
    if (prop == XCB_ATOM_NONE) return false;
    xcb_get_property_cookie_t c = xcb_get_property(xcb, 0, win, prop, XCB_ATOM_ATOM, 0, 32);
    xcb_get_property_reply_t *r = xcb_get_property_reply(xcb, c, NULL);
    bool found = false;
    if (r) {
        int len = xcb_get_property_value_length(r);
        size_t count = (size_t)len / sizeof(xcb_atom_t);
        const xcb_atom_t *atoms = (const xcb_atom_t *)xcb_get_property_value(r);
        for (size_t i = 0; i < count && !found; ++i) {
            for (size_t j = 0; j < n_targets; ++j) {
                if (targets[j] != XCB_ATOM_NONE && atoms[i] == targets[j]) {
                    found = true;
                    break;
                }
            }
        }
        free(r);
    }
    return found;
}

bool gc_rect_covers_monitor(const struct gc_monitor_rect *m, int x, int y, int w, int h)
{
    if (!m || m->width <= 0 || m->height <= 0 || w <= 0 || h <= 0) return false;
    return x <= (m->x + 1) && y <= (m->y + 1) &&
           (x + w) >= (m->x + m->width - 1) &&
           (y + h) >= (m->y + m->height - 1);
}

bool gc_x11_watch_snapshot(gc_x11_watch_t *w, struct gc_x11_snapshot *snap)
{
    if (!w || !snap) return false;
    memset(snap, 0, sizeof(*snap));

    pthread_mutex_lock(&w->mutex);

    if (xcb_connection_has_error(w->xcb)) {
        pthread_mutex_unlock(&w->mutex);
        return false;
    }

    if ((++w->monitor_refresh_counter % 20) == 0) {
        refresh_monitors_locked(w);
    }

    uint32_t active = 0;
    if (get_prop_u32(w->xcb, w->root, w->atoms[ATOM_NET_ACTIVE_WINDOW], XCB_ATOM_WINDOW, &active)) {
        snap->active_winid = active;
    }

    const xcb_atom_t ignored_types[] = {
        w->atoms[ATOM_TYPE_DESKTOP],
        w->atoms[ATOM_TYPE_DOCK],
        w->atoms[ATOM_TYPE_NOTIFICATION],
        w->atoms[ATOM_TYPE_SPLASH],
        w->atoms[ATOM_TYPE_TOOLTIP],
        w->atoms[ATOM_TYPE_POPUP_MENU],
        w->atoms[ATOM_TYPE_COMBO],
        w->atoms[ATOM_TYPE_DND],
    };
    const size_t n_ignored_types = sizeof(ignored_types) / sizeof(ignored_types[0]);

    xcb_get_property_cookie_t cl_c = xcb_get_property(
        w->xcb, 0, w->root, w->atoms[ATOM_NET_CLIENT_LIST], XCB_ATOM_WINDOW, 0, GC_WINDOW_CAP);
    xcb_get_property_reply_t *cl_r = xcb_get_property_reply(w->xcb, cl_c, NULL);

    if (cl_r) {
        int len = xcb_get_property_value_length(cl_r);
        size_t n_wins = (size_t)len / sizeof(xcb_window_t);
        if (n_wins > GC_WINDOW_CAP) n_wins = GC_WINDOW_CAP;
        const xcb_window_t *wins = (const xcb_window_t *)xcb_get_property_value(cl_r);

        for (size_t i = 0; i < n_wins; ++i) {
            xcb_window_t win = wins[i];
            if (win == 0) continue;

            xcb_get_window_attributes_cookie_t attr_c = xcb_get_window_attributes(w->xcb, win);
            xcb_get_geometry_cookie_t geom_c = xcb_get_geometry(w->xcb, win);
            xcb_translate_coordinates_cookie_t tr_c = xcb_translate_coordinates(w->xcb, win, w->root, 0, 0);

            xcb_get_window_attributes_reply_t *attr_r = xcb_get_window_attributes_reply(w->xcb, attr_c, NULL);
            xcb_get_geometry_reply_t *geom_r = xcb_get_geometry_reply(w->xcb, geom_c, NULL);
            xcb_translate_coordinates_reply_t *tr_r = xcb_translate_coordinates_reply(w->xcb, tr_c, NULL);

            bool mapped = attr_r && attr_r->map_state == XCB_MAP_STATE_VIEWABLE;
            int gx = tr_r ? tr_r->dst_x : (geom_r ? geom_r->x : 0);
            int gy = tr_r ? tr_r->dst_y : (geom_r ? geom_r->y : 0);
            int gw = geom_r ? geom_r->width : 0;
            int gh = geom_r ? geom_r->height : 0;

            free(attr_r);
            free(geom_r);
            free(tr_r);

            if (!mapped || gw < 64 || gh < 64) {
                continue;
            }

            struct gc_x11_window *out = &snap->windows[snap->window_count];
            memset(out, 0, sizeof(*out));
            out->winid = win;
            out->x = gx;
            out->y = gy;
            out->width = gw;
            out->height = gh;

            uint32_t pid = 0;
            if (get_prop_u32(w->xcb, win, w->atoms[ATOM_NET_WM_PID], XCB_ATOM_CARDINAL, &pid)) {
                out->pid = (pid_t)pid;
                gc_get_pid_exe(out->pid, out->exe, sizeof(out->exe));
            }

            if (!get_prop_str(w->xcb, win, w->atoms[ATOM_NET_WM_NAME], w->atoms[ATOM_UTF8_STRING],
                              out->title, sizeof(out->title))) {
                get_prop_str(w->xcb, win, w->atoms[ATOM_WM_NAME], XCB_ATOM_STRING,
                             out->title, sizeof(out->title));
            }
            get_wm_class_second(w->xcb, win, w->atoms[ATOM_WM_CLASS], out->wm_class, sizeof(out->wm_class));

            bool type_ignored = prop_atoms_contain_any(
                w->xcb, win, w->atoms[ATOM_NET_WM_WINDOW_TYPE], ignored_types, n_ignored_types);
            bool exe_ignored = gc_is_process_denylisted(out->exe);
            out->is_ignored = type_ignored || exe_ignored;

            bool ewmh_fs = prop_atoms_contain_any(
                w->xcb, win, w->atoms[ATOM_NET_WM_STATE], &w->atoms[ATOM_NET_WM_STATE_FULLSCREEN], 1);
            const xcb_atom_t max_atoms[] = {
                w->atoms[ATOM_NET_WM_STATE_MAXIMIZED_VERT],
                w->atoms[ATOM_NET_WM_STATE_MAXIMIZED_HORZ],
            };
            bool is_maximized = prop_atoms_contain_any(
                w->xcb, win, w->atoms[ATOM_NET_WM_STATE], max_atoms, 2);
            bool geom_fs = false;
            for (size_t m = 0; m < w->monitor_count; ++m) {
                if (gc_rect_covers_monitor(&w->monitors[m], out->x, out->y, out->width, out->height)) {
                    geom_fs = true;
                    break;
                }
            }
            out->is_fullscreen = !out->is_ignored && (ewmh_fs || (geom_fs && !is_maximized));
            snap->window_count++;
        }
        free(cl_r);
    }

    pthread_mutex_unlock(&w->mutex);
    return true;
}

static bool snapshot_has_winid(const struct gc_x11_snapshot *snap, uint32_t winid)
{
    for (size_t i = 0; i < snap->window_count; ++i) {
        if (snap->windows[i].winid == winid) {
            return true;
        }
    }
    return false;
}

uint32_t gc_x11_watch_resolve_toplevel(gc_x11_watch_t *w, uint32_t raw_winid,
                                       const struct gc_x11_snapshot *snap)
{
    if (!raw_winid) return 0;
    if (snap && snapshot_has_winid(snap, raw_winid)) {
        return raw_winid;
    }
    if (!w) return raw_winid;

    pthread_mutex_lock(&w->mutex);
    xcb_window_t cur = raw_winid;
    xcb_window_t resolved = raw_winid;

    for (int hop = 0; hop < 16 && cur != 0 && cur != w->root; ++hop) {
        if (snap && snapshot_has_winid(snap, cur)) {
            resolved = cur;
            break;
        }
        xcb_query_tree_cookie_t c = xcb_query_tree(w->xcb, cur);
        xcb_query_tree_reply_t *r = xcb_query_tree_reply(w->xcb, c, NULL);
        if (!r) {
            break;
        }
        xcb_window_t parent = r->parent;
        free(r);
        if (parent == w->root || parent == 0) {
            resolved = cur;
            break;
        }
        cur = parent;
    }

    pthread_mutex_unlock(&w->mutex);
    return resolved;
}

bool gc_parse_window_spec(const char *spec, char *title, size_t title_sz,
                          char *wm_class, size_t class_sz,
                          char *exe, size_t exe_sz)
{
    if (title && title_sz) title[0] = '\0';
    if (wm_class && class_sz) wm_class[0] = '\0';
    if (exe && exe_sz) exe[0] = '\0';
    if (!spec || !spec[0]) return false;

    const char *sep1 = strstr(spec, "\r\n");
    if (!sep1) {
        // Legacy format: plain executable name
        if (exe && exe_sz) snprintf(exe, exe_sz, "%s", spec);
        return true;
    }

    size_t len1 = (size_t)(sep1 - spec);
    if (title && title_sz) {
        size_t cp = len1 < (title_sz - 1) ? len1 : (title_sz - 1);
        memcpy(title, spec, cp);
        title[cp] = '\0';
    }

    const char *p2 = sep1 + 2;
    const char *sep2 = strstr(p2, "\r\n");
    if (!sep2) {
        if (wm_class && class_sz) snprintf(wm_class, class_sz, "%s", p2);
        return true;
    }

    size_t len2 = (size_t)(sep2 - p2);
    if (wm_class && class_sz) {
        size_t cp = len2 < (class_sz - 1) ? len2 : (class_sz - 1);
        memcpy(wm_class, p2, cp);
        wm_class[cp] = '\0';
    }

    const char *p3 = sep2 + 2;
    if (exe && exe_sz) {
        snprintf(exe, exe_sz, "%s", p3);
    }
    return true;
}

const struct gc_x11_window *gc_match_window_in_snapshot(const struct gc_x11_snapshot *snap,
                                                        const char *title,
                                                        const char *wm_class,
                                                        const char *exe,
                                                        enum gc_match_priority priority)
{
    if (!snap || snap->window_count == 0) return NULL;

    const bool has_title = title && title[0] != '\0';
    const bool has_class = wm_class && wm_class[0] != '\0';
    const bool has_exe = exe && exe[0] != '\0';

    if (priority != GC_MATCH_EXE_ONLY && has_title) {
        for (size_t i = 0; i < snap->window_count; ++i) {
            const struct gc_x11_window *w = &snap->windows[i];
            if (w->is_ignored) continue;
            if (!strcmp(w->title, title)) {
                if ((!has_class || !strcmp(w->wm_class, wm_class)) &&
                    (!has_exe || !strcmp(w->exe, exe))) {
                    return w;
                }
            }
        }
        for (size_t i = 0; i < snap->window_count; ++i) {
            const struct gc_x11_window *w = &snap->windows[i];
            if (!w->is_ignored && !strcmp(w->title, title)) {
                return w;
            }
        }
    }

    if (priority == GC_MATCH_TITLE_CLASS && has_class) {
        for (size_t i = 0; i < snap->window_count; ++i) {
            const struct gc_x11_window *w = &snap->windows[i];
            if (!w->is_ignored && !strcmp(w->wm_class, wm_class)) {
                return w;
            }
        }
    }

    if (has_exe) {
        for (size_t i = 0; i < snap->window_count; ++i) {
            const struct gc_x11_window *w = &snap->windows[i];
            if (!w->is_ignored && !strcmp(w->exe, exe)) {
                return w;
            }
        }
    }

    return NULL;
}
