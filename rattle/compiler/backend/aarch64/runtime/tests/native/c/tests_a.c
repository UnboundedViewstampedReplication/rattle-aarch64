// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// Runs the generated runtime routines, in the form that the compiler would link them, on this kernel.
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/inotify.h>
#include <sys/ipc.h>
#include <sys/sem.h>
#include <sys/mman.h>
#include <sys/select.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/time.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

extern char rt_stat[], rt_lstat[], rt_fstat[], rt_newfstatat[], rt_open[], rt_openat[], rt_openat2[],
    rt_pipe[], rt_pipe2[], rt_dup2[], rt_eventfd[], rt_epoll_create[], rt_epoll_ctl_add[],
    rt_epoll_ctl_del[], rt_epoll_ctl_mod[], rt_epoll_wait[], rt_epoll_pwait[], rt_poll[], rt_select[],
    rt_time[], rt_getpgrp[], rt_inotify_init[], rt_fcntl_getfl[], rt_getdents[], rt_utime[],
    rt_utimes[], rt_futimesat[], rt_access[], rt_mkdir[], rt_rmdir[], rt_link[], rt_symlink[],
    rt_readlink[], rt_rename[], rt_unlink[], rt_chmod[], rt_chown[], rt_lchown[], rt_mknod[],
    rt_wait[], rt_wake[], rt_report[], rt_map_pages[], rt_unmap_pages[], rt_remap_pages[], rt_write[],
    rt_read[], rt_close[], rt_semctl_stat[], rt_dup3[], rt_getdents64[];

long call_rt(void *fn, long a0, long a1, long a2, long a3, long a4, long a5);

static int fails = 0;
static int checks = 0;

