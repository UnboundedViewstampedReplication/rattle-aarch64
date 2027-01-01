// SPDX-License-Identifier: Apache-2.0
#ifndef RATTLE_MACOS_EPOLL_H
#define RATTLE_MACOS_EPOLL_H

/* Linux's epoll for sockets, on a kqueue. The kqueue only says that something changed: each
   filter is EV_CLEAR. What is ready is asked of poll(), so a level registration is exact, and an edge
   registration is reported once for each change. Events are in AArch64's form. */

#include "linux-error.h"
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/event.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

enum {
    RAT_EPOLLIN = 1, RAT_EPOLLOUT = 4, RAT_EPOLLERR = 8, RAT_EPOLLHUP = 0x10,
    RAT_EPOLLRDHUP = 0x2000, RAT_EPOLLONESHOT = 1u << 30,
};
#define RAT_EPOLLET (1u << 31)
#define RAT_EPOLL_EVENTS (RAT_EPOLLIN | RAT_EPOLLOUT | RAT_EPOLLERR | RAT_EPOLLHUP | \
                          RAT_EPOLLRDHUP | RAT_EPOLLONESHOT | RAT_EPOLLET)

struct rat_event { uint32_t events, pad; uint64_t data; };
_Static_assert(sizeof(struct rat_event) == 16, "Linux AArch64 epoll_event");

/* A registration, or with fd -1 the epoll set itself. */
struct rat_watch {
    int set, fd;
    uint32_t events;
    uint64_t data;
    int changed, read_over, write_over, spent;
    struct rat_watch *next;
};
static struct rat_watch *rat_watches;
static pthread_mutex_t rat_watch_lock = PTHREAD_MUTEX_INITIALIZER;

static inline struct rat_watch **rat_watch_find(int set, int fd) {
    struct rat_watch **at = &rat_watches;
    while (*at && ((*at)->set != set || (*at)->fd != fd)) at = &(*at)->next;
    return at;
}

static inline int rat_is_epoll(int fd) {
    pthread_mutex_lock(&rat_watch_lock);
    int found = *rat_watch_find(fd, -1) != NULL;
    pthread_mutex_unlock(&rat_watch_lock);
    return found;
}

/* A number that is closed or taken over is no set and no registration any more. */
static inline void rat_epoll_forget(int fd) {
    pthread_mutex_lock(&rat_watch_lock);
    struct rat_watch **at = &rat_watches;
    while (*at) {
        struct rat_watch *w = *at;
        if (w->set == fd || w->fd == fd) {
            *at = w->next;
            free(w);
        } else {
            at = &w->next;
        }
    }
    pthread_mutex_unlock(&rat_watch_lock);
}

static inline struct rat_watch *rat_watch_new(int set, int fd) {
    struct rat_watch *w = calloc(1, sizeof *w);
    if (w) {
        w->set = set, w->fd = fd, w->next = rat_watches;
        rat_watches = w;
    }
    return w;
}

static inline int64_t rat_epoll_create(int flags) {
    if (flags & ~02000000) return -22;
    int set = kqueue(); /* which no child inherits */
    if (set < 0) return fail();
    rat_epoll_forget(set);
    pthread_mutex_lock(&rat_watch_lock);
    int made = rat_watch_new(set, -1) != NULL;
    pthread_mutex_unlock(&rat_watch_lock);
    struct kevent next;
    EV_SET(&next, 0, EVFILT_USER, EV_ADD | EV_CLEAR, 0, 0, NULL);
    if (!made || kevent(set, &next, 1, NULL, 0, NULL)) {
        rat_epoll_forget(set);
        close(set);
        return -12;
    }
    return set;
}

/* Both filters, always: a peer that goes away is reported whether it was asked for or not. */
static inline int rat_watch_filters(int set, int fd, int flags) {
    struct kevent change[2];
    EV_SET(&change[0], fd, EVFILT_READ, flags, 0, 0, NULL);
    EV_SET(&change[1], fd, EVFILT_WRITE, flags, 0, 0, NULL);
    return kevent(set, change, 2, NULL, 0, NULL);
}

static inline int64_t rat_epoll_ctl(int set, int operation, int fd, const struct rat_event *event) {
    if (operation < 1 || operation > 3) return -22;
    if (operation != 2 && !event) return -14;
    if (fcntl(set, F_GETFD) < 0 || fcntl(fd, F_GETFD) < 0) return -9;
    if (set == fd || !rat_is_epoll(set)) return -22;
    int type;
    socklen_t size = sizeof type;
    if (getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &size)) return -1; /* sockets only: EPERM */
    if (operation != 2 && (event->events & ~RAT_EPOLL_EVENTS)) return -22;
    pthread_mutex_lock(&rat_watch_lock);
    struct rat_watch **at = rat_watch_find(set, fd), *w = *at;
    int64_t result = 0;
    if (operation == 1 ? w != NULL : w == NULL) {
        result = operation == 1 ? -17 : -2;
    } else {
        if (operation != 1) rat_watch_filters(set, fd, EV_DELETE);
        if (operation == 2) {
            *at = w->next;
            free(w);
        } else if (!w && !(w = rat_watch_new(set, fd))) {
            result = -12;
        } else {
            w->events = event->events, w->data = event->data;
            w->changed = w->read_over = w->write_over = w->spent = 0;
            if (rat_watch_filters(set, fd, EV_ADD | EV_CLEAR)) result = fail();
        }
    }
    pthread_mutex_unlock(&rat_watch_lock);
    return result;
}

