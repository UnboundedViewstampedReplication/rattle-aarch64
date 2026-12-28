// SPDX-License-Identifier: Apache-2.0
/* Put in front of the host with DYLD_INSERT_LIBRARIES, this says what each request for a megabyte or
   more asked for and got. STACKS=hint adds the host's ground as a hint, which is occupied.
   STACKS=crooked gives the first one eight bytes into the mapping, so it doesn't start a page, and
   STACKS=high says that the first one ends above the user's addresses. The library has to refuse
   both.
   STACKS=unguarded drops every request to take rights away, so no stack gets its guard. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

static int mode(const char *name) {
    const char *how = getenv("STACKS");
    return how && getenv("GROUND") && !strcmp(how, name);
}

static void *watched(void *at, size_t length, int rights, int flags, int fd, off_t offset) {
    if (length < 1 << 20 || !getenv("GROUND")) return mmap(at, length, rights, flags, fd, offset);
    void *hint = !at && mode("hint") ? (void *)strtoull(getenv("GROUND"), NULL, 16) : at;
    static int first;
    if (mode("crooked") && !first++) {
        char *wider = mmap(NULL, length + getpagesize(), rights, flags, fd, offset);
        return wider == MAP_FAILED ? MAP_FAILED : wider + 8;
    }
    if (mode("high") && !first++) return (void *)((1ull << 47) - getpagesize());
    void *got = mmap(hint, length, rights, flags, fd, offset);
    fprintf(stderr, "map %llu %d %zu %llu %llu\n", (unsigned long long)at, !!(flags & MAP_FIXED),
            length, (unsigned long long)hint,
            got == MAP_FAILED ? 0ull : (unsigned long long)got);
    return got;
}

static int guarded(void *at, size_t length, int rights) {
    return rights == PROT_NONE && mode("unguarded") ? 0 : mprotect(at, length, rights);
}

__attribute__((used, section("__DATA,__interpose")))
static const struct { const void *put, *for_it; } put_in[] = {
    {(void *)watched, (void *)mmap}, {(void *)guarded, (void *)mprotect}};
