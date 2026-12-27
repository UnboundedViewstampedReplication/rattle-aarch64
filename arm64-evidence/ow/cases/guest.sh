#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Smoke checks for the same Rattle executables under a second Linux kernel.
set -eu
printf '\001\005\007\004' | ./batches list >actual
printf '\004\005\001\007' >want
cmp actual want
bad=$(printf '\377\376')
OW_VALUE="$bad" ./batches echo '' "$bad" >actual
printf '\000\377\376\000\377\376\000' >want
cmp actual want
echo 'PASS Rattle vector and raw argv/environment'
./edges
