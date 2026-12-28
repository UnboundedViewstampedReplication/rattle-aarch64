/* Calls the library's functions, from the main thread and from others. */
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

uint64_t sum_squares(uint32_t count);
size_t name_length(size_t index);

static uint64_t expected(uint32_t count) {
    uint64_t total = 0;
    for (uint32_t i = 0; i < count; i++) total += (uint64_t)i * i;
    return total;
}

static void *count_mistakes(void *unused) {
    (void)unused;
    uintptr_t mistakes = 0;
    for (uint32_t count = 0; count < 500; count++) mistakes += sum_squares(count) != expected(count);
    return (void *)mistakes;
}

int main(void) {
    pthread_t threads[4];
    uintptr_t wrong = 0;
    for (int i = 0; i < 4; i++)
        if (pthread_create(&threads[i], NULL, count_mistakes, NULL)) return 2;
    for (int i = 0; i < 4; i++) {
        void *mistakes;
        if (pthread_join(threads[i], &mistakes)) return 2;
        wrong += (uintptr_t)mistakes;
    }
    printf("squares %llu %llu\n", (unsigned long long)sum_squares(10),
           (unsigned long long)sum_squares(100000));
    printf("names %zu %zu %zu %zu\n", name_length(0), name_length(1), name_length(2), name_length(3));
    printf("wrong on threads: %zu\n", (size_t)wrong);
    return 0;
}
