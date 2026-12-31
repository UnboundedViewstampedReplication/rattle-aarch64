#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Local preflight only. Ask the owner to confirm physical hardware.
set -eu
export LC_ALL=C
fail() { printf '%s\n' "$1" >&2; exit 1; }

[ "$(uname -s)-$(uname -m)-$(getconf LONG_BIT)" = Linux-aarch64-64 ] ||
    fail 'Requires 64 bit AArch64 Linux and userspace.'
case $(tr -d '\000' < /proc/device-tree/model) in
    'Raspberry Pi 4 Model B'|'Raspberry Pi 4 Model B Rev '*) ;;
    *) fail 'Cannot identify a Raspberry Pi 4 Model B.' ;;
esac

# Linux AArch64 little endian. Each auxv entry is two 64 bit words.
# Read their low halves to avoid rounding high feature bits in awk.
od -An -v -tu4 /proc/self/auxv | awk '
    NF != 4 || $2 != 0 { bad=1; exit }
    $1 == 6  { pages=$3; np++ }
    $1 == 16 { caps=$3; nc++ }
    $1 == 26 { caps2=$3; nd++ }
    $1 == 0  { done=1; exit }
    END {
        if (bad || !done || np!=1 || nc!=1 || nd!=1 || !caps ||
            (pages!=4096 && pages!=16384 && pages!=65536)) exit 1
        if (int(caps/2^8)%2) {
            print "Linux advertises LSE on this board." > "/dev/stderr"
            exit 2
        }
        print "Model: Raspberry Pi 4 Model B"
        print "PAGESIZE:", pages
        print "LSE=0 FlagM=" int(caps/2^27)%2 " FlagM2=" int(caps2/2^7)%2
    }
' || { [ "$?" = 2 ] && exit 2; fail 'Cannot verify Linux hardware capabilities.'; }
