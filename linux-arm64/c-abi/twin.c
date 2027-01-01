/* The all-C reference: each function under test, and each `back_`, is the C side itself. */
#include "abi.h"

#define TWIN(result, name, parameters, arguments) \
    result r_##name parameters { return c_##name arguments; } \
    result back_##name parameters { return c_##name arguments; }
FUNCTIONS(TWIN)

uint64_t r_slice(const uint32_t *all, size_t count, uint64_t after) { return c_slice(all, count, after); }
uint64_t back_slice(const uint32_t *all, size_t count, uint64_t after) { return c_slice(all, count, after); }
uint64_t back_empty(uint64_t after) { return c_slice(NULL, 0, after); }

uint64_t r_busy(uint64_t seed) {
    uint64_t v[12];
    double w[10];
    for (int i = 0; i < 12; i++) v[i] = seed + i;
    for (int i = 0; i < 10; i++) w[i] = (double)(seed + 20 + i);
    for (int round = 0; round < 3; round++) {
        for (int i = 0; i < 12; i++) v[i] = c_step(v[i]);
        for (int i = 0; i < 10; i++) w[i] += (double)c_step(i);
    }
    uint64_t t = 0;
    for (int i = 0; i < 12; i++) t = t * 31 + v[i];
    for (int i = 0; i < 10; i++) t = t * 31 + (uint64_t)w[i];
    return t;
}
