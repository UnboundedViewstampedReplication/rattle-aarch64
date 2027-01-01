#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check historical OW receipts offline. No test execution or eligibility verdict."""
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
CASES = "cases/results/"
PAGES = (4096, 65536)


def require(ok, label):
    if not ok:
        raise ValueError(label)


def read(path):
    text = (HERE / path).read_text(encoding="utf-8")
    require(not re.search(r"\b(?:FAIL(?:ED)?|ERROR|PANIC)\b|\b[1-9]\d* (?:rejected|with holes|not,)", text),
            f"{path} records a failure")
    if "65536" in path or "64k.txt" in path or "rattle64.txt" in path:
        require(re.findall(r"^OW_GUEST_EXIT=(.*)$", text, re.M) == ["0"]
                and "AT_PAGESZ=65536" in text.splitlines(), f"{path} guest exit or page size")
    return text


def proofs(text, totals, name):
    summaries = re.findall(r"1 library checked together: (\d+) module\(s\), (\d+) declaration\(s\) admitted, 0 not,", text)
    rows = re.findall(r"^src/\S+\.antt: (\d+) declaration\(s\) admitted, 0 rejected, 0 with holes$", text, re.M)
    require([(int(a), int(b)) for a, b in summaries] == totals
            and len(rows) == sum(a for a, _ in totals)
            and sum(map(int, rows)) == sum(b for _, b in totals), f"{name} AnTT totals")


def services():
    rows = list(csv.DictReader(read("services/coverage.tsv").splitlines(), delimiter="\t"))
    names = [r["service"] for r in rows]
    groups = {"OW10": 21, "OW11": 8, "OW12": 38, "OW13": 26}
    require(len(set(names)) == 93 and names == read("services/peer-names.txt").splitlines()
            and Counter(r["group"] for r in rows) == groups, "service inventory")
    abi = "".join(f"{r['service']}\t{r['nr']}\t{int(r['u32_mask']) | (64 if r['form']=='7' else 0)}\n" for r in rows)
    require(sha256(abi.encode()).hexdigest() == "76cf1c8d302d17d2ff2df2c4c879154d4d2f290266c9fd61293bfa8002968470",
            "public ABI fingerprint")
    excluded = {"openat", "pipe2", "fcntl_getfl"}
    require(all(r["theorem"] == ("excluded" if r["service"] in excluded else "conditional") for r in rows),
            "conditional service boundary")
    expected = [(r["service"], r["test_ok"], r["test_errno"]) for r in rows]
    require(sum(int(o) for _, o, _ in expected) == 252 and sum(int(e) for _, _, e in expected) == 250
            and all(int(o) > 0 and (int(e) == 0) == (n == "getpid") for n, o, e in expected), "service outcomes")
    binaries = set()
    for page, suffix in zip(PAGES, ("4k", "64k")):
        data = read(f"services/linux-{suffix}.txt")
        require(re.findall(r"^case (\w+) ok=(\d+) error=(\d+)$", data, re.M) == expected
                and f"PASS services=93 requests=502 pages={page}" in data.splitlines(), f"services {page}")
        hashes = re.findall(r"^([0-9a-f]{64})  \./check$", data, re.M)
        require(len(hashes) == 1, f"service binary hash {page}")
        binaries.update(hashes)
    require(len(binaries) == 1, "service binary identity")
    log = read("services/proof/checked.txt")
    proofs(log, [(5, 187)], "services")
    proofs(read("services/proof/adapter/checked.txt"), [(3, 30)], "adapter")
    require(re.findall(r"^(\w+)\t(?:[0-9a-f]{8} ?)+$", read("services/proof/words.tsv"), re.M) == names,
            "emitted wrapper inventory")
    require(all(f"{g} {reply} {n} SAT premises, UNSAT negation" in log.splitlines()
                for g, n in groups.items() for reply in ("success", "errno"))
            and "UNSAT negation, SAT premises   open flag conversion is an involution" in log
            and re.search(r"^SAT altered openat shift, counterexample for x2 [1-9]\d*$", log, re.M)
            and "PASS 93 wrappers, two reply classes each" in log, "service proof paths and negative control")
    print("Services 93, per kernel 252 successes and 250 errors, 187 + 30 AnTT declarations, 186 Z3 paths")
    print("Conditional theorem excludes openat, pipe2 and fcntl_getfl")