/* What Linux would report of one registration now. */
static inline uint32_t rat_watch_ready(struct rat_watch *w) {
    struct pollfd p = { w->fd, POLLIN | POLLOUT, 0 };
    if (poll(&p, 1, 0) < 0) return 0;
    uint32_t ready = 0;
    if (p.revents & POLLIN) ready |= RAT_EPOLLIN;
    if (p.revents & POLLOUT) ready |= RAT_EPOLLOUT;
    if (p.revents & POLLERR) ready |= RAT_EPOLLERR;
    if (w->read_over) ready |= RAT_EPOLLIN | RAT_EPOLLRDHUP;
    if (w->read_over && w->write_over) ready |= RAT_EPOLLHUP | RAT_EPOLLOUT;
    return ready & (w->events | RAT_EPOLLERR | RAT_EPOLLHUP);
}

/* Notes what the filters saw. Only a change that was asked about counts for an edge. */
static inline void rat_epoll_note(int set, const struct kevent *seen, int count) {
    for (int i = 0; i < count; i++) {
        if (seen[i].filter == EVFILT_USER) continue; /* its ident is no descriptor */
        struct rat_watch *w = *rat_watch_find(set, (int)seen[i].ident);
        if (!w) continue;
        int read = seen[i].filter == EVFILT_READ, over = (seen[i].flags & EV_EOF) != 0;
        if (over) *(read ? &w->read_over : &w->write_over) = 1;
        if (over || (w->events & (read ? RAT_EPOLLIN : RAT_EPOLLOUT))) w->changed = 1;
    }
}

/* Fills the events, and moves each reported registration behind the others. `more` says that
   another waiter may find something: a registration wasn't looked at, or a level one was reported
   and stays ready. Linux wakes the next waiter then. */
static inline int rat_epoll_collect(int set, struct rat_event *events, int most, int *more) {
    struct rat_watch **at = &rat_watches, *reported = NULL, **tail = &reported;
    int count = 0;
    while (*at && count < most) {
        struct rat_watch *w = *at;
        uint32_t ready = 0;
        if (w->set == set && w->fd >= 0 && !w->spent && (!(w->events & RAT_EPOLLET) || w->changed))
            ready = rat_watch_ready(w);
        if (w->set == set) w->changed = 0;
        if (!ready) {
            at = &w->next;
            continue;
        }
        events[count++] = (struct rat_event){ready, 0, w->data};
        if (w->events & RAT_EPOLLONESHOT) w->spent = 1;
        else if (!(w->events & RAT_EPOLLET)) *more = 1;
        *at = w->next;
        w->next = NULL;
        *tail = w;
        tail = &w->next;
    }
    while (*at) {
        if ((*at)->set == set && (*at)->fd >= 0) *more = 1;
        at = &(*at)->next;
    }
    *at = reported;
    return count;
}

static inline int64_t rat_epoll_wait(int set, struct rat_event *events, int most, int timeout,
                              const void *mask) {
    if (most <= 0 || most > 0x7fffffff / 16) return -22;
    if (mask) return -38; /* a signal mask for the wait is not there yet */
    if (!events) return -14;
    if (!rat_is_epoll(set)) return fcntl(set, F_GETFD) < 0 ? -9 : -22;
    struct timespec end, now, left = {0, 0};
    clock_gettime(CLOCK_MONOTONIC, &end);
    if (timeout > 0) {
        end.tv_sec += timeout / 1000;
        end.tv_nsec += (timeout % 1000) * 1000000l;
        if (end.tv_nsec >= 1000000000l) end.tv_sec++, end.tv_nsec -= 1000000000l;
    }
    struct kevent seen[64];
    const struct timespec none = {0, 0};
    int n = kevent(set, NULL, 0, seen, 64, &none);
    for (;;) {
        if (n < 0) return fail();
        pthread_mutex_lock(&rat_watch_lock);
        rat_epoll_note(set, seen, n);
        int more = 0;
        int count = rat_epoll_collect(set, events, most, &more);
        pthread_mutex_unlock(&rat_watch_lock);
        if (count && more) {
            struct kevent next; /* the filters are EV_CLEAR, so wake the next waiter by hand */
            EV_SET(&next, 0, EVFILT_USER, 0, NOTE_TRIGGER, 0, NULL);
            kevent(set, &next, 1, NULL, 0, NULL);
        }
        if (count || (!timeout && n < 64)) return count;
        if (timeout > 0) {
            clock_gettime(CLOCK_MONOTONIC, &now);
            left.tv_sec = end.tv_sec - now.tv_sec;
            left.tv_nsec = end.tv_nsec - now.tv_nsec;
            if (left.tv_nsec < 0) left.tv_sec--, left.tv_nsec += 1000000000l;
            if (left.tv_sec < 0) return 0;
        } else if (!timeout) {
            left.tv_sec = left.tv_nsec = 0;
        }
        n = kevent(set, NULL, 0, seen, 64, timeout >= 0 ? &left : NULL);
    }
}

static inline int64_t rat_epoll_call(uint64_t *x) {
    if (x[8] == 20) return rat_epoll_create((int)x[0]);
    if (x[8] == 21)
        return rat_epoll_ctl((int)x[0], (int)x[1], (int)x[2], (const void *)x[3]);
    return rat_epoll_wait((int)x[0], (void *)x[1], (int)x[2], (int)x[3], (const void *)x[4]);
}
#endif
