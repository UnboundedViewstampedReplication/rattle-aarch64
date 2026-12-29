// SPDX-License-Identifier: Apache-2.0
// Included by shim.c after fail(). The gate sees Linux AArch64 registers.
#ifndef RATTLE_MACOS_FS_H
#define RATTLE_MACOS_FS_H
#include "epoll.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

static int64_t rat_fs_result(int64_t r) { return r < 0 ? fail() : r; }

/* Linux takes at most this much at once. Darwin refuses a count above INT_MAX. */
static size_t rat_count(uint64_t n) { return (int64_t)n > 0x7ffff000 ? 0x7ffff000 : n; }

/* Linux AT_FDCWD fits in the low word. Do not let a guest's invalid -2
   stand for the Mac's working directory. */
static int rat_dirfd(uint64_t arg) {
    int fd = (int)arg;
    return fd == -100 ? AT_FDCWD : fd < 0 ? -1 : fd;
}

static int64_t rat_openat(int dir, const char *path, uint32_t f, mode_t mode) {
    // The guest runtime already rotated bits 14..17 into AArch64 order.
    static const struct { uint32_t guest; int host; } map[] = {
        {00000100, O_CREAT}, {00000200, O_EXCL}, {00000400, O_NOCTTY},
        {00001000, O_TRUNC}, {00002000, O_APPEND}, {00004000, O_NONBLOCK},
        {00010000, O_SYNC}, {00040000, O_DIRECTORY}, {00100000, O_NOFOLLOW},
        {00400000, 0}, /* O_LARGEFILE */
        {02000000, O_CLOEXEC}, {04000000, O_SYNC},
    };
    int flags = f & 3;
    if (flags == 3) return -22;
    f &= ~3u;
    for (size_t i = 0; i < sizeof map / sizeof *map; ++i) {
        if (f & map[i].guest) flags |= map[i].host;
        f &= ~map[i].guest;
    }
    if (f) return -95;
    if ((flags & O_DIRECTORY) && (flags & O_CREAT)) return -22;
    return rat_fs_result(openat(dir, path, flags, mode & 07777));
}

/* The runtime in ../runtime/src/stat.rt converts this 128-byte Linux
   result to the language's x86-64 layout. statx passes straight through. */
static void rat_put32(unsigned char *p, uint32_t n) { memcpy(p, &n, sizeof n); }
static void rat_put64(unsigned char *p, uint64_t n) { memcpy(p, &n, sizeof n); }
static void rat_puttime(unsigned char *p, struct timespec t) {
    rat_put64(p, t.tv_sec);
    rat_put64(p + 8, t.tv_nsec);
}

static uint64_t rat_device(dev_t d) {
    uint64_t maj = (uint32_t)major(d), min = (uint32_t)minor(d);
    return ((maj & 4095) << 8) | (min & 255) | ((min >> 8) << 20) | ((maj >> 12) << 44);
}

