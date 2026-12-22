#!/bin/sh
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Runs what the printer ($1) gives of the wrapper on the harness ($2).
set -eu
"$1" | "$2"
