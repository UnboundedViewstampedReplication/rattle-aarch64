// SPDX-License-Identifier: Apache-2.0
#ifndef RATTLE_MACOS_PROCESS_H
#define RATTLE_MACOS_PROCESS_H

#include "linux-error.h"
#include <crt_externs.h>
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>

/* macOS gate extensions. Neither value names a Linux syscall.
   See macos/darwin/README.md for the guest ABI. */
enum { RAT_MAC_SPAWN = 0xf001, RAT_MAC_WAIT = 0xf002 };

static int64_t rat_mac_spawn(const char *path, char *const argv[]) {
    if (!path || !argv || !argv[0]) return -14;
    if (*path != '/') return -22;
    /* Do not propagate the shim's ignored SIGPIPE or subscription mask. */
    posix_spawnattr_t attr;
    int err = posix_spawnattr_init(&attr);
    if (err) { errno = err; return fail(); }
    sigset_t empty, defaults;
    sigemptyset(&empty);
    sigemptyset(&defaults);
    sigaddset(&defaults, SIGPIPE);
    err = posix_spawnattr_setsigmask(&attr, &empty);
    if (!err) err = posix_spawnattr_setsigdefault(&attr, &defaults);
    if (!err) err = posix_spawnattr_setflags(&attr,
        POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF);
    pid_t pid;
    if (!err) err = posix_spawn(&pid, path, NULL, &attr, argv, *_NSGetEnviron());
    posix_spawnattr_destroy(&attr);
    /* posix_spawn and the attribute calls return the errno value directly. */
    if (err) { errno = err; return fail(); }
    return pid;
}

static int64_t rat_mac_wait(uint64_t pid) {
    if (!pid || pid > INT32_MAX) return -22;
    int status;
    for (;;) {
        if (waitpid((pid_t)pid, &status, 0) < 0) {
            if (errno == EINTR) continue;
            return fail();
        }
        if (WIFEXITED(status)) return WEXITSTATUS(status);
        if (WIFSIGNALED(status)) return 0x100 + WTERMSIG(status);
    }
}
#endif