static int64_t rat_stat(int dir, const char *path, unsigned char *p, unsigned flags, int extended) {
    struct stat s;
    if (!p || !path) return -14;
    if (flags & ~(0x100u | 0x800u | 0x1000u)) return -22;
    if ((flags & 0x1000) && !*path) {
        if ((dir == AT_FDCWD ? stat(".", &s) : fstat(dir, &s)) < 0) return fail();
    } else if (fstatat(dir, path, &s, flags & 0x100 ? AT_SYMLINK_NOFOLLOW : 0) < 0) {
        return fail();
    }
    if (extended) {
        memset(p, 0, 256);
        rat_put32(p, 0xfff); /* STATX_BASIC_STATS | STATX_BTIME */
        rat_put32(p + 4, s.st_blksize);
        rat_put32(p + 16, s.st_nlink);
        rat_put32(p + 20, s.st_uid);
        rat_put32(p + 24, s.st_gid);
        rat_put32(p + 28, s.st_mode);
        rat_put64(p + 32, s.st_ino);
        rat_put64(p + 40, s.st_size);
        rat_put64(p + 48, s.st_blocks);
        rat_puttime(p + 64, s.st_atimespec);
        rat_puttime(p + 80, s.st_birthtimespec);
        rat_puttime(p + 96, s.st_ctimespec);
        rat_puttime(p + 112, s.st_mtimespec);
        rat_put32(p + 128, major(s.st_rdev));
        rat_put32(p + 132, minor(s.st_rdev));
        rat_put32(p + 136, major(s.st_dev));
        rat_put32(p + 140, minor(s.st_dev));
    } else {
        memset(p, 0, 128);
        rat_put64(p, rat_device(s.st_dev));
        rat_put64(p + 8, s.st_ino);
        rat_put32(p + 16, s.st_mode);
        rat_put32(p + 20, s.st_nlink);
        rat_put32(p + 24, s.st_uid);
        rat_put32(p + 28, s.st_gid);
        rat_put64(p + 32, rat_device(s.st_rdev));
        rat_put64(p + 48, s.st_size);
        rat_put32(p + 56, s.st_blksize);
        rat_put64(p + 64, s.st_blocks);
        rat_puttime(p + 72, s.st_atimespec);
        rat_puttime(p + 88, s.st_mtimespec);
        rat_puttime(p + 104, s.st_ctimespec);
    }
    return 0;
}

/* readdir buffers a block. All duplicates share this buffer and offset.
   Keep the DIR on a private CLOEXEC descriptor so closing or replacing
   the first guest descriptor cannot invalidate its surviving aliases.
   Hold rat_list_lock across close, duplication and changes to this list. */
struct rat_listing {
    DIR *stream;
    const struct dirent *pending;
    uint64_t position;
    size_t refs;
};
struct rat_alias {
    struct rat_alias *next;
    int fd;
    struct rat_listing *listing;
};
static struct rat_alias *rat_aliases;
static pthread_mutex_t rat_list_lock = PTHREAD_MUTEX_INITIALIZER;

static struct rat_listing *rat_lookup(int fd) {
    for (struct rat_alias *p = rat_aliases; p; p = p->next)
        if (p->fd == fd) return p->listing;
    return NULL;
}

static int rat_private_fd(int fd) {
    for (struct rat_alias *p = rat_aliases; p; p = p->next)
        if (p->listing->stream && dirfd(p->listing->stream) == fd) return 1;
    return 0;
}

static void rat_forget(int fd) {
    rat_epoll_forget(fd);
    struct rat_alias **slot = &rat_aliases;
    while (*slot && (*slot)->fd != fd) slot = &(*slot)->next;
    struct rat_alias *p = *slot;
    if (!p) return;
    *slot = p->next;
    if (--p->listing->refs == 0) {
        if (p->listing->stream) closedir(p->listing->stream);
        free(p->listing);
    }
    free(p);
}

static struct rat_listing *rat_track_dir(int fd) {
    struct rat_listing *item = calloc(1, sizeof *item);
    if (!item) return NULL;
    struct rat_alias *p = malloc(sizeof *p);
    if (!p) { free(item); return NULL; }
    *p = (struct rat_alias){rat_aliases, fd, item};
    rat_aliases = p;
    item->refs = 1;
    return item;
}