def cases():
    for name, split, totals in (
        ("matched", [("rcpc", "64"), ("direct", "6394")], [(4, 69), (37, 6398)]),
        ("public", [("rcpc", "64"), ("extra", "18"), ("direct", "6376")], [(4, 69), (4, 24), (37, 6380)])):
        log = read(CASES + name + ".txt")
        proofs(log, totals, name)
        hashes = re.findall(r"^(?:native|qemu)_sha256=([a-f0-9]{64})$", log, re.M)
        counts = re.findall(r"^(\w+) +(\d+) vectors +ok (\d+)$", log, re.M)
        require(len(counts) == 10 and counts[:5] == counts[5:] and all(a == b for _, a, b in counts)
                and sum(int(a) for _, a, _ in counts[:5]) == 6458, f"{name} recorder totals")
        require(len(hashes) == 2 and hashes[0] == hashes[1] and "common=6458 synthesized_svc=0 raw_differences=0" in log
                and re.findall(r"^PASS (\w+) comparisons=(\d+)$", log, re.M) == split, name)
    raw = read(CASES + "raw.txt")
    require("common=10059 synthesized_svc=31 raw_differences=103" in raw
            and sum(map(int, re.findall(r"count=(\d+)", raw))) == 103, "raw discrepancies")
    require("aarch64" in read(CASES + "cpu.txt"), "case CPU record")
    models = {mode: read(CASES + mode + "-model.txt") for mode in ("native", "qemu")}
    for mode, gaps, unaligned, nf in (("native", 0, 72, 203), ("qemu", 16, 0, 187)):
        log = models[mode]
        require(f"summary: 10059 vectors, {gaps} unexplained. Explained and counted: {unaligned} model faults" in log
                and f"62 `tagged` skipped; 9794 lemmas pass by refl, {nf} more agree" in log, mode)
    differences = read(CASES + "qemu-diff.tsv").splitlines()
    ids = {line.split("\t")[0] for line in differences if "\tdiffer\t" in line}
    require(len(differences) == len(ids) == 16 and ids == set(re.findall(r"^ +((?:memory|atomic)-\d+) ", models["qemu"], re.M)),
            "QEMU model discrepancy inventory")
    sample = read(CASES + "compare.txt")
    require(all(s in sample.splitlines() for s in ("PASS vectors inputs=900 total_bytes=7445318 max=200000",
            "PASS arguments cases=12 including closed output", "PASS pick cases=4 normal=2 panic=2 message=2 signal=SIGILL")),
            "vector, argument and panic cases")
    edge = "PASS floats=f32,f64 unaligned=15 wide_args=14"
    guest = read(CASES + "rattle64.txt")
    require(read(CASES + "edges.txt").count(edge) == 2 and edge in guest
            and "PASS Rattle vector and raw argv/environment" in guest, "edge cases")
    for page, starts in zip(PAGES, (15500, 500)):
        initial = read(CASES + f"linux{page}.txt")
        stress = read(CASES + f"stress{page}.txt")
        require(f"pages={page} seed=20261227" in initial and initial.count("PASS argv=") == 11
                and f"PASS random_starts={starts} " in initial, f"startup {page}")
        shards = re.findall(r"^PASS random_starts=3750 bytes=(\d+) registers=x0\.\.x30 zero aligned_sp stack_bounds auxv$", stress, re.M)
        require(stress.count(f"pages={page} seed=20261227") == len(shards) == 4
                and sum(map(int, shards)) == 114387410 and "PASS total=15000 bytes=114387410" in stress,
                f"stress {page}")
    print("Cases 6458 matched and 6458 public, 900 vectors, 12 argument and 4 pick cases, 15000 stress starts per page size")
    print("Baseline 10059 vectors, 103 raw differences, 62 skipped, 0 native and 16 QEMU unexplained")


