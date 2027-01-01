// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
// Modified for the ARM64 port to translate additional Darwin calls and errors.

/* Answers the Linux system calls of one program with libSystem's. An experimental subset.
   Other calls stop with a diagnostic. No theorem covers it. */
#include <errno.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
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

/* Arm may move a plain load or store across a system call, unless the kernel's path orders it, which
   no interface promises. So each change of the address space has a full barrier on both sides, and a
   new thread one before it. macos/observe/barriers.py finds them in the linked file. */
#define ORDER() atomic_thread_fence(memory_order_seq_cst)

static void *map_ordered(void *at, size_t length, int prot, int flags, int fd, off_t offset) {
    ORDER();
    void *p = mmap(at, length, prot, flags, fd, offset);
    ORDER();
    return p;
}

static int unmap_ordered(void *at, size_t length) {
    ORDER();
    int r = munmap(at, length);
    ORDER();
    return r;
}

#include "linux-error.h"
#include "fs.h"
#include "io.h"
#include "net.h"
#include "signals.h"
#include "process.h"
#include "placed.h"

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
    ORDER();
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

/* Only private anonymous guest memory may be discarded. Serialize address
   changes with the ownership check. A guest page is always 4 KiB, even if it
   shares a host page with bytes outside the request. */
static pthread_mutex_t memory_lock = PTHREAD_MUTEX_INITIALIZER;
struct guest_range {
    uint64_t low, high;
    int prot;
    struct guest_range *next;
};
static struct guest_range *ranges;

static int guest_end(uint64_t at, uint64_t length, uint64_t *end) {
    if ((at & 4095) || length > UINT64_MAX - at || at + length > UINT64_MAX - 4095) return 0;
    *end = (at + length + 4095) & ~4095ull;
    return 1;
}

/* A range that loses its middle becomes two. `spare` is the room for the second, which the caller
   gets before it changes anything, so that no call half succeeds. */
static struct guest_range *spare_range(void) { return malloc(sizeof(struct guest_range)); }

static void forget(uint64_t low, uint64_t high, struct guest_range *spare) {
    struct guest_range **link = &ranges;
    while (*link) {
        struct guest_range *r = *link;
        if (r->low < high && low < r->high) {
            if (r->low < low) {
                if (high < r->high) {
                    /* Ranges never overlap, so only one can reach over both ends. */
                    *spare = (struct guest_range){high, r->high, r->prot, r->next};
                    r->next = spare;
                    spare = NULL;
                }
                r->high = low;
            } else if (high < r->high) {
                r->low = high;
            } else {
                *link = r->next;
                free(r);
                continue;
            }
        }
        link = &r->next;
    }
    free(spare);
}

static int64_t map(uint64_t *x) {
    int linux = (int)x[3], flags = 0;
    if (linux & 0x01) flags |= MAP_SHARED;
    if (linux & 0x02) flags |= MAP_PRIVATE;
    if (linux & 0x10) flags |= MAP_FIXED;
    if (linux & 0x20) flags |= MAP_ANON;
    if (linux & 0x4000) flags |= MAP_NORESERVE;
    uint64_t page = getpagesize();
    if (!x[1] || x[1] > UINT64_MAX - page ||
        ((flags & MAP_FIXED) && ((x[0] & (page - 1)) || x[0] > UINT64_MAX - x[1] - page)))
        return -22;
    int tracks = (flags & MAP_PRIVATE) && (flags & MAP_ANON);
    struct guest_range *r = tracks ? spare_range() : NULL;
    struct guest_range *spare = flags & MAP_FIXED ? spare_range() : NULL;
    if ((tracks && !r) || ((flags & MAP_FIXED) && !spare)) {
        free(r);
        free(spare);
        return -12;
    }
    void *p = map_ordered((void *)x[0], x[1], (int)x[2], flags, (int)x[4], (off_t)x[5]);
    if (p == MAP_FAILED) {
        int64_t failure = fail();
        free(r);
        free(spare);
        return failure;
    }
    uint64_t low = (uint64_t)p, high;
    if (flags & MAP_FIXED) forget(low, (low + x[1] + page - 1) & -page, spare);
    /* What macOS chose is checked before the guest gets it. A fixed address was checked above. */
    if ((!(flags & MAP_FIXED) && !placed(low, x[1], page)) || (tracks && !guest_end(low, x[1], &high))) {
        free(r);
        unmap_ordered(p, x[1]);
        return -12;
    }
    if (tracks) {
        *r = (struct guest_range){low, high, (int)x[2], ranges};
        ranges = r;
    }
    return (int64_t)p;
}

