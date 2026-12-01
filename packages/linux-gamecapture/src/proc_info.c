/*
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#define _GNU_SOURCE

#include "proc_info.h"

#include <ctype.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static const char *k_builtin_denylist[] = {
    "obs",
    "xfwm4",
    "Xorg",
    "Xwayland",
    "vulkaninfo",
    "glxinfo",
    "xdg-desktop-portal",
    "gnome-shell",
    "kwin_x11",
    "kwin_wayland",
    "picom",
    "compton",
    "weston",
};

static const char *path_basename_any(const char *path)
{
    if (!path || !*path) {
        return "";
    }
    const char *slash = strrchr(path, '/');
    const char *bslash = strrchr(path, '\\');
    const char *sep = slash;
    if (bslash && (!sep || bslash > sep)) {
        sep = bslash;
    }
    return sep ? (sep + 1) : path;
}

static bool is_wine_loader_name(const char *base)
{
    if (!base || !*base) {
        return false;
    }
    if (!strcmp(base, "wine") || !strcmp(base, "wine64") ||
        !strcmp(base, "wine-preloader") || !strcmp(base, "wine64-preloader")) {
        return true;
    }
    return strncmp(base, "wine", 4) == 0;
}

void gc_extract_exe_from_paths(const char *exe_path, const char *cmdline_arg0,
                               const char *comm, char *out, size_t out_size)
{
    if (!out || out_size == 0) {
        return;
    }
    out[0] = '\0';

    const char *exe_base = path_basename_any(exe_path);
    const char *chosen = exe_base;

    if (is_wine_loader_name(exe_base)) {
        const char *arg0_base = path_basename_any(cmdline_arg0);
        if (arg0_base[0] != '\0') {
            chosen = arg0_base;
        } else if (comm && comm[0] != '\0') {
            chosen = comm;
        }
    } else if (chosen[0] == '\0' && comm && comm[0] != '\0') {
        chosen = comm;
    }

    if (chosen && chosen[0] != '\0') {
        snprintf(out, out_size, "%s", chosen);
    }
}

static void read_trimmed_file(const char *path, char *buf, size_t buf_size)
{
    buf[0] = '\0';
    FILE *f = fopen(path, "rb");
    if (!f) {
        return;
    }
    size_t n = fread(buf, 1, buf_size - 1, f);
    fclose(f);
    buf[n] = '\0';
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r' || buf[n - 1] == '\0')) {
        buf[--n] = '\0';
    }
}

static void read_cmdline_arg0(const char *path, char *buf, size_t buf_size)
{
    buf[0] = '\0';
    FILE *f = fopen(path, "rb");
    if (!f) {
        return;
    }
    size_t n = fread(buf, 1, buf_size - 1, f);
    fclose(f);
    buf[n] = '\0';
    // cmdline arguments are NUL-separated; buf[0..first NUL] is arg0
    // Trim whitespace/CR/LF just in case
    size_t len = strlen(buf);
    while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r')) {
        buf[--len] = '\0';
    }
}

bool gc_get_pid_exe(pid_t pid, char *out, size_t out_size)
{
    if (!out || out_size == 0) {
        return false;
    }
    out[0] = '\0';

    if (pid == 0) {
        const char *custom_name = getenv("GAME_CAPTURE_NAME");
        if (custom_name && custom_name[0] != '\0') {
            snprintf(out, out_size, "%s", custom_name);
            return true;
        }
    }

    char exe_link_path[64];
    char cmdline_path[64];
    char comm_path[64];
    if (pid <= 0) {
        snprintf(exe_link_path, sizeof(exe_link_path), "/proc/self/exe");
        snprintf(cmdline_path, sizeof(cmdline_path), "/proc/self/cmdline");
        snprintf(comm_path, sizeof(comm_path), "/proc/self/comm");
    } else {
        snprintf(exe_link_path, sizeof(exe_link_path), "/proc/%d/exe", (int)pid);
        snprintf(cmdline_path, sizeof(cmdline_path), "/proc/%d/cmdline", (int)pid);
        snprintf(comm_path, sizeof(comm_path), "/proc/%d/comm", (int)pid);
    }

    char exe_target[PATH_MAX];
    exe_target[0] = '\0';
    ssize_t n = readlink(exe_link_path, exe_target, sizeof(exe_target) - 1);
    if (n > 0) {
        exe_target[n] = '\0';
    }

    char arg0[PATH_MAX];
    read_cmdline_arg0(cmdline_path, arg0, sizeof(arg0));

    char comm[256];
    read_trimmed_file(comm_path, comm, sizeof(comm));

    gc_extract_exe_from_paths(exe_target, arg0, comm, out, out_size);
    return out[0] != '\0';
}

static char *trim_whitespace(char *s)
{
    while (*s && isspace((unsigned char)*s)) {
        s++;
    }
    size_t len = strlen(s);
    while (len > 0 && isspace((unsigned char)s[len - 1])) {
        s[--len] = '\0';
    }
    return s;
}

bool gc_is_process_denylisted_with_file(const char *exe_name, const char *denylist_path)
{
    if (!exe_name || exe_name[0] == '\0') {
        return false;
    }

    const size_t n_builtin = sizeof(k_builtin_denylist) / sizeof(k_builtin_denylist[0]);
    for (size_t i = 0; i < n_builtin; i++) {
        if (!strcmp(exe_name, k_builtin_denylist[i])) {
            return true;
        }
    }

    if (!denylist_path || denylist_path[0] == '\0') {
        return false;
    }

    int fd = open(denylist_path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) {
        return false;
    }

    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size < 0 || st.st_size > (1024 * 1024)) {
        close(fd);
        return false;
    }

    int flags = fcntl(fd, F_GETFL, 0);
    if (flags >= 0 && (flags & O_NONBLOCK)) {
        if (fcntl(fd, F_SETFL, flags & ~O_NONBLOCK) < 0) {
            close(fd);
            return false;
        }
    }

    FILE *f = fdopen(fd, "r");
    if (!f) {
        close(fd);
        return false;
    }

    char line[512];
    bool matched = false;
    while (fgets(line, sizeof(line), f)) {
        char *hash = strchr(line, '#');
        if (hash) {
            *hash = '\0';
        }
        char *trimmed = trim_whitespace(line);
        if (trimmed[0] != '\0' && !strcmp(exe_name, trimmed)) {
            matched = true;
            break;
        }
    }
    fclose(f);
    return matched;
}

bool gc_is_process_denylisted(const char *exe_name)
{
    char path[PATH_MAX];
    const char *xdg_config = getenv("XDG_CONFIG_HOME");
    if (xdg_config && xdg_config[0] == '/') {
        int n = snprintf(path, sizeof(path), "%s/gamecapture/denylist.txt", xdg_config);
        if (n > 0 && (size_t)n < sizeof(path)) {
            return gc_is_process_denylisted_with_file(exe_name, path);
        }
    }

    const char *home = getenv("HOME");
    if (home && home[0] != '\0') {
        int n = snprintf(path, sizeof(path), "%s/.config/gamecapture/denylist.txt", home);
        if (n > 0 && (size_t)n < sizeof(path)) {
            return gc_is_process_denylisted_with_file(exe_name, path);
        }
    }
    return gc_is_process_denylisted_with_file(exe_name, NULL);
}
