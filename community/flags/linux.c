// SPDX-License-Identifier: Apache-2.0
/* Compile for the baseline. Ask the kernel before using optional instructions. */
#if !defined(__aarch64__) || !defined(__linux__)
#error Build this on AArch64 Linux
#endif
#include <asm/hwcap.h>
#include <stdio.h>
#include <sys/auxv.h>

int main(void) {
    unsigned long caps = getauxval(AT_HWCAP);
    unsigned long caps2 = getauxval(AT_HWCAP2);
    printf("LSE=%d FlagM=%d FlagM2=%d\n",
           !!(caps & HWCAP_ATOMICS), !!(caps & HWCAP_FLAGM),
           !!(caps2 & HWCAP2_FLAGM2));
    return 0;
}
