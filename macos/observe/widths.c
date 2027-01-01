// SPDX-License-Identifier: Apache-2.0
// Two threads reach one 64-bit word with 32-bit and 64-bit instructions. One line for each case:
// kind order writer-bits reader-bits half attempts seen forbidden
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

// ORDERED is what Rattle's code uses: stlr and ldar. RELAXED is swp and ldr, UNFENCED str and ldr.
enum order { ORDERED, RELAXED, UNFENCED };
static const char *const ORDERS[] = {"ordered", "relaxed", "unfenced"};
enum kind { MESSAGE, BUFFER, WITHIN, ADD };
static const char *const KINDS[] = {"message", "buffer", "within", "add"};

struct line { _Alignas(128) uint64_t word; };
static struct line a, b, data;
static _Alignas(128) atomic_long go;
static _Alignas(128) atomic_long done;
static enum kind kind;
static enum order order;
static int bits[2], half;
static long rounds;
static uint64_t read0, read1, read_data;

// Writes `value` to the 32-bit half `half` of the word, or the same bits to the whole word.
static inline void put(uint64_t *word, int width, int at, enum order how, uint32_t value) {
    uint32_t *low = (uint32_t *)word + at;
    uint64_t whole = (uint64_t)value << (32 * at), old;
    uint32_t old32;
    if (width == 32 && how == ORDERED) __asm__ volatile("stlr %w0, [%1]" :: "r"(value), "r"(low) : "memory");
    else if (width == 32 && how == RELAXED) __asm__ volatile("swp %w1, %w0, [%2]" : "=&r"(old32) : "r"(value), "r"(low) : "memory");
    else if (width == 32) __asm__ volatile("str %w0, [%1]" :: "r"(value), "r"(low) : "memory");
    else if (how == ORDERED) __asm__ volatile("stlr %0, [%1]" :: "r"(whole), "r"(word) : "memory");
    else if (how == RELAXED) __asm__ volatile("swp %1, %0, [%2]" : "=&r"(old) : "r"(whole), "r"(word) : "memory");
    else __asm__ volatile("str %0, [%1]" :: "r"(whole), "r"(word) : "memory");
}

// Reads the half, or the whole word and takes the half from it.
static inline uint64_t get(uint64_t *word, int width, int at, enum order how) {
    uint32_t *low = (uint32_t *)word + at, value32;
    uint64_t value;
    if (width == 32) {
        if (how == ORDERED) __asm__ volatile("ldar %w0, [%1]" : "=r"(value32) : "r"(low) : "memory");
        else __asm__ volatile("ldr %w0, [%1]" : "=r"(value32) : "r"(low) : "memory");
        return value32;
    }
    if (how == ORDERED) __asm__ volatile("ldar %0, [%1]" : "=r"(value) : "r"(word) : "memory");
    else __asm__ volatile("ldr %0, [%1]" : "=r"(value) : "r"(word) : "memory");
    return value;
}

// Adds one to the half, through 32 bits or through all 64. UNFENCED is a load, an add and a store.
static inline void add(uint64_t *word, int width, int at, enum order how) {
    uint32_t *low = (uint32_t *)word + at, one32 = 1, old32;
    uint64_t one = 1ull << (32 * at), old;
    if (width == 32 && how == ORDERED) __asm__ volatile("ldaddal %w1, %w0, [%2]" : "=&r"(old32) : "r"(one32), "r"(low) : "memory");
    else if (width == 32 && how == RELAXED) __asm__ volatile("ldadd %w1, %w0, [%2]" : "=&r"(old32) : "r"(one32), "r"(low) : "memory");
    else if (width == 32) __asm__ volatile("ldr %w0, [%1]\n\tadd %w0, %w0, #1\n\tstr %w0, [%1]" : "=&r"(old32) : "r"(low) : "memory");
    else if (how == ORDERED) __asm__ volatile("ldaddal %1, %0, [%2]" : "=&r"(old) : "r"(one), "r"(word) : "memory");
    else if (how == RELAXED) __asm__ volatile("ldadd %1, %0, [%2]" : "=&r"(old) : "r"(one), "r"(word) : "memory");
    else __asm__ volatile("ldr %0, [%1]\n\tadd %0, %0, %2\n\tstr %0, [%1]" : "=&r"(old) : "r"(word), "r"(one) : "memory");
}

