#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run proof targets with their cost measured, plan them, and give one verdict over the records.

  plan --timing RECORD.json|PROFILE.gz... --jobs N [--out plan.json] [TARGET...]
      deals each target to exactly one of N jobs, the slowest first. Without TARGETs: every proof target.
      A job's predicted time is the sum of its steps' times: Bazel runs steps side by side, so it is an upper bound.
  run --revision REV --out DIR [--fresh] [--plan plan.json --job K] [--kill-over MB] [TARGET...]
      one `bazel test` from rattle/, and DIR/record.json: time, peak memory, threads, each step and its key.
      A step that ran out of memory gets one more try, on one thread.
  verdict --revision REV --plan plan.json [--origin RECORD.json...] [--out verdict.json] RECORD.json...
      passes only if every planned target passed on REV from clean sources and the tests of this file pass.

On Linux, in a git checkout (or with GIT_DIR and GIT_WORK_TREE set). README.md in proof-run/ has the limits.
"""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import statistics
import subprocess
import sys
import threading
import time

import proof_run

HERE = Path(__file__).resolve().parent
DEFINES = ["--define=a64_logic=on", "--define=a64_assembler=on", "--define=a64_quick=on"]
# What a checker or the system says when memory ran out. A refused proof says none of these.
MEMORY = re.compile(r"\(Exit 137\)|\(Killed\)|^Killed$|memory allocation of \d+ bytes failed|"
                    r"could not allocate more memory|would not commit more memory|Cannot allocate memory|"
                    r"[Oo]ut of memory|std::bad_alloc", re.M)
FAILED = re.compile(r"^ERROR: [^\n]*? failed: ", re.M)


def failures(output):
    """The failed actions of a run's output, each as a memory failure or a refusal."""
    found = []
    starts = [m.start() for m in FAILED.finditer(output)]
    for start, end in zip(starts, starts[1:] + [len(output)]):
        block = output[start:end]
        block = re.split(r"^(?:\[[\d,]+ / [\d,]+\]|INFO:|//\S+ +(?:\(cached\) )?(?:PASSED|FAILED|NO STATUS))", block, flags=re.M)[0]
        head = block.split("\n", 1)[0]
        label = (re.search(r"failed: .*?from \S+ rule target (//[^\s)]+)\)", head)
                 or re.search(r" of (//\S+) failed: ", head))
        found.append(dict(label=label[1] if label else None,
                          kind="memory" if MEMORY.search(block) else "refused",
                          excerpt=block.strip()[:600]))
    return found


class Watch(threading.Thread):
    """Samples the processes below a Bazel server: their memory together, the largest one, and its threads."""

    def __init__(self, server, kill_over):
        super().__init__(daemon=True)
        self.server, self.kill_over = server, kill_over
        self.peak = self.peak_process = self.threads = 0
        self.killed = []
        self.stop = threading.Event()

    def sample(self):
        parent, status = {}, {}
        for folder in Path("/proc").glob("[0-9]*"):
            try:
                text = (folder / "status").read_text()
            except OSError:
                continue
            fields = dict(line.split(":\t", 1) for line in text.splitlines() if ":\t" in line)
            pid = int(folder.name)
            parent[pid], status[pid] = int(fields["PPid"]), fields
        total = 0
        for pid, fields in status.items():
            above = pid
            while above in parent and above != self.server:
                above = parent[above]
            if above != self.server or pid == self.server or "VmRSS" not in fields:
                continue
            megabytes = int(fields["VmRSS"].split()[0]) // 1024
            total += megabytes
            checker = fields["Name"].startswith(("rattle", "antt"))
            self.peak_process = max(self.peak_process, megabytes)
            if checker:
                self.threads = max(self.threads, int(fields["Threads"]))
            if checker and self.kill_over and megabytes > self.kill_over:
                try:
                    os.kill(pid, signal.SIGKILL)
                    self.killed.append(dict(process=fields["Name"], megabytes=megabytes))
                except OSError:
                    pass
        self.peak = max(self.peak, total)

    def run(self):
        while not self.stop.wait(0.2):
            self.sample()


