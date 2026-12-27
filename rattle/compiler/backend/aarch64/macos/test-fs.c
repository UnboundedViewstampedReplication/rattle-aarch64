// SPDX-License-Identifier: Apache-2.0
// From this directory: xcrun clang -std=gnu11 -Wall -Wextra -Werror test-fs.c -o /tmp/test-fs
// Run that executable in a writable directory. No Rattle compiler is required.
#include "linux-error.h"
#include "fs.h"
#include "io.h"
#define IO(n, ...) rat_io_call((uint64_t[9]){ __VA_ARGS__, [8] = (n) })

#define SYS(n,a,b,c,d,e) rat_fs_call((uint64_t[9]){(uint64_t)(a), (uint64_t)(b), \
    (uint64_t)(c), (uint64_t)(d), (uint64_t)(e), [8] = (n)})
#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "%s:%d: %s failed (host errno %d)\n", __FILE__, __LINE__, #expr, errno); \
    exit(1); } } while (0)
#define CWD 0xffffff9cu
#define CHECK_LEN 0x4c

static uint64_t get64(unsigned char *p) {
    uint64_t n;
    memcpy(&n, p, 8);
    return n;
}
static uint32_t get32(unsigned char *p) {
    uint32_t n;
    memcpy(&n, p, 4);
    return n;
}

static void check_metadata(int dir, int fd) {
    struct stat s;
    CHECK(fstat(fd, &s) == 0);
    unsigned char storage[258], *p = storage + 1;
    memset(storage, CHECK_LEN, sizeof storage);
    CHECK(SYS(80, fd, p, 0, 0, 0) == 0);
    CHECK(p[-1] == CHECK_LEN && p[128] == CHECK_LEN);
    CHECK(get64(p + 8) == s.st_ino && get32(p + 16) == s.st_mode);
    CHECK(get32(p + 20) == s.st_nlink && get32(p + 24) == s.st_uid);
    CHECK(get32(p + 28) == s.st_gid && get64(p + 48) == 3);
    CHECK(get32(p + 56) == (uint32_t)s.st_blksize && get64(p + 64) == (uint64_t)s.st_blocks);
    CHECK(get64(p + 88) == (uint64_t)s.st_mtimespec.tv_sec);
    CHECK(get64(p + 96) == (uint64_t)s.st_mtimespec.tv_nsec);
    uint64_t dev = get64(p);
    CHECK(SYS(79, dir, "a", p, 0, 0) == 0);
    CHECK(get64(p + 8) == s.st_ino && get64(p + 48) == 3);
    CHECK(SYS(291, fd, "", 0x1000, 0xfff, p) == 0);
    CHECK(p[-1] == CHECK_LEN && p[256] == CHECK_LEN);
    CHECK(get32(p) == 0xfff && get32(p + 28) == s.st_mode);
    CHECK(get64(p + 32) == s.st_ino && get64(p + 40) == 3);
    CHECK(get64(p + 80) == (uint64_t)s.st_birthtimespec.tv_sec);
    CHECK(get64(p + 112) == (uint64_t)s.st_mtimespec.tv_sec);
    CHECK(get32(p + 120) == (uint32_t)s.st_mtimespec.tv_nsec);
    CHECK((get32(p + 136) << 8 | (get32(p + 140) & 255ull)
           | ((uint64_t)(get32(p + 140) >> 8) << 20)) == dev);
    CHECK(SYS(291, dir, "a", 0, 0xfff, p) == 0);
    CHECK(get64(p + 32) == s.st_ino && get64(p + 40) == 3);
    CHECK(SYS(79, dir, "missing", p, 0, 0) == -2);
    CHECK(SYS(80, -2, p, 0, 0, 0) == -9);
    CHECK(SYS(80, fd, NULL, 0, 0, 0) == -14);
}

