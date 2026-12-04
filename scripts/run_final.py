#!/usr/bin/env python3
"""Validate the saved suites or rerun them, then build the final report."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from run_experiments import ROOT, tables_and_validate

MODELS = ("sc", "tso", "ra", "sra")
BASELINE_ROWS = (
    ("Peterson: plain", "peterson_unfenced"),
    ("Peterson: MFENCE", "peterson_mfence"),
    ("Peterson: shared dummy exchange", "peterson_rmw_fence"),
    ("Peterson: turn exchange", "peterson_turn_rmw"),
    ("Dekker: initial doorway", "dekker_entry"),
    ("2+2W calibration", "twop2w"),
)
PET_ROWS = (
    ("Plain", "final_peterson_plain"),
    ("Shared dummy exchange", "final_peterson_shared_dummy"),
    ("Turn exchange", "final_peterson_turn_exchange"),
)
SB_ROWS = (
    ("Shared dummy location", "final_sb_shared_dummy"),
    ("Separate dummy locations", "final_sb_disjoint_dummy"),
)
LOCK_ROWS = (
    ("Peterson: relaxed turn exchange", "peterson_exchange_relaxed"),
    ("Peterson: acq-rel turn exchange", "peterson_exchange_acqrel"),
    ("Repeated Peterson: plain turn store", "peterson_repeat_plain"),
    ("Repeated Peterson: acq-rel exchange", "peterson_repeat_acqrel"),
    ("Dekker: release/acquire", "dekker_acqrel"),
    ("Dekker: SC", "dekker_seqcst"),
    ("Dekker: SC entry fences", "dekker_entry_fences"),
)
PROTOCOL_ROWS = (
    ("RCU: acquire completion", "final_rcu_acquire"),
    ("RCU: relaxed completion", "final_rcu_relaxed_grace"),
    ("SPSC: acquire recycle", "final_spsc_acquire"),
    ("SPSC: relaxed recycle", "final_spsc_relaxed_reuse"),
)


def read_result(path):
    return json.loads((ROOT / "results" / path).read_text())


def verify_hash(path, expected):
    if hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != expected:
        raise ValueError(f"Input changed since the recorded run: {path}")


def language_rows(summary):
    if not summary.get("passed", summary.get("checker_build_exit_code") == 0):
        raise ValueError("A language suite did not complete its validation")
    if "predictions_sha256" in summary:
        verify_hash(summary["predictions"], summary["predictions_sha256"])
    rows = {}
    for row in summary["tests"]:
        if row["status"] != "completed" or row["total"] < 1 or row.get("prediction_matches") is False:
            raise ValueError(f"Incomplete test: {row['test']}")
        counts = ("complete_bug_free", "buggy", "infeasible", "redundant")
        if sum(row[field] for field in counts) != row["total"]:
            raise ValueError(f"Inconsistent counts: {row['test']}")
        if "source_sha256" in row and "source" in row:
            verify_hash(row["source"], row["source_sha256"])
        if "source_files_sha256" in row:
            for path, digest in row["source_files_sha256"].items():
                verify_hash(path, digest)
        if not (ROOT / row["log"]).is_file():
            raise ValueError(f"Missing checker log: {row['log']}")
        if row["test"] in rows:
            raise ValueError(f"Duplicate test identifier: {row['test']}")
        rows[row["test"]] = row
    return rows


def table_macro(name, header, rows):
    if any(len(row) != len(header) for row in rows):
        raise ValueError(f"Table column count mismatch: {name}")
    columns = "@{}l" + "r" * (len(header) - 1) + "@{}"
    lines = [rf"\newcommand{{\{name}}}{{%", rf"\begin{{tabular}}{{{columns}}}",
             r"\toprule", " & ".join(header) + r" \\", r"\midrule"]
    lines.extend(" & ".join(map(str, row)) + r" \\" for row in rows)
    lines.extend([r"\bottomrule", r"\end{tabular}%", "}"])
    return "\n".join(lines) + "\n"


def text_macro(name, body):
    return rf"\newcommand{{\{name}}}{{{body}}}" + "\n"


def counts(row):
    return tuple(row[field] for field in ("complete_bug_free", "buggy", "infeasible", "redundant", "total"))


def herd_tables():
    herd = read_result("final/herd/summary.json")
    if not herd["passed"] or len(herd["runs"]) != 20 or len(herd["predictions"]) != 32:
        raise ValueError("Incomplete final herd suite")
    if not all(prediction["passed"] for prediction in herd["predictions"]):
        raise ValueError("A herd prediction was not confirmed")
    for path, digest in herd["input_sha256"].items():
        verify_hash(path, digest)
    baseline = read_result("herd_summary.json")
    baseline_runs = {(r["test"], r["model"]): r for r in baseline["runs"]}
    runs = {(r["test"], r["model"]): r for r in herd["runs"]}
    expected_keys = {(test, model) for _, test in PET_ROWS + SB_ROWS for model in MODELS}
    if set(runs) != expected_keys:
        raise ValueError("Unexpected model/test pairs in final herd suite")
    for row in runs.values():
        if not (ROOT / row["raw_log"]).is_file():
            raise ValueError(f"Missing herd log: {row['raw_log']}")
    baseline_sc = {tuple(state) for state in runs[("final_peterson_plain", "sc")]["states"]}
    if len(baseline_sc) != 7:
        raise ValueError("The report's seven-state argument does not match the SC table")
    projections = []
    for label, test in PET_ROWS:
        figures = []
        for model in MODELS:
            states = {tuple(state) for state in runs[(test, model)]["states"]}
            if not baseline_sc <= states:
                raise ValueError(f"SC projection missing in {test}/{model}")
            if test == "final_peterson_turn_exchange" and states != baseline_sc:
                raise ValueError(f"Turn exchange projections differ under {model}")
            figures.append(f"{len(states)} ({len(states - baseline_sc):+d})" if states != baseline_sc else f"{len(states)} (=)")
        projections.append((label, *figures))
    baseline_table = [(label, *(baseline_runs.get((test, model), {}).get("positive", "--")
                                for model in MODELS)) for label, test in BASELINE_ROWS]
    controls = [(label, *(runs[(test, model)]["positive"] for model in MODELS)) for label, test in SB_ROWS]
    models = ("Variant", "SC", "TSO", "RA", "SRA")
    return (table_macro("BaselineHerdTable", models, baseline_table)
            + table_macro("ProjectionTable", models, projections)
            + table_macro("ControlTable", models, controls))


def lock_tables():
    rows = language_rows(read_result("final/locks/summary.json"))
    cover_names = ("peterson_repeat_acqrel_cover", "dekker_seqcst_retry_cover")
    if set(rows) != {test for _, test in LOCK_ROWS}.union(cover_names):
        raise ValueError("Incomplete lock or coverage suite")
    header = ("Harness", "Complete", "Buggy", "Infeasible", "Redundant", "Total")
    measured = [(label, *counts(rows[test])) for label, test in LOCK_ROWS]
    repeat, dekker = (rows[name]["cover_goal_witnesses"] for name in cover_names)
    if repeat < 1 or dekker < 1:
        raise ValueError("Missing a lock progress witness")
    findings = (
        "The relaxed turn exchange permits dual admission even though the exchanges share a "
        "modification order. The acquire-release version eliminates the assertion failures. "
        "In the repeated harness each worker makes two attempts with at most two guard evaluations "
        "per attempt. A successful attempt increments the payload and clears its flag on exit. "
        "An exhausted attempt withdraws. Plain turn stores produce race reports, while the "
        "exchange variant completes without a buggy candidate. "
        "Dekker permits up to three opposing-flag checks and three additional turn-wait loads "
        "per worker in its single attempt. Release/acquire alone produces a race. The SC "
        "case and the release/acquire case with SC fences after each flag raise have zero bugs "
        "within these bounds." + "\n\n"
        "Dedicated post-join coverage builds invert an assertion to record an event of interest. "
        f"The repeated Peterson build finds {repeat} feasible traces where both workers finish both "
        f"acquisitions. The SC Dekker build finds {dekker} where both workers enter and one enters "
        "after withdrawing and retrying. These are coverage witnesses and are counted separately "
        "from the safety results above."
    )
    return table_macro("LockTable", header, measured) + text_macro("LockFindings", findings)


def protocol_tables():
    rows = language_rows(read_result("final/protocols/summary.json"))
    if set(rows) != {test for _, test in PROTOCOL_ROWS}:
        raise ValueError("Incomplete protocol suite")
    header = ("Harness", "Complete", "Buggy", "Infeasible", "Redundant", "Total")
    measured = [(label, *counts(rows[test])) for label, test in PROTOCOL_ROWS]
    rcu = rows["final_rcu_acquire"]["coverage"]
    spsc = rows["final_spsc_acquire"]["coverage"]
    weak_rcu = rows["final_rcu_relaxed_grace"]
    weak_spsc = rows["final_spsc_relaxed_reuse"]
    findings = (
        f"The acquire RCU case has {rcu['read_old_and_reclaim']} complete traces that read the old version and reclaim, "
        f"and {rcu['read_new_and_reclaim']} that read the new version and reclaim. "
        f"The relaxed grace-period check has {weak_rcu['buggy']} buggy executions with payload race reports. "
        f"The acquire SPSC case has {spsc['produced_2_consumed_2']} complete traces that produce and consume both items. "
        f"The relaxed reuse check has {weak_spsc['buggy']} buggy executions with instrumented races. "
        "The clean traces confirm that the successful safety checks exercise the reclamation and reuse paths."
    )
    return table_macro("ProtocolTable", header, measured) + text_macro("ProtocolFindings", findings)


def build_pdf():
    report = ROOT / "report"
    log_path = ROOT / "results/final/report_build.log"
    with TemporaryDirectory(prefix="cs554-final-") as temp:
        command = ["pdflatex", "-interaction=nonstopmode", "-halt-on-error",
                   f"-output-directory={temp}", "final.tex"]
        for _ in range(2):
            run = subprocess.run(command, cwd=report, text=True, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT)
            log_path.write_text(run.stdout)
            if run.returncode:
                raise ValueError(f"Final report did not compile. See {log_path}")
        log = (Path(temp) / "final.log").read_text()
        if re.search(r"Overfull|undefined references|Citation .* undefined|Reference .* undefined", log):
            raise ValueError(f"Final report has layout or reference errors. See {log_path}")
        pdf = Path(temp) / "final.pdf"
        if not pdf.is_file():
            raise ValueError("LaTeX did not produce the final PDF")
        shutil.copyfile(pdf, report / "final.pdf")
    print("Built report/final.pdf.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saved-results", action="store_true", help="build from validated saved results")
    args = parser.parse_args()
    if not args.saved_results:
        suites = (("run_experiments.py", "--graphs"), ("run_final_herd.py",),
                  ("run_final_locks.py",), ("run_final_protocols.py",))
        for script, *options in suites:
            subprocess.run([sys.executable, str(ROOT / "scripts" / script), *options],
                           cwd=ROOT, check=True)
    tables_and_validate()
    content = "% Generated from validated experiment summaries by scripts/run_final.py.\n"
    content += herd_tables() + lock_tables() + protocol_tables()
    (ROOT / "report/final_results.tex").write_text(content)
    build_pdf()


if __name__ == "__main__":
    main()
