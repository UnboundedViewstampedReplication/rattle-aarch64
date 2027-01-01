// SPDX-License-Identifier: Apache-2.0
#include "arithmetic.h"
#include <cstdio>

#ifdef LOOKUP
#include <dlfcn.h>
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) {
        std::fprintf(stderr, "%s\n", dlerror());
        return 2;
    }
    auto start = reinterpret_cast<decltype(&arithmetic_start)>(dlsym(lib, "other_start"));
    auto add = reinterpret_cast<decltype(&dep_add)>(dlsym(lib, "dep_add"));
    auto count = reinterpret_cast<decltype(&dep_count)>(dlsym(lib, "dep_count"));
    if (!start || !add || !count || dlsym(lib, "arithmetic_start")) return 3;
#else
int main() {
    auto start = arithmetic_start;
    auto add = dep_add;
    auto count = dep_count;
#endif
    start();
    if (count() != 1) return 4;
    start();
    if (count() != 2) return 5;
    std::printf("%llu\n", add(19, 23));
}