def bazel_attempt(bazel, startup, command, targets, out, number, kill_over):
    profile, log = out / f"{number}.profile.gz", out / f"{number}.execution.json"
    server = int(subprocess.run([bazel, *startup, "info", "server_pid"], check=True, capture_output=True,
                                text=True).stdout)
    words = [bazel, *startup, "test", *command, f"--profile={profile}", "--noslim_profile",
             "--experimental_profile_include_target_label", f"--execution_log_json_file={log}",
             "--test_output=errors", "--keep_going", *targets]
    watch = Watch(server, kill_over)
    watch.start()
    start = time.time()
    done = subprocess.run(words, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace")
    seconds = round(time.time() - start, 1)
    watch.stop.set()
    watch.join()
    (out / f"{number}.log").write_text(done.stdout)
    return dict(command=words, exit=done.returncode, seconds=seconds, peak_megabytes=watch.peak,
                peak_process_megabytes=watch.peak_process, checker_threads=watch.threads,
                jobs=next((w.split("=")[1] for w in command if w.startswith("--jobs=")), "Bazel's default"),
                killed_by_runner=watch.killed, failures=failures(done.stdout), log=f"{number}.log",
                profile=profile.name), done.stdout, profile, log


def keys(log):
    """(step, target) -> the digest of its action, from an execution log."""
    found = {}
    if not log.is_file():
        return found
    text, at, decoder = log.read_text(), 0, json.JSONDecoder()
    while True:
        while at < len(text) and text[at].isspace():
            at += 1
        if at == len(text):
            return found
        spawn, at = decoder.raw_decode(text, at)
        step = proof_run.STEPS.get(spawn.get("mnemonic"))
        if step and spawn.get("digest", {}).get("hash"):
            found[step, spawn.get("targetLabel")] = spawn["digest"]["hash"]


def source_state(revision):
    """"clean" if the work tree is the revision, as git sees it."""
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, cwd=HERE.parent)
    cwd = os.environ.get("GIT_WORK_TREE") or top.stdout.strip() or str(HERE.parent)
    paths = ["--", ".", ":(exclude)antt/mathlib"]
    changed = subprocess.run(["git", "diff", "--quiet", revision, *paths], cwd=cwd).returncode
    new = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", *paths, ":(exclude)rattle/build"],
                         cwd=cwd, capture_output=True, text=True)
    return "clean" if changed == 0 and new.returncode == 0 and not new.stdout.strip() else "differs"


def well(record):
    """Whether the last try ended without a failure, every test passed and every library was built. A library
    has no result line of its own. In a fresh run its own step has to be there."""
    if record["attempts"][-1]["exit"] != 0:
        return False
    built = {step["target"] for step in record["steps"]}
    for target in record["targets"]:
        result = record["results"].get(target, {}).get("result")
        library = result is None and not target.endswith("_test")
        if not (target in built or not record["fresh"] if library else result == "PASSED"):
            return False
    return True


def run(args, bazel="bazel"):
    targets = list(args.targets)
    if args.plan:
        targets += json.loads(args.plan.read_text())["jobs"][args.job]["targets"]
    if not targets:
        sys.exit("run: no target")
    out = args.out.resolve()
    out.mkdir(parents=True)
    command, startup = list(DEFINES), []
    if args.fresh:
        # A new output base and no other cache: nothing can be answered from an earlier run.
        startup = [f"--output_base={out / 'base'}"]
        command += ["--disk_cache=", "--remote_cache=", "--noremote_accept_cached", "--nocache_test_results",
                    "--run_validations"]
    before = source_state(args.revision)
    record = dict(run=args.run_id or f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{os.getpid()}",
                  revision=args.revision, fresh=args.fresh, targets=targets, attempts=[])
    steps, results, cached = {}, {}, set()
    number, extra, kill_over = 1, [], args.kill_over
    while True:
        attempt, output, profile, log = bazel_attempt(bazel, startup, command + extra, targets, out, number, kill_over)
        record["attempts"].append(attempt)
        found = keys(log)
        if profile.is_file():
            for step, target, how in proof_run.steps(profile):
                before_how = steps.get((step, target))
                # What the first try proved, the second only finds: it stays `ran`.
                if before_how is None or before_how["how"] != "ran":
                    steps[step, target] = dict(step=step, target=target, how=how,
                                               key=found.get((step, target)) or (before_how or {}).get("key"))
        for target, was_cached, result in re.findall(proof_run.LINE, output, re.M):
            results[target] = dict(result=result, cached=bool(was_cached) and results.get(target, {}).get("cached", True))
        failed = attempt["failures"]
        if not (number == 1 and attempt["exit"] and failed
                and all(f["kind"] == "memory" and f["label"] for f in failed)):
            break
        # A clean retry: a new server, one job, and one thread for what ran out of memory.
        subprocess.run([bazel, *startup, "shutdown"], check=False)
        extra = ["--jobs=1", "--define=proof_one_thread=" + ",".join(sorted({f["label"] for f in failed}))]
        number, kill_over = 2, args.kill_over if args.kill_both else 0
    seconds = {}
    for attempt in record["attempts"]:
        seconds.update(durations(out / attempt["profile"]))
    for key, step in steps.items():
        step["seconds"] = seconds.get(key)
    after = source_state(args.revision)
    record.update(source="clean" if before == after == "clean" else "differs", steps=list(steps.values()),
                  results=results, seconds=round(sum(a["seconds"] for a in record["attempts"]), 1),
                  peak_megabytes=max(a["peak_megabytes"] for a in record["attempts"]))
    record["passed"] = well(record)
    (out / "record.json").write_text(json.dumps(record, indent=1) + "\n")
    for n, a in enumerate(record["attempts"], 1):
        print(f"attempt {n}: exit {a['exit']}, {a['seconds']} s, peak {a['peak_megabytes']} MB, "
              f"{a['checker_threads']} threads, {[f['kind'] for f in a['failures']]}")
    print(f"run: {'PASS' if record['passed'] else 'FAIL'}: {out / 'record.json'}")
    return 0 if record["passed"] else 1