#define CHECK(cond)                                                                       \
  do {                                                                                    \
    checks++;                                                                             \
    if (!(cond)) {                                                                        \
      printf("FAIL line %d: %s\n", __LINE__, #cond);                                      \
      fails++;                                                                            \
    }                                                                                     \
  } while (0)

#define CHECK_EQ(a, b)                                                                    \
  do {                                                                                    \
    long _a = (long)(a), _b = (long)(b);                                                  \
    checks++;                                                                             \
    if (_a != _b) {                                                                       \
      printf("FAIL line %d: %s = %ld (0x%lx), expected %s = %ld (0x%lx)\n", __LINE__, #a, \
             _a, _a, #b, _b, _b);                                                         \
      fails++;                                                                            \
    }                                                                                     \
  } while (0)

#define DIRTY (0xdead00000000L)

static void x86_stat(const struct stat *st, unsigned char out[144]) {
  memset(out, 0, 144);
  uint64_t v;
  uint32_t w;
#define P64(off, val) do { v = (uint64_t)(val); memcpy(out + (off), &v, 8); } while (0)
#define P32(off, val) do { w = (uint32_t)(val); memcpy(out + (off), &w, 4); } while (0)
  P64(0, st->st_dev);
  P64(8, st->st_ino);
  P64(16, st->st_nlink);
  P32(24, st->st_mode);
  P32(28, st->st_uid);
  P32(32, st->st_gid);
  P64(40, st->st_rdev);
  P64(48, st->st_size);
  P64(56, st->st_blksize);
  P64(64, st->st_blocks);
  P64(72, st->st_atim.tv_sec);
  P64(80, st->st_atim.tv_nsec);
  P64(88, st->st_mtim.tv_sec);
  P64(96, st->st_mtim.tv_nsec);
  P64(104, st->st_ctim.tv_sec);
  P64(112, st->st_ctim.tv_nsec);
}

static void check_stat_buffers(const char *what, const unsigned char *got, const unsigned char *want) {
  checks++;
  if (memcmp(got, want, 144) != 0) {
    printf("FAIL stat %s\n", what);
    for (int i = 0; i < 144; i += 8) {
      uint64_t a, b;
      memcpy(&a, got + i, 8);
      memcpy(&b, want + i, 8);
      if (a != b) printf("   at %3d: got %016lx want %016lx\n", i, a, b);
    }
    fails++;
  }
}

static void test_stat(void) {
  const char *paths[] = {"/etc/passwd", "/dev/null", "/tmp", "/proc/self/exe"};
  for (unsigned i = 0; i < sizeof paths / sizeof *paths; i++) {
    struct stat st;
    unsigned char want[144], got[144];
    CHECK(stat(paths[i], &st) == 0);
    x86_stat(&st, want);
    memset(got, 0xAA, sizeof got);
    long r = call_rt(rt_stat, (long)paths[i], (long)got, (long)strlen(paths[i]), 0, 0, 0);
    CHECK_EQ(r, 0);
    check_stat_buffers(paths[i], got, want);

    int fd = open(paths[i], O_RDONLY);
    CHECK(fd >= 0);
    CHECK(fstat(fd, &st) == 0);
    x86_stat(&st, want);
    memset(got, 0xAA, sizeof got);
    r = call_rt(rt_fstat, fd | DIRTY, (long)got, 0, 0, 0, 0);
    CHECK_EQ(r, 0);
    check_stat_buffers("fstat", got, want);

    CHECK(fstatat(AT_FDCWD, paths[i], &st, 0) == 0);
    x86_stat(&st, want);
    memset(got, 0xAA, sizeof got);
    r = call_rt(rt_newfstatat, AT_FDCWD | DIRTY, (long)paths[i], (long)got, 0 | DIRTY, 0, 0);
    CHECK_EQ(r, 0);
    check_stat_buffers("newfstatat", got, want);
    close(fd);
  }
  // A link: stat follows, lstat doesn't.
  unlink("/tmp/a64rt_link");
  CHECK(symlink("/etc/passwd", "/tmp/a64rt_link") == 0);
  struct stat st;
  unsigned char want[144], got[144];
  CHECK(lstat("/tmp/a64rt_link", &st) == 0);
  x86_stat(&st, want);
  memset(got, 0xAA, sizeof got);
  CHECK_EQ(call_rt(rt_lstat, (long)"/tmp/a64rt_link", (long)got, 15, 0, 0, 0), 0);
  check_stat_buffers("lstat", got, want);
  CHECK((st.st_mode & S_IFMT) == S_IFLNK);
  CHECK(stat("/tmp/a64rt_link", &st) == 0);
  x86_stat(&st, want);
  memset(got, 0xAA, sizeof got);
  CHECK_EQ(call_rt(rt_stat, (long)"/tmp/a64rt_link", (long)got, 15, 0, 0, 0), 0);
  check_stat_buffers("stat of a link", got, want);
  // newfstatat with AT_SYMLINK_NOFOLLOW.
  CHECK(lstat("/tmp/a64rt_link", &st) == 0);
  x86_stat(&st, want);
  memset(got, 0xAA, sizeof got);
  CHECK_EQ(call_rt(rt_newfstatat, AT_FDCWD, (long)"/tmp/a64rt_link", (long)got, AT_SYMLINK_NOFOLLOW, 0, 0), 0);
  check_stat_buffers("newfstatat nofollow", got, want);
  // An error leaves the buffer alone.
  memset(got, 0xAA, sizeof got);
  CHECK_EQ(call_rt(rt_stat, (long)"/nonexistent/x", (long)got, 14, 0, 0, 0), -ENOENT);
  for (int i = 0; i < 144; i++) CHECK(got[i] == 0xAA);
  CHECK_EQ(call_rt(rt_fstat, 9999, (long)got, 0, 0, 0, 0), -EBADF);
  unlink("/tmp/a64rt_link");
}

#define X86_O_DIRECT 0040000
#define X86_O_LARGEFILE 0100000
#define X86_O_DIRECTORY 0200000
#define X86_O_NOFOLLOW 0400000

static void test_open(void) {
  long fd = call_rt(rt_open, (long)"/tmp", O_RDONLY | X86_O_DIRECTORY, 0, 4, 0, 0);
  CHECK(fd >= 0);
  // The flags come back in x86-64's form.
  long fl = call_rt(rt_fcntl_getfl, fd | DIRTY, 3, 0, 0, 0, 0);
  CHECK_EQ(fl & ~03L, X86_O_LARGEFILE | X86_O_DIRECTORY);
  CHECK_EQ(fcntl((int)fd, F_GETFL) & 03, O_RDONLY);
  close((int)fd);
  CHECK_EQ(call_rt(rt_open, (long)"/etc/passwd", O_RDONLY | X86_O_DIRECTORY, 0, 11, 0, 0), -ENOTDIR);
  unlink("/tmp/a64rt_link");
  CHECK(symlink("/etc/passwd", "/tmp/a64rt_link") == 0);
  CHECK_EQ(call_rt(rt_open, (long)"/tmp/a64rt_link", O_RDONLY | X86_O_NOFOLLOW, 0, 15, 0, 0), -ELOOP);
  // x86-64's O_LARGEFILE is not AArch64's O_NOFOLLOW.
  fd = call_rt(rt_open, (long)"/tmp/a64rt_link", O_RDONLY | X86_O_LARGEFILE, 0, 15, 0, 0);
  CHECK(fd >= 0);
  fl = call_rt(rt_fcntl_getfl, fd, 3, 0, 0, 0, 0);
  CHECK_EQ(fl & ~03L, X86_O_LARGEFILE);
  close((int)fd);
  // The mode of a new file.
  unlink("/tmp/a64rt_new");
  fd = call_rt(rt_open, (long)"/tmp/a64rt_new", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0640, 14, 0, 0);
  CHECK(fd >= 0);
  struct stat st;
  CHECK(fstat((int)fd, &st) == 0);
  CHECK_EQ(st.st_mode & 07777, 0640);
  close((int)fd);
  // openat of a directory descriptor.
  int dirfd = open("/tmp", O_RDONLY | O_DIRECTORY);
  fd = call_rt(rt_openat, dirfd | DIRTY, (long)"a64rt_new", O_RDONLY | X86_O_NOFOLLOW | DIRTY, 0 | DIRTY, 9, 0);
  CHECK(fd >= 0);
  close((int)fd);
  fd = call_rt(rt_openat, dirfd, (long)".", O_RDONLY | X86_O_DIRECTORY, 0, 1, 0);
  CHECK(fd >= 0);
  close((int)fd);
  // openat2.
  struct { uint64_t flags, mode, resolve; } how = {O_RDONLY | X86_O_DIRECTORY, 0, 0};
  fd = call_rt(rt_openat2, dirfd, (long)".", (long)&how, sizeof how, 1, 0);
  CHECK(fd >= 0);
  close((int)fd);
  CHECK_EQ(how.flags, O_RDONLY | X86_O_DIRECTORY);  // the program's copy is left alone
  struct { uint64_t flags, mode, resolve, more[4]; } big = {O_RDONLY | X86_O_DIRECTORY, 0, 0, {0}};
  fd = call_rt(rt_openat2, dirfd, (long)".", (long)&big, sizeof big, 1, 0);
  CHECK(fd >= 0);
  close((int)fd);
  char huge[512] = {0};
  CHECK_EQ(call_rt(rt_openat2, dirfd, (long)".", (long)huge, sizeof huge, 1, 0), -E2BIG);
  CHECK_EQ(call_rt(rt_openat2, dirfd, (long)".", (long)&how, 16, 1, 0), -EINVAL);
  close(dirfd);
  unlink("/tmp/a64rt_new");
  unlink("/tmp/a64rt_link");
}

static void test_pipes(void) {
  int fds[2] = {-1, -1};
  CHECK_EQ(call_rt(rt_pipe, (long)fds, 0, 0, 0, 0, 0), 0);
  CHECK(fds[0] >= 0 && fds[1] >= 0);
  CHECK_EQ(write(fds[1], "hi", 2), 2);
  char buf[4];
  CHECK_EQ(read(fds[0], buf, 4), 2);
  close(fds[0]);
  close(fds[1]);
  CHECK_EQ(call_rt(rt_pipe2, (long)fds, O_CLOEXEC | O_NONBLOCK | DIRTY, 0, 0, 0, 0), 0);
  CHECK(fcntl(fds[0], F_GETFD) & FD_CLOEXEC);
  CHECK(fcntl(fds[0], F_GETFL) & O_NONBLOCK);
  close(fds[0]);
  close(fds[1]);
  // A packet pipe, with x86-64's O_DIRECT.
  CHECK_EQ(call_rt(rt_pipe2, (long)fds, X86_O_DIRECT, 0, 0, 0, 0), 0);
  CHECK_EQ(write(fds[1], "ab", 2), 2);
  CHECK_EQ(write(fds[1], "cd", 2), 2);
  CHECK_EQ(read(fds[0], buf, 4), 2);  // packets keep their bounds
  close(fds[0]);
  close(fds[1]);

  // dup2: both different, both the same, and a closed one.
  int fd = open("/etc/passwd", O_RDONLY);
  int target = 200;
  CHECK_EQ(call_rt(rt_dup2, fd | DIRTY, target | DIRTY, 0, 0, 0, 0), target);
  CHECK(fcntl(target, F_GETFD) >= 0);
  CHECK_EQ(call_rt(rt_dup2, fd, fd, 0, 0, 0, 0), fd);
  CHECK_EQ(call_rt(rt_dup2, 300, 300, 0, 0, 0, 0), -EBADF);
  CHECK_EQ(call_rt(rt_dup2, 300, 301, 0, 0, 0, 0), -EBADF);
  close(target);
  close(fd);

  // eventfd, epoll_create, inotify_init.
  long efd = call_rt(rt_eventfd, 5 | DIRTY, 0, 0, 0, 0, 0);
  CHECK(efd >= 0);
  uint64_t value = 0;
  CHECK_EQ(read((int)efd, &value, 8), 8);
  CHECK_EQ(value, 5);
  close((int)efd);
  long ep = call_rt(rt_epoll_create, 1, 0, 0, 0, 0, 0);
  CHECK(ep >= 0);
  close((int)ep);
  CHECK_EQ(call_rt(rt_epoll_create, 0, 0, 0, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_epoll_create, (unsigned)-1 | 0L, 0, 0, 0, 0, 0), -EINVAL);
  long in = call_rt(rt_inotify_init, 0, 0, 0, 0, 0, 0);
  CHECK(in >= 0);
  close((int)in);
  CHECK_EQ(call_rt(rt_getpgrp, 0, 0, 0, 0, 0, 0), getpgrp());
}

static void test_epoll(void) {
  int fds[2];
  CHECK(pipe(fds) == 0);
  long ep = call_rt(rt_epoll_create, 1, 0, 0, 0, 0, 0);
  CHECK(ep >= 0);
  // A packed event: u32 events, then a u64 of data at 4.
  unsigned char event[12];
  uint32_t events = EPOLLIN;
  uint64_t data = 0x1122334455667788ull;
  memcpy(event, &events, 4);
  memcpy(event + 4, &data, 8);
  CHECK_EQ(call_rt(rt_epoll_ctl_add, ep | DIRTY, 1 | DIRTY, fds[0] | DIRTY, (long)event, 0, 0), 0);
  // Nothing yet.
  unsigned char out[12 * 8];
  memset(out, 0xEE, sizeof out);
  CHECK_EQ(call_rt(rt_epoll_wait, ep, (long)out, 8, 0, 0, 0), 0);
  CHECK_EQ(write(fds[1], "x", 1), 1);
  memset(out, 0xEE, sizeof out);
  CHECK_EQ(call_rt(rt_epoll_wait, ep, (long)out, 8, 1000, 0, 0), 1);
  uint32_t got_events;
  uint64_t got_data;
  memcpy(&got_events, out, 4);
  memcpy(&got_data, out + 4, 8);
  CHECK_EQ(got_events, EPOLLIN);
  CHECK_EQ(got_data, data);
  CHECK(out[12] == 0xEE);  // nothing is written past the event
  // Change to a new datum.
  data = 0xA1A2A3A4A5A6A7A8ull;
  memcpy(event + 4, &data, 8);
  CHECK_EQ(call_rt(rt_epoll_ctl_mod, ep, 3, fds[0], (long)event, 0, 0), 0);
  memset(out, 0xEE, sizeof out);
  CHECK_EQ(call_rt(rt_epoll_pwait, ep, (long)out, 8, 1000, 0, 0), 1);
  memcpy(&got_data, out + 4, 8);
  CHECK_EQ(got_data, data);
  // Many descriptors, and a count above what the routine takes.
  int many[200][2];
  int made = 0;
  for (int i = 0; i < 150; i++) {
    if (pipe(many[i]) != 0) break;
    made++;
    uint32_t e = EPOLLIN;
    uint64_t d = 0x100 + i;
    unsigned char ev[12];
    memcpy(ev, &e, 4);
    memcpy(ev + 4, &d, 8);
    CHECK_EQ(call_rt(rt_epoll_ctl_add, ep, 1, many[i][0], (long)ev, 0, 0), 0);
    CHECK_EQ(write(many[i][1], "y", 1), 1);
  }
  unsigned char *big = malloc(12 * 1000);
  memset(big, 0xEE, 12 * 1000);
  long n = call_rt(rt_epoll_wait, ep, (long)big, 1000, 0, 0, 0);
  CHECK_EQ(n, made + 1);  // all of them, with no cap at 128, as x86-64 gives
  int seen = 0;
  for (long i = 0; i < n; i++) {
    uint64_t d;
    memcpy(&d, big + 12 * i + 4, 8);
    if (d == data || (d >= 0x100 && d < 0x100 + 150)) seen++;
  }
  CHECK_EQ(seen, n);
  CHECK(big[12 * n] == 0xEE);
  CHECK_EQ(call_rt(rt_epoll_wait, ep, (long)big, 0, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_epoll_wait, ep, (long)big, (unsigned)-5 | 0L, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_epoll_ctl_del, ep, 2, fds[0], 0, 0, 0), 0);
  free(big);
  for (int i = 0; i < made; i++) {
    close(many[i][0]);
    close(many[i][1]);
  }
  close((int)ep);
  close(fds[0]);
  close(fds[1]);
}

static void test_poll_select(void) {
  int fds[2];
  CHECK(pipe(fds) == 0);
  struct pollfd p[2] = {{fds[0], POLLIN, 0}, {fds[1], POLLOUT, 0}};
  CHECK_EQ(call_rt(rt_poll, (long)p, 2 | DIRTY, 0 | DIRTY, 0, 0, 0), 1);
  CHECK(p[1].revents & POLLOUT);
  CHECK_EQ(p[0].revents, 0);
  CHECK_EQ(write(fds[1], "z", 1), 1);
  CHECK_EQ(call_rt(rt_poll, (long)p, 2, 100, 0, 0, 0), 2);
  CHECK(p[0].revents & POLLIN);
  // A timeout: 50 ms on a pipe with nothing in it.
  char b;
  CHECK_EQ(read(fds[0], &b, 1), 1);
  struct timespec a0, a1;
  clock_gettime(CLOCK_MONOTONIC, &a0);
  CHECK_EQ(call_rt(rt_poll, (long)p, 1, 50, 0, 0, 0), 0);
  clock_gettime(CLOCK_MONOTONIC, &a1);
  long ms = (a1.tv_sec - a0.tv_sec) * 1000 + (a1.tv_nsec - a0.tv_nsec) / 1000000;
  CHECK(ms >= 45 && ms < 500);
  // A timeout of -1 (as the u32 that the language passes) ends when data comes.
  CHECK_EQ(write(fds[1], "z", 1), 1);
  CHECK_EQ(call_rt(rt_poll, (long)p, 1, 0xffffffffL, 0, 0, 0), 1);
  CHECK_EQ(read(fds[0], &b, 1), 1);

  // select.
  fd_set rd;
  FD_ZERO(&rd);
  FD_SET(fds[0], &rd);
  struct timeval tv = {0, 30000};
  clock_gettime(CLOCK_MONOTONIC, &a0);
  CHECK_EQ(call_rt(rt_select, (fds[0] + 1) | DIRTY, (long)&rd, 0, 0, (long)&tv, 0), 0);
  clock_gettime(CLOCK_MONOTONIC, &a1);
  ms = (a1.tv_sec - a0.tv_sec) * 1000 + (a1.tv_nsec - a0.tv_nsec) / 1000000;
  CHECK(ms >= 25 && ms < 500);
  CHECK(tv.tv_sec == 0 && tv.tv_usec >= 0 && tv.tv_usec <= 30000);  // the time left, as microseconds
  CHECK_EQ(write(fds[1], "z", 1), 1);
  FD_ZERO(&rd);
  FD_SET(fds[0], &rd);
  tv.tv_sec = 2;
  tv.tv_usec = 500000;
  CHECK_EQ(call_rt(rt_select, fds[0] + 1, (long)&rd, 0, 0, (long)&tv, 0), 1);
  CHECK(FD_ISSET(fds[0], &rd));
  CHECK(tv.tv_sec == 2 && tv.tv_usec > 400000 && tv.tv_usec <= 500000);
  FD_ZERO(&rd);
  FD_SET(fds[0], &rd);
  CHECK_EQ(call_rt(rt_select, fds[0] + 1, (long)&rd, 0, 0, 0, 0), 1);  // no timeout
  close(fds[0]);
  close(fds[1]);
}

static void test_time(void) {
  time_t t = time(NULL);
  long r = call_rt(rt_time, 0, 0, 0, 0, 0, 0);
  CHECK(r >= t && r <= t + 1);
  time_t store = 0;
  r = call_rt(rt_time, (long)&store, 0, 0, 0, 0, 0);
  CHECK_EQ(r, store);
  CHECK(store >= t);

  // `time` gives the second of the coarse clock, as on x86-64. The finer clock is a second ahead for
  // the last few milliseconds of each second, so reads over three seconds tell the two apart.
  struct timespec before, after;
  long outside = 0;
  clock_gettime(CLOCK_REALTIME_COARSE, &before);
  for (time_t end = before.tv_sec + 3; before.tv_sec < end;) {
    r = call_rt(rt_time, 0, 0, 0, 0, 0, 0);
    clock_gettime(CLOCK_REALTIME_COARSE, &after);
    outside += r < before.tv_sec || r > after.tv_sec;
    before = after;
  }
  CHECK_EQ(outside, 0);

  const char *path = "/tmp/a64rt_times";
  int fd = open(path, O_CREAT | O_RDWR, 0600);
  close(fd);
  struct stat st;
  struct timeval tvs[2] = {{1000000000, 123456}, {1100000000, 654321}};
  CHECK_EQ(call_rt(rt_utimes, (long)path, (long)tvs, strlen(path), 0, 0, 0), 0);
  CHECK(stat(path, &st) == 0);
  CHECK(st.st_atim.tv_sec == 1000000000 && st.st_atim.tv_nsec == 123456000);
  CHECK(st.st_mtim.tv_sec == 1100000000 && st.st_mtim.tv_nsec == 654321000);
  long ut[2] = {1200000000, 1300000000};
  CHECK_EQ(call_rt(rt_utime, (long)path, (long)ut, strlen(path), 0, 0, 0), 0);
  CHECK(stat(path, &st) == 0);
  CHECK(st.st_atim.tv_sec == 1200000000 && st.st_atim.tv_nsec == 0);
  CHECK(st.st_mtim.tv_sec == 1300000000 && st.st_mtim.tv_nsec == 0);
  struct timeval tv3[2] = {{1400000000, 1}, {1500000000, 2}};
  CHECK_EQ(call_rt(rt_futimesat, AT_FDCWD | DIRTY, (long)path, (long)tv3, strlen(path), 0, 0), 0);
  CHECK(stat(path, &st) == 0);
  CHECK(st.st_atim.tv_sec == 1400000000 && st.st_atim.tv_nsec == 1000);
  CHECK(st.st_mtim.tv_sec == 1500000000 && st.st_mtim.tv_nsec == 2000);
  // Null means now.
  CHECK_EQ(call_rt(rt_utimes, (long)path, 0, strlen(path), 0, 0, 0), 0);
  CHECK(stat(path, &st) == 0);
  CHECK(st.st_mtim.tv_sec >= t);
  CHECK_EQ(call_rt(rt_utime, (long)path, 0, strlen(path), 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_futimesat, AT_FDCWD, (long)path, 0, strlen(path), 0, 0), 0);
  struct timeval bad[2] = {{1, 2000000}, {1, 0}};
  CHECK_EQ(call_rt(rt_utimes, (long)path, (long)bad, strlen(path), 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_utimes, (long)"/nonexistent/q", (long)tvs, 14, 0, 0, 0), -ENOENT);
  unlink(path);
}

static void test_files(void) {
  const char *dir = "/tmp/a64rt_dir";
  const char *sub = "/tmp/a64rt_dir/sub";
  const char *file = "/tmp/a64rt_dir/file";
  const char *file2 = "/tmp/a64rt_dir/file2";
  const char *hard = "/tmp/a64rt_dir/hard";
  const char *soft = "/tmp/a64rt_dir/soft";
  const char *fifo = "/tmp/a64rt_dir/fifo";
  system("rm -rf /tmp/a64rt_dir");
  CHECK_EQ(call_rt(rt_mkdir, (long)dir, 0755 | DIRTY, strlen(dir), 0, 0, 0), 0);
  struct stat st;
  CHECK(stat(dir, &st) == 0 && S_ISDIR(st.st_mode));
  CHECK_EQ(call_rt(rt_mkdir, (long)dir, 0755, strlen(dir), 0, 0, 0), -EEXIST);
  CHECK_EQ(call_rt(rt_mkdir, (long)sub, 0700, strlen(sub), 0, 0, 0), 0);
  int fd = open(file, O_CREAT | O_WRONLY, 0600);
  CHECK(fd >= 0);
  CHECK_EQ(write(fd, "hello", 5), 5);
  close(fd);
  CHECK_EQ(call_rt(rt_access, (long)file, R_OK | DIRTY, strlen(file), 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_access, (long)"/tmp/a64rt_dir/none", F_OK, 19, 0, 0, 0), -ENOENT);
  CHECK_EQ(call_rt(rt_chmod, (long)file, 0640 | DIRTY, strlen(file), 0, 0, 0), 0);
  CHECK(stat(file, &st) == 0 && (st.st_mode & 07777) == 0640);
  CHECK_EQ(call_rt(rt_link, (long)file, (long)hard, strlen(file), strlen(hard), 0, 0), 0);
  CHECK(stat(file, &st) == 0 && st.st_nlink == 2);
  CHECK_EQ(call_rt(rt_symlink, (long)file, (long)soft, strlen(file), strlen(soft), 0, 0), 0);
  char buf[100];
  memset(buf, 0, sizeof buf);
  long n = call_rt(rt_readlink, (long)soft, (long)buf, 100 | DIRTY, strlen(soft), 0, 0);
  CHECK_EQ(n, (long)strlen(file));
  CHECK(memcmp(buf, file, n) == 0);
  CHECK_EQ(call_rt(rt_rename, (long)file, (long)file2, strlen(file), strlen(file2), 0, 0), 0);
  CHECK(stat(file, &st) != 0 && stat(file2, &st) == 0);
  CHECK_EQ(call_rt(rt_chown, (long)file2, getuid() | DIRTY, getgid() | DIRTY, strlen(file2), 0, 0), 0);
  CHECK_EQ(call_rt(rt_lchown, (long)soft, getuid(), getgid(), strlen(soft), 0, 0), 0);
  CHECK_EQ(call_rt(rt_mknod, (long)fifo, S_IFIFO | 0600, 0, strlen(fifo), 0, 0), 0);
  CHECK(stat(fifo, &st) == 0 && S_ISFIFO(st.st_mode));
  CHECK_EQ(call_rt(rt_unlink, (long)fifo, strlen(fifo), 0, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_unlink, (long)soft, strlen(soft), 0, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_unlink, (long)hard, strlen(hard), 0, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_rmdir, (long)dir, strlen(dir), 0, 0, 0, 0), -ENOTEMPTY);
  CHECK_EQ(call_rt(rt_unlink, (long)sub, strlen(sub), 0, 0, 0, 0), -EISDIR);
  CHECK_EQ(call_rt(rt_rmdir, (long)sub, strlen(sub), 0, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_rmdir, (long)file2, strlen(file2), 0, 0, 0, 0), -ENOTDIR);
  CHECK_EQ(call_rt(rt_unlink, (long)file2, strlen(file2), 0, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_rmdir, (long)dir, strlen(dir), 0, 0, 0, 0), 0);
}

static void test_getdents(void) {
  const char *dir = "/tmp/a64rt_dents";
  system("rm -rf /tmp/a64rt_dents && mkdir /tmp/a64rt_dents && cd /tmp/a64rt_dents && "
         "touch a bb ccc dddd eeeee 'a_longer_file_name_to_pad_the_record_xyz' && mkdir sub && ln -s a sl");
  int fd = open(dir, O_RDONLY | O_DIRECTORY);
  unsigned char buf[4096];
  long n = call_rt(rt_getdents, fd | DIRTY, (long)buf, sizeof buf | DIRTY, 0, 0, 0);
  CHECK(n > 0);
  int count = 0;
  int found_sub = 0, found_link = 0, found_file = 0;
  for (long p = 0; p < n;) {
    uint64_t ino, off;
    uint16_t reclen;
    memcpy(&ino, buf + p, 8);
    memcpy(&off, buf + p + 8, 8);
    memcpy(&reclen, buf + p + 16, 2);
    const char *name = (const char *)buf + p + 18;
    unsigned type = buf[p + reclen - 1];
    CHECK(ino != 0);
    CHECK(reclen % 8 == 0);
    if (!strcmp(name, "sub")) { found_sub = 1; CHECK_EQ(type, DT_DIR); }
    if (!strcmp(name, "sl")) { found_link = 1; CHECK_EQ(type, DT_LNK); }
    if (!strcmp(name, "a_longer_file_name_to_pad_the_record_xyz")) { found_file = 1; CHECK_EQ(type, DT_REG); }
    if (!strcmp(name, ".")) CHECK_EQ(type, DT_DIR);
    CHECK((size_t)reclen >= 18 + strlen(name) + 2);
    count++;
    p += reclen;
  }
  CHECK_EQ(count, 2 + 6 + 1 + 1);  // . and .., the six files, sub and sl
  CHECK(found_sub && found_link && found_file);
  CHECK_EQ(call_rt(rt_getdents, fd, (long)buf, sizeof buf, 0, 0, 0), 0);  // the end
  close(fd);
  CHECK_EQ(call_rt(rt_getdents, 9999, (long)buf, sizeof buf, 0, 0, 0), -EBADF);
  system("rm -rf /tmp/a64rt_dents");
}

static void test_pages_and_misc(void) {
  // map_pages and its advice: sizes of 0, 1, 4096, a quarter of a huge page, a huge page.
  long sizes[] = {0, 1, 4096, 524288, 2097152, 3000000, 4194304};
  for (unsigned i = 0; i < sizeof sizes / sizeof *sizes; i++) {
    long p = call_rt(rt_map_pages, sizes[i], 0, 0, 0, 0, 0);
    CHECK(p != 0);
    if (p == 0) continue;
    memset((void *)p, 0x5a, sizes[i] ? sizes[i] : 1);
    if (sizes[i] == 2097152) {
      // The advice is in the kernel's own file of maps.
      FILE *f = fopen("/proc/self/smaps", "r");
      char line[512];
      int in = 0, flagged = 0;
      while (f && fgets(line, sizeof line, f)) {
        unsigned long lo, hi;
        if (sscanf(line, "%lx-%lx", &lo, &hi) == 2) in = (lo == (unsigned long)p);
        if (in && !strncmp(line, "VmFlags:", 8) && strstr(line, " hg")) flagged = 1;
      }
      if (f) fclose(f);
      CHECK(flagged);
    }
    call_rt(rt_unmap_pages, p, sizes[i], 0, 0, 0, 0);
  }
  // This Linux would map these, which the budget counts as nothing, so they aren't asked for.
  CHECK_EQ(call_rt(rt_map_pages, (1L << 47) - 4096, 0, 0, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_map_pages, 1L << 47, 0, 0, 0, 0, 0), 0);
  // remap grows.
  long p = call_rt(rt_map_pages, 8192, 0, 0, 0, 0, 0);
  memset((void *)p, 7, 8192);
  long q = call_rt(rt_remap_pages, p, 8192, 1 << 20, 0, 0, 0);
  CHECK(q != 0);
  CHECK(((unsigned char *)q)[8191] == 7 && ((unsigned char *)q)[0] == 7);
  CHECK_EQ(call_rt(rt_remap_pages, q, 1 << 20, 4096, 0, 0, 0), 0);  // never shrinks
  CHECK_EQ(call_rt(rt_remap_pages, 0, 0, 4096, 0, 0, 0), 0);        // never grows nothing
  // The language's rule, which is x86-64's: a mapping grows only to 2^47 - 8192 bytes (`MayRemap` of
  // `Stubs.antt`), though this Linux has room for more.
  CHECK_EQ(call_rt(rt_remap_pages, q, 1 << 20, (1L << 47), 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_remap_pages, q, 1 << 20, (1L << 47) - 8191, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_remap_pages, q, 1 << 20, (1L << 48), 0, 0, 0), 0);
  call_rt(rt_unmap_pages, q, 1 << 20, 0, 0, 0, 0);

  // wait and wake.
  uint32_t word = 5;
  struct timespec a0, a1;
  clock_gettime(CLOCK_MONOTONIC, &a0);
  CHECK_EQ(call_rt(rt_wait, (long)&word, 5 | DIRTY, 1 | 0x100, 20000000, 0, 0), -ETIMEDOUT);
  clock_gettime(CLOCK_MONOTONIC, &a1);
  long ms = (a1.tv_sec - a0.tv_sec) * 1000 + (a1.tv_nsec - a0.tv_nsec) / 1000000;
  CHECK(ms >= 18 && ms < 500);
  CHECK_EQ(call_rt(rt_wait, (long)&word, 6, 1, 1000000000, 0, 0), -EAGAIN);
  CHECK_EQ(call_rt(rt_wait, (long)&word, 6, 0, 0, 0, 0), -EAGAIN);
  CHECK_EQ(call_rt(rt_wait, (long)&word, 5, 1, 0, 0, 0), 0);  // a zero timeout only yields
  CHECK_EQ(call_rt(rt_wake, (long)&word, 1 | DIRTY, 0, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_wake, (long)&word, 0xffffffffL, 0, 0, 0, 0), 0);

  // report.
  fflush(stdout);
  CHECK_EQ(call_rt(rt_report, (long)"report: hello\n", 14, 0, 0, 0, 0), 14);

  // semctl: IPC_STAT of a semaphore array, in x86-64's layout.
  extern char rt_semctl_stat[];
  long id = syscall(SYS_semget, IPC_PRIVATE, 3, 0600);
  if (id >= 0) {
    unsigned char buf[104];
    memset(buf, 0xCC, sizeof buf);
    long r = call_rt(rt_semctl_stat, id, 0, 2 /* IPC_STAT */, (long)buf, 0, 0);
    CHECK_EQ(r, 0);
    uint64_t nsems, otime, ctime_;
    memcpy(&nsems, buf + 80, 8);
    memcpy(&otime, buf + 48, 8);
    memcpy(&ctime_, buf + 64, 8);
    CHECK_EQ(nsems, 3);
    CHECK(ctime_ >= (uint64_t)time(NULL) - 5 && ctime_ <= (uint64_t)time(NULL) + 5);
    CHECK_EQ(otime, 0);
    uint64_t z;
    memcpy(&z, buf + 56, 8); CHECK_EQ(z, 0);
    memcpy(&z, buf + 72, 8); CHECK_EQ(z, 0);
    memcpy(&z, buf + 88, 8); CHECK_EQ(z, 0);
    memcpy(&z, buf + 96, 8); CHECK_EQ(z, 0);
    syscall(SYS_semctl, id, 0, 0 /* IPC_RMID */);
  } else {
    printf("note: no SysV semaphores here (%s)\n", strerror(errno));
  }
}


static volatile int alarmed = 0;
static void on_alarm(int signal) { (void)signal; alarmed++; }

// What x86-64 Linux does for the requests that the language makes, in the calls that AArch64 answers
// with another call. Each check says what x86-64 does, and where. The sources are those of the Linux
// tag v6.18 (`fs/file.c`, `fs/eventpoll.c`, `fs/select.c`, `fs/utimes.c`), which were read for this.
static void test_x86_rules(void) {
  // dup2(fd, fd): `SYSCALL_DEFINE2(dup2)` of fs/file.c, "if (unlikely(newfd == oldfd))": it returns
  // the descriptor if it is open, and -EBADF if it is not. dup3 gives -EINVAL when they are equal
  // (dup(2) man page), so this is not dup3's.
  int fd = open("/etc/passwd", O_RDONLY);
  errno = 0;
  CHECK_EQ(syscall(SYS_dup3, fd, fd, 0), -1);
  CHECK_EQ(errno, EINVAL);
  CHECK_EQ(call_rt(rt_dup2, fd | DIRTY, fd | DIRTY, 0, 0, 0, 0), fd);
  CHECK_EQ(call_rt(rt_dup2, 400 | DIRTY, 400 | DIRTY, 0, 0, 0, 0), -EBADF);
  close(fd);
  CHECK_EQ(call_rt(rt_dup2, fd, fd, 0, 0, 0, 0), -EBADF);

  // epoll_create(size): `SYSCALL_DEFINE1(epoll_create)` of fs/eventpoll.c, "if (size <= 0) return
  // -EINVAL;", and any size above zero is as good as another (epoll_create(2) man page: the size
  // is ignored since Linux 2.6.8). epoll_create1 has no size, and takes 0 as a flag.
  CHECK_EQ(call_rt(rt_epoll_create, 0, 0, 0, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_epoll_create, 0xffffffffL, 0, 0, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_epoll_create, 0x80000000L, 0, 0, 0, 0, 0), -EINVAL);
  long a = call_rt(rt_epoll_create, INT_MAX, 0, 0, 0, 0, 0);
  CHECK(a >= 0);
  if (a >= 0) close((int)a);

  // poll(fds, nfds, timeout): `SYSCALL_DEFINE3(poll)` of fs/select.c, "if (timeout_msecs >= 0)": the
  // timeout is an int, and every negative one waits for ever (poll(2) man page: "specifying a
  // negative value in timeout means an infinite timeout"). A timer ends the wait after 200 ms, with
  // -EINTR. A wait that ended by itself would give 0.
  int pipes[2];
  CHECK(pipe(pipes) == 0);
  struct pollfd pf = {pipes[0], POLLIN, 0};
  struct sigaction handler;
  memset(&handler, 0, sizeof handler);
  handler.sa_handler = on_alarm;
  sigaction(SIGALRM, &handler, 0);
  long negatives[] = {0xffffffffL, 0xfffffffeL, 0x80000001L, 0x80000000L};
  for (int i = 0; i < 4; i++) {
    struct itimerval timer = {{0, 0}, {0, 200000}};
    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    setitimer(ITIMER_REAL, &timer, 0);
    CHECK_EQ(call_rt(rt_poll, (long)&pf, 1, negatives[i], 0, 0, 0), -EINTR);
    clock_gettime(CLOCK_MONOTONIC, &t1);
    long ms = (t1.tv_sec - t0.tv_sec) * 1000 + (t1.tv_nsec - t0.tv_nsec) / 1000000;
    CHECK(ms >= 150 && ms < 1000);
  }
  close(pipes[0]);
  close(pipes[1]);

  // select(n, ..., tv): below 10^9 microseconds, unsigned, the routine passes `tv_sec + tv_usec /
  // 1000000` seconds and less than a microsecond more than x86-64 does, and else the two words as they
  // are, which `poll_select_set_timeout` of fs/select.c refuses (-EINVAL), as it does a negative part,
  // before it looks at the descriptors. Then the timeval is not written.
  CHECK(pipe(pipes) == 0);
  CHECK_EQ(write(pipes[1], "s", 1), 1);
  fd_set rd;
  FD_ZERO(&rd);
  FD_SET(pipes[0], &rd);
  struct timeval tv = {0, 1500000};  // a second and a half
  CHECK_EQ(call_rt(rt_select, pipes[0] + 1, (long)&rd, 0, 0, (long)&tv, 0), 1);
  CHECK_EQ(tv.tv_sec, 1);
  CHECK(tv.tv_usec > 400000 && tv.tv_usec <= 500000);
  FD_ZERO(&rd);
  FD_SET(pipes[0], &rd);
  struct timeval minus = {2, -1};  // 2 + 0 seconds and -1000 nanoseconds
  CHECK_EQ(call_rt(rt_select, pipes[0] + 1, (long)&rd, 0, 0, (long)&minus, 0), -EINVAL);
  CHECK(minus.tv_sec == 2 && minus.tv_usec == -1);
  struct timeval early = {-5, 2500000};  // -5 + 2 = -3 seconds
  CHECK_EQ(call_rt(rt_select, pipes[0] + 1, (long)&rd, 0, 0, (long)&early, 0), -EINVAL);
  CHECK(early.tv_sec == -5 && early.tv_usec == 2500000);
  FD_ZERO(&rd);
  FD_SET(pipes[0], &rd);
  FD_ZERO(&rd);
  FD_SET(pipes[0], &rd);
  struct timeval carried = {1, 2500000};  // 3 seconds and a half
  CHECK_EQ(call_rt(rt_select, pipes[0] + 1, (long)&rd, 0, 0, (long)&carried, 0), 1);
  CHECK_EQ(carried.tv_sec, 3);
  CHECK(carried.tv_usec > 400000 && carried.tv_usec <= 500000);
  struct timeval huge = {0, 3000000000000000000L};  // 10^9 microseconds and more are refused here
  CHECK_EQ(call_rt(rt_select, pipes[0] + 1, (long)&rd, 0, 0, (long)&huge, 0), -EINVAL);
  CHECK(huge.tv_sec == 0 && huge.tv_usec == 3000000000000000000L);
  struct timeval bound = {0, 1000000000L};
  CHECK_EQ(call_rt(rt_select, pipes[0] + 1, (long)&rd, 0, 0, (long)&bound, 0), -EINVAL);
  CHECK(bound.tv_sec == 0 && bound.tv_usec == 1000000000L);
  close(pipes[0]);
  close(pipes[1]);

  // utimes and futimesat: `SYSCALL_DEFINE3(futimesat)` of fs/utimes.c refuses (-EINVAL), before it
  // looks at the path, a `tv_usec` of 1000000 or more or below zero. "This test is needed to catch all
  // invalid values ... truncated by the multiplication with 1000", says the comment there: a
  // microsecond count of 18446744073709552 times 1000 is 2^64 + 384.
  const char *path = "/tmp/a64rt_times_x86";
  int f = open(path, O_CREAT | O_RDWR, 0600);
  close(f);
  struct timeval wrap[2] = {{1, 18446744073709552L}, {1, 0}};
  CHECK_EQ(call_rt(rt_utimes, (long)path, (long)wrap, strlen(path), 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_utimes, (long)"/nonexistent/q", (long)wrap, 14, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_futimesat, AT_FDCWD, (long)path, (long)wrap, strlen(path), 0, 0), -EINVAL);
  struct timeval second[2] = {{1, 0}, {1, 1000000}};
  CHECK_EQ(call_rt(rt_utimes, (long)path, (long)second, strlen(path), 0, 0, 0), -EINVAL);
  struct timeval below[2] = {{1, 0}, {1, -1}};
  CHECK_EQ(call_rt(rt_futimesat, AT_FDCWD, (long)path, (long)below, strlen(path), 0, 0), -EINVAL);
  struct timeval last[2] = {{1, 999999}, {1, 999999}};
  CHECK_EQ(call_rt(rt_utimes, (long)path, (long)last, strlen(path), 0, 0, 0), 0);
  unlink(path);

  // epoll_wait(epfd, events, maxevents, timeout): `ep_check_params` of fs/eventpoll.c refuses
  // (-EINVAL) a count of zero or less, or above `EP_MAX_EVENTS`, which is `INT_MAX / sizeof(struct
  // epoll_event)`: 178956970 on x86-64, where an event has 12 bytes (the AArch64 kernel here has
  // 134217727). `do_epoll_wait` looks up the descriptor first, so a bad one gives -EBADF whatever the
  // count. Below that the call gives every event that is ready, up to the count.
  long ep = call_rt(rt_epoll_create, 1, 0, 0, 0, 0, 0);
  CHECK(ep >= 0);
  int ready[300][2];
  for (int i = 0; i < 300; i++) {
    CHECK(pipe(ready[i]) == 0);
    unsigned char ev[12] = {1, 0, 0, 0};
    memcpy(ev + 4, &(uint64_t){0x700 + i}, 8);
    CHECK_EQ(call_rt(rt_epoll_ctl_add, ep, 1, ready[i][0], (long)ev, 0, 0), 0);
    CHECK_EQ(write(ready[i][1], "e", 1), 1);
  }
  unsigned char *out = malloc(12 * 400);
  long counts[] = {128, 129, 256, 299, 300, 301, 400, 1000, 100000, 134217727, 134217728, 178956970};
  for (int i = 0; i < 12; i++) {
    memset(out, 0xEE, 12 * 400);
    long want = counts[i] < 300 ? counts[i] : 300;
    long n = call_rt(rt_epoll_wait, ep, (long)out, counts[i] | DIRTY, 0, 0, 0);
    CHECK_EQ(n, want);
    if (n > 0 && n <= 400) {
      uint64_t d;
      memcpy(&d, out + 12 * (n - 1) + 4, 8);
      CHECK(d >= 0x700 && d < 0x700 + 300);
      if (n < 400) CHECK(out[12 * n] == 0xEE);
    }
  }
  CHECK_EQ(call_rt(rt_epoll_wait, ep, (long)out, 178956971, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_epoll_wait, ep, (long)out, 2000000000, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_epoll_wait, ep, (long)out, INT_MAX, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_epoll_wait, ep, (long)out, 0, 0, 0, 0), -EINVAL);
  CHECK_EQ(call_rt(rt_epoll_wait, 900, (long)out, 2000000000, 0, 0, 0), -EBADF);
  CHECK_EQ(call_rt(rt_epoll_wait, 900, (long)out, 1000, 0, 0, 0), -EBADF);
  CHECK_EQ(call_rt(rt_epoll_pwait, ep, (long)out, 1000, 0, 0, 0), 300);
  for (int i = 0; i < 300; i++) {
    close(ready[i][0]);
    close(ready[i][1]);
  }
  close((int)ep);
  free(out);
}

int main(void) {
  umask(0);
  test_stat();
  test_open();
  test_pipes();
  test_epoll();
  test_poll_select();
  test_x86_rules();
  test_time();
  test_files();
  test_getdents();
  test_pages_and_misc();
  printf("%d checks, %d failures\n", checks, fails);
  return fails != 0;
}