static int tracked(uint64_t low, uint64_t high) {
    struct guest_range *r = ranges;
    while (r && (low >= r->high || r->low >= high)) r = r->next;
    return low < high && r != NULL;
}

/* Whether the host page holds tracked guest pages inside the range and none outside it. */
static int emptied(uint64_t host, uint64_t page, uint64_t at, uint64_t end) {
    return tracked(at > host ? at : host, end < host + page ? end : host + page)
        && !tracked(host, at) && !tracked(end, host + page);
}

/* Linux's pages have 4 KiB and this machine's 16. A host page that is only partly inside the range
   goes with the last guest page in it, or each thread's stack would leave one behind. */
static int64_t unmap(uint64_t at, uint64_t length) {
    uint64_t end, page = getpagesize();
    if (!length || !guest_end(at, length, &end) || end > UINT64_MAX - page) return -22;
    struct guest_range *spare = spare_range();
    if (!spare) return -12;
    uint64_t low = at & -page, high = (end + page - 1) & -page;
    if (low < at && !emptied(low, page, at, end)) low += page;
    if (low < high && end < high && !emptied(high - page, page, at, end)) high -= page;
    if (low < high && unmap_ordered((void *)low, high - low) != 0) {
        int64_t failure = fail();
        free(spare);
        return failure;
    }
    forget(at, end, spare);
    return 0;
}

/* On older kernels and for 4 KiB edges, copy from untouched zero pages. Mach
   checks write access and can copy whole pages lazily. Never replace the
   destination mapping or raise its protections to implement advice. */
