#!/usr/bin/env python3
"""Build and run final Peterson and Dekker harnesses with the pinned CDSChecker."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

from run_cds import COUNTERS, EXPECTED_REV

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor/cdschecker"
OUT = ROOT / "results/final/locks"
PREDICTIONS = ROOT / "docs/LOCK_PREDICTIONS.md"
BUILD = ("make", "-j2", "libmodel.so", "CXX=g++ -std=c++11", "CPPFLAGS=-Wall -g -O0 -Iinclude -I.")
COMPILER_FLAGS = ("-std=c++11", "-O0", "-g", "-no-pie", "-Wl,-z,now")


@dataclass(frozen=True)
class Case:
    name: str
    source: str
    options: tuple[str, ...]
    property: str
    bounds: dict[str, int]
    predicted: str
    mode: str = "safety"


PET_EXCHANGE_BOUNDS = {"workers": 2, "guard_polls_per_worker": 1, "unlocks": 0}
PET_REPEAT_BOUNDS = {"workers": 2, "attempts_per_worker": 2, "guard_polls_per_attempt": 2}
DEKKER_BOUNDS = {
    "workers": 2,
    "attempts_per_worker": 1,
    "opposing_flag_loads_per_attempt": 3,
    "conflict_turn_loads_per_attempt": 3,
    "additional_wait_turn_loads_per_attempt": 3,
}
PET_ENTRY = "At most one contender passes its initial guard, with neither flag cleared."
PAYLOAD = "Instrumented payload increments are race-free and final count equals admissions."
DEKKER_WEAK = ("STORE_ORDER=memory_order_release", "LOAD_ORDER=memory_order_acquire")
DEKKER_SC = ("STORE_ORDER=memory_order_seq_cst", "LOAD_ORDER=memory_order_seq_cst")

CASES = (
    Case("peterson_exchange_relaxed", "peterson_exchange", ("EXCHANGE_ORDER=memory_order_relaxed",),
         PET_ENTRY, PET_EXCHANGE_BOUNDS, "assertion"),
    Case("peterson_exchange_acqrel", "peterson_exchange", ("EXCHANGE_ORDER=memory_order_acq_rel",),
         PET_ENTRY, PET_EXCHANGE_BOUNDS, "clean"),
    Case("peterson_repeat_plain", "peterson_repeat", ("USE_TURN_EXCHANGE=0",),
         PAYLOAD, PET_REPEAT_BOUNDS, "race"),
    Case("peterson_repeat_acqrel", "peterson_repeat", ("USE_TURN_EXCHANGE=1",),
         PAYLOAD, PET_REPEAT_BOUNDS, "clean"),
    Case("dekker_acqrel", "dekker", DEKKER_WEAK, PAYLOAD, DEKKER_BOUNDS, "race"),
    Case("dekker_seqcst", "dekker", DEKKER_SC, PAYLOAD, DEKKER_BOUNDS, "clean"),
    Case("dekker_entry_fences", "dekker", (*DEKKER_WEAK, "ENTRY_FENCE=1"),
         PAYLOAD, DEKKER_BOUNDS, "measure"),
    Case("peterson_repeat_acqrel_cover", "peterson_repeat", ("USE_TURN_EXCHANGE=1", "COVER_PROGRESS=1"),
         "Each worker completes both acquisitions in one feasible checker execution.",
         PET_REPEAT_BOUNDS, "cover", "coverage"),
    Case("dekker_seqcst_retry_cover", "dekker", (*DEKKER_SC, "COVER_PROGRESS=1"),
         "Both workers enter and at least one enters after withdrawal and reassertion.",
         DEKKER_BOUNDS, "cover", "coverage"),
)

SUMMARY_PATTERN = re.compile(
    r"^(" + "|".join(re.escape(label) for label in COUNTERS.values()) + r"): (\d+)\s*$"
)
LABEL_KEY = {label: key for key, label in COUNTERS.items()}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def execute(command, log: Path, *, cwd: Path, timeout: int, env=None):
    start = time.monotonic()
    with log.open("w", encoding="utf-8") as output:
        try:
            completed = subprocess.run(
                command, cwd=cwd, stdout=output, stderr=subprocess.STDOUT, timeout=timeout, env=env
            )
            code = completed.returncode
        except subprocess.TimeoutExpired:
            output.write(f"\nRunner timeout after {timeout} seconds.\n")
            code = None
    return code, round(time.monotonic() - start, 6)


def witness_log(raw: Path, content: str):
    """Save the first full checker diagnostic for quick inspection."""
    start = content.find("Program output from execution ")
    trace_start = content.find("Execution trace ", start)
    trace_end = re.search(r"^HASH .*\n-+\n", content[trace_start:], re.MULTILINE) if trace_start >= 0 else None
    if start < 0 or trace_end is None:
        return None
    path = raw.with_suffix(".witness.txt")
    path.write_text(content[start:trace_start + trace_end.end()], encoding="utf-8")
    return str(path.relative_to(ROOT))


def preserve_log(raw: Path):
    if raw.stat().st_size <= 256 * 1024:
        return raw
    compressed = raw.with_suffix(".log.gz")
    with raw.open("rb") as source, compressed.open("wb") as target:
        with gzip.GzipFile(filename="", fileobj=target, mode="wb", mtime=0) as archive:
            shutil.copyfileobj(source, archive)
    raw.unlink()
    return compressed


def parse(content: str, source: Path, case: Case):
    numbers = {}
    has_completion = False
    for line in content.splitlines():
        if line.startswith("******* Model-checking complete:"):
            has_completion = True
        match = SUMMARY_PATTERN.fullmatch(line)
        if match:
            numbers[LABEL_KEY[match[1]]] = int(match[2])

    race_reports = content.count("[BUG] Data race detected")
    assertions = re.findall(r"\[BUG\] Program has hit assertion in file (.+?) at line (\d+)", content)
    coverage_reports = 0
    if case.mode == "coverage":
        lines = source.read_text().splitlines()
        (cover_line,) = [line for line, text in enumerate(lines, 1) if "// progress target" in text]
        coverage_reports = sum(
            Path(filename).name == source.name and int(line) == cover_line
            for filename, line in assertions
        )

    if set(numbers) != set(COUNTERS) or not has_completion:
        return numbers, "incomplete", race_reports, len(assertions), coverage_reports
    if numbers["total"] != sum(numbers[key] for key in COUNTERS if key != "total"):
        return numbers, "inconsistent_counters", race_reports, len(assertions), coverage_reports
    if not (numbers["complete_bug_free"] or numbers["buggy"]):
        return numbers, "no_feasible_execution", race_reports, len(assertions), coverage_reports
    return numbers, "completed", race_reports, len(assertions), coverage_reports


def classify(row):
    if row["mode"] == "coverage":
        if not row["race_report_mentions"] and row["buggy"] == row["cover_goal_witnesses"]:
            return "cover" if row["cover_goal_witnesses"] else "unreached"
        return "unexpected_bug"
    if not row["buggy"]:
        return "clean"
    if row["race_report_mentions"]:
        return "race"
    if row["assertion_report_mentions"]:
        return "assertion"
    return "unexpected_bug"


def run_case(case: Case, scratch: Path, checker: Path, timeout: int):
    source = Path("cdschecker_tests") / f"final_{case.source}.cc"
    binary = scratch / case.name
    options = [f"-D{value}" for value in case.options]
    command = [
        "g++", *COMPILER_FLAGS, "-I", str(checker / "include"), "-I", str(checker),
        *options, str(source), "-L", str(checker), "-lmodel", "-o", str(binary),
    ]
    compile_log = OUT / f"{case.name}.build.log"
    code, _ = execute(command, compile_log, cwd=ROOT, timeout=timeout)
    row = {
        "test": case.name,
        "mode": case.mode,
        "property": case.property,
        "bounds": case.bounds,
        "predicted": case.predicted,
        "source": str(source),
        "source_sha256": sha256(ROOT / source),
        "compile_command": [word.replace(str(scratch), "<scratch>") for word in command],
        "compile_log": str(compile_log.relative_to(ROOT)),
        "checker_command": [f"<scratch>/{case.name}"],
        "compile_exit_code": code,
    }
    if code != 0:
        return {**row, "status": "compile_timeout" if code is None else "compile_error"}

    raw = OUT / f"{case.name}.log"
    code, seconds = execute(
        [str(binary)], raw, cwd=scratch, timeout=timeout,
        env={**os.environ, "LD_LIBRARY_PATH": str(checker)},
    )
    content = raw.read_text(encoding="utf-8", errors="replace")
    counts, status, race_reports, assertions, cover_reports = parse(content, ROOT / source, case)
    if code != 0:
        status = "timeout" if code is None else "checker_error"
    row.update(counts)
    row.update(
        status=status,
        exit_code=code,
        seconds=seconds,
        race_report_mentions=race_reports,
        assertion_report_mentions=assertions,
        cover_goal_witnesses=cover_reports,
        first_witness=witness_log(raw, content),
        log=str(preserve_log(raw).relative_to(ROOT)),
    )
    if status == "completed":
        row["observed"] = classify(row)
        row["prediction_matches"] = (
            None if case.predicted == "measure" else case.predicted == row["observed"]
        )
    return row


def store_report(summary):
    temporary = OUT / "summary.json.tmp"
    temporary.write_text(json.dumps(summary, indent=2) + "\n")
    temporary.replace(OUT / "summary.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, default=120, help="seconds per build or run")
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("--timeout must be positive")

    revision = json.loads((VENDOR / "CS554_UPSTREAM.json").read_text())["revision"]
    if revision != EXPECTED_REV:
        raise SystemExit(f"Expected CDSChecker revision {EXPECTED_REV}; found {revision}.")
    OUT.mkdir(parents=True, exist_ok=True)
    summary = {
        "schema_version": 1,
        "checker": "CDSChecker",
        "revision": revision,
        "compiler": subprocess.check_output(["g++", "--version"], text=True).splitlines()[0],
        "platform": platform.platform(),
        "checker_build_command": list(BUILD),
        "checker_environment": {"LD_LIBRARY_PATH": "<scratch>/checker"},
        "checker_options": "Defaults; no CLI flags.",
        "compatibility_patch": "scripts/patches/cdschecker-bootstrap.patch",
        "predictions": str(PREDICTIONS.relative_to(ROOT)),
        "predictions_sha256": sha256(PREDICTIONS),
        "timeout_seconds": args.timeout,
        "count_unit": "Checker candidates, including complete bug-free, redundant, buggy, and infeasible.",
        "coverage_method": "Dedicated inverted post-join assertions produce feasible goal witnesses.",
        "tests": [],
    }

    # The checker discovers writable program regions from /proc/self/maps.
    # Use a space-free binary path and a private build so concurrent experiment
    # runners can build without touching each other's object files.
    with tempfile.TemporaryDirectory(prefix="cs554-final-locks-", dir="/tmp") as work:
        scratch = Path(work)
        checker = scratch / "checker"
        shutil.copytree(
            VENDOR, checker,
            ignore=shutil.ignore_patterns(".git", "*.o", "*.so", ".*.d", ".cs554-build-flags", "README.html"),
        )
        code, _ = execute(BUILD, OUT / "checker.build.log", cwd=checker, timeout=args.timeout)
        summary["checker_build_exit_code"] = code
        if code != 0:
            store_report(summary)
            print("Checker build failed. See results/final/locks/checker.build.log.", file=sys.stderr)
            return 1

        for case in CASES:
            row = run_case(case, scratch, checker, args.timeout)
            summary["tests"].append(row)
            print(
                f"{case.name}: {row['status']} total={row.get('total')} "
                f"buggy={row.get('buggy')} observed={row.get('observed')}",
                flush=True,
            )

    store_report(summary)
    return int(any(
        row["status"] != "completed" or row.get("prediction_matches") is False
        for row in summary["tests"]
    ))


if __name__ == "__main__":
    sys.exit(main())
