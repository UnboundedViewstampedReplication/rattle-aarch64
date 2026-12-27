// SPDX-License-Identifier: Apache-2.0
/* Exercise the actual guest syscall dispatcher without entering guest code. */
#include <sys/mman.h>
#include <sys/resource.h>
#include <errno.h>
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
