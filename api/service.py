"""Glue between HTTP, the store and the pure engine."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import deque
from datetime import datetime
from typing import Optional

from engine.compiler import CompiledRuleSet, compile_ruleset
from engine.patterns import Line
from engine.pricer import ENGINE_VERSION, PricingContext, PricingResult, price_cart
from engine.rules import parse_ruleset
from store import orders, quotes, rulesets

log = logging.getLogger(__name__)

HOLD_SECONDS = int(os.getenv("CLAIM_HOLD_SECONDS", "900"))
QUOTE_TTL_SECONDS = int(os.getenv("QUOTE_TTL_SECONDS", "900"))
MAX_REPRICE_ATTEMPTS = 3


class NotFound(Exception):
    pass


class Conflict(Exception):
    def __init__(self, code: str, detail: dict | None = None):
        super().__init__(code)
        self.code = code
        self.detail = detail or {}


# --------------------------------------------------------------------------- rule-set cache

class RuleSetCache:
    """version -> compiled rule set. Versions are immutable, so entries never go stale;
    the cache only bounds memory. Compiles once per version even under a burst."""

    def __init__(self, max_versions: int = 32):
        self._compiled: dict[int, CompiledRuleSet] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._max = max_versions

    async def get(self, version: int) -> CompiledRuleSet:
        hit = self._compiled.get(version)
        if hit is not None:
            return hit
        lock = self._locks.setdefault(version, asyncio.Lock())
        async with lock:
            hit = self._compiled.get(version)
            if hit is None:
                row = await rulesets.get(version)
                if row is None:
                    raise NotFound(f"rule set v{version} not found")
                hit = compile_ruleset(version, parse_ruleset(row["rules"]))
                if len(self._compiled) >= self._max:
                    self._compiled.pop(next(iter(self._compiled)))
                self._compiled[version] = hit
            return hit

    def versions(self) -> list[int]:
        return sorted(self._compiled)


CACHE = RuleSetCache()


class Stats:
    def __init__(self):
        self.pricing_ms: deque[float] = deque(maxlen=5000)
        self.quotes = 0
        self.non_exhaustive = 0
        self.reprices = 0

    def snapshot(self) -> dict:
        xs = sorted(self.pricing_ms)
        q = lambda p: round(xs[min(len(xs) - 1, int(p * len(xs)))], 3) if xs else None  # noqa: E731
        return {"quotes": self.quotes, "reprices_after_lost_claim": self.reprices,
                "non_exhaustive_searches": self.non_exhaustive,
                "pricing_ms": {"p50": q(0.50), "p95": q(0.95), "p99": q(0.99), "samples": len(xs)}}


STATS = Stats()


# --------------------------------------------------------------------------- pricing

def build_lines(raw: list[dict]) -> list[Line]:
    return [Line(line_id=l["line_id"], sku=l["sku"], category=l["category"], qty=l["qty"],
                 price_minor=l["price_minor"]) for l in raw]


def build_context(stored: dict) -> PricingContext:
    return PricingContext(
        as_of=datetime.fromisoformat(stored["as_of"]),
        customer_id=stored.get("customer_id"),
        channel=stored.get("channel", "app"),
        branch=stored.get("branch"),
        visit_number=stored.get("visit_number", 1),
        claimed_rule_ids=frozenset(stored.get("claimed_rule_ids", [])),
        excluded=dict(stored.get("excluded", {})),
    )


def _price(compiled: CompiledRuleSet, lines: list[Line], ctx: PricingContext) -> PricingResult:
    t0 = time.perf_counter()
    res = price_cart(compiled, lines, ctx)
    STATS.pricing_ms.append((time.perf_counter() - t0) * 1000)
    STATS.quotes += 1
    STATS.non_exhaustive += not res.trace["search"]["exhaustive"]
    return res


async def create_quote(cart: list[dict], customer: dict, excluded: Optional[dict] = None,
                       pinned_version: Optional[int] = None, supersedes: Optional[int] = None) -> dict:
    cid = customer.get("customer_id")
    row = await quotes.read_context(cid)
    version = pinned_version or row["version"]
    compiled = await CACHE.get(version)  # the whole quote uses this one immutable object
    stored_ctx = {
        "as_of": row["as_of"].isoformat(),
        "customer_id": cid,
        "channel": customer.get("channel", "app"),
        "branch": customer.get("branch"),
        "visit_number": row["visits"] + 1,
        "claimed_rule_ids": list(row["claimed"]),
        "excluded": excluded or {},
    }
    lines = build_lines(cart)
    res = _price(compiled, lines, build_context(stored_ctx))
    result = res.to_dict()
    request = {"cart": cart, "context": stored_ctx}
    qid, created = await quotes.insert(version, ENGINE_VERSION, cid, request, result, supersedes)
    return {"quote_id": qid, "created_at": created.isoformat(), "supersedes": supersedes, **result}


async def replay_quote(quote_id: int) -> dict:
    q = await quotes.get(quote_id)
    if q is None:
        raise NotFound("quote not found")
    compiled = await CACHE.get(q["ruleset_version"])
    res = price_cart(compiled, build_lines(q["request"]["cart"]), build_context(q["request"]["context"]))
    return {
        "quote_id": quote_id,
        "version": q["ruleset_version"],
        "engine_version": {"original": q["engine_version"], "replay": ENGINE_VERSION},
        "original": {"total_minor": q["total_minor"], "result_hash": q["result_hash"]},
        "replay": {"total_minor": res.total_minor, "result_hash": res.result_hash},
        "matches": res.result_hash == q["result_hash"] and res.total_minor == q["total_minor"],
        "trace": res.trace,
    }


# --------------------------------------------------------------------------- orders

def _limited_rules(compiled: CompiledRuleSet, applied: list[str]) -> dict[str, int]:
    return {rid: compiled.by_id[rid].once_per_days for rid in applied
            if compiled.by_id[rid].once_per_days is not None}


async def place_order(origin_quote_id: int) -> tuple[bool, dict]:
    """Redeem a quote. If another order (any replica) won a once-per-N-days claim in
    the meantime, re-price the same cart under the same version without that rule,
    record why in the trace, and place the order at the new price.
    Returns (created, body)."""
    origin = await quotes.get(origin_quote_id)
    if origin is None:
        raise NotFound("quote not found")
    existing = await _existing(origin_quote_id)
    if existing:
        return False, existing
    if origin["age_seconds"] > QUOTE_TTL_SECONDS:
        raise Conflict("quote_expired", {"age_seconds": int(origin["age_seconds"])})

    quote = {"quote_id": origin["id"], **origin["result"]}
    version = origin["ruleset_version"]
    compiled = await CACHE.get(version)
    excluded = dict(origin["request"]["context"].get("excluded", {}))
    for _ in range(MAX_REPRICE_ATTEMPTS):
        limited = _limited_rules(compiled, quote["applied_rule_ids"])
        outcome, payload = await orders.place(
            origin_quote_id, quote["quote_id"], origin["customer_id"], quote["total_minor"],
            list(limited), HOLD_SECONDS)
        if outcome == "created":
            return True, _order_body(payload, quote, repriced=quote["quote_id"] != origin_quote_id)
        if outcome == "exists":
            return False, await _existing(origin_quote_id)
        # Lost the race for at least one claim: price again without it.
        STATS.reprices += 1
        for rid in payload:
            excluded[rid] = "customer_limit:claimed_by_concurrent_order"
        quote = await create_quote(
            origin["request"]["cart"],
            {k: origin["request"]["context"].get(k) for k in ("customer_id", "channel", "branch")},
            excluded=excluded, pinned_version=version, supersedes=origin_quote_id)
    raise Conflict("claim_contention", {"attempts": MAX_REPRICE_ATTEMPTS})


async def _existing(origin_quote_id: int) -> Optional[dict]:
    order = await orders.find_by_origin(origin_quote_id)
    if order is None:
        return None
    q = await quotes.get(order["quote_id"])
    return _order_body(order, {"quote_id": q["id"], **q["result"]},
                       repriced=order["quote_id"] != origin_quote_id)


def _order_body(order: dict, quote: dict, repriced: bool) -> dict:
    return {
        "order_id": order["id"],
        "status": order["status"],
        "origin_quote_id": order["origin_quote_id"],
        "quote_id": order["quote_id"],
        "repriced": repriced,
        "total_minor": order["total_minor"],
        "hold_expires_at": order["hold_expires_at"].isoformat(),
        "applied_rule_ids": quote["applied_rule_ids"],
        "trace": quote["trace"],
    }


async def confirm_order(order_id: int) -> dict:
    order = await orders.get(order_id)
    if order is None:
        raise NotFound("order not found")
    q = await quotes.get(order["quote_id"])
    compiled = await CACHE.get(q["ruleset_version"])
    outcome, order = await orders.confirm(order_id, _limited_rules(compiled, q["result"]["applied_rule_ids"]))
    if outcome == "not_found":
        raise NotFound("order not found")
    if outcome != "ok":
        raise Conflict(f"order_{order['status'].lower()}", {"order_id": order_id, "status": order["status"]})
    return {"order_id": order_id, "status": order["status"], "total_minor": order["total_minor"],
            "claims": await orders.claims_of(order_id)}


async def cancel_order(order_id: int) -> dict:
    outcome, order = await orders.cancel(order_id)
    if outcome == "not_found":
        raise NotFound("order not found")
    if outcome != "ok":
        raise Conflict(f"order_{order['status'].lower()}", {"order_id": order_id})
    return {"order_id": order_id, "status": order["status"]}


async def return_units(order_id: int, line_id: str, qty: int) -> dict:
    """Refund `qty` more units of a line at their allocated net (order-level discounts
    included), so a partial return never refunds discount the customer kept."""
    order = await orders.get(order_id)
    if order is None:
        raise NotFound("order not found")
    if order["status"] != "CONFIRMED":
        raise Conflict("order_not_confirmed", {"status": order["status"]})
    q = await quotes.get(order["quote_id"])
    line = next((l for l in q["result"]["lines"] if l["line_id"] == line_id), None)
    if line is None:
        raise NotFound("line not found")
    done = await orders.returned_units(order_id, line_id)
    todo = [u for u in range(line["qty"]) if u not in done][:qty]
    if len(todo) < qty:
        raise Conflict("nothing_left_to_return", {"returnable": line["qty"] - len(done)})
    new = await orders.record_return(order_id, line_id, {u: line["unit_net_minor"][u] for u in todo})
    return {"order_id": order_id, "line_id": line_id, "units": [r["unit_index"] for r in new],
            "refund_minor": sum(r["refund_minor"] for r in new)}


# --------------------------------------------------------------------------- simulation

async def simulate(version: int, since: datetime, until: datetime, limit: int) -> dict:
    """What would these past quotes have cost under `version`? Each quote is re-priced
    with its own stored context (time, channel, claims), so only the rules change."""
    draft = await CACHE.get(version)
    rows = await quotes.in_window(since, until, limit)
    before = after = changed = 0
    usage: dict[str, int] = {}
    biggest: list[tuple[int, int, int, int]] = []
    for r in rows:
        res = price_cart(draft, build_lines(r["request"]["cart"]), build_context(r["request"]["context"]))
        before += r["total_minor"]
        after += res.total_minor
        changed += res.total_minor != r["total_minor"]
        for rid in res.applied_rule_ids:
            usage[rid] = usage.get(rid, 0) + 1
        biggest.append((abs(res.total_minor - r["total_minor"]), r["id"], r["total_minor"], res.total_minor))
    biggest.sort(key=lambda t: (-t[0], t[1]))
    return {
        "version": version, "since": since.isoformat(), "until": until.isoformat(),
        "quotes": len(rows), "quotes_changed": changed,
        "original_total_minor": before, "simulated_total_minor": after,
        "delta_minor": after - before,
        "rule_usage": dict(sorted(usage.items())),
        "largest_changes": [{"quote_id": q, "original_minor": o, "simulated_minor": s}
                            for _, q, o, s in biggest[:10]],
    }
