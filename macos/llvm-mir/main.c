// SPDX-License-Identifier: Apache-2.0
#include <inttypes.h>
#include <stdio.h>

void rat_compute(uint64_t *result);

int main(void) {
    uint64_t result;
    rat_compute(&result);
    printf("result: %" PRIu64 "\n", result);
    return 0;
}
