// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// Runs the library start's shared part.
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
extern char rt_test_library[];
extern uint64_t rt_settings[], rt_input_bounds[];
long call_lib(void *fn);
static int fails = 0;
#define CHECK(c) do { if (!(c)) { fails++; printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)
int main(void) {
  call_lib(rt_test_library);
  uint64_t s = (uint64_t)rt_settings;
  CHECK(rt_settings[0] == s + 128);
  CHECK(rt_settings[1] == 256ul << 20);
  CHECK(rt_settings[2] == 8ul << 20);
  CHECK(rt_input_bounds[0] == s && rt_input_bounds[1] == s && rt_input_bounds[2] == s);
  CHECK(rt_input_bounds[3] == s + 96 && rt_input_bounds[4] == s + 104 && rt_input_bounds[5] == s + 112);
  printf("library: %s\n", fails ? "FAILED" : "ok");
  return fails != 0;
}
