// SPDX-License-Identifier: Apache-2.0
/* Starts one linked and two loaded libraries in a process that already has mappings of its own.
     host plain|reserve LEFT RIGHT */
#include <dlfcn.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include "fixed.h"

#define GROUND (64ull << 20)
#define RESERVED (40ull << 30)
#define NEED(x) do { if (!(x)) { fprintf(stderr, "host: line %d: %s\n", __LINE__, #x); exit(1); } } while (0)

struct library {
    __typeof__(&add) add;
    __typeof__(&visits) visits;
};

static struct library left, right;

/* Whether every part of the range is mapped with these rights. */
static int held(const void *at, uint64_t length, vm_prot_t rights) {
    mach_vm_address_t next = (mach_vm_address_t)at, end = next + length;
    while (next < end) {
        mach_vm_address_t low = next;
        mach_vm_size_t size;
        vm_region_basic_info_data_64_t info;
        mach_msg_type_number_t count = VM_REGION_BASIC_INFO_COUNT_64;
        mach_port_t object;
        if (mach_vm_region(mach_task_self(), &low, &size, VM_REGION_BASIC_INFO_64,
                           (vm_region_info_t)&info, &count, &object) != KERN_SUCCESS)
            return 0;
        if (low > next || info.protection != rights) return 0;
        next = low + size;
    }
    return 1;
}

static void *mapped(uint64_t length, int rights, int flags) {
    void *at = mmap(NULL, length, rights, MAP_PRIVATE | MAP_ANON | flags, -1, 0);
    NEED(at != MAP_FAILED);
    return at;
}

static void *visitor(void *unused) {
    NEED(visits() == 1 && left.visits() == 1 && right.visits() == 1 && right.visits() == 2);
    left.add(100);
    return unused;
}

static struct library open_library(const char *path, const char *start) {
    void *at = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    NEED(at);
    if (start) {
        void (*go)(void) = dlsym(at, start);
        NEED(go);
        go();
    }
    return (struct library){dlsym(at, "add"), dlsym(at, "visits")};
}

int main(int argc, char **argv) {
    NEED(argc == 4);
    /* The host's own mappings: written ground, one read-only page, and in `reserve` a range that
       nothing touches. */
    uint64_t *ground = mapped(GROUND, PROT_READ | PROT_WRITE, 0);
    for (size_t i = 0; i < GROUND / 8; i += 512) ground[i] = i ^ 0x5a5a5a5a5a5a5a5aull;
    char *fixed_page = mapped(16384, PROT_READ | PROT_WRITE, 0);
    strcpy(fixed_page, "kept");
    NEED(mprotect(fixed_page, 16384, PROT_READ) == 0);
    void *reserved = strcmp(argv[1], "reserve") ? NULL : mapped(RESERVED, PROT_NONE, MAP_NORESERVE);

    /* For the control: from here on the interposer may take this ground. */
    char where[32];
    snprintf(where, sizeof where, "%llx", (unsigned long long)ground);
    setenv("GROUND", where, 1);

    fixed_start();
    left = open_library(argv[2], "left_start");
    right = open_library(argv[3], NULL);
    NEED(left.add != right.add && left.add != add);
    NEED(add(5) == 5 && left.add(1) == 1 && left.add(2) == 3 && right.add(10) == 10 && add(0) == 5);
    NEED(visits() == 1 && visits() == 2 && left.visits() == 1 && right.visits() == 1);
    pthread_t threads[8];
    for (int i = 0; i < 8; i++) NEED(pthread_create(&threads[i], NULL, visitor, NULL) == 0);
    for (int i = 0; i < 8; i++) NEED(pthread_join(threads[i], NULL) == 0);
    NEED(visits() == 3 && left.visits() == 2 && right.visits() == 2);
    NEED(add(0) == 5 && left.add(0) == 803 && right.add(0) == 10);

    /* The rights first, so that ground that was given a guard is reported and not read. */
    NEED(held(ground, GROUND, VM_PROT_READ | VM_PROT_WRITE));
    for (size_t i = 0; i < GROUND / 8; i += 512)
        NEED(ground[i] == (i ^ 0x5a5a5a5a5a5a5a5aull));
    NEED(!strcmp(fixed_page, "kept") && held(fixed_page, 16384, VM_PROT_READ));
    NEED(!reserved || held(reserved, RESERVED, VM_PROT_NONE));
    puts("started");
    return 0;
}