def ordering():
    proofs(read("ordering/atomic/check.txt"), [(1, 16)], "atomic")
    herd = read("ordering/herd.txt")
    tests = re.findall(r"^(\w+) (Never|Sometimes) [a-f0-9]{64}$", herd, re.M)
    never = ("CASFail1 LBLDAR MPAddLDAR MPCasLDAR MPDmb11 MPDmbLDAR MPReleaseLDAR MPSwapLDAR "
             "SBAddLDAR SBAddLDR SBCasLDAR SBCasLDR SBDmbLDAR SBDmbLDR SBReleaseLDAR SBSwapLDAR SBSwapLDR")
    sometimes = ("CASFail0 LBLDR MPAddLDR MPCasLDR MPDmb00 MPDmb01 MPDmb10 MPDmbLDR MPReleaseLDR "
                 "MPStoreLDAR MPStoreLDR MPSwapLDR SBReleaseLDR SBStoreLDAR SBStoreLDR")
    require("model aarch64.cat" in herd and sorted(tests) == sorted(
        [(n, "Never") for n in never.split()] + [(n, "Sometimes") for n in sometimes.split()]), "herd outcomes")
    for page in PAGES:
        run = read(f"ordering/linux{page}.txt")
        counts = re.findall(r"workers=40 stack=\d+ min_used=\d+ woke=(\d+) gate_timeouts=(\d+) "
                            r"tickets=960 CAS_success=960 CAS_failure_at_least=960 lock_count=960 forbidden=0$", run, re.M)
        require(Counter(counts) == {("40", "0"): 23, ("0", "40"): 3}
                and run.count(f"AT_PAGESZ={page} mode=work") == 10 and "PASS threads" in run
                and run.count("expected omitted wake detected status=42") == 3 and "timed_wait_ns>=1200000000" in run
                and run.count("refused=1 half_before=unavailable half_after=reused") == 3
                and run.count("clone_refused=64 half_after=reused") == 3, f"threads {page}")
        require(f"PASS page={page} LDAR STLR CBZ-CASAL=hit,miss,hit DMB-SVC-DMB=write,read,EBADF" in
                read(f"ordering/fragment/linux{page}.txt").splitlines(), f"instruction probes {page}")
    negatives = read("ordering/fragment/negative.txt").splitlines()
    require(negatives == [f"PASS {case} rejected by {word}_words" for word, case in (
            ("service", "missing-pre"), ("service", "missing-post"), ("cas", "missing-guard"), ("cas", "wrong-operand"))],
            "ordering negative controls")
    print("Ordering 16 atomic declarations, 32 herd outcomes, 26 thread rounds per page size including 3 omitted wakes, 4 rejected mutations")


def obligations():
    lines = read("obligations/checked.txt").splitlines()
    rejected = "REJECT wrong seventh argument at 65520 expected 65536"
    require(lines.count(rejected) == 1, "seventh argument negative control")
    lines.remove(rejected)
    require(len(lines) == len(set(lines)) == 46 and all(s.startswith("UNSAT negation, SAT premises   ") for s in lines)
            and Counter(s.split()[4] for s in lines) == {"OW02": 20, "OW03": 12, "OW06": 4, "OW08": 10},
            "symbolic obligations")
    for group, n in (("OW02", 10), ("OW08", 5)):
        page_sets = [{s.split(f"{group} {page} ")[1] for s in lines if f"{group} {page} " in s} for page in PAGES]
        require(page_sets[0] == page_sets[1] and len(page_sets[0]) == n, f"{group} matching page obligations")
    print("Obligations OW02 20, OW03 12, OW06 4 and OW08 10, incorrect seventh argument rejected")


if __name__ == "__main__":
    print("Historical receipts only. No live execution.")
    try:
        for check in (services, cases, ordering, obligations):
            check()
    except (ValueError, KeyError, IndexError, OSError) as exc:
        raise SystemExit(f"Receipt check failed: {exc}")