static int64_t rat_entries(struct rat_listing *item, int fd, unsigned char *p, uint32_t size) {
    if (!p) return -14;
    if (!item) {
        struct stat st;
        if (fstat(fd, &st) < 0) return fail();
        if (!S_ISDIR(st.st_mode)) return -20;
        item = rat_track_dir(fd);
        if (!item) return -12;
    }
    if (!item->stream) {
        int copy = fcntl(fd, F_DUPFD_CLOEXEC, 0);
        if (copy < 0) return fail();
        item->stream = fdopendir(copy);
        if (!item->stream) {
            int64_t err = fail();
            close(copy);
            return err;
        }
    }
    uint32_t used = 0;
    for (;;) {
        errno = 0;
        if (!item->pending) item->pending = readdir(item->stream);
        const struct dirent *de = item->pending;
        if (!de) return !used && errno ? fail() : (int64_t)used;
        size_t len = strlen(de->d_name) + 1;
        uint16_t rec = (uint16_t)((19 + len + 7) & ~(size_t)7);
        if (rec > size - used) return used ? (int64_t)used : -22;
        memset(p, 0, rec);
        rat_put64(p, de->d_ino);
        rat_put64(p + 8, ++item->position);
        memcpy(p + 16, &rec, 2);
        p[18] = de->d_type;
        memcpy(p + 19, de->d_name, len);
        item->pending = NULL;
        used += rec;
        if (used == size) return used;
        p += rec;
    }
}

static int64_t rat_dir_call(uint64_t *x) {
    int fd = (int)x[0];
    int64_t r;
    pthread_mutex_lock(&rat_list_lock);
    struct rat_listing *item = rat_lookup(fd);
    if (rat_private_fd(fd)) {
        r = -9;
    } else if (x[8] == 61) {
        r = rat_entries(item, fd, (unsigned char *)x[1], (uint32_t)x[2]);
    } else if (x[8] == 57) {
        rat_forget(fd);
        r = rat_fs_result(close(fd));
    } else if (item && item->stream) {
        if (x[1] == 0 && (int)x[2] == SEEK_SET) {
            rewinddir(item->stream);
            item->pending = NULL;
            item->position = 0;
            r = 0;
        } else if (x[1] == 0 && (int)x[2] == SEEK_CUR) r = (int64_t)item->position;
        else r = -22;
    } else {
        int whence = (int)x[2];
        if (whence == 3) whence = SEEK_DATA;
        else if (whence == 4) whence = SEEK_HOLE;
        r = rat_fs_result(lseek(fd, (off_t)x[1], whence));
    }
    pthread_mutex_unlock(&rat_list_lock);
    return r;
}

static int64_t rat_times(uint64_t *x) {
    int fd = (int)x[0];
    const char *path = (const char *)x[1];
    struct timespec times[2];
    unsigned f = (unsigned)x[3];
    if (f & ~0x1100u) return -22;
    if (x[2]) {
        _Static_assert(sizeof(times) == 32, "AArch64 timespec pair");
        memcpy(times, (const void *)x[2], sizeof times);
        for (int i = 0; i < 2; ++i) {
            long ns = times[i].tv_nsec;
            if (ns == 0x3fffffff) times[i].tv_nsec = UTIME_NOW;
            else if (ns == 0x3ffffffe) times[i].tv_nsec = UTIME_OMIT;
            else if (ns < 0 || ns >= 1000000000) return -22;
        }
    }
    const struct timespec *t = x[2] ? times : NULL;
    if ((!path && !f) || ((f & 0x1000) && path && !*path && fd != -100))
        return rat_fs_result(futimens(fd, t));
    if (!path) return -14;
    if ((f & 0x1000) && !*path) path = ".";
    return rat_fs_result(utimensat(rat_dirfd(x[0]), path, t, f & 0x100 ? AT_SYMLINK_NOFOLLOW : 0));
}

