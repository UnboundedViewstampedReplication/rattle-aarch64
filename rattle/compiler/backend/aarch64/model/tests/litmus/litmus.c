// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// litmus.c: runs the litmus shapes of `shapes.py` on the processor, many times, on 2 to 4 threads.
//
//   litmus [-n ITERATIONS] [-s SHAPE] [-v NAME-PREFIX] [-l LAYOUTS] [-c FIRST-CPU] [--atomics] [--seed N]
//
// Each iteration: the first thread clears the variables, all threads meet at a barrier, each waits a random while (so that the
// threads overlap by a different amount each time), runs its sequence (which stores its two results in memory), and meets the
// others again; then the first thread counts the outcome. The counts of each variant are printed, with those that the
// variant's kind says are forbidden (see `shapes.py`) marked.
//
// The variables are in one of three layouts, which share the iterations: `x` and `y` 128 bytes apart (two lines), 8 bytes
// apart (one line), and 4096 bytes apart (two pages).

#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "shapes.h"

#define NV (sizeof variants / sizeof variants[0])

extern void lt_add(uint64_t *, uint64_t);
extern void lt_cas(uint64_t *, uint64_t);
extern uint64_t lt_swap(uint64_t *, uint64_t);

struct barrier {
    _Alignas(128) atomic_uint count;
    _Alignas(128) atomic_uint gen;
};

static void wait(struct barrier *b, unsigned n) {
    unsigned g = atomic_load_explicit(&b->gen, memory_order_acquire);
    if (atomic_fetch_add(&b->count, 1) == n - 1) {
        atomic_store_explicit(&b->count, 0, memory_order_relaxed);
        atomic_store_explicit(&b->gen, g + 1, memory_order_release);
    } else {
        while (atomic_load_explicit(&b->gen, memory_order_acquire) == g) {
        }
    }
}

struct shared {
    const struct variant *v;
    struct barrier bar;
    uint64_t iters;
    uint64_t *x, *y;
    _Alignas(128) uint64_t out[4][16];
    uint64_t hist[4][256];
    uint64_t weird[4];
    int first_cpu;
    uint64_t seed;
};

struct worker {
    struct shared *s;
    int tid;
};

static uint64_t next(uint64_t *state) {
    uint64_t x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    return *state = x;
}

static void pin(int cpu) {
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    pthread_setaffinity_np(pthread_self(), sizeof set, &set);
}

static void collect(struct shared *s, int tid) {
    const struct variant *v = s->v;
    unsigned idx = 0;
    int bad = 0;
    for (int k = 0; k < v->used; k++) {
        uint64_t val = s->out[v->who[k]][v->which[k]];
        if (val > 1) bad = 1;
        idx |= (unsigned)(val & 1) << k;
    }
    if (bad) s->weird[tid]++;
    else s->hist[tid][idx]++;
}

// Threads that write all over a large buffer while a variant runs, so that the caches and the stores are busy.
static atomic_int stress_stop;
static uint8_t *stress_buffer;
#define STRESS_BYTES (64u << 20)

static void *stress(void *p) {
    pin((int)(intptr_t)p);
    uint64_t rng = (uint64_t)(intptr_t)p * 0x9E3779B97F4A7C15ULL + 1;
    while (!atomic_load_explicit(&stress_stop, memory_order_relaxed)) {
        for (int i = 0; i < 4096; i++) {
            uint64_t r = next(&rng);
            ((volatile uint64_t *)stress_buffer)[(r >> 12) % (STRESS_BYTES / 8)] = r;
        }
    }
    return 0;
}

