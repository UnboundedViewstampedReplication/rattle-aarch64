// SPDX-License-Identifier: Apache-2.0
/* xcrun clang -O2 -Wall -Wextra -Werror test-net.c -o test-net && ./test-net
   Uses only local socket pairs, a temporary pathname and loopback addresses. */
#include <stdio.h>
#include <stdlib.h>
#include "linux-error.h"
#include "net.h"

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "test-net.c:%d: %s (errno %d)\n", __LINE__, #expr, errno); exit(1); \
} } while (0)
#define CALL(n, ...) rat_net_call((uint64_t[16]){__VA_ARGS__, [8] = (n)})
#define PTR(p) ((uint64_t)(uintptr_t)(p))

static int open_socket(int family, int type) {
    int fd = (int)CALL(198, family, type | 0x80000, 0);
    CHECK(fd >= 0);
    CHECK((fcntl(fd, F_GETFD) & FD_CLOEXEC) != 0);
    return fd;
}

static void check_option(int fd, int level, int name, int value) {
    CHECK(CALL(208, fd, level, name, PTR(&value), 4) == 0);
    int got = -1;
    uint32_t size = 4;
    CHECK(CALL(209, fd, level, name, PTR(&got), PTR(&size)) == 0);
    CHECK(size == 4 && got == value);
}

static void tcp(void) {
    int server = open_socket(2, 1), client = open_socket(2, 1);
    check_option(server, 1, 2, 1);
    check_option(client, 6, 1, 1);
    check_option(client, 1, 9, 1);
    uint8_t address[16] = {2, 0, 0, 0, 127, 0, 0, 1}, name[128] = {0};
    uint32_t size = sizeof name;
    CHECK(CALL(200, server, PTR(address), 16) == 0);
    CHECK(CALL(201, server, 4) == 0);
    CHECK(CALL(204, server, PTR(name), PTR(&size)) == 0);
    CHECK(size == 16 && (name[2] || name[3]));
    CHECK(name[0] == 2 && !name[1] && !memcmp(name + 4, address + 4, 4));
    CHECK(CALL(200, client, PTR(name), 16) == -98);
    CHECK(CALL(203, client, PTR(name), 16) == 0);
    CHECK(CALL(205, client, PTR(address), PTR(&size)) == 0);
    CHECK(!memcmp(address, name, 16));
    CHECK(CALL(242, server, 0, 0, 8) == -22);
    int peer = (int)CALL(242, server, PTR(address), PTR(&size), 0x80800);
    CHECK(peer >= 0 && size == 16 && address[0] == 2);
    CHECK(fcntl(peer, F_GETFD) & FD_CLOEXEC);
    CHECK(fcntl(peer, F_GETFL) & O_NONBLOCK);
    char message[4] = {0};
    CHECK(CALL(207, peer, PTR(message), 4, 0, 0, 0) == -11);
    CHECK(CALL(206, peer, PTR("ping"), 4, 0x4000, 0, 0) == 4);
    CHECK(CALL(207, client, PTR(message), 4, 0x100, 0, 0) == 4);
    CHECK(!memcmp(message, "ping", 4));
    CHECK(CALL(210, peer, 1) == 0);
    CHECK(CALL(207, client, PTR(message), 4, 0, 0, 0) == 0);
    close(peer);
    close(client);
    close(server);
    puts("PASS TCP loopback, accept4 flags, nonblocking read, options, EOF");
}

