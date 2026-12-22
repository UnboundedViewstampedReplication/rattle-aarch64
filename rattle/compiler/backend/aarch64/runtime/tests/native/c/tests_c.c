// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// Starts the libc form of the start code from inside a libc program, as the hosted `main` does.
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

extern uint64_t rt_input_bounds[];
extern uint64_t rt_settings[];

static int fails = 0;
#define CHECK(c) do { if (!(c)) { fails++; dprintf(2, "FAIL line %d: %s\n", __LINE__, #c); } } while (0)

static const char *orig_argv[8];
static const char *orig_env0;
static int orig_argc;

long c_main_c(void) {
  uint64_t *args = (uint64_t *)rt_input_bounds[3];
  CHECK(args != NULL);
  for (int i = 0; i < orig_argc; i++) {
    CHECK(args[i] != 0);
    CHECK(strcmp((const char *)args[i], orig_argv[i]) == 0);
    CHECK((uint64_t)args[i] != (uint64_t)orig_argv[i]);   // a copy
  }
  CHECK(args[orig_argc] == 0);
  CHECK(rt_input_bounds[0] == args[0]);
  CHECK(rt_input_bounds[4] == (uint64_t)(args + orig_argc + 1));
  uint64_t *env = (uint64_t *)rt_input_bounds[4];
  CHECK(env[0] != 0 && strcmp((const char *)env[0], orig_env0) == 0);
  int n = 0;
  while (env[n]) n++;
  CHECK(n >= 2);
  CHECK(rt_input_bounds[2] > rt_input_bounds[1]);
  CHECK(rt_settings[2] > 0);
  CHECK(rt_settings[3] != 0);   // the libc start looked up the vDSO too
  dprintf(2, "libc start: %d args, %d variables, %s\n", orig_argc, n, fails ? "FAILED" : "ok");
  return fails ? 1 : 9;
}

int main(int argc, char **argv, char **envp) {
  orig_argc = argc;
  for (int i = 0; i < argc && i < 8; i++) orig_argv[i] = argv[i];
  orig_env0 = envp[0];
  asm volatile("mov x19, %0\n mov x2, %1\n b rt_start" : : "r"((long)argv - 8), "r"(envp) : "x19", "x2");
  return 99;
}
