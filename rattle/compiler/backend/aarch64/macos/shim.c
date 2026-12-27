// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
// Modified for the ARM64 port to translate additional Darwin calls and errors.

/* Answers the Linux system calls of one program with libSystem's. An experimental subset.
   Other calls stop with a diagnostic. No theorem covers it. */
#include <errno.h>
#include <os/os_sync_wait_on_address.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/random.h>
#include <sys/sysctl.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

extern const uint64_t rat_entry;
extern void rat_enter(void *sp, uint64_t entry) __attribute__((noreturn));

#define STACK_REGION (128ull << 20)
#define STACK_LIMIT (64ull << 20)
static char *stack_low;

#include "linux-error.h"
#include "fs.h"
#include "io.h"
#include "net.h"
#include "signals.h"
#include "process.h"

/* What gate.s keeps of one thread. The offsets are fixed there. */
struct frame {
    uint64_t x[16], nzcv, x30, sp, back;
    __uint128_t v[32];
    uint64_t c_stack, pad, kept[11], pad2;
};
_Static_assert(__builtin_offsetof(struct frame, v) == 160, "gate.s");
_Static_assert(__builtin_offsetof(struct frame, c_stack) == 672, "gate.s");
_Static_assert(__builtin_offsetof(struct frame, kept) == 688, "gate.s");

extern void rat_resume(struct frame *) __attribute__((noreturn));
extern void *rat_frame_here(void);

/* Where a stub finds its thread's frame: this key's slot in the block that TPIDRRO_EL0 points to.
   That layout is libpthread's own and not an interface, so each thread checks it. */
static pthread_key_t key;
uint64_t rat_key_offset;

/* Gives this thread its frame. The C calls of its system calls run on its own pthread stack, below
   here, which nothing returns to. */
static void adopt(struct frame *f) {
    char marker;
    f->c_stack = ((uint64_t)&marker - 4096) & ~15ull;
    if (pthread_setspecific(key, f) != 0 || rat_frame_here() != f) {
        fprintf(stderr, "shim: the thread's slot is not where the stubs look\n");
        exit(125);
    }
}

static void *run_thread(void *argument) {
    struct frame *f = argument;
    adopt(f);
    rat_resume(f);
}

/* clone, as the runtime's spawn calls it: the child goes on after the call, on the stack it was given. */
static int64_t spawn(const struct frame *parent) {
    static atomic_int threads = 1;
    if (parent->x[0] != 0x50f00) return -22;
    struct frame *f = malloc(sizeof *f);
    if (f == NULL) return -12;
    *f = *parent;
    f->sp = parent->x[1];
    pthread_attr_t detached;
    pthread_attr_init(&detached);
    pthread_attr_setdetachstate(&detached, PTHREAD_CREATE_DETACHED);
    pthread_t t;
    int e = pthread_create(&t, &detached, run_thread, f);
    pthread_attr_destroy(&detached);
    if (e != 0) { free(f); return -11; }
    return getpid() + atomic_fetch_add(&threads, 1);
}

/* futex, private: wait and wake. macOS doesn't say how many it woke. */
static int64_t futex(const uint64_t *x) {
    uint32_t *at = (uint32_t *)x[0], value = (uint32_t)x[2];
    if (x[1] == 128) {
        if (atomic_load((_Atomic uint32_t *)at) != value) return -11;
        const struct timespec *t = (const struct timespec *)x[3];
        int r;
        if (t == NULL) {
            r = os_sync_wait_on_address(at, value, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE);
        } else {
            uint64_t ns = (uint64_t)t->tv_sec > 1000000000ull
                ? UINT64_MAX / 2 : (uint64_t)t->tv_sec * 1000000000ull + t->tv_nsec;
            if (ns == 0) return -110;
            r = os_sync_wait_on_address_with_timeout(at, value, 4, OS_SYNC_WAIT_ON_ADDRESS_NONE,
                                                     OS_CLOCK_MACH_ABSOLUTE_TIME, ns);
        }
        if (r >= 0) return 0;
        return errno == ETIMEDOUT ? -110 : fail();
    }
    if (x[1] == 129) {
        if (value > 64) {
            os_sync_wake_by_address_all(at, 4, OS_SYNC_WAKE_BY_ADDRESS_NONE);
            return 0;
        }
        int64_t woken = 0;
        while (woken < value && os_sync_wake_by_address_any(at, 4, OS_SYNC_WAKE_BY_ADDRESS_NONE) == 0)
            woken++;
        return woken;
    }
    return -38;
}

