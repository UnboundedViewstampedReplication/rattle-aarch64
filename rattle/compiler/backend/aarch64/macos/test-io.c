// SPDX-License-Identifier: Apache-2.0
#include "io.h"
#include <stdio.h>

#define CALL(n, ...) rat_io_call((uint64_t[9]){ __VA_ARGS__, [8] = (n) })
#define PTR(p) ((uint64_t)(uintptr_t)(p))
#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "line %d failed: %s (errno %d)\n", __LINE__, #expr, errno); \
    exit(1); } } while (0)

static void test_pipe(void) {
    int p[2] = {-1, -1};
    CHECK(CALL(59, PTR(p), 0x4000) == -22);
    CHECK(p[0] == -1 && p[1] == -1);
    CHECK(CALL(59, 0, 0) == -14);
    CHECK(CALL(59, PTR(p), 0x80800) == 0);
    int r = p[0], w = p[1];
    CHECK(CALL(25, r, 1) == 1 && CALL(25, w, 1) == 1);
    CHECK(CALL(25, r, 3) == 0x800 && CALL(25, w, 3) == 0x801);
    int d = CALL(23, r);
    CHECK(d >= 0 && CALL(25, d, 1) == 0);
    CHECK(CALL(24, r, r, 0) == -22);
    CHECK(CALL(24, r, d, 1) == -22);
    CHECK(CALL(24, r, d, 0x80000) == d && CALL(25, d, 1) == 1);
    CHECK(CALL(24, r, d, 0) == d && CALL(25, d, 1) == 0);
    CHECK(CALL(25, d, 2, 1) == 0 && CALL(25, d, 1) == 1);
    CHECK(CALL(25, d, 4, 0) == 0 && CALL(25, r, 3) == 0);
    int yes = 1;
    CHECK(CALL(29, d, 0x5421, PTR(&yes)) == 0 && CALL(25, r, 3) == 0x800);
    CHECK(CALL(29, d, 0xf00d, 0) == -25);
    CHECK(CALL(29, d, 0x5413, PTR(&yes)) == -25);
    CHECK(CALL(25, d, 9999) == -22);
    CHECK(CALL(25, d, 4, 0200000) == -95);
    CHECK(close(d) == 0);
    d = CALL(25, r, 1030, 12);
    CHECK(d >= 12 && CALL(25, d, 1) == 1);
    CHECK(close(d) == 0);
    d = CALL(25, r, 0, 12);
    CHECK(d >= 12 && CALL(25, d, 1) == 0);
    CHECK(close(d) == 0);
    char buf[5] = {0};
    struct iovec dst[] = { {buf, 3}, {buf+3, 1} };
    struct iovec src[] = { {"ab", 2}, {"cd", 2} };
    CHECK(CALL(65, r, PTR(dst), 2) == -11);
    CHECK(CALL(65, r, 0, 0) == 0 && CALL(66, r, 0, 0) == -9);
    CHECK(CALL(65, r, 0, 1) == -14 && CALL(65, r, 0, 1025) == -22);
    struct timespec zero = {0};
    struct pollfd fds[] = {{r, 1, -1}, {w, 0x100, -1}, {-1, 1, -1}};
    CHECK(CALL(73, PTR(fds), 3, PTR(&zero)) == 1);
    CHECK(fds[0].revents == 0 && fds[1].revents == 0x100 && fds[2].revents == 0);
    CHECK(CALL(287, w, PTR(src), 2, -1, 0, 0) == 4);
    int size = 0;
    CHECK(CALL(29, r, 0x541b, PTR(&size)) == 0 && size == 4);
    CHECK(CALL(73, PTR(fds), 3, PTR(&zero)) == 2 && fds[0].revents == 1);
    CHECK(r < 64);
    uint64_t bits[] = {1ull << r, 0xfeedd00d};
    struct timespec t = {3, 0};
    CHECK(CALL(72, r+1, PTR(bits), 0, 0, PTR(&t), 0) == 1);
    CHECK(bits[0] == (1ull << r) && bits[1] == 0xfeedd00d && t.tv_sec < 3);
    CHECK(CALL(286, r, PTR(dst), 2, -1, 0, 0) == 4 && !strcmp(buf, "abcd"));
    CHECK(CALL(72, r+1, PTR(bits), 0, 0, PTR(&zero), 0) == 0);
    CHECK(bits[0] == 0 && bits[1] == 0xfeedd00d);
    CHECK(CALL(66, w, PTR(src), 2) == 4 && CALL(65, r, PTR(dst), 2) == 4);
    CHECK(CALL(69, r, PTR(dst), 2, 0) == -29);
    CHECK(close(w) == 0);
    CHECK(CALL(73, PTR(fds), 1, PTR(&zero)) == 1 && (fds[0].revents & 16));
    CHECK(CALL(65, r, PTR(dst), 2) == 0);
    CHECK(close(r) == 0);
    CHECK(CALL(73, PTR(fds), 1, PTR(&zero)) == 1 && fds[0].revents == 32);
    CHECK(CALL(23, r) == -9 && CALL(25, r, 3) == -9 && CALL(29, r, 0x541b, PTR(&size)) == -9);
}

