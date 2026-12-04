"""Branch-and-bound over patterns: pick a unit-disjoint set of patterns maximising saving.

This is weighted set packing (NP-hard), so greedy is wrong on adversarial carts
(e.g. "buy 2 shirts get a cap free" grabs the shirts that "40% off shirts" values
more). The search is exact within a node budget.

Reductions applied before searching (uncapped solves only, see below):
* Dominance. Let best_free[line] be the best single-unit saving on that line from a
  rule with no exclusivity group. Swapping a pattern for those singles is always
  feasible (it frees units and touches no group), so a pattern saving strictly less
  than the singles it could be swapped for is never optimal and is dropped. Ties are
  kept so the tie-break stays exact.
* Decomposition. Lines that share no multi-line pattern and no exclusivity group
  cannot affect each other; each connected component is solved on its own. A 30-line
  cart is usually many tiny components instead of one large search.

Branch-and-bound core (_BranchAndBound):
* Branching. Take the first cart line (in a fixed order) that still has undecided
  units. Either cover one of its units with a pattern that contains it, or leave all
  its remaining units out of non-stackable promotions.
* Symmetry breaking. Consecutive choices on one line must use non-decreasing pattern
  indexes, so the multiset {p3, p7} is explored once, not as p3,p7 and p7,p3.
* Bound (admissible). Each unit is worth at most u[line] = max over patterns that
  contain it of delta/size. saving_so_far + sum(remaining units * u) can never be
  beaten, so a branch whose bound is below the incumbent is cut.
* Transposition table. Two paths that reach the same remaining-units vector with the
  same rules in use have identical futures; the one with less saving so far is cut.
  (Not under a cap: there, less saving means more headroom, so only exact repeats
  are cut. A fuzz test against the brute-force oracle caught that case.)
* Cap. Order-level thresholds ("$5 off over $50") make the objective non-monotone:
  more item discount can drop the subtotal under the threshold. The caller asks for
  "best saving that is <= cap"; see pricer.py. A cap couples every line, so capped
  solves skip the reductions above and search all patterns at once.
* Budget. A deterministic node budget (not a wall-clock timeout: that would make
  prices depend on machine load) bounds latency. If it is hit, the best packing
  found so far is returned and the trace says exhaustive=false. The first dive
  follows the best delta-per-unit patterns, so the incumbent is greedy-or-better.

Ties are deterministic. Savings are integers, so a branch whose bound is below
best + 1 can only tie and is cut; among equal-saving packings the first found wins.
The search order is canonical (greedy incumbent, then patterns by saving per unit,
then priority desc, then rule id), so the winner is the same on every run and every
replica. An equal-saving packing that is reached anyway replaces the incumbent only
if its rule set ranks higher: sorted (-priority, id) tuples compared lexicographically.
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
    upper_bound: int  # proven ceiling on saving; == saving when exhaustive

    def uses_group(self, groups: frozenset[str]) -> bool:
        return any(p.rule.group in groups for p in self.patterns)


def _canonical(patterns: list[Pattern]) -> list[Pattern]:
    return sorted(patterns, key=lambda p: (-p.delta / p.size, p.rule.sort_key, p.counts, p.units))


class PackingSearch:
    """Entry point: one instance per quote, several solves (one per cap/blocked set)."""

    def __init__(self, qty: list[int], patterns: list[Pattern]):
        self.qty = qty
        self.patterns = _canonical(patterns)
        best_free = [0] * len(qty)
        for p in self.patterns:
            if p.size == 1 and p.rule.group is None:
                i = p.units[0][0]
                best_free[i] = max(best_free[i], p.delta)
        self.reduced = [p for p in self.patterns
                        if p.delta >= sum(best_free[i] for i, _ in p.units)]
        # Components and their results are computed once. A solve with blocked groups
        # only re-splits and re-solves the components that contain those groups.
        self._components = _components(self.reduced)
        self._solved: dict[tuple, Packing] = {}

    def solve(self, cap: Optional[int], blocked: frozenset[str], budget: int) -> Packing:
        allowed = lambda ps: [p for p in ps if p.rule.group not in blocked]  # noqa: E731
        if cap is not None:
            return _BranchAndBound(self.qty, allowed(self.patterns)).run(cap, budget)
        parts: list[Packing] = []
        nodes = 0
        comps = []
        for comp in self._components:
            if blocked and any(p.rule.group in blocked for p in comp):
                comps.extend(_components(allowed(comp)))
            else:
                comps.append(comp)
        for comp in comps:
            key = tuple(id(p) for p in comp)
            res = self._solved.get(key)
            if res is None:
                res = _solve_component(self.qty, comp, max(budget - nodes, 1))
                nodes += res.nodes
                if res.exhaustive:  # a budget-cut result depends on the budget left
                    self._solved[key] = res
            parts.append(res)
        return Packing(
            saving=sum(p.saving for p in parts),
            patterns=tuple(x for p in parts for x in p.patterns),
            tie_key=tuple(sorted(k for p in parts for k in p.tie_key)),
            exhaustive=all(p.exhaustive for p in parts),
            nodes=nodes,
            upper_bound=sum(p.upper_bound for p in parts),
        )


def _solve_component(qty: list[int], comp: list[Pattern], budget: int) -> Packing:
    """Closed form for the trivial components that make up most of a real cart, the
    branch-and-bound otherwise."""
    lines = {i for p in comp for i, _ in p.counts}
    if len(comp) == 1 or (len(lines) == 1 and all(p.size == 1 for p in comp)):
        # One pattern: apply it as often as the units allow. One line of single-unit
        # patterns: the best one (first in canonical order) on every unit is optimal and
        # respects any exclusivity group, since it uses a single rule.
        p = comp[0]
        times = min(qty[i] // c for i, c in p.counts)
        saving = times * p.delta
        return Packing(saving, (p,) * times, (p.rule.sort_key,) if times else (), True, 1, saving)
    return _BranchAndBound(qty, comp).run(None, budget)


def _components(patterns: list[Pattern]) -> list[list[Pattern]]:
    """Group patterns whose lines are linked by a shared pattern or exclusivity group."""
    parent: dict = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb, key=repr)] = min(ra, rb, key=repr)

    for p in patterns:
        first = ("line", p.counts[0][0])
        for i, _ in p.counts[1:]:
            union(first, ("line", i))
        if p.rule.group is not None:
            union(first, ("group", p.rule.group))
    comps: dict = {}
    for p in patterns:  # canonical order is preserved inside each component
        comps.setdefault(find(("line", p.counts[0][0])), []).append(p)
    return [comps[k] for k in sorted(comps, key=lambda k: min(p.counts[0][0] for p in comps[k]))]


def _dual_bound(qty: list[int], counts: list[tuple], deltas: list[int],
                by_line: list[list[int]]) -> list[float]:
    """Per-unit values u >= 0 with sum(u over a pattern's units) >= its delta, for every
    pattern. By LP duality, sum(remaining units * u) bounds the saving any packing of
    the remaining units can reach (exclusivity groups only tighten the real problem).

    Splitting each delta evenly over its units is feasible but loose: a "buy 3 get 1"
    credits its three zero-discount buy units as if each were discounted. Instead:
    cover each pattern's shortfall on the line where raising u costs least (fewest
    units), then repeatedly lower each u to the minimum its patterns still need."""
    n = len(qty)
    u = [0.0] * n
    for cnt, d in zip(counts, deltas):  # canonical order: best delta per unit first
        short = d - sum(c * u[i] for i, c in cnt)
        if short > 0:
            i, c = min(cnt, key=lambda ic: (qty[ic[0]] / ic[1], ic[0]))
            u[i] += short / c
    for _ in range(3):
        for i in sorted(range(n), key=lambda i: (-qty[i] * u[i], i)):
            need = 0.0
            for j in by_line[i]:
                cnt = counts[j]
                c = next(cc for li, cc in cnt if li == i)
                need = max(need, (deltas[j] - sum(cc * u[li] for li, cc in cnt if li != i)) / c)
            u[i] = need
    return [x * (1 + 1e-9) + 1e-9 for x in u]  # absorb float rounding: keep it admissible


class _BranchAndBound:
    def __init__(self, qty: list[int], patterns: list[Pattern]):
        self.patterns = patterns  # already in canonical order
        # Work on this component's lines only, renumbered 0..n-1: smaller state per node.
        lines = sorted({i for p in patterns for i, _ in p.counts})
        local = {i: k for k, i in enumerate(lines)}
        self.qty = [qty[i] for i in lines]
        self.counts = [tuple((local[i], c) for i, c in p.counts) for p in patterns]
        n = len(lines)
        self.by_line: list[list[int]] = [[] for _ in range(n)]
        for idx, cnt in enumerate(self.counts):
            for i, _ in cnt:
                self.by_line[i].append(idx)
        self.u = _dual_bound(self.qty, self.counts, [p.delta for p in patterns], self.by_line)
        self.ub_cost = [sum(self.u[i] * c for i, c in cnt) for cnt in self.counts]
        rules = sorted({p.rule.id: p.rule for p in patterns}.values(), key=lambda r: r.sort_key)
        self.rule_bit = {r.id: 1 << b for b, r in enumerate(rules)}
        self.rule_by_bit = [(1 << b, r) for b, r in enumerate(rules)]
        # Decide the most valuable lines first: tight bounds early, more pruning.
        self.order = sorted((i for i in range(n) if self.by_line[i]), key=lambda i: (-self.u[i], i))

    def _key(self, mask: int) -> tuple:
        # rule_by_bit is in canonical order, so this is already sorted.
        return tuple(r.sort_key for bit, r in self.rule_by_bit if mask & bit)

    def run(self, cap: Optional[int], budget: int) -> Packing:
        pats, by_line, order, u, ub_cost = self.patterns, self.by_line, self.order, self.u, self.ub_cost
        rule_bit, counts = self.rule_bit, self.counts
        rem = list(self.qty)
        used: dict[str, int] = {}        # rule id -> times applied on current path
        owner: dict[str, str] = {}       # group -> rule id holding it on current path
        chosen: list[int] = []
        best_saving, best_key, best_chosen = 0, (), ()
        tt: dict[tuple, int] = {}
        nodes = 0
        out_of_budget = False
        mask = 0
        L = len(order)

        def rec(k: int, min_pat: int, saving: int, ub: float) -> None:
            nonlocal nodes, out_of_budget, best_saving, best_key, best_chosen, mask
            nodes += 1
            if nodes > budget:
                out_of_budget = True
                return
            while k < L and rem[order[k]] == 0:
                k += 1
                min_pat = 0
            if k == L:
                if saving >= best_saving:
                    key = self._key(mask)
                    if saving > best_saving or key < best_key:
                        best_saving, best_key, best_chosen = saving, key, tuple(chosen)
                return
            bound = saving + ub
            if cap is not None and cap < bound:
                bound = cap
            if bound < best_saving + 1 - EPS:  # integer savings: can only tie, never improve
                return
            if cap is None:
                state = (k, min_pat, tuple(rem), mask)
                seen = tt.get(state)
                if seen is not None and seen >= saving:  # same future, less saving: dominated
                    return
                tt[state] = saving
            else:
                # Under a cap, less saving so far leaves more headroom, so it is NOT
                # dominated (found by test_differential). Only exact repeats are cut.
                state = (k, min_pat, tuple(rem), mask, saving)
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
                rid = p.rule.id
                g = p.rule.group
                if g is not None and owner.get(g, rid) != rid:
                    continue
                cnt = counts[idx]
                if any(rem[li] < c for li, c in cnt):
                    continue
                for li, c in cnt:
                    rem[li] -= c
                n_used = used.get(rid, 0)
                used[rid] = n_used + 1
                old_mask = mask
                mask |= rule_bit[rid]
                if g is not None:
                    owner[g] = rid
                chosen.append(idx)
                rec(k, idx, saving + p.delta, ub - ub_cost[idx])
                chosen.pop()
                used[rid] = n_used
                mask = old_mask
                if g is not None and n_used == 0:
                    del owner[g]
                for li, c in cnt:
                    rem[li] += c
                if out_of_budget:
                    return
            # Leave every remaining unit of this line out of non-stackable promotions.
            r = rem[i]
            rem[i] = 0
            rec(k + 1, 0, saving, ub - u[i] * r)
            rem[i] = r

        # Seed the incumbent with greedy (largest delta first) so the answer is never
        # worse than greedy even when the budget cuts the search short.
        g_rem, g_owner, g_mask, g_saving, g_chosen = list(self.qty), {}, 0, 0, []
        for idx, p in sorted(enumerate(pats), key=lambda t: (-t[1].delta, t[0])):
            g = p.rule.group
            while (all(g_rem[li] >= c for li, c in counts[idx])
                   and (g is None or g_owner.get(g, p.rule.id) == p.rule.id)
                   and (cap is None or g_saving + p.delta <= cap)):
                for li, c in counts[idx]:
                    g_rem[li] -= c
                if g is not None:
                    g_owner[g] = p.rule.id
                g_mask |= rule_bit[p.rule.id]
                g_saving += p.delta
                g_chosen.append(idx)
        best_saving, best_key, best_chosen = g_saving, self._key(g_mask), tuple(g_chosen)

        root_bound = sum(u[i] * self.qty[i] for i in order)
        rec(0, 0, 0, root_bound)
        return Packing(
            saving=best_saving,
            patterns=tuple(pats[j] for j in best_chosen),
            tie_key=best_key,
            exhaustive=not out_of_budget,
            nodes=min(nodes, budget),
            upper_bound=best_saving if not out_of_budget else
            min(int(root_bound), cap if cap is not None else int(root_bound)),
        )
