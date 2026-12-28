// SPDX-License-Identifier: Apache-2.0
/* Looks at the stack that a library borrows, and asks it for stacks that can't be.
     host LIBRARY [SIZE]
   With a size it asks for a thread with that stack, which must not come back. */
#include <dlfcn.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

#define GROUND (64ull << 20)
#define NEED(x) do { if (!(x)) { fprintf(stderr, "host: line %d: %s\n", __LINE__, #x); exit(1); } } while (0)

/* The region that holds the address, or the next one above it. */
static void region(uint64_t at, uint64_t *low, uint64_t *end, int *rights) {
    mach_vm_address_t a = at;
    mach_vm_size_t size;
    vm_region_basic_info_data_64_t info;
    mach_msg_type_number_t count = VM_REGION_BASIC_INFO_COUNT_64;
    mach_port_t object;
    NEED(mach_vm_region(mach_task_self(), &a, &size, VM_REGION_BASIC_INFO_64,
                        (vm_region_info_t)&info, &count, &object) == KERN_SUCCESS);
    *low = a, *end = a + size, *rights = info.protection;
}

int main(int argc, char **argv) {
    NEED(argc == 2 || argc == 3);
    setvbuf(stdout, NULL, _IONBF, 0);
    uint64_t *ground = mmap(NULL, GROUND, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    NEED(ground != MAP_FAILED);
    for (size_t i = 0; i < GROUND / 8; i += 512) ground[i] = i ^ 0x5a5a5a5a5a5a5a5aull;
    char where[32];
    snprintf(where, sizeof where, "%llx", (unsigned long long)ground);
    setenv("GROUND", where, 1);

    void *library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    NEED(library);
    uintptr_t (*here)(void) = dlsym(library, "here");
    uint8_t (*with_stack)(size_t) = dlsym(library, "with_stack");
    NEED(here && with_stack);

    /* The local is in a writable region with a region without rights right below it. */
    uint64_t local = here(), low, end, under, top;
    int rights, below;
    region(local, &low, &end, &rights);
    NEED(low <= local && local < end && rights == (VM_PROT_READ | VM_PROT_WRITE));
    region(low - 1, &under, &top, &below);
    NEED(top == low && below == VM_PROT_NONE);
    printf("local %llu stack %llu %llu guard %llu page %d\n", local, low, end, top - under,
           getpagesize());

    if (argc == 3) {
        printf("returned %d\n", with_stack(strtoull(argv[2], NULL, 0)));
        return 1;
    }
    NEED(with_stack(1 << 20) == 7 && with_stack(0) == 7 && here() == local);

    for (size_t i = 0; i < GROUND / 8; i += 512)
        NEED(ground[i] == (i ^ 0x5a5a5a5a5a5a5a5aull));
    puts("threads with a stack work");
    return 0;
}
