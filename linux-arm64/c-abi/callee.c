/* The C side of each function. Each weighs its arguments differently, so a swapped, lost or
   truncated one changes the result. */
#include "abi.h"

uint64_t c_ints(int8_t a, uint16_t b, int32_t c, uint64_t d, int64_t e, uint8_t f, int16_t g,
                uint32_t h, int64_t i, int8_t j, uint16_t k, int32_t l) {
    int64_t t = 1 * (int64_t)a + 2 * (int64_t)b + 3 * (int64_t)c + 4 * (int64_t)d + 5 * e
              + 6 * (int64_t)f + 7 * (int64_t)g + 8 * (int64_t)h + 9 * i + 10 * (int64_t)j
              + 11 * (int64_t)k + 12 * (int64_t)l;
    return (uint64_t)t;
}

double c_floats(double a, float b, double c, double d, float e, double f, double g, double h,
                float i, double j, float k) {
    return 1 * a + 2 * (double)b + 3 * c + 4 * d + 5 * (double)e + 6 * f + 7 * g + 8 * h
         + 9 * (double)i + 10 * j + 11 * (double)k;
}

double c_mixed(uint64_t a, double b, uint64_t c, float d, uint64_t e, double f, uint64_t g,
               double h, uint64_t i, double j, uint64_t k, double l, uint64_t m, double n,
               uint64_t o, double p, uint64_t q, float r, uint64_t s, double t) {
    uint64_t words = 1 * a + 3 * c + 5 * e + 7 * g + 9 * i + 11 * k + 13 * m + 15 * o + 17 * q + 19 * s;
    double reals = 2 * b + 4 * (double)d + 6 * f + 8 * h + 10 * j + 12 * l + 14 * n + 16 * p
                 + 18 * (double)r + 20 * t;
    return (double)words * 1000000 + reals;
}

struct F4 c_quad(struct F4 p, double s) {
    float x = (float)s;
    struct F4 out = {p.d + x, p.c * 2, p.b * 3, p.a * 4};
    return out;
}

struct D3 c_homogeneous(struct F4 p, struct D3 q, struct F4 r, struct D2 s, double t) {
    struct D3 out = {
        (double)p.a + 2 * (double)p.b + 3 * (double)p.c + 4 * (double)p.d + q.x + 10 * q.y,
        100 * q.z + (double)r.a + 2 * (double)r.b + 3 * (double)r.c + 4 * (double)r.d,
        s.x + 10 * s.y + 100 * t,
    };
    return out;
}

struct Big c_big(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f,
                 uint64_t g, struct Big h, uint64_t i) {
    struct Big out = {a + 2 * b, 3 * c + 4 * d, 5 * e + 6 * f, 7 * g + 8 * h.a + 9 * h.b,
                      10 * h.c + 11 * h.d + 12 * h.e + 13 * i};
    return out;
}

struct Pair c_straddle(uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f,
                       uint64_t g, struct Pair h, uint64_t i) {
    struct Pair out = {a + 2 * b + 3 * c + 4 * d + 5 * e + 6 * f + 7 * g, 8 * h.a + 9 * h.b + 10 * i};
    return out;
}

struct Odd c_odd(struct Odd a, struct Odd b, uint8_t c) {
    struct Odd out = {a.a + 2 * b.a, a.b + 2 * b.b, (uint8_t)(a.c + 2 * b.c + 4 * c)};
    return out;
}

u128 c_wide(uint64_t a, u128 b, uint64_t c, u128 d, uint64_t e, uint64_t f, u128 g, uint64_t h) {
    return (u128)a + 3 * b + 5 * (u128)c + 7 * d + 11 * (u128)e + 13 * (u128)f + 17 * g + 19 * (u128)h;
}

int8_t c_narrow_signed(int32_t a) { return (int8_t)(a - 100); }
uint16_t c_narrow_unsigned(uint32_t a) { return (uint16_t)(a + 1000); }
bool c_truth(uint32_t a, bool b) { return (a > 5) != b; }

uint64_t c_slice(const uint32_t *all, size_t count, uint64_t after) {
    uint64_t t = after * 1000 + count;
    for (size_t i = 0; i < count; i++) t += (i + 1) * (uint64_t)all[i] * 100000;
    return t;
}

uint64_t c_step(uint64_t x) { return x * 3 + 1; }
