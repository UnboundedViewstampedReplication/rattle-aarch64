#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Optional, separate from pi4.sh. Reports the kernel build setting.
va_bits() {
    sed -n 's/^CONFIG_ARM64_VA_BITS=\([0-9][0-9]*\)$/\1/p'
}
bits=
if [ -r /proc/config.gz ]; then
    bits=$(gzip -dc /proc/config.gz 2>/dev/null | va_bits)
fi
boot=/boot/config-$(uname -r)
if [ -z "$bits" ] && [ -r "$boot" ]; then
    bits=$(va_bits < "$boot")
fi
printf 'CONFIG_ARM64_VA_BITS=%s\n' "${bits:-unknown}"
