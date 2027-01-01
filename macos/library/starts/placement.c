// SPDX-License-Identifier: Apache-2.0
/* Put in front of the host with DYLD_INSERT_LIBRARIES, this answers the libraries' requests for a
   mapping of a megabyte and more, which its stacks are. PLACEMENT=refuse refuses them, as a full address
   space would. PLACEMENT=taken gives the first one on the host's ground, which no kernel does without
   MAP_FIXED: the host has to notice. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

static void *placed(void *at, size_t length, int rights, int flags, int fd, off_t offset) {
    const char *how = getenv("PLACEMENT"), *ground = getenv("GROUND");
    static int taken;
    if (how && ground && !at && length >= 1 << 20) {
        if (!strcmp(how, "refuse")) {
            fprintf(stderr, "refused a mapping of %zu bytes\n", length);
            errno = ENOMEM;
            return MAP_FAILED;
        }
        if (!strcmp(how, "taken") && !taken++)
            return mmap((void *)strtoull(ground, NULL, 16), length, rights, flags | MAP_FIXED, fd,
                        offset);
    }
    return mmap(at, length, rights, flags, fd, offset);
}

__attribute__((used, section("__DATA,__interpose")))
static const struct { const void *put, *for_it; } put_in[] = {{(void *)placed, (void *)mmap}};
