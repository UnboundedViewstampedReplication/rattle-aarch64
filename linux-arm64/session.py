#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""What one session of the compiler's driver does again after an edit, with upstream's edits.

`compiler/driver/tests/reruns` builds three crates, moves to an edited copy in the same sessions and
prints the functions that were checked and compiled again. This runs it on each edit of
`tests/programs/separate/edits.sh`, holds the lists against session-expected.json, and compares the
objects of the session with those of a fresh process on the edited sources. For that it builds a copy
of the program that also writes the objects. Needs ARM64 Linux, Bazel and a built compiler."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "rattle"
TESTS = ROOT / "compiler/driver/tests"
PROGRAMS = ROOT / "tests/programs/separate"
EXPECTED = HERE / "session-expected.json"
COPY = "session_bytes"

WRITE = '''
/// The object's definitions and, apart, its imports.
#[unconfined]
fn write(object: &Object, path: &str) {
    let mut bytes = Vec::new();
    for batch in object.batches() {
        for definition in batch.definitions() {
            bytes.append(&mut encoding::to_bytes(definition));
        }
    }
    assert!(std::fs::write(format!("{path}.object"), bytes).is_ok());
    let mut imports = String::new();
    for import in object.imports() {
        for byte in encoding::to_bytes(import).iter() {
            imports.push_str(&format!("{byte:02x}"));
        }
        imports.push('\\n');
    }
    assert!(std::fs::write(format!("{path}.imports"), imports).is_ok());
}
'''


def patched(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"upstream's program no longer has: {old!r}")
    return text.replace(old, new)


def program():
    """Builds the copy that writes objects, and returns where it is."""
    copy = TESTS / COPY
    shutil.copytree(TESTS / "reruns", copy)
    try:
        main = copy / "src/main.rt"
        text = patched(main.read_text(), "use limits::", "use object::Object;\nuse limits::")
        text = patched(text, 'session.object(pool).expect("the crate compiles");',
                       'let object = session.object(pool).expect("the crate compiles");\n'
                       '        write(&object, &format!("{folder}.{index}"));')
        main.write_text(text + WRITE)
        build = copy / "BUILD.bazel"
        text = build.read_text().split('rattle_binary(\n    name = "reruns.proved"')[0]
        build.write_text(patched(text, '"//compiler/base",',
                                 '"//compiler/backend/object",\n        "//compiler/base",\n'
                                 '        "//compiler/encoding",'))
        subprocess.run(["bazel", "build", f"//compiler/driver/tests/{COPY}:reruns"], cwd=ROOT, check=True)
        return ROOT / f"bazel-bin/compiler/driver/tests/{COPY}/reruns"
    finally:
        shutil.rmtree(copy)


def edits():
    """Upstream's edits: (title, file, [(old, new)])."""
    script = 'edit() { printf "%s\\0" "$@"; printf "\\1"; }; source edits.sh'
    out = subprocess.run(["bash", "-c", script], cwd=PROGRAMS, check=True, capture_output=True, text=True).stdout
    for record in out.split("\x01")[:-1]:
        title, name, *pairs = record.split("\0")[:-1]
        yield title, name, list(zip(pairs[::2], pairs[1::2]))


def sources(folder, name=None, pairs=()):
    shutil.rmtree(folder, ignore_errors=True)
    for crate in "abc":
        shutil.copytree(PROGRAMS / crate, folder / crate)
    for old, new in pairs:
        file = folder / name
        text = file.read_text()
        if old not in text:
            raise ValueError(f"{name} doesn't have: {old}")
        file.write_text(text.replace(old, new, 1))


def outputs(folder):
    return [((folder.parent / f"{folder.name}.{i}.object").read_bytes(),
             set((folder.parent / f"{folder.name}.{i}.imports").read_text().split())) for i in range(3)]


def one(binary, work, name, pairs):
    before, after = work / "before", work / "after"
    sources(before)
    sources(after, name, pairs)

    def run(first, second):
        return subprocess.run([binary, ROOT / "library", first, second], check=True,
                              capture_output=True, text=True, timeout=600).stdout.splitlines()

    lines = run(before, after)
    lists = {line.split(":")[0]: sorted(line.split(":", 1)[1].split()) for line in lines}
    kept = outputs(after)
    run(after, before)  # its first build is a fresh one of `after`, in the same place
    clean = outputs(after)
    for crate, (ours, fresh) in zip("abc", zip(kept, clean)):
        # As upstream's lasting.rt: the same definitions, and no import of a fresh build missing.
        if ours[0] != fresh[0] or not fresh[1] <= ours[1]:
            raise ValueError(f"crate {crate}: the session's object differs from a fresh one")
    return lists, sum(len(o) for o, _ in clean)


def differences(expected, found):
    return [f"{title} {kind}: expected {expected.get(title, {}).get(kind)}, got {lists[kind]}"
            for title, lists in found.items() for kind in lists
            if expected.get(title, {}).get(kind) != lists[kind]]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--record", action="store_true", help="write what this run finds as expected")
    args = parser.parse_args()
    binary = program()
    found = {}
    with tempfile.TemporaryDirectory() as tmp:
        for title, name, pairs in edits():
            found[title], size = one(binary, Path(tmp), name, pairs)
            print(f"{title}\n  rechecked: {' '.join(found[title]['rechecked'])}\n  recompiled: "
                  f"{' '.join(found[title]['recompiled'])}\n  objects equal a fresh process's, {size} bytes",
                  flush=True)
    if args.record:
        EXPECTED.write_text(json.dumps(found, indent=1) + "\n")
        return
    expected = json.loads(EXPECTED.read_text())
    wrong = differences(expected, found)
    if wrong or set(expected) != set(found):
        sys.exit("FAIL\n" + "\n".join(wrong))
    print(f"PASS {len(found)} edits: the lists are the recorded ones")
    # The control: a list that leaves out a dependent has to be flagged.
    title = "A new private field in Tally"
    planted = json.loads(json.dumps(expected))
    dependent = planted[title]["recompiled"].pop(planted[title]["recompiled"].index("b::baseline"))
    flagged = differences(planted, found)
    if len(flagged) != 1 or title not in flagged[0]:
        sys.exit(f"FAIL the control was not flagged: {flagged}")
    print(f"PASS control: a list without {dependent}, which is in another crate, is flagged")


if __name__ == "__main__":
    main()
