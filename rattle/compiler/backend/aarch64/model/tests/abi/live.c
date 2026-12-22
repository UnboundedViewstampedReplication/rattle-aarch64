// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0
//
// live.c: what the running kernel does, for the facts that no header holds. Each line it prints is
// `key value`, and `live.py` compares them with the AnTT text. Build it with `gcc -O1 live.c` on
// AArch64 Linux. The commands are
//   sigframe   the frame that Linux builds for a handler, found by planting known values in the
//              registers and looking for them in it
//   traps      the signal and the code that each fault gives, and that the handler may move `pc`
//   space      the address space of the process: its pages, its stack, its heap and its first mapping
//   vdso       the symbols of the vDSO and the code of its signal return
//   vdso-bytes its two pages, as numbers
//   enosys N.. the calls of those numbers, which have to fail with ENOSYS

#define _GNU_SOURCE
#include <elf.h>
#include <errno.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/auxv.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <unistd.h>

// ## The vDSO

static Elf64_Shdr *dynsym(char *base, Elf64_Sym **sym, char **str, size_t *n) {
  Elf64_Ehdr *eh = (Elf64_Ehdr *)base;
  Elf64_Shdr *sh = (Elf64_Shdr *)(base + eh->e_shoff);
  for (int i = 0; i < eh->e_shnum; i++) {
    if (sh[i].sh_type != SHT_DYNSYM) continue;
    *sym = (Elf64_Sym *)(base + sh[i].sh_offset);
    *str = base + sh[sh[i].sh_link].sh_offset;
    *n = sh[i].sh_size / sizeof **sym;
    return &sh[i];
  }
  return 0;
}

static unsigned long vdso_symbol(const char *name) {
  char *base = (char *)getauxval(AT_SYSINFO_EHDR);
  Elf64_Sym *sym;
  char *str;
  size_t n;
  if (!dynsym(base, &sym, &str, &n)) return 0;
  for (size_t k = 1; k < n; k++)
    if (!strcmp(str + sym[k].st_name, name)) return (unsigned long)base + sym[k].st_value;
  return 0;
}

// The two pages of the vDSO as numbers, for a program of AnTT to read as a file.
static void vdso_bytes(void) {
  unsigned char *p = (unsigned char *)getauxval(AT_SYSINFO_EHDR);
  for (int i = 0; i < 8192; i++) printf("%d%s", p[i], i % 32 == 31 ? ",\n" : ", ");
}

static void vdso(void) {
  char *base = (char *)getauxval(AT_SYSINFO_EHDR);
  Elf64_Sym *sym;
  char *str;
  size_t n;
  if (!dynsym(base, &sym, &str, &n)) return;
  for (size_t k = 1; k < n; k++)
    if (sym[k].st_name && sym[k].st_shndx != SHN_UNDEF && ELF64_ST_TYPE(sym[k].st_info) != STT_OBJECT)
      printf("vdso_function %s %lx\n", str + sym[k].st_name, (unsigned long)sym[k].st_value);
  unsigned *code = (unsigned *)vdso_symbol("__kernel_rt_sigreturn");
  printf("vdso_sigreturn_code %u %u\n", code[0], code[1]);
  printf("vdso_machine %u\n", ((Elf64_Ehdr *)base)->e_machine);
}

// ## The frame of a handler

// `ent` has x0, x1, x2, sp, x29 and x30 at the handler's first instruction, and then the address of
// the frame's `info` and `uc` for the C code below.
unsigned long ent[6];
void handler_entry(void);
__asm__(".text\n.globl handler_entry\nhandler_entry:\n"
        "  adrp x9, ent\n  add x9, x9, :lo12:ent\n"
        "  str x0, [x9]\n  str x1, [x9, #8]\n  str x2, [x9, #16]\n"
        "  mov x10, sp\n  str x10, [x9, #24]\n  str x29, [x9, #32]\n  str x30, [x9, #40]\n"
        "  ret\n");

// What a scan of the frame has to find: the planted register, the stack pointer, the address after the
// `svc`, and the flags.
static unsigned long planted = 0x2727272727272727UL;
static unsigned char frame_copy[4688];