static inline int64_t rat_fs_call(uint64_t *x) {
    int fd = (int)x[0], dir = rat_dirfd(x[0]);
    const char *path = (const char *)x[1];
    unsigned f;
    switch (x[8]) {
    case 17: { /* getcwd counts the terminating NUL. */
        if (!x[1]) return -34;
        if (!x[0]) return -14;
        char *cwd = getcwd((char *)x[0], x[1]);
        if (!cwd) return fail();
        return (int64_t)strlen(cwd) + 1;
    }
    case 32: return rat_fs_result(flock(fd, (int)x[1]));
    case 34: return rat_fs_result(mkdirat(dir, path, (mode_t)(x[2] & 07777)));
    case 35:
        if ((unsigned)x[2] & ~0x200u) return -22;
        return rat_fs_result(unlinkat(dir, path, (x[2] & 0x200) ? AT_REMOVEDIR : 0));
    case 36: return rat_fs_result(symlinkat((const char *)x[0], rat_dirfd(x[1]), (const char *)x[2]));
    case 37:
        if ((unsigned)x[4] & ~0x400u) return -22;
        return rat_fs_result(linkat(dir, path, rat_dirfd(x[2]), (const char *)x[3],
                                    x[4] & 0x400 ? AT_SYMLINK_FOLLOW : 0));
    case 38: case 276: { /* renameat, renameat2 */
        f = x[8] == 38 ? 0 : (unsigned)x[4];
        int dest = rat_dirfd(x[2]);
        const char *to = (const char *)x[3];
        if (!f) return rat_fs_result(renameat(dir, path, dest, to));
        if (f != 1 && f != 2) return -22;
        return rat_fs_result(renameatx_np(dir, path, dest, to, f == 1 ? RENAME_EXCL : RENAME_SWAP));
    }
    case 45: return rat_fs_result(truncate((const char *)x[0], (off_t)x[1]));
    case 46: return rat_fs_result(ftruncate(fd, (off_t)x[1]));
    case 48: case 439: { /* faccessat, faccessat2 */
        f = x[8] == 48 ? 0 : (unsigned)x[3];
        if (f & ~0x300u) return -22;
        int flags = (f & 0x100 ? AT_SYMLINK_NOFOLLOW : 0) | (f & 0x200 ? AT_EACCESS : 0);
        return rat_fs_result(faccessat(dir, path, (int)x[2], flags));
    }
    case 49: return rat_fs_result(chdir((const char *)x[0]));
    case 50: return rat_fs_result(fchdir(fd));
    case 52: return rat_fs_result(fchmod(fd, (mode_t)(x[1] & 07777)));
    case 53: return rat_fs_result(fchmodat(dir, path, (mode_t)(x[2] & 07777), 0));
    case 54: /* fchownat. An owner or group of -1 stays, on both systems. */
        f = (unsigned)x[4];
        if (f & ~0x1100u) return -22;
        if ((f & 0x1000) && path && !*path) {
            if (fd != -100) return rat_fs_result(fchown(fd, (uid_t)x[2], (gid_t)x[3]));
            path = ".";
        }
        return rat_fs_result(fchownat(dir, path, (uid_t)x[2], (gid_t)x[3],
                                      f & 0x100 ? AT_SYMLINK_NOFOLLOW : 0));
    case 55: return rat_fs_result(fchown(fd, (uid_t)x[1], (gid_t)x[2]));
    case 56: return rat_openat(dir, path, (uint32_t)x[2], (mode_t)x[3]);
    case 57: case 61: case 62: return rat_dir_call(x);
    case 67: return rat_fs_result(pread(fd, (void *)x[1], rat_count(x[2]), (off_t)x[3]));
    case 68: return rat_fs_result(pwrite(fd, (const void *)x[1], rat_count(x[2]), (off_t)x[3]));
    case 78:
        if ((int)x[3] <= 0) return -22;
        return rat_fs_result(readlinkat(dir, path, (char *)x[2], (unsigned)x[3]));
    case 79: return rat_stat(dir, path, (unsigned char *)x[2], (unsigned)x[3], 0);
    case 80: return fd < 0 ? -9 : rat_stat(fd, "", (unsigned char *)x[1], 0x1000, 0);
    case 82: case 83: return rat_fs_result(fsync(fd)); /* Also sync metadata for fdatasync. */
    case 88: return rat_times(x);
    case 166: return umask((mode_t)(x[0] & 0777));
    case 285: return -38; /* std::fs::copy falls back to read/write. */
    case 291:
        if (x[3] & 0x80000000u) return -22;
        return rat_stat(dir, path, (unsigned char *)x[4], (unsigned)x[2], 1);
    default: return -38;
    }
}
#endif
