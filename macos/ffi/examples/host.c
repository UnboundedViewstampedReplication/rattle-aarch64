// SPDX-License-Identifier: Apache-2.0
#include "rattle.h"
#include <assert.h>
#include <dlfcn.h>
#include <stdio.h>

static int twice(void *context, uint64_t word, uint64_t *result) {
    ++*(int *)context;
    *result = 2 * word;
    return 0;
}

int main(int argc, char **argv) {
#ifdef DYNAMIC
    assert(argc == 3);
    void *lib = dlopen(argv[2], RTLD_NOW | RTLD_LOCAL);
    assert(lib);
    __typeof__(&rat_call_u64) call = dlsym(lib, "rat_call_u64");
    assert(call);
#else
    assert(argc == 2);
    __typeof__(&rat_call_u64) call = rat_call_u64;
#endif
    int calls = 0;
    uint64_t result = 99;
    assert(call("relative", 0, twice, &calls, 5000, &result) == RAT_ARGUMENT);
    assert(call("/dev/null/invalid", 0, twice, &calls, 5000, &result) == RAT_SPAWN);
    assert(call(argv[1], 19, NULL, NULL, 5000, &result) == RAT_CALLBACK);
    assert(result == 99);
    assert(call(argv[1], 19, twice, &calls, 5000, &result) == 0);
    assert(calls == 1 && result == 42);
    assert(call(argv[1], UINT64_MAX, twice, &calls, 5000, &result) == 0);
    assert(calls == 2 && result == 2);
#ifdef DYNAMIC
    assert(!dlclose(lib));
    puts("PASS dlopen ABI and C callback");
#else
    puts("PASS static ABI and C callback");
#endif
}
