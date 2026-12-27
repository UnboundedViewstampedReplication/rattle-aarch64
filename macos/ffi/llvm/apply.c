// SPDX-License-Identifier: Apache-2.0
#include "rattle.h"

uint32_t c_apply(uint32_t x, rat_callback transform) {
    return transform(x + 11u) ^ 0x5a5a5a5au;
}
