// SPDX-License-Identifier: Apache-2.0
#include <stdint.h>
#include <stdio.h>

typedef void store(uint64_t *base, uint64_t value);
extern store direct, indirect;

static int check(store *write_slot, int depth)
{
    enum { count = 48, base = 40 };
    _Alignas(16) uint64_t words[count];
    const uint64_t value = UINT64_C(0x0123456789abcdef);
    const uint64_t guard = UINT64_C(0xcafefeed00000000);
    const int target = base - depth / 8;

    for (int i = 0; i < count; ++i)
        words[i] = guard + i;
    write_slot(words + base, value);

    for (int i = 0; i < count; ++i) {
        if (words[i] != (i == target ? value : guard + i)) {
            fprintf(stderr, "FAIL target -%d, unexpected value at offset %+d\n",
                    depth, (i - base) * 8);
            return 1;
        }
    }
    printf("PASS -%d bytes, target written, %d other slots unchanged\n",
           depth, count - 1);
    return 0;
}

int main(void)
{
    return check(direct, 256) || check(indirect, 264);
}