static int64_t result(int64_t r) { return r < 0 ? fail() : r; }

static int64_t map(uint64_t *x) {
    int linux = (int)x[3], flags = 0;
    if (linux & 0x01) flags |= MAP_SHARED;
    if (linux & 0x02) flags |= MAP_PRIVATE;
    if (linux & 0x10) flags |= MAP_FIXED;
    if (linux & 0x20) flags |= MAP_ANON;
    if (linux & 0x4000) flags |= MAP_NORESERVE;
    void *p = mmap((void *)x[0], x[1], (int)x[2], flags, (int)x[4], (off_t)x[5]);
    return p == MAP_FAILED ? fail() : (int64_t)p;
}

/* Linux's pages have 4 KiB and this machine's 16. Only whole pages of 16 inside the range go. */
static int64_t unmap(uint64_t at, uint64_t length) {
    uint64_t page = getpagesize(), low = (at + page - 1) & -page, high = (at + length) & -page;
    return low < high ? result(munmap((void *)low, high - low)) : 0;
}

void rat_linux_call(struct frame *f) {
    uint64_t *x = f->x;
    int64_t r;
    switch (x[8]) {
    case RAT_MAC_SPAWN: r = rat_mac_spawn((const char *)x[0], (char *const *)x[1]); break;
    case RAT_MAC_WAIT: r = rat_mac_wait(x[0]); break;
    case 17: case 32: case 34: case 35: case 36: case 37: case 38: case 45:
    case 46: case 48: case 49: case 50: case 52: case 53: case 56: case 57:
    case 61: case 62: case 67: case 68: case 78: case 79: case 80: case 82:
    case 83: case 88: case 166: case 276: case 285: case 291: case 439:
        r = rat_fs_call(x); break;
    case 23: case 24: case 25: case 29: case 59: case 65: case 66: case 69:
    case 70: case 72: case 73: case 286: case 287:
        r = rat_io_call(x); break;
    case 198: case 199: case 200: case 201: case 202: case 203: case 204: case 205:
    case 206: case 207: case 208: case 209: case 210: case 211: case 212: case 242:
        r = rat_net_call(x); break;
    case 63: r = rat_read((int)x[0], (void *)x[1], x[2]); break;
    case 74: r = rat_signal_call(x); break;
    case 101: r = result(nanosleep((void *)x[0], (void *)x[1])); break;
    case 172: r = getpid(); break;
    case 173: r = getppid(); break;
    case 174: r = getuid(); break;
    case 175: r = geteuid(); break;
    case 176: r = getgid(); break;
    case 177: r = getegid(); break;
    case 278: { /* getrandom, including std's hash seeds */
        if (x[2] & ~3ull) { r = -22; break; }
        size_t n = x[1] < 256 ? x[1] : 256;
        r = getentropy((void *)x[0], n) == 0 ? (int64_t)n : fail();
        break;
    }
    case 64: {
        size_t n = x[2];
#ifdef PLANT_WRITE
        if (x[0] == 1 && n > 1) n -= 1, r = result(write(1, (void *)x[1], n)) + 1;
        else
#endif
        r = result(write((int)x[0], (void *)x[1], n));
        break;
    }
    case 93: pthread_exit(NULL); /* one thread's end; the program ends with exit_group */
    case 94: _exit((int)x[0]);
    case 98: r = futex(x); break;
    case 113: { /* clock_gettime: REALTIME and MONOTONIC */
        if (x[0] > 1) goto unknown;
        r = result(clock_gettime(x[0] ? CLOCK_MONOTONIC : CLOCK_REALTIME, (struct timespec *)x[1]));
        break;
    }
    case 124: sched_yield(); r = 0; break;
    case 220: r = spawn(f); break;
    case 134: /* rt_sigaction: the start code only ignores SIGPIPE */
        if (x[0] != 13) goto unknown;
        signal(SIGPIPE, SIG_IGN); r = 0; break;
    case 135: /* rt_sigprocmask with no such operation: the start code's probe of its stack */
        if (x[0] != 3) { r = rat_signal_call(x); break; }
        r = (char *)x[1] >= stack_low && (char *)x[1] < stack_low + STACK_REGION ? -22 : -14;
        break;
    case 163: /* getrlimit(RLIMIT_STACK) */
        if (x[0] != 3) goto unknown;
        ((uint64_t *)x[1])[0] = ((uint64_t *)x[1])[1] = STACK_LIMIT; r = 0; break;
    case 179: { /* sysinfo: the start code reads the total memory and swap */
        uint64_t memory = 0; size_t size = sizeof memory;
        sysctlbyname("hw.memsize", &memory, &size, NULL, 0);
        memset((void *)x[0], 0, 112);
        *(uint64_t *)(x[0] + 32) = memory;
        *(uint32_t *)(x[0] + 104) = 1;
        r = 0; break;
    }
    case 215: r = unmap(x[0], x[1]); break;
    case 216: { /* mremap, which may move: macOS has none, so a new mapping and a copy */
        if (x[3] != 1) goto unknown;
        void *p = mmap(NULL, x[2], PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
        if (p == MAP_FAILED) { r = fail(); break; }
        memcpy(p, (void *)x[0], x[1] < x[2] ? x[1] : x[2]);
        unmap(x[0], x[1]);
        r = (int64_t)p;
        break;
    }
    case 222: r = map(x); break;
    case 233: /* madvise: the huge page hints mean nothing here; DONTNEED must leave zeros */
        if (x[2] == 4) memset((void *)x[0], 0, x[1]);
        else if (x[2] != 14 && x[2] != 15) goto unknown;
        r = 0; break;
    default:
    unknown:
        fprintf(stderr, "shim: Linux system call %llu is not answered yet\n", x[8]);
        exit(125);
    }
    x[0] = (uint64_t)r;
}

/* Builds what Linux puts on a new stack: argc, argv, 0, envp, 0, auxv, then the strings and the path,
   and above them the room that the start code expects. */
int main(int argc, char **argv, char **envp) {
    stack_low = mmap(NULL, STACK_REGION, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (stack_low == MAP_FAILED) return 125;
    mprotect(stack_low, getpagesize(), PROT_NONE);
    int envc = 0;
    while (envp[envc]) envc++;
    size_t strings = strlen(argv[0]) + 1;
    for (int i = 0; i < argc; i++) strings += strlen(argv[i]) + 1;
    for (int i = 0; i < envc; i++) strings += strlen(envp[i]) + 1;
    char *s = stack_low + STACK_REGION - 16384 - strings;
    uint64_t words = 1 + argc + 1 + envc + 1 + 2;
    uint64_t *sp = (uint64_t *)(((uint64_t)s - 8 * words) & ~15ull), *w = sp;
    *w++ = argc;
    for (int i = 0; i < argc; i++) { *w++ = (uint64_t)s; s = stpcpy(s, argv[i]) + 1; }
    *w++ = 0;
    for (int i = 0; i < envc; i++) { *w++ = (uint64_t)s; s = stpcpy(s, envp[i]) + 1; }
    *w++ = 0; *w++ = 0; *w++ = 0;
    stpcpy(s, argv[0]);
    struct frame *first = calloc(1, sizeof *first);
    if (!first) return 125;
    if (pthread_key_create(&key, free) != 0) return 125;
    rat_key_offset = 8 * (uint64_t)key;
    adopt(first);
    rat_enter(sp, rat_entry);
}
