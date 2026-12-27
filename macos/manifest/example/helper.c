// SPDX-License-Identifier: Apache-2.0
#include <stdint.h>

uint32_t rat_twice(uint32_t x);

uint32_t c_mix(uint32_t x) { return x * 3 + 1; }

// Only this file refers to the Rattle export.
uint32_t c_back(uint32_t x) { return rat_twice(x) + 1; }
