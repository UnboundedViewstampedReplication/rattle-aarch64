// SPDX-License-Identifier: Apache-2.0
#if !defined(__aarch64__) || (!defined(__linux__) && !defined(__ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__))
#error Build this on ARM64 Linux or an Apple silicon Mac
#endif
#include <stdio.h>

/* ADR reads its own PC at entry. Neither ADR nor MOV changes NZCV.
   RET balances BL. The compiler saves the caller's X30 across the probe. */
#define PROBE(word, pad)                                      \
    __asm__ volatile(                                         \
        "adr %0, 1f\n"                                        \
        "mov %1, %0\n"                                        \
        "mov %2, %0\n"                                        \
        "msr nzcv, %3\n"                                      \
        "1: .inst " #word "\n"                                \
        "b 2f\n"                                              \
        "b 2f\n" pad                                          \
        "adr %1, .\n"                                         \
        "mov %2, x30\n"                                       \
        "mrs %3, nzcv\n"                                      \
        "ret\n"                                               \
        "2:\n"                                                \
        : "=&r"(pc), "=&r"(entry), "=&r"(link), "+r"(flags)  \
        : : "x30", "cc")

static int check(unsigned word, unsigned long offset) {
    for (unsigned long nzcv = 0; nzcv < 16; ++nzcv) {
        unsigned long pc, entry, link, flags = nzcv << 28;
        if (offset == 12)
            PROBE(0x94000003, "");
        else
            PROBE(0x94000004, "b 2f\n");

        if (entry - pc != offset || link - pc != 4 || flags >> 28 != nzcv) {
            printf("FAIL BL 0x%08x target=PC+%lu X30=PC+%lu NZCV=%lx->%lx\n",
                   word, entry - pc, link - pc, nzcv, flags >> 28);
            return 1;
        }
    }
    printf("PASS BL 0x%08x target=PC+%lu X30=PC+4 NZCV=16/16\n", word, offset);
    return 0;
}

int main(void) {
    int failed = check(0x94000003, 12);
    return failed | check(0x94000004, 16);
}
