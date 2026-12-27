// SPDX-License-Identifier: Apache-2.0
// What a module from llvm.mjs links with on a Mac: pages, the program's inputs,
// and the Linux system calls that the standard library makes, by their Linux
// numbers and layouts.
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

// The native statuses: 132 for a panic, 133 for the other stops.
_Noreturn void mir_abort(int32_t kind) { _exit(kind == 0 ? 132 : 133); }

static void fault(int signal) { (void)signal; _exit(133); }
// A fault, the stack's end included, stops like the native build does.
static void catch_faults(void) {
    stack_t own = {malloc(1 << 16), 1 << 16, 0};
    sigaltstack(&own, 0);
    struct sigaction action = {.sa_handler = fault, .sa_flags = SA_ONSTACK};
    sigaction(SIGSEGV, &action, 0);
    sigaction(SIGBUS, &action, 0);
}

int64_t mir_map(int64_t size) {
    void *at = mmap(0, (size_t)size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    return at == MAP_FAILED ? 0 : (int64_t)at;
}
void mir_unmap(int64_t at, int64_t size) { munmap((void *)at, (size_t)size); }
int64_t mir_remap(int64_t at, int64_t size, int64_t wanted) {
    int64_t to = mir_map(wanted);
    if (to) {
        memcpy((void *)to, (void *)at, (size_t)((uint64_t)size < (uint64_t)wanted ? size : wanted));
        mir_unmap(at, size);
    }
    return to;
}

// Linux's numbers for the errors that are the same or nearly so.
static int64_t answer(int64_t result) {
    if (result >= 0) return result;
    return -(errno == ENOTEMPTY ? 39 : errno == ELOOP ? 40 : errno == ENAMETOOLONG ? 36 : errno);
}
int64_t mir_read(int64_t fd, int64_t at, int64_t size) { return answer(read((int)fd, (void *)at, (size_t)size)); }
int64_t mir_write(int64_t fd, int64_t at, int64_t size) { return answer(write((int)fd, (void *)at, (size_t)size)); }
int64_t mir_report(int64_t at, int64_t size) { return mir_write(2, at, size); }
int64_t mir_readv(int64_t fd, int64_t list, int64_t count) { return answer(readv((int)fd, (void *)list, (int)count)); }
int64_t mir_writev(int64_t fd, int64_t list, int64_t count) { return answer(writev((int)fd, (void *)list, (int)count)); }
int64_t mir_close(int64_t fd) { return answer(close((int)fd)); }
int64_t mir_lseek(int64_t fd, int64_t offset, int64_t whence) { return answer(lseek((int)fd, offset, (int)whence)); }
int64_t mir_ftruncate(int64_t fd, int64_t size) { return answer(ftruncate((int)fd, size)); }
static int directory(int64_t fd) { return (int32_t)fd == -100 ? AT_FDCWD : (int)fd; }
int64_t mir_openat(int64_t at, int64_t path, int64_t flags, int64_t mode) {
    int own = (int)(flags & 3);
    if (flags & 0100) own |= O_CREAT;
    if (flags & 0200) own |= O_EXCL;
    if (flags & 01000) own |= O_TRUNC;
    if (flags & 02000) own |= O_APPEND;
    if (flags & 0200000) own |= O_DIRECTORY;
    return answer(openat(directory(at), (const char *)path, own, (int)mode));
}
int64_t mir_open(int64_t path, int64_t flags, int64_t mode) { return mir_openat(-100, path, flags, mode); }

// The 144 bytes of an x86-64 `struct stat`, which the standard library reads.
static void status(uint8_t *to, const struct stat *from) {
    uint64_t wide[] = {from->st_dev, from->st_ino, from->st_nlink};
    memset(to, 0, 144);
    memcpy(to, wide, sizeof wide);
    uint32_t small[] = {from->st_mode, from->st_uid, from->st_gid};
    memcpy(to + 24, small, sizeof small);
    int64_t rest[] = {from->st_size, from->st_blksize, from->st_blocks,
                      from->st_atimespec.tv_sec, from->st_atimespec.tv_nsec,
                      from->st_mtimespec.tv_sec, from->st_mtimespec.tv_nsec,
                      from->st_ctimespec.tv_sec, from->st_ctimespec.tv_nsec};
    memcpy(to + 48, rest, sizeof rest);
}
int64_t mir_fstat(int64_t fd, int64_t to) {
    struct stat found;
    int result = fstat((int)fd, &found);
    if (result == 0) status((uint8_t *)to, &found);
    return answer(result);
}
int64_t mir_newfstatat(int64_t at, int64_t path, int64_t to, int64_t flags, int64_t length) {
    (void)length;
    struct stat found;
    int result = fstatat(directory(at), (const char *)path, &found, flags & 0x100 ? AT_SYMLINK_NOFOLLOW : 0);
    if (result == 0) status((uint8_t *)to, &found);
    return answer(result);
}
int64_t mir_getrandom(int64_t at, int64_t size, int64_t flags) { (void)flags; arc4random_buf((void *)at, (size_t)size); return size; }
int64_t mir_clock_gettime(int64_t clock, int64_t to) {
    struct timespec now;
    clock_gettime(clock == 0 ? CLOCK_REALTIME : CLOCK_MONOTONIC, &now);
    ((int64_t *)to)[0] = now.tv_sec;
    ((int64_t *)to)[1] = now.tv_nsec;
    return 0;
}
int64_t mir_nanosleep(int64_t wanted, int64_t left) {
    (void)left;
    struct timespec time = {((int64_t *)wanted)[0], ((int64_t *)wanted)[1]};
    return answer(nanosleep(&time, 0));
}
int64_t mir_exit_group(int64_t status) { _exit((int)(status & 255)); }

// Where the arguments and the environment start: the module's static.
extern uint64_t mir_inputs[6];
extern char **environ;

// The arguments, then the variables, as one run of strings, and their pointers.
void mir_start(int argc, char **argv) {
    catch_faults();
    size_t size = 0, variables = 0;
    while (environ[variables]) variables++;
    for (int i = 0; i < argc; i++) size += strlen(argv[i]) + 1;
    for (size_t i = 0; i < variables; i++) size += strlen(environ[i]) + 1;
    char *text = malloc(size + 1);
    char **pointers = malloc((argc + variables + 2) * sizeof *pointers);
    char *at = text, **pointer = pointers;
    mir_inputs[0] = (uint64_t)at;
    for (int i = 0; i < argc; i++) { *pointer++ = strcpy(at, argv[i]); at += strlen(at) + 1; }
    *pointer++ = 0;
    mir_inputs[1] = (uint64_t)at;
    char **envp = pointer;
    for (size_t i = 0; i < variables; i++) { *pointer++ = strcpy(at, environ[i]); at += strlen(at) + 1; }
    *pointer++ = 0;
    mir_inputs[2] = (uint64_t)at;
    mir_inputs[3] = (uint64_t)pointers;
    mir_inputs[4] = (uint64_t)envp;
    mir_inputs[5] = (uint64_t)pointer;
}
