#!/usr/bin/env python3
"""Open-loop load test with a mid-run publish.

    python -m harness.load --rps 200 --duration 30

* 30-line carts against a 500-rule set. Requests leave on a fixed schedule (open
  loop: a slow response does not slow arrivals, so queueing shows up in p95). The
  schedule is split across several client processes; one Python process cannot
  generate 200 rps of 30-line JSON by itself.
* Halfway through, a second 500-rule set is published. Every rule id carries its
  set's tag ("LA...-", "LB...-"), so a quote that mixed versions would show both.
* Afterwards, 200 random quotes from both versions are replayed and must match.

Exit code 0 only if p95 < 50 ms, no errors, no mixed quotes and all replays match.
"""
from __future__ import annotations

import argparse
import asyncio
import multiprocessing as mp
import os
import random
import sys
import time
import uuid
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import gen  # noqa: E402

API = os.getenv("API_URL", "http://localhost:8080")
REPLICAS = [os.getenv("API1_URL", "http://localhost:8001"), os.getenv("API2_URL", "http://localhost:8002")]


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else float("nan")


def _client(k: int, procs: int, rps: int, n: int, start: float, n_lines: int, out) -> None:
    """One client process: sends requests k, k+procs, ... at start + i/rps."""
    rnd = random.Random(42)
    carts = [gen.cart(rnd, n_lines) for _ in range(400)]

    async def go():
        rows = []
        limits = httpx.Limits(max_connections=500, max_keepalive_connections=100)
        async with httpx.AsyncClient(base_url=API, timeout=60, limits=limits) as http:
            async def one(i):
                body = {"lines": carts[i % len(carts)], "customer": {"channel": "app" if i % 3 else "till"}}
                t0 = time.perf_counter()
                try:
                    r = await http.post("/quotes", json=body)
                    ms = (time.perf_counter() - t0) * 1000
                    if r.status_code != 201:
                        rows.append((ms, r.status_code, None))
                        return
                    q = r.json()
                    ids = [a["rule"] for a in q["trace"]["applied"]] + [x["rule"] for x in q["trace"]["rejected"]]
                    prefixes = sorted({i.split("-")[0] for i in ids})
                    rows.append((ms, 201, (q["quote_id"], q["version"], q["total_minor"], prefixes,
                                           q["trace"]["search"]["exhaustive"])))
                except Exception as exc:  # noqa: BLE001 - every failure counts as an error
                    rows.append(((time.perf_counter() - t0) * 1000, 0, repr(exc)))

            tasks = []
            for i in range(k, n, procs):
                delay = start + i / rps - time.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                tasks.append(asyncio.create_task(one(i)))
            await asyncio.gather(*tasks)
        return rows

    out.put(asyncio.run(go()))


def run(rps: int, duration: float, profile: str, n_lines: int, replays: int, procs: int) -> int:
    run_id = uuid.uuid4().hex[:6]
    tag_a, tag_b = f"LA{run_id}", f"LB{run_id}"
    with httpx.Client(base_url=API, timeout=60) as http:
        versions = {}
        for tag in (tag_a, tag_b):  # B is stored as a draft now; only its publish is mid-run
            r = http.post("/rule-sets", json={"rules": gen.ruleset(tag, profile=profile), "note": "load"})
            r.raise_for_status()
            versions[tag] = r.json()["version"]
        http.post(f"/rule-sets/{versions[tag_a]}/publish").raise_for_status()
        tag_of = {v: t for t, v in versions.items()}
        warm = gen.cart(random.Random(1), n_lines)
        for base in REPLICAS:  # every worker process compiles version A before the clock starts
            with httpx.Client(base_url=base, timeout=60) as c:
                for _ in range(30):
                    c.post("/quotes", json={"lines": warm}).raise_for_status()

        n = int(rps * duration)
        start = time.time() + 2.0
        out = mp.Queue()
        workers = [mp.Process(target=_client, args=(k, procs, rps, n, start, n_lines, out)) for k in range(procs)]
        for w in workers:
            w.start()
        print(f"load: {rps} rps for {duration}s from {procs} client processes, {n_lines}-line carts, "
              f"500 rules ({profile}); v{versions[tag_a]} -> v{versions[tag_b]} at t={duration / 2}s")
        time.sleep(max(0.0, start + duration / 2 - time.time()))
        t = time.perf_counter()
        http.post(f"/rule-sets/{versions[tag_b]}/publish").raise_for_status()
        publish_ms = (time.perf_counter() - t) * 1000
        rows = [r for _ in workers for r in out.get()]
        for w in workers:
            w.join()
        wall = time.time() - start

        ok = [r for r in rows if r[1] == 201]
        lat = [r[0] for r in ok]
        errors = [r for r in rows if r[1] != 201]
        per_version: dict[int, int] = {}
        mixed = 0
        non_exhaustive = 0
        for _, _, (qid, v, total, prefixes, exhaustive) in ok:
            per_version[v] = per_version.get(v, 0) + 1
            mixed += prefixes not in ([], [tag_of[v]])
            non_exhaustive += not exhaustive
        sample = random.Random(7).sample(ok, min(replays, len(ok)))
        mismatches = 0
        for _, _, (qid, v, total, _, _) in sample:
            rep = http.get(f"/quotes/{qid}/replay").json()
            mismatches += not (rep["matches"] and rep["replay"]["total_minor"] == total and rep["version"] == v)
        server = [httpx.get(f"{b}/metrics").json() for b in REPLICAS]

    p50, p95, p99 = pct(lat, .50), pct(lat, .95), pct(lat, .99)
    print(f"  sent {len(rows)} in {wall:.1f}s ({len(rows) / wall:.0f} rps achieved), errors {len(errors)}"
          + (f" e.g. {errors[0][1:]}" if errors else ""))
    print(f"  latency ms  p50 {p50:.1f}  p95 {p95:.1f}  p99 {p99:.1f}  max {max(lat):.1f}")
    for s in server:
        print(f"  {s['replica']} (one worker): engine ms p50 {s['pricing_ms']['p50']} p95 {s['pricing_ms']['p95']}")
    print(f"  publish took {publish_ms:.0f} ms; quotes per version {per_version}; mixed-version quotes {mixed}")
    print(f"  non-exhaustive searches {non_exhaustive}/{len(ok)}")
    print(f"  replayed {len(sample)} quotes: {len(sample) - mismatches} match, {mismatches} differ")
    passed = p95 < 50 and not errors and mixed == 0 and mismatches == 0 and len(per_version) == 2
    print("  RESULT:", "PASS" if passed else "FAIL")
    return 0 if passed else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rps", type=int, default=200)
    ap.add_argument("--duration", type=float, default=30)
    ap.add_argument("--profile", choices=["realistic", "adversarial"], default="realistic")
    ap.add_argument("--lines", type=int, default=30)
    ap.add_argument("--replays", type=int, default=200)
    ap.add_argument("--procs", type=int, default=4)
    a = ap.parse_args()
    return run(a.rps, a.duration, a.profile, a.lines, a.replays, a.procs)


if __name__ == "__main__":
    sys.exit(main())
