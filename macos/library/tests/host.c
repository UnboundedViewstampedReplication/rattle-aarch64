#include <pthread.h>
#include <stdio.h>
#include "rattle_exports.h"

static void *elsewhere(void *result) {
    *(uint64_t *)result = app_total((const uint8_t *)"abc", 3);
    return NULL;
}

int main(void) {
    uint64_t stored = 0, other = 0;
    printf("add %llu\n", dep_add(19, 23));
    fflush(stdout);
    uint64_t total = app_total((const uint8_t *)"\1\2\3", 3);
    app_store(&stored, 1, 2, 3, 4, 5, 6, 7);
    pthread_t thread;
    if (pthread_create(&thread, NULL, elsewhere, &other) != 0) return 1;
    pthread_join(thread, NULL);
    printf("%llu %llu %llu %llu %llu\n", total, stored, other, dep_count(), dep_count());
    return 0;
}
