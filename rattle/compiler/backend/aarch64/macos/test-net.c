// SPDX-License-Identifier: Apache-2.0
/* xcrun clang -O2 -Wall -Wextra -Werror test-net.c -o test-net && ./test-net
   --allow-skip accepts bind failures due to EPERM in a sandbox.
   Uses only local socket pairs, a temporary pathname and loopback addresses. */
#include <stdio.h>
#include <sys/mman.h>
#include <stdlib.h>
#include "linux-error.h"
#include "net.h"

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "test-net.c:%d: %s (errno %d)\n", __LINE__, #expr, errno); exit(1); \
} } while (0)
#define CALL(n, ...) rat_net_call((uint64_t[16]){__VA_ARGS__, [8] = (n)})
#define PTR(p) ((uint64_t)(uintptr_t)(p))

static unsigned skipped;

static int bound(int fd, void *address, unsigned size, const char *description) {
    int64_t result = CALL(200, fd, PTR(address), size);
    if (result == -1) {
        printf("SKIP %s (bind denied with EPERM)\n", description);
        skipped++;
        return 0;
    }
    CHECK(result == 0);
    return 1;
}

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

/* Exercise the address bridge even where local bind is prohibited. */
static void addresses(void) {
    const uint8_t ip4[16] = {2,0,0x12,0x34,127,0,0,1};
    const uint8_t ip6[28] = {10,0,0x12,0x34, [23] = 1, [24] = 5};
    const uint8_t local[] = {1,0,'/','t','m','p','/','s',0};
    const uint8_t *inputs[] = {ip4, ip6, local};
    const int native[] = {AF_INET, AF_INET6, AF_UNIX};
    const unsigned sizes[] = {sizeof ip4, sizeof ip6, sizeof local};
    struct sockaddr_storage storage;
    for (unsigned i = 0; i < 3; ++i) {
        unsigned n = sizes[i];
        CHECK(rat_net_address(&storage, inputs[i], n) == 0);
        CHECK(storage.ss_family == native[i] && storage.ss_len == n - (i == 2));
        CHECK(!memcmp((const uint8_t *)&storage + 2, inputs[i] + 2, n - 2));
        uint8_t out[128] = {0}, length[5] = {0, 128};
        rat_net_name(out, length + 1, &storage, storage.ss_len);
        CHECK(length[1] == n && !memcmp(out, inputs[i], n));
        CHECK(rat_net_address(&storage, inputs[i], n) == 0);
        length[1] = 1;
        out[1] = 0xff;
        rat_net_name(out, length + 1, &storage, storage.ss_len);
        CHECK(length[1] == n && out[0] == inputs[i][0] && out[1] == 0xff);
    }
    uint8_t long_path[110];
    memset(long_path, 's', sizeof long_path);
    long_path[0] = 1;
    long_path[1] = 0;
    CHECK(rat_net_address(&storage, long_path, sizeof long_path) == -36);
    CHECK(rat_net_address(&storage, ip4, 8) == -22);
    CHECK(rat_net_address(&storage, ip6, 8) == -22);
    puts("PASS IPv4, IPv6 and Unix sockaddr conversion, truncation and unaligned length");
}