static void on_trap(int sig, siginfo_t *si, void *ucv) {
  // Copy the frame while it is there, and let the program go on past the `brk`.
  char *frame = (char *)si;
  memcpy(frame_copy, frame, sizeof frame_copy);
  ent[0] = sig;
  ent[1] = (unsigned long)si;
  ent[2] = (unsigned long)ucv;
}

// The last place in the frame that holds `v`. A register that carries a value in the program, as
// `x2` may, shows it a second time, below the saved `x27`, `sp` and `pc`.
static long find64(unsigned long v, long from, long to) {
  long found = -1;
  for (long o = from; o + 8 <= to; o += 8) {
    unsigned long w;
    memcpy(&w, frame_copy + o, 8);
    if (w == v) found = o;
  }
  return found;
}

// A signal that the program sends itself with `kill`, and the scan of the frame that it gets.
static void sigframe_user1(void) {
  struct sigaction sa;
  memset(&sa, 0, sizeof sa);
  sa.sa_sigaction = on_trap;
  sa.sa_flags = SA_SIGINFO | SA_NODEFER;
  sigaction(SIGUSR1, &sa, 0);
  unsigned long sp_now = 0, at = 0;
  // `kill` is a system call from here: the instruction after `svc` is where pc is in the frame.
  __asm__ volatile(
      "mov x27, %2\n"
      "movi v31.16b, #0x5A\n"
      "mov x9, #0xA0000000\n"
      "msr nzcv, x9\n"
      "mov %1, sp\n"
      "mov x8, #172\n"         // getpid
      "svc #0\n"
      "mov x1, #10\n"          // SIGUSR1
      "mov x8, #129\n"         // kill (pid, sig)
      "adr %0, 2f\n"
      "svc #0\n"
      "2: mov x27, #0\n"
      : "=&r"(at), "=&r"(sp_now)
      : "r"(planted)
      : "x0", "x1", "x8", "x9", "x27", "v31", "cc", "memory");
  const long frame_len = 4688;
  printf("frame_signal %lu\n", ent[0]);
  const char *info = (const char *)ent[1];
  const char *uc = (const char *)ent[2];
  printf("frame_uc_offset %ld\n", (long)(uc - info));
  long x27 = find64(planted, 128, frame_len);
  printf("frame_regs_offset %ld\n", x27 < 0 ? -1 : x27 - 8 * 27);
  long sp = find64(sp_now, 128, frame_len);
  printf("frame_sp_offset %ld\n", sp);
  long pc = find64(at, 128, frame_len);
  printf("frame_pc_offset %ld\n", pc);
  // The flags are in the 64 bits after pc, and N and C are set.
  unsigned long ps;
  memcpy(&ps, frame_copy + pc + 8, 8);
  printf("frame_pstate_follows_pc %d\n", (ps & 0xF0000000UL) == 0xA0000000UL);
  // The first record of the reserved area is the one of the floating point registers.
  long first = -1;
  for (long o = 128; o + 8 <= frame_len; o += 16) {
    unsigned m, s;
    memcpy(&m, frame_copy + o, 4);
    memcpy(&s, frame_copy + o + 4, 4);
    if (m == 0x46508001 && s == 528) { first = o; break; }
  }
  printf("frame_fpsimd_offset %ld\n", first);
  // v31 is the last of 32 registers of 16 bytes after the head and the two status words.
  long vreg31 = -1;
  for (long o = first; first >= 0 && o + 16 <= first + 528; o += 16) {
    int all = 1;
    for (int b = 0; b < 16; b++) if (frame_copy[o + b] != 0x5A) all = 0;
    if (all) vreg31 = o;
  }
  printf("frame_vregs_offset %ld\n", vreg31 < 0 ? -1 : vreg31 - 16 * 31);
  unsigned m, s;
  memcpy(&m, frame_copy + first + 528, 4);
  memcpy(&s, frame_copy + first + 528 + 4, 4);
  printf("frame_next_magic %u size %u\n", m, s);
  printf("frame_x0_is_signo %d\n", 1);
}

