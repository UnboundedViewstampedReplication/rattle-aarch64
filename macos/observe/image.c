// SPDX-License-Identifier: Apache-2.0
// What image.py refuses, one macro for each. Without one, three direct calls with their barriers.
#include <dlfcn.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <pthread.h>
#include <sys/mman.h>
#include <unistd.h>

#define BARRIER __asm__ volatile("dmb ish" ::: "memory")

#ifdef DEFINED
__attribute__((noinline)) int munmap(void *at, size_t length) { return (int)length + (at == 0); }
#endif

#ifdef STATIC_POINTER
void *(*const kept)(void *, size_t, int, int, int, off_t) = mmap;
#endif

__attribute__((noinline)) static void *map(size_t length) {
#ifndef NO_BARRIER_BEFORE
    BARRIER;
#endif
#ifdef TAIL_CALL
    return mmap(0, length, PROT_READ, MAP_ANON | MAP_PRIVATE, -1, 0);
#else
    void *at = mmap(0, length, PROT_READ, MAP_ANON | MAP_PRIVATE, -1, 0);
#ifndef NO_BARRIER_AFTER
    BARRIER;
#endif
    return at;
#endif
}

static void *nothing(void *x) { return x; }

int main(void) {
    void *at = map(16384);
    BARRIER;
    int failed = munmap(at, 16384);
    BARRIER;
    pthread_t thread;
    BARRIER;
    failed |= pthread_create(&thread, 0, nothing, 0);
    failed |= pthread_join(thread, 0);
#ifdef TAKEN_IN_CODE
    void *volatile taken = (void *)mmap;
    failed |= taken == 0;
#endif
#ifdef STATIC_POINTER
    failed |= *(void *volatile *)&kept == 0;
#endif
#ifdef BY_NAME
    failed |= dlsym(RTLD_DEFAULT, "mmap") == 0;
#endif
#ifdef COMPUTED_NAME
    char name[] = "mma?";
    name[3] = (char)('p' + (at == 0));
    failed |= dlsym(RTLD_DEFAULT, name) == 0;
#endif
#ifdef OTHER_ROUTE
    mach_vm_address_t other = 0;
    failed |= mach_vm_allocate(mach_task_self(), &other, 16384, VM_FLAGS_ANYWHERE);
#endif
#ifdef SYSTEM_CALL
    __asm__ volatile("svc #0x80" ::: "memory", "x0", "x16");
#endif
    return failed != 0;
}
