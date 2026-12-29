// SPDX-License-Identifier: Apache-2.0
// Loaded into a program with DYLD_INSERT_LIBRARIES: says on file descriptor 2 which of these functions of
// libSystem the program reaches. The declared program calls none of them; std::fs does through the runtime.
#include <dirent.h>
#include <fcntl.h>
#include <stdarg.h>
#include <sys/stat.h>
#include <unistd.h>

#define SAY(name) write(2, "reached " name "\n", sizeof("reached " name "\n") - 1)

static int my_openat(int folder, const char *path, int flags, ...) {
    va_list more;
    va_start(more, flags);
    int mode = va_arg(more, int);
    va_end(more);
    SAY("openat");
    return openat(folder, path, flags, mode);
}
static int my_fstatat(int folder, const char *path, struct stat *status, int flags) {
    SAY("fstatat");
    return fstatat(folder, path, status, flags);
}
static int my_mkdirat(int folder, const char *path, mode_t mode) {
    SAY("mkdirat");
    return mkdirat(folder, path, mode);
}
static int my_unlinkat(int folder, const char *path, int flags) {
    SAY("unlinkat");
    return unlinkat(folder, path, flags);
}
static DIR *my_fdopendir(int descriptor) {
    SAY("fdopendir");
    return fdopendir(descriptor);
}

#define INTERPOSE(name) \
    __attribute__((used)) static const struct { const void *new, *old; } pair_##name \
        __attribute__((section("__DATA,__interpose"))) = { (const void *)my_##name, (const void *)name }
INTERPOSE(openat);
INTERPOSE(fstatat);
INTERPOSE(mkdirat);
INTERPOSE(unlinkat);
INTERPOSE(fdopendir);
