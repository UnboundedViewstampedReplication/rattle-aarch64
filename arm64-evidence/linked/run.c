// SPDX-License-Identifier: Apache-2.0
// run PROGRAM < MUTANTS: runs functions of a linked ARM64 Linux program, as they are and with one word
// changed, on the same arguments. A line of MUTANTS is `function address word arguments width result`, the
// numbers in hex but the last three, which are the number of arguments, their width and the result's width.
// For each line it prints `same`, or `differs` with the first arguments that show it, or `cannot` if the
// function as it is can't be run alone: it stops, or answers the same arguments in two ways.
#include <elf.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

// call(function, arguments, out): a Rattle function takes x0..x5 and answers in x9. x27 holds the stack's
// limit. out[0] gets the answer; out[1] is 1 if x19..x28 and the stack pointer come back unchanged.
void call(void *function, const uint64_t *arguments, uint64_t *out);
__asm__(".text\n.global call\ncall:\n"
        "stp x29, x30, [sp, #-112]!\n mov x29, sp\n"
        "stp x19, x20, [sp, #16]\n stp x21, x22, [sp, #32]\n stp x23, x24, [sp, #48]\n"
        "stp x25, x26, [sp, #64]\n stp x27, x28, [sp, #80]\n str x2, [sp, #96]\n"
        "mov x16, x0\n mov x17, x1\n"
        "mov x19, #19\n mov x20, #20\n mov x21, #21\n mov x22, #22\n mov x23, #23\n"
        "mov x24, #24\n mov x25, #25\n mov x26, #26\n mov x27, #0\n mov x28, #28\n"
        "ldp x0, x1, [x17]\n ldp x2, x3, [x17, #16]\n ldp x4, x5, [x17, #32]\n"
        "mov x9, #0\n blr x16\n"
        "ldr x2, [sp, #96]\n str x9, [x2]\n"
        "cmp x19, #19\n ccmp x20, #20, #0, eq\n ccmp x21, #21, #0, eq\n ccmp x22, #22, #0, eq\n"
        "ccmp x23, #23, #0, eq\n ccmp x24, #24, #0, eq\n ccmp x25, #25, #0, eq\n"
        "ccmp x26, #26, #0, eq\n ccmp x27, #0, #0, eq\n ccmp x28, #28, #0, eq\n"
        "cset x3, eq\n str x3, [x2, #8]\n"
        "ldp x19, x20, [sp, #16]\n ldp x21, x22, [sp, #32]\n ldp x23, x24, [sp, #48]\n"
        "ldp x25, x26, [sp, #64]\n ldp x27, x28, [sp, #80]\n"
        "ldp x29, x30, [sp], #112\n ret\n");

static const uint64_t VALUES[] = {0, 1, 2, 3, 5, 7, 10, 41, 42, 63, 64, 99, 100, 127, 128, 255, 256, 0x7fff,
                                  0x8000, 0xffff, 0x10000, 0x10ffff, 0xd800, 0x7fffffff, 0x80000000,
                                  0xffffffff, 0x100000000, 0x7fffffffffffffff, 0x8000000000000000,
                                  0xfffffffffffffffe, 0xffffffffffffffff};
#define COUNT (sizeof VALUES / sizeof *VALUES)
#define ROUNDS 2000

static uint64_t mask(int width) { return width >= 64 ? ~0ull : (1ull << width) - 1; }

int main(int argc, char **argv) {
    FILE *file = argc == 2 ? fopen(argv[1], "rb") : NULL;
    static unsigned char image[1 << 22];
    if (!file || fread(image, 1, sizeof image, file) < sizeof(Elf64_Ehdr)) return 2;
    Elf64_Ehdr *head = (Elf64_Ehdr *)image;
    Elf64_Phdr *parts = (Elf64_Phdr *)(image + head->e_phoff);
    uint64_t end = 0;
    for (int i = 0; i < head->e_phnum; i++)
        if (parts[i].p_type == PT_LOAD && parts[i].p_vaddr + parts[i].p_memsz > end)
            end = parts[i].p_vaddr + parts[i].p_memsz;
    unsigned char *base = mmap(NULL, end, PROT_READ | PROT_WRITE | PROT_EXEC,
                               MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if (base == MAP_FAILED) return 3;
    for (int i = 0; i < head->e_phnum; i++)
        if (parts[i].p_type == PT_LOAD)
            memcpy(base + parts[i].p_vaddr, image + parts[i].p_offset, parts[i].p_filesz);
    __builtin___clear_cache((char *)base, (char *)base + end);

    unsigned long long function, address, word;
    int arguments, width, result;
    while (scanf("%llx %llx %llx %d %d %d", &function, &address, &word, &arguments, &width, &result) == 6) {
        int pipes[2];
        if (pipe(pipes)) return 4;
        pid_t child = fork();
        if (child == 0) {
            alarm(2);
            static uint64_t wanted[ROUNDS], given[ROUNDS][6];
            uint64_t seed = 0x9e3779b97f4a7c15, out[2];
            for (int round = 0; round < ROUNDS; round++) {
                for (int i = 0; i < 6; i++) {
                    seed ^= seed << 13, seed ^= seed >> 7, seed ^= seed << 17;
                    given[round][i] = i >= arguments ? 0 : round < (int)(COUNT * COUNT)
                        ? VALUES[(i % 2 ? round / COUNT : round) % COUNT] : seed >> (round % 3 * 20);
                    given[round][i] &= mask(width);
                }
                call(base + function, given[round], out);
                if (!out[1]) _exit(5);
                wanted[round] = out[0] & mask(result);
            }
            for (int round = 0; round < ROUNDS; round++) {
                call(base + function, given[round], out);
                if (!out[1] || (out[0] & mask(result)) != wanted[round]) _exit(5);
            }
            if (write(pipes[1], "ready\n", 6) != 6) _exit(6);
            uint32_t changed = word;
            memcpy(base + address, &changed, 4);
            __builtin___clear_cache((char *)base + address, (char *)base + address + 4);
            for (int round = 0; round < ROUNDS; round++) {
                uint64_t now[6];
                memcpy(now, given[round], sizeof now);
                call(base + function, now, out);
                if (!out[1] || (out[0] & mask(result)) != wanted[round]) {
                    char line[200];
                    int length = snprintf(line, sizeof line, "differs on %llx %llx: %llx, not %llx%s\n",
                                          (unsigned long long)given[round][0], (unsigned long long)given[round][1],
                                          (unsigned long long)(out[0] & mask(result)),
                                          (unsigned long long)wanted[round],
                                          out[1] ? "" : ", a saved register changed");
                    if (write(pipes[1], line, length) != length) _exit(6);
                    _exit(0);
                }
            }
            if (write(pipes[1], "same\n", 5) != 5) _exit(6);
            _exit(0);
        }
        close(pipes[1]);
        char line[256] = {0};
        size_t got = 0;
        ssize_t more;
        while (got < sizeof line - 1 && (more = read(pipes[0], line + got, sizeof line - 1 - got)) > 0) got += more;
        close(pipes[0]);
        int status;
        waitpid(child, &status, 0);
        if (strncmp(line, "ready\n", 6))
            puts("cannot");
        else if (line[6])
            fputs(line + 6, stdout);
        else if (WIFSIGNALED(status))
            printf("differs: stopped by signal %d\n", WTERMSIG(status));
        else
            printf("differs: ended with %d\n", WEXITSTATUS(status));
        fflush(stdout);
    }
    return 0;
}