static void tcp(void) {
    int server = open_socket(2, 1), client = open_socket(2, 1);
    check_option(server, 1, 2, 1);
    check_option(client, 6, 1, 1);
    check_option(client, 1, 9, 1);
    uint8_t address[16] = {2, 0, 0, 0, 127, 0, 0, 1}, name[128] = {0};
    uint32_t size = sizeof name;
    puts("PASS TCP options");
    if (!bound(server, address, 16, "TCP loopback")) {
        close(server);
        close(client);
        return;
    }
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

/* The client asks for rattle.test. IN A. The fixture checks the entire
   question and replies with a compressed owner name and a 127.0.0.1 A RR.
   Datagram pairs also exercise the packets where sandbox rules deny bind. */
static void dns(int client, int server, uint8_t *peer, unsigned size) {
    static const uint8_t question[] = {
        0x5a,0x71, 1,0, 0,1, 0,0, 0,0, 0,0,
        6,'r','a','t','t','l','e', 4,'t','e','s','t', 0, 0,1, 0,1
    };
    static const uint8_t rr[] = {
        0xc0,12, 0,1, 0,1, 0,0,0,30, 0,4, 127,0,0,1
    };
    uint8_t sender[128], packet[512];
    uint32_t length = sizeof sender;
    CHECK(CALL(206, client, PTR(question), sizeof question, 0, PTR(peer), size) == sizeof question);
    CHECK(CALL(207, server, PTR(packet), sizeof packet, 0, peer ? PTR(sender) : 0,
               peer ? PTR(&length) : 0) == sizeof question);
    CHECK(memcmp(packet, question, sizeof question) == 0);
    if (peer) CHECK(length == size && sender[0] == peer[0]);
    packet[2] = 0x85; /* response, authoritative, recursion requested */
    packet[7] = 1;
    memcpy(packet + sizeof question, rr, sizeof rr);
    unsigned total = sizeof question + sizeof rr;
    CHECK(CALL(206, server, PTR(packet), total, 0, peer ? PTR(sender) : 0,
               peer ? length : 0) == total);
    memset(packet, 0, sizeof packet);
    CHECK(CALL(207, client, PTR(packet), sizeof packet, 0, 0, 0) == total);
    CHECK(packet[2] == 0x85 && packet[7] == 1);
    packet[2] = 1;
    packet[7] = 0;
    CHECK(!memcmp(packet, question, sizeof question));
    CHECK(!memcmp(packet + sizeof question, rr, sizeof rr));
    puts(peer ? "PASS local UDP DNS query and answer" : "PASS Unix datagram DNS wire fixture");
}

/* An empty receive waits for a datagram and uses it up, whole. Otherwise the next receive would get it. */
static void empty_receives(int from, int to) {
    char buf[4];
    struct iovec none[] = {{buf, 0}, {buf, 0}};
    uint64_t header[7] = {0, 0, PTR(none), 2}, bare[7] = {0};
    int64_t timeout[2] = {0, 50000}, forever[2] = {0};
    CHECK(CALL(208, to, 1, 20, PTR(timeout), 16) == 0);
    CHECK(CALL(207, to, PTR(buf), 0, 0, 0, 0) == -11);
    CHECK(CALL(212, to, PTR(header), 0) == -11);
    CHECK(CALL(212, to, PTR(bare), 0) == -11);
    CHECK(CALL(207, to, 0, 0, 0x40, 0, 0) == -11);
    CHECK(CALL(208, to, 1, 20, PTR(forever), 16) == 0);
    for (int i = 0; i < 200; ++i) {
        CHECK(CALL(206, from, PTR("abc"), 3, 0x4000, 0, 0) == 3);
        CHECK(CALL(206, from, PTR("d"), 1, 0x4000, 0, 0) == 1);
        CHECK(CALL(206, from, 0, 0, 0x4000, 0, 0) == 0);
        CHECK(CALL(206, from, PTR("e"), 1, 0x4000, 0, 0) == 1);
        CHECK(CALL(207, to, PTR(buf), 0, 2, 0, 0) == 0);
        CHECK(CALL(207, to, 0, 0, 0, 0, 0) == 0);
        CHECK(CALL(212, to, PTR(header), 0) == 0 && header[6] == 32);
        CHECK(CALL(212, to, PTR(header), 0) == 0 && header[6] == 0);
        CHECK(CALL(207, to, PTR(buf), 4, 0, 0, 0) == 1 && *buf == 'e');
    }
    CHECK(CALL(207, to, PTR(buf), 4, 0x40, 0, 0) == -11);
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
    printf("PASS UDP IPv%d socket options and timeout\n", family == 2 ? 4 : 6);
    if (!bound(server, name, size, family == 2 ? "UDP IPv4 loopback DNS" : "UDP IPv6 loopback DNS")) {
        close(server);
        close(client);
        return;
    }
    CHECK(CALL(204, server, PTR(name), PTR(&size)) == 0);
    CHECK(name[0] == family && !name[1] && (name[2] || name[3]));
    CHECK(size == (family == 2 ? 16u : 28u));
    CHECK(family == 2 ? name[4] == 127 : name[23] == 1);
    dns(client, server, name, size);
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
    CHECK(CALL(203, client, PTR(name), size) == 0);
    empty_receives(client, server);
    close(server);
    close(client);
    printf("PASS UDP IPv%d loopback, timeouts, peek, bounded names, vectored I/O, truncation and empty receives\n",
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
    if (type == 2) {
        dns(pair[0], pair[1], NULL, 0);
        empty_receives(pair[1], pair[0]);
    }
    struct iovec vec[] = {{"xy", 2}, {"z!", 2}};
    uint64_t header[7] = {0, 0, PTR(vec), 2};
    CHECK(CALL(211, pair[1], PTR(header), 0x4000) == 4);
    vec[0] = (struct iovec){buf, 1};
    vec[1] = (struct iovec){buf + 1, 3};
    CHECK(CALL(212, pair[0], PTR(header), 0x100) == 4);
    CHECK(header[1] == 0 && !memcmp(buf, "xyz!", 4));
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
    if (!bound(server, address, 2 + length, "Unix pathname")) {
        CHECK(rmdir(dir) == 0);
        close(server);
        close(client);
        return;
    }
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
    puts("PASS Unix pathname bind, connect, accept and peer address");
}

/* sendmsg and recvmsg: what each refuses, and which bytes of the header `recvmsg` writes. */
static void message_header(void) {
    size_t page = (size_t)getpagesize();
    char *pages = mmap(0, 2 * page, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    CHECK(pages != MAP_FAILED);
    int pair[2];
    CHECK(CALL(199, 1, 2, 0, PTR(pair)) == 0);
    char buf[8] = {0};
    struct iovec iov = {buf, sizeof buf};
    /* The header's first 8 bytes, the name's address, are on a page that can't be written. */
    uint64_t *header = (uint64_t *)(pages + page - 8);
    uint64_t made[7] = {0, 7, PTR(&iov), 1, 0, 0, ~0ull};
    memcpy(header, made, sizeof made);
    CHECK(mprotect(pages, page, PROT_READ) == 0);
    CHECK(CALL(206, pair[1], PTR("message"), 7, 0, 0, 0) == 7);
    CHECK(CALL(212, pair[0], PTR(header), 0) == 7 && !memcmp(buf, "message", 7));
    CHECK(header[1] == 7 && header[2] == PTR(&iov) && header[3] == 1 && header[4] == 0 &&
          header[5] == 0 && (uint32_t)header[6] == 0 && header[6] >> 32 == 0xffffffffu);
    /* Failures leave the header as it was. */
    memcpy(header + 1, made + 1, sizeof made - 8);
    CHECK(CALL(212, pair[0], PTR(header), 0x40) == -11);
    CHECK(header[1] == 7 && header[6] == ~0ull);
    CHECK(CALL(211, -1, PTR(header), 0) == -9 && CALL(212, -1, PTR(header), 0) == -9);
    CHECK(CALL(211, pair[1], 0, 0) == -14 && CALL(212, pair[0], 0, 0) == -14);
    header[3] = 1025;
    CHECK(CALL(211, pair[1], PTR(header), 0) == -90 && CALL(212, pair[0], PTR(header), 0) == -90);
    header[3] = 1;
    header[5] = 16;
    CHECK(CALL(211, pair[1], PTR(header), 0) == -95 && CALL(212, pair[0], PTR(header), 0) == -95);
    header[5] = 0;
    header[2] = 0;
    CHECK(CALL(211, pair[1], PTR(header), 0) == -14 && CALL(212, pair[0], PTR(header), 0) == -14);
    close(pair[0]);
    close(pair[1]);
    CHECK(munmap(pages, 2 * page) == 0);
    puts("PASS sendmsg and recvmsg refusals, and the header bytes that recvmsg writes");
}

int main(int argc, char **argv) {
    int allow_skip = argc == 2 && !strcmp(argv[1], "--allow-skip");
    CHECK(argc == 1 || allow_skip);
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
    addresses();
    message_header();
    local_pair(1);
    local_pair(2);
    puts("PASS Unix stream and datagram pairs, vectored I/O and SIGPIPE suppression");
    local_path();
    tcp();
    udp(2);
    udp(10);
    return skipped && !allow_skip ? 1 : 0;
}
