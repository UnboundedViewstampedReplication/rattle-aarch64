// SPDX-License-Identifier: Apache-2.0
// What the Mac shim hands a program as `struct stat` and `struct epoll_event`, against AArch64 Linux's.
// On Linux this prints the layouts, flags and count limits from the headers and the kernel. On a Mac it
// runs the shim's own conversions and checks each field where those lines say it is. See layouts.py.
#ifdef __linux__
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <stdio.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define FIELD(name, member) printf("stat %s %zu %zu\n", name, offsetof(struct stat, member), \
                                   sizeof((struct stat *)0)->member)
#define FLAG(name) printf("flag %s %u\n", #name, (unsigned)name)
static long said(long r) { return r < 0 ? -errno : r; }

int main(void) {
    printf("size stat %zu\n", sizeof(struct stat));
    FIELD("st_dev", st_dev);
    FIELD("st_ino", st_ino);
    FIELD("st_mode", st_mode);
    FIELD("st_nlink", st_nlink);
    FIELD("st_uid", st_uid);
    FIELD("st_gid", st_gid);
    FIELD("st_rdev", st_rdev);
    FIELD("st_size", st_size);
    FIELD("st_blksize", st_blksize);
    FIELD("st_blocks", st_blocks);
    FIELD("st_atime", st_atim.tv_sec);
    FIELD("st_atime_nsec", st_atim.tv_nsec);
    FIELD("st_mtime", st_mtim.tv_sec);
    FIELD("st_mtime_nsec", st_mtim.tv_nsec);
    FIELD("st_ctime", st_ctim.tv_sec);
    FIELD("st_ctime_nsec", st_ctim.tv_nsec);
    printf("size epoll_event %zu\n", sizeof(struct epoll_event));
    printf("epoll events %zu %zu\n", offsetof(struct epoll_event, events),
           sizeof((struct epoll_event *)0)->events);
    printf("epoll data %zu %zu\n", offsetof(struct epoll_event, data),
           sizeof((struct epoll_event *)0)->data);
    FLAG(EPOLLIN); FLAG(EPOLLOUT); FLAG(EPOLLERR); FLAG(EPOLLHUP); FLAG(EPOLLRDHUP);
    FLAG(EPOLLONESHOT); FLAG(EPOLLET);
    FLAG(EPOLLPRI); FLAG(EPOLLRDNORM); FLAG(EPOLLRDBAND); FLAG(EPOLLWRNORM); FLAG(EPOLLWRBAND);
    FLAG(EPOLLMSG); FLAG(EPOLLEXCLUSIVE); FLAG(EPOLLWAKEUP);
    FLAG(AT_SYMLINK_NOFOLLOW); FLAG(AT_NO_AUTOMOUNT); FLAG(AT_EMPTY_PATH);
    FLAG(S_IFREG); FLAG(S_IFDIR); FLAG(S_IFLNK); FLAG(S_IFIFO); FLAG(S_IFCHR); FLAG(S_IFSOCK);
    unsigned samples[][2] = {{1, 3}, {3, 2}, {1, 256}, {255, 0xffffff}};
    for (int i = 0; i < 4; i++)
        printf("makedev %u %u %llu\n", samples[i][0], samples[i][1],
               (unsigned long long)makedev(samples[i][0], samples[i][1]));

    int pair[2][2], set = epoll_create1(0);
    for (int i = 0; i < 2; i++) {
        if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair[i]) || write(pair[i][1], "x", 1) != 1) return 1;
        struct epoll_event e = {.events = EPOLLIN, .data.u64 = i};
        if (epoll_ctl(set, EPOLL_CTL_ADD, pair[i][0], &e)) return 1;
    }
    // Static: Linux also asks that the whole of the largest count lies below the end of user space, so a
    // buffer on the stack gets EFAULT there.
    static struct epoll_event got[4];
    int counts[] = {-1, 0, 1, 2147483647 / 16, 2147483647 / 16 + 1};
    for (int i = 0; i < 5; i++)
        printf("maxevents %d %ld\n", counts[i], said(epoll_wait(set, got, counts[i], 0)));
    struct stat s;
    unsigned flags[] = {0, 0x100, 0x800, 0x1000, 0x1, 0x200};
    for (int i = 0; i < 6; i++)
        printf("statflag %u %ld\n", flags[i], said(fstatat(AT_FDCWD, ".", &s, flags[i])));
    return 0;
}
#else
#include "linux-error.h"
#include "fs.h"
#include "layout.h" // made from layouts-linux.txt
#include <stddef.h>
#include <sys/un.h>

