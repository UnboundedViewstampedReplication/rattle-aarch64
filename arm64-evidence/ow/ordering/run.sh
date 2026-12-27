#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
uname -srvm
grep -E '^(processor|CPU implementer|CPU part)' /proc/cpuinfo | head -3
echo "online=$(cat /sys/devices/system/cpu/online)"
sha256sum threads
i=0
while [ "$i" -lt 10 ]; do
    timeout 30 ./threads work
    i=$((i+1))
done
timeout 10 ./threads timer
i=0
while [ "$i" -lt 3 ]; do
    result=0
    timeout 15 ./threads missing-wake || result=$?
    test "$result" = 42
    echo "expected omitted wake detected status=$result"
    i=$((i+1))
done
timeout 60 ./threads crowd
timeout 60 ./threads denied
echo 'PASS threads'
