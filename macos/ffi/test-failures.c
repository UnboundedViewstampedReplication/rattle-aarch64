// SPDX-License-Identifier: Apache-2.0
// The same executable acts as a deliberately faulty guest and a C host.
#include "rattle.h"
#include <assert.h>
#include <signal.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>

static int fault(void) {
    uint64_t word;
    if (read(0, &word, 8) != 8) return 4;
    if (word == 1) return 23;
    if (word == 2) raise(SIGTERM);
    if (word == 3) for (;;) pause();
    if (word == 4) return write(1, "short", 5) != 5;
    uint64_t frame[2] = {word == 5 ? 7 : 0, 42};
    return write(1, frame, 16) != 16;
}

int main(int argc, char **argv) {
    if (argc == 1) return fault();
    assert(argc == 2);
    uint64_t result = 0;
    int expected[] = {0, 23, 256 + SIGTERM, RAT_TIMEOUT, RAT_PROTOCOL, RAT_PROTOCOL};
    for (int i = 1; i <= 5; ++i) {
        assert(rat_call_u64(argv[0], i, NULL, NULL, i == 3 ? 150 : 5000, &result) == expected[i]);
        assert(!result);
    }
    assert(rat_call_u64(argv[0], 0, NULL, NULL, 5000, &result) == 0 && result == 42);
    assert(waitpid(-1, NULL, WNOHANG) < 0);
    puts("PASS timeout, signal, exit, short read, wrong tag and recovery");
}