def durations(profile):
    """(step, target) -> seconds of its action."""
    if not profile.is_file():
        return {}
    opened = proof_run.gzip.open if profile.suffix == ".gz" else open
    with opened(profile) as file:
        events = json.load(file)["traceEvents"]
    return {(proof_run.STEPS[e["args"]["mnemonic"]], e["args"]["target"]): round(e["dur"] / 1e6, 1)
            for e in events if e.get("cat") == "action processing"
            and e.get("args", {}).get("mnemonic") in proof_run.STEPS}


def weights(records, targets):
    """Seconds for each target, from the records, and where each figure comes from."""
    ran, reused = {}, {}
    for record in records:
        for step in record.get("steps", []) if isinstance(record, dict) else []:
            seconds = step.get("seconds") if isinstance(step, dict) else None
            if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not 0 <= seconds < 1e6:
                continue
            into = ran if step.get("how") == "ran" else reused
            into.setdefault(step.get("target"), {})[step.get("step")] = seconds
    ran = {t: sum(s.values()) for t, s in ran.items()}
    reused = {t: sum(s.values()) for t, s in reused.items()}
    default = statistics.median(ran.values()) if ran else 1.0
    found = {}
    for target in targets:
        # A test's proof is the steps of the crate that it tests.
        names = [target, target.removesuffix("_test")]
        for source, table in (("ran", ran), ("reused", reused)):
            name = next((n for n in names if n in table), None)
            if name:
                found[target] = (table[name], source)
                break
        else:
            found[target] = (default, "no timing")
    return found


def plan(records, targets, jobs):
    """Deals each target to one job: the slowest first, each to the job with the least so far."""
    targets = sorted(set(targets))
    weight = weights(records, targets)
    bins = [dict(targets=[], predicted_seconds=0.0) for _ in range(max(1, min(jobs, len(targets))))]
    order = {"ran": 0, "no timing": 1, "reused": 2}
    for target in sorted(targets, key=lambda t: (order[weight[t][1]], -weight[t][0], t)):
        job = min(bins, key=lambda b: b["predicted_seconds"])
        job["targets"].append(target)
        job["predicted_seconds"] = round(job["predicted_seconds"] + weight[target][0], 1)
    assert sorted(t for b in bins for t in b["targets"]) == targets
    return dict(jobs=bins, targets=len(targets),
                weighed_by={s: sum(1 for w in weight.values() if w[1] == s) for s in order},
                predicted_longest_seconds=max(b["predicted_seconds"] for b in bins))


