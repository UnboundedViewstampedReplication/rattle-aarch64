// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// Starts the start code on stacks that this program made, to see when it keeps the address of the vDSO's
// clock and when it doesn't. Each start is in a process of its own, which ends with 11 if the address
// is kept and 10 if not.
#define _GNU_SOURCE
#include <elf.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/auxv.h>
#include <sys/wait.h>
#include <unistd.h>

extern uint64_t rt_settings[];

long c_main_f(void) { return rt_settings[3] ? 11 : 10; }

static unsigned char copy[8192] __attribute__((aligned(4096)));

static Elf64_Ehdr *header(void) { return (Elf64_Ehdr *)copy; }

static Elf64_Phdr *dynamic_header(void) {
  Elf64_Phdr *ph = (Elf64_Phdr *)(copy + header()->e_phoff);
  for (int i = 0; i < header()->e_phnum; i++)
    if (ph[i].p_type == PT_DYNAMIC) return &ph[i];
  return NULL;
}

static Elf64_Dyn *dynamic_entry(long tag) {
  Elf64_Phdr *d = dynamic_header();
  for (Elf64_Dyn *e = (Elf64_Dyn *)(copy + d->p_offset); e->d_tag != DT_NULL; e++)
    if (e->d_tag == tag) return e;
  return NULL;
}

enum { ABSENT, REAL, ZEROS, MAGIC, CLASS, MACHINE_X86, HEADER_SIZE, TOO_MANY_HEADERS, VADDR_MOVED,
       DYNAMIC_TOO_LARGE, DYNAMIC_PAST_PAGE, NO_HASH, NO_SYMBOL_TABLE, NAME_CHANGED, NAME_OF_X86, NAMES_TOO_SHORT, COUNT };

static const char *names[] = {"no address in the auxiliary vector", "the real library", "a page of zeros",
  "no magic", "32-bit class", "e_machine of x86-64", "e_phentsize of 32", "too many program headers",
  "dynamic section's vaddr moved", "dynamic section too large", "dynamic section ends past the page", "no DT_HASH", "no DT_SYMTAB",
  "name changed by a letter", "the name that x86-64's vDSO has", "strings shorter than the name"};

static int run(int scenario) {
  unsigned long vdso = getauxval(AT_SYSINFO_EHDR);
  memcpy(copy, (void *)vdso, sizeof copy);
  unsigned long address = (unsigned long)copy;
  switch (scenario) {
    case ABSENT: address = 0; break;
    case REAL: address = vdso; break;
    case ZEROS: memset(copy, 0, sizeof copy); break;
    case MAGIC: copy[1] = 'X'; break;
    case CLASS: copy[4] = 1; break;
    case MACHINE_X86: header()->e_machine = EM_X86_64; break;
    case HEADER_SIZE: header()->e_phentsize = 32; break;
    case TOO_MANY_HEADERS: header()->e_phnum = 37; break;
    case VADDR_MOVED: dynamic_header()->p_vaddr += 8; break;
    case DYNAMIC_TOO_LARGE: dynamic_header()->p_filesz = 2048; break;
    // It starts at 0xce0 and is small, but its end, 0xce0 + 0x400, is not in the page.
    case DYNAMIC_PAST_PAGE: dynamic_header()->p_filesz = 0x400; break;
    case NO_HASH: dynamic_entry(DT_HASH)->d_tag = 0x6ffffef5; break;
    case NO_SYMBOL_TABLE: dynamic_entry(DT_SYMTAB)->d_tag = 0x6ffffef5; break;
    case NAME_CHANGED: {
      char *at = memmem(copy, sizeof copy, "__kernel_clock_gettime", 23);
      if (at) at[21] = 'f';
      break;
    }
    case NAME_OF_X86: {
      char *at = memmem(copy, sizeof copy, "__kernel_clock_gettime", 23);
      if (at) memcpy(at, "__vdso_clock_gettime\0\0\0", 23);
      break;
    }
    case NAMES_TOO_SHORT: dynamic_entry(DT_STRSZ)->d_un.d_val = 10; break;
  }
  fflush(stdout);
  pid_t pid = fork();
  if (pid == 0) {
    unsigned long stack[40];
    char strings[64] = "prog\0VAR=1\0/path/prog";
    stack[0] = 1;
    stack[1] = (unsigned long)strings;
    stack[2] = 0;
    stack[3] = (unsigned long)(strings + 5);
    stack[4] = 0;
    int n = 5;
    if (address) {
      stack[n++] = AT_SYSINFO_EHDR;
      stack[n++] = address;
    }
    stack[n++] = AT_PAGESZ;
    stack[n++] = 4096;
    stack[n++] = AT_NULL;
    stack[n++] = 0;
    asm volatile("mov x19, %0\n b rt_start" : : "r"(stack) : "x19", "memory");
    _exit(99);
  }
  int status = 0;
  waitpid(pid, &status, 0);
  return WIFEXITED(status) ? WEXITSTATUS(status) : 100 + WTERMSIG(status);
}

int main(void) {
  int fails = 0;
  for (int scenario = 0; scenario < COUNT; scenario++) {
    int want = scenario == REAL ? 11 : 10;
    int got = run(scenario);
    printf("%-40s %s (status %d)\n", names[scenario], got == want ? "ok" : "FAILED", got);
    if (got != want) fails++;
  }
  printf("vDSO lookup: %s\n", fails ? "FAILED" : "ok");
  return fails != 0;
}
