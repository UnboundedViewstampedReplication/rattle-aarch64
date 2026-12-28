// SPDX-License-Identifier: Apache-2.0
// A C host of runs.rt. The argument is the status that it requires of the first run.
#include <stdio.h>
#include <stdlib.h>
#include "runs.h"

static void need(int held, const char *what) {
    if (held) return;
    fprintf(stderr, "host: %s\n", what);
    exit(1);
}

int main(int argc, char **argv) {
    uint8_t status = 0;
    int first = argc > 1 ? atoi(argv[1]) : 3;
    need(try_runs_run(&status), "the first run failed");
    printf("first run returned %u\n", status);
    fflush(stdout);
    need(status == first, "the first run didn't return the required status");
    need(try_runs_run(&status), "the second run failed");
    printf("second run returned %u\n", status);
    fflush(stdout);
    need(!try_runs_run(&status) && runs_panic(), "the third run didn't report its panic");
    printf("third run panicked, the host goes on\n");
    fflush(stdout);
    need(!try_runs_run(&status), "a run after a panic wasn't refused");
    printf("a fourth run is refused\n");
    return 0;
}
