// SPDX-License-Identifier: Apache-2.0
// Inspect one static AArch64 Linux launch before any application code.
#include <elf.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/auxv.h>

uintptr_t entry_state[32];
#define REQUIRE(condition) do { if (!(condition)) { fprintf(stderr, "entry failed at %d: %s\n", __LINE__, #condition); return 1; } } while (0)

int main(int argc, char **argv, char **envp) {
    unsigned long low = 0, high = 0;
    char line[512];
    FILE *maps = fopen("/proc/self/maps", "r");
    REQUIRE(maps);
    while (fgets(line, sizeof line, maps))
        if (strstr(line, "[stack]")) {
            REQUIRE(sscanf(line, "%lx-%lx rw-", &low, &high) == 2);
            REQUIRE(strstr(line, " rw-p "));
            break;
        }
    fclose(maps);
    uintptr_t sp = entry_state[31], page = getauxval(AT_PAGESZ);
    REQUIRE(low && low <= sp && sp < high && sp % 16 == 0);
    REQUIRE(low % page == 0 && high % page == 0);
    REQUIRE(*(uintptr_t *)sp == (uintptr_t)argc && argc >= 1);
    REQUIRE(argv == (char **)(sp + 8) && !argv[argc]);
    REQUIRE(envp == argv + argc + 1);
    size_t variables = 0;
    while ((uintptr_t)(envp + variables) < high && envp[variables]) ++variables;
    REQUIRE((uintptr_t)(envp + variables) < high);
    Elf64_auxv_t *aux = (Elf64_auxv_t *)(envp + variables + 1);
    int pages = 0;
    for (; (uintptr_t)(aux + 1) <= high && aux->a_type != AT_NULL; ++aux)
        if (aux->a_type == AT_PAGESZ) {
            REQUIRE(aux->a_un.a_val == page);
            ++pages;
        }
    REQUIRE(pages == 1 && (uintptr_t)(aux + 1) <= high);
    // Compare all raw strings with the launcher including malformed env entries.
    size_t count = (size_t)argc + variables;
    uintptr_t start = (uintptr_t)argv[0], end = start;
    REQUIRE(start >= (uintptr_t)(aux + 1));
    for (size_t i = 0; i < count; ++i) {
        char *p = i < (size_t)argc ? argv[i] : envp[i - argc];
        REQUIRE((uintptr_t)p == end && end < high);
        size_t length = strnlen(p, high - end);
        REQUIRE(length < high - end);
        end += length + 1;
    }
    unsigned long nonzero = 0;
    for (int i = 0; i < 31; ++i) nonzero |= (entry_state[i] != 0UL) << i;
    unsigned long header[] = {(unsigned long)argc, variables, page, end - start, nonzero};
    REQUIRE(fwrite(header, sizeof header, 1, stdout) == 1);
    REQUIRE(fwrite((void *)start, 1, end - start, stdout) == end - start);
    REQUIRE(fflush(stdout) == 0);
    return 0;
}
