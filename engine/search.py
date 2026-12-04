"""Branch-and-bound over patterns: pick a unit-disjoint set of patterns maximising saving.

This is weighted set packing (NP-hard), so greedy is wrong on adversarial carts
(e.g. "buy 2 shirts get a cap free" grabs the shirts that "40% off shirts" values
more). The search is exact within a node budget:

* Branching. Take the first cart line (in a fixed order) that still has undecided
  units. Either cover one of its units with a pattern that contains it, or leave all
  its remaining units out of non-stackable promotions. Every line is decided in turn,
  so each packing is reached through exactly one path...
* Symmetry breaking. ...except for the order in which patterns covering the same
  line are chosen. Consecutive choices on one line must use non-decreasing pattern
  indexes, so the multiset {p3, p7} is explored once, not twice.
* Bound (admissible). Each unit is worth at most u[line] = max over patterns that
  contain it of delta/size. saving_so_far + sum(remaining units * u) can never be
  beaten, so a branch whose bound is below the incumbent is cut.
* Transposition table. Two paths that reach the same remaining-units vector with the
  same rules in use have identical futures; the one with less saving so far is cut.
  (Not under a cap: there, less saving means more headroom, so only exact repeats
  are cut. A fuzz test against the brute-force oracle caught that case.)
* Cap. Order-level thresholds ("$5 off over $50") make the objective non-monotone:
  more item discount can drop the subtotal under the threshold. The caller asks for
  "best saving that is <= cap" for each threshold; see pricer.py.
* Budget. A deterministic node budget (not a wall-clock timeout: that would make
  prices depend on machine load) bounds latency. If it is hit, the best packing
  found so far is returned and the trace says exhaustive=false. The first dive
  follows the best delta-per-unit patterns, so the incumbent starts at least as
  good as a per-unit greedy.

Ties on saving are broken by the rule set used: sorted (-priority, rule id) tuples
compared lexicographically, i.e. higher priority first, then lower id, then fewer
rules. Pruning is strict (<) so tied alternatives are still compared exactly.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .patterns import Pattern

EPS = 1e-6


@dataclass(frozen=True)
class Packing:
    saving: int
    patterns: tuple[Pattern, ...]
    tie_key: tuple
    exhaustive: bool
    nodes: int


class PackingSearch:
    def __init__(self, qty: list[int], patterns: list[Pattern]):
        self.qty = qty
        self.patterns = sorted(
            patterns, key=lambda p: (-p.delta / p.size, p.rule.sort_key, p.counts, p.units)
        )
        n = len(qty)
        self.by_line: list[list[int]] = [[] for _ in range(n)]
        for idx, p in enumerate(self.patterns):
            for i, _ in p.counts:
                self.by_line[i].append(idx)
        self.u = [max((self.patterns[j].delta / self.patterns[j].size for j in self.by_line[i]),
                      default=0.0) for i in range(n)]
        self.ub_cost = [sum(self.u[i] * c for i, c in p.counts) for p in self.patterns]
        self.sort_keys = {p.rule.id: p.rule.sort_key for p in self.patterns}
        # Decide the most valuable lines first: tight bounds early, more pruning.
        self.order = sorted((i for i in range(n) if self.by_line[i]), key=lambda i: (-self.u[i], i))

    def solve(self, cap: Optional[int], blocked_groups: frozenset[str], budget: int) -> Packing:
        pats, by_line, order, u, ub_cost = self.patterns, self.by_line, self.order, self.u, self.ub_cost
        sort_keys = self.sort_keys
        rem = list(self.qty)
        used: dict[str, int] = {}        # rule id -> times applied on current path
        owner: dict[str, str] = {}       # group -> rule id holding it on current path
        chosen: list[int] = []
        best = {"saving": 0, "key": (), "chosen": ()}
        tt: dict[tuple, int] = {}
        nodes = 0
        out_of_budget = False
        L = len(order)

        def rec(k: int, min_pat: int, saving: int, ub: float) -> None:
            nonlocal nodes, out_of_budget
            nodes += 1
            if nodes > budget:
                out_of_budget = True
                return
            while k < L and rem[order[k]] == 0:
                k += 1
                min_pat = 0
            if k == L:
                key = tuple(sorted(sort_keys[r] for r, c in used.items() if c))
                if saving > best["saving"] or (saving == best["saving"] and key < best["key"]):
                    best.update(saving=saving, key=key, chosen=tuple(chosen))
                return
            bound = saving + ub
            if cap is not None:
                bound = min(bound, cap)
            if bound < best["saving"] - EPS:
                return
            state = (k, min_pat, tuple(rem), tuple(sorted(r for r, c in used.items() if c)))
            if cap is None:
                # Same future, less saving so far: dominated.
                seen = tt.get(state)
                if seen is not None and seen >= saving:
                    return
                tt[state] = saving
            else:
                # Under a cap, less saving so far leaves more headroom, so it is NOT
                # dominated (found by test_differential). Only exact repeats are cut.
                state = state + (saving,)
                if state in tt:
                    return
                tt[state] = saving

            i = order[k]
            for idx in by_line[i]:
                if idx < min_pat:
                    continue
                p = pats[idx]
                if cap is not None and saving + p.delta > cap:
                    continue
                g = p.rule.group
                if g is not None and (g in blocked_groups or owner.get(g, p.rule.id) != p.rule.id):
                    continue
                if any(rem[li] < c for li, c in p.counts):
                    continue
                for li, c in p.counts:
                    rem[li] -= c
                rid = p.rule.id
                used[rid] = used.get(rid, 0) + 1
                if g is not None:
                    owner[g] = rid
                chosen.append(idx)
                rec(k, idx, saving + p.delta, ub - ub_cost[idx])
                chosen.pop()
                used[rid] -= 1
                if g is not None and used[rid] == 0:
                    del owner[g]
                for li, c in p.counts:
                    rem[li] += c
                if out_of_budget:
                    return
            # Leave every remaining unit of this line out of non-stackable promotions.
            r = rem[i]
            rem[i] = 0
            rec(k + 1, 0, saving, ub - u[i] * r)
            rem[i] = r

        ub0 = sum(u[i] * self.qty[i] for i in order)
        rec(0, 0, 0, ub0)
        return Packing(
            saving=best["saving"],
            patterns=tuple(pats[j] for j in best["chosen"]),
            tie_key=best["key"],
            exhaustive=not out_of_budget,
            nodes=min(nodes, budget),
        )
