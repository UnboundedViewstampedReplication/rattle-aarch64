// SPDX-License-Identifier: Apache-2.0
/* The check that the Mac runtime makes of what mmap gave, at its edges. */
#include <stdint.h>
#include <stdio.h>
#include "placed.h"

int main(void) {
    const uint64_t page = 16384, top = 1ull << 47;
    const struct { uint64_t low, length; int usable; } cases[] = {
        {page, page, 1},              {top - page, page, 1},      {page, top - page, 1},
        {0, page, 0},                 {page + 8, page, 0},        {page + 4096, page, 0},
        {top - page, page + 1, 0},    {top, page, 0},             {page, top, 0},
        {top - page, UINT64_MAX, 0},  {page, UINT64_MAX - page + 1, 0},
        {UINT64_MAX - page + 1, page, 0},
    };
    for (size_t i = 0; i < sizeof cases / sizeof *cases; i++)
        if (placed(cases[i].low, cases[i].length, page) != cases[i].usable) {
            printf("case %zu is judged wrong\n", i);
            return 1;
        }
    printf("%zu cases\n", sizeof cases / sizeof *cases);
    return 0;
}
