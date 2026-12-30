// SPDX-License-Identifier: Apache-2.0
// fmla (4s, 2d) against one scalar fmadd for each lane: result bits and FPSR's cumulative flags.
// ./fma SEED RANDOM_TRIPLES [plant]     plant: the scalar side gets addend and first factor swapped
#include <arm_neon.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define FLAGS 0x9fu /* IOC DZC OFC UFC IXC IDC */
static uint64_t state, differences, shown;
static uint64_t next(void) { state ^= state << 13; state ^= state >> 7; state ^= state << 17; return state; }
static int plant;
static uint64_t flag_seen[2];

static void one4s(const uint32_t a[4], const uint32_t n[4], const uint32_t m[4]) {
    uint32x4_t va = vld1q_u32(a), vn = vld1q_u32(n), vm = vld1q_u32(m), d = va, x, y, z, w;
    uint64_t fv, fs;
    __asm__ volatile("msr fpsr, xzr\n fmla %0.4s, %2.4s, %3.4s\n mrs %1, fpsr" : "+w"(d), "=r"(fv) : "w"(vn), "w"(vm));
    uint32x4_t ad = plant ? vn : va, fa = plant ? va : vn;
    uint32x4_t a0 = vdupq_laneq_u32(ad, 0), a1 = vdupq_laneq_u32(ad, 1), a2 = vdupq_laneq_u32(ad, 2), a3 = vdupq_laneq_u32(ad, 3);
    uint32x4_t n0 = vdupq_laneq_u32(fa, 0), n1 = vdupq_laneq_u32(fa, 1), n2 = vdupq_laneq_u32(fa, 2), n3 = vdupq_laneq_u32(fa, 3);
    uint32x4_t m0 = vdupq_laneq_u32(vm, 0), m1 = vdupq_laneq_u32(vm, 1), m2 = vdupq_laneq_u32(vm, 2), m3 = vdupq_laneq_u32(vm, 3);
    __asm__ volatile("msr fpsr, xzr\n fmadd %s0, %s5, %s6, %s7\n fmadd %s1, %s8, %s9, %s10\n"
                     " fmadd %s2, %s11, %s12, %s13\n fmadd %s3, %s14, %s15, %s16\n mrs %4, fpsr"
                     : "=&w"(x), "=&w"(y), "=&w"(z), "=&w"(w), "=&r"(fs)
                     : "w"(n0), "w"(m0), "w"(a0), "w"(n1), "w"(m1), "w"(a1), "w"(n2), "w"(m2), "w"(a2), "w"(n3), "w"(m3), "w"(a3));
    uint32_t got[4], want[4] = {vgetq_lane_u32(x, 0), vgetq_lane_u32(y, 0), vgetq_lane_u32(z, 0), vgetq_lane_u32(w, 0)};
    vst1q_u32(got, d);
    flag_seen[0] |= fv & FLAGS;
    if (memcmp(got, want, 16) || (fv & FLAGS) != (fs & FLAGS)) {
        differences++;
        if (shown++ < 3) for (int i = 0; i < 4; i++)
            printf("  lane %d a=%08x n=%08x m=%08x fmla=%08x fmadd=%08x flags %02llx/%02llx\n", i, a[i], n[i], m[i], got[i], want[i], fv & FLAGS, fs & FLAGS);
    }
}

