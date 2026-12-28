/* The calls of host.c, linked against the dylib, or with -DLOOKUP through dlopen and dlsym.
   -DMISSING also uses `rat_enter`, which the library has and doesn't export. */
#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include "rattle_exports.h"

void rat_enter(void);

#ifdef LOOKUP
static void *library;
static void *looked_up(const char *name) {
    void *found = dlsym(library, name);
    if (!found) {
        fprintf(stderr, "missing: %s\n", name);
        _Exit(3);
    }
    return found;
}
#define CALL(name) ((__typeof__(&name))looked_up(#name))
#else
#define CALL(name) name
#endif

static void *elsewhere(void *result) {
    *(uint64_t *)result = CALL(app_total)((const uint8_t *)"abc", 3);
    return NULL;
}

int main(int argc, char **argv) {
#ifdef LOOKUP
    if (argc != 2 || !(library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL))) {
        fprintf(stderr, "%s\n", argc == 2 ? dlerror() : "give the library's path");
        return 2;
    }
#else
    (void)argc, (void)argv;
#endif
#ifdef MISSING
    CALL(rat_enter)();
#endif
    uint64_t stored = 0, other = 0;
    printf("add %llu\n", CALL(dep_add)(19, 23));
    fflush(stdout);
    uint64_t total = CALL(app_total)((const uint8_t *)"\1\2\3", 3);
    CALL(app_store)(&stored, 1, 2, 3, 4, 5, 6, 7);
    pthread_t thread;
    if (pthread_create(&thread, NULL, elsewhere, &other) != 0) return 1;
    pthread_join(thread, NULL);
    printf("%llu %llu %llu %llu %llu\n", total, stored, other, CALL(dep_count)(), CALL(dep_count)());
    return 0;
}
