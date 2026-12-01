/*
 * Copyright (C) 2026 NoobFromUA
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <sys/types.h>

void gc_extract_exe_from_paths(const char *exe_path, const char *cmdline_arg0,
                               const char *comm, char *out, size_t out_size);

bool gc_get_pid_exe(pid_t pid, char *out, size_t out_size);

bool gc_is_process_denylisted(const char *exe_name);

bool gc_is_process_denylisted_with_file(const char *exe_name, const char *denylist_path);