static int faults;
#define CHECK(ok, ...) do { if (!(ok)) { faults++; printf("fault: " __VA_ARGS__); puts(""); } } while (0)

static uint64_t read_at(const unsigned char *p, size_t width) {
    uint64_t n = 0;
    memcpy(&n, p, width);
    return n;
}

// The Linux encoding of a Mac's device number, by the arithmetic that layouts.py checks on the samples.
static uint64_t linux_device(dev_t d) {
    uint64_t major_ = (uint32_t)major(d), minor_ = (uint32_t)minor(d);
    return (major_ & 0xfff) << 8 | (major_ & ~0xfffull) << 32 | (minor_ & 0xff) | (minor_ & ~0xffull) << 12;
}

static void one_stat(const char *what, const char *path, unsigned flags) {
    struct stat s;
    unsigned char p[L_STAT_SIZE + 8];
    memset(p, 0xaa, sizeof p);
    CHECK(!fstatat(AT_FDCWD, path, &s, flags & 0x100 ? AT_SYMLINK_NOFOLLOW : 0), "%s: fstatat", what);
    CHECK(rat_stat(AT_FDCWD, path, p, flags, 0) == 0, "%s: the shim refused", what);
    unsigned char covered[L_STAT_SIZE] = {0};
#define FIELD(name, value) do { \
        uint64_t want = (uint64_t)(value), got = read_at(p + L_##name, W_##name); \
        if (W_##name < 8) want &= (1ull << 8 * W_##name) - 1; \
        memset(covered + L_##name, 1, W_##name); \
        CHECK(got == want, "%s: " #name " at %d, %d bytes, is %llu, the Mac's is %llu", what, L_##name, \
              W_##name, (unsigned long long)got, (unsigned long long)want); \
    } while (0)
    FIELD(st_dev, linux_device(s.st_dev));
    FIELD(st_ino, s.st_ino);
    FIELD(st_mode, s.st_mode);
    FIELD(st_nlink, s.st_nlink);
    FIELD(st_uid, s.st_uid);
    FIELD(st_gid, s.st_gid);
    FIELD(st_rdev, linux_device(s.st_rdev));
    FIELD(st_size, s.st_size);
    FIELD(st_blksize, s.st_blksize);
    FIELD(st_blocks, s.st_blocks);
    FIELD(st_atime, s.st_atimespec.tv_sec);
    FIELD(st_atime_nsec, s.st_atimespec.tv_nsec);
    FIELD(st_mtime, s.st_mtimespec.tv_sec);
    FIELD(st_mtime_nsec, s.st_mtimespec.tv_nsec);
    FIELD(st_ctime, s.st_ctimespec.tv_sec);
    FIELD(st_ctime_nsec, s.st_ctimespec.tv_nsec);
    for (int i = 0; i < L_STAT_SIZE; i++)
        CHECK(covered[i] || !p[i], "%s: byte %d belongs to no field and is not zero", what, i);
    for (int i = L_STAT_SIZE; i < L_STAT_SIZE + 8; i++)
        CHECK(p[i] == 0xaa, "%s: byte %d is past the structure and was written", what, i);
}

static void stats(void) {
    int fd = open("file", O_CREAT | O_RDWR, 0640);
    CHECK(fd >= 0 && !ftruncate(fd, 12345) && !fchown(fd, (uid_t)-1, getgid()) && !link("file", "other")
          && !symlink("file", "link") && !mkfifo("fifo", 0600) && !mkdir("dir", 0700), "setting up");
    struct timespec times[2] = {{1000000001, 111}, {1200000002, 222}};
    CHECK(!futimens(fd, times), "setting the times");
    struct sockaddr_un name = {.sun_family = AF_UNIX, .sun_path = "socket"};
    int sock = socket(AF_UNIX, SOCK_STREAM, 0);
    CHECK(!bind(sock, (struct sockaddr *)&name, sizeof name), "binding");
    one_stat("a file", "file", 0);
    one_stat("a directory", "dir", 0);
    one_stat("a link itself", "link", 0x100);
    one_stat("a link followed", "link", 0);
    one_stat("a fifo", "fifo", 0);
    one_stat("a socket", "socket", 0);
    one_stat("a device", "/dev/null", 0);
    unsigned char p[L_STAT_SIZE];
    unsigned flags[] = L_STAT_FLAGS;
    long answers[] = L_STAT_ANSWERS;
    for (int i = 0; i < 6; i++) {
        int64_t got = rat_stat(AT_FDCWD, ".", p, flags[i], 0);
        CHECK(got == answers[i], "stat flag %#x: %lld, Linux %ld", flags[i], (long long)got, answers[i]);
    }
    CHECK(rat_stat(AT_FDCWD, "file", NULL, 0, 0) == -14, "stat into no buffer");
    CHECK(S_IFREG == L_S_IFREG && S_IFDIR == L_S_IFDIR && S_IFLNK == L_S_IFLNK && S_IFIFO == L_S_IFIFO
          && S_IFCHR == L_S_IFCHR && S_IFSOCK == L_S_IFSOCK, "a file type has another number on a Mac");
    struct { unsigned major_, minor_; unsigned long long linux_; } samples[] = L_DEVICES;
    for (int i = 0; i < 4; i++) {
        uint64_t got = rat_device(makedev(samples[i].major_, samples[i].minor_));
        CHECK(got == samples[i].linux_, "device %u,%u: %llu, Linux %llu", samples[i].major_,
              samples[i].minor_, (unsigned long long)got, samples[i].linux_);
    }
}

static int64_t watch(int set, int fd, uint32_t events, uint64_t data) {
    struct rat_event e = {events, 0, data};
    return rat_epoll_ctl(set, 1, fd, &e);
}

static void epolls(void) {
    CHECK(sizeof(struct rat_event) == L_EVENT_SIZE && offsetof(struct rat_event, events) == L_events
          && sizeof((struct rat_event *)0)->events == W_events && offsetof(struct rat_event, data) == L_data
          && sizeof((struct rat_event *)0)->data == W_data, "epoll_event's layout");
#define SAME(name) CHECK(RAT_##name == L_##name, #name " is %u, Linux %u", (unsigned)RAT_##name, \
                         (unsigned)L_##name)
    SAME(EPOLLIN); SAME(EPOLLOUT); SAME(EPOLLERR); SAME(EPOLLHUP); SAME(EPOLLRDHUP);
    SAME(EPOLLONESHOT); SAME(EPOLLET);
    int set = (int)rat_epoll_create(0), pair[2][2];
    CHECK(set >= 0 && rat_epoll_create(1) == -22, "epoll_create1's flags");
    for (int i = 0; i < 2; i++) {
        CHECK(!socketpair(AF_UNIX, SOCK_STREAM, 0, pair[i]) && write(pair[i][1], "x", 1) == 1, "a pair");
        CHECK(!watch(set, pair[i][0], L_EPOLLIN, 0x1122334455667788ull + (uint64_t)i), "adding");
    }
    unsigned char raw[3 * L_EVENT_SIZE];
    memset(raw, 0xaa, sizeof raw);
    int64_t n = rat_epoll_wait(set, (struct rat_event *)raw, 2, 0, NULL);
    CHECK(n == 2, "two are ready: %lld", (long long)n);
    for (int i = 0; i < 2; i++) {
        unsigned char *p = raw + i * L_EVENT_SIZE;
        uint64_t data = read_at(p + L_data, W_data);
        CHECK(read_at(p + L_events, W_events) == L_EPOLLIN, "event %d: events", i);
        CHECK(data == 0x1122334455667788ull || data == 0x1122334455667789ull, "event %d: data", i);
        CHECK(!read_at(p + L_events + W_events, L_data - W_events), "event %d: the padding", i);
    }
    CHECK(raw[2 * L_EVENT_SIZE] == 0xaa, "a byte past the last event was written");
    int counts[] = L_COUNTS;
    long answers[] = L_COUNT_ANSWERS;
    struct rat_event got[4];
    for (int i = 0; i < 5; i++) {
        int64_t r = rat_epoll_wait(set, got, counts[i], 0, NULL);
        CHECK(r == answers[i], "maxevents %d: %lld, Linux %ld", counts[i], (long long)r, answers[i]);
    }
    // Every other flag of Linux's is refused, not dropped.
    unsigned others[] = {L_EPOLLPRI, L_EPOLLRDNORM, L_EPOLLRDBAND, L_EPOLLWRNORM, L_EPOLLWRBAND,
                         L_EPOLLMSG, L_EPOLLEXCLUSIVE, L_EPOLLWAKEUP};
    int extra[2];
    CHECK(!socketpair(AF_UNIX, SOCK_STREAM, 0, extra), "a pair");
    for (int i = 0; i < 8; i++)
        CHECK(watch(set, extra[0], L_EPOLLIN | others[i], 0) == -22, "flag %#x was taken", others[i]);

    // What the translated flags report. A set of its own for each, so nothing else is ready.
#define ONE(flags, expected_first, expected_next, what) do { \
        int s_ = (int)rat_epoll_create(0), q[2]; \
        struct rat_event e_[2]; \
        CHECK(!socketpair(AF_UNIX, SOCK_STREAM, 0, q) && !watch(s_, q[0], (flags), 7), what ": setting up"); \
        CHECK(write(q[1], "x", 1) == 1, what ": writing"); \
        uint32_t got_[2] = {0, 0}; \
        for (int k = 0; k < 2; k++) if (rat_epoll_wait(s_, e_, 2, 0, NULL) == 1) got_[k] = e_[0].events; \
        CHECK(got_[0] == (expected_first) && got_[1] == (expected_next), what ": %#x then %#x", got_[0], got_[1]); \
    } while (0)
    ONE(L_EPOLLIN, L_EPOLLIN, L_EPOLLIN, "level");
    ONE(L_EPOLLIN | L_EPOLLET, L_EPOLLIN, 0, "edge");
    ONE(L_EPOLLIN | L_EPOLLONESHOT, L_EPOLLIN, 0, "one shot");
    ONE(L_EPOLLOUT, L_EPOLLOUT, L_EPOLLOUT, "writable");
    int s_ = (int)rat_epoll_create(0), q[2];
    struct rat_event e_[2];
    CHECK(!socketpair(AF_UNIX, SOCK_STREAM, 0, q) && !watch(s_, q[0], L_EPOLLIN | L_EPOLLRDHUP, 7), "a pair");
    CHECK(!shutdown(q[1], SHUT_WR), "shutting down");
    CHECK(rat_epoll_wait(s_, e_, 2, 0, NULL) == 1 && e_[0].events == (L_EPOLLIN | L_EPOLLRDHUP),
          "a peer that stops writing: %#x", e_[0].events);
    CHECK(!close(q[1]), "closing");
    CHECK(rat_epoll_wait(s_, e_, 2, 0, NULL) == 1 && (e_[0].events & L_EPOLLHUP),
          "a peer that is gone: %#x", e_[0].events);
}

int main(void) {
    stats();
    epolls();
    printf("apple stat st_mode %zu %zu\n", offsetof(struct stat, st_mode), sizeof((struct stat *)0)->st_mode);
    printf("apple stat st_nlink %zu %zu\n", offsetof(struct stat, st_nlink), sizeof((struct stat *)0)->st_nlink);
    printf("apple stat st_dev %zu %zu\n", offsetof(struct stat, st_dev), sizeof((struct stat *)0)->st_dev);
    printf("apple stat st_size %zu %zu\n", offsetof(struct stat, st_size), sizeof((struct stat *)0)->st_size);
    printf("apple kevent size %zu\n", sizeof(struct kevent));
    printf("apple kevent ident %zu %zu\n", offsetof(struct kevent, ident), sizeof((struct kevent *)0)->ident);
    printf("apple kevent filter %zu %zu\n", offsetof(struct kevent, filter), sizeof((struct kevent *)0)->filter);
    printf("apple kevent flags %zu %zu\n", offsetof(struct kevent, flags), sizeof((struct kevent *)0)->flags);
    printf("%d faults\n", faults);
    return faults != 0;
}
#endif
