#define _GNU_SOURCE

#include "proc_info.h"
#include "protocol.h"
#include "x11_watch.h"

#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void test_protocol_sizes(void)
{
    assert(sizeof(struct gc_client_info) == GC_CLIENT_INFO_SIZE);
    assert(sizeof(struct gc_control_msg) == GC_CONTROL_MSG_SIZE);
    assert(sizeof(struct gc_texture_msg) == GC_TEXTURE_MSG_SIZE);
}

static void test_exe_extraction(void)
{
    char out[128];

    gc_extract_exe_from_paths("/usr/bin/dota2", "/usr/bin/dota2", "dota2", out, sizeof(out));
    assert(strcmp(out, "dota2") == 0);

    gc_extract_exe_from_paths(
        "/home/test/proton/bin/wine64-preloader",
        "C:\\Program Files (x86)\\Overwatch\\_retail_\\Overwatch.exe",
        "Overwatch.exe",
        out, sizeof(out));
    assert(strcmp(out, "Overwatch.exe") == 0);

    gc_extract_exe_from_paths(
        "/opt/proton/bin/wine",
        "Z:/games/GTAIV/GTAIV.exe",
        "MainThread",
        out, sizeof(out));
    assert(strcmp(out, "GTAIV.exe") == 0);

    gc_extract_exe_from_paths(
        "/opt/proton/bin/wine-preloader",
        "",
        "Fallback.exe",
        out, sizeof(out));
    assert(strcmp(out, "Fallback.exe") == 0);
}

static void test_denylist(void)
{
    assert(gc_is_process_denylisted_with_file("obs", NULL));
    assert(gc_is_process_denylisted_with_file("vulkaninfo", NULL));
    assert(gc_is_process_denylisted_with_file("xfwm4", NULL));
    assert(!gc_is_process_denylisted_with_file("dota2", NULL));

    char tmp[] = "/tmp/gc-deny-XXXXXX";
    int fd = mkstemp(tmp);
    assert(fd >= 0);
    const char *body = "# comment\n\n  my_custom_tool  # inline comment\nlauncher.exe\n";
    ssize_t wr = write(fd, body, strlen(body));
    assert(wr == (ssize_t)strlen(body));
    close(fd);

    assert(gc_is_process_denylisted_with_file("my_custom_tool", tmp));
    assert(gc_is_process_denylisted_with_file("launcher.exe", tmp));
    assert(!gc_is_process_denylisted_with_file("comment", tmp));
    assert(!gc_is_process_denylisted_with_file("cs2", tmp));
    unlink(tmp);
}

static void test_window_matching(void)
{
    char t[256], c[128], e[128];
    assert(gc_parse_window_spec("My Game\r\nmygame\r\nMyGame.exe", t, sizeof(t), c, sizeof(c), e, sizeof(e)));
    assert(strcmp(t, "My Game") == 0);
    assert(strcmp(c, "mygame") == 0);
    assert(strcmp(e, "MyGame.exe") == 0);

    assert(gc_parse_window_spec("dota2", t, sizeof(t), c, sizeof(c), e, sizeof(e)));
    assert(t[0] == '\0' && c[0] == '\0' && strcmp(e, "dota2") == 0);

    struct gc_x11_snapshot snap;
    memset(&snap, 0, sizeof(snap));
    snap.window_count = 3;

    snap.windows[0] = (struct gc_x11_window){
        .winid = 100, .is_ignored = true,
        .title = "Launcher", .wm_class = "obs", .exe = "obs",
    };
    snap.windows[1] = (struct gc_x11_window){
        .winid = 200, .is_ignored = false,
        .title = "Game - Lobby", .wm_class = "game_class", .exe = "game.exe",
    };
    snap.windows[2] = (struct gc_x11_window){
        .winid = 300, .is_ignored = false,
        .title = "Other", .wm_class = "other_class", .exe = "other.exe",
    };

    const struct gc_x11_window *m = gc_match_window_in_snapshot(
        &snap, "Game - Match", "game_class", "game.exe", GC_MATCH_TITLE_CLASS);
    assert(m && m->winid == 200);

    m = gc_match_window_in_snapshot(
        &snap, "Game - Match", "wrong_class", "game.exe", GC_MATCH_TITLE_CLASS);
    assert(m && m->winid == 200);

    m = gc_match_window_in_snapshot(
        &snap, "Wrong", "wrong_class", "other.exe", GC_MATCH_EXE_ONLY);
    assert(m && m->winid == 300);

    m = gc_match_window_in_snapshot(
        &snap, "Launcher", "obs", "obs", GC_MATCH_TITLE_CLASS);
    assert(m == NULL);
}

