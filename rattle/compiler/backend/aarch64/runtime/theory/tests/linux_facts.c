// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// Tests on a running AArch64 Linux what `../specs/Linux.antt` asks of it. `gcc -O1 linux_facts.c -o
// linux_facts && ./linux_facts` exits with 1 if a fact doesn't hold.
//
// `resumes`: a system call changes `x0` and no other of `x1` to `x30` and `sp`. `forks`: the child of
// the runtime's `clone` has 0 in `x0`, its parent's `x1`, `x2`, `x4` and `x5`, and goes on after the
// `svc`. `HasClock`: the vDSO's clock comes back with `x19` to `x29` and `sp` as they were, the
// status in `w0`, and writes nothing more than a page below `sp`. `panics` and `overflows`: `udf` and
// `brk` end the process. That the model has no more than these is not something a test can see.

#define _GNU_SOURCE
#include <elf.h>
#include <fcntl.h>
#include <errno.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/auxv.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

static int failed;

static void fact(const char *name, int holds) {
    printf("%s %s\n", holds ? "ok   " : "FAILS", name);
    failed |= !holds;
}

// Loads x1..x28 from `in`, makes the call, and stores x0..x28 and sp in `out`.
void raw_call(uint64_t number, uint64_t a0, const uint64_t in[32], uint64_t out[32]);
asm(".text\n"
    "raw_call:\n"
    "  stp x29, x30, [sp, -112]!\n"
    "  stp x19, x20, [sp, 16]\n  stp x21, x22, [sp, 32]\n  stp x23, x24, [sp, 48]\n"
    "  stp x25, x26, [sp, 64]\n  stp x27, x28, [sp, 80]\n  str x3, [sp, 96]\n"
    "  mov x8, x0\n  mov x0, x1\n  mov x30, x2\n"
    "  ldp x1, x2, [x30, 8]\n  ldp x3, x4, [x30, 24]\n  ldp x5, x6, [x30, 40]\n"
    "  ldr x7, [x30, 56]\n  ldp x9, x10, [x30, 72]\n  ldp x11, x12, [x30, 88]\n"
    "  ldp x13, x14, [x30, 104]\n  ldp x15, x16, [x30, 120]\n  ldp x17, x18, [x30, 136]\n"
    "  ldp x19, x20, [x30, 152]\n  ldp x21, x22, [x30, 168]\n  ldp x23, x24, [x30, 184]\n"
    "  ldp x25, x26, [x30, 200]\n  ldp x27, x28, [x30, 216]\n"
    "  svc 0\n"
    "  ldr x30, [sp, 96]\n"
    "  stp x0, x1, [x30]\n  stp x2, x3, [x30, 16]\n  stp x4, x5, [x30, 32]\n"
    "  stp x6, x7, [x30, 48]\n  stp x8, x9, [x30, 64]\n  stp x10, x11, [x30, 80]\n"
    "  stp x12, x13, [x30, 96]\n  stp x14, x15, [x30, 112]\n  stp x16, x17, [x30, 128]\n"
    "  stp x18, x19, [x30, 144]\n  stp x20, x21, [x30, 160]\n  stp x22, x23, [x30, 176]\n"
    "  stp x24, x25, [x30, 192]\n  stp x26, x27, [x30, 208]\n  str x28, [x30, 224]\n"
    "  mov x0, sp\n  str x0, [x30, 232]\n"
    "  ldp x19, x20, [sp, 16]\n  ldp x21, x22, [sp, 32]\n  ldp x23, x24, [sp, 48]\n"
    "  ldp x25, x26, [sp, 64]\n  ldp x27, x28, [sp, 80]\n  ldp x29, x30, [sp], 112\n  ret\n");

static void keeps(const char *name, uint64_t number, uint64_t a0, uint64_t a1, uint64_t a2) {
    uint64_t in[32], out[32];
    for (int i = 0; i < 32; i++)
        in[i] = 0x1111000000000000u + i;
    in[1] = a1;
    in[2] = a2;
    raw_call(number, a0, in, out);
    int same = 1;
    for (int i = 1; i <= 28; i++)
        same &= out[i] == (i == 8 ? number : in[i]);
    fact(name, same && out[29] != 0);
}

