// SPDX-License-Identifier: Apache-2.0
/* The Linux arm64 sockets used by std. Include after fail(). As for the rest
   of this shim, pointers passed by a program must refer to valid storage. */
#ifndef RATTLE_MACOS_NET_H
#define RATTLE_MACOS_NET_H

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/uio.h>
#include <sys/un.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <unistd.h>

enum { RAT_NET_NONBLOCK = 0x800, RAT_NET_CLOEXEC = 0x80000 };

static int rat_net_family(int family) {
    switch (family) {
    case 1: return AF_UNIX;
    case 2: return AF_INET;
    case 10: return AF_INET6;
    default: return -97; /* EAFNOSUPPORT */
    }
}

/* Linux starts each address with a little-endian u16 family. Darwin starts
   it with two bytes, length and family. The internet fields after them agree. */
static int rat_net_address(struct sockaddr_storage *storage, const void *address, uint32_t n) {
    if (!address) return -14;
    if (n < 2 || n > 128) return -22;
    uint16_t number;
    memcpy(&number, address, 2);
    int family = rat_net_family(number);
    if (family < 0) return family;
    if (family == AF_UNIX) {
        const char *path = (const char *)address + 2;
        if (n == 2 || !*path) return -95; /* no Linux autobind or abstract namespace */
        if (n > 110) return -22;
        size_t length = strnlen(path, n - 2);
        if (length >= sizeof(((struct sockaddr_un *)0)->sun_path)) return -36;
        n = 2 + length;
    } else {
        unsigned size = family == AF_INET ? sizeof(struct sockaddr_in) : sizeof(struct sockaddr_in6);
        if (n < size) return -22;
        n = size;
    }
    memset(storage, 0, sizeof *storage);
    memcpy(storage, address, n);
    storage->ss_len = n;
    storage->ss_family = family;
    return 0;
}

/* Linux writes at most the supplied capacity but reports the full length.
   Its byte arrays (including the four bytes of socklen_t) may be unaligned. */
static void rat_net_copy(void *dst, void *len, const void *src, uint32_t n) {
    uint32_t capacity;
    memcpy(&capacity, len, 4);
    if (capacity && n) memcpy(dst, src, capacity < n ? capacity : n);
    memcpy(len, &n, 4);
}

static void rat_net_name(void *dst, void *len, struct sockaddr_storage *storage, socklen_t n) {
    unsigned char *p = (unsigned char *)storage;
    uint16_t number = 0;
    if (n > sizeof *storage) n = sizeof *storage;
    if (n >= 2) {
        switch (storage->ss_family) {
        case AF_INET: number = 2; break;
        case AF_INET6: number = 10; break;
        case AF_UNIX:
            number = 1;
            /* Linux includes the terminating zero for a pathname. */
            if (n > sizeof(struct sockaddr_un)) n = sizeof(struct sockaddr_un);
            if (n > 2 && p[2]) {
                n = 3 + strnlen((char *)p + 2, n - 2);
                p[n - 1] = 0;
            }
            else n = 2;
            break;
        }
    }
    memcpy(p, &number, 2);
    rat_net_copy(dst, len, p, number ? n : 0);
}

/* Darwin has no accept4. New sockets are private until returned to the
   program, but setting CLOEXEC this way is not atomic against a concurrent exec. */
static int64_t rat_net_configure(int fd, int flags) {
    if ((flags & RAT_NET_CLOEXEC) && fcntl(fd, F_SETFD, FD_CLOEXEC) < 0) return fail();
    int old = fcntl(fd, F_GETFL);
    if (old < 0) return fail();
    /* On Darwin accept inherits nonblocking mode from the listener. */
    int mode = (flags & RAT_NET_NONBLOCK) ? old | O_NONBLOCK : old & ~O_NONBLOCK;
    if (mode != old && fcntl(fd, F_SETFL, mode) < 0) return fail();
    return 0;
}