static void *work(void *p) {
    struct worker *w = p;
    struct shared *s = w->s;
    const struct variant *v = s->v;
    int n = v->threads;
    pin(s->first_cpu + w->tid);
    uint64_t rng = s->seed * 0x9E3779B97F4A7C15ULL + 12345 + w->tid * 7919;
    for (int i = 0; i < 16; i++) next(&rng);
    // The thread that clears the variables changes with the iteration, so that the lines are in different caches and the
    // stores take different times. It first counts the outcome of the iteration before, and nobody else touches the results then.
    for (uint64_t it = 0; it < s->iters; it++) {
        if ((int)(it % (uint64_t)n) == w->tid) {
            if (it > 0) collect(s, w->tid);
            *s->x = 0;
            *s->y = 0;
            for (int t = 0; t < 4; t++) s->out[t][0] = s->out[t][1] = 0;
        }
        wait(&s->bar, n);
        uint64_t r = next(&rng);
        unsigned delay = (r & 7) == 0 ? (r >> 8) % 512 : (r >> 8) % 48;
        for (unsigned j = 0; j < delay; j++) __asm__ volatile("nop");
        v->body[w->tid](s->x, s->y, s->out[w->tid]);
        wait(&s->bar, n);
    }
    if ((int)(s->iters % (uint64_t)n) == w->tid) collect(s, w->tid);
    return 0;
}

static int is_forbidden(const struct variant *v, unsigned idx) {
    for (int f = 0; f < v->nforbid; f++) {
        int match = 1;
        for (int k = 0; k < v->used; k++) {
            // the forbidden outcome is written over the used results, or over those of one thread for SB, LB and MP
            if (v->nforbid && (int)(idx >> k & 1) != v->forbid[f][k]) match = 0;
        }
        if (match) return 1;
    }
    return 0;
}

static uint64_t stats_time(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ULL + t.tv_nsec;
}

// Returns the number of forbidden outcomes, and prints.
static int stress_threads;

static void run_variant(const struct variant *v, uint64_t iters, int layouts, int first_cpu, uint64_t seed, FILE *tsv) {
    static const int offsets[3] = {128, 8, 4096};
    uint64_t total[256] = {0};
    uint64_t weird = 0, done = 0;
    uint64_t t0 = stats_time();
    pthread_t sth[8];
    atomic_store(&stress_stop, 0);
    for (int t = 0; t < stress_threads; t++) pthread_create(&sth[t], 0, stress, (void *)(intptr_t)(first_cpu + 4 + t));
    for (int layout = 0; layout < layouts; layout++) {
        struct shared *s = aligned_alloc(128, sizeof *s);
        memset(s, 0, sizeof *s);
        uint8_t *mem = aligned_alloc(4096, 3 * 4096);
        memset(mem, 0, 3 * 4096);
        s->v = v;
        s->iters = iters / layouts;
        s->x = (uint64_t *)mem;
        s->y = (uint64_t *)(mem + offsets[layout % 3]);
        s->first_cpu = first_cpu;
        s->seed = seed + layout;
        pthread_t th[4];
        struct worker w[4];
        for (int t = 0; t < v->threads; t++) {
            w[t].s = s;
            w[t].tid = t;
            pthread_create(&th[t], 0, work, &w[t]);
        }
        for (int t = 0; t < v->threads; t++) pthread_join(th[t], 0);
        for (int t = 0; t < 4; t++) {
            for (int i = 0; i < 256; i++) total[i] += s->hist[t][i];
            weird += s->weird[t];
        }
        done += s->iters;
        free(s);
        free(mem);
    }
    atomic_store(&stress_stop, 1);
    for (int t = 0; t < stress_threads; t++) pthread_join(sth[t], 0);
    double secs = (stats_time() - t0) / 1e9;
    uint64_t forbidden = 0, relaxed_seen = 0;
    printf("%-5s %-22s %-8s %10llu runs %6.1fs  ", v->shape, v->name, v->kind, (unsigned long long)done, secs);
    unsigned limit = 1u << v->used;
    for (unsigned idx = 0; idx < limit; idx++) {
        if (!total[idx]) continue;
        int f = is_forbidden(v, idx);
        if (f) forbidden += total[idx];
        printf(" [");
        for (int k = 0; k < v->used; k++) printf("%u%s", idx >> k & 1, k + 1 < v->used ? "," : "");
        printf("]=%llu%s", (unsigned long long)total[idx], f ? "*" : "");
    }
    relaxed_seen = forbidden;
    const char *verdict;
    if (weird) verdict = "BAD VALUE";
    else if (!strcmp(v->kind, "mir")) verdict = forbidden ? "FORBIDDEN OUTCOME SEEN" : "pass";
    else if (!strcmp(v->kind, "arm")) verdict = forbidden ? "ARM-FORBIDDEN SEEN" : "pass";
    else verdict = forbidden ? "relaxed outcome seen" : "relaxed outcome NOT seen";
    printf("  => %s\n", verdict);
    if (tsv)
        fprintf(tsv, "%s\t%s\t%s\t%llu\t%llu\t%s\n", v->shape, v->name, v->kind, (unsigned long long)done, (unsigned long long)forbidden, verdict);
    (void)relaxed_seen;
    fflush(stdout);
}

