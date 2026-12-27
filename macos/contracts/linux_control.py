#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the generated terms on Linux. No macOS evidence, receipts or builds."""
import argparse
import json
from pathlib import Path
import platform

import check
from test_contracts import BROKEN, KERNEL_CASES
from translate import Parser


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checker", type=Path)
    args = parser.parse_args()
    if platform.system() != "Linux":
        parser.error("this independent control requires Linux")
    checker = args.checker.resolve(strict=True)
    digest = check.install.digest(checker)
    for source in KERNEL_CASES:
        case = Parser(source).parse()
        if any(actual != expected for _, actual, expected in case.table()):
            raise ValueError("invalid positive control")
        check.validate(check.run(checker, case.core()), case, reject=False)
        bad = case.control(source)
        check.validate(check.run(checker, bad.core()), bad, reject=True)
    broken = Parser(BROKEN).parse()
    if not any(actual != expected for _, actual, expected in broken.table()):
        raise ValueError("invalid negative control")
    check.validate(check.run(checker, broken.core()), broken, reject=True)
    if check.install.digest(checker) != digest:
        raise ValueError("checker changed during Linux control")
    print(json.dumps(dict(platform="Linux", architecture=platform.machine(),
                          kernel="new", checker_sha256=digest, policy_sha256=check.LOADED,
                          accepted=len(KERNEL_CASES), rejected=len(KERNEL_CASES) + 1,
                          macos_evidence=False, rattle_verdict=False)))


if __name__ == "__main__":
    main()
