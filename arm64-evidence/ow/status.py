#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate the evidence and summarize reviewed classifications. No proof replay."""
from collections import Counter
from contextlib import redirect_stdout
import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
COVERED = ("audit", "inventory", "solver", "antt", "test")
OPEN = ("fragment", "partial")


def require(ok, label):
    if not ok:
        raise ValueError(label)


def theory(name, counts):
    log = (HERE / "theory" / name).read_text()
    require(re.fullmatch(r"[a-f0-9]{40}", log.splitlines()[0]), f"missing revision in {name}")
    require(not re.search(r"ON TRUST|[1-9]\d* (?:rejected|with holes)|^axiom ", log, re.M), name)
    checked = re.findall(r"^bootstrap/proof/src/(\w+)\.antt: (\d+) declaration\(s\) admitted, "
                         r"0 rejected, 0 with holes", log, re.M)
    require(Counter(checked) == Counter((key, str(n)) for key, n in counts.items()), name)
    digests = re.findall(r"^([0-9a-f]{64})  bootstrap/proof/src/(\w+)\.antt$", log, re.M)
    supporting = {
        "checked.txt": "OWHistory OWOrder OWDAG OWReplay OWLinear",
        "samples.txt": "OWAtoms OWBridge OWDAG OWHistory OWLinear OWLower OWOrder "
                       "OWProject OWRegions OWReplay OWSchedule OWTyped",
    }
    expected = set(counts) | set(supporting[name].split())
    require(Counter(module for _, module in digests) == Counter(expected), f"missing digests in {name}")
    for digest, module in digests:
        if module == "OWAtoms":
            path = HERE / "ordering/atomic/src/Lib.antt"
        elif module.startswith("OW"):
            path = HERE / "ordering/fragment/src" / (module[2:] + ".antt")
        else:
            path = HERE / "theory" / (module + ".antt")
        data = path.read_bytes().replace(b"OrderedFragment.", b"RattleMiniProof.OW")
        data = data.replace(b"from OrderedAtoms use", b"from RattleMiniProof.OWAtoms use")
        require(sha256(data).hexdigest() == digest, f"source changed since {name}: {module}")
    if name == "checked.txt":
        require(re.findall(r"TypeMismatch: in `(\w+)`", log) == ["reply", "has_parts"], "proof controls")


def variant():
    for path, count in (("ordering/selector/check.txt", 35),
                        ("services/proof/handoff/checked.txt", 10)):
        log = (HERE / path).read_text()
        require(f"src/Lib.antt: {count} declaration(s) admitted, 0 rejected, 0 with holes" in log
                and "ON TRUST" not in log, path)
    log = (HERE / "ordering/fragment/check.txt").read_text()
    modules = re.findall(r"^src/\w+\.antt: (\d+) declaration\(s\) admitted, 0 rejected, 0 with holes", log, re.M)
    require(len(modules) == 15 and sum(map(int, modules)) == 214, "fragment declarations")
    program = "64ed13eda71bb3db1c3e006877152bcd6aa155133e068ce6747fd9d38e7a7f87"
    for page in [4096, 65536]:
        log = (HERE / f"ordering/variant/linux{page}.txt").read_text()
        require(program in log and "PASS threads" in log and f"AT_PAGESZ={page}" in log, "variant run")
        if page == 4096:
            for profile, count in (("linux", 328), ("libc", 329)):
                require(f"{profile} svc {count} casal 2 mutants rejected 2 " in log, profile)
            require("PASS virtual and sync lowering across 8, 16, 32, 64 bits" in log, "ordered operations")
        else:
            require(log.splitlines().count("OW_GUEST_EXIT=0") == 1, "64K variant")


def separation():
    """OW17 has scoped checks. Keep their cache provenance visible."""
    expected = {
        "ordering/separation/check.txt": dict(Lib=11, Retire=6, Wait=11, Reach=6, Enabled=3,
                                              Handover=13, Buffered=18, Waiting=5, Prepared=3),
        "ordering/apart/check.txt": dict(Lib=25),
        "ordering/owners/gate.txt": dict(Lib=18),
        "theory/bridge/transfer.txt": dict(Transfer=14),
    }
    for path, declarations in expected.items():
        log = (HERE / path).read_text()
        rows = re.findall(r"^.*src/(\w+)\.antt: (\d+) declaration\(s\) admitted, "
                          r"0 rejected, 0 with holes", log, re.M)
        require(Counter(rows) == Counter((key, str(n)) for key, n in declarations.items()), path)
        require(not re.search(r"[1-9]\d* (?:rejected|with holes)", log), path)
    digest_path = HERE / "ordering/separation/sources.sha256"
    files = set()
    for line in digest_path.read_text().splitlines():
        digest, relative = line.split("  ", 1)
        require(sha256((HERE / relative).read_bytes()).hexdigest() == digest, relative)
        files.add(relative)
    sources = {str(f.relative_to(HERE)) for folder in ("apart", "owners", "separation")
               for f in (HERE / "ordering" / folder / "src").glob("*.antt")}
    require(files == sources | {"theory/bridge/Transfer.antt"}, "OW17 source inventory")


def scalar_ordering():
    path = HERE / "ordering"
    for file, module, count in (("fallback/check.txt", "Lib", 15),
                                ("fallback/guard.txt", "Guard", 23),
                                ("lowering/check.txt", "Lib", 17)):
        log = (path / file).read_text()
        require(f"src/{module}.antt: {count} declaration(s) admitted, 0 rejected, 0 with holes" in log, file)
    emission = path / "emission"
    expected = (emission / "expected").read_text().splitlines()
    result = (emission / "result.txt").read_text().splitlines()
    require(len(expected) == 8 and sum(len(r.split()) - 1 for r in expected) == 44,
            "Quick word count")
    require(result[1:-1] == expected and result[-1].startswith("PASS OW28"), "Quick emission")