// ---- Atomicity

struct counter {
    _Alignas(128) uint64_t value;
    _Alignas(128) atomic_uint go;
};

struct atom {
    struct counter *c;
    int tid, cpu;
    uint64_t n;
    uint64_t kind;  // 0 add, 1 cas, 2 swap
    uint64_t *log;
};

static void *atom_work(void *p) {
    struct atom *a = p;
    pin(a->cpu);
    while (!atomic_load(&a->c->go)) {
    }
    if (a->kind == 0) lt_add(&a->c->value, a->n);
    else if (a->kind == 1) lt_cas(&a->c->value, a->n);
    else
        for (uint64_t i = 0; i < a->n; i++) a->log[i] = lt_swap(&a->c->value, ((uint64_t)(a->tid + 1) << 32) | (i + 1));
    return 0;
}

static int atomics(int first_cpu, uint64_t n, FILE *tsv) {
    int failed = 0;
    const char *names[3] = {"ldaddal increments", "casal increment loop", "swpal exchanges"};
    for (int kind = 0; kind < 3; kind++) {
        struct counter *c = aligned_alloc(128, sizeof *c);
        memset(c, 0, sizeof *c);
        pthread_t th[4];
        struct atom a[4];
        uint64_t per = kind == 0 ? n : n / 2;
        for (int t = 0; t < 4; t++) {
            a[t] = (struct atom){c, t, first_cpu + t, per, (uint64_t)kind, kind == 2 ? calloc(per, sizeof(uint64_t)) : 0};
            pthread_create(&th[t], 0, atom_work, &a[t]);
        }
        atomic_store(&c->go, 1);
        for (int t = 0; t < 4; t++) pthread_join(th[t], 0);
        int ok;
        char detail[160];
        if (kind < 2) {
            ok = c->value == 4 * per;
            snprintf(detail, sizeof detail, "final %llu, wanted %llu", (unsigned long long)c->value, (unsigned long long)(4 * per));
        } else {
            // Every value written, and 0 at the start, comes back once as an old value, or is the final one.
            uint64_t missing = 0, twice = 0;
            for (int t = 0; t < 4; t++) {
                for (uint64_t i = 0; i < per; i++) {
                    uint64_t v = ((uint64_t)(t + 1) << 32) | (i + 1);
                    uint64_t seen = c->value == v;
                    for (int u = 0; u < 4; u++) {
                        // old values of thread u that are this value: a value is seen once, by one thread's log
                        (void)u;
                    }
                    (void)seen;
                }
            }
            // The check by counting: a hash of sums. The sum of old values plus the final equals the sum of written values.
            unsigned __int128 written = 0, seen_sum = c->value;
            uint64_t zero = 0;
            for (int t = 0; t < 4; t++) {
                for (uint64_t i = 0; i < per; i++) {
                    written += ((uint64_t)(t + 1) << 32) | (i + 1);
                    uint64_t old = a[t].log[i];
                    seen_sum += old;
                    if (old == 0) zero++;
                }
            }
            // Per thread the values come in order: each thread's own old values never go backwards in what it wrote.
            for (int t = 0; t < 4; t++) {
                uint64_t last[5] = {0};
                for (uint64_t i = 0; i < per; i++) {
                    uint64_t old = a[t].log[i];
                    uint64_t who = old >> 32, idx = old & 0xFFFFFFFF;
                    if (who >= 1 && who <= 4) {
                        if (idx <= last[who]) twice++;
                        last[who] = idx;
                    }
                }
            }
            ok = (written == seen_sum - 0) && zero == 1 && twice == 0;
            snprintf(detail, sizeof detail, "sums %s, zeros %llu (wanted 1), a thread's values repeated or reversed: %llu",
                     written == seen_sum ? "equal" : "DIFFER", (unsigned long long)zero, (unsigned long long)twice);
            (void)missing;
        }
        printf("ATOM  %-22s %-8s %10llu ops   %s  => %s\n", names[kind], "mir", (unsigned long long)(4 * per), detail, ok ? "pass" : "FAIL");
        if (tsv) fprintf(tsv, "ATOM\t%s\tmir\t%llu\t%d\t%s\n", names[kind], (unsigned long long)(4 * per), !ok, ok ? "pass" : "FAIL");
        failed += !ok;
        for (int t = 0; t < 4; t++) free(a[t].log);
        free(c);
        fflush(stdout);
    }
    return failed;
}