static void test_fullscreen_bounds(void)
{
    struct gc_monitor_rect mon = {.x = 0, .y = 0, .width = 3840, .height = 2160};
    // Maximized window above a 40px taskbar on 4K must NOT count as fullscreen
    assert(!gc_rect_covers_monitor(&mon, 0, 0, 3840, 2120));
    // Exact borderless fullscreen on 4K must count as fullscreen
    assert(gc_rect_covers_monitor(&mon, 0, 0, 3840, 2160));
    // Secondary monitor offset bounds
    struct gc_monitor_rect mon2 = {.x = 3840, .y = 0, .width = 1920, .height = 1080};
    assert(gc_rect_covers_monitor(&mon2, 3840, 0, 1920, 1080));
    assert(!gc_rect_covers_monitor(&mon2, 3840, 0, 1920, 1040));
}

static void test_denylist_security(void)
{
    char tmpl[] = "/tmp/gc-deny-sec-XXXXXX";
    char *dir = mkdtemp(tmpl);
    assert(dir != NULL);

    // 1. Symlink rejection (O_NOFOLLOW)
    char real_file[PATH_MAX], sym_file[PATH_MAX];
    snprintf(real_file, sizeof(real_file), "%s/real.txt", dir);
    snprintf(sym_file, sizeof(sym_file), "%s/sym.txt", dir);
    int fd = open(real_file, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    assert(fd >= 0);
    const char *sbody = "symlinked_game\n";
    assert(write(fd, sbody, strlen(sbody)) == (ssize_t)strlen(sbody));
    close(fd);
    assert(symlink(real_file, sym_file) == 0);
    assert(gc_is_process_denylisted_with_file("symlinked_game", real_file));
    assert(!gc_is_process_denylisted_with_file("symlinked_game", sym_file));

    // 2. Oversized (> 1 MiB) rejection, exact 1 MiB allowed
    char big_file[PATH_MAX], ok_file[PATH_MAX];
    snprintf(big_file, sizeof(big_file), "%s/big.txt", dir);
    snprintf(ok_file, sizeof(ok_file), "%s/ok1m.txt", dir);
    fd = open(big_file, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    assert(fd >= 0);
    const char *bbody = "oversized_game\n";
    assert(write(fd, bbody, strlen(bbody)) == (ssize_t)strlen(bbody));
    assert(ftruncate(fd, (1024 * 1024) + 1) == 0);
    close(fd);
    assert(!gc_is_process_denylisted_with_file("oversized_game", big_file));

    fd = open(ok_file, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    assert(fd >= 0);
    const char *obody = "exact_1mib_game\n";
    assert(write(fd, obody, strlen(obody)) == (ssize_t)strlen(obody));
    assert(ftruncate(fd, 1024 * 1024) == 0);
    close(fd);
    assert(gc_is_process_denylisted_with_file("exact_1mib_game", ok_file));

    // 3. Non-regular file rejection (directory & FIFO with O_NONBLOCK)
    char sub_dir[PATH_MAX], fifo_path[PATH_MAX];
    snprintf(sub_dir, sizeof(sub_dir), "%s/subdir", dir);
    snprintf(fifo_path, sizeof(fifo_path), "%s/deny.fifo", dir);
    assert(mkdir(sub_dir, 0700) == 0);
    assert(mkfifo(fifo_path, 0600) == 0);
    assert(!gc_is_process_denylisted_with_file("any_game", sub_dir));
    assert(!gc_is_process_denylisted_with_file("any_game", fifo_path));

    // 4. $XDG_CONFIG_HOME precedence over $HOME
    char home_dir[512], home_cfg[600], home_deny[640];
    char xdg_dir[512], xdg_cfg[600];
    snprintf(home_dir, sizeof(home_dir), "%s/home", dir);
    snprintf(home_cfg, sizeof(home_cfg), "%s/.config", home_dir);
    snprintf(home_deny, sizeof(home_deny), "%s/gamecapture", home_cfg);
    snprintf(xdg_dir, sizeof(xdg_dir), "%s/xdg", dir);
    snprintf(xdg_cfg, sizeof(xdg_cfg), "%s/gamecapture", xdg_dir);
    assert(mkdir(home_dir, 0700) == 0 && mkdir(home_cfg, 0700) == 0 && mkdir(home_deny, 0700) == 0);
    assert(mkdir(xdg_dir, 0700) == 0 && mkdir(xdg_cfg, 0700) == 0);

    char home_file[700], xdg_file[700];
    snprintf(home_file, sizeof(home_file), "%s/denylist.txt", home_deny);
    snprintf(xdg_file, sizeof(xdg_file), "%s/denylist.txt", xdg_cfg);
    fd = open(home_file, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    assert(fd >= 0);
    assert(write(fd, "home_only_app\n", 14) == 14);
    close(fd);
    fd = open(xdg_file, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    assert(fd >= 0);
    assert(write(fd, "xdg_only_app\n", 13) == 13);
    close(fd);

    char *old_home = getenv("HOME") ? strdup(getenv("HOME")) : NULL;
    char *old_xdg = getenv("XDG_CONFIG_HOME") ? strdup(getenv("XDG_CONFIG_HOME")) : NULL;

    assert(setenv("HOME", home_dir, 1) == 0);
    assert(setenv("XDG_CONFIG_HOME", xdg_dir, 1) == 0);
    assert(gc_is_process_denylisted("xdg_only_app"));
    assert(!gc_is_process_denylisted("home_only_app"));

    assert(unsetenv("XDG_CONFIG_HOME") == 0);
    assert(gc_is_process_denylisted("home_only_app"));
    assert(!gc_is_process_denylisted("xdg_only_app"));

    assert(setenv("XDG_CONFIG_HOME", "", 1) == 0);
    assert(gc_is_process_denylisted("home_only_app"));

    assert(setenv("XDG_CONFIG_HOME", "relative/cfg", 1) == 0);
    assert(gc_is_process_denylisted("home_only_app"));

    if (old_home) { setenv("HOME", old_home, 1); free(old_home); } else { unsetenv("HOME"); }
    if (old_xdg) { setenv("XDG_CONFIG_HOME", old_xdg, 1); free(old_xdg); } else { unsetenv("XDG_CONFIG_HOME"); }

    unlink(home_file); rmdir(home_deny); rmdir(home_cfg); rmdir(home_dir);
    unlink(xdg_file); rmdir(xdg_cfg); rmdir(xdg_dir);
    unlink(fifo_path); rmdir(sub_dir);
    unlink(ok_file); unlink(big_file); unlink(sym_file); unlink(real_file);
    rmdir(dir);
}

static void test_runtime_socket_path(void)
{
    char out[sizeof(((struct sockaddr_un *)0)->sun_path)];
    char tmpl[] = "/tmp/gc-rt-XXXXXX";
    char *base = mkdtemp(tmpl);
    assert(base != NULL);

    char safe_dir[256], bad_mode_dir[256], sym_dir[256], sym_dir_slash[256];
    char reg_file[256], missing_dir[256];
    snprintf(safe_dir, sizeof(safe_dir), "%s/safe", base);
    snprintf(bad_mode_dir, sizeof(bad_mode_dir), "%s/badmode", base);
    snprintf(sym_dir, sizeof(sym_dir), "%s/sym", base);
    snprintf(sym_dir_slash, sizeof(sym_dir_slash), "%s/sym/", base);
    snprintf(reg_file, sizeof(reg_file), "%s/file", base);
    snprintf(missing_dir, sizeof(missing_dir), "%s/does_not_exist", base);

    assert(mkdir(safe_dir, 0700) == 0);
    assert(chmod(safe_dir, 0700) == 0);
    assert(mkdir(bad_mode_dir, 0755) == 0);
    assert(chmod(bad_mode_dir, 0755) == 0);
    assert(symlink(safe_dir, sym_dir) == 0);
    int fd = open(reg_file, O_WRONLY | O_CREAT | O_TRUNC, 0700);
    assert(fd >= 0);
    close(fd);

    // Invalid inputs
    assert(!gc_validate_runtime_socket_path(NULL, out, sizeof(out)));
    assert(!gc_validate_runtime_socket_path("", out, sizeof(out)));
    assert(!gc_validate_runtime_socket_path("relative/path", out, sizeof(out)));
    assert(!gc_validate_runtime_socket_path("/", out, sizeof(out)));
    assert(!gc_validate_runtime_socket_path(missing_dir, out, sizeof(out)));
    assert(!gc_validate_runtime_socket_path(reg_file, out, sizeof(out)));
    assert(!gc_validate_runtime_socket_path(sym_dir, out, sizeof(out)));
    assert(!gc_validate_runtime_socket_path(sym_dir_slash, out, sizeof(out)));
    assert(!gc_validate_runtime_socket_path(bad_mode_dir, out, sizeof(out)));

    assert(chmod(bad_mode_dir, 0750) == 0);
    assert(!gc_validate_runtime_socket_path(bad_mode_dir, out, sizeof(out)));
    assert(chmod(bad_mode_dir, 0777) == 0);
    assert(!gc_validate_runtime_socket_path(bad_mode_dir, out, sizeof(out)));
    assert(chmod(bad_mode_dir, 0500) == 0);
    assert(!gc_validate_runtime_socket_path(bad_mode_dir, out, sizeof(out)));

    // Oversized sun_path check
    char long_parent[256];
    snprintf(long_parent, sizeof(long_parent), "%s/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", base);
    assert(mkdir(long_parent, 0700) == 0);
    assert(chmod(long_parent, 0700) == 0);
    assert(strlen(long_parent) + 1 + strlen(GC_SOCKET_FILENAME) >= sizeof(out));
    assert(!gc_validate_runtime_socket_path(long_parent, out, sizeof(out)));
    rmdir(long_parent);

    // Valid directory (never abstract '\0')
    assert(gc_validate_runtime_socket_path(safe_dir, out, sizeof(out)));
    assert(out[0] == '/');
    char expected[512];
    snprintf(expected, sizeof(expected), "%s/%s", safe_dir, GC_SOCKET_FILENAME);
    assert(strcmp(out, expected) == 0);

    // Trailing slash on real safe dir works
    char safe_slash[512];
    snprintf(safe_slash, sizeof(safe_slash), "%s/", safe_dir);
    assert(gc_validate_runtime_socket_path(safe_slash, out, sizeof(out)));
    assert(strcmp(out, expected) == 0);

    // Environment lookup refuses missing / unsafe XDG_RUNTIME_DIR (no /tmp fallback)
    char *old_rt = getenv("XDG_RUNTIME_DIR") ? strdup(getenv("XDG_RUNTIME_DIR")) : NULL;
    assert(unsetenv("XDG_RUNTIME_DIR") == 0);
    assert(!gc_get_socket_path(out, sizeof(out)));

    assert(setenv("XDG_RUNTIME_DIR", bad_mode_dir, 1) == 0);
    assert(!gc_get_socket_path(out, sizeof(out)));

    assert(setenv("XDG_RUNTIME_DIR", safe_dir, 1) == 0);
    assert(gc_get_socket_path(out, sizeof(out)));
    assert(strcmp(out, expected) == 0);

    if (old_rt) { setenv("XDG_RUNTIME_DIR", old_rt, 1); free(old_rt); } else { unsetenv("XDG_RUNTIME_DIR"); }

    unlink(reg_file);
    unlink(sym_dir);
    rmdir(bad_mode_dir);
    rmdir(safe_dir);
    rmdir(base);
}

int main(void)
{
    test_protocol_sizes();
    test_exe_extraction();
    test_denylist();
    test_denylist_security();
    test_runtime_socket_path();
    test_window_matching();
    test_fullscreen_bounds();
    printf("test_unit: ALL PASSED\n");
    return 0;
}
