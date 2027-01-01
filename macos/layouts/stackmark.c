// SPDX-License-Identifier: Apache-2.0
/* Inserted into a Mac hosted compiler with DYLD_INSERT_LIBRARIES: says how far down the compiler's
   worker wrote its stack. Rattle's hosted spawn maps the stack itself and starts a pthread through
   `rat_host_spawn` (hosted.c), whose start block keeps the frame and then the call and the region.
   The region begins with the entry, the argument and the stack's size, and the stack goes down from
   its end. A fresh mapping is zeros until it is used. */
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

#define INTERPOSE(new, old) \
    __attribute__((used, section("__DATA,__interpose"))) \
    static const struct { const void *n, *o; } pair_##old = {(const void *)(new), (const void *)(old)};

/* `struct hosted_start`: `struct frame` has 784 bytes, then `call`, then `argument`. */
#define ARGUMENT 792
#define HEADER 64

static uint64_t region, size;
static int said;

/* The bytes from the first one that isn't zero up to `top`, over readable memory only. */
static uint64_t used(uint64_t low, uint64_t top) {
    static char page[1 << 14];
    for (uint64_t at = low; at < top; at += sizeof page) {
        mach_vm_size_t got = 0, want = top - at < sizeof page ? top - at : sizeof page;
        if (mach_vm_read_overwrite(mach_task_self(), at, want, (mach_vm_address_t)page, &got) != KERN_SUCCESS)
            continue;
        for (size_t i = 0; i < got; i++)
            if (page[i]) return top - at - i;
    }
    return 0;
}

/* The worker's carrier unmaps the stack while the main thread may be exiting, so both take the lock. */
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static void say(void) {
    pthread_mutex_lock(&lock);
    const char *path = getenv("STACKMARK_OUT");
    FILE *out = region && !said && path ? fopen(path, "a") : NULL;
    if (out) {
        fprintf(out, "%llu %llu\n", size, used(region + HEADER, region + size));
        fclose(out);
        said = 1;
    }
    pthread_mutex_unlock(&lock);
}

static int my_pthread_create(pthread_t *out, const pthread_attr_t *attr, void *(*start)(void *), void *block) {
    /* The compiler's one worker is the first thread. */
    if (!region && !attr && block) {
        region = *(const uint64_t *)((const char *)block + ARGUMENT);
        size = ((const uint64_t *)region)[2];
    }
    return pthread_create(out, attr, start, block);
}

static int my_munmap(void *at, size_t length) {
    if (region && region >= (uint64_t)at && region < (uint64_t)at + length) say();
    return munmap(at, length);
}

static void my_exit(int status) {
    say();
    _exit(status);
}

INTERPOSE(my_pthread_create, pthread_create)
INTERPOSE(my_munmap, munmap)
INTERPOSE(my_exit, _exit)
