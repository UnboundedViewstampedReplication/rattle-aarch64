// SPDX-License-Identifier: Apache-2.0
/* A Rattle library as a part of a host's process, included by shim.c with RAT_LIBRARY.

   The library's own runtime is the hosted one: a thread that calls in gets its thread locals under a
   pthread key and borrows a stack. Here are its start, when the host loads or, with
   RAT_EXPLICIT_START, when it asks, and the frame that each thread needs for its system calls. */

#define SYSCALL_STACK (256ull << 10)

extern const uint64_t rat_entry;

/* The image's three parts as the linker placed them, and the distances between them that its code
   counts on. */
extern const char rat_image[], rat_code[] __asm__("section$start$__RTEXT$__text");
extern const char rat_data[] __asm__("section$start$__RDATA$__data");
extern const uint64_t rat_parts[2];

static void drop_frame(void *p) {
    struct frame *f = p;
    munmap((void *)(uintptr_t)f->pad, SYSCALL_STACK);
    free(f);
}

/* Called by _rat_adopt, on the first system call of a thread. */
struct frame *rat_adopt_frame(void) {
    struct frame *f = calloc(1, sizeof *f);
    char *stack = mmap(NULL, SYSCALL_STACK, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (!f || stack == MAP_FAILED || !placed((uintptr_t)stack, SYSCALL_STACK, getpagesize()) || pthread_setspecific(key, f) != 0 || rat_frame_here() != f) {
        fprintf(stderr, "rattle library: a thread's frame can't be set up\n");
        abort();
    }
    f->pad = (uint64_t)stack;
    f->c_stack = (uint64_t)stack + SYSCALL_STACK - 16;
    return f;
}

/* The runtime's guards are in 4 KiB pages, and a Mac's pages may be larger: protect the whole pages
   within. */
int rat_mprotect(char *at, size_t length, int rights) {
    uintptr_t page = getpagesize(), low = ((uintptr_t)at + page - 1) & ~(page - 1);
    uintptr_t high = ((uintptr_t)at + length) & ~(page - 1);
    return low < high ? mprotect((void *)low, high - low, rights) : 0;
}

#ifndef RAT_EXPLICIT_START
__attribute__((constructor))
#endif
static void start_library(void) {
    uint64_t code = (uint64_t)rat_code, data = (uint64_t)rat_data;
    if (code - (uint64_t)rat_image != rat_parts[0] || data - code != rat_parts[1]) {
        fprintf(stderr, "rattle library: the linker moved the library's parts apart\n");
        abort();
    }
    if (pthread_key_create(&key, drop_frame) != 0) abort();
#ifdef RAT_CONTAIN
    start_containing();
#endif
    rat_key_offset = 8 * (uint64_t)key;
    ((void (*)(void))rat_entry)();
}

#ifdef RAT_EXPLICIT_START
/* The runtime makes its key last, and until then stops every call that comes in. */
void rat_start(void) {
    static pthread_once_t once = PTHREAD_ONCE_INIT;
    pthread_once(&once, start_library);
}
#endif
