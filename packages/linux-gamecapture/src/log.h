/*
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static inline int gc_dupfd_cloexec(int fd)
{
    return fcntl(fd, F_DUPFD_CLOEXEC, 3);
}

static inline int64_t gc_time_ns(void)
{
    struct timespec tv;
#if defined(CLOCK_MONOTONIC_RAW)
    clock_gettime(CLOCK_MONOTONIC_RAW, &tv);
#else
    clock_gettime(CLOCK_MONOTONIC, &tv);
#endif
    return (int64_t)tv.tv_nsec + (int64_t)tv.tv_sec * INT64_C(1000000000);
}

static inline bool gc_debug_enabled(void)
{
    static int enabled = -1;
    if (enabled == -1) {
        const char *env = getenv("GAME_CAPTURE_DEBUG");
        enabled = (env && atoi(env) == 1) ? 1 : 0;
    }
    return enabled == 1;
}

#define gc_log(fmt, ...)                                                    \
    do {                                                                    \
        if (gc_debug_enabled())                                             \
            fprintf(stderr, "[linux-gamecapture] " fmt "\n", ##__VA_ARGS__); \
    } while (0)