// The child of `clone(0x50f00, stack)` writes what it has to `seen`, and exits.
long clone_call(void *stack, uint64_t *seen, volatile uint32_t *done);
asm("clone_call:\n"
    "  stp x1, x2, [sp, -16]!\n"
    "  mov x9, x1\n  mov x10, x2\n"
    "  mov x1, x0\n  movz x0, 0x0f00\n  movk x0, 5, lsl 16\n"
    "  mov x2, x9\n  movz x4, 0x4444\n  movz x5, 0x5555\n  mov x3, 0\n"
    "  mov x8, 220\n"
    "  svc 0\n"
    "  cbnz x0, 1f\n"
    "  stp x1, x2, [x9]\n  stp x4, x5, [x9, 16]\n  mov x11, sp\n  str x11, [x9, 32]\n"
    "  mov w11, 1\n  stlr w11, [x10]\n"
    "  mov x0, 0\n  mov x8, 93\n  svc 0\n"
    "1:add sp, sp, 16\n  ret\n");

static void forks(void) {
    size_t size = 1 << 20;
    char *region = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    uint64_t *seen = (uint64_t *)region;
    volatile uint32_t done = 0;
    char *stack = region + size;
    long child = clone_call(stack, seen, &done);
    while (child > 0 && !__atomic_load_n(&done, __ATOMIC_ACQUIRE))
        sched_yield();
    fact("forks: the child goes on after the svc with 0 in x0", child > 0 && done == 1);
    fact("forks: the child has its parent's x1, x2, x4 and x5",
         seen[0] == (uint64_t)stack && seen[1] == (uint64_t)seen && seen[2] == 0x4444
             && seen[3] == 0x5555);
    fact("forks: the child's sp is the stack given", seen[4] == (uint64_t)stack);
}

static void *vdso_symbol(const char *wanted) {
    const char *base = (const char *)getauxval(AT_SYSINFO_EHDR);
    const Elf64_Ehdr *header = (const Elf64_Ehdr *)base;
    const Elf64_Shdr *sections = (const Elf64_Shdr *)(base + header->e_shoff);
    for (int i = 0; i < header->e_shnum; i++) {
        if (sections[i].sh_type != SHT_DYNSYM)
            continue;
        const Elf64_Sym *symbols = (const Elf64_Sym *)(base + sections[i].sh_offset);
        const char *names = base + sections[sections[i].sh_link].sh_offset;
        for (size_t k = 0; k < sections[i].sh_size / sizeof *symbols; k++)
            if (strcmp(names + symbols[k].st_name, wanted) == 0)
                return (void *)(base + symbols[k].st_value);
    }
    return 0;
}

// `Vdso-valid` of `model/a64-linux`: the offset of each function of the vDSO is a multiple of 4.
static void vdso_aligned(void) {
    const char *base = (const char *)getauxval(AT_SYSINFO_EHDR);
    const Elf64_Ehdr *header = (const Elf64_Ehdr *)base;
    const Elf64_Shdr *sections = (const Elf64_Shdr *)(base + header->e_shoff);
    int functions = 0, aligned = 1;
    for (int i = 0; i < header->e_shnum; i++) {
        if (sections[i].sh_type != SHT_DYNSYM)
            continue;
        const Elf64_Sym *symbols = (const Elf64_Sym *)(base + sections[i].sh_offset);
        for (size_t k = 0; k < sections[i].sh_size / sizeof *symbols; k++)
            if (ELF64_ST_TYPE(symbols[k].st_info) == STT_FUNC) {
                functions++;
                aligned &= symbols[k].st_value % 4 == 0;
            }
    }
    fact("vDSO: each function symbol is at a multiple of 4", functions > 0 && aligned);
}

// Calls `function(id, buffer)` with `sp` at `top`, with a mark in each of x19 to x28, and stores
// x19 to x28, x29, sp and w0 in `out`.
void clock_call(void *function, long id, void *buffer, void *top, uint64_t out[13]);
asm("clock_call:\n"
    "  stp x29, x30, [sp, -112]!\n  mov x29, sp\n"
    "  stp x19, x20, [sp, 16]\n  stp x21, x22, [sp, 32]\n  stp x23, x24, [sp, 48]\n"
    "  stp x25, x26, [sp, 64]\n  stp x27, x28, [sp, 80]\n  str x4, [sp, 96]\n"
    "  mov x9, x0\n  mov x0, x1\n  mov x1, x2\n  mov x10, sp\n  mov sp, x3\n"
    "  str x10, [sp, -16]!\n"
    "  mov x19, 19\n  mov x20, 20\n  mov x21, 21\n  mov x22, 22\n  mov x23, 23\n"
    "  mov x24, 24\n  mov x25, 25\n  mov x26, 26\n  mov x27, 27\n  mov x28, 28\n  mov x29, 29\n"
    "  blr x9\n"
    "  ldr x10, [sp]\n  ldr x11, [x10, 96]\n"
    "  stp x19, x20, [x11]\n  stp x21, x22, [x11, 16]\n  stp x23, x24, [x11, 32]\n"
    "  stp x25, x26, [x11, 48]\n  stp x27, x28, [x11, 64]\n"
    "  mov x12, sp\n  stp x29, x12, [x11, 80]\n  sxtw x0, w0\n  str x0, [x11, 96]\n"
    "  add x10, x10, 0\n  mov sp, x10\n"
    "  ldp x19, x20, [sp, 16]\n  ldp x21, x22, [sp, 32]\n  ldp x23, x24, [sp, 48]\n"
    "  ldp x25, x26, [sp, 64]\n  ldp x27, x28, [sp, 80]\n  ldp x29, x30, [sp], 112\n  ret\n");