static int64_t rat_net_create(const uint64_t *x) {
    int family = rat_net_family((int)x[0]);
    if (family < 0) return family;
    int flags = (int)x[1], type = flags & 15, fds[2];
    if (flags & ~(15 | RAT_NET_NONBLOCK | RAT_NET_CLOEXEC)) return -22;
    if (type != SOCK_STREAM && type != SOCK_DGRAM) return -94;
    int pair = x[8] == 199;
    if (pair) {
        if (!x[3]) return -14;
        if (socketpair(family, type, (int)x[2], fds) < 0) return fail();
    } else {
        fds[0] = socket(family, type, (int)x[2]);
        if (fds[0] < 0) return fail();
    }
    int64_t status = rat_net_configure(fds[0], flags);
    if (pair && !status) status = rat_net_configure(fds[1], flags);
    if (status) {
        close(fds[0]);
        if (pair) close(fds[1]);
        return status;
    }
    if (!pair) return fds[0];
    memcpy((void *)x[3], fds, sizeof fds);
    return 0;
}

/* Map option names explicitly. Passing Linux numbers directly would select
   unrelated options. A byte on Darwin can represent a Linux multicast int. */
enum rat_net_kind { RAT_INT, RAT_BOOL, RAT_BYTE, RAT_TIME, RAT_LINGER, RAT_ERROR, RAT_JOIN };
struct rat_net_option { int level, name, native, kind; };
static const struct rat_net_option rat_net_options[] = {
    {1, 2, SO_REUSEADDR, RAT_BOOL}, {1, 3, SO_TYPE, RAT_INT}, {1, 4, SO_ERROR, RAT_ERROR},
    {1, 6, SO_BROADCAST, RAT_BOOL}, {1, 7, SO_SNDBUF, RAT_INT}, {1, 8, SO_RCVBUF, RAT_INT},
    {1, 9, SO_KEEPALIVE, RAT_BOOL}, {1, 13, SO_LINGER_SEC, RAT_LINGER},
    {1, 15, SO_REUSEPORT, RAT_BOOL}, {1, 20, SO_RCVTIMEO, RAT_TIME}, {1, 21, SO_SNDTIMEO, RAT_TIME},
    {6, 1, TCP_NODELAY, RAT_BOOL}, {6, 4, TCP_KEEPALIVE, RAT_INT},
    {6, 5, TCP_KEEPINTVL, RAT_INT}, {6, 6, TCP_KEEPCNT, RAT_INT},
    {0, 2, IP_TTL, RAT_INT}, {0, 33, IP_MULTICAST_TTL, RAT_BYTE},
    {0, 34, IP_MULTICAST_LOOP, RAT_BYTE},
    {0, 35, IP_ADD_MEMBERSHIP, RAT_JOIN}, {0, 36, IP_DROP_MEMBERSHIP, RAT_JOIN},
    {41, 16, IPV6_UNICAST_HOPS, RAT_INT}, {41, 18, IPV6_MULTICAST_HOPS, RAT_INT},
    {41, 19, IPV6_MULTICAST_LOOP, RAT_BOOL}, {41, 20, IPV6_JOIN_GROUP, RAT_JOIN},
    {41, 21, IPV6_LEAVE_GROUP, RAT_JOIN}, {41, 26, IPV6_V6ONLY, RAT_BOOL},
};