// A short wait of varying length, so that the two threads meet at different points.
static inline void wait_a_little(unsigned *seed) {
    *seed = *seed * 1103515245 + 12345;
    for (unsigned i = (*seed >> 16) % 24; i; i--) __asm__ volatile("nop");
}

static void body(int me, unsigned *seed) {
    wait_a_little(seed);
    if (kind == MESSAGE) {
        if (me == 0) {
            __asm__ volatile("str %w1, [%0]" :: "r"(&data.word), "r"(1) : "memory");
            put(&a.word, bits[0], half, order, 1);
        } else {
            read1 = get(&a.word, bits[1], half, order);
            __asm__ volatile("ldr %0, [%1]" : "=r"(read_data) : "r"(&data.word) : "memory");
        }
    } else if (kind == WITHIN) {
        // The data is the other half of the flag's own word.
        if (me == 0) {
            put(&a.word, 32, !half, UNFENCED, 1);
            put(&a.word, 32, half, order, 1);
        } else {
            read1 = get(&a.word, 64, 0, order);
        }
    } else if (kind == BUFFER) {
        if (me == 0) {
            put(&a.word, bits[0], half, order, 1);
            read0 = get(&b.word, bits[1], half, order);
        } else {
            put(&b.word, bits[1], half, order, 1);
            read1 = get(&a.word, bits[0], half, order);
        }
    }
}

static void *second(void *unused) {
    unsigned seed = 7;
    for (long round = 1; round <= rounds; round++) {
        while (atomic_load_explicit(&go, memory_order_acquire) != round) {}
        body(1, &seed);
        atomic_store_explicit(&done, round, memory_order_release);
    }
    return unused;
}

static atomic_int arrived;
static void *adder(void *argument) {
    int me = (int)(intptr_t)argument;
    atomic_fetch_add(&arrived, 1);
    while (atomic_load(&arrived) != 2) {}
    for (long i = 0; i < rounds; i++) add(&a.word, bits[me], half, order);
    return 0;
}

static void run(enum kind k, enum order o, int writer, int reader, int at) {
    kind = k, order = o, bits[0] = writer, bits[1] = reader, half = at;
    long seen = 0, forbidden = 0;
    pthread_t other;
    a.word = b.word = data.word = 0;
    if (kind == ADD) {
        pthread_t first;
        atomic_store(&arrived, 0);
        pthread_create(&first, 0, adder, (void *)0);
        pthread_create(&other, 0, adder, (void *)1);
        pthread_join(first, 0);
        pthread_join(other, 0);
        uint64_t expected = (uint64_t)(2 * rounds) << (32 * at);
        seen = (a.word >> (32 * at)) & 0xffffffff;
        forbidden = (long)((expected - a.word) >> (32 * at)); // increments that were lost
    } else {
        unsigned seed = 1;
        atomic_store(&go, 0);
        atomic_store(&done, 0);
        pthread_create(&other, 0, second, 0);
        for (long round = 1; round <= rounds; round++) {
            a.word = b.word = data.word = 0;
            atomic_store_explicit(&go, round, memory_order_release);
            body(0, &seed);
            while (atomic_load_explicit(&done, memory_order_acquire) != round) {}
            if (kind == MESSAGE) {
                seen += read1 != 0;
                forbidden += read1 != 0 && read_data == 0;
            } else if (kind == WITHIN) {
                int flag = ((read1 >> (32 * half)) & 0xffffffff) != 0;
                seen += flag;
                forbidden += flag && ((read1 >> (32 * !half)) & 0xffffffff) == 0;
            } else {
                seen += read0 != 0 || read1 != 0;
                forbidden += read0 == 0 && read1 == 0; // each thread missed the other's write
            }
        }
        pthread_join(other, 0);
    }
    printf("%s %s %d %d %s %ld %ld %ld\n", KINDS[kind], ORDERS[order], writer, reader,
           at ? "high" : "low", rounds, seen, forbidden);
    fflush(stdout);
}

int main(int argc, char **argv) {
    rounds = argc > 1 ? atol(argv[1]) : 1000000;
    for (enum order o = ORDERED; o <= UNFENCED; o++)
        for (int at = 0; at < 2; at++) {
            for (int writer = 32; writer <= 64; writer += 32) {
                run(MESSAGE, o, writer, 96 - writer, at);
                run(BUFFER, o, writer, 96 - writer, at);
                run(ADD, o, writer, 96 - writer, at);
            }
            run(WITHIN, o, 32, 64, at);
        }
    return 0;
}
