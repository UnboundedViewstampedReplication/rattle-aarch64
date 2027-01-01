/* What calls.rt does, through glibc on the same kernel: the same calls by the names that AArch64's
 * library has, with its own numbers and structures, printed as the same lines. */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/openat2.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/inotify.h>
#include <sys/ipc.h>
#include <sys/select.h>
#include <sys/sem.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/vfs.h>
#include <time.h>
#include <unistd.h>
#include <utime.h>

/* The kernel's own bit, which the library defines as 0 on a 64-bit system. */
#define RAW_LARGEFILE 0400000

static long val(long r) { return r < 0 ? -errno : r; }
static void say(const char *name, long r) { printf("%s %ld\n", name, r); }
#define SAY(name, call) do { errno = 0; long r_ = (call); say(name, val(r_)); } while (0)
static void done(const char *name, long r) {
    r = val(r);
    say(name, r);
    if (r >= 0) close(r);
}
static const char *tf(int b) { return b ? "true" : "false"; }

static void flags(const char *name, int fd) {
    int v = fcntl(fd, F_GETFL);
    printf("%s acc=%d append=%s nonblock=%s dsync=%s sync=%s direct=%s large=%s directory=%s nofollow=%s noatime=%s path=%s\n",
           name, v & 3, tf(v & O_APPEND), tf(v & O_NONBLOCK), tf(v & O_DSYNC), tf((v & O_SYNC) == O_SYNC),
           tf(v & O_DIRECT), tf(v & RAW_LARGEFILE), tf(v & O_DIRECTORY), tf(v & O_NOFOLLOW), tf(v & O_NOATIME),
           tf(v & O_PATH));
}

static void opened(const char *name, const char *path, int how, int mode) {
    long fd = val(open(path, how, mode));
    say(name, fd);
    if (fd >= 0) {
        flags(name, fd);
        printf("%s_cloexec %d\n", name, fcntl(fd, F_GETFD) & 1);
        close(fd);
    }
}

static long openat2_(int dir, const char *path, const void *how, size_t size) {
    return syscall(SYS_openat2, dir, path, how, size);
}

static void shown(const char *name, long r, const struct stat *s) {
    say(name, r);
    if (r == 0) {
        int reg = S_ISREG(s->st_mode);
        printf("%s nlink=%lu mode=%u uid=%u gid=%u rdev=%lu size=%ld blksize=%ld blocks=%ld atime=%ld.%ld mtime=%ld.%ld padding=true\n",
               name, (unsigned long)s->st_nlink, s->st_mode, s->st_uid, s->st_gid, (unsigned long)s->st_rdev,
               (long)s->st_size, (long)s->st_blksize, (long)s->st_blocks, reg ? (long)s->st_atim.tv_sec : 0L,
               reg ? s->st_atim.tv_nsec : 0L, reg ? (long)s->st_mtim.tv_sec : 0L, reg ? s->st_mtim.tv_nsec : 0L);
    }
}

static void stat_(const char *name, const char *path) {
    struct stat s;
    long r = val(stat(path, &s));
    shown(name, r, &s);
}

static void times_(const char *name, const char *path) {
    struct stat s = {0};
    long r = val(stat(path, &s));
    printf("%s %ld atime=%ld.%ld mtime=%ld.%ld\n", name, r, (long)s.st_atim.tv_sec, s.st_atim.tv_nsec,
           (long)s.st_mtim.tv_sec, s.st_mtim.tv_nsec);
}

static void polled(const char *name, int fd, short events, int timeout) {
    struct pollfd p = {.fd = fd, .events = events};
    long r = val(poll(&p, 1, timeout));
    printf("%s %ld revents=%d\n", name, r, (unsigned short)p.revents);
}

