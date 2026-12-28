// SPDX-License-Identifier: Apache-2.0
// The C side of declarations.rt. getpgid is libSystem's own.
#include <stdbool.h>
#include <stdint.h>

uint64_t declared_widths(uint8_t a, int16_t b, uint32_t c, uint64_t d) {
    return (uint64_t)a + (uint64_t)(int64_t)b + c + d;
}

bool declared_both(bool left, bool right) { return left && right; }

uint64_t declared_eight(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f,
                        uint64_t g, uint64_t h) {
    const uint64_t all[8] = {a, b, c, d, e, f, g, h};
    uint64_t digits = 0;
    for (int i = 0; i < 8; i++) digits = 10 * digits + all[i];
    return digits;
}
