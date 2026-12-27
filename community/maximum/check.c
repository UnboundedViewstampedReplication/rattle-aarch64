// SPDX-License-Identifier: Apache-2.0
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>

struct observation { uint64_t value, taken; };
extern struct observation lower(uint64_t a, uint64_t b);
extern struct observation lower_or_same(uint64_t a, uint64_t b);

int main(void)
{
    const uint64_t high = UINT64_C(1) << 63;
    const uint64_t pairs[][2] = {
        {7, 7}, {6, 7}, {7, 6}, {0, 0}, {high, 1}, {1, high},
        {UINT64_MAX, UINT64_MAX}
    };
    puts("a                b                max              b.lo  b.ls");
    for (size_t i = 0; i < sizeof pairs / sizeof pairs[0]; ++i) {
        uint64_t a = pairs[i][0], b = pairs[i][1];
        struct observation lo = lower(a, b), ls = lower_or_same(a, b);
        printf("%016" PRIx64 " %016" PRIx64 " %016" PRIx64 " %-5s %s\n",
               a, b, lo.value, lo.taken ? "yes" : "no", ls.taken ? "yes" : "no");
        if (lo.value != (a < b ? b : a) || ls.value != lo.value ||
            lo.taken != (a < b) || ls.taken != (a <= b)) {
            fprintf(stderr, "Mismatch at row %zu, b.ls returned %016" PRIx64 "\n",
                    i + 1, ls.value);
            return 1;
        }
    }
    return 0;
}