static void clock_facts(void) {
    void *function = vdso_symbol("__kernel_clock_gettime");
    fact("the vDSO has __kernel_clock_gettime", function != 0);
    if (!function)
        return;
    fact("HasClock: the entry is a multiple of 4, as `blr` needs", (uintptr_t)function % 4 == 0);
    size_t size = 16 * 4096;
    unsigned char *stack = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    unsigned char *top = stack + size;
    int kept = 1, inside = 1;
    // Clocks 0 to 23, and the unknown ones up to 23 give -EINVAL (`clock_service` takes them too).
    for (long id = 0; id <= 23; id++) {
        uint64_t out[13], buffer[2] = {0, 0};
        memset(stack, 0xa5, size);
        clock_call(function, id, buffer, top, out);
        for (int i = 0; i < 10; i++)
            kept &= out[i] == (uint64_t)(19 + i);
        kept &= out[10] == 29;
        // `sp` is where the call left it: the word pushed there is 16 below `top`.
        kept &= out[11] == (uint64_t)(top - 16);
        kept &= (int64_t)out[12] <= 0;
        for (unsigned char *at = stack; at < top - 16 - 4096; at++)
            inside &= *at == 0xa5;
    }
    fact("HasClock: x19 to x29 and sp are kept, and w0 has the status", kept);
    fact("HasClock: nothing is written more than a page below sp", inside);
}

// `model/a64-linux` leaves no page out at the top of user space: the page at 2^48 - 4096 can be
// mapped, a call reads into its last byte, and no range goes past 2^48.
static void top_page(void) {
    uint64_t top = 1ull << 48;
    char *page = (char *)(top - 4096);
    void *got = mmap(page, 4096, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    fact("top page: a range that ends at 2^48 is mapped", got == page);
    if (got != page)
        return;
    int fd = open("/dev/zero", O_RDONLY);
    fact("top page: read into the last byte", read(fd, page + 4095, 1) == 1);
    fact("top page: a buffer past 2^48 is refused", read(fd, page + 4095, 2) == -1 && errno == EFAULT);
    fact("top page: unmapped with a range that ends at 2^48", munmap(page, 4096) == 0);
    fact("top page: a range across 2^48 is not mapped",
         mmap(page, 8192, PROT_READ, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0) == MAP_FAILED);
    close(fd);
}

// `model/a64-linux` puts the vDSO where `mmap` finds room, below the stack. `local` is on the stack.
static void vdso_place(void) {
    int local = 0;
    uintptr_t vdso = getauxval(AT_SYSINFO_EHDR);
    fact("vDSO: at a multiple of the page size", vdso != 0 && vdso % sysconf(_SC_PAGESIZE) == 0);
    fact("vDSO: below the stack", vdso < (uintptr_t)&local);
}

static int signal_of(void (*run)(void)) {
    pid_t child = fork();
    if (child == 0) {
        run();
        _exit(0);
    }
    int status = 0;
    waitpid(child, &status, 0);
    return WIFSIGNALED(status) ? WTERMSIG(status) : 0;
}

static void undefined(void) { asm volatile("udf 0"); }
static void breakpoint(void) { asm volatile("brk 0"); }

// The kernel starts a process with `argc` at `sp`, and `argv` next to it.
int main(int argc, char **argv) {
    (void)argc;
    fact("CanStart: `sp` is a multiple of 16 at the start", ((uintptr_t)argv - 8) % 16 == 0);
    keeps("resumes: sched_yield (124) changes x0 alone", 124, 0, 0, 0);
    keeps("resumes: getpid (172) changes x0 alone", 172, 0, 0, 0);
    uint32_t word = 0;
    keeps("resumes: futex wake (98) changes x0 alone", 98, (uint64_t)&word, 129, 1);
    forks();
    clock_facts();
    fact("panics: udf ends the process", signal_of(undefined) == SIGILL);
    fact("overflows: brk ends the process", signal_of(breakpoint) == SIGTRAP);
    top_page();
    vdso_place();
    vdso_aligned();
    return failed;
}
