/* A small shared library: it keeps state in thread-local storage, calls back into the program,
   starts a thread of its own and says when the process leaves. */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static __thread int counter = 100;

int host_count(void) { return ++counter; }

struct pair { double real; long whole; };

struct pair host_double(struct pair p) {
    p.real *= 2;
    p.whole *= 2;
    return p;
}

struct call { int (*work)(int); int argument, result; };

static void *run(void *given) {
    struct call *call = given;
    call->result = call->work(call->argument);
    return NULL;
}

/* Call into the program on a thread that this library started. */
int host_on_own_thread(int (*work)(int), int argument) {
    struct call call = {work, argument, -1};
    pthread_t thread;
    if (pthread_create(&thread, NULL, run, &call) || pthread_join(thread, NULL)) abort();
    return call.result;
}

static void at_exit(void) { puts("library: atexit handler ran"); }

void host_register(void) { atexit(at_exit); }

__attribute__((destructor)) static void leaving(void) { puts("library: destructor ran"); }
