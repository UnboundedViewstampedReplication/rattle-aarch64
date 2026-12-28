// SPDX-License-Identifier: Apache-2.0
/* What insert.c and trace.c write down and check.py reads. */
#include <stdint.h>

struct record {
    int32_t fd, error; /* the error is the system's own number, 0 if there was none */
    uint64_t asked;    /* the program's count, also if the call was made with less */
    int64_t taken;     /* the answer, -1 after an error */
};

struct header {
    uint64_t writes; /* records that follow */
    uint64_t calls;  /* all system calls of the program, 0 if it ended before they were read */
    uint64_t probe;  /* on a Mac, how many the kernel counted for PROBES known ones */
};

enum { PROBES = 1000 };
