// SPDX-License-Identifier: Apache-2.0
#ifndef RATTLE_MACOS_IO_H
#define RATTLE_MACOS_IO_H

#include "linux-error.h"
#include "fs.h"
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/select.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

static int64_t rat_io_result(int64_t r) { return r < 0 ? fail() : r; }

enum { RAT_APPEND = 02000, RAT_NONBLOCK = 04000, RAT_ASYNC = 020000,
       RAT_CLOEXEC = 02000000 };

static int64_t rat_pipe2(int *out, unsigned flags) {
    if (flags & ~(RAT_NONBLOCK | RAT_CLOEXEC)) return -22;
    if (!out) return -14;
    int f = (flags & RAT_NONBLOCK ? O_NONBLOCK : 0) |
            (flags & RAT_CLOEXEC ? O_CLOEXEC : 0);
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 270000
    if (__builtin_available(macOS 27.0, *))
        return rat_io_result(pipe2(out, f));
#endif
    // Older Darwin lacks atomic pipe2. Publish the pair only after setup.
    int p[2];
    if (pipe(p)) return fail();
    for (int i = 0; i < 2; ++i) {
        if (((f & O_CLOEXEC) && fcntl(p[i], F_SETFD, FD_CLOEXEC) < 0) ||
            ((f & O_NONBLOCK) && fcntl(p[i], F_SETFL, O_NONBLOCK) < 0)) {
            int64_t err = fail();
            close(p[0]);
            close(p[1]);
            return err;
        }
    }
    memcpy(out, p, sizeof p);
    return 0;
}

static int64_t rat_dup3(int from, int to, unsigned flags) {
    if (from == to || (flags & ~RAT_CLOEXEC)) return -22;
    if (!flags) return rat_io_result(dup2(from, to));
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 270000
    if (__builtin_available(macOS 27.0, *))
        return rat_io_result(dup3(from, to, O_CLOEXEC));
#endif
    if (dup2(from, to) < 0) return fail();
    if (fcntl(to, F_SETFD, FD_CLOEXEC) < 0) {
        int64_t err = fail();
        close(to);
        rat_forget(to);
        return err;
    }
    return to;
}

/* With an exact target use dup3. Otherwise request the lowest available
   descriptor at or above the minimum, as dup and fcntl do. */
static int64_t rat_duplicate(int from, int to, unsigned flags, int exact) {
    if (exact && (from == to || (flags & ~RAT_CLOEXEC))) return -22;
    pthread_mutex_lock(&rat_list_lock);
    int64_t result = -9;
    if (rat_private_fd(from) || (exact && rat_private_fd(to))) goto done;
    struct rat_listing *item = rat_lookup(from);
    if (!item) {
        struct stat st;
        if (fstat(from, &st) < 0) { result = fail(); goto done; }
        if (S_ISDIR(st.st_mode)) {
            item = rat_track_dir(from);
            if (!item) { result = -12; goto done; }
        }
    }
    struct rat_alias *alias = item ? malloc(sizeof *alias) : NULL;
    if (item && !alias) { result = -12; goto done; }
    result = exact ? rat_dup3(from, to, flags) :
        rat_io_result(fcntl(from, flags ? F_DUPFD_CLOEXEC : F_DUPFD, to));
    if (result < 0) {
        free(alias);
    } else {
        if (exact) rat_forget(to);
        if (item) {
            *alias = (struct rat_alias){rat_aliases, (int)result, item};
            rat_aliases = alias;
            ++item->refs;
        }
    }
done:
    pthread_mutex_unlock(&rat_list_lock);
    return result;
}

// AArch64 Linux and Darwin use different flock layouts and lock kinds.
struct rat_io_lock {
    int16_t type, whence;
    int32_t pad;
    int64_t start, len;
    int32_t pid, tail;
};

static int64_t rat_lock(int fd, int cmd, struct rat_io_lock *arg) {
    if (!arg) return -14;
    const short types[] = { F_RDLCK, F_WRLCK, F_UNLCK };
    if ((unsigned)arg->type > 2) return -22;
    const int commands[] = { F_GETLK, F_SETLK, F_SETLKW,
                             F_OFD_GETLK, F_OFD_SETLK, F_OFD_SETLKW };
    int index = cmd < 36 ? cmd - 5 : cmd - 33;
    if (index >= 3 && arg->pid) return -22;
    struct flock lock = { .l_type = types[arg->type], .l_whence = arg->whence,
                          .l_start = arg->start, .l_len = arg->len };
    if (fcntl(fd, commands[index], &lock) < 0) return fail();
    if (index % 3 == 0) {
        if (lock.l_type == F_UNLCK) arg->type = 2;
        else {
            arg->type = lock.l_type == F_RDLCK ? 0 : 1;
            arg->whence = lock.l_whence;
            arg->start = lock.l_start;
            arg->len = lock.l_len;
            arg->pid = lock.l_pid;
        }
    }
    return 0;
}

