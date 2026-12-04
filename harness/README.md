# Harness

Test scripts and data generators for the promotion engine.

## Contents

- `gen/` - Data generators (catalog, rules, carts)
- `golden/` - Hand-verified test carts
- `greedy.py` - Greedy baseline for comparison
- `load.py` - Load testing script (200 rps)
- `concurrency.py` - Concurrent claim testing
- `check_invariants.py` - Invariant checker
- `replay_check.py` - Quote replay verification

## Running Tests

```bash
# Run all harness scripts
python harness/greedy.py
python harness/check_invariants.py
python harness/load.py
```

Note: P3 has no external services to mock - pricing is pure computation.
