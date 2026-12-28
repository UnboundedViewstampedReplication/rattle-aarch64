// SPDX-License-Identifier: Apache-2.0
/* Loads two instances of the fragile library, and has one of them panic.
     host MODE ONE TWO */
#include <assert.h>
#include <dlfcn.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include "fragile.h"

struct library {
    __typeof__(&try_count) count;
    __typeof__(&try_pick) pick;
    __typeof__(&try_refuse) refuse;
    __typeof__(&try_touch) touch;
    __typeof__(&try_sink) sink;
    __typeof__(&try_astray) astray;
    __typeof__(&fragile_panic) panic;
};

static struct library open_library(const char *path) {
    void *at = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!at) puts(dlerror());
    assert(at && !dlsym(at, "refuse"));
    return (struct library){dlsym(at, "try_count"), dlsym(at, "try_pick"), dlsym(at, "try_refuse"),
                            dlsym(at, "try_touch"), dlsym(at, "try_sink"), dlsym(at, "try_astray"),
                            dlsym(at, "fragile_panic")};
}

static struct library one, two;
static int traps;

static void on_trap(int number, siginfo_t *info, void *context) {
    (void)number, (void)info;
    traps++;
    ((ucontext_t *)context)->uc_mcontext->__ss.__pc += 4;
}

/* Uses both instances, waits until the first is retired, and ends. */
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static void *visitor(void *ready) {
    uint64_t n;
    assert(one.touch() && two.touch());
    pthread_mutex_unlock(ready);
    pthread_mutex_lock(&gate);
    assert(!one.count(&n) && two.count(&n));
    return NULL;
}

int main(int argc, char **argv) {
    const char *mode = argv[1];
    uint32_t values[] = {5, 6, 7}, value = 0;
    uint64_t n = 0;
    assert(argc == 4);
    setvbuf(stdout, NULL, _IONBF, 0);
    struct sigaction ours = {.sa_sigaction = on_trap, .sa_flags = SA_SIGINFO};
    if (strcmp(mode, "astray")) sigaction(SIGILL, &ours, NULL);
    one = open_library(argv[2]), two = open_library(argv[3]);

    if (!strcmp(mode, "astray")) return one.astray();  /* This ends the process. */

    assert(one.count(&n) && n == 1 && one.count(&n) && n == 2);
    assert(two.count(&n) && n == 1);
    assert(one.pick(values, 3, 2, &value) && value == 7 && one.refuse(6) && one.sink(1000, &n) && n == 1000);
    assert(!one.panic() && !two.panic());

    pthread_mutex_t ready = PTHREAD_MUTEX_INITIALIZER;
    pthread_t thread;
    pthread_mutex_lock(&gate), pthread_mutex_lock(&ready);
    pthread_create(&thread, NULL, visitor, &ready);
    pthread_mutex_lock(&ready);

    value = 1, n = 1;
    if (!strcmp(mode, "refuse")) assert(!one.refuse(7));
    else if (!strcmp(mode, "pick")) assert(!one.pick(values, 3, 9, &value));
    else assert(!strcmp(mode, "sink") && !one.sink(1ull << 40, &n));
    printf("%s", one.panic());

    /* Nothing is written for a refused call, and none is entered. */
    assert(!one.count(&n) && !one.pick(values, 3, 0, &value) && !one.touch() && value == 1 && n == 1);
    assert(!two.panic() && two.count(&n) && n == 2 && two.pick(values, 3, 1, &value) && value == 6);
    pthread_mutex_unlock(&gate);
    pthread_join(thread, NULL);
    assert(two.count(&n) && n == 4);

    __asm__("udf #0");  /* The host's own trap still goes to the host's handler. */
    assert(traps == 1);
    puts("the host goes on");
    return 0;
}