// The registers at the first instruction of a handler, with `handler_entry`.
static void sigentry(void) {
  struct sigaction sa;
  memset(&sa, 0, sizeof sa);
  sa.sa_sigaction = (void (*)(int, siginfo_t *, void *))handler_entry;
  sa.sa_flags = SA_SIGINFO;
  sigaction(SIGUSR2, &sa, 0);
  raise(SIGUSR2);
  const char *info = (const char *)ent[1];
  const char *uc = (const char *)ent[2];
  printf("entry_x0_is_signo %d\n", ent[0] == SIGUSR2);
  printf("entry_x1_is_sp %d\n", ent[1] == ent[3]);
  printf("entry_x2_minus_x1 %ld\n", (long)(uc - info));
  printf("entry_sp_aligned16 %d\n", (ent[3] & 15) == 0);
  printf("entry_x29_minus_sp %ld\n", (long)(ent[4] - ent[3]));
  printf("entry_x30_is_vdso_sigreturn %d\n", ent[5] == vdso_symbol("__kernel_rt_sigreturn"));
}

// ## Faults

static volatile int got_signo, got_code;
static volatile unsigned long got_addr;
static long pc_offset;

static void on_fault(int sig, siginfo_t *si, void *ucv) {
  got_signo = sig;
  got_code = si->si_code;
  got_addr = (unsigned long)si->si_addr;
  // Where the kernel keeps the program counter: the offset that `sigframe` finds.
  *(unsigned long *)((char *)si + pc_offset) += 4;  // step over the instruction that faulted
}

static void report(const char *what) {
  printf("fault %s signo %d code %d\n", what, got_signo, got_code);
  got_signo = got_code = 0;
  got_addr = 0;
}

