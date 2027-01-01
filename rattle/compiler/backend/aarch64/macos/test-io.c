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

/* writev, readv, pwritev and preadv: what each accepts, what it refuses and what that leaves. */
static void test_lists(void) {
    char name[] = "/private/tmp/rat-lists.XXXXXX";
    int fd = mkstemp(name);
    CHECK(fd >= 0);
    int read_only = open(name, O_RDONLY), write_only = open(name, O_WRONLY), p[2];
    CHECK(unlink(name) == 0 && read_only >= 0 && write_only >= 0 && pipe(p) == 0);
    char a[] = "ab", b[] = "cde", into[8] = {0};
    struct iovec src[] = { {a, 2}, {b, 3} }, dst[] = { {into, 1}, {into + 1, 7} };
    struct iovec nowhere[] = { {(void *)1, 4} };
    /* Success: the whole list in its order, a short count at the end, nothing from an empty list. */
    CHECK(CALL(66, fd, PTR(src), 2) == 5 && lseek(fd, 0, SEEK_SET) == 0);
    CHECK(CALL(65, fd, PTR(dst), 2) == 5 && !memcmp(into, "abcde", 6));
    CHECK(CALL(65, fd, PTR(dst), 2) == 0);
    CHECK(CALL(70, fd, PTR(src), 2, 5) == 5 && lseek(fd, 0, SEEK_CUR) == 5);
    CHECK(CALL(69, fd, PTR(dst), 2, 8) == 2 && CALL(69, fd, PTR(dst), 2, 10) == 0);
    CHECK(CALL(65, fd, 0, 0) == 0 && CALL(66, fd, 0, 0) == 0);
    /* The descriptor: not open, or not open this way, also for an empty list. */
    CHECK(CALL(65, -1, PTR(dst), 2) == -9 && CALL(66, -1, PTR(src), 2) == -9);
    CHECK(CALL(69, -1, PTR(dst), 2, 0) == -9 && CALL(70, -1, PTR(src), 2, 0) == -9);
    CHECK(CALL(65, write_only, PTR(dst), 2) == -9 && CALL(66, read_only, PTR(src), 2) == -9);
    CHECK(CALL(65, write_only, 0, 0) == -9 && CALL(66, read_only, 0, 0) == -9);
    /* A pipe has no positions. */
    CHECK(CALL(69, p[0], PTR(dst), 2, 0) == -29 && CALL(70, p[1], PTR(src), 2, 0) == -29);
    /* The length: at most 1024 entries, and an offset that isn't negative. */
    CHECK(CALL(65, fd, PTR(dst), 1025) == -22 && CALL(66, fd, PTR(src), 1025) == -22);
    CHECK(CALL(69, fd, PTR(dst), 2, -1) == -22 && CALL(70, fd, PTR(src), 2, -1) == -22);
    /* Access: a missing list, and a buffer that can't be read or written. */
    CHECK(CALL(65, fd, 0, 1) == -14 && CALL(66, fd, 0, 1) == -14);
    CHECK(lseek(fd, 0, SEEK_SET) == 0);
    CHECK(CALL(65, fd, PTR(nowhere), 1) == -14 && CALL(66, fd, PTR(nowhere), 1) == -14);
    CHECK(CALL(69, fd, PTR(nowhere), 1, 0) == -14 && CALL(70, fd, PTR(nowhere), 1, 0) == -14);
    close(p[0]);
    close(p[1]);
    close(read_only);
    close(write_only);
    close(fd);
}

int main(void) {
    test_lists();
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