static void check_listing(int dir) {
    unsigned char storage[34], *p = storage + 1;
    memset(storage, CHECK_LEN, sizeof storage);
    CHECK(SYS(61, dir, p, 1, 0, 0) == -22);
    unsigned seen = 0;
    for (unsigned count = 0; ; ++count) {
        CHECK(count < 10);
        int64_t n = SYS(61, dir, p, 32, 0, 0);
        if (!n) break;
        CHECK(n == 24 || n == 32);
        CHECK(p[-1] == CHECK_LEN && p[32] == CHECK_LEN);
        CHECK(get64(p + 8) == count + 1);
        CHECK((int64_t)(get32(p + 16) & 65535) == n);
        CHECK(memchr(p + 19, 0, (size_t)n - 19));
        const char *name = (const char *)p + 19;
        if (!strcmp(name, ".") || !strcmp(name, "..")) continue;
        unsigned bit = !strcmp(name, "a") ? 1 : !strcmp(name, "symlink") ? 2 :
                       !strcmp(name, "hardlink") ? 4 : 0;
        CHECK(bit && !(seen & bit));
        seen |= bit;
        CHECK(p[18] == (bit == 2 ? DT_LNK : DT_REG) || !p[18]);
    }
    CHECK(seen == 7);
    CHECK(SYS(61, dir, p, 32, 0, 0) == 0);
    CHECK(SYS(62, dir, 0, 1, 0, 0) >= 3);
    CHECK(SYS(62, dir, 0, 0, 0, 0) == 0);
    CHECK(SYS(61, dir, p, 32, 0, 0) >= 24);
}

/* Buffered readdir state belongs to the open file description, not to the
   descriptor number. Exercise replacement while a record is pending. */
static void check_aliases(int dir) {
    unsigned char buf[32];
    int a = (int)SYS(56, dir, ".", 0040000, 0, 0);
    CHECK(a >= 0);
    int b = (int)IO(23, a);
    CHECK(b >= 0 && b != a);
    CHECK(SYS(61, a, buf, 32, 0, 0) >= 24 && get64(buf + 8) == 1);
    CHECK(SYS(62, b, 0, 1, 0, 0) == 1);
    CHECK(SYS(61, b, buf, 32, 0, 0) >= 24 && get64(buf + 8) == 2);
    int c = (int)IO(25, b, 1030, 0);
    CHECK(c >= 0 && IO(25, c, 1) == 1);
    CHECK(SYS(57, a, 0, 0, 0, 0) == 0);
    CHECK(SYS(61, c, buf, 32, 0, 0) >= 24 && get64(buf + 8) == 3);
    int file = (int)SYS(56, dir, "a", 0, 0, 0);
    CHECK(file >= 0);
    CHECK(IO(24, -1, b, 0) == -9);
    CHECK(SYS(62, b, 0, 1, 0, 0) == 3);
    CHECK(IO(24, file, b, 0) == b);
    CHECK(SYS(61, b, buf, 32, 0, 0) == -20);
    CHECK(SYS(62, b, 2, 0, 0, 0) == 2);
    CHECK(SYS(62, c, 0, 1, 0, 0) == 3);
    CHECK(IO(24, c, b, 0x80000) == b && IO(25, b, 1) == 1);
    CHECK(SYS(62, b, 0, 0, 0, 0) == 0);
    CHECK(SYS(61, c, buf, 32, 0, 0) >= 24 && get64(buf + 8) == 1);
    CHECK(SYS(57, b, 0, 0, 0, 0) == 0);
    CHECK(IO(24, file, c, 0) == c);
    CHECK(SYS(62, c, 0, 1, 0, 0) == 2);
    CHECK(SYS(57, c, 0, 0, 0, 0) == 0);
    CHECK(SYS(57, file, 0, 0, 0, 0) == 0);
}

