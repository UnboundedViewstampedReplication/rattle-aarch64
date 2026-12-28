/* Loads the shared library by its path and calls it through `dlsym`. */
#include <dlfcn.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    void *library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!library) {
        puts(dlerror());
        return 3;
    }
    uint64_t (*sum_squares)(uint32_t) = (uint64_t (*)(uint32_t))dlsym(library, "sum_squares");
    size_t (*name_length)(size_t) = (size_t (*)(size_t))dlsym(library, "name_length");
    if (!sum_squares || !name_length) return 4;
    printf("loaded %llu %zu\n", (unsigned long long)sum_squares(100000), name_length(2));
    printf("NAMES exported: %s\n", dlsym(library, "NAMES") ? "yes" : "no");
    return 0;
}
