// SPDX-License-Identifier: Apache-2.0
/* Linked against two Rattle dylibs. Each branch calls one of them: host shapes|tally */
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include "shapes.h"
#include "tally.h"

static void *marks(void *unused) {
    (void)unused;
    mark(7);
    return NULL;
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    if (!strcmp(argv[1], "shapes")) {
        printf("%llu %llu\n", (unsigned long long)squares(10), (unsigned long long)squares(1000));
    } else {
        tally(40);
        printf("%llu\n", (unsigned long long)tally(2));
        /* The library's thread local is dropped as a thread of the host ends. */
        pthread_t thread;
        printf("%llu ", (unsigned long long)ended());
        if (pthread_create(&thread, NULL, marks, NULL) || pthread_join(thread, NULL)) return 1;
        printf("%llu\n", (unsigned long long)ended());
    }
    return 0;
}
