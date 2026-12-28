// SPDX-License-Identifier: Apache-2.0
/* Exercise the actual guest syscall dispatcher without entering guest code. */
#include <sys/mman.h>
#include <sys/resource.h>
#include <errno.h>
#include <stdlib.h>
/* How many allocations of the shim still succeed, or -1 for all. */
static int allocations = -1;
static void *test_malloc(size_t n) {
    if (allocations == 0) return NULL;
    if (allocations > 0) --allocations;
    return malloc(n);
}
#define malloc test_malloc
#ifdef TEST_OLD_SDK
#undef MADV_ZERO
#endif
#ifdef MADV_ZERO
static int reject_advice;
static int test_advice(void *p, size_t n, int advice) {
    if (reject_advice) { errno = reject_advice; return -1; }
    return madvise(p, n, advice);
}
#define madvise test_advice
#endif
#define main unused_guest_entry
#include "shim.c"
#undef main
const uint64_t rat_entry = 0;
void rat_enter(void *p, uint64_t entry) { (void)p; (void)entry; abort(); }
void rat_resume(struct frame *f) { (void)f; abort(); }
void *rat_frame_here(void) { abort(); }

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "line %d failed: %s (errno %d)\n", __LINE__, #expr, errno); \
    exit(1); } } while (0)
#define CALL(n, ...) call(&(struct frame){.x = {__VA_ARGS__, [8] = (n)}})
#define DROP(p, size) CALL(233, (uint64_t)(p), (size), 4)
#define RELEASE(p, size) CHECK(CALL(215, (uint64_t)(p), (size)) == 0)
#define RW (PROT_READ | PROT_WRITE)
static int64_t call(struct frame *f) {
    rat_linux_call(f);
    return (int64_t)f->x[0];
}

static unsigned char *reserve(size_t n, int prot) {
    int64_t address = CALL(222, 0, n, prot, 0x22, UINT64_MAX);
    CHECK(address > 0);
    return (unsigned char *)address;
}

static void edges(size_t page) {
    size_t n = 4 * page;
    unsigned char *p = reserve(n, RW);
    memset(p, 0x4d, n);
    CHECK(DROP(p + 1, 4096) == -22);
    CHECK(DROP(p, UINT64_MAX) == -22);
    CHECK(DROP(p, n + 1) == -12);
    CHECK(DROP(p, 0) == 0);
    CHECK(CALL(233, (uint64_t)p, n, 14) == 0);
    CHECK(CALL(233, (uint64_t)p, n, 15) == 0);
    CHECK(DROP(p + 4096, n - 8192 - 1) == 0);
    for (size_t i = 0; i < n; ++i)
        CHECK(p[i] == ((i < 4096 || i >= n - 4096) ? 0x4d : 0));
    CHECK(DROP(p, 1) == 0);
    CHECK(p[0] == 0 && p[4095] == 0 && p[n - 1] == 0x4d);
    RELEASE(p + page, page);
    CHECK(DROP(p, n) == -12 && DROP(p + page, page) == -12);
    CHECK(p[n - 1] == 0x4d && DROP(p + 2 * page, 2 * page) == 0 && p[n - 1] == 0);
    CHECK(DROP(p, page) == 0);
    RELEASE(p, page);
    RELEASE(p + 2 * page, 2 * page);
}

static void ownership(size_t page) {
    unsigned char *host = mmap(NULL, page, RW, MAP_PRIVATE | MAP_ANON, -1, 0);
    CHECK(host != MAP_FAILED);
    host[0] = 71;
    CHECK(DROP(host, page) == -12 && host[0] == 71);
    CHECK(munmap(host, page) == 0);

    unsigned char *p = reserve(page, PROT_READ);
    CHECK(DROP(p, page) == -13 && *p == 0);
    RELEASE(p, page);
    p = reserve(page, RW);
    p[0] = 7;
    CHECK(mprotect(p, page, PROT_READ) == 0);
    CHECK(DROP(p, page) < 0 && p[0] == 7);
    CHECK(DROP(p, 4096) < 0 && p[0] == 7);
    CHECK(mprotect(p, page, RW) == 0);
    int64_t moved = CALL(216, (uint64_t)p, page, 2 * page, 1);
    CHECK(moved > 0 && DROP(p, page) == -12);
    p = (unsigned char *)moved;
    CHECK(*p == 7 && DROP(p, 2 * page) == 0 && *p == 0);
    /* Replace the second page with a shared guest mapping. */
    CHECK(CALL(222, (uint64_t)(p + page), page, RW, 0x31, UINT64_MAX) == moved + (int64_t)page);
    p[page] = 99;
    CHECK(DROP(p, 2 * page) == -12 && DROP(p + page, page) == -12);
    CHECK(DROP(p, page) == 0 && p[page] == 99);
    RELEASE(p, 2 * page);
}

static int mapped(const void *p) {
    mach_vm_address_t at = (mach_vm_address_t)p;
    mach_vm_size_t size;
    vm_region_basic_info_data_64_t info;
    mach_msg_type_number_t count = VM_REGION_BASIC_INFO_COUNT_64;
    mach_port_t object;
    return mach_vm_region(mach_task_self(), &at, &size, VM_REGION_BASIC_INFO_64, (vm_region_info_t)&info,
                          &count, &object) == KERN_SUCCESS && at <= (mach_vm_address_t)p;
}

