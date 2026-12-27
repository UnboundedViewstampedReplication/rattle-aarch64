#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Rebuild two Rattle code generators from trusted local MIR and run the pinned cat example.

This separate experiment does not run the source front end, verify any theorem
or consume an installed Rattle compiler. Only use your own trusted build inputs.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

MAC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MAC))
import macho
import validate

PINS = {
    "baseline-builder": "9285218670d4cb2b829bf5e4e1713bf63ab60a87294ba2bc5ba20a52e87cf4c4",
    "baseline-builder.mir": "a9365428ba47d955d31f4690222cb8e1c4dab78c3d547bc717239444d635a3b6",
    "o3-builder.mir": "f642c5663c348e2d4b1ab0423e99a6e79b6302034b4788b3a227122810638079",
    "cat.mir": "01df5fef52203bfc584253f883d3010d3411e79cba70e8f99f9bfc0e50fd39ba",
}


SELF_OPT = "902a01cb4c34eec3752fe7bd555aad68f26e383a22117949150835e2a70840f5"


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def snapshot(src, work):
    for name, expected in PINS.items():
        path = src / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"expected regular file {name}")
        copy = work / name
        shutil.copyfile(path, copy)
        if digest(copy) != expected:
            raise ValueError(f"unexpected SHA-256 for {name}")


def translator(work):
    # The assembly routine is shared by Rust and Rattle. Omit only the
    # CLI writer and two Rattle attributes for this independent host build.
    source = MAC.parent / "rattle/compiler/cli/src/macos.rt"
    text, marker, _ = source.read_text().partition("/// Replaces the AArch64 Linux executable")
    if not marker or "pub fn assembly(" not in text or "crate::disk" in text:
        raise ValueError("unrecognized translation module")
    rs = work / "macos.rs"
    rs.write_text(text.replace("#[derive(Drop)]", "").replace("#[unconfined]", "") + """
fn main() {
    let a: Vec<_> = std::env::args_os().collect();
    let data = std::fs::read(&a[1]).unwrap();
    std::fs::write(&a[2], assembly(&data).unwrap()).unwrap();
}
""")
    subprocess.run(["rustc", "-O", rs, "-o", work / "translator"], timeout=180, check=True)
    return digest(source)


def link(work, elf, label):
    asm, output = work / f"{label}.s", work / label
    subprocess.run([work / "translator", elf, asm], timeout=120, check=True)
    macho.cross.check_image(asm)
    macho.build(asm, output)
    return output


def generate(builder, mir, elf):
    with mir.open("rb") as src, elf.open("xb") as dst:
        subprocess.run([builder], stdin=src, stdout=dst, timeout=600, check=True)
    return digest(elf)


def compare_code(elf, mac):
    labels = ["cat::copy", "cat::main", "cat::write_all"]
    starts = validate.check(elf, mac, labels)
    # Only the verifier reads this copy. Never run a modified executable.
    with tempfile.TemporaryDirectory() as tmp:
        damaged = Path(tmp) / "changed"
        shutil.copyfile(mac, damaged)
        with damaged.open("r+b") as stream:
            pos = starts["cat::copy"]
            stream.seek(pos)
            byte = stream.read(1)[0]
            stream.seek(pos)
            stream.write(bytes([byte ^ 1]))
        try:
            validate.check(elf, damaged, labels)
        except ValueError as error:
            if str(error) != "cat::copy+0x0 differs in Mac image":
                raise
        else:
            raise ValueError("the validator accepted a changed instruction")
    return starts


def replay(src, work):
    snapshot(src, work)
    module = translator(work)
    seed = link(work, work / "baseline-builder", "seed")
    stage = work / "rebuilt.elf"
    if generate(seed, work / "baseline-builder.mir", stage) != PINS["baseline-builder"]:
        raise ValueError("baseline MIR rebuild differs from the original image")
    baseline = link(work, stage, "baseline")
    if digest(seed) != digest(baseline):
        raise ValueError("linked baseline backends differ")
    print("PASS baseline backend reproduced ELF and signed Mach-O", flush=True)
    optimized = work / "optimizer.elf"
    opt = generate(baseline, work / "o3-builder.mir", optimized)
    optimizer = link(work, optimized, "optimizer")
    second = work / "second.elf"
    if generate(optimizer, work / "o3-builder.mir", second) != SELF_OPT:
        raise ValueError("the optimizer did not reproduce its archived ELF")
    rebuilt = link(work, second, "optimized")
    print("PASS optimizer reproduced the original O3 backend", flush=True)
    report = dict(inputs=PINS, translator=module, baseline_macho=digest(baseline),
                  second_elf=SELF_OPT, second_macho=digest(rebuilt),
                  optimizer_elf=opt, optimizer_macho=digest(optimizer), cat={},
                  source_frontend=False, proof_checked=False)
    for builder in (baseline, optimizer, rebuilt):
        elf = work / f"cat-{builder.name}.elf"
        code = generate(builder, work / "cat.mir", elf)
        cat = link(work, elf, f"cat-{builder.name}")
        starts = compare_code(elf, cat)
        samples = [b"", b"Rattle\x00on Mac\n", bytes(range(256)) * 1024]
        for data in samples:
            run = subprocess.run([cat], input=data, capture_output=True, timeout=15, check=True)
            if run.stdout != data or run.stderr:
                raise ValueError(f"binary copy failed with {builder.name}")
        report["cat"][builder.name] = dict(elf=code, macho=digest(cat), starts=starts, lengths=list(map(len, samples)))
        print(f"PASS {builder.name} compiled cat and copied all inputs", flush=True)
    if report["cat"]["optimizer"] != report["cat"]["optimized"]:
        raise ValueError("the optimizer stages disagree on cat")
    if len({v["elf"] for v in report["cat"].values()}) != 2:
        raise ValueError("expected distinct baseline and optimizer outputs")
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inputs", type=Path)
    cli.add_argument("report", type=Path)
    args = cli.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        cli.error("requires Apple Silicon")
    if args.report.exists() or args.report.is_symlink():
        cli.error("choose a new report")
    with tempfile.TemporaryDirectory() as tmp:
        result = replay(args.inputs, Path(tmp).resolve())
    with args.report.open("x") as out:
        json.dump(result, out, sort_keys=True, indent=2)
        out.write("\n")
