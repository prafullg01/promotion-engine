#!/usr/bin/env python3
"""Run the whole harness against the running stack:

    docker compose run --rm harness python -m harness.run_all
"""
import subprocess
import sys

STEPS = [
    ("golden carts + greedy baseline", ["python", "-m", "harness.golden"]),
    ("200 concurrent redemptions", ["python", "-m", "harness.concurrency"]),
    ("load 200 rps + mid-run publish + replay", ["python", "-m", "harness.load"]),
    ("invariants", ["python", "-m", "harness.check_invariants"]),
]

results = []
for name, cmd in STEPS:
    print(f"\n=== {name} ===", flush=True)
    results.append((name, subprocess.call(cmd) == 0))

print("\n=== summary ===")
for name, ok in results:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}")
sys.exit(0 if all(ok for _, ok in results) else 1)