static int64_t copy_zeros(uint64_t low, uint64_t high) {
    if (low >= high) return 0;
    size_t chunk = high - low;
    if (chunk > (64u << 20)) chunk = 64u << 20;
    void *zeros = map_ordered(NULL, chunk, PROT_READ, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (zeros == MAP_FAILED) return fail();
    kern_return_t rc = KERN_SUCCESS;
    while (low < high) {
        size_t n = high - low < chunk ? high - low : chunk;
        rc = mach_vm_copy(mach_task_self(), (mach_vm_address_t)zeros, n, low);
        if (rc != KERN_SUCCESS) break;
        low += n;
    }
    unmap_ordered(zeros, chunk);
    if (rc == KERN_PROTECTION_FAILURE) return -13;
    return rc == KERN_SUCCESS ? 0 : -12;
}

static int64_t discard(uint64_t at, uint64_t length) {
    uint64_t end;
    if (!guest_end(at, length, &end)) return -22;
    if (!length) return 0;
    struct guest_range *r = ranges;
    while (r && (at < r->low || end > r->high)) r = r->next;
    if (!r) return -12;
    if (!(r->prot & PROT_WRITE)) return -13;
    uint64_t page = getpagesize(), low = (at + page - 1) & -page, high = end & -page;
    if (low >= high) return copy_zeros(at, end);
    int64_t status = 0;
#ifdef MADV_ZERO
    if (madvise((void *)low, high - low, MADV_ZERO) != 0) {
        if (errno != EINVAL && errno != ENOTSUP && errno != ENOSYS) return fail();
        status = copy_zeros(low, high);
    }
#else
    status = copy_zeros(low, high);
#endif
    if (!status) status = copy_zeros(at, low);
    return status ? status : copy_zeros(high, end);
}

#ifdef RAT_CONTAIN
#include "contain.h"
#endif

void rat_linux_call(struct frame *f) {
    uint64_t *x = f->x;
    int64_t r;
#ifdef RAT_CONTAIN
    keep_message(x);
#endif
    switch (x[8]) {
    case RAT_MAC_SPAWN: r = rat_mac_spawn((const char *)x[0], (char *const *)x[1]); break;
    case RAT_MAC_WAIT: r = rat_mac_wait(x[0]); break;
    case 17: case 32: case 34: case 35: case 36: case 37: case 38: case 45:
    case 46: case 48: case 49: case 50: case 52: case 53: case 54: case 55: case 56: case 57:
    case 61: case 62: case 67: case 68: case 78: case 79: case 80: case 82:
    case 83: case 88: case 166: case 276: case 285: case 291: case 439:
        r = rat_fs_call(x); break;
    case 23: case 24: case 25: case 29: case 59: case 65: case 66: case 69:
    case 70: case 72: case 73: case 286: case 287:
        r = rat_io_call(x); break;
    case 198: case 199: case 200: case 201: case 202: case 203: case 204: case 205:
    case 206: case 207: case 208: case 209: case 210: case 211: case 212: case 242:
        r = rat_net_call(x); break;
    case 20: case 21: case 22: r = rat_epoll_call(x); break;
    case 63: r = rat_read((int)x[0], (void *)x[1], x[2]); break;
    case 74: r = rat_signal_call(x); break;
    case 101: r = result(nanosleep((void *)x[0], (void *)x[1])); break;
    case 278: { /* getrandom, including std's hash seeds */
        if (x[2] & ~3ull) { r = -22; break; }
        size_t n = x[1] < 256 ? x[1] : 256;
        r = getentropy((void *)x[0], n) == 0 ? (int64_t)n : fail();
        break;
    }
    case 64: {
        size_t n = rat_count(x[2]);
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
    case 123: { /* sched_getaffinity: report online CPUs for this process */
        if (x[0] && x[0] != (uint64_t)getpid()) { r = -3; break; }
        if (!x[2]) { r = -14; break; }
        long count = sysconf(_SC_NPROCESSORS_ONLN);
        if (count < 1) count = 1;
        size_t bytes = ((size_t)count + 63) / 64 * 8;
        if (x[1] < bytes || x[1] % 8) { r = -22; break; }
        unsigned char *mask = (void *)x[2];
        memset(mask, 0, bytes);
        for (long i = 0; i < count; ++i) mask[i / 8] |= 1u << (i % 8);
        r = (int64_t)bytes;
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
    case 215: case 216: case 222: case 233: {
        if (x[8] == 216 && x[3] != 1) goto unknown;
        if (x[8] == 233 && x[2] != 4 && x[2] != 14 && x[2] != 15) goto unknown;
        pthread_mutex_lock(&memory_lock);
        if (x[8] == 215) r = unmap(x[0], x[1]);
        else if (x[8] == 222) r = map(x);
        else if (x[8] == 233) r = x[2] == 4 ? discard(x[0], x[1]) : 0;
        else { /* mremap, which may move: a new mapping and a copy */
            r = map((uint64_t[]){0, x[2], PROT_READ | PROT_WRITE, 0x22, UINT64_MAX, 0});
            if (r >= 0) {
                memcpy((void *)r, (void *)x[0], x[1] < x[2] ? x[1] : x[2]);
                unmap(x[0], x[1]);
            }
        }
        pthread_mutex_unlock(&memory_lock);
        break;
    }
    default:
    unknown:
        fprintf(stderr, "shim: Linux system call %llu is not answered yet\n", x[8]);
        exit(125);
    }
    x[0] = (uint64_t)r;
}

#ifdef RAT_LIBRARY
#include "library.h"
#else
/* Builds what Linux puts on a new stack: argc, argv, 0, envp, 0, auxv, then the strings and the path,
   and above them the room that the start code expects. */
int main(int argc, char **argv, char **envp) {
    stack_low = map_ordered(NULL, STACK_REGION, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1,
                            0);
    if (stack_low == MAP_FAILED || !placed((uint64_t)stack_low, STACK_REGION, getpagesize()))
        return 125;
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
#endif
