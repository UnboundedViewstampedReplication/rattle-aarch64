#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Feed a variable base per 256-byte data window to the existing lemma generator."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path("rattle/compiler/backend/aarch64/model/tests/vectors").resolve()))
import gen_lemmas as generator

classify_one = generator.classify
input_one = generator.input_args


def classify(row):
    if row[6] != "-":
        generator.WIN = int(row[6].split(":")[0], 16)
    vector = classify_one(row)
    vector.start = generator.WIN
    return vector


def input_args(vector):
    generator.WIN = vector.start
    args = input_one(vector)
    if vector.window:
        addresses = generator.lst_wrapped(list(range(vector.start, vector.start + 256)), 8, 96)
        return (addresses, *args[1:])
    return args


generator.classify = classify
generator.input_args = input_args
generator.main()
