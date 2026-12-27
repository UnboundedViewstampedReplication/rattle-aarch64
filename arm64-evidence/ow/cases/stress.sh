#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run four non-overlapping subsequences of the same stream on a four-CPU guest.
set -eu
uname -srvm
grep -E '^(processor|CPU implementer|CPU architecture|CPU variant|CPU part|CPU revision)' /proc/cpuinfo
pids=""
for i in 0 1 2 3; do
    ./launch 15000 "$i" 4 >"result-$i" &
    pids="$pids $!"
done
for pid in $pids; do wait "$pid"; done
for i in 0 1 2 3; do
    cat "result-$i"
    grep -q '^PASS random_starts=3750 ' "result-$i"
done
awk '/^PASS random_starts=/{split($2,n,"="); split($3,b,"="); count+=n[2]; bytes+=b[2]}
     END {if(count!=15000)exit 1; printf "PASS total=%d bytes=%d\n",count,bytes}' result-*