static void one2d(const uint64_t a[2], const uint64_t n[2], const uint64_t m[2]) {
    uint64x2_t va = vld1q_u64(a), vn = vld1q_u64(n), vm = vld1q_u64(m), d = va, x, y;
    uint64_t fv, fs;
    __asm__ volatile("msr fpsr, xzr\n fmla %0.2d, %2.2d, %3.2d\n mrs %1, fpsr" : "+w"(d), "=r"(fv) : "w"(vn), "w"(vm));
    uint64x2_t ad = plant ? vn : va, fa = plant ? va : vn;
    uint64x2_t a0 = vdupq_laneq_u64(ad, 0), a1 = vdupq_laneq_u64(ad, 1), n0 = vdupq_laneq_u64(fa, 0), n1 = vdupq_laneq_u64(fa, 1),
               m0 = vdupq_laneq_u64(vm, 0), m1 = vdupq_laneq_u64(vm, 1);
    __asm__ volatile("msr fpsr, xzr\n fmadd %d0, %d3, %d4, %d5\n fmadd %d1, %d6, %d7, %d8\n mrs %2, fpsr"
                     : "=&w"(x), "=&w"(y), "=&r"(fs) : "w"(n0), "w"(m0), "w"(a0), "w"(n1), "w"(m1), "w"(a1));
    uint64_t got[2], want[2] = {vgetq_lane_u64(x, 0), vgetq_lane_u64(y, 0)};
    vst1q_u64(got, d);
    flag_seen[1] |= fv & FLAGS;
    if (memcmp(got, want, 16) || (fv & FLAGS) != (fs & FLAGS)) {
        differences++;
        if (shown++ < 3) for (int i = 0; i < 2; i++)
            printf("  lane %d a=%016llx n=%016llx m=%016llx fmla=%016llx fmadd=%016llx flags %02llx/%02llx\n", i, a[i], n[i], m[i], got[i], want[i], fv & FLAGS, fs & FLAGS);
    }
}

// Signed: zeros, ones, one ulp off one, infinities, smallest and largest subnormal and normal,
// quiet NaNs (default and two other payloads), signalling NaNs (two payloads).
static uint64_t special[64];
static int specials(int exp, int frac) {
    uint64_t top = (1ull << exp) - 1, f = (1ull << frac) - 1, quiet = 1ull << (frac - 1), bias = top >> 1;
    uint64_t v[] = {0, bias << frac, (bias << frac) | 1, ((bias - 1) << frac) | f, top << frac, 1, f, 1ull << frac,
                    ((top - 1) << frac) | f, (top << frac) | quiet, (top << frac) | quiet | 0x1234, (top << frac) | quiet | 0x5678,
                    (top << frac) | 1, (top << frac) | 0x2345};
    int c = 0;
    for (unsigned i = 0; i < sizeof v / 8; i++) { special[c++] = v[i]; special[c++] = v[i] | 1ull << (exp + frac); }
    return c;
}

// One random operand set: any bits; or moderate exponents with the addend near minus the product; or near the ends.
static void draw4s(uint32_t *a, uint32_t *n, uint32_t *m) {
    uint64_t r = next(), s = next();
    *n = r; *m = r >> 32; *a = s;
    int kind = (s >> 32) % 4;
    if (kind >= 1) {
        uint32_t e1 = kind == 1 ? 100 + (s >> 40) % 56 : kind == 2 ? 40 + (s >> 40) % 40 : 170 + (s >> 40) % 30;
        uint32_t e2 = kind == 1 ? 100 + (s >> 48) % 56 : kind == 2 ? 40 + (s >> 48) % 40 : 170 + (s >> 48) % 30;
        *n = (*n & 0x807fffff) | e1 << 23; *m = (*m & 0x807fffff) | e2 << 23;
        float x, y, p; memcpy(&x, n, 4); memcpy(&y, m, 4); p = -(x * y);
        uint32_t b; memcpy(&b, &p, 4);
        *a = (s >> 56) & 1 ? b + (int)((s >> 57) % 9) - 4 : (*a & 0x807fffff) | ((e1 + e2 - 127 > 254 ? 254 : e1 + e2 < 128 ? 0 : e1 + e2 - 127) << 23);
    }
}
static void draw2d(uint64_t *a, uint64_t *n, uint64_t *m) {
    *n = next(); *m = next(); *a = next();
    uint64_t s = next();
    int kind = s % 4;
    if (kind >= 1) {
        int e1 = kind == 1 ? 960 + (s >> 8) % 128 : kind == 2 ? 480 + (s >> 8) % 100 : 1500 + (s >> 8) % 100;
        int e2 = kind == 1 ? 960 + (s >> 24) % 128 : kind == 2 ? 480 + (s >> 24) % 100 : 1500 + (s >> 24) % 100;
        *n = (*n & 0x800fffffffffffffull) | (uint64_t)e1 << 52; *m = (*m & 0x800fffffffffffffull) | (uint64_t)e2 << 52;
        double x, y, p; memcpy(&x, n, 8); memcpy(&y, m, 8); p = -(x * y);
        uint64_t b; memcpy(&b, &p, 8);
        int e = e1 + e2 - 1023; e = e > 2046 ? 2046 : e < 0 ? 0 : e;
        *a = (s >> 40) & 1 ? b + (int64_t)((s >> 41) % 9) - 4 : (*a & 0x800fffffffffffffull) | (uint64_t)e << 52;
    }
}

