// SPDX-License-Identifier: Apache-2.0
/* Measures what each call that the Mac layer answers does to registers and stacks.
   It is linked as the image of a compiled program is, and enters the gate through the
   same stub (probe.s). Its own setup and printing call libSystem directly.

   For every case, in several rounds with different fills:
     - all registers but x16, x17 and x18 get known values and are compared after the call
     - the program's stack is painted for 64 KiB on both sides of its stack pointer. Stack
       arguments lie at the pointer and above it
     - the host stack is painted below where the gate starts it, so the deepest byte that
       changed gives the depth
   With FRAMES_ROOM set, a forked copy also repeats the call on a stack that ends at a page
   without access, to find the least room in which it still gives its answer.

   It prints one line of tab-separated fields for each case, and frames.py reads them. */
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <netinet/in.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

typedef uint64_t u64;
typedef unsigned __int128 u128;
#define PTR(p) ((u64)(uintptr_t)(p))
#define LENGTH(a) (sizeof(a) / sizeof *(a))

struct state { u64 x[31], sp, nzcv, fpcr, fpsr, pad; u128 q[32]; };
struct shot { struct state before, after; };
enum { BLOCK = 1 << 17, HALF = BLOCK / 2 };
struct block { struct shot *shot; u64 leave, pad[6]; unsigned char stack[BLOCK - 64]; };
struct native { u64 x[11], sp; u128 q[8]; u64 count; }; /* x19 to x29 */
_Static_assert(sizeof(struct state) == 800 && __builtin_offsetof(struct state, q) == 288, "probe.s");
_Static_assert(sizeof(struct block) == BLOCK, "probe.s");
_Static_assert(__builtin_offsetof(struct native, count) == 224, "probe.s");

extern void probe(struct block *);
extern u64 rat_key_offset;
struct native native;

static _Noreturn void stop(const char *what) {
    fflush(stdout);
    fprintf(stderr, "guest: %s (errno %d)\n", what, errno);
    _exit(2);
}
static int64_t must(const char *what, int64_t r) { if (r < 0) stop(what); return r; }

/* A plain call through the gate, for setup that the layer has to know of. */
static __attribute__((noinline)) int64_t ask(u64 n, u64 a, u64 b, u64 c, u64 d, u64 e, u64 f) {
    register u64 x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c;
    register u64 x3 __asm__("x3") = d, x4 __asm__("x4") = e, x5 __asm__("x5") = f;
    register u64 x8 __asm__("x8") = n;
    __asm__ volatile(
        "mrs x16, TPIDRRO_EL0\n and x16, x16, #0xfffffffffffffff8\n"
        "adrp x17, _rat_key_offset@PAGE\n ldr x17, [x17, _rat_key_offset@PAGEOFF]\n"
        "ldr x16, [x16, x17]\n str x0, [x16]\n adr x17, 1f\n str x17, [x16, #152]\n"
        "b _rat_gate\n1:"
        : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x8)
        : "x16", "x17", "cc", "memory");
    return (int64_t)x0;
}

/* This thread's frame, and where its C calls start: gate.s loads that from offset 672. */
static u64 *c_stack(void) {
    u64 slots;
    __asm__("mrs %0, TPIDRRO_EL0" : "=r"(slots));
    return (u64 *)(*(u64 *)((slots & ~7ull) + rat_key_offset) + 672);
}

/* A round and the next have opposite bits everywhere, so no byte that a call writes can
   look like the paint in both. */
static u64 paint(u64 at, unsigned round) {
    u64 z = (at + round / 2 + 1) * 0x9e3779b97f4a7c15ull;
    z = (z ^ z >> 30) * 0xbf58476d1ce4e5b9ull;
    return (z ^ z >> 27) ^ (round & 1 ? ~0ull : 0);
}
static void fill(u64 low, u64 high, unsigned round) {
    for (u64 at = low; at < high; at += 8) *(volatile u64 *)at = paint(at, round);
}
/* The first byte that changed, or `high`. */
static u64 first_change(u64 low, u64 high, unsigned round) {
    for (u64 at = low; at < high; at += 8) {
        u64 other = *(volatile u64 *)at ^ paint(at, round);
        if (other) return at + __builtin_ctzll(other) / 8;
    }
    return high;
}

