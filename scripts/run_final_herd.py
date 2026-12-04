#!/usr/bin/env python3
"""Compare complete guard-register projections with matched SC baselines."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
RESULTS = Path('results/final/herd')
LIBRARY = 'vendor/herdtools7/herd/libdir'
MODELS = ('sc', 'tso', 'ra', 'sra')
PETERSON_PLAIN = 'final_peterson_plain'
PETERSON_DUMMY = 'final_peterson_shared_dummy'
PETERSON_TURN = 'final_peterson_turn_exchange'
SB_SHARED = 'final_sb_shared_dummy'
SB_DISJOINT = 'final_sb_disjoint_dummy'
PETERSON_REGS = ('0:EAX', '0:EBX', '1:EAX', '1:EBX')
SB_REGS = ('0:EAX', '1:EAX')
TEST_REGS = {
    PETERSON_PLAIN: PETERSON_REGS,
    PETERSON_DUMMY: PETERSON_REGS,
    PETERSON_TURN: PETERSON_REGS,
    SB_SHARED: SB_REGS,
    SB_DISJOINT: SB_REGS,
}
WITNESS_GRAPHS = {
    (PETERSON_PLAIN, 'tso'),
    (PETERSON_DUMMY, 'ra'),
    (PETERSON_DUMMY, 'sra'),
    (SB_DISJOINT, 'ra'),
    (SB_DISJOINT, 'sra'),
}


def violates(test, state):
    if test in (SB_SHARED, SB_DISJOINT):
        return state == (0, 0)
    flag1, turn0, flag0, turn1 = state
    return (flag1 == 0 or turn0 == 0) and (flag0 == 0 or turn1 == 1)


def parse_projection(output, test):
    states = re.search(r'^States\s+(\d+)\n(.*?)^(?:Ok|No)\s*$', output, re.M | re.S)
    counts = re.search(r'^Positive:\s+(\d+)\s+Negative:\s+(\d+)\s*$', output, re.M)
    observation = re.search(
        rf'^Observation {re.escape(test)} (Never|Sometimes|Always) (\d+) (\d+)\s*$', output, re.M
    )
    if not states or not counts or not observation:
        raise ValueError('missing herd state block, witness counts, or observation')
    positive, negative = map(int, counts.groups())
    if (positive, negative) != tuple(map(int, observation.groups()[1:])):
        raise ValueError('herd witness counts disagree')
    registers = TEST_REGS[test]
    projection = set()
    for line in states[2].strip().splitlines():
        values = dict(assignment.strip().split('=') for assignment in line.split(';') if assignment.strip())
        if set(values) != set(registers):
            raise ValueError(f'unexpected observed registers in {line!r}')
        projection.add(tuple(int(values[register]) for register in registers))
    if len(projection) != int(states[1]):
        raise ValueError('herd state count disagrees with parsed projection')
    bad = {state for state in projection if violates(test, state)}
    if bool(bad) != bool(positive):
        raise ValueError('positive witness count disagrees with violating projections')
    return projection, bad, positive, negative, observation[1]


def run_test(herd, test, model):
    source = f'litmus/{test}.litmus'
    raw_log = RESULTS / 'raw' / f'{test}__{model}.log'
    args = ['-I', LIBRARY, '-I', 'models', '-model', f'models/{model}.cat']
    graph = None
    if (test, model) in WITNESS_GRAPHS:
        graph = RESULTS / 'graphs' / model / f'{test}.dot'
        (ROOT / graph.parent).mkdir(parents=True, exist_ok=True)
        (ROOT / graph).unlink(missing_ok=True)
        args.extend(['-show', 'prop', '-o', str(graph.parent)])
    args.append(source)
    result = subprocess.run([str(herd), *args], cwd=ROOT, text=True,
                            capture_output=True, timeout=120)
    (ROOT / raw_log).write_text(result.stdout + result.stderr)
    if result.returncode or result.stderr.strip():
        raise RuntimeError(f'herd7 failed for {model}/{test}. See {raw_log}')
    try:
        states, bad, positive, negative, observation = parse_projection(result.stdout, test)
    except ValueError as error:
        raise RuntimeError(f'{model}/{test}: {error}. See {raw_log}') from error
    if graph is not None and positive > 0 and not (ROOT / graph).is_file():
        raise RuntimeError(f'herd7 omitted witness graph {graph}')
    return dict(
        model=model, test=test, source=source, registers=TEST_REGS[test],
        states=sorted(states), state_count=len(states), bad_states=sorted(bad),
        positive=positive, negative=negative, observation=observation,
        raw_log=str(raw_log), witness_graph=str(graph) if graph and positive else None,
        command=['herd7', *args],
    )


def compare(row, baseline):
    if row['registers'] != baseline['registers']:
        raise ValueError('comparison requires identical register projections')
    states = set(row['states'])
    base = set(baseline['states'])
    return dict(
        test=row['test'], baseline=baseline['test'], baseline_model=baseline['model'],
        model=row['model'], equal=states == base, strict_superset=states > base,
        extra_states=sorted(states - base), missing_states=sorted(base - states),
    )


def main():
    requested = os.environ.get('HERD7')
    bundled = ROOT / 'vendor/herdtools7/bin/herd7'
    herd = shutil.which(requested) if requested else bundled if bundled.is_file() else shutil.which('herd7')
    if not herd:
        sys.exit('Set HERD7 to the path to herd7 7.58 or see docs/HERD.md to build it.')
    herd = Path(herd).resolve()
    version = subprocess.check_output([str(herd), '-version'], text=True, timeout=15).strip()
    (ROOT / RESULTS / 'raw').mkdir(parents=True, exist_ok=True)
    rows = [run_test(herd, test, model) for test in TEST_REGS for model in MODELS]
    by_run = {(row['test'], row['model']): row for row in rows}
    same_source = []
    against_original = []
    predictions = []
    accept_extra = {
        PETERSON_PLAIN: {'tso', 'ra', 'sra'},
        PETERSON_DUMMY: {'ra', 'sra'},
        PETERSON_TURN: set(),
        SB_SHARED: set(),
        SB_DISJOINT: {'ra', 'sra'},
    }
    for row in rows:
        test, model = row['test'], row['model']
        matched = compare(row, by_run[(test, 'sc')])
        same_source.append(matched)
        extra_expected = model in accept_extra[test]
        predictions.append(dict(
            id=f'{test}__{model}__vs_matched_sc',
            expected='strict_superset' if extra_expected else 'equal',
            passed=matched['strict_superset'] if extra_expected else matched['equal'],
        ))
        if TEST_REGS[test] == PETERSON_REGS:
            original = compare(row, by_run[(PETERSON_PLAIN, 'sc')])
            against_original.append(original)
            if test == PETERSON_TURN:
                predictions.append(dict(id=f'{test}__{model}__vs_plain_sc', expected='equal',
                                        passed=original['equal']))
        if test in (SB_SHARED, SB_DISJOINT):
            both_zero = test == SB_DISJOINT and model in {'ra', 'sra'}
            predictions.append(dict(id=f'{test}__{model}__both_zero', expected=both_zero,
                                    passed=bool(row['bad_states']) == both_zero))
        print(f"{test:30} {model:3} states={row['state_count']:2} "
              f"positive={row['positive']:2} extra_vs_sc={matched['extra_states']}")
    source_files = [ROOT / 'docs/HERD_PREDICTIONS.md', Path(__file__).resolve()]
    source_files += [ROOT / 'models' / f'{model}.cat' for model in MODELS]
    source_files += [ROOT / 'litmus' / f'{test}.litmus' for test in TEST_REGS]
    summary = dict(
        tool='herd7', version=version, runs=rows, comparisons=same_source,
        against_plain_sc=against_original, predictions=predictions,
        passed=all(p['passed'] for p in predictions),
        scope='Fixed finite two-thread fragments. Comparisons use only observed register projections.',
        count_note='Positive and negative are allowed execution witness counts. States are distinct observed register tuples.',
        input_sha256={str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in source_files},
    )
    destination = ROOT / RESULTS / 'summary.json'
    temporary = destination.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(summary, indent=2) + '\n')
    temporary.replace(destination)
    if not summary['passed']:
        sys.exit(f'One or more predictions differed from observations. See {destination}')
    print(f"Completed {len(rows)} model/test runs and {len(predictions)} prediction checks.")


if __name__ == '__main__':
    main()
