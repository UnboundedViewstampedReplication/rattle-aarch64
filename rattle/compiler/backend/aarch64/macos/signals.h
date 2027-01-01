// SPDX-License-Identifier: Apache-2.0
#ifndef RATTLE_MACOS_SIGNALS_H
#define RATTLE_MACOS_SIGNALS_H

#include "linux-error.h"
#include "epoll.h"
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <string.h>
#include <sys/event.h>
#include <sys/socket.h>
#include <unistd.h>

/* std::signal subscribes before spawning threads, with a new close-on-exec
   descriptor, then blocks the same set. The kernel queues delivery events.
   We only support this interface, not arbitrary signalfd operations. */
static const struct { unsigned guest; int host; } rat_signals[] = {
    {1, SIGHUP}, {2, SIGINT}, {3, SIGQUIT}, {10, SIGUSR1},
    {12, SIGUSR2}, {15, SIGTERM}, {28, SIGWINCH}
};
#define RAT_NSIG (sizeof rat_signals / sizeof *rat_signals)

static int64_t rat_signal_call(uint64_t *x) {
    int create = x[8] == 74;
    if (create ? ((int)x[0] != -1 || x[2] != 8 || x[3] != 0x80000)
               : (x[0] || x[2] || x[3] != 8)) return -22;
    if (!x[1]) return -14;
    uint64_t bits;
    memcpy(&bits, (void *)x[1], sizeof bits);
    struct kevent changes[RAT_NSIG];
    int count = 0;
    sigset_t mask;
    sigemptyset(&mask);
    for (unsigned i = 0; i < RAT_NSIG; i++) {
        uint64_t bit = 1ull << (rat_signals[i].guest - 1);
        if (!(bits & bit)) continue;
        bits &= ~bit;
        int sig = rat_signals[i].host;
        sigaddset(&mask, sig);
        EV_SET(&changes[count], sig, EVFILT_SIGNAL, EV_ADD | EV_ENABLE, 0, 0, NULL);
        count++;
    }
    if (bits) return -22;
    if (!create) {
        int e = pthread_sigmask(SIG_BLOCK, &mask, NULL);
        if (!e) return 0;
        errno = e;
        return fail();
    }
    int fd = kqueue();
    if (fd < 0) return fail();
    if (fcntl(fd, F_SETFD, FD_CLOEXEC) < 0 || kevent(fd, changes, count, NULL, 0, NULL) < 0) {
        int64_t error = fail();
        close(fd);
        return error;
    }
    return fd;
}

/* kqueue descriptors do not implement read. Only try kevent for rejected
   reads of at least a signalfd_siginfo. There are no other kqueue users
   in this shim. No global descriptor table to race with close or dup. */
static int64_t rat_read(int fd, void *p, size_t n) {
    /* Linux reads at most this much at once. Darwin refuses a count above INT_MAX. */
    if ((ssize_t)n < 0) return -14;
    if (n > 0x7ffff000) n = 0x7ffff000;
    /* Linux answers a read of nothing from a socket at once and takes nothing. Darwin would take
       the waiting datagram. */
    int type;
    socklen_t size = sizeof type;
    if (!n && !getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &size)) return 0;
    /* A kqueue that stands for an epoll set has no signals to give. */
    if (rat_is_epoll(fd)) return -22;
    ssize_t r = read(fd, p, n);
    if (r >= 0) return r;
    int64_t error = fail();
    if (n < 128 || (error != -9 && error != -22 && error != -6)) return error;
    struct kevent ev;
    int k = kevent(fd, NULL, 0, &ev, 1, NULL);
    if (k < 0) return errno == EINTR ? -4 : error;
    if (k != 1 || ev.filter != EVFILT_SIGNAL) return -5;
    for (unsigned i = 0; i < RAT_NSIG; i++) {
        if (ev.ident == (uintptr_t)rat_signals[i].host) {
            memset(p, 0, 128);
            memcpy(p, &rat_signals[i].guest, 4);
            return 128;
        }
    }
    return -5;
}
#endif
