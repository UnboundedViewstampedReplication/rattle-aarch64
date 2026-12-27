// SPDX-License-Identifier: Apache-2.0
// hardware.py supplies the list of linked instruction sites and cases.
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct pair {
    uint64_t before[13], after[13];
};
_Static_assert(sizeof(struct pair) == 208, "register layout");

static void check(const char *op, const uint32_t *actual, uint32_t expected) {
    if (*actual != expected) {
        fprintf(stderr, "%s Apple %08x vs Rattle %08x\n", op, *actual, expected);
        exit(1);
    }
}
static void dump(const char *op, uint32_t word, const uint64_t *state) {
    printf("%s %u", op, word);
    for (int i = 0; i < 13; ++i) printf(" %" PRIu64, state[i]);
    putchar('\n');
}
static void probe(const char *op, void (*run)(struct pair *), uint32_t word,
                  uint64_t x1, uint64_t x2, uint64_t flags) {
    struct pair p = {.before = {
        0, 0xaabbccddeeff1234, x1, x2, 0x11335577, 0, 0, 0, flags,
        0x8877665544332211, 0x0123456789abcdef, 0xfedcba9876543210, 0x89abcdef76543210
    }};
    memcpy(p.after + 9, p.before + 9, 32);
    run(&p);
    dump(op, word, p.before);
    dump(op, word, p.after);
}
