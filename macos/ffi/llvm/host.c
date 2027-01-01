// SPDX-License-Identifier: Apache-2.0
#include "rattle.h"
#include <inttypes.h>
#include <stdio.h>

static uint32_t calls;
static uint32_t received;

static uint32_t from_host(uint32_t x) {
    ++calls;
    received = x;
    return (x + 23u) ^ 0x80000000u;
}

int main(void) {
    const uint32_t inputs[] = {0, 1, 19, 127, 0x80000001u, 0x7fffffffu, UINT32_MAX};
    for (size_t i = 0; i < sizeof inputs / sizeof *inputs; ++i) {
        uint32_t x = inputs[i];
        calls = 0;
        uint32_t adjusted = rat_adjust(x);
        uint32_t result = rat_mix(x, from_host);
        if (calls != 1) return 1;
        printf("%" PRIu32 " %" PRIu32 " %" PRIu32 " %" PRIu32 "\n", x, adjusted, received, result);
    }
    return 0;
}