static int64_t rat_net_sockopt(const uint64_t *x) {
    int fd = (int)x[0], level = (int)x[1], name = (int)x[2];
    const struct rat_net_option *option = NULL;
    for (size_t i = 0; i < sizeof rat_net_options / sizeof *rat_net_options; ++i) {
        if (rat_net_options[i].level == level && rat_net_options[i].name == name) {
            option = &rat_net_options[i];
            break;
        }
    }
    if (!option) return -92;
    if (level == 1) level = SOL_SOCKET;
    int key = option->native, kind = option->kind;
    void *value = (void *)x[3];
    if (!value) return -14;
    unsigned width = kind == RAT_TIME ? 16 : kind == RAT_LINGER ? 8 : 4;
    int number = 0;
    struct timeval t = {0};
    if (x[8] == 208) {
        uint32_t n = x[4];
        if (kind == RAT_JOIN) {
            if (n != (level == IPPROTO_IP ? 8u : 20u)) return -22;
            return setsockopt(fd, level, key, value, n) < 0 ? fail() : 0;
        }
        if (n < width) return -22;
        if (kind == RAT_TIME) {
            int64_t parts[2];
            memcpy(parts, value, 16);
            if (parts[1] < 0 || parts[1] >= 1000000) return -33;
            t.tv_sec = parts[0];
            t.tv_usec = parts[1];
            value = &t;
            width = sizeof t;
        } else if (kind == RAT_BYTE) {
            memcpy(&number, value, 4);
            if (number < 0 || number > 255) return -22;
            width = 1;
        }
        return setsockopt(fd, level, key, value, width) < 0 ? fail() : 0;
    }
    if (!x[4]) return -14;
    struct linger linger = {0};
    void *out = &number;
    socklen_t n = sizeof number;
    if (kind == RAT_JOIN) return -92;
    if (kind == RAT_TIME) out = &t, n = sizeof t;
    if (kind == RAT_LINGER) out = &linger, n = sizeof linger;
    if (kind == RAT_BYTE) n = 1;
    if (getsockopt(fd, level, key, out, &n) < 0) return fail();
    int64_t parts[2] = {t.tv_sec, t.tv_usec};
    if (kind == RAT_TIME) out = parts;
    if (kind == RAT_BOOL) number = !!number;
    if (kind == RAT_LINGER) linger.l_onoff = !!linger.l_onoff;
    if (kind == RAT_ERROR && number) {
        errno = number;
        number = (int)-fail();
    }
    rat_net_copy(value, (void *)x[4], out, width);
    return 0;
}

static int rat_net_flags(unsigned flags) {
    if (flags & ~(1u | 2 | 4 | 0x40 | 0x80 | 0x100 | 0x4000)) return -95;
    return ((flags & 1) ? MSG_OOB : 0) | ((flags & 2) ? MSG_PEEK : 0) |
           ((flags & 4) ? MSG_DONTROUTE : 0) | ((flags & 0x40) ? MSG_DONTWAIT : 0) |
           ((flags & 0x80) ? MSG_EOR : 0) | ((flags & 0x100) ? MSG_WAITALL : 0) |
           ((flags & 0x4000) ? MSG_NOSIGNAL : 0);
}

/* Linux waits for a datagram and uses it up even if the buffer has no room at all.
   Darwin returns 0 at once if none has arrived, which on loopback can be just after
   it was sent. A receive into a spare byte waits and takes it. */
static int rat_net_datagram(int fd) {
    int type = 0;
    socklen_t n = sizeof type;
    return getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &n) == 0 && type == SOCK_DGRAM;
}

/* std/src/io/messages.rt uses seven u64 words and no ancillary data.
   Darwin msghdr has different field widths. Its iovec has the same layout. */
