#!/usr/bin/env python3
"""Run the fixed-reader RCU and reusable-slot SPSC experiments with CDSChecker."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

from run_cds import COUNTERS, EXPECTED_REV, ROOT, VENDOR, run


OUTPUT = ROOT / "results/final/protocols"
BUILD = ROOT / ".build/final_protocols"
CHECKER = BUILD / "checker"
PREDICTIONS = ROOT / "docs/PROTOCOL_PREDICTIONS.md"
BUILD_COMMAND = [
    "make", "-j2", "libmodel.so", "CXX=g++ -std=c++11",
    "CPPFLAGS=-Wall -g -O0 -Iinclude -I.",
]
TRACE_HEADER = re.compile(r"^Execution trace (\d+):([^\n]*)$", re.MULTILINE)
TRACE_WRITE = re.compile(
    r"^[ \t]*\d+\s+\d+\s+atomic write\s+relaxed\s+0x[0-9a-f]+\s+"
    r"(0x[0-9a-f]+)\b", re.MULTILINE,
)

RCU_COVERAGE = {
    0x524340: "read_old_no_reclaim",
    0x524341: "read_old_and_reclaim",
    0x524342: "read_new_no_reclaim",
    0x524343: "read_new_and_reclaim",
}
SPSC_COVERAGE = {
    0x535040 + 4 * produced + consumed: f"produced_{produced}_consumed_{consumed}"
    for produced in (1, 2)
    for consumed in range(produced + 1)
}
TESTS = (
    ("final_rcu_acquire", "final_rcu.cc", "GRACE_ORDER", "acquire", False,
     RCU_COVERAGE, {"read_old_and_reclaim", "read_new_and_reclaim"}),
    ("final_rcu_relaxed_grace", "final_rcu.cc", "GRACE_ORDER", "relaxed", True,
     RCU_COVERAGE, set()),
    ("final_spsc_acquire", "final_spsc_reuse.cc", "REUSE_ORDER", "acquire", False,
     SPSC_COVERAGE, {"produced_2_consumed_2"}),
    ("final_spsc_relaxed_reuse", "final_spsc_reuse.cc", "REUSE_ORDER", "relaxed", True,
     SPSC_COVERAGE, set()),
)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative(path):
    return path.relative_to(ROOT).as_posix()


def coverage_traces(content, markers):
    """Extract post-join markers from feasible, non-buggy verbose traces."""
    matches = list(TRACE_HEADER.finditer(content))
    coverage = Counter()
    example_trace = {}
    for index, header in enumerate(matches):
        if header.group(2).strip():
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(content)
        for value in TRACE_WRITE.findall(content[header.end():end]):
            marker = markers.get(int(value, 16))
            if marker:
                coverage[marker] += 1
                example_trace.setdefault(marker, int(header.group(1)))
    return dict(coverage), example_trace


def compile_and_run(test, timeout, env):
    name, source_filename, order_arg, order, expect_race, markers, required = test
    source = ROOT / "cdschecker_tests" / source_filename
    binary = BUILD / name
    compile_log = OUTPUT / f"{name}.build.log"
    trace_log = OUTPUT / f"{name}.log"
    compile_command = [
        "g++", "-std=c++11", "-O0", "-g", "-no-pie", "-Wl,-z,now",
        f"-I{relative(CHECKER / 'include')}", f"-I{relative(CHECKER)}",
        f"-D{order_arg}=memory_order_{order}", relative(source),
        f"-L{relative(CHECKER)}", "-lmodel", "-o", relative(binary),
    ]
    command = [relative(binary), "-v1"]
    row = {
        "test": name,
        "source": relative(source),
        "source_sha256": sha256(source),
        "order_parameter": order_arg,
        "memory_order": order,
        "expected_race_reachable": expect_race,
        "required_coverage": sorted(required),
        "compile_command": compile_command,
        "command": command,
        "build_log": relative(compile_log),
        "log": relative(trace_log),
    }
    _, code, timed_out, _ = run(compile_command, compile_log, timeout=timeout)
    if code != 0 or timed_out:
        row.update(status="compile_timeout" if timed_out else "compile_error",
                   compile_returncode=code)
        return row

    content, code, timed_out, elapsed = run(command, trace_log, timeout=timeout, env=env)
    row.update(returncode=code, timed_out=timed_out, seconds=elapsed)
    for key, label in COUNTERS.items():
        values = re.findall(rf"^{re.escape(label)}: (\d+)$", content, re.MULTILINE)
        row[key] = int(values[0]) if len(values) == 1 else None
    row["race_report_mentions"] = content.count("Data race detected")
    row["assertion_report_mentions"] = content.count("Program has hit assertion")
    row["coverage"], row["coverage_example_trace"] = coverage_traces(content, markers)

    if timed_out:
        row["status"] = "timeout"
    elif code != 0 or content.count("Model-checking complete:") != 1:
        row["status"] = "checker_error"
    elif any(row[key] is None for key in COUNTERS) or row["total"] != sum(
        row[key] for key in COUNTERS if key != "total"
    ):
        row["status"] = "counter_parse_error"
    elif sum(row["coverage"].values()) != row["complete_bug_free"]:
        row["status"] = "coverage_parse_error"
    elif expect_race and not (row["buggy"] > 0 and row["race_report_mentions"] > 0):
        row["status"] = "missing_expected_race"
    elif not expect_race and any(row[key] for key in (
        "buggy", "race_report_mentions", "assertion_report_mentions",
    )):
        row["status"] = "unexpected_bug"
    elif required.difference(row["coverage"]):
        row["status"] = "missing_required_coverage"
    else:
        row["status"] = "completed"
    return row


def run_experiments(timeout, summary):
    if not (VENDOR / "Makefile").is_file():
        raise ValueError("Missing vendored CDSChecker source")
    metadata = json.loads((VENDOR / "CS554_UPSTREAM.json").read_text())
    if metadata["revision"] != EXPECTED_REV:
        raise ValueError(f"Expected CDSChecker revision {EXPECTED_REV}")
    if "#define BOOTSTRAPBYTES (1024 * 1024)" not in (VENDOR / "mymemory.cc").read_text():
        raise ValueError("Vendored checker is missing its documented bootstrap compatibility patch")

    # Build independently of the check-in and final lock suites.
    if CHECKER.exists():
        shutil.rmtree(CHECKER)
    shutil.copytree(
        VENDOR, CHECKER,
        ignore=shutil.ignore_patterns(".git", "*.o", "*.d", "*.so", ".cs554-build-flags"),
    )
    compiler = subprocess.run(["g++", "--version"], capture_output=True, text=True, check=True)
    summary["compiler"] = compiler.stdout.splitlines()[0]
    _, code, timed_out, _ = run(BUILD_COMMAND, OUTPUT / "checker.build.log",
                                cwd=CHECKER, timeout=timeout)
    if code != 0 or timed_out:
        raise ValueError("Checker build failed. See results/final/protocols/checker.build.log")
    env = dict(os.environ, LD_LIBRARY_PATH=str(CHECKER))
    for test in TESTS:
        row = compile_and_run(test, timeout, env)
        summary["tests"].append(row)
        print(f"{row['test']}: {row['status']} total={row.get('total')} "
              f"buggy={row.get('buggy')} coverage={row.get('coverage')}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, default=120, help="per-build/run seconds")
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("--timeout must be positive")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    summary = {
        "schema_version": 1,
        "checker": "CDSChecker",
        "revision": EXPECTED_REV,
        "platform": platform.platform(),
        "checker_build_command": BUILD_COMMAND,
        "checker_build_log": relative(OUTPUT / "checker.build.log"),
        "checker_flags": ["-v1"],
        "predictions": relative(PREDICTIONS),
        "predictions_sha256": sha256(PREDICTIONS),
        "timeout_seconds": args.timeout,
        "bounds": {
            "rcu": "One registered reader, one dereference, one pointer-index replacement, two grace polls",
            "spsc": "One producer and one consumer, one slot, two items, two polls per awaited phase",
        },
        "tests": [],
    }
    try:
        run_experiments(args.timeout, summary)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        summary["infrastructure_error"] = str(error)
        print(str(error), file=sys.stderr)
    summary["passed"] = len(summary["tests"]) == len(TESTS) and all(
        test["status"] == "completed" for test in summary["tests"]
    )
    output = OUTPUT / "summary.json"
    staging = output.with_suffix(".json.tmp")
    staging.write_text(json.dumps(summary, indent=2) + "\n")
    staging.replace(output)
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
