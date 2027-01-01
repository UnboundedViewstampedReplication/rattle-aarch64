// SPDX-License-Identifier: Apache-2.0
// Stand-ins for the libSystem file and socket calls that the runtime's gate makes (doubles.py).
// Each writes down what it was given and answers once with success and once with a failure.
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "doubles.h" // the names and answers, written by doubles.py

struct seen { uint64_t x[6], stack, sp; } seen;
extern uint64_t results[];
static int counts[sizeof names / sizeof *names];

static void bytes(const void *p, size_t n) {
    printf(" ");
    for (size_t i = 0; i < n; i++) printf("%02x", ((const unsigned char *)p)[i]);
}

int64_t double_body(int id) {
    const char *name = names[id];
    int turn = counts[id]++;
    printf("call %s %llu", name, seen.sp & 15);
    for (int i = 0; i < 6; i++) printf(" %llx", seen.x[i]);
    printf(" %llx", seen.stack);
    if (!strcmp(name, "fcntl")) { printf("\n"); return 0; }
    int good = turn == 0;
    if (!strcmp(name, "openat")) bytes((void *)seen.x[1], strlen((char *)seen.x[1]));
    if (!strcmp(name, "write") || !strcmp(name, "sendto")) bytes((void *)seen.x[1], 4);
    if (!strcmp(name, "bind") || !strcmp(name, "connect")) bytes((void *)seen.x[1], seen.x[2]);
    printf("\n");
    if (turn > 1) { errno = EIO; return -1; }
    if (!good) { errno = failures[id]; return -1; }
    if (!strcmp(name, "read") || !strcmp(name, "recvfrom")) memcpy((void *)seen.x[1], "ABCD", 4);
    if (!strcmp(name, "accept")) {
        struct sockaddr_in a = {sizeof a, AF_INET, htons(0x1234), {htonl(0x7f000001)}, {0}};
        memcpy((void *)seen.x[1], &a, sizeof a);
        *(socklen_t *)seen.x[2] = sizeof a;
    }
    if (!strcmp(name, "fstat")) {
        struct stat *s = (void *)seen.x[1];
        memset(s, 0, sizeof *s);
        s->st_ino = 0x1111; s->st_mode = 0100640; s->st_nlink = 3; s->st_uid = 501;
        s->st_gid = 20; s->st_size = 0x123456789; s->st_blksize = 4096; s->st_blocks = 7;
    }
    return successes[id];
}

// The program's end: what the guest saw goes out here.
void report(int status) {
    for (int i = 0; i < CASES; i++) {
        for (int when = 0; when < 2; when++) {
            printf("registers %d %d", i, when);
            for (int j = 0; j < WORDS; j++) printf(" %llx", results[(2 * i + when) * WORDS + j]);
            printf("\n");
        }
    }
    printf("memory");
    bytes(memory, sizeof memory);
    printf("\n");
    fflush(stdout);
    _Exit(status);
}
