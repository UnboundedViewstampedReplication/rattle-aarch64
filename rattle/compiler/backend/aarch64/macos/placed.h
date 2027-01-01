// SPDX-License-Identifier: Apache-2.0
/* Whether what mmap gave for a request of `length` bytes may be used: it starts a page, and it ends
   within the 2^47 bytes of a user's addresses. Nothing is added to what was given, so nothing can
   wrap. */
#define USER_TOP (1ull << 47)

static int placed(uint64_t low, uint64_t length, uint64_t page) {
#ifdef PLANT_PLACED /* For macos/library/test_stacks.py: a bound that wraps. */
    return low != 0 && (low & (page - 1)) == 0 && low + length <= USER_TOP;
#else
    return low != 0 && (low & (page - 1)) == 0 && length <= USER_TOP && low <= USER_TOP - length;
#endif
}