/* A call that finds no room for its own tables changes nothing. */
static void no_room(size_t page) {
    size_t n = 3 * page;
    unsigned char *p = reserve(n, RW);
    memset(p, 0x4d, n);
    allocations = 0;
    CHECK(CALL(222, 0, page, RW, 0x22, UINT64_MAX) == -12);
    CHECK(CALL(215, (uint64_t)(p + page + 4096), 4096) == -12);
    for (allocations = 0; allocations < 2; ++allocations) {
        int room = allocations;
        CHECK(CALL(222, (uint64_t)(p + page), page, RW, 0x32, UINT64_MAX) == -12);
        allocations = room;
    }
    allocations = -1;
    for (size_t i = 0; i < n; ++i) CHECK(p[i] == 0x4d);
    /* The tail behind the page that couldn't go is still the guest's, so its host page stays. */
    RELEASE(p + page, 4096);
    for (size_t i = page + 4096; i < n; ++i) CHECK(p[i] == 0x4d);
    CHECK(DROP(p + page + 4096, n - page - 4096) == 0 && p[n - 1] == 0);
    RELEASE(p, n);
}

/* A host page goes with the last guest page in it, and not before. */
static void partial_pages(size_t page) {
    /* A thread's stack: whole host pages and one guest page more. */
    size_t n = (64u << 20) + 4096;
    unsigned char *p = reserve(n, RW);
    p[0] = p[n - 1] = 1;
    RELEASE(p, n);
    CHECK(!mapped(p) && !mapped(p + n - 1));

    p = reserve(3 * page, RW);
    memset(p, 0x4d, 3 * page);
    RELEASE(p + 4096, 2 * page);
    CHECK(mapped(p) && !mapped(p + page) && mapped(p + 2 * page));
    for (size_t i = 0; i < 4096; ++i) CHECK(p[i] == 0x4d);
    for (size_t i = 2 * page + 4096; i < 3 * page; ++i) CHECK(p[i] == 0x4d);
    RELEASE(p + 4096, 4096); /* again, which changes nothing */
    CHECK(mapped(p));
    RELEASE(p, 4096);
    CHECK(!mapped(p) && mapped(p + 2 * page));
    for (size_t at = 3 * page - 4096; at > 2 * page + 4096; at -= 4096) {
        RELEASE(p + at, 4096);
        CHECK(mapped(p + 2 * page) && p[2 * page + 4096] == 0x4d);
    }
    RELEASE(p + 2 * page + 4096, 1);
    CHECK(!mapped(p + 2 * page));

    /* Two mappings side by side, given up from the middle of one to the middle of the other. */
    p = reserve(2 * page, RW);
    CHECK(CALL(222, (uint64_t)(p + page), page, RW, 0x32, UINT64_MAX) == (int64_t)(p + page));
    memset(p, 0x4d, 2 * page);
    RELEASE(p + 4096, 2 * page - 8192);
    CHECK(p[0] == 0x4d && p[2 * page - 1] == 0x4d);
    RELEASE(p, 2 * page);
    CHECK(!mapped(p) && !mapped(p + page));

    /* Part of a page that the guest doesn't own stays. */
    unsigned char *host = mmap(NULL, page, RW, MAP_PRIVATE | MAP_ANON, -1, 0);
    CHECK(host != MAP_FAILED);
    host[0] = 71;
    RELEASE(host, 4096);
    RELEASE(host + 4096, page - 4096);
    CHECK(mapped(host) && host[0] == 71 && munmap(host, page) == 0);
    CHECK(CALL(215, -(uint64_t)page, 4096) == -22);
}

static long peak(void) {
    struct rusage usage;
    CHECK(getrusage(RUSAGE_SELF, &usage) == 0);
    return usage.ru_maxrss;
}

static void sparse(void) {
    const size_t n = 128u << 20;
    unsigned char *p = reserve(n, RW);
    p[0] = 1;
    p[n / 2] = 2;
    p[n - 1] = 3;
    long before = peak();
    CHECK(DROP(p, n) == 0);
    CHECK(p[0] == 0 && p[n / 2] == 0 && p[n - 1] == 0);
    p[0] = 42;
    CHECK(p[n / 2] == 0);
    long increase = peak() - before;
    printf("128 MiB sparse discard, peak RSS increase %ld bytes\n", increase);
    CHECK(increase < 32 * 1024 * 1024);
    RELEASE(p, n);
}

int main(void) {
    size_t page = getpagesize();
    edges(page);
    ownership(page);
    partial_pages(page);
    no_room(page);
    sparse();
#ifdef MADV_ZERO
    reject_advice = EINVAL;
    edges(page);
    ownership(page);
    sparse();
    reject_advice = ENOTSUP;
    sparse();
#endif
    CHECK(ranges == NULL);
    puts("PASS guest page ownership, discard, release, protection and sparse allocation");
    return 0;
}
