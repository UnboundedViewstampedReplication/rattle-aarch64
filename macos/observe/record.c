// SPDX-License-Identifier: Apache-2.0
// Inserted into a built program: writes down what the program itself asks libSystem for.
#include <dlfcn.h>
#include <crt_externs.h>
#include <os/os_sync_wait_on_address.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

static void note(const void *from, const char *line) {
    Dl_info info;
    const char *path = getenv("RAT_RECORD");
    if (!path || !dladdr(from, &info) || info.dli_fbase != (const void *)_NSGetMachExecuteHeader()) return;
    FILE *out = fopen(path, "a");
    if (!out) return;
    fputs(line, out);
    fclose(out);
}
#define NOTE(...) do { char line[256]; snprintf(line, sizeof line, __VA_ARGS__); \
    note(__builtin_return_address(0), line); } while (0)

static ssize_t on_write(int fd, const void *p, size_t n) {
    if (fd == 1) NOTE("write 1 %zu %.*s", n, (int)(n < 100 ? n : 100), (const char *)p);
    return write(fd, p, n);
}
static void *on_mmap(void *at, size_t n, int prot, int flags, int fd, off_t offset) {
    NOTE("mmap %zu %d %d %d\n", n, prot, flags, fd);
    return mmap(at, n, prot, flags, fd, offset);
}
static int on_create(pthread_t *t, const pthread_attr_t *a, void *(*f)(void *), void *x) {
    NOTE("thread\n");
    return pthread_create(t, a, f, x);
}
static int on_sleep(const struct timespec *t, struct timespec *left) {
    NOTE("sleep %ld %ld\n", t->tv_sec, t->tv_nsec);
    return nanosleep(t, left);
}
static int on_wait(void *at, uint64_t value, size_t size, os_sync_wait_on_address_flags_t flags) {
    NOTE("wait %p %llu %zu\n", at, value, size);
    return os_sync_wait_on_address(at, value, size, flags);
}
static int on_wake(void *at, size_t size, os_sync_wake_by_address_flags_t flags) {
    NOTE("wake %p %zu\n", at, size);
    return os_sync_wake_by_address_any(at, size, flags);
}
static int on_wake_all(void *at, size_t size, os_sync_wake_by_address_flags_t flags) {
    NOTE("wake %p %zu\n", at, size);
    return os_sync_wake_by_address_all(at, size, flags);
}
static void on_exit_now(int status) __attribute__((noreturn));
static void on_exit_now(int status) {
    NOTE("exit %d\n", status);
    _exit(status);
}

#define SWAP(ours, theirs) { (const void *)ours, (const void *)theirs }
__attribute__((used, section("__DATA,__interpose"))) static const void *swaps[][2] = {
    SWAP(on_write, write), SWAP(on_mmap, mmap), SWAP(on_create, pthread_create),
    SWAP(on_sleep, nanosleep), SWAP(on_wait, os_sync_wait_on_address),
    SWAP(on_wake, os_sync_wake_by_address_any),
    SWAP(on_wake_all, os_sync_wake_by_address_all), SWAP(on_exit_now, _exit),
};