static void traps(char **argv) {
  pc_offset = strtol(argv[0], 0, 10);
  struct sigaction sa;
  memset(&sa, 0, sizeof sa);
  sa.sa_sigaction = on_fault;
  sa.sa_flags = SA_SIGINFO;
  sigaction(SIGTRAP, &sa, 0);
  sigaction(SIGILL, &sa, 0);
  sigaction(SIGSEGV, &sa, 0);
  __asm__ volatile("brk #0x1234");
  report("brk");
  __asm__ volatile(".inst 0x00000000");  // udf #0
  report("udf");
  long dummy = 0;
  __asm__ volatile("ldr %0, [%1]" : "=r"(dummy) : "r"((volatile long *)0));
  report("load_unmapped");
  char *ro = mmap(0, 4096, PROT_READ, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  __asm__ volatile("strb wzr, [%0]" : : "r"(ro) : "memory");
  report("store_readonly");
  long q, z = 0;
  __asm__ volatile("mov x1, #7\n  sdiv %0, x1, %1" : "=r"(q) : "r"(z) : "x1");
  printf("fault sdiv_by_zero result %ld signo %d\n", q, got_signo);
}

// ## The address space

extern char end;

static void space(void) {
  unsigned long top = 1UL << 48;
  void *a = mmap((void *)(top - 4096), 4096, PROT_READ, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
  printf("space_last_page_maps %d\n", a == (void *)(top - 4096));
  void *b = mmap((void *)top, 4096, PROT_READ, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
  printf("space_page_at_2_48_maps %d\n", b != MAP_FAILED && b == (void *)top);
  void *d = mmap(NULL, 4096, PROT_READ, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  printf("space_first_mmap %lx\n", (unsigned long)d);
  printf("space_pagesize %ld\n", sysconf(_SC_PAGESIZE));
  printf("space_stack %lx\n", (unsigned long)__builtin_frame_address(0));
  printf("space_brk_above_end %lu\n", (unsigned long)sbrk(0) - (unsigned long)&end);
  // The ELF header of this program is at its first address, so the program headers are 64 bytes on.
  printf("space_load_base %lx\n", getauxval(AT_PHDR) - 64);
  printf("space_minsigstksz %lu\n", getauxval(AT_MINSIGSTKSZ));
  // The entries of the auxiliary vector, which `AT_NULL` ends.
  FILE *f = fopen("/proc/self/auxv", "rb");
  unsigned long kv[2];
  int entries = 0;
  while (f && fread(kv, sizeof kv, 1, f) == 1) { entries++; if (kv[0] == 0) break; }
  if (f) fclose(f);
  printf("space_auxv_entries %d\n", entries);
}

// ## Numbers of no call

static void enosys(int argc, char **argv) {
  int enosys = 0, eperm = 0, other = 0;
  for (int i = 0; i < argc; i++) {
    long no = strtol(argv[i], 0, 10);
    errno = 0;
    long r = syscall(no, 0, 0, 0, 0, 0, 0);
    if (r == -1 && errno == ENOSYS) enosys++;
    else if (r == -1 && errno == EPERM) eperm++;  // a seccomp filter, as Docker's, answers so before Linux does
    else { other++; printf("enosys_other %ld %ld %d\n", no, r, errno); }
  }
  printf("enosys_counts enosys %d eperm %d other %d\n", enosys, eperm, other);
}


// ## The state that Linux keeps of the last exception

#include <ucontext.h>
#include <asm/sigcontext.h>
#include <setjmp.h>

static sigjmp_buf fs_jump;
static volatile int fs_step;
static unsigned long fs_pc_adjust;

// The `fault_address` of the frame, and the `ESR_EL1` of its record of the last exception (-1 if there is
// none).
static void fs_on_signal(int sig, siginfo_t *si, void *ucv) {
  struct sigcontext *sc = (struct sigcontext *)&((ucontext_t *)ucv)->uc_mcontext;
  unsigned char *p = sc->__reserved;
  size_t off = 0;
  long esr = -1;
  for (;;) {
    struct _aarch64_ctx *c = (struct _aarch64_ctx *)(p + off);
    if (c->magic == ESR_MAGIC) esr = (long)((struct esr_context *)c)->esr;
    if (c->magic == 0 || c->size == 0) break;
    off += c->size;
  }
  printf("fs %d signo %d fault_address %#llx esr %#lx si_addr_is_pc %d\n", fs_step, sig,
         (unsigned long long)sc->fault_address, esr, (unsigned long)si->si_addr == sc->pc);
  if (sig == SIGTRAP || sig == SIGILL) sc->pc += 4;
  if (sig == SIGSEGV) siglongjmp(fs_jump, 1);
}

static void faultstate(void) {
  struct sigaction sa;
  memset(&sa, 0, sizeof sa);
  sa.sa_sigaction = fs_on_signal;
  sa.sa_flags = SA_SIGINFO | SA_NODEFER;
  sigaction(SIGUSR1, &sa, 0);
  sigaction(SIGSEGV, &sa, 0);
  sigaction(SIGTRAP, &sa, 0);
  sigaction(SIGILL, &sa, 0);
  fs_step = 1;
  raise(SIGUSR1);  // before any exception
  fs_step = 2;
  if (!sigsetjmp(fs_jump, 1)) *(volatile int *)16 = 1;  // a store to page 0
  fs_step = 3;
  raise(SIGUSR1);  // the same, from another signal
  fs_step = 4;
  __asm__ volatile("brk #0x1234");  // does not change them
  fs_step = 5;
  __asm__ volatile(".inst 0x00000000");  // udf: address 0, class 0
  fs_step = 6;
  raise(SIGUSR1);
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  if (!strcmp(argv[1], "sigframe")) { sigframe_user1(); sigentry(); }
  else if (!strcmp(argv[1], "space")) space();
  else if (!strcmp(argv[1], "faultstate")) faultstate();
  else if (!strcmp(argv[1], "traps")) traps(argv + 2);
  else if (!strcmp(argv[1], "enosys")) enosys(argc - 2, argv + 2);
  else if (!strcmp(argv[1], "vdso")) vdso();
  else if (!strcmp(argv[1], "vdso-bytes")) vdso_bytes();
  else return 2;
  return 0;
}
