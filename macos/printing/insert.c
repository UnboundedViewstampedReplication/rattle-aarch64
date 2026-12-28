// SPDX-License-Identifier: Apache-2.0
/* Inserted into a Mac program: writes down each write that it asks of libSystem, and how many
   system calls the kernel counted for it. It needs no rights and changes no setting.
     RAT_RECORD     an existing file with room for the records
     RAT_SHORT      no write takes more than this many bytes
     RAT_INTERRUPT  every write of this number ends with EINTR and does nothing */
#include <errno.h>
#include <fcntl.h>
#include <mach/mach.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <unistd.h>

#include "record.h"

static struct header *header;
static struct record *records;
static uint64_t room, before, most = UINT64_MAX, interrupt;

/* The kernel's own count for this process. */
static uint64_t calls(void) {
    task_events_info_data_t events;
    mach_msg_type_number_t size = TASK_EVENTS_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_EVENTS_INFO, (task_info_t)&events, &size)) abort();
    return (uint32_t)events.syscalls_unix;
}

/* The writes of a program with one thread. */
static struct record *next(int fd, uint64_t asked) {
    if (!header) return NULL;
    if (header->writes == room) abort();
    struct record *it = &records[header->writes++];
    it->fd = fd;
    it->asked = asked;
    return it;
}
static ssize_t done(struct record *it, ssize_t taken) {
    if (!it) return taken;
    it->taken = taken;
    it->error = taken < 0 ? errno : 0;
    return taken;
}
static int interrupted(void) {
    if (!header || !interrupt || header->writes % interrupt) return 0;
    errno = EINTR;
    return 1;
}

static ssize_t on_write(int fd, const void *p, size_t n) {
    struct record *it = next(fd, n);
    return done(it, interrupted() ? -1 : write(fd, p, n < most ? n : most));
}
static ssize_t on_pwrite(int fd, const void *p, size_t n, off_t at) {
    struct record *it = next(fd, n);
    return done(it, interrupted() ? -1 : pwrite(fd, p, n < most ? n : most, at));
}
static ssize_t on_writev(int fd, const struct iovec *list, int count) {
    uint64_t n = 0;
    for (int i = 0; i < count; ++i) n += list[i].iov_len;
    struct record *it = next(fd, n);
    if (interrupted()) return done(it, -1);
    while (count > 1 && !list->iov_len) ++list, --count;
    return done(it, n > most ? write(fd, list->iov_base, list->iov_len < most ? list->iov_len : most)
                             : writev(fd, list, count));
}

static void finish(void) {
    if (header && !header->calls) header->calls = calls() - before;
}
static void on_exit_now(int status) __attribute__((noreturn));
static void on_exit_now(int status) {
    finish();
    _exit(status);
}

static uint64_t number(const char *name, uint64_t otherwise) {
    const char *text = getenv(name);
    return text ? strtoull(text, NULL, 10) : otherwise;
}
__attribute__((constructor)) static void start(void) {
    const char *path = getenv("RAT_RECORD");
    struct stat status;
    if (!path) return;
    int fd = open(path, O_RDWR);
    if (fd < 0 || fstat(fd, &status)) abort();
    header = mmap(NULL, status.st_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (header == MAP_FAILED) abort();
    close(fd);
    records = (struct record *)(header + 1);
    room = (status.st_size - sizeof *header) / sizeof *records;
    most = number("RAT_SHORT", UINT64_MAX);
    interrupt = number("RAT_INTERRUPT", 0);
    if (atexit(finish)) abort();
    before = calls();
    for (int i = 0; i < PROBES; ++i) getppid();
    header->probe = calls() - before;
    before = calls();
}

#define SWAP(ours, theirs) { (const void *)ours, (const void *)theirs }
__attribute__((used, section("__DATA,__interpose"))) static const void *swaps[][2] = {
    SWAP(on_write, write), SWAP(on_pwrite, pwrite), SWAP(on_writev, writev), SWAP(on_exit_now, _exit),
};
