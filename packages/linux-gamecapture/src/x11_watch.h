/*
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

#define GC_WINDOW_CAP 128
#define GC_MAX_MONITORS 16

enum gc_match_priority {
    GC_MATCH_TITLE_CLASS = 0,
    GC_MATCH_TITLE_EXE = 1,
    GC_MATCH_EXE_ONLY = 2,
};

struct gc_monitor_rect {
    int x;
    int y;
    int width;
    int height;
};

struct gc_x11_window {
    uint32_t winid;
    pid_t pid;
    int x;
    int y;
    int width;
    int height;
    bool is_fullscreen;
    bool is_ignored;
    char title[256];
    char wm_class[128];
    char exe[128];
};

struct gc_x11_snapshot {
    uint32_t active_winid;
    size_t window_count;
    struct gc_x11_window windows[GC_WINDOW_CAP];
};

typedef struct gc_x11_watch gc_x11_watch_t;

gc_x11_watch_t *gc_x11_watch_create(void);
void gc_x11_watch_destroy(gc_x11_watch_t *w);

bool gc_x11_watch_snapshot(gc_x11_watch_t *w, struct gc_x11_snapshot *snap);

uint32_t gc_x11_watch_resolve_toplevel(gc_x11_watch_t *w, uint32_t raw_winid,
                                       const struct gc_x11_snapshot *snap);

bool gc_parse_window_spec(const char *spec, char *title, size_t title_sz,
                          char *wm_class, size_t class_sz,
                          char *exe, size_t exe_sz);

bool gc_rect_covers_monitor(const struct gc_monitor_rect *m, int x, int y, int w, int h);

const struct gc_x11_window *gc_match_window_in_snapshot(const struct gc_x11_snapshot *snap,
                                                        const char *title,
                                                        const char *wm_class,
                                                        const char *exe,
                                                        enum gc_match_priority priority);
