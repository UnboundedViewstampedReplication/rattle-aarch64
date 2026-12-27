// SPDX-License-Identifier: Apache-2.0
// The computation is defined in the separately compiled LLVM module.
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

extern uint32_t rat_eval(uint32_t x);

int main(int argc, char **argv) {
    if (argc != 2 || !argv[1][0]) return 2;
    for (const char *p = argv[1]; *p; ++p)
        if (*p < '0' || *p > '9') return 2;
    char *end;
    uintmax_t value = strtoumax(argv[1], &end, 10);
    if (*end || value > UINT32_MAX) return 2;
    return printf("%" PRIu32 "\n", rat_eval((uint32_t)value)) < 0;
}