static int64_t rat_fcntl(int fd, int cmd, uint64_t arg) {
    switch (cmd) {
    case 0: case 1030:
        return rat_duplicate(fd, (int)arg, cmd ? RAT_CLOEXEC : 0, 0);
    case 1: return rat_io_result(fcntl(fd, F_GETFD));
    case 2: return rat_io_result(fcntl(fd, F_SETFD, (int)arg & FD_CLOEXEC));
    case 3: case 4: {
        int f = fcntl(fd, F_GETFL);
        if (f < 0) return fail();
        if (cmd == 3) {
            struct stat s;
            if (fstat(fd, &s) < 0) return fail();
            return (f & O_ACCMODE) | (f & O_APPEND ? RAT_APPEND : 0) |
                   (f & O_NONBLOCK ? RAT_NONBLOCK : 0) |
                   (f & O_ASYNC ? RAT_ASYNC : 0) | (f & O_SYNC ? 04010000 : 0) |
                   (S_ISREG(s.st_mode) || S_ISDIR(s.st_mode) ? 0400000 : 0);
        }
        if (arg & (0200000 | 01000000)) return -95; // O_DIRECT, O_NOATIME
        f &= ~(O_APPEND | O_NONBLOCK | O_ASYNC);
        if (arg & RAT_APPEND) f |= O_APPEND;
        if (arg & RAT_NONBLOCK) f |= O_NONBLOCK;
        if (arg & RAT_ASYNC) f |= O_ASYNC;
        return rat_io_result(fcntl(fd, F_SETFL, f));
    }
    case 5: case 6: case 7: case 36: case 37: case 38:
        return rat_lock(fd, cmd, (struct rat_io_lock *)arg);
    default: return -22;
    }
}

static int64_t rat_ioctl(int fd, unsigned request, void *arg) {
    unsigned long host;
    switch (request) {
    case 0x5411: host = TIOCOUTQ; break;
    case 0x5413: host = TIOCGWINSZ; break;
    case 0x541b: host = FIONREAD; break;
    case 0x5421: host = FIONBIO; break;
    default: return fcntl(fd, F_GETFD) < 0 ? fail() : -25;
    }
    return rat_io_result(ioctl(fd, host, arg));
}

static int rat_bad_timeout(const struct timespec *t) {
    return t && (t->tv_sec < 0 || (unsigned long)t->tv_nsec >= 1000000000);
}

// Raw Linux ppoll and pselect6 return the time remaining to the runtime.
static void rat_time_left(struct timespec *t, struct timespec start) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    t->tv_sec -= now.tv_sec - start.tv_sec;
    t->tv_nsec -= now.tv_nsec - start.tv_nsec;
    if (t->tv_nsec < 0) { --t->tv_sec; t->tv_nsec += 1000000000; }
    if (t->tv_nsec >= 1000000000) { ++t->tv_sec; t->tv_nsec -= 1000000000; }
    if (t->tv_sec < 0) *t = (struct timespec){0};
}

static int64_t rat_pselect6(uint64_t *x) {
    int n = (int)x[0];
    struct timespec *t = (void *)x[4], start;
    if (n < 0 || n > FD_SETSIZE || rat_bad_timeout(t)) return -22;
    const uint64_t *sig = (void *)x[5];
    if (sig && sig[0]) return sig[1] == 8 ? -38 : -22;
    // The guest rounds its bitmaps up to the next 64-bit word. Never
    // read or write a whole Darwin fd_set through those pointers.
    size_t bytes = ((n + 63) / 64) * 8;
    fd_set sets[3] = {0};
    fd_set *args[3] = {0};
    for (int i = 0; i < 3; ++i) {
        if (x[i+1]) {
            args[i] = &sets[i];
            memcpy(args[i], (void *)x[i+1], bytes);
        }
    }
    if (t) clock_gettime(CLOCK_MONOTONIC, &start);
    int64_t r = rat_io_result(pselect(n, args[0], args[1], args[2], t, NULL));
    if (t) rat_time_left(t, start);
    if (r >= 0)
        for (int i = 0; i < 3; ++i)
            if (args[i]) memcpy((void *)x[i+1], args[i], bytes);
    return r;
}