static int64_t rat_net_message(const uint64_t *x) {
    int flags = rat_net_flags(x[2]);
    if (flags < 0) return flags;
    if (!x[1]) return -14;
    uint64_t h[7];
    memcpy(h, (void *)x[1], sizeof h);
    if (h[5]) return -95;
    if (h[3] > 1024) return -90;
    struct sockaddr_storage addr = {0};
    struct msghdr msg = {0};
    msg.msg_iov = (struct iovec *)h[2];
    msg.msg_iovlen = h[3];
    if (h[0]) {
        msg.msg_name = &addr;
        msg.msg_namelen = sizeof addr;
    }
    if (x[8] == 211) {
        if (h[0]) {
            int error = rat_net_address(&addr, (void *)h[0], h[1]);
            if (error) return error;
            msg.msg_namelen = addr.ss_len;
        }
        ssize_t r = sendmsg((int)x[0], &msg, flags);
        return r < 0 ? fail() : r;
    }
    /* A missing list is left to the kernel, which refuses it. */
    size_t room = h[3] && !h[2];
    for (uint64_t i = 0; h[2] && i < h[3]; ++i) room += msg.msg_iov[i].iov_len;
    char byte;
    struct iovec spare = {&byte, 1};
    int empty = !room && rat_net_datagram((int)x[0]);
    if (empty) {
        msg.msg_iov = &spare;
        msg.msg_iovlen = 1;
    }
    ssize_t r = recvmsg((int)x[0], &msg, flags);
    if (r < 0) return fail();
    if (empty && r) {
        msg.msg_flags |= MSG_TRUNC;
        r = 0;
    }
    if (h[0]) rat_net_name((void *)h[0], &h[1], &addr, msg.msg_namelen);
    int f = msg.msg_flags;
    h[6] = ((f & MSG_OOB) ? 1 : 0) | ((f & MSG_CTRUNC) ? 8 : 0) |
           ((f & MSG_TRUNC) ? 32 : 0) | ((f & MSG_EOR) ? 128 : 0);
    /* Only what Linux writes: the name's size where there's a name, the control data's size and the
       message's flags. The rest of the header is never written. */
    if (h[0]) memcpy((char *)x[1] + 8, &h[1], 4);
    memcpy((char *)x[1] + 40, &h[5], 8);
    memcpy((char *)x[1] + 48, &h[6], 4);
    return r;
}

static int64_t rat_net_call(uint64_t *x) {
    int fd = (int)x[0], flags;
    struct sockaddr_storage addr = {0};
    struct sockaddr *sa = (struct sockaddr *)&addr;
    socklen_t n = sizeof addr;
    int64_t r;
    switch (x[8]) {
    case 198: case 199: return rat_net_create(x);
    case 200: case 203: /* bind, connect */
        r = rat_net_address(&addr, (void *)x[1], x[2]);
        if (r) return r;
        r = x[8] == 200 ? bind(fd, sa, addr.ss_len) : connect(fd, sa, addr.ss_len);
        break;
    case 201: r = listen(fd, (int)x[1]); break;
    case 202: case 242: { /* accept, accept4 */
        flags = x[8] == 242 ? (int)x[3] : 0;
        if (flags & ~(RAT_NET_NONBLOCK | RAT_NET_CLOEXEC)) return -22;
        if (x[1] && !x[2]) return -14;
        int client = accept(fd, sa, &n);
        if (client < 0) return fail();
        r = rat_net_configure(client, flags);
        if (r) { close(client); return r; }
        if (x[1]) rat_net_name((void *)x[1], (void *)x[2], &addr, n);
        return client;
    }
    case 204: case 205: /* getsockname, getpeername */
        if (!x[1] || !x[2]) return -14;
        r = x[8] == 204 ? getsockname(fd, sa, &n) : getpeername(fd, sa, &n);
        if (r == 0) rat_net_name((void *)x[1], (void *)x[2], &addr, n);
        break;
    case 206: case 207: /* sendto, recvfrom */
        flags = rat_net_flags(x[3]);
        if (flags < 0) return flags;
        if (x[8] == 206) {
            if (x[4]) {
                r = rat_net_address(&addr, (void *)x[4], x[5]);
                if (r) return r;
            }
            r = sendto(fd, (void *)x[1], x[2], flags, x[4] ? sa : NULL, addr.ss_len);
        } else {
            if (x[4] && !x[5]) return -14;
            char byte;
            int empty = !x[2] && rat_net_datagram(fd);
            r = recvfrom(fd, empty ? &byte : (void *)x[1], empty ? 1 : x[2], flags,
                         x[4] ? sa : NULL, x[4] ? &n : NULL);
            if (empty && r > 0) r = 0;
            if (r >= 0 && x[4]) rat_net_name((void *)x[4], (void *)x[5], &addr, n);
        }
        break;
    case 208: case 209: return rat_net_sockopt(x);
    case 210: r = shutdown(fd, (int)x[1]); break;
    case 211: case 212: return rat_net_message(x);
    default: return -38;
    }
    return r < 0 ? fail() : r;
}
#endif