static struct block *new_block(struct shot *shot) {
    char *p = mmap(NULL, 2 * BLOCK, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (p == MAP_FAILED) stop("map a block");
    struct block *b = (void *)((PTR(p) + BLOCK - 1) & -(u64)BLOCK);
    b->shot = shot;
    return b;
}

/* A thread that starts on `b` records its registers and then runs `entry` on a stack of its own. */
static void enter_at(struct block *b, void (*entry)(void)) {
    enum { SIZE = 1 << 20 };
    char *p = mmap(NULL, SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (p == MAP_FAILED) stop("map a stack");
    u64 *frame = (u64 *)(p + SIZE - 176); /* what probe leaves by. x30 is its second word */
    frame[1] = PTR(entry);
    b->leave = PTR(frame);
}

/* The registers that a call changed: x0 to x30 and then the four after them, and v0 to v31. */
struct changed { u64 x, v; };
enum { SP = 31, NZCV, FPCR, FPSR };
static void compare(struct changed *c, const struct state *a, const struct state *b) {
    for (int i = 1; i <= 30; ++i)
        if (i < 16 || i > 18) c->x |= (u64)(a->x[i] != b->x[i]) << i;
    c->x |= (u64)(a->sp != b->sp) << SP | (u64)(a->nzcv != b->nzcv) << NZCV |
            (u64)(a->fpcr != b->fpcr) << FPCR | (u64)(a->fpsr != b->fpsr) << FPSR;
    for (int i = 0; i < 32; ++i) c->v |= (u64)(a->q[i] != b->q[i]) << i;
}
static void put_changed(struct changed c, char vector) {
    static const char *const others[] = {"sp", "nzcv", "fpcr", "fpsr"};
    if (!c.x && !c.v) { printf("\tkept"); return; }
    char before = '\t';
    for (int i = 0; i <= FPSR; ++i) {
        if (!(c.x >> i & 1)) continue;
        if (i < SP) printf("%cx%d", before, i); else printf("%c%s", before, others[i - SP]);
        before = ' ';
    }
    for (int i = 0; i < 32; ++i)
        if (c.v >> i & 1) { printf("%c%c%d", before, vector, i); before = ' '; }
}

struct test {
    const char *call, *name;
    u64 number;
    int64_t low, high;           /* the answers to expect */
    void (^setup)(u64 *x);
    int (^after)(int64_t r);     /* whether its effect is right. May be absent */
};
struct seen {
    int64_t reply;
    int wrong;                   /* the answer or the effect */
    struct changed registers, native;
    u64 watched;                 /* times that a watching gate reported */
    long below, arguments;       /* bytes of the program's stack: deepest below sp, first above it */
    long above;                  /* first byte of the host stack above the start of the call */
    long least, most;            /* depth of the host stack */
};

static int first_free;                 /* descriptors from here on belong to one case */
static struct shot shot, child_shot;
static struct block *block, *child_block;
static struct changed child_registers;
static long child_below, child_arguments;
static int child_ran;
static _Atomic int child_in, child_go, all_done;
static u64 host_low, host_top;         /* of this thread's own stack */
enum { WATCH = 1 << 20, ABOVE = 1 << 14, ROUNDS = 8 };
static unsigned char above[ABOVE];

static void find_host_stack(void) {
    host_top = PTR(pthread_get_stackaddr_np(pthread_self()));
    host_low = host_top - pthread_get_stacksize_np(pthread_self());
    if (*c_stack() <= host_low || *c_stack() >= host_top) stop("the C calls don't start on this thread's stack");
}

static void set_registers(struct state *s, u64 sp, unsigned round) {
    u64 flip = round & 1 ? ~0ull : 0, seed = round / 2;
    for (unsigned i = 0; i < 31; ++i) s->x[i] = (0x0101010101010101ull * (seed * 32 + i)) ^ flip;
    for (unsigned i = 0; i < 32; ++i)
        s->q[i] = (u128)paint(2 * i + 1, round) << 64 | paint(2 * i, round);
    s->sp = sp;
    s->nzcv = (round & 1 ? 5ull : 10ull) << 28;
    s->fpcr = round & 1 ? 3 << 22 : 0;      /* round toward zero, or to the nearest */
    s->fpsr = round & 1 ? 0x0800009f : 0; /* all of the cumulative bits, or none */
}

static void clean_up(void) {
    /* Through the gate, since the layer keeps a list of open folders. */
    for (int fd = first_free; fd < first_free + 24; ++fd) ask(57, (u64)fd, 0, 0, 0, 0, 0);
}

/* One round of one case. `room` 0 leaves the host stack where the layer has it. */
static void once(const struct test *t, unsigned round, struct seen *seen, u64 start) {
    struct state *before = &shot.before, *after = &shot.after;
    u64 x[6] = {0}, sp = PTR(block) + HALF, *slot = c_stack(), own = *slot;
    t->setup(x);
    set_registers(before, sp, round);
    memcpy(before->x, x, sizeof x);
    before->x[8] = t->number;
    fill(PTR(block->stack), PTR(block) + BLOCK, round);
    u64 low = 0, high = 0;
    if (start) *slot = start;
    else {
        low = host_top - own + WATCH > host_top - host_low ? host_low : own - WATCH;
        high = host_top - own > ABOVE ? own + ABOVE : host_top;
        fill(low, own, round);
        memcpy(above, (void *)own, high - own);
    }
    native.count = 0;
    probe(block);
    *slot = own;
    struct native got = native;
    if (!start) {
        long depth = (long)(own - first_change(low, own, round));
        if (depth < seen->least) seen->least = depth;
        if (depth > seen->most) seen->most = depth;
        for (u64 i = 0; i < high - own; ++i)
            if (((unsigned char *)own)[i] != above[i]) { seen->above = (long)i; break; }
    }
    long below = (long)(sp - first_change(PTR(block->stack), sp, round));
    if (below > seen->below) seen->below = below;
    u64 changed = first_change(sp, PTR(block) + BLOCK, round);
    if (changed != PTR(block) + BLOCK && (seen->arguments < 0 || (long)(changed - sp) < seen->arguments))
        seen->arguments = (long)(changed - sp);
    compare(&seen->registers, before, after);
    if (got.count) {
        seen->watched += got.count;
        struct changed *c = &seen->native;
        c->x |= (u64)(got.x[0] != PTR(slot) - 672) << 19; /* where the gate has the frame */
        for (int i = 1; i < 11; ++i) c->x |= (u64)(got.x[i] != before->x[19 + i]) << (19 + i);
        for (int i = 0; i < 8; ++i) c->v |= (u64)((u64)got.q[i] != (u64)before->q[8 + i]) << (8 + i);
        c->x |= (u64)(got.sp != (start ? start : own)) << SP;
    }
    int64_t r = (int64_t)after->x[0];
    seen->reply = r;
    if (r < t->low || r > t->high || (t->after && !t->after(r))) seen->wrong = 1;
    clean_up();
}

/* The least room for the C calls, each try in a copy of this process. */
static u64 floor_of_room;
static void too_deep(int signal) { (void)signal; _exit(3); }
/* Darwin doesn't hand this on to a forked copy, and a fault would then end it with a crash report. */
static void use_other_stack(void) {
    static char other[1 << 16];
    stack_t alternate = {.ss_sp = other, .ss_size = sizeof other};
    if (sigaltstack(&alternate, NULL)) stop("set a stack for signals");
}
static void prepare_room(void) {
    enum { SIZE = 1 << 20 };
    size_t page = (size_t)getpagesize();
    char *p = mmap(NULL, page + SIZE, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (p == MAP_FAILED || mprotect(p + page, SIZE, PROT_READ | PROT_WRITE)) stop("map a guarded stack");
    floor_of_room = PTR(p) + page;
    struct sigaction action = {.sa_handler = too_deep, .sa_flags = SA_ONSTACK};
    if (sigaction(SIGSEGV, &action, NULL) || sigaction(SIGBUS, &action, NULL))
        stop("catch a fault");
}
static int works(const struct test *t, u64 room) {
    fflush(stdout);
    pid_t pid = fork();
    if (pid < 0) stop("fork");
    if (!pid) {
        struct seen seen = {.arguments = -1, .above = -1};
        alarm(60);
        use_other_stack();
        once(t, 0, &seen, floor_of_room + room);
        _exit(seen.wrong || seen.registers.x || seen.registers.v || seen.arguments >= 0 || seen.below ? 4 : 0);
    }
    int status;
    while (waitpid(pid, &status, 0) < 0) if (errno != EINTR) stop("wait for a copy");
    return WIFEXITED(status) && WEXITSTATUS(status) == 0;
}
static long least_room(const struct test *t, u64 written) {
    u64 low, high = (written + 15) & ~15ull;
    if (works(t, high)) {
        if (!high) return 0;
        if (!works(t, high - 16)) return (long)high;
        low = 0, high -= 16;
        if (works(t, 0)) return 0;
    } else {
        do { low = high; high += 8192; if (high > WATCH / 2) return -1; } while (!works(t, high));
    }
    while (high - low > 16) {
        u64 middle = (low + high) / 2 & ~15ull;
        if (works(t, middle)) high = middle; else low = middle;
    }
    return (long)high;
}

static const char *mode;
static int find_room;
static void or_none(long n) { if (n < 0) printf("\t-"); else printf("\t%ld", n); }

static void run(struct test t) {
    struct seen seen = {.least = LONG_MAX, .arguments = -1, .above = -1};
    child_ran = 0;
    child_registers = (struct changed){0, 0};
    for (unsigned round = 0; round < ROUNDS; ++round) once(&t, round, &seen, 0);
    long room = find_room ? least_room(&t, (u64)seen.most) : -1;
    printf("%s\t%llu\t%s\t%s\t%lld\t%s", mode, t.number, t.call, t.name, seen.reply,
           seen.wrong ? "UNEXPECTED" : "expected");
    put_changed(seen.registers, 'v');
    printf("\t%ld", seen.below);
    or_none(seen.arguments);
    or_none(seen.above);
    if (seen.watched) put_changed(seen.native, 'd'); else printf("\t-");
    printf("\t%ld\t%ld", seen.least, seen.most);
    or_none(room);
    printf("\n");
    if (child_ran) {
        printf("%s\t%llu\t%s\t%s\t0\texpected", mode, t.number, t.call, "in the new thread");
        put_changed(child_registers, 'v');
        printf("\t%ld", child_below);
        or_none(child_arguments);
        printf("\t-\t-\t-\t-\t-\n");
    }
    fflush(stdout);
}

/* What the cases work on. */
static int file, folder;
static unsigned char bytes[8192];
static u64 out[64];
static const char *const arguments[] = {"true", NULL};
enum { HERE = -100, NONBLOCK = 04000, CLOEXEC = 02000000 };
#define AT ((u64)(uint32_t)HERE)

struct lock { int16_t type, whence; int32_t pad; int64_t start, len; int32_t pid, tail; };
struct time { int64_t sec, part; };
struct vector { u64 base, len; };
struct poll { int fd; short events, revents; };
struct name { uint16_t family; char path[14]; };
struct inet { uint16_t family, port; uint32_t address; u64 zero; };
struct event { uint32_t events, pad; u64 data; };
static struct lock lock;
static struct time moment[2];
static struct vector vectors[2];
static struct poll polled;
static struct name name;
static struct inet inet;
static struct event event, events[4];
static uint32_t length, word;
static u64 mask, message[7];

static int open_new(const char *path) { return (int)must(path, open(path, O_RDWR | O_CREAT, 0644)); }
static int open_file(void) { return open_new("file"); }
static int open_folder(void) { return (int)must("open a folder", open(".", O_RDONLY | O_DIRECTORY)); }
/* A pipe with `n` bytes in it. */
static int *new_pipe(size_t n) {
    static int p[2];
    must("make a pipe", pipe(p));
    fcntl(p[0], F_SETFL, O_NONBLOCK);
    if (n) must("fill a pipe", write(p[1], bytes, n));
    return p;
}
static int *new_pair(int kind, size_t n) {
    static int p[2];
    must("make a pair", socketpair(AF_UNIX, kind, 0, p));
    fcntl(p[0], F_SETFL, O_NONBLOCK);
    if (n) must("fill a socket", write(p[1], bytes, n));
    return p;
}
static int new_socket(int family, int kind) { return (int)must("make a socket", socket(family, kind, 0)); }
static int listen_path(void) {
    int fd = new_socket(AF_UNIX, SOCK_STREAM);
    struct sockaddr_un a = {.sun_family = AF_UNIX, .sun_path = "listener"};
    unlink("listener");
    must("bind a path", bind(fd, (struct sockaddr *)&a, sizeof a));
    must("listen", listen(fd, 4));
    name = (struct name){1, "listener"};
    return fd;
}
/* On this machine only, at a port that the system picks. */
static int listen_inet(int kind) {
    int fd = new_socket(AF_INET, kind);
    struct sockaddr_in a = {.sin_len = sizeof a, .sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t n = sizeof a;
    must("bind an address", bind(fd, (struct sockaddr *)&a, n));
    if (kind == SOCK_STREAM) must("listen", listen(fd, 4));
    must("get a port", getsockname(fd, (struct sockaddr *)&a, &n));
    inet = (struct inet){2, a.sin_port, a.sin_addr.s_addr, 0};
    return fd;
}
static void connect_path(void) {
    struct sockaddr_un a = {.sun_family = AF_UNIX, .sun_path = "listener"};
    must("connect", connect(new_socket(AF_UNIX, SOCK_STREAM), (struct sockaddr *)&a, sizeof a));
}
static void connect_inet(void) {
    struct sockaddr_in a = {.sin_len = sizeof a, .sin_family = AF_INET, .sin_port = inet.port,
                            .sin_addr.s_addr = inet.address};
    must("connect", connect(new_socket(AF_INET, SOCK_STREAM), (struct sockaddr *)&a, sizeof a));
}
/* An epoll set, which the layer has to know of, and one that waits for input at `fd`. */
static int new_set(void) { return (int)must("make an epoll set", ask(20, 0, 0, 0, 0, 0, 0)); }
static int new_watch(int fd) {
    int set = new_set();
    event = (struct event){1, 0, 5};
    must("watch a socket", ask(21, (u64)set, 1, (u64)fd, PTR(&event), 0, 0));
    return set;
}
static u64 new_memory(size_t size) { return (u64)must("map", ask(222, 0, size, 3, 0x22, ~0ull, 0)); }
static int release(u64 at, size_t size) { return ask(215, at, size, 0, 0, 0, 0) == 0; }
static u64 mapped, main_stack;

/* Starts a thread through the gate. It comes back in probe, on `b`. */
static void start_thread(struct block *b, void (*entry)(void)) {
    /* The new thread uses `block` and `shot` at once, so this call has its own. */
    static struct shot unused, own;
    struct block *from = new_block(&own);
    b->shot = &unused;
    enter_at(b, entry);
    set_registers(&own.before, PTR(from) + HALF, 0);
    own.before.x[0] = 0x50f00;
    own.before.x[1] = PTR(b) + HALF;
    own.before.x[8] = 220;
    probe(from);
    must("start a thread", (int64_t)own.after.x[0]);
}

static void child_entry(void) {
    child_in = 1;
    while (!child_go) usleep(100);
    ask(93, 0, 0, 0, 0, 0, 0);
}
static int check_child(void) {
    while (!child_in) usleep(100);
    struct state expected = shot.before;
    u64 sp = expected.sp = PTR(child_block) + HALF;
    child_ran = 1;
    compare(&child_registers, &expected, &child_shot.after);
    child_below = (long)(sp - first_change(PTR(child_block->stack), sp, 0));
    u64 changed = first_change(sp, PTR(child_block) + BLOCK, 0);
    child_arguments = changed == PTR(child_block) + BLOCK ? -1 : (long)(changed - sp);
    int zero = child_shot.after.x[0] == 0;
    child_go = 1;
    return zero;
}

#define X(i, value) x[i] = (u64)(value)
/* FD stands for two arguments, so it has to be expanded before they are told apart. */
#define RUN(...) RUN_(__VA_ARGS__)
#define CHECK(...) CHECK_(__VA_ARGS__)
#define RUN_(call, number, name, low, high, ...) \
    run((struct test){call, name, number, low, high, ^(u64 *x) { (void)x; __VA_ARGS__ }, NULL})
#define CHECK_(call, number, name, low, high, effect, ...) \
    run((struct test){call, name, number, low, high, ^(u64 *x) { (void)x; __VA_ARGS__ }, \
                      ^(int64_t r) { (void)r; return (int)(effect); }})
#define FD first_free, first_free + 23

static void files(void) {
    RUN("getcwd", 17, "a path", 2, 4096, X(0, bytes); X(1, 4096););
    RUN("getcwd", 17, "no room", -34, -34, X(0, bytes); X(1, 1););
    RUN("flock", 32, "take and hold", 0, 0, X(0, open_file()); X(1, 2););
    RUN("flock", 32, "held by another", -11, -11, flock(open_file(), LOCK_EX); X(0, open_file()); X(1, 6););
    RUN("mkdirat", 34, "a new folder", 0, 0, rmdir("made"); X(0, AT); X(1, "made"); X(2, 0755););
    RUN("mkdirat", 34, "it exists", -17, -17, X(0, AT); X(1, "folder"); X(2, 0755););
    RUN("unlinkat", 35, "a file", 0, 0, close(open_new("gone")); X(0, AT); X(1, "gone"););
    RUN("unlinkat", 35, "a folder", 0, 0, mkdir("made", 0755); X(0, AT); X(1, "made"); X(2, 0x200););
    RUN("unlinkat", 35, "it is missing", -2, -2, X(0, AT); X(1, "missing"););
    RUN("symlinkat", 36, "a new link", 0, 0, unlink("soft"); X(0, "file"); X(1, AT); X(2, "soft"););
    RUN("linkat", 37, "a new link", 0, 0, unlink("hard"); X(0, AT); X(1, "file"); X(2, AT); X(3, "hard"););
    RUN("renameat", 38, "a file", 0, 0, close(open_new("old")); X(0, AT); X(1, "old"); X(2, AT); X(3, "new"););
    RUN("renameat", 38, "it is missing", -2, -2, X(0, AT); X(1, "missing"); X(2, AT); X(3, "new"););
    RUN("truncate", 45, "a file", 0, 0, close(open_new("cut")); X(0, "cut"); X(1, 9000););
    RUN("ftruncate", 46, "a file", 0, 0, X(0, open_new("cut")); X(1, 5000););
    RUN("faccessat", 48, "a file", 0, 0, X(0, AT); X(1, "file"); X(2, 4););
    RUN("faccessat", 48, "it is missing", -2, -2, X(0, AT); X(1, "missing"); X(2, 0););
    RUN("chdir", 49, "this folder", 0, 0, X(0, "."););
    RUN("chdir", 49, "it is missing", -2, -2, X(0, "missing"););
    RUN("fchdir", 50, "this folder", 0, 0, X(0, folder););
    RUN("fchmod", 52, "a file", 0, 0, X(0, file); X(1, 0644););
    RUN("fchmodat", 53, "a file", 0, 0, X(0, AT); X(1, "file"); X(2, 0644););
    RUN("fchownat", 54, "a file, owner and group kept", 0, 0,
        X(0, AT); X(1, "file"); X(2, -1); X(3, -1););
    RUN("fchown", 55, "a file, owner and group kept", 0, 0, X(0, file); X(1, -1); X(2, -1););
    RUN("openat", 56, "a file", FD, X(0, AT); X(1, "file"); X(2, CLOEXEC););
    /* openat, fcntl and ioctl take their last argument on the host stack. */
    CHECK("openat", 56, "a new file and its mode", FD,
          ({ struct stat s; !fstat((int)r, &s) && (s.st_mode & 07777) == 0640; }),
          unlink("made file"); X(0, AT); X(1, "made file"); X(2, 0302); X(3, 0640););
    RUN("openat", 56, "it is missing", -2, -2, X(0, AT); X(1, "missing"););
    RUN("close", 57, "a file", 0, 0, X(0, open_file()););
    RUN("close", 57, "a listed folder", 0, 0, int fd = open_folder();
        ask(61, (u64)fd, PTR(bytes), sizeof bytes, 0, 0, 0); X(0, fd););
    RUN("close", 57, "a bad descriptor", -9, -9, X(0, 1000););
    RUN("getdents64", 61, "a folder", 24, sizeof bytes, X(0, open_folder()); X(1, bytes); X(2, sizeof bytes););
    RUN("getdents64", 61, "its end", 0, 0, int fd = open_folder();
        while (ask(61, (u64)fd, PTR(bytes), sizeof bytes, 0, 0, 0) > 0) {} X(0, fd); X(1, bytes); X(2, sizeof bytes););
    RUN("getdents64", 61, "a file", -20, -20, X(0, file); X(1, bytes); X(2, sizeof bytes););
    RUN("lseek", 62, "a file", 5, 5, X(0, file); X(1, 5););
    RUN("lseek", 62, "a listed folder", 0, 0, int fd = open_folder();
        ask(61, (u64)fd, PTR(bytes), sizeof bytes, 0, 0, 0); X(0, fd););
    RUN("lseek", 62, "a pipe", -29, -29, X(0, new_pipe(0)[0]););
    RUN("pread", 67, "a file", 64, 64, X(0, file); X(1, bytes); X(2, 64); X(3, 8););
    RUN("pwrite", 68, "a file", 64, 64, X(0, file); X(1, bytes); X(2, 64); X(3, 8););
    RUN("readlinkat", 78, "a link", 4, 4, X(0, AT); X(1, "link"); X(2, bytes); X(3, 64););
    RUN("readlinkat", 78, "a file", -22, -22, X(0, AT); X(1, "file"); X(2, bytes); X(3, 64););
    RUN("newfstatat", 79, "a file", 0, 0, X(0, AT); X(1, "file"); X(2, out););
    RUN("newfstatat", 79, "it is missing", -2, -2, X(0, AT); X(1, "missing"); X(2, out););
    RUN("fstat", 80, "a file", 0, 0, X(0, file); X(1, out););
    RUN("fstat", 80, "a bad descriptor", -9, -9, X(0, 1000); X(1, out););
    RUN("fsync", 82, "a file", 0, 0, X(0, file););
    RUN("fdatasync", 83, "a file", 0, 0, X(0, file););
    RUN("utimensat", 88, "a path", 0, 0, moment[0] = moment[1] = (struct time){1000, 5};
        X(0, AT); X(1, "file"); X(2, moment););
    RUN("utimensat", 88, "a descriptor", 0, 0, X(0, file););
    RUN("umask", 166, "the same mask", 022, 022, X(0, 022););
    RUN("renameat2", 276, "it exists", -17, -17, close(open_new("old")); X(0, AT); X(1, "old"); X(2, AT);
        X(3, "file"); X(4, 1););
    RUN("renameat2", 276, "swap two", 0, 0, close(open_new("old")); close(open_new("new")); X(0, AT);
        X(1, "old"); X(2, AT); X(3, "new"); X(4, 2););
    RUN("copy_file_range", 285, "always refused", -38, -38, X(0, file); X(2, file); X(4, 1););
    RUN("statx", 291, "a file", 0, 0, X(0, AT); X(1, "file"); X(3, 0xfff); X(4, out););
    RUN("faccessat2", 439, "a file", 0, 0, X(0, AT); X(1, "file"); X(2, 4); X(3, 0x200););
}

static void transfers(void) {
    RUN("dup", 23, "a file", FD, X(0, file););
    RUN("dup", 23, "a folder", FD, X(0, folder););
    RUN("dup", 23, "a bad descriptor", -9, -9, X(0, 1000););
    RUN("dup3", 24, "a file", first_free + 9, first_free + 9, X(0, file); X(1, first_free + 9););
    RUN("dup3", 24, "a folder, closed on exec", first_free + 9, first_free + 9, X(0, folder);
        X(1, first_free + 9); X(2, CLOEXEC););
    RUN("fcntl", 25, "duplicate from a number on", first_free + 9, first_free + 9, X(0, file); X(2, first_free + 9););
    RUN("fcntl", 25, "duplicate, closed on exec", first_free + 9, first_free + 9, X(0, file); X(1, 1030);
        X(2, first_free + 9););
    RUN("fcntl", 25, "get close on exec", 0, 0, X(0, open_file()); X(1, 1););
    CHECK("fcntl", 25, "set close on exec", 0, 0, fcntl(first_free, F_GETFD) == FD_CLOEXEC,
          X(0, open_file()); X(1, 2); X(2, 1););
    RUN("fcntl", 25, "get the flags", 0400002, 0400002, X(0, open_file()); X(1, 3););
    CHECK("fcntl", 25, "set the flags", 0, 0, fcntl(first_free, F_GETFL) & O_NONBLOCK,
          X(0, open_file()); X(1, 4); X(2, NONBLOCK););
    RUN("fcntl", 25, "ask for a lock", 0, 0, lock = (struct lock){.type = 1, .len = 1}; X(0, open_file()); X(1, 5);
        X(2, &lock););
    RUN("fcntl", 25, "take a lock", 0, 0, lock = (struct lock){.type = 1, .len = 1}; X(0, open_file()); X(1, 6);
        X(2, &lock););
    RUN("fcntl", 25, "take a lock of the open file", 0, 0, lock = (struct lock){.type = 1, .len = 1};
        X(0, open_file()); X(1, 37); X(2, &lock););
    CHECK("ioctl", 29, "count what waits", 0, 0, word == 7, word = 0; X(0, new_pipe(7)[0]); X(1, 0x541b); X(2, &word););
    RUN("ioctl", 29, "don't block", 0, 0, word = 1; X(0, new_pipe(0)[0]); X(1, 0x5421); X(2, &word););
    RUN("ioctl", 29, "the window of a file", -25, -25, X(0, file); X(1, 0x5413); X(2, out););
    RUN("pipe2", 59, "a pipe", 0, 0, X(0, out););
    RUN("pipe2", 59, "with both flags", 0, 0, X(0, out); X(1, NONBLOCK | CLOEXEC););
    RUN("read", 63, "a file", 64, 64, lseek(file, 0, SEEK_SET); X(0, file); X(1, bytes); X(2, 64););
    RUN("read", 63, "a pipe", 7, 7, X(0, new_pipe(7)[0]); X(1, bytes); X(2, 64););
    RUN("read", 63, "an empty pipe", -11, -11, X(0, new_pipe(0)[0]); X(1, bytes); X(2, 64););
    RUN("read", 63, "a signal", 128, 128, mask = 1ull << 9; int64_t fd = must("subscribe", ask(74, ~0ull, PTR(&mask),
        8, 0x80000, 0, 0)); kill(getpid(), SIGUSR1); X(0, fd); X(1, bytes); X(2, 128););
    RUN("read", 63, "a bad descriptor", -9, -9, X(0, 1000); X(1, bytes); X(2, 4096););
    RUN("write", 64, "a file", 64, 64, lseek(file, 0, SEEK_SET); X(0, file); X(1, bytes); X(2, 64););
    RUN("write", 64, "a pipe", 7, 7, X(0, new_pipe(0)[1]); X(1, bytes); X(2, 7););
    RUN("write", 64, "a pipe that nobody reads", -32, -32, int *p = new_pipe(0); close(p[0]); X(0, p[1]); X(1, bytes);
        X(2, 7););
#define VECTORS vectors[0] = (struct vector){PTR(bytes), 3}; vectors[1] = (struct vector){PTR(bytes + 64), 4}
    RUN("readv", 65, "a pipe", 7, 7, VECTORS; X(0, new_pipe(7)[0]); X(1, vectors); X(2, 2););
    RUN("readv", 65, "no vectors", 0, 0, X(0, file); X(1, vectors););
    RUN("writev", 66, "a pipe", 7, 7, VECTORS; X(0, new_pipe(0)[1]); X(1, vectors); X(2, 2););
    RUN("preadv", 69, "a file", 7, 7, VECTORS; X(0, file); X(1, vectors); X(2, 2); X(3, 8););
    RUN("pwritev", 70, "a file", 7, 7, VECTORS; X(0, file); X(1, vectors); X(2, 2); X(3, 8););
    RUN("preadv2", 286, "a file", 7, 7, VECTORS; X(0, file); X(1, vectors); X(2, 2); X(3, 8););
    RUN("pwritev2", 287, "a file", 7, 7, VECTORS; X(0, file); X(1, vectors); X(2, 2); X(3, 8););
    RUN("pselect6", 72, "a pipe is ready", 1, 1, int fd = new_pipe(7)[0]; mask = 1ull << fd; X(0, fd + 1);
        X(1, &mask););
    RUN("pselect6", 72, "a time passes", 0, 0, int fd = new_pipe(0)[0]; mask = 1ull << fd;
        moment[0] = (struct time){0, 1000000}; X(0, fd + 1); X(1, &mask); X(4, moment););
    RUN("ppoll", 73, "a pipe is ready", 1, 1, polled = (struct poll){new_pipe(7)[0], 1, 0}; X(0, &polled); X(1, 1););
    RUN("ppoll", 73, "a time passes", 0, 0, polled = (struct poll){new_pipe(0)[0], 1, 0};
        moment[0] = (struct time){0, 1000000}; X(0, &polled); X(1, 1); X(2, moment););
    RUN("signalfd4", 74, "one signal", FD, mask = 1ull << 9; X(0, -1); X(1, &mask); X(2, 8); X(3, 0x80000););
}

static void sockets(void) {
    RUN("socket", 198, "local", FD, X(0, 1); X(1, 1););
    RUN("socket", 198, "IPv4 with both flags", FD, X(0, 2); X(1, 1 | 0x80800););
    RUN("socket", 198, "an unknown family", -97, -97, X(0, 40); X(1, 1););
    RUN("socketpair", 199, "local", 0, 0, X(0, 1); X(1, 1); X(3, out););
    RUN("bind", 200, "a path", 0, 0, unlink("bound"); name = (struct name){1, "bound"};
        X(0, new_socket(AF_UNIX, SOCK_STREAM)); X(1, &name); X(2, 8););
    RUN("bind", 200, "an IPv4 address", 0, 0, inet = (struct inet){2, 0, htonl(INADDR_LOOPBACK), 0};
        X(0, new_socket(AF_INET, SOCK_STREAM)); X(1, &inet); X(2, 16););
    RUN("listen", 201, "a path", 0, 0, X(0, listen_path()); X(1, 4););
    RUN("accept", 202, "a local peer", FD, int fd = listen_path(); connect_path(); length = 128; X(0, fd);
        X(1, bytes); X(2, &length););
    RUN("accept", 202, "an IPv4 peer", FD, int fd = listen_inet(SOCK_STREAM); connect_inet(); length = 128; X(0, fd);
        X(1, bytes); X(2, &length););
    RUN("accept4", 242, "with both flags", FD, int fd = listen_path(); connect_path(); X(0, fd); X(3, 0x80800););
    RUN("connect", 203, "a path", 0, 0, listen_path(); X(0, new_socket(AF_UNIX, SOCK_STREAM)); X(1, &name); X(2, 11););
    RUN("connect", 203, "an IPv4 address", 0, 0, listen_inet(SOCK_STREAM); X(0, new_socket(AF_INET, SOCK_STREAM));
        X(1, &inet); X(2, 16););
    RUN("connect", 203, "nobody listens", -111, -111, close(listen_inet(SOCK_STREAM));
        X(0, new_socket(AF_INET, SOCK_STREAM)); X(1, &inet); X(2, 16););
    RUN("getsockname", 204, "a path", 0, 0, length = 128; X(0, listen_path()); X(1, bytes); X(2, &length););
    RUN("getsockname", 204, "a file", -88, -88, length = 128; X(0, file); X(1, bytes); X(2, &length););
    RUN("getpeername", 205, "a pair", 0, 0, length = 128; X(0, new_pair(SOCK_STREAM, 0)[0]); X(1, bytes); X(2, &length););
    RUN("sendto", 206, "a pair", 7, 7, X(0, new_pair(SOCK_STREAM, 0)[1]); X(1, bytes); X(2, 7););
    RUN("sendto", 206, "an IPv4 address", 7, 7, listen_inet(SOCK_DGRAM); X(0, new_socket(AF_INET, SOCK_DGRAM));
        X(1, bytes); X(2, 7); X(4, &inet); X(5, 16););
    RUN("recvfrom", 207, "a pair", 7, 7, X(0, new_pair(SOCK_STREAM, 7)[0]); X(1, bytes); X(2, 64););
    RUN("recvfrom", 207, "nothing waits", -11, -11, length = 128; X(0, new_pair(SOCK_DGRAM, 0)[0]); X(1, bytes);
        X(2, 64); X(4, out); X(5, &length););
#define OPTION(level, option, size) X(1, level); X(2, option); X(3, out); X(4, size)
    RUN("setsockopt", 208, "a switch", 0, 0, out[0] = 1; X(0, new_socket(AF_INET, SOCK_STREAM)); OPTION(1, 9, 4););
    RUN("setsockopt", 208, "a time", 0, 0, out[0] = 1; out[1] = 5; X(0, new_socket(AF_INET, SOCK_STREAM));
        OPTION(1, 20, 16););
    RUN("setsockopt", 208, "a byte", 0, 0, out[0] = 1; X(0, new_socket(AF_INET, SOCK_DGRAM)); OPTION(0, 34, 4););
#undef OPTION
#define OPTION(level, option, size) length = size; X(1, level); X(2, option); X(3, out); X(4, &length)
    RUN("getsockopt", 209, "a kind", 0, 0, X(0, new_socket(AF_INET, SOCK_STREAM)); OPTION(1, 3, 4););
    RUN("getsockopt", 209, "a time", 0, 0, X(0, new_socket(AF_INET, SOCK_STREAM)); OPTION(1, 20, 16););
    RUN("getsockopt", 209, "the last error", 0, 0, X(0, new_socket(AF_INET, SOCK_STREAM)); OPTION(1, 4, 4););
    RUN("shutdown", 210, "a pair", 0, 0, X(0, new_pair(SOCK_STREAM, 0)[0]); X(1, 1););
#define MESSAGE VECTORS; memset(message, 0, sizeof message); message[2] = PTR(vectors); message[3] = 2
    RUN("sendmsg", 211, "a pair", 7, 7, MESSAGE; X(0, new_pair(SOCK_STREAM, 0)[1]); X(1, message););
    RUN("sendmsg", 211, "an IPv4 address", 7, 7, MESSAGE; listen_inet(SOCK_DGRAM); message[0] = PTR(&inet);
        message[1] = 16; X(0, new_socket(AF_INET, SOCK_DGRAM)); X(1, message););
    RUN("recvmsg", 212, "a pair", 7, 7, MESSAGE; X(0, new_pair(SOCK_STREAM, 7)[0]); X(1, message););
    RUN("epoll_create1", 20, "closed on exec", FD, X(0, CLOEXEC););
    RUN("epoll_create1", 20, "an unknown flag", -22, -22, X(0, 1););
    RUN("epoll_ctl", 21, "add a socket", 0, 0, event = (struct event){1, 0, 5}; X(0, new_set()); X(1, 1);
        X(2, new_pair(SOCK_STREAM, 0)[0]); X(3, &event););
    RUN("epoll_ctl", 21, "add it again", -17, -17, int fd = new_pair(SOCK_STREAM, 0)[0]; X(0, new_watch(fd)); X(1, 1);
        X(2, fd); X(3, &event););
    RUN("epoll_ctl", 21, "change it", 0, 0, int fd = new_pair(SOCK_STREAM, 0)[0]; X(0, new_watch(fd)); X(1, 3);
        X(2, fd); X(3, &event););
    RUN("epoll_ctl", 21, "remove it", 0, 0, int fd = new_pair(SOCK_STREAM, 0)[0]; X(0, new_watch(fd)); X(1, 2);
        X(2, fd););
    RUN("epoll_ctl", 21, "a file", -1, -1, X(0, new_set()); X(1, 1); X(2, file); X(3, &event););
    CHECK("epoll_pwait", 22, "a socket is ready", 1, 1, events[0].events == 1 && events[0].data == 5,
          memset(events, 0, sizeof events); X(0, new_watch(new_pair(SOCK_STREAM, 7)[0])); X(1, events); X(2, 4););
    RUN("epoll_pwait", 22, "a time passes", 0, 0, X(0, new_watch(new_pair(SOCK_STREAM, 0)[0])); X(1, events); X(2, 4);
        X(3, 1););
    RUN("epoll_pwait", 22, "a file", -22, -22, X(0, file); X(1, events); X(2, 4););
}

static void processes(void) {
    CHECK("getpid", 172, "this process", 1, INT_MAX, r == getpid(), );
    CHECK("getppid", 173, "its parent", 1, INT_MAX, r == getppid(), );
    RUN("getuid", 174, "the user", getuid(), getuid(), );
    RUN("geteuid", 175, "the user", geteuid(), geteuid(), );
    RUN("getgid", 176, "the group", getgid(), getgid(), );
    RUN("getegid", 177, "the group", getegid(), getegid(), );
    RUN("futex", 98, "wait for another value", -11, -11, word = 0; X(0, &word); X(1, 128); X(2, 1););
    RUN("futex", 98, "wait for a time", -110, -110, word = 0; moment[0] = (struct time){0, 1000000}; X(0, &word);
        X(1, 128); X(3, moment););
    RUN("futex", 98, "wake one of none", 0, 0, X(0, &word); X(1, 129); X(2, 1););
    RUN("futex", 98, "wake all of none", 0, 0, X(0, &word); X(1, 129); X(2, INT_MAX););
    RUN("nanosleep", 101, "a moment", 0, 0, moment[0] = (struct time){0, 1000}; X(0, moment););
    RUN("nanosleep", 101, "a wrong time", -22, -22, moment[0] = (struct time){0, -1}; X(0, moment););
    RUN("clock_gettime", 113, "the time of day", 0, 0, X(0, 0); X(1, out););
    RUN("clock_gettime", 113, "the steady clock", 0, 0, X(0, 1); X(1, out););
    RUN("sched_getaffinity", 123, "this process", 8, 64, X(1, sizeof out); X(2, out););
    RUN("sched_yield", 124, "", 0, 0, );
    RUN("rt_sigaction", 134, "ignore SIGPIPE", 0, 0, X(0, 13););
    RUN("rt_sigprocmask", 135, "block one signal", 0, 0, mask = 1ull << 9; X(1, &mask); X(3, 8););
    RUN("rt_sigprocmask", 135, "the start code's probe", -22, -22, X(0, 3); X(1, main_stack););
    RUN("getrlimit", 163, "the stack", 0, 0, X(0, 3); X(1, out););
    RUN("sysinfo", 179, "the memory", 0, 0, X(0, out););
    RUN("getrandom", 278, "32 bytes", 32, 32, X(0, bytes); X(1, 32););
    RUN("getrandom", 278, "more than 256 bytes", 256, 256, X(0, bytes); X(1, 4096););

    RUN("munmap", 215, "whole pages", 0, 0, X(0, new_memory(65536)); X(1, 65536););
    RUN("munmap", 215, "an odd address", -22, -22, X(0, 1); X(1, 65536););
    CHECK("mremap", 216, "a larger range", 1, LLONG_MAX, release((u64)r, 131072), X(0, new_memory(65536)); X(1, 65536);
          X(2, 131072); X(3, 1););
    CHECK("mmap", 222, "new memory", 1, LLONG_MAX, release((u64)r, 65536), X(1, 65536); X(2, 3); X(3, 0x22); X(4, -1););
    CHECK("mmap", 222, "over a page", 1, LLONG_MAX, release(mapped, 65536), mapped = new_memory(65536);
          X(0, mapped + 16384); X(1, 16384); X(2, 3); X(3, 0x32); X(4, -1););
    CHECK("mmap", 222, "a file", 1, LLONG_MAX, release((u64)r, 16384), X(1, 16384); X(2, 1); X(3, 2); X(4, file););
    CHECK("madvise", 233, "discard whole pages", 0, 0, release(mapped, 65536), mapped = new_memory(65536); X(0, mapped);
          X(1, 65536); X(2, 4););
    CHECK("madvise", 233, "discard part of a page", 0, 0, release(mapped, 65536), mapped = new_memory(65536);
          X(0, mapped + 4096); X(1, 4096); X(2, 4););
    RUN("madvise", 233, "discard what isn't its own", -12, -12, X(0, PTR(block)); X(1, 16384); X(2, 4););

    CHECK("clone", 220, "a new thread", 1, INT_MAX, check_child(), child_in = child_go = 0;
          child_block = new_block(&child_shot); enter_at(child_block, child_entry);
          fill(PTR(child_block->stack), PTR(child_block) + BLOCK, 0);
          X(0, 0x50f00); X(1, PTR(child_block) + HALF););
    RUN("clone", 220, "other flags", -22, -22, );
    CHECK("darwin spawn", 0xf001, "a program", 1, INT_MAX, waitpid((pid_t)r, NULL, 0) == r, X(0, "/usr/bin/true");
          X(1, arguments););
    RUN("darwin spawn", 0xf001, "it is missing", -2, -2, X(0, "/missing"); X(1, arguments););
    RUN("darwin wait", 0xf002, "it ended", 0, 0, X(0, must("spawn", ask(0xf001, PTR("/usr/bin/true"), PTR(arguments),
        0, 0, 0, 0))););
    RUN("darwin wait", 0xf002, "no such child", -10, -10, X(0, getpid()););
}

static void all(void) {
    find_host_stack();
    printf("%s\tstack\t%llu\t%llu\n", mode, host_top - host_low, *c_stack() - host_low);
    files();
    transfers();
    sockets();
    processes();
}

static void thread_entry(void) {
    all();
    all_done = 1;
    ask(93, 0, 0, 0, 0, 0, 0);
}

__attribute__((noreturn)) void begin(void) {
    must("ignore SIGPIPE", ask(134, 13, 0, 0, 0, 0, 0));
    signal(SIGUSR1, SIG_IGN); /* a subscription sees it all the same */
    file = open_file();
    for (unsigned i = 0; i < sizeof bytes; ++i) bytes[i] = (unsigned char)i;
    must("write a file", write(file, bytes, 4096));
    must("make a folder", mkdir("folder", 0755));
    must("make a link", symlink("file", "link"));
    folder = open_folder();
    first_free = dup(0);
    close(first_free);
    block = new_block(&shot);
    main_stack = PTR(__builtin_frame_address(0));

    find_room = getenv("FRAMES_ROOM") != NULL;
    if (find_room) prepare_room();
    mode = "main";
    all();
    /* The same on a thread that the layer starts, whose stack is smaller. */
    mode = "thread", find_room = 0;
    start_thread(new_block(NULL), thread_entry);
    while (!all_done) usleep(1000);
    puts("done");
    fflush(stdout);
    _exit(0);
}
const u64 rat_entry = (u64)begin;