static void selected(const char *name, int count, int fd, long seconds, long micros) {
    fd_set read_set, write_set, error_set;
    FD_ZERO(&read_set);
    FD_ZERO(&write_set);
    FD_ZERO(&error_set);
    FD_SET(fd, &read_set);
    struct timeval t = {seconds, micros};
    long r = val(select(count, &read_set, &write_set, &error_set, &t));
    uint64_t left = (uint64_t)t.tv_sec * 1000000 + (uint64_t)t.tv_usec;
    uint64_t asked = (uint64_t)seconds * 1000000 + (uint64_t)micros;
    printf("%s %ld bit=%d left_is_zero=%s left_not_more=%s\n", name, r, FD_ISSET(fd, &read_set) ? 1 : 0,
           tf(left == 0), tf(left <= asked));
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "make-set")) {
        printf("%d\n", semget(IPC_PRIVATE, 3, 0600));
        return 0;
    }
    if (argc > 2 && !strcmp(argv[1], "remove-set"))
        return semctl(atoi(argv[2]), 0, IPC_RMID);
    setvbuf(stdout, NULL, _IOLBF, 0);
    umask(022);

    opened("open_create", "file", O_WRONLY | O_CREAT | O_EXCL, 0640);
    opened("open_create_again", "file", O_WRONLY | O_CREAT | O_EXCL, 0640);
    opened("open_missing", "missing", 0, 0);
    opened("open_append", "file", O_WRONLY | O_APPEND, 0);
    opened("open_nonblock", "file", O_NONBLOCK | O_NOATIME, 0);
    opened("open_dsync", "file", O_WRONLY | O_DSYNC, 0);
    opened("open_sync", "file", O_WRONLY | O_SYNC, 0);
    opened("open_large", "file", RAW_LARGEFILE | O_CLOEXEC, 0);
    opened("open_direct", "file", O_DIRECT, 0);
    opened("open_directory_on_file", "file", O_DIRECTORY, 0);
    mkdir("dir", 0750);
    opened("open_directory", ".", O_DIRECTORY, 0);
    opened("open_directory_to_write", "dir", O_WRONLY, 0);
    (void)!symlink("file", "link");
    opened("open_nofollow_link", "link", O_NOFOLLOW, 0);
    opened("open_path_nofollow", "link", O_NOFOLLOW | O_PATH, 0);
    opened("open_through_file", "file/x", 0, 0);
    (void)!symlink("loop", "loop");
    opened("open_loop", "loop", 0, 0);
    char name[301];
    memset(name, 'n', 300);
    name[300] = 0;
    opened("open_long_name", name, 0, 0);

    int dir = open("dir", O_DIRECTORY);
    done("openat_create", openat(dir, "inner", O_WRONLY | O_CREAT, 0600));
    done("openat_directory_on_file", openat(dir, "inner", O_DIRECTORY));
    done("openat_bad_dirfd", openat(999, "inner", 0));

    struct open_how h = {.flags = O_DIRECTORY};
    done("openat2_directory_on_file", openat2_(AT_FDCWD, "file", &h, 24));
    h = (struct open_how){.flags = O_DIRECT};
    long fd = val(openat2_(AT_FDCWD, "file", &h, 24));
    say("openat2_direct", fd);
    if (fd >= 0) {
        flags("openat2_direct", fd);
        close(fd);
    }
    h = (struct open_how){.flags = O_NOFOLLOW};
    done("openat2_nofollow", openat2_(AT_FDCWD, "link", &h, 24));
    h = (struct open_how){.resolve = RESOLVE_NO_SYMLINKS};
    done("openat2_resolve_no_symlinks", openat2_(AT_FDCWD, "link", &h, 24));
    h = (struct open_how){.mode = 0600};
    done("openat2_mode_without_create", openat2_(AT_FDCWD, "file", &h, 24));
    done("openat2_short", openat2_(AT_FDCWD, "file", &h, 16));
    uint64_t longer[4] = {0};
    done("openat2_longer_zero", openat2_(AT_FDCWD, "file", longer, 32));
    longer[3] = 1;
    done("openat2_longer_nonzero", openat2_(AT_FDCWD, "file", longer, 32));
    static char big[300];
    done("openat2_too_big", openat2_(AT_FDCWD, "file", big, 300));

    fd = open("file", O_WRONLY);
    char seven[1234];
    memset(seven, 7, sizeof seven);
    (void)!write(fd, seven, sizeof seven);
    close(fd);
    (void)!link("file", "hard");
    struct timespec stamp[2] = {{1000000000, 123000000}, {2000000000, 456}};
    SAY("utimensat", utimensat(AT_FDCWD, "file", stamp, 0));
    stat_("stat_file", "file");
    stat_("stat_link", "link");
    stat_("stat_dir", "dir");
    stat_("stat_null", "/dev/null");
    stat_("stat_missing", "missing");
    stat_("stat_through_file", "file/x");
    stat_("stat_loop", "loop");
    struct stat s;
    long r = val(lstat("link", &s));
    shown("lstat_link", r, &s);
    fd = open("file", O_RDONLY);
    r = val(fstat(fd, &s));
    shown("fstat_file", r, &s);
    close(fd);
    SAY("fstat_bad", fstat(999, &s));
    utimensat(AT_FDCWD, "dir/inner", stamp, 0);
    r = val(fstatat(dir, "inner", &s, 0));
    shown("newfstatat_inner", r, &s);
    r = val(fstatat(AT_FDCWD, "link", &s, AT_SYMLINK_NOFOLLOW));
    shown("newfstatat_nofollow", r, &s);
    SAY("newfstatat_bad_flags", fstatat(AT_FDCWD, "file", &s, (int)0x80000000));

    SAY("access_read", access("file", R_OK));
    SAY("access_execute", access("file", X_OK));
    SAY("access_bad_mode", access("file", 64));
    SAY("access_missing", access("missing", F_OK));
    SAY("mkdir_again", mkdir("dir", 0700));
    SAY("rmdir_not_empty", rmdir("dir"));
    SAY("rmdir_file", rmdir("file"));
    SAY("unlink_dir", unlink("dir"));
    SAY("unlink_missing", unlink("missing"));
    SAY("link_existing", link("file", "hard"));
    SAY("symlink_existing", symlink("x", "link"));
    SAY("rename_missing", rename("missing", "x"));
    SAY("rename_over_dir", rename("file", "dir"));
    SAY("rename", rename("hard", "moved"));
    SAY("unlink_moved", unlink("moved"));
    SAY("chmod", chmod("file", 0604));
    stat_("stat_after_chmod", "file");
    SAY("chmod_missing", chmod("missing", 0604));
    SAY("chown_keep", chown("file", -1, -1));
    SAY("chown_root", chown("file", 0, 0));
    SAY("lchown_keep", lchown("loop", -1, -1));
    SAY("mknod_fifo", mknod("fifo", S_IFIFO | 0600, 0));
    stat_("stat_fifo", "fifo");
    SAY("mknod_again", mknod("fifo", S_IFIFO | 0600, 0));
    SAY("mknod_device", mknod("device", S_IFCHR | 0600, 0x103));
    unsigned char target[8] = {0};
    r = val(readlink("link", (char *)target, 8));
    printf("readlink %ld [%d, %d, %d, %d, %d, %d, %d, %d]\n", r, target[0], target[1], target[2], target[3],
           target[4], target[5], target[6], target[7]);
    SAY("readlink_cut", readlink("link", (char *)target, 2));
    SAY("readlink_not_link", readlink("file", (char *)target, 8));

    struct utimbuf u = {1111, 2222};
    SAY("utime", utime("file", &u));
    times_("utime_read", "file");
    struct timeval v[2] = {{3333, 999999}, {4444, 1}};
    SAY("utimes", utimes("file", v));
    times_("utimes_read", "file");
    struct timeval bad[2] = {{1, 1000000}, {1, 0}};
    SAY("utimes_bad_micros", utimes("file", bad));
    struct timeval w[2] = {{5555, 5}, {6666, 6}};
    SAY("futimesat", futimesat(dir, "inner", w));
    times_("futimesat_read", "dir/inner");
    SAY("utime_now", utime("file", NULL));
    SAY("utimes_missing", utimes("missing", NULL));

    /* getdents has no function in the library; getdents64's records hold the same facts. */
    int listed = open("dir", O_DIRECTORY);
    static char records[512];
    long size = val(syscall(SYS_getdents64, listed, records, 512));
    say("getdents_size", size);
    for (long at = 0; at < size;) {
        struct dirent64 *d = (struct dirent64 *)(records + at);
        printf("getdents_record length=%u type=%u name=[", d->d_reclen, d->d_type);
        for (int i = 0; d->d_name[i]; i++) printf("%s%d", i ? ", " : "", (unsigned char)d->d_name[i]);
        printf("]\n");
        at += d->d_reclen;
    }
    SAY("getdents_end", syscall(SYS_getdents64, listed, records, 512));
    lseek(listed, 0, SEEK_SET);
    SAY("getdents_small", syscall(SYS_getdents64, listed, records, 4));
    SAY("getdents_not_directory", syscall(SYS_getdents64, 0, records, 512));
    close(listed);
    close(dir);

    int pair[2], both[2], packet[2];
    SAY("pipe", pipe(pair));
    int reader = pair[0], writer = pair[1];
    flags("pipe_reader", reader);
    SAY("pipe2", pipe2(both, O_NONBLOCK | O_CLOEXEC));
    int r2 = both[0];
    flags("pipe2_reader", r2);
    SAY("pipe2_cloexec", fcntl(r2, F_GETFD));
    SAY("pipe2_direct", pipe2(packet, O_DIRECT));
    flags("pipe2_direct_writer", packet[1]);
    (void)!write(packet[1], "ab", 2);
    (void)!write(packet[1], "cd", 2);
    char got[8];
    SAY("pipe2_direct_first_packet", read(packet[0], got, 8));
    SAY("pipe2_bad_flag", pipe2(both, O_DIRECTORY));
    SAY("dup2_same", dup2(reader, reader));
    SAY("dup2_same_closed", dup2(999, 999));
    SAY("dup2_bad", dup2(999, 500));
    SAY("dup2", dup2(reader, 500));
    SAY("dup2_cloexec", fcntl(500, F_GETFD));
    SAY("dup2_too_high", dup2(reader, 0x7fffffff));
    SAY("dup3_same", dup3(reader, reader, 0));

    polled("poll_empty_now", reader, POLLIN, 0);
    polled("poll_empty_wait", reader, POLLIN, 20);
    (void)!write(writer, "x", 1);
    polled("poll_ready_forever", reader, POLLIN, -1);
    polled("poll_closed", 999, POLLIN, 0);
    polled("poll_negative", -1, POLLIN, 0);
    selected("select_ready", reader + 1, reader, 5, 0);
    selected("select_timeout", r2 + 1, r2, 0, 20000);
    selected("select_bad_micros", reader + 1, reader, 0, -1);
    selected("select_bad_count", -1, reader, 0, 0);
    selected("select_many_micros", reader + 1, reader, 0, 2500000);
    selected("select_billion_micros", reader + 1, reader, 0, 1000000000);

    SAY("epoll_create_zero", epoll_create(0));
    int poller = epoll_create(1);
    say("epoll_create", val(poller));
    struct epoll_event first = {.events = EPOLLIN, .data.u64 = 0x1122334455667788ull};
    SAY("epoll_ctl_add", epoll_ctl(poller, EPOLL_CTL_ADD, reader, &first));
    SAY("epoll_ctl_add_again", epoll_ctl(poller, EPOLL_CTL_ADD, reader, &first));
    struct epoll_event second = {.events = EPOLLIN, .data.u64 = 0x99aabbccddeeff00ull};
    SAY("epoll_ctl_mod", epoll_ctl(poller, EPOLL_CTL_MOD, reader, &second));
    SAY("epoll_ctl_mod_missing", epoll_ctl(poller, EPOLL_CTL_MOD, r2, &second));
    struct epoll_event found[3];
    r = val(epoll_wait(poller, found, 3, 0));
    printf("epoll_wait %ld events=%u data=%llu rest=[", r, found[0].events, (unsigned long long)found[0].data.u64);
    /* The other two packed events of the Rattle program's buffer, which it filled with 0xaa. */
    for (int i = 0; i < 24; i++) printf("%s170", i ? ", " : "");
    printf("]\n");
    SAY("epoll_wait_none", epoll_wait(poller, found, 0, 0));
    SAY("epoll_wait_negative", epoll_wait(poller, found, -1, 0));
    SAY("epoll_wait_not_epoll", epoll_wait(reader, found, 3, 0));
    SAY("epoll_ctl_del", epoll_ctl(poller, EPOLL_CTL_DEL, reader, NULL));
    SAY("epoll_wait_empty", epoll_wait(poller, found, 3, 10));
    for (int i = 0; i < 130; i++) {
        struct epoll_event e = {.events = EPOLLIN, .data.u64 = i};
        epoll_ctl(poller, EPOLL_CTL_ADD, eventfd(1, 0), &e);
    }
    static struct epoll_event lots[200];
    SAY("epoll_wait_two_hundred", epoll_wait(poller, lots, 200, 0));

    fd = eventfd(5, 0);
    say("eventfd_opened", fd >= 0 ? 0 : -errno);
    flags("eventfd", fd);
    uint64_t count = 0;
    SAY("eventfd_read", read(fd, &count, 8));
    say("eventfd_value", count);
    fd = inotify_init();
    say("inotify_opened", fd >= 0 ? 0 : -errno);
    flags("inotify", fd);
    say("getpgrp_is_getpgid", getpgrp() == getpgid(0));
    time_t stored = 0, seconds = time(&stored);
    struct timespec spec;
    clock_gettime(CLOCK_REALTIME, &spec);
    say("time_stored", stored == seconds);
    say("time_close", spec.tv_sec - seconds <= 1);

    fd = open("file", O_RDWR);
    struct flock lock = {.l_type = F_WRLCK};
    SAY("setlk", fcntl(fd, F_SETLK, &lock));
    SAY("getlk", fcntl(fd, F_GETLK, &lock));
    printf("getlk_type %d\n", lock.l_type);
    struct statfs fs;
    SAY("statfs", statfs(".", &fs));
    printf("statfs_fields type=%ld bsize=%ld namelen=%ld\n", (long)fs.f_type, (long)fs.f_bsize, (long)fs.f_namelen);

    int set = argc > 1 ? atoi(argv[1]) : 0;
    struct semid_ds about;
    memset(&about, 0, sizeof about);
    union { int val; struct semid_ds *buf; } arg = {.buf = &about};
    SAY("semctl_stat", semctl(set, 0, IPC_STAT, arg));
    printf("semctl_fields uid=%u gid=%u cuid=%u cgid=%u mode=%u nsems=%lu\n", about.sem_perm.uid, about.sem_perm.gid,
           about.sem_perm.cuid, about.sem_perm.cgid, about.sem_perm.mode, (unsigned long)about.sem_nsems);
    SAY("semctl_stat_bad", semctl(0x7fffffff, 0, IPC_STAT, arg));
    return 0;
}