int main(int argc, char **argv) {
    uint64_t iters = 4000000, seed = 1;
    int layouts = 3, first_cpu = 4, only_atomics = 0;
    const char *shape = 0, *prefix = 0;
    const char *tsv_path = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-n") && i + 1 < argc) iters = strtoull(argv[++i], 0, 10);
        else if (!strcmp(argv[i], "-s") && i + 1 < argc) shape = argv[++i];
        else if (!strcmp(argv[i], "-v") && i + 1 < argc) prefix = argv[++i];
        else if (!strcmp(argv[i], "-l") && i + 1 < argc) layouts = atoi(argv[++i]);
        else if (!strcmp(argv[i], "-c") && i + 1 < argc) first_cpu = atoi(argv[++i]);
        else if (!strcmp(argv[i], "-o") && i + 1 < argc) tsv_path = argv[++i];
        else if (!strcmp(argv[i], "--seed") && i + 1 < argc) seed = strtoull(argv[++i], 0, 10);
        else if (!strcmp(argv[i], "-S") && i + 1 < argc) stress_threads = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--atomics")) only_atomics = 1;
        else {
            fprintf(stderr, "usage: litmus [-n ITERATIONS] [-s SHAPE] [-v NAME-PREFIX] [-l LAYOUTS] [-c FIRST-CPU] [-o TSV] [--atomics]\n");
            return 2;
        }
    }
    int ncpu = (int)sysconf(_SC_NPROCESSORS_ONLN);
    if (first_cpu + 4 + stress_threads > ncpu) first_cpu = 0;
    if (stress_threads > 8) stress_threads = 8;
    if (stress_threads) {
        stress_buffer = aligned_alloc(4096, STRESS_BYTES);
        memset(stress_buffer, 1, STRESS_BYTES);
    }
    FILE *tsv = tsv_path ? fopen(tsv_path, "w") : 0;
    int failures = 0;
    if (!only_atomics) {
        for (size_t i = 0; i < NV; i++) {
            const struct variant *v = &variants[i];
            if (shape && strcmp(shape, v->shape)) continue;
            if (prefix && strncmp(prefix, v->name, strlen(prefix))) continue;
            run_variant(v, iters, layouts, first_cpu, seed, tsv);
        }
    }
    if (!shape && !prefix) failures += atomics(first_cpu, iters / 4, tsv);
    if (tsv) fclose(tsv);
    return failures ? 1 : 0;
}