int main(void) {
    char temp[] = "./rattle-fs.XXXXXX";
    CHECK(mkdtemp(temp));
    int cwd = open(".", O_RDONLY | O_DIRECTORY);
    CHECK(cwd >= 0);
    CHECK(SYS(49, temp, 0, 0, 0, 0) == 0);
    char path[4096];
    int64_t length = SYS(17, path, sizeof path, 0, 0, 0);
    CHECK(length > 0 && length == (int64_t)strlen(path) + 1);
    CHECK(SYS(17, path, 1, 0, 0, 0) == -34);
    int64_t mask = SYS(166, 0077, 0, 0, 0, 0);
    CHECK(SYS(34, CWD, "dir", 0777, 0, 0) == 0);
    CHECK(SYS(34, CWD, "dir", 0777, 0, 0) == -17);
    CHECK(SYS(166, mask, 0, 0, 0, 0) == 0077);
    int dir = (int)SYS(56, CWD, "dir", 0040000 | 0x80100, 0, 0);
    CHECK(dir >= 0);
    CHECK(SYS(56, dir, "missing", 0x80100, 0, 0) == -2);
    int fd = (int)SYS(56, dir, "a", 0x80341, 0600, 0);
    CHECK(fd >= 0 && (fcntl(fd, F_GETFD) & FD_CLOEXEC));
    CHECK(write(fd, "xyz", 3) == 3);
    CHECK(SYS(57, fd, 0, 0, 0, 0) == 0);
    CHECK(SYS(57, fd, 0, 0, 0, 0) == -9);
    CHECK(SYS(56, dir, "a", 0040000, 0, 0) == -20);
    CHECK(SYS(56, dir, "a", 0x803c1, 0600, 0) == -17);
    fd = (int)SYS(56, dir, "a", 2, 0, 0);
    CHECK(fd >= 0);
    CHECK(SYS(32, fd, 2 | 4, 0, 0, 0) == 0);
    CHECK(SYS(32, fd, 8, 0, 0, 0) == 0);
    CHECK(SYS(48, dir, "a", R_OK, 0, 0) == 0);
    CHECK(SYS(439, dir, "a", W_OK, 0, 0) == 0);
    CHECK(SYS(52, fd, 0640, 0, 0, 0) == 0);
    CHECK(SYS(53, dir, "a", 0600, 0, 0) == 0);
    CHECK(SYS(46, fd, 6, 0, 0, 0) == 0);
    CHECK(SYS(62, fd, -1, 2, 0, 0) == 5);
    CHECK(SYS(68, fd, "A", 1, 1, 0) == 1);
    char buf[6] = {0};
    CHECK(SYS(67, fd, buf, 6, 0, 0) == 6 && !memcmp(buf, "xAz\0\0\0", 6));
    CHECK(SYS(62, fd, 0, 1, 0, 0) == 5);
    CHECK(SYS(45, "dir/a", 3, 0, 0, 0) == 0);
    CHECK(SYS(82, fd, 0, 0, 0, 0) == 0);
    CHECK(SYS(83, fd, 0, 0, 0, 0) == 0);
    CHECK(SYS(285, fd, 0, 0, 0, 0) == -38);
    uint64_t times[4] = {0, 0x3ffffffe, 1600000000, 100000000};
    CHECK(SYS(88, fd, "", times, 0x1000, 0) == 0);
    check_metadata(dir, fd);
    CHECK(SYS(57, fd, 0, 0, 0, 0) == 0);
    CHECK(SYS(36, "a", dir, "symlink", 0, 0) == 0);
    CHECK(SYS(78, dir, "symlink", buf, sizeof buf, 0) == 1 && buf[0] == 'a');
    CHECK(SYS(56, dir, "symlink", 0100000, 0, 0) == -40);
    unsigned char status[128];
    CHECK(SYS(79, dir, "symlink", status, 0x100, 0) == 0);
    CHECK(S_ISLNK(get32(status + 16)));
    CHECK(SYS(37, dir, "a", dir, "hardlink", 0) == 0);
    CHECK(SYS(35, CWD, "dir", 0x200, 0, 0) == -39);
    check_aliases(dir);
    check_listing(dir);
    CHECK(SYS(35, dir, "hardlink", 0, 0, 0) == 0);
    CHECK(SYS(35, dir, "symlink", 0, 0, 0) == 0);
    CHECK(SYS(276, dir, "a", dir, "b", 1) == 0);
    CHECK(SYS(38, dir, "b", dir, "a", 0) == 0);
    CHECK(SYS(35, dir, "a", 0, 0, 0) == 0);
    CHECK(SYS(57, dir, 0, 0, 0, 0) == 0);
    CHECK(SYS(35, CWD, "dir", 0x200, 0, 0) == 0);
    CHECK(SYS(50, cwd, 0, 0, 0, 0) == 0);
    CHECK(SYS(57, cwd, 0, 0, 0, 0) == 0);
    CHECK(rmdir(temp) == 0);
    puts("PASS filesystem, Linux AArch64 status buffers, directory reads, dup/dup3/fcntl aliases and errno");
}
