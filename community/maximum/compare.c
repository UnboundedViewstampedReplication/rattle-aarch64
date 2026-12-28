// SPDX-License-Identifier: Apache-2.0
// Link with an object that defines maximum, then feed cases.tsv on stdin.
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern uint64_t maximum(uint64_t a, uint64_t b);

int main(void)
{
    char line[128];
    const char *hex = "0123456789abcdefABCDEF";
    unsigned matches = 0;
    if (!fgets(line, sizeof line, stdin)) goto invalid;
    line[strcspn(line, "\r\n")] = '\0';
    if (strcmp(line, "a\tb\texpected_unsigned_max")) goto invalid;

    for (unsigned row = 1; row <= 7; ++row) {
        if (!fgets(line, sizeof line, stdin)) goto invalid;
        line[strcspn(line, "\r\n")] = '\0';
        if (strlen(line) != 50 || line[16] != '\t' || line[33] != '\t' ||
            strspn(line, hex) != 16 || strspn(line + 17, hex) != 16 ||
            strspn(line + 34, hex) != 16) goto invalid;

        uint64_t a = strtoull(line, NULL, 16);
        uint64_t b = strtoull(line + 17, NULL, 16);
        uint64_t expected = strtoull(line + 34, NULL, 16);
        uint64_t actual = maximum(a, b);
        if (actual == expected) ++matches;
        else printf("case %u: %016" PRIx64 " %016" PRIx64
                    " expected %016" PRIx64 " got %016" PRIx64 "\n",
                    row, a, b, expected, actual);
    }
    if (getchar() != EOF || ferror(stdin)) goto invalid;
    printf("%u/7 matched\n", matches);
    return matches == 7 ? 0 : 1;

invalid:
    fputs("Expected cases.tsv header and seven rows of 16-digit hex values\n", stderr);
    return 2;
}