static void udp(int family) {
    int server = open_socket(family, 2), client = open_socket(family, 2);
    uint8_t name[28] = {0}, from[28] = {0};
    uint32_t size = family == 2 ? 16 : 28;
    name[0] = family;
    if (family == 2) {
        name[4] = 127;
        name[7] = 1;
        check_option(server, 0, 2, 42);
        check_option(server, 0, 33, 5);
        check_option(server, 0, 34, 1);
        check_option(server, 1, 6, 1);
    } else {
        name[23] = 1;
        check_option(server, 41, 26, 1);
        check_option(server, 41, 19, 1);
    }
    int64_t timeout[2] = {1, 250000}, got[2] = {0};
    uint32_t length = 16;
    CHECK(CALL(208, server, 1, 20, PTR(timeout), 16) == 0);
    CHECK(CALL(209, server, 1, 20, PTR(got), PTR(&length)) == 0);
    CHECK(length == 16 && got[0] == 1 && got[1] == 250000);
    CHECK(CALL(200, server, PTR(name), size) == 0);
    CHECK(CALL(204, server, PTR(name), PTR(&size)) == 0);
    CHECK(name[0] == family && !name[1] && (name[2] || name[3]));
    CHECK(CALL(206, client, PTR("abc"), 3, 0x4000, PTR(name), size) == 3);
    char data[4] = {0};
    length = 1;
    from[1] = 0xff;
    CHECK(CALL(207, server, PTR(data), 4, 2, PTR(from), PTR(&length)) == 3);
    CHECK(length == size && from[0] == family && from[1] == 0xff);
    CHECK(CALL(207, server, PTR(data), 4, 0, PTR(from), PTR(&length)) == 3);
    CHECK(!memcmp(data, "abc", 3) && length == size && !from[1]);
    struct iovec vec[] = {{"de", 2}, {"fg", 2}};
    uint64_t header[7] = {PTR(name), size, PTR(vec), 2};
    CHECK(CALL(211, client, PTR(header), 0x4000) == 4);
    vec[0] = (struct iovec){data, 1};
    vec[1] = (struct iovec){data + 1, 2};
    header[0] = PTR(from);
    CHECK(CALL(212, server, PTR(header), 0) == 3);
    CHECK(!memcmp(data, "def", 3) && header[1] == size && from[0] == family && (header[6] & 32));
    close(server);
    close(client);
    printf("PASS UDP IPv%d loopback, timeouts, peek, bounded names, vectored I/O and truncation\n",
           family == 2 ? 4 : 6);
}

static void local_pair(int type) {
    int pair[2];
    CHECK(CALL(199, 1, type | 0x80000, 0, PTR(pair)) == 0);
    CHECK(fcntl(pair[0], F_GETFD) & FD_CLOEXEC);
    CHECK(fcntl(pair[1], F_GETFD) & FD_CLOEXEC);
    char buf[5];
    CHECK(CALL(207, pair[0], PTR(buf), 5, 0x40, 0, 0) == -11);
    CHECK(CALL(206, pair[1], PTR("local"), 5, 0x4000, 0, 0) == 5);
    CHECK(CALL(207, pair[0], PTR(buf), 5, 0, 0, 0) == 5 && !memcmp(buf, "local", 5));
    close(pair[1]);
    if (type == 1) CHECK(CALL(206, pair[0], PTR("x"), 1, 0x4000, 0, 0) == -32);
    close(pair[0]);
}

static void local_path(void) {
    int server = open_socket(1, 1), client = open_socket(1, 1);
    char dir[] = "/private/tmp/rat-net.XXXXXX", address[110] = {1}, peer[110];
    CHECK(mkdtemp(dir) != NULL);
    int length = snprintf(address + 2, sizeof address - 2, "%s/s", dir);
    CHECK(length > 0 && length < 104);
    CHECK(CALL(200, server, PTR(address), 2 + length) == 0);
    CHECK(CALL(201, server, 1) == 0);
    CHECK(CALL(203, client, PTR(address), 2 + length) == 0);
    int fd = (int)CALL(202, server, 0, 0);
    CHECK(fd >= 0);
    CHECK(unlink(address + 2) == 0);
    CHECK(rmdir(dir) == 0);
    uint32_t size = sizeof peer;
    CHECK(CALL(205, client, PTR(peer), PTR(&size)) == 0);
    CHECK(size == (unsigned)length + 3 && !memcmp(peer, address, size));
    close(fd);
    close(server);
    close(client);
    puts("PASS Unix stream and datagram pairs, pathname and SIGPIPE suppression");
}

int main(void) {
    alarm(12);
    CHECK(CALL(198, 1234, 1, 0) == -97);
    CHECK(CALL(200, -1, 0, 16) == -14);
    CHECK(CALL(201, -1, 4) == -9);
    CHECK(CALL(208, -1, 1, 999, 0, 0) == -92);
    uint8_t abstract[] = {1, 0, 0, 'a'};
    CHECK(CALL(203, -1, PTR(abstract), 4) == -95);
    CHECK(CALL(200, -1, PTR(abstract), 1) == -22);
    CHECK(CALL(206, -1, 0, 0, 0x10000) == -95);
    CHECK(CALL(211, -1, 0) == -14);
    puts("PASS invalid family, missing pointer, bad fd, unsupported options, flags and addresses");
    local_pair(1);
    local_pair(2);
    local_path();
    tcp();
    udp(2);
    udp(10);
    return 0;
}
