// SPDX-License-Identifier: Apache-2.0
// Slow storage, and a process that dies at a chosen call to it. host.py is
// started with this library inserted and names the one folder that it touches.
#ifndef WRAP
#include <sys/param.h>
#define WRAP(type, name, ...) \
    static type my_##name(__VA_ARGS__); \
    __attribute__((used, section("__DATA,__interpose"))) \
    static const void *const swap_##name[2] = {(void *)my_##name, (void *)name}; \
    static type my_##name(__VA_ARGS__)
#define REAL(name) name
#define PATH_OF(fd, path) (fcntl(fd, F_GETPATH, path) == 0)
#define SYNCS(command) ((command) == F_FULLFSYNC || (command) == F_BARRIERFSYNC)
#endif
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static char root[4096];
static size_t length;
static atomic_long calls, fatal;
static long slow, stall, every;
static int record = -1;

// Below `folder`, die before call number `kill` (0 for never), or stop there until
// someone continues the process if the number is negative. Each sync takes
// up to `slow` microseconds, another call a tenth. One sync in `one_in` takes
// `stalled`. Every call is noted in the file `log`, unless that is negative.
void storage_start(const char *folder, long kill, long slowest, long stalled, long one_in, int log) {
    snprintf(root, sizeof root, "%s/", folder);
    slow = slowest, stall = stalled, every = one_in, record = log;
    atomic_store(&calls, 0);
    atomic_store(&fatal, kill);
    length = strlen(root);
}

long storage_calls(void) { return atomic_load(&calls); }

static void step(const char *name, const char *path, int sync) {
    if (!length || strncmp(path, root, length)) return;
    long mine = atomic_fetch_add(&calls, 1) + 1;
    if (record >= 0) dprintf(record, "%ld %s %s\n", mine, name, path + length);
    if (mine == labs(atomic_load(&fatal))) {
        kill(getpid(), fatal > 0 ? SIGKILL : SIGSTOP);
        while (fatal > 0) pause();
        usleep(10000);  // The other threads stop first, then this one, here at the latest.
    }
    if (sync && every && arc4random_uniform((unsigned)every) == 0) usleep((unsigned)stall);
    if (slow) usleep(arc4random_uniform((unsigned)(sync ? slow : slow / 10) + 1));
}

static void step_fd(const char *name, int fd, int sync) {
    char path[4096];
    int before = errno;
    if (length && fd != record && PATH_OF(fd, path)) step(name, path, sync);
    errno = before;
}

WRAP(int, open, const char *path, int flags, ...) {
    va_list rest;
    va_start(rest, flags);
    int mode = flags & O_CREAT ? va_arg(rest, int) : 0;
    va_end(rest);
    if (flags & O_TRUNC || (flags & O_CREAT && access(path, F_OK))) step("create", path, 0);
    return REAL(open)(path, flags, mode);
}
WRAP(int, fcntl, int fd, int command, ...) {
    va_list rest;
    va_start(rest, command);
    void *argument = va_arg(rest, void *);
    va_end(rest);
    if (SYNCS(command)) step_fd("sync", fd, 1);
    return REAL(fcntl)(fd, command, argument);
}
WRAP(ssize_t, write, int fd, const void *data, size_t size) {
    step_fd("write", fd, 0);
    return REAL(write)(fd, data, size);
}
WRAP(ssize_t, pwrite, int fd, const void *data, size_t size, off_t at) {
    step_fd("write", fd, 0);
    return REAL(pwrite)(fd, data, size, at);
}
WRAP(int, ftruncate, int fd, off_t size) {
    step_fd("truncate", fd, 0);
    return REAL(ftruncate)(fd, size);
}
WRAP(int, fsync, int fd) {
    step_fd("sync", fd, 1);
    return REAL(fsync)(fd);
}
WRAP(int, unlink, const char *path) {
    step("unlink", path, 0);
    return REAL(unlink)(path);
}
WRAP(int, rename, const char *from, const char *to) {
    step("rename", to, 0);
    return REAL(rename)(from, to);
}
WRAP(int, renamex_np, const char *from, const char *to, unsigned flags) {
    step("exchange", to, 0);
    return REAL(renamex_np)(from, to, flags);
}
WRAP(int, link, const char *from, const char *to) {
    step("link", to, 0);
    return REAL(link)(from, to);
}
WRAP(int, mkdir, const char *path, mode_t mode) {
    step("mkdir", path, 0);
    return REAL(mkdir)(path, mode);
}
