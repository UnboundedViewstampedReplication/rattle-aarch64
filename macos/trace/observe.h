// SPDX-License-Identifier: Apache-2.0
#ifndef RATTLE_OBSERVE_H
#define RATTLE_OBSERVE_H
#include <inttypes.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>

// One thread and one translation unit. With a normal arm64 BL, the saved
// return address is four bytes beyond the call instruction.
__attribute__((noinline)) static void rat_observe(const char *kind, const char *function,
                                                 unsigned line, const char *label, int64_t value) {
    static uint64_t ordinal;
    uintptr_t pc = (uintptr_t)__builtin_extract_return_addr(__builtin_return_address(0)) - 4;
    fprintf(stderr, "rat1\t%" PRIu64 "\t%s\t%s\t%u\t%s\t%" PRId64 "\t%" PRIxPTR "\t%" PRIxPTR "\n",
            ++ordinal, kind, function, line, label, value, pc,
            (uintptr_t)_dyld_get_image_vmaddr_slide(0));
}
#define RAT_ELEMENT(id) rat_observe("element", __func__, __LINE__, id, 0)
#define RAT_VALUE(value) rat_observe("value", __func__, __LINE__, "-", (int64_t)(value))
#endif