def checked_module(receipt, module, count):
    log = (HERE / receipt).read_text()
    require(f"src/{module}.antt: {count} declaration(s) admitted, 0 rejected, 0 with holes" in log
            and not re.search(r"[1-9]\d* (?:rejected|with holes)", log), receipt)


def service_ordering():
    base = HERE / "services/proof"
    checked_module(base / "cas/checked.txt", "Lib", 20)
    checked_module(base / "fences/checked.txt", "Lib", 27)
    proof_receipt("bridge/service.txt", "Service", 35)
    emit = base / "cas/emission"
    expected = (emit / "expected").read_text().splitlines()
    result = (emit / "result.txt").read_text().splitlines()
    require(len(expected) == 16 and sum(len(r.split()) - 1 for r in expected) == 80
            and result[1:-1] == expected and result[-1].startswith("PASS OW29"), "CAS words")
    lines = (base / "runtime/checked.txt").read_text().splitlines()
    wrappers = "wrappers=93 bracketed=93 missing_pre=0 missing_post=0"
    require(lines[2:] == [
        "stock Linux unchanged across 312 code definitions",
        "linux branches=271 cas=2 moved=81 relocs=104 retargeted=39 svc=328", wrappers,
        "libc branches=292 cas=2 moved=86 relocs=105 retargeted=39 svc=329", wrappers,
        "PASS OW29 runtime objects, Linux and libc",
    ], "runtime profiles")


def proof_receipt(name, module, count, *imports):
    path = HERE / "theory" / name
    checked_module(path, module, count)
    log = path.read_text().splitlines()
    for source in (module + ".antt", *imports):
        src = path.parent / source
        digest = sha256(src.read_bytes()).hexdigest()
        require(f"{digest}  bootstrap/proof/src/{src.name}" in log, source)


def simulation():
    proof_receipt("bridge/word.txt", "WordBridge", 35, "../Allowed.antt")
    proof_receipt("bridge/emitted.txt", "Emitted", 11, "WordBridge.antt")
    proof_receipt("bridge/joined.txt", "Joined", 21, "WordBridge.antt", "Emitted.antt",
                   "Service.antt", "../Allowed.antt")
    log = (HERE / "theory/bridge/emitted.txt").read_text()
    require(log.startswith("PASS receipt words ldarb=08dffc01 stlrb=089ffc01 "
                           "quick_cas=08f0fc02 indexed_cas=08e9fe22 dmb=d5033bbf\n"),
            "instruction forms")
    for result in ("ordering/emission/result.txt", "services/proof/cas/emission/result.txt"):
        digest = sha256((HERE / result).read_bytes()).hexdigest()
        require(any(row.startswith(digest + "  ") and row.endswith("/" + result)
                    for row in log.splitlines()), result)


def process_safety():
    proof_receipt("finite-process.txt", "FiniteProcess", 23)
    proof_receipt("user-turn.txt", "UserTurn", 11, "FiniteProcess.antt")
    proof_receipt("kernel-turn.txt", "KernelTurn", 18, "FiniteProcess.antt")
    requests = ("FiniteProcess.antt", "KernelTurn.antt", "UserTurn.antt")
    proof_receipt("execution.txt", "Execution", 21, *requests)
    proof_receipt("arm-process.txt", "ArmProcess", 16, *requests, "Execution.antt",
                  "RunEvents.antt", "CallEvent.antt", "Allowed.antt", "bridge/WordBridge.antt",
                  "bridge/Service.antt", "bridge/Emitted.antt", "bridge/Joined.antt")


def ledger():
    with (HERE / "coverage.tsv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    ids = [f"OW{i:02}" for i in range(1, 38)]
    require([r["id"] for r in rows] == ids, "expected OW01 through OW37 exactly once")
    for row in rows:
        require(row["result"] in COVERED + OPEN and all(row[k] for k in ("scope", "title", "criterion")),
                row["id"])
        require(not row["dependencies"] or set(row["dependencies"].split(",")) <= set(ids), row["id"])
        require((HERE / row["evidence"]).is_file(), row["evidence"])
    return rows


def table(rows):
    print("| ID | Result | Evidence | Scope |")
    print("| --- | --- | --- | --- |")
    for r in rows:
        print(f'| {r["id"]} | {r["result"]} | [{r["title"]}]({r["evidence"]}) | {r["scope"]} |')


def main():
    rows = ledger()
    if sys.argv[1:] == ["--table"]:
        table(rows)
        return
    require(not sys.argv[1:], "usage: status.py [--table]")
    rendered = StringIO()
    with redirect_stdout(rendered):
        table(rows)
    require((HERE / "README.md").read_text().endswith(rendered.getvalue()), "table differs from ledger")
    theory("checked.txt", dict(Construct=25, Graph=2, Finite=4, Events=5))
    theory("samples.txt", dict(Pins=6, Samples=6))
    separation()
    scalar_ordering()
    service_ordering()
    simulation()
    process_safety()
    variant()
    cat = (HERE / "program/result.txt").read_text()
    require("stubs: 0" in cat and "copied 65793 bytes exactly" in cat and
            cat.count("81762d7af15d17ed351fe603dfc459ba7087c1554862abc0bbe4d5d10b6ad5b3") == 3,
            "linked MIR rebuild")
    for script in ("receipts.py", "theory/test_program.py"):
        subprocess.run([sys.executable, "-B", HERE / script], check=True)
    total = sum(r["result"] in COVERED for r in rows)
    print(f"Reviewed coverage {total}/{len(rows)}. Remaining {len(rows) - total}.")
    for kind in OPEN:
        print(kind, " ".join(r["id"] for r in rows if r["result"] == kind))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Evidence check failed: {error}")
