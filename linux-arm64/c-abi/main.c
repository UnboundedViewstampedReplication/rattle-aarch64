/* Calls each function both ways and prints every result. */
#include <stdio.h>
#include "abi.h"

static void f4(struct F4 v) { printf(" %.9g %.9g %.9g %.9g", v.a, v.b, v.c, v.d); }

int main(void) {
#define BOTH(print, call) \
    do { print(r_##call); print(back_##call); putchar('\n'); } while (0)
#define WORD(v) printf(" %llu", (unsigned long long)(v))
#define SIGNED(v) printf(" %d", (int)(v))
#define REAL(v) printf(" %.17g", (v))
#define QUAD(v) f4(v)
#define TRIPLE(v) do { struct D3 o = v; printf(" %.17g %.17g %.17g", o.x, o.y, o.z); } while (0)
#define FIVE(v) do { struct Big o = v; printf(" %llu %llu %llu %llu %llu", (unsigned long long)o.a, \
    (unsigned long long)o.b, (unsigned long long)o.c, (unsigned long long)o.d, (unsigned long long)o.e); } while (0)
#define TWO(v) do { struct Pair o = v; printf(" %llu %llu", (unsigned long long)o.a, (unsigned long long)o.b); } while (0)
#define ODD(v) do { struct Odd o = v; printf(" %u %.9g %u", o.a, o.b, o.c); } while (0)
#define WIDE(v) do { u128 o = v; printf(" %llu:%llu", (unsigned long long)(o >> 64), (unsigned long long)o); } while (0)
    struct F4 p = {1.5f, -2.25f, 3.0f, 4.5f}, r = {-5.0f, 6.0f, -7.5f, 8.0f};
    struct D3 q = {10.5, -20.25, 30.0};
    struct D2 s = {-40.5, 50.0};
    struct Big h = {101, 102, 103, 104, 105};
    struct Pair two = {201, 202};
    struct Odd a = {7, 1.25f, 9}, b = {11, -2.5f, 200};
    u128 x = ((u128)5 << 64) | 9, y = ((u128)1 << 63) | 3, z = ((u128)2 << 96) | 4;
    uint32_t all[3] = {4, 5, 6};

    BOTH(WORD, ints(-1, 65535, -2000000000, 3000000000u, -5, 255, -32768, 4000000000u, -9000000000, -128, 40000, -12));
    BOTH(REAL, floats(1.5, -2.5f, 3.25, -4.125, 5.5f, 6.75, -7.0, 8.5, 9.25f, -10.5, 11.75f));
    BOTH(REAL, mixed(1, 1.5, 2, 2.5f, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 9.5f, 10, 10.5));
    BOTH(QUAD, quad(p, 2.0));
    BOTH(TRIPLE, homogeneous(p, q, r, s, 60.5));
    BOTH(FIVE, big(1, 2, 3, 4, 5, 6, 7, h, 8));
    BOTH(TWO, straddle(1, 2, 3, 4, 5, 6, 7, two, 8));
    BOTH(ODD, odd(a, b, 3));
    BOTH(WIDE, wide(1, x, 2, y, 3, 4, z, 5));
    BOTH(SIGNED, narrow_signed(3));
    BOTH(SIGNED, narrow_unsigned(64000));
    BOTH(SIGNED, truth(9, false));
    BOTH(SIGNED, truth(9, true));
    BOTH(WORD, slice(all, 3, 77));
    BOTH(WORD, slice(NULL, 0, 78));
    WORD(back_empty(79));
    putchar('\n');

    uint64_t result = 0;
    uint64_t changed = preserved(r_busy, 1000, &result);
    printf("busy %llu, registers changed %llu\n", (unsigned long long)result, (unsigned long long)changed);
    printf("control: a function that writes x19 and d8 changes %llu\n",
           (unsigned long long)preserved(clobbers, 0, &result));
    return 0;
}
