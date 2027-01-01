// SPDX-License-Identifier: Apache-2.0
/* Has one static library and loads two dynamic ones that start when asked. Each has its own state.
     host MODE LEFT RIGHT */
#include <assert.h>
#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include "fixed.h"

struct library {
    __typeof__(&add) add;
    __typeof__(&visits) visits;
    void (*start)(void);
};

static struct library left, right;

static struct library open_library(const char *path, const char *start) {
    void *at = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!at) puts(dlerror());
    assert(at);
    return (struct library){dlsym(at, "add"), dlsym(at, "visits"), dlsym(at, start)};
}

static void *visitor(void *unused) {
    assert(visits() == 1 && left.visits() == 1 && right.visits() == 1 && right.visits() == 2);
    left.add(100);
    return unused;
}

int main(int argc, char **argv) {
    assert(argc == 4);
    setvbuf(stdout, NULL, _IONBF, 0);
    assert(add(5) == 5);
    left = open_library(argv[2], "left_start"), right = open_library(argv[3], "right_start");
    assert(left.add != right.add && left.add != add && left.start && right.start);

    if (!strcmp(argv[1], "early")) left.add(1);
    left.start();
    assert(left.add(1) == 1 && left.add(2) == 3 && add(5) == 10);
    if (!strcmp(argv[1], "other")) right.add(1);
    right.start();
    assert(right.add(10) == 10 && left.add(4) == 7 && add(5) == 15);

    assert(visits() == 1 && visits() == 2 && left.visits() == 1 && right.visits() == 1);
    pthread_t threads[8];
    for (int i = 0; i < 8; i++) pthread_create(&threads[i], NULL, visitor, NULL);
    for (int i = 0; i < 8; i++) pthread_join(threads[i], NULL);
    assert(visits() == 3 && left.visits() == 2 && right.visits() == 2);

    left.start();  /* The second start changes nothing. */
    assert(left.add(0) == 807 && right.add(0) == 10 && add(0) == 15);
    puts("three instances, three totals");
    return 0;
}
