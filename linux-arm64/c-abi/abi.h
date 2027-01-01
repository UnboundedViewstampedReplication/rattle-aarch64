/* The shapes that cross between C and Rattle. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

struct F4 { float a, b, c, d; };
struct D2 { double x, y; };
struct D3 { double x, y, z; };
struct Big { uint64_t a, b, c, d, e; };
struct Pair { uint64_t a, b; };
struct Odd { uint32_t a; float b; uint8_t c; };
typedef unsigned __int128 u128;

/* Every function, written once: `X(result, name, parameters, arguments)`. */
#define FUNCTIONS(X) \
    X(uint64_t, ints, (int8_t a, uint16_t b, int32_t c, uint64_t d, int64_t e, uint8_t f, int16_t g, \
        uint32_t h, int64_t i, int8_t j, uint16_t k, int32_t l), (a, b, c, d, e, f, g, h, i, j, k, l)) \
    X(double, floats, (double a, float b, double c, double d, float e, double f, double g, double h, \
        float i, double j, float k), (a, b, c, d, e, f, g, h, i, j, k)) \
    X(double, mixed, (uint64_t a, double b, uint64_t c, float d, uint64_t e, double f, uint64_t g, \
        double h, uint64_t i, double j, uint64_t k, double l, uint64_t m, double n, uint64_t o, \
        double p, uint64_t q, float r, uint64_t s, double t), \
        (a, b, c, d, e, f, g, h, i, j, k, l, m, n, o, p, q, r, s, t)) \
    X(struct F4, quad, (struct F4 p, double s), (p, s)) \
    X(struct D3, homogeneous, (struct F4 p, struct D3 q, struct F4 r, struct D2 s, double t), \
        (p, q, r, s, t)) \
    X(struct Big, big, (uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f, \
        uint64_t g, struct Big h, uint64_t i), (a, b, c, d, e, f, g, h, i)) \
    X(struct Pair, straddle, (uint64_t a, uint64_t b, uint64_t c, uint64_t d, uint64_t e, uint64_t f, \
        uint64_t g, struct Pair h, uint64_t i), (a, b, c, d, e, f, g, h, i)) \
    X(struct Odd, odd, (struct Odd a, struct Odd b, uint8_t c), (a, b, c)) \
    X(u128, wide, (uint64_t a, u128 b, uint64_t c, u128 d, uint64_t e, uint64_t f, u128 g, uint64_t h), \
        (a, b, c, d, e, f, g, h)) \
    X(int8_t, narrow_signed, (int32_t a), (a)) \
    X(uint16_t, narrow_unsigned, (uint32_t a), (a)) \
    X(bool, truth, (uint32_t a, bool b), (a, b))

/* `c_` is written in C, `r_` is the function under test and `back_` calls `c_` for it. */
#define DECLARE(result, name, parameters, arguments) \
    result c_##name parameters; \
    result r_##name parameters; \
    result back_##name parameters;
FUNCTIONS(DECLARE)

/* A slice is two of C's arguments, so these aren't in the list. */
uint64_t c_slice(const uint32_t *all, size_t count, uint64_t after);
uint64_t r_slice(const uint32_t *all, size_t count, uint64_t after);
uint64_t back_slice(const uint32_t *all, size_t count, uint64_t after);
uint64_t back_empty(uint64_t after);

/* Keeps many values live across calls of `c_step`. */
uint64_t c_step(uint64_t x);
uint64_t r_busy(uint64_t seed);

/* In preserved.S: call with sentinels in x19 to x28 and d8 to d15, and count the changed ones. */
uint64_t preserved(uint64_t (*call)(uint64_t), uint64_t seed, uint64_t *result);
uint64_t clobbers(uint64_t seed);