int main(int argc, char **argv) {
    if (argc < 3) return 2;
    uint64_t seed = strtoull(argv[1], 0, 0), random_triples = strtoull(argv[2], 0, 0), fpcr;
    plant = argc > 3 && !strcmp(argv[3], "plant");
    __asm__ volatile("msr fpcr, xzr");
    __asm__ volatile("mrs %0, fpcr" : "=r"(fpcr));
    printf("FPCR %llx, seed %llu%s\n", fpcr, seed, plant ? ", PLANT: addend and first factor swapped on the scalar side" : "");
    state = seed * 0x9e3779b97f4a7c15ull | 1;
    for (int wide = 0; wide < 2; wide++) {
        int lanes = wide ? 2 : 4, c = wide ? specials(11, 52) : specials(8, 23);
        differences = shown = 0;
        uint32_t a[4], n[4], m[4]; uint64_t A[2], N[2], M[2];
        uint64_t same = 0, mixed = 0, pairs = 0;
        // every triple in all lanes at once, so the flags are that triple's own
        for (int i = 0; i < c; i++) for (int j = 0; j < c; j++) for (int k = 0; k < c; k++, same++) {
            for (int l = 0; l < lanes; l++) if (wide) A[l] = special[i], N[l] = special[j], M[l] = special[k];
                                            else a[l] = special[i], n[l] = special[j], m[l] = special[k];
            if (wide) one2d(A, N, M); else one4s(a, n, m);
        }
        // every triple in each lane, with other triples beside it
        uint64_t total = (uint64_t)c * c * c;
        for (uint64_t t = 0; t < total; t++, mixed++) {
            for (int l = 0; l < lanes; l++) {
                uint64_t u = (t + (uint64_t)l * 7919) % total;
                if (wide) A[l] = special[u / c / c], N[l] = special[u / c % c], M[l] = special[u % c];
                else a[l] = special[u / c / c], n[l] = special[u / c % c], m[l] = special[u % c];
            }
            if (wide) one2d(A, N, M); else one4s(a, n, m);
        }
        for (uint64_t t = 0; t < random_triples; t += lanes, pairs += lanes) {
            for (int l = 0; l < lanes; l++) if (wide) draw2d(&A[l], &N[l], &M[l]); else draw4s(&a[l], &n[l], &m[l]);
            // now and then one special value in a random place
            uint64_t r = next();
            if (r % 16 == 0) { int l = (r >> 8) % lanes, p = (r >> 16) % 3; uint64_t v = special[(r >> 24) % c];
                if (wide) (p == 0 ? A : p == 1 ? N : M)[l] = v; else (p == 0 ? a : p == 1 ? n : m)[l] = v; }
            if (wide) one2d(A, N, M); else one4s(a, n, m);
        }
        printf("%s: %d special values, %llu triples in all lanes alike, %llu vectors of mixed lanes, %llu random triples; flags seen %02llx; vectors that differ: %llu\n",
               wide ? "2d" : "4s", c, same, mixed, pairs, flag_seen[wide], differences);
    }
    return 0;
}
