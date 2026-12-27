// SPDX-License-Identifier: Apache-2.0
// Host protocol for a pure, LLVM-compiled u32 transition.
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

extern uint32_t rat_eval(uint32_t);

static int read_state(uint32_t *value) {
    char input[64];
    if (!fgets(input, sizeof input, stdin) || getchar() != EOF) return 1;
    if (!strcmp(input, "null\n")) {
        *value = 0;
        return 0;
    }
    const char prefix[] = "{\"score\":";
    int object = !strncmp(input, prefix, sizeof prefix - 1);
    const char *p = input + (object ? sizeof prefix - 1 : 0);
    if (*p < '0' || *p > '9') return 1;
    if (*p == '0' && p[1] >= '0' && p[1] <= '9') return 1;
    uint64_t n = 0;
    do {
        n = n * 10 + (unsigned)(*p++ - '0');
        if (n > UINT32_MAX) return 1;
    } while (*p >= '0' && *p <= '9');
    if (strcmp(p, object ? "}\n" : "\n")) return 1;
    *value = (uint32_t)n;
    return 0;
}

int main(int argc, char **argv) {
    uint32_t n;
    if (argc != 2 || read_state(&n)) return 1;
    if (!strcmp(argv[1], "step")) n = rat_eval(n);
    else if (!strcmp(argv[1], "reset")) n = 0;
    else if (strcmp(argv[1], "migrate")) return 2;
#if OBJECT_STATE
    printf("{\"score\":%" PRIu32 "}\n", n);
#else
    printf("%" PRIu32 "\n", n);
#endif
    return 0;
}