static int64_t rat_ppoll(uint64_t *x) {
    struct pollfd *guest = (void *)x[0];
    unsigned n = (unsigned)x[1];
    struct timespec *t = (void *)x[2], start;
    if (rat_bad_timeout(t)) return -22;
    if (x[3]) return x[4] == 8 ? -38 : -22;
    struct rlimit lim;
    if (getrlimit(RLIMIT_NOFILE, &lim) < 0) return fail();
    if (n > lim.rlim_cur) return -22;
    if (n && !guest) return -14;
    // Darwin reserves bits 9..12 for vnode events. Translate explicitly.
    struct pollfd *host = n ? calloc(n, sizeof *host) : NULL;
    if (n && !host) return -12;
    for (unsigned i = 0; i < n; ++i) {
        int e = guest[i].events;
        host[i].fd = guest[i].fd;
        host[i].events = (e & (POLLIN|POLLPRI|POLLOUT|POLLRDNORM|POLLRDBAND)) |
                         (e & 0x100 ? POLLWRNORM : 0) | (e & 0x200 ? POLLWRBAND : 0);
    }
    int64_t r;
    for (;;) {
        int ms = -1;
        if (t) {
            clock_gettime(CLOCK_MONOTONIC, &start);
            long long delay = t->tv_sec > INT_MAX / 1000 ? INT_MAX :
                 t->tv_sec * 1000 + (t->tv_nsec + 999999) / 1000000;
            ms = delay > INT_MAX ? INT_MAX : (int)delay;
        }
        r = rat_io_result(poll(host, n, ms));
        if (t) rat_time_left(t, start);
        if (r || ms != INT_MAX || !(t->tv_sec || t->tv_nsec)) break;
    }
    if (r >= 0) {
        for (unsigned i = 0; i < n; ++i) {
            int re = host[i].revents;
            guest[i].revents = (re & ~(POLLWRNORM|POLLWRBAND)) |
                (re & POLLWRNORM ? guest[i].events & (0x100 | POLLOUT) : 0) |
                (re & POLLWRBAND ? 0x200 : 0);
        }
    }
    free(host);
    return r;
}

/* Linux answers a read of nothing from a socket at once and takes nothing. Darwin would take the
   waiting datagram. */
static int rat_is_socket(int fd) {
    int type;
    socklen_t len = sizeof type;
    return !getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &len);
}

static int64_t rat_vector_io(uint64_t *x) {
    _Static_assert(sizeof(struct iovec) == 16, "Linux AArch64 iovec");
    int fd = (int)x[0], write_op = x[8] == 66 || x[8] == 70 || x[8] == 287;
    const struct iovec *v = (void *)x[1];
    int64_t off = x[3]; // AArch64 uses the whole low register. x[4] is unused.
    int v2 = x[8] == 286 || x[8] == 287;
    int positioned = x[8] >= 69 && !(v2 && off == -1);
    if (positioned && off < 0) return -22;
    if (v2 && (uint32_t)x[5]) return -95;
    if (x[2] > 1024) return -22;
    int n = (int)x[2];
    if (!n) {
        int f = fcntl(fd, F_GETFL);
        if (f < 0) return fail();
        return (f & O_ACCMODE) == (write_op ? O_RDONLY : O_WRONLY) ? -9 : 0;
    }
    if (!v) return -14;
    if (!write_op && !positioned) {
        int i = 0;
        while (i < n && !v[i].iov_len) i++;
        if (i == n && rat_is_socket(fd)) return 0;
    }
    if (positioned)
        return rat_io_result(write_op ? pwritev(fd, v, n, off) : preadv(fd, v, n, off));
    return rat_io_result(write_op ? writev(fd, v, n) : readv(fd, v, n));
}

static int64_t rat_io_call(uint64_t *x) {
    int fd = (int)x[0];
    switch (x[8]) {
    case 23: return rat_duplicate(fd, 0, 0, 0);
    case 24: return rat_duplicate(fd, (int)x[1], (unsigned)x[2], 1);
    case 25: return rat_fcntl(fd, (int)x[1], x[2]);
    case 29: return rat_ioctl(fd, (unsigned)x[1], (void *)x[2]);
    case 59: return rat_pipe2((int *)x[0], (unsigned)x[1]);
    case 65: case 66: case 69: case 70: case 286: case 287: return rat_vector_io(x);
    case 72: return rat_pselect6(x);
    case 73: return rat_ppoll(x);
    default: return -38;
    }
}
#endif