def verdict(revision, planned, records, origins):
    """The verdict over the records of one planned run. Its `refused` is empty only for a pass."""
    refused, results, steps = [], {}, {}
    ran = {}
    for record in origins + records:
        for step in record.get("steps", []):
            if step.get("how") == "ran" and step.get("key") and record.get("passed"):
                ran.setdefault(step["key"], dict(run=record["run"], revision=record["revision"]))
    for record in records:
        name = record.get("run", "a record without a run")
        if record.get("revision") != revision:
            refused.append(f"mixed revision: {name} is of {record.get('revision')}")
            continue
        if record.get("source") != "clean":
            refused.append(f"stale source: {name} ran sources that differ from {revision}")
            continue
        results.update(record.get("results", {}))
        for step in record.get("steps", []):
            before = steps.get((step["step"], step["target"]))
            if before is None or step["how"] == "ran":
                steps[step["step"], step["target"]] = dict(step, seen_in=name)
    wanted = sorted(t for job in planned["jobs"] for t in job["targets"])
    for target in wanted:
        result = results.get(target, {}).get("result")
        # A library has no result line of its own: it counts if the run that built it passed.
        if result is None and not target.endswith("_test") and any(
                r.get("passed") and r.get("revision") == revision and r.get("source") == "clean"
                and target in r.get("targets", []) for r in records):
            continue
        if result is None:
            refused.append(f"missing job: {target} has no result")
        elif result != "PASSED":
            refused.append(f"failed: {target} is {result}")
    reused = []
    for step in steps.values():
        if step["how"] != "ran":
            origin = ran.get(step.get("key"))
            reused.append(dict(step=step["step"], target=step["target"], how=step["how"],
                               key=step.get("key") or "unknown",
                               original_run=origin["run"] if origin else "unknown",
                               original_revision=origin["revision"] if origin else "unknown",
                               originally="ran" if origin else "unknown"))
    cached = sorted(t for t in wanted if results.get(t, {}).get("cached"))
    fresh = not refused and not reused and not cached and bool(steps) and all(r.get("fresh") for r in records)
    label = "REFUSED" if refused else "full fresh pass" if fresh else \
        f"pass with reuse: not a full fresh pass ({len(reused)} steps and {len(cached)} tests reused)"
    builders = {t: results.get(t, {}).get("result", "not run") for t in wanted if "verified_verdict_test" in t}
    return dict(revision=revision, verdict=label, refused=refused, planned=len(wanted),
                steps=len(steps), ran=len(steps) - len(reused), reused=reused, reused_tests=cached,
                builders=builders, excluded=sorted(set(proof_run.declared()) - set(wanted)),
                runs=[dict(run=r.get("run"), seconds=r.get("seconds"), peak_megabytes=r.get("peak_megabytes"),
                           commands=[a["command"] for a in r.get("attempts", [])],
                           memory_failures=[f for a in r.get("attempts", []) for f in a["failures"]
                                            if f["kind"] == "memory"]) for r in records],
                longest_job=dict(predicted_seconds=planned.get("predicted_longest_seconds"),
                                 observed_seconds=max((r.get("seconds") or 0 for r in records), default=None)))


def read(paths):
    """The records, each judged again from what Bazel did in it."""
    records = [json.loads(path.read_text()) for path in paths]
    return [dict(it, passed=well(it)) if "attempts" in it else it for it in records]


def timing(path):
    """A record, or a Bazel profile (.gz) of a run that the caller accepts as one."""
    if path.suffix != ".gz":
        return read([path])[0]
    seconds = durations(path)
    return dict(passed=True, steps=[dict(step=s, target=t, how=how, seconds=seconds.get((s, t)))
                                    for s, t, how in proof_run.steps(path)])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="do", required=True)
    p = commands.add_parser("plan")
    p.add_argument("--timing", type=Path, nargs="*", default=[])
    p.add_argument("--jobs", type=int, required=True)
    p.add_argument("--out", type=Path)
    p.add_argument("targets", nargs="*")
    r = commands.add_parser("run")
    r.add_argument("--revision", required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--fresh", action="store_true")
    r.add_argument("--plan", type=Path)
    r.add_argument("--job", type=int, default=0)
    r.add_argument("--run-id")
    r.add_argument("--kill-over", type=int, default=0, help="to try the retry: kill a checker above this many MB")
    r.add_argument("--kill-both", action="store_true", help="kill it in the second try too")
    r.add_argument("targets", nargs="*")
    v = commands.add_parser("verdict")
    v.add_argument("--revision", required=True)
    v.add_argument("--plan", type=Path, required=True)
    v.add_argument("--origin", type=Path, nargs="*", default=[])
    v.add_argument("--out", type=Path)
    v.add_argument("records", type=Path, nargs="+")
    args = parser.parse_args(argv)

    if args.do == "run":
        return run(args)
    if args.do == "plan":
        records = [timing(path) for path in args.timing]
        if not all(record.get("passed") for record in records):
            sys.exit("plan: a timing record is of a run that did not pass")
        result = plan(records, args.targets or proof_run.declared(), args.jobs)
        result["timing_from"] = [path.name for path in args.timing]
    else:
        tooling = subprocess.run([sys.executable, "-B", str(HERE / "proof_runner_test.py")],
                                 capture_output=True, text=True)
        result = verdict(args.revision, json.loads(args.plan.read_text()), read(args.records), read(args.origin))
        if tooling.returncode:
            result["verdict"] = "REFUSED"
            result["refused"].insert(0, "the tooling tests fail: " + tooling.stderr.strip()[-400:])
        result["tooling_tests"] = (tooling.stderr.strip().splitlines() or ["no output"])[-1]
    text = json.dumps(result, indent=1) + "\n"
    if args.out:
        args.out.write_text(text)
    if args.do == "plan":
        print(text if not args.out else f"plan: {result['targets']} targets in {len(result['jobs'])} jobs, "
              f"longest predicted {result['predicted_longest_seconds']} s, weighed by {result['weighed_by']}")
        return 0
    for line in result["refused"]:
        print("verdict:", line)
    print(f"verdict: {result['verdict']}; {result['planned']} targets, {result['steps']} steps, {result['ran']} ran")
    return 1 if result["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
