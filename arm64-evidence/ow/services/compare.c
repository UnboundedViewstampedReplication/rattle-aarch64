// SPDX-License-Identifier: Apache-2.0
// Run the same programs through C syscalls and generated AArch64 runtime routines.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

#define SERVICE(name, sys, nr, mask) \
    extern char rt_##name[], probe_##name[]; \
    _Static_assert(SYS_##sys == nr, "kernel number mismatch: " #name);
#include "services.h"
#undef SERVICE
enum service {
#define SERVICE(name, sys, nr, mask) ID_##name,
#include "services.h"
#undef SERVICE
    COUNT
};
static struct entry {
    const char *name;
    int number, narrow;
    void *actual, *probe;
    unsigned ok, errors;
} rows[] = {
#define SERVICE(name, sys, nr, mask) {#name, SYS_##sys, mask, rt_##name, probe_##name, 0, 0},
#include "services.h"
#undef SERVICE
};

long call_rt(void *, long, long, long, long, long, long);
long captured[7];
static int runtime;
static unsigned requests;

#define CHECK(v) do { if (!(v)) { \
    fprintf(stderr, "%s:%d %s check failed: %s (errno %d)\n", __FILE__, __LINE__, \
            runtime ? "rt" : "c", #v, errno); exit(1); } } while (0)
#define PTR(x) ((long)(x))
#define ASK(name, ...) request(ID_##name, (long[6]){__VA_ARGS__})
#define SIX(a) (a)[0], (a)[1], (a)[2], (a)[3], (a)[4], (a)[5]

static long flags(long f) {
    // O_DIRECT, O_LARGEFILE, O_DIRECTORY, O_NOFOLLOW trade places.
    return (f & ~0x3c000L) | ((f & 0x30000L) >> 2) | ((f & 0xc000L) << 2);
}

static long execute(enum service id, long args[6], int fail) {
    struct entry *row = &rows[id];
    long result;
    for (int i = 0; i < 6; i++)
        if (row->narrow & (1 << i)) args[i] = (uint32_t)args[i];
    if (runtime) {
        long language[6];
        memcpy(language, args, sizeof language);
        if (id == ID_openat) language[2] = flags(args[2]);
        if (id == ID_pipe2) language[1] = flags(args[1]);
        for (int i = 0; i < 6; i++)
            if (row->narrow & (1 << i)) language[i] |= 0x2adecafe00000000L;
        memset(captured, 0xff, sizeof captured);
        call_rt(row->probe, SIX(language));
        CHECK(captured[6] == row->number);
        for (int i = 0; i < 6; i++) {
            if (captured[i] != args[i]) {
                fprintf(stderr, "%s x%d expected %lx got %lx\n", row->name, i, args[i], captured[i]);
                exit(1);
            }
        }
        result = call_rt(row->actual, SIX(language));
    } else {
        result = syscall(row->number, SIX(args));
        if (result == -1) result = -errno;
        if (id == ID_fcntl_getfl && result >= 0) result = flags(result);
    }
    if ((result < 0) != fail) {
        fprintf(stderr, "%s %s expected %s, got %ld (%s)\n", runtime ? "rt" : "c", row->name,
                fail ? "failure" : "success", result, result < 0 ? strerror((int)-result) : "OK");
        exit(1);
    }
    if (fail) row->errors++; else row->ok++;
    requests++;
    // A pid is process-local. Verify it against libc within each execution.
    if (id == ID_getpid) CHECK(result == getpid());
    printf("request %s %ld\n", row->name, id == ID_getpid ? 1L : result);
    return result;
}

static long request(enum service id, long args[6]) {
    // First exercise the same selector and payload with an invalid fd, family,
    // flag, clock, or duration. These kernel error paths can be outside MIR.
    if (id != ID_getpid) {
        struct timespec invalid = {0, 1000000000};
        long bad[6];
        memcpy(bad, args, sizeof bad);
        switch (id) {
        case ID_socket: case ID_socketpair: bad[0] = 0x7fffffff; break;
        case ID_eventfd2: case ID_pipe2: bad[1] = 0x40000000; break;
        case ID_clock_gettime: case ID_clock_nanosleep: bad[0] = 0x7fffffff; break;
        case ID_getrandom: bad[2] = 0x40000000; break;
        case ID_nanosleep: bad[0] = PTR(&invalid); break;
        case ID_ppoll: bad[2] = PTR(&invalid); break;
        default: bad[0] = -1; break;
        }
        execute(id, bad, 1);
    }
    return execute(id, args, 0);
}

static void bytes(const void *p, size_t n) {
    const unsigned char *data = p;
    printf("bytes %zu ", n);
    for (size_t i = 0; i < n; i++) printf("%02x", data[i]);
    puts("");
}

static void files(int pass) {
    const char *msg = pass ? "abcdef01234567" : "abcdef";
    const long n = (long)strlen(msg);
    char data[32] = {0};
    ASK(mkdirat, AT_FDCWD, PTR("dir"), 0700, 3);
    int d = ASK(openat, AT_FDCWD, PTR("dir"), O_RDONLY | O_NOCTTY | O_DIRECTORY | O_NOFOLLOW, 0, 3);
    int fd = ASK(openat, d, PTR("a"), O_RDWR | O_NOCTTY | O_CREAT | O_EXCL | O_CLOEXEC, 0600, 1);
    int dupe = ASK(dup, fd);
    CHECK(ASK(dup3, fd, 40, O_CLOEXEC) == 40);
    ASK(close, 40);
    ASK(close, dupe);
    CHECK(ASK(write, fd, PTR(msg), n) == n);
    CHECK(ASK(lseek, fd, 0, SEEK_SET) == 0);
    CHECK(ASK(read, fd, PTR(data), sizeof data) == n);
    CHECK(!memcmp(data, msg, n));
    bytes(data, sizeof data);
    CHECK(ASK(pwrite64, fd, PTR("XY"), 2, 1) == 2);
    CHECK(ASK(pread64, fd, PTR(data), n, 0) == n);
    CHECK(!memcmp(data, "aXY", 3));
    bytes(data, n);
    struct iovec vec[2] = {{(void *)msg, 2}, {(void *)(msg + 2), n - 2}};
    struct iovec readback[2] = {{data, 3}, {data + 3, 25}};
    ASK(ftruncate, fd, 0);
    ASK(lseek, fd, 0, SEEK_SET);
    CHECK(ASK(writev, fd, PTR(vec), 2) == n);
    CHECK(ASK(pwritev, fd, PTR(vec), 2, n, 0) == n);
    CHECK(ASK(pwritev2, fd, PTR(vec), 2, n * 2, 0, 0) == n);
    ASK(lseek, fd, n * 2, SEEK_SET);
    // Each scatter operation reaches EOF inside the second vector.
    for (int i = 0; i < 3; i++) {
        memset(data, 0x5a, sizeof data);
        long got = i == 0 ? ASK(readv, fd, PTR(readback), 2)
                 : i == 1 ? ASK(preadv, fd, PTR(readback), 2, n * 2, 0)
                          : ASK(preadv2, fd, PTR(readback), 2, n * 2, 0, 0);
        CHECK(got == n && !memcmp(data, msg, n) && data[n] == 0x5a);
        bytes(data, sizeof data);
    }
    ASK(fallocate, fd, 0, 0, 4096);
    ASK(fsync, fd);
    ASK(fdatasync, fd);
    ASK(sync_file_range, fd, 0, 4096, 0);
    ASK(fadvise64, fd, 0, 4096, POSIX_FADV_SEQUENTIAL);
    ASK(readahead, fd, 0, 4096);
    ASK(renameat2, d, PTR("a"), d, PTR("b"), 0);
    struct statx st = {0};
    ASK(statx, d, PTR("b"), 0, STATX_SIZE | STATX_TYPE, PTR(&st));
    CHECK(S_ISREG(st.stx_mode) && st.stx_size == 4096);
    bytes(&st.stx_size, sizeof st.stx_size);
    bytes(&st.stx_mode, sizeof st.stx_mode);
    unsigned char entries[1024] = {0};
    long length = ASK(getdents64, d, PTR(entries), sizeof entries);
    unsigned found = 0;
    for (long offset = 0; offset < length;) {
        uint16_t span;
        CHECK(length - offset >= 20);
        memcpy(&span, entries + offset + 16, 2);
        CHECK(span >= 20 && offset + span <= length);
        const char *name = (char *)entries + offset + 19;
        CHECK(memchr(name, 0, span - 19));
        if (!strcmp(name, "b")) found++;
        else CHECK(!strcmp(name, ".") || !strcmp(name, ".."));
        offset += span;
    }
    CHECK(found == 1);
    ASK(close, fd);
    ASK(unlinkat, d, PTR("b"), 0, 1);
    ASK(close, d);
    ASK(unlinkat, AT_FDCWD, PTR("dir"), AT_REMOVEDIR, 3);
}

static void descriptors(void) {
    int pp[2];
    ASK(pipe2, PTR(pp), O_NONBLOCK | O_CLOEXEC | O_DIRECT);
    bytes(pp, sizeof pp);
    CHECK(ASK(fcntl_getfl, pp[1], F_GETFL) & 040000);
    CHECK(ASK(fcntl_getfd, pp[0], F_GETFD) == FD_CLOEXEC);
    ASK(fcntl_setfd, pp[0], F_SETFD, 0);
    CHECK(ASK(fcntl_getfd, pp[0], F_GETFD) == 0);
    int fd = ASK(fcntl_dupfd, pp[0], F_DUPFD, 32);
    CHECK(fd == 32 && fcntl(fd, F_GETFD) == 0);
    ASK(close, fd);
    fd = ASK(fcntl_dupfd_cloexec, pp[0], F_DUPFD_CLOEXEC, 33);
    CHECK(fd == 33 && fcntl(fd, F_GETFD) == FD_CLOEXEC);
    ASK(close, fd);
    long size = ASK(fcntl_getpipe_sz, pp[0], F_GETPIPE_SZ);
    CHECK(ASK(fcntl_setpipe_sz, pp[1], F_SETPIPE_SZ, size) == size);
    int one = 1, count = -1;
    ASK(ioctl_fionbio, pp[0], FIONBIO, PTR(&one));
    CHECK(ASK(write, pp[1], PTR("hello"), 5) == 5);
    ASK(ioctl_fionread, pp[0], FIONREAD, PTR(&count));
    CHECK(count == 5);
    bytes(&count, sizeof count);
    struct pollfd poller = {pp[0], POLLIN, 0};
    struct timespec delay = {0, 0};
    CHECK(ASK(ppoll, PTR(&poller), 1, PTR(&delay), 0, 8) == 1);
    CHECK(poller.revents == POLLIN);
    bytes(&poller.revents, sizeof poller.revents);
    ASK(close, pp[0]);
    ASK(close, pp[1]);

    int mem = memfd_create("service", MFD_ALLOW_SEALING);
    CHECK(mem >= 0);
    struct flock lock = { .l_type = F_WRLCK, .l_whence = SEEK_SET, .l_len = 8 };
    ASK(fcntl_getlk, mem, F_GETLK, PTR(&lock));
    CHECK(lock.l_type == F_UNLCK);
    bytes(&lock, sizeof lock);
    lock.l_type = F_WRLCK;
    ASK(fcntl_setlk, mem, F_SETLK, PTR(&lock));
    lock.l_type = F_UNLCK;
    ASK(fcntl_setlkw, mem, F_SETLKW, PTR(&lock));
    lock.l_type = F_WRLCK;
    ASK(fcntl_ofd_getlk, mem, F_OFD_GETLK, PTR(&lock));
    CHECK(lock.l_type == F_UNLCK);
    bytes(&lock, sizeof lock);
    lock.l_type = F_WRLCK;
    ASK(fcntl_ofd_setlk, mem, F_OFD_SETLK, PTR(&lock));
    lock.l_type = F_UNLCK;
    ASK(fcntl_ofd_setlkw, mem, F_OFD_SETLKW, PTR(&lock));
    ASK(fcntl_add_seals, mem, F_ADD_SEALS, F_SEAL_GROW);
    CHECK(ASK(fcntl_get_seals, mem, F_GET_SEALS) & F_SEAL_GROW);
    CHECK(ftruncate(mem, 1) == -1 && errno == EPERM);
    ASK(close, mem);
    int ev = ASK(eventfd2, 11, EFD_CLOEXEC | EFD_NONBLOCK);
    uint64_t value = 0;
    CHECK(ASK(read, ev, PTR(&value), 8) == 8 && value == 11);
    bytes(&value, sizeof value);
    ASK(close, ev);
}

static void options(int tcp, int pass) {
    int one = 1, n = 4 + pass, buffer = 32768 + pass * 4096;
    struct timeval limit = {1, 0};
    struct linger linger = {1, 2};
#define SET(name, level, what, val) ASK(setsockopt_##name, tcp, level, what, PTR(&val), sizeof val)
    SET(reuseaddr, SOL_SOCKET, SO_REUSEADDR, one);
    SET(reuseport, SOL_SOCKET, SO_REUSEPORT, one);
    SET(keepalive, SOL_SOCKET, SO_KEEPALIVE, one);
    SET(rcvtimeo, SOL_SOCKET, SO_RCVTIMEO, limit);
    SET(sndtimeo, SOL_SOCKET, SO_SNDTIMEO, limit);
    SET(nodelay, IPPROTO_TCP, TCP_NODELAY, one);
    SET(sndbuf, SOL_SOCKET, SO_SNDBUF, buffer);
    SET(rcvbuf, SOL_SOCKET, SO_RCVBUF, buffer);
    SET(keepidle, IPPROTO_TCP, TCP_KEEPIDLE, n);
    SET(keepintvl, IPPROTO_TCP, TCP_KEEPINTVL, n);
    SET(keepcnt, IPPROTO_TCP, TCP_KEEPCNT, n);
    SET(quickack, IPPROTO_TCP, TCP_QUICKACK, one);
    SET(user_timeout, IPPROTO_TCP, TCP_USER_TIMEOUT, buffer);
    SET(linger, SOL_SOCKET, SO_LINGER, linger);
    SET(ip_ttl, IPPROTO_IP, IP_TTL, n);
    int v6 = ASK(socket, AF_INET6, SOCK_STREAM, 0);
    ASK(setsockopt_ipv6_v6only, v6, IPPROTO_IPV6, IPV6_V6ONLY, PTR(&one), sizeof one);
    ASK(close, v6);
#undef SET
    socklen_t len;
    int val;
    struct timeval timeout;
    struct tcp_info info;
#define GET(name, level, what, out) do { \
    len = sizeof out; memset(&(out), 0, len); \
    ASK(getsockopt_##name, tcp, level, what, PTR(&out), PTR(&len)); \
    CHECK(len == sizeof out); bytes(&out, len); \
} while (0)
    GET(error, SOL_SOCKET, SO_ERROR, val);
    CHECK(val == 0);
    GET(type, SOL_SOCKET, SO_TYPE, val);
    CHECK(val == SOCK_STREAM);
    GET(nodelay, IPPROTO_TCP, TCP_NODELAY, val);
    CHECK(val == 1);
    GET(sndbuf, SOL_SOCKET, SO_SNDBUF, val);
    CHECK(val > 0);
    GET(rcvbuf, SOL_SOCKET, SO_RCVBUF, val);
    CHECK(val > 0);
    GET(rcvtimeo, SOL_SOCKET, SO_RCVTIMEO, timeout);
    CHECK(timeout.tv_sec == limit.tv_sec);
    GET(sndtimeo, SOL_SOCKET, SO_SNDTIMEO, timeout);
    CHECK(timeout.tv_sec == limit.tv_sec);
    GET(ip_ttl, IPPROTO_IP, IP_TTL, val);
    CHECK(val == n);
#undef GET
    len = sizeof info;
    ASK(getsockopt_tcp_info, tcp, IPPROTO_TCP, TCP_INFO, PTR(&info), PTR(&len));
    CHECK(len >= 1 && info.tcpi_state == TCP_CLOSE);
    bytes(&info.tcpi_state, 1);
}

static void sockets(int pass) {
    int pair[2], queued = 0;
    ASK(socketpair, AF_UNIX, SOCK_STREAM, 0, PTR(pair));
    bytes(pair, sizeof pair);
    char a[] = "abc", b[] = "defg", result[12] = {0};
    struct iovec pieces[2] = {{a, 3}, {b, 4}};
    struct msghdr message = {.msg_iov = pieces, .msg_iovlen = 2};
    CHECK(ASK(sendmsg, pair[0], PTR(&message), MSG_NOSIGNAL) == 7);
    ASK(ioctl_tiocoutq, pair[0], TIOCOUTQ, PTR(&queued));
    CHECK(queued > 0);
    bytes(&queued, sizeof queued);
    pieces[0] = (struct iovec){result, 2};
    pieces[1] = (struct iovec){result + 2, 10};
    CHECK(ASK(recvmsg, pair[1], PTR(&message), 0) == 7);
    CHECK(!memcmp(result, "abcdefg", 7) && message.msg_flags == 0);
    bytes(result, sizeof result);
    ASK(close, pair[0]);
    ASK(close, pair[1]);

    int listener = ASK(socket, AF_INET, SOCK_STREAM, 0);
    options(listener, pass);
    struct sockaddr_in local = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    ASK(bind, listener, PTR(&local), sizeof local);
    ASK(listen, listener, 2);
    socklen_t size = sizeof local;
    ASK(getsockname, listener, PTR(&local), PTR(&size));
    CHECK(size == sizeof local && local.sin_port && local.sin_addr.s_addr == htonl(INADDR_LOOPBACK));
    bytes(&local.sin_addr, sizeof local.sin_addr);
    for (int addr = 0; addr < 2; addr++) {
        struct sockaddr_in remote = {0}, client = {0};
        int sender = ASK(socket, AF_INET, SOCK_STREAM, 0);
        ASK(connect, sender, PTR(&local), sizeof local);
        size = sizeof remote;
        int receiver = addr ? ASK(accept4, listener, PTR(&remote), PTR(&size), SOCK_CLOEXEC)
                            : ASK(accept4_no_address, listener, 0, 0, SOCK_CLOEXEC);
        if (addr) {
            CHECK(size == sizeof remote && remote.sin_addr.s_addr == local.sin_addr.s_addr);
            CHECK(getsockname(sender, (struct sockaddr *)&client, &size) == 0);
            CHECK(remote.sin_port == client.sin_port);
        }
        size = sizeof remote;
        ASK(getpeername, sender, PTR(&remote), PTR(&size));
        CHECK(size == sizeof remote && remote.sin_port == local.sin_port);
        CHECK(remote.sin_addr.s_addr == local.sin_addr.s_addr);
        CHECK(ASK(sendto, sender, PTR("abcd"), 4, MSG_NOSIGNAL, 0, 0) == 4);
        ASK(shutdown, sender, SHUT_WR);
        memset(result, 0, sizeof result);
        long got = addr ? ASK(recvfrom, receiver, PTR(result), 4, MSG_WAITALL, PTR(&remote), PTR(&size))
                        : ASK(recvfrom_no_address, receiver, PTR(result), 4, MSG_WAITALL, 0, 0);
        CHECK(got == 4 && !memcmp(result, "abcd", 4));
        bytes(result, sizeof result);
        CHECK(ASK(read, receiver, PTR(result), sizeof result) == 0);
        ASK(close, receiver);
        ASK(close, sender);
    }
    ASK(close, listener);
}

static long ns(struct timespec t) {
    CHECK(t.tv_nsec >= 0 && t.tv_nsec < 1000000000);
    return t.tv_sec * 1000000000L + t.tv_nsec;
}

static void control(int pass) {
    struct timespec before, t, after, duration = {0, 100000};
    CHECK(clock_gettime(CLOCK_MONOTONIC, &before) == 0);
    ASK(clock_gettime, CLOCK_MONOTONIC, PTR(&t));
    CHECK(clock_gettime(CLOCK_MONOTONIC, &after) == 0);
    CHECK(ns(before) <= ns(t) && ns(t) <= ns(after));
    ASK(nanosleep, PTR(&duration), 0);
    ASK(clock_nanosleep, CLOCK_MONOTONIC, 0, PTR(&duration), 0);
    ASK(getpid, 0);
    unsigned char random[34];
    int count = 16 + 16 * pass;
    memset(random, 0x55, sizeof random);
    CHECK(ASK(getrandom, PTR(random + 1), count, 0) == count);
    CHECK(random[0] == 0x55 && random[count + 1] == 0x55);
    int changed = 0;
    for (int i = 1; i <= count; i++) changed |= random[i] ^ 0x55;
    CHECK(changed);
}

int main(int argc, char **argv) {
    CHECK(argc == 2 && (!strcmp(argv[1], "c") || !strcmp(argv[1], "rt")));
    runtime = !strcmp(argv[1], "rt");
    char work[] = "/tmp/rattle-services.XXXXXX";
    CHECK(mkdtemp(work) && !chdir(work));
    printf("pages=%ld\n", sysconf(_SC_PAGESIZE));
    for (int pass = 0; pass < 2; pass++) {
        files(pass);
        descriptors();
        sockets(pass);
        control(pass);
    }
    CHECK(!chdir("/") && !rmdir(work));
    for (int i = 0; i < COUNT; i++) {
        CHECK(rows[i].ok && (rows[i].errors || i == ID_getpid));
        printf("case %s ok=%u error=%u\n", rows[i].name, rows[i].ok, rows[i].errors);
    }
    printf("PASS services=%d requests=%u pages=%ld\n", COUNT, requests, sysconf(_SC_PAGESIZE));
    return 0;
}
