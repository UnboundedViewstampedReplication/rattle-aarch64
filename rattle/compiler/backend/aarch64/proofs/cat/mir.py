# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""mir.py AQUERY OUT: from `aquery --output=jsonproto` of cat.baseline, prints the verdict's command with `--mir`,
writing OUT."""
import json
import shlex
import sys

found = []
for action in json.load(open(sys.argv[1]))["actions"]:
    words = action.get("arguments", [])
    if "verdict" in words and "--baseline" in words and "--output" in words:
        found.append(words)
if len(found) != 1:
    sys.exit("mir.py: %d verdict commands" % len(found))
words = found[0]
words[words.index("--output") + 1] = sys.argv[2]
words.insert(words.index("verdict") + 1, "--mir")
print(shlex.join(words))
