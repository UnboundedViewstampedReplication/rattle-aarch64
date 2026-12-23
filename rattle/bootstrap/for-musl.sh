#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
# Modified for the independent Linux AArch64 port by parasxos, 2026-12-22.
# Cargo runs its compiler through this. It builds even build scripts for musl, since the toolchain has
# that library and its linker. The machine's own would need a C compiler.

[[ " $* " != *" --emit="* || " $* " == *" --target"* ]] || set -- "$@" --target ${RATTLE_MUSL:-x86_64-unknown-linux-musl}

# antt words its linker option for a C compiler.
exec "${@/#link-arg=-Wl,/link-arg=}" -Clinker=rust-lld