static void test_file(void) {
    char name[] = "io-XXXXXX";
    int fd = mkstemp(name);
    CHECK(fd >= 0 && unlink(name) == 0);
    struct rat_io_lock lock = {.type = 1};
    CHECK(CALL(25, fd, 5, PTR(&lock)) == 0 && lock.type == 2);
    lock.type = 1;
    CHECK(CALL(25, fd, 6, PTR(&lock)) == 0);
    lock.type = 2;
    CHECK(CALL(25, fd, 7, PTR(&lock)) == 0);
    lock.type = 1;
    CHECK(CALL(25, fd, 36, PTR(&lock)) == 0 && lock.type == 2);
    lock.type = 1;
    CHECK(CALL(25, fd, 37, PTR(&lock)) == 0);
    lock.type = 2;
    CHECK(CALL(25, fd, 38, PTR(&lock)) == 0);
    lock.type = 3;
    CHECK(CALL(25, fd, 5, PTR(&lock)) == -22 && CALL(25, fd, 6, 0) == -14);
    char buf[5] = {0};
    struct iovec src[] = { {"12", 2}, {"34", 2} };
    struct iovec dst[] = { {buf, 1}, {buf+1, 3} };
    CHECK(CALL(70, fd, PTR(src), 2, 5) == 4);
    CHECK(CALL(69, fd, PTR(dst), 2, 5) == 4 && !strcmp(buf, "1234"));
    CHECK(CALL(287, fd, PTR(src), 2, 1, 0, 0) == 4);
    CHECK(CALL(286, fd, PTR(dst), 2, 3, 0, 0) == 4 && !strcmp(buf, "3412"));
    CHECK(lseek(fd, 0, SEEK_CUR) == 0);
    CHECK(CALL(69, fd, PTR(dst), 2, -1) == -22);
    CHECK(CALL(287, fd, PTR(src), 2, -2, 0, 0) == -22);
    CHECK(CALL(286, fd, PTR(dst), 2, 0, 0, 1) == -95);
    CHECK(CALL(25, fd, 4, 02000) == 0 && (CALL(25, fd, 3) & 02000));
    CHECK(close(fd) == 0);
}

int main(void) {
    test_pipe();
    test_file();
    struct timespec t = {0, 1000000}, bad = {0, 1000000000};
    CHECK(CALL(73, 0, 0, PTR(&t)) == 0 && t.tv_sec == 0 && t.tv_nsec == 0);
    CHECK(CALL(73, 0, 0, PTR(&bad)) == -22);
    CHECK(CALL(73, 0, 1, PTR(&t)) == -14);
    CHECK(CALL(73, 0, 0, PTR(&t), 1, 8) == -38);
    CHECK(CALL(72, -1) == -22 && CALL(72, 0, 0, 0, 0, PTR(&bad)) == -22);
    CHECK(CALL(32, 0) == -38);
    puts("Darwin descriptor, vector I/O and polling tests passed");
    return 0;
}
