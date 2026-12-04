# Design Document: Promotion and Pricing Engine

## 1. Core Problem Statement

Build a promotion engine that finds the **lowest valid price** for every cart, deterministically, handling:
- Complex rule stacking with exclusivity groups
- Atomic versioning and publish across replicas  
- Once-per-30-days customer limits safe across concurrent requests
- Exact money arithmetic (no rounding errors)
- Target: p95 < 50ms @ 200 rps with 500 rules

## 2. The Four Hard-Core Problems

### 2.1 Combinatorial Search (Best-Price Stacking)
**Problem**: Greedy selection gives wrong answers when promotions interact.

**Example**: Cart has 2 shirts ($20 each) + 1 cap ($10).
- Rule X: Buy 2 shirts, get cap free (saves $10)
- Rule Y: 40% off shirts (saves $16 total)

Greedy picks X first → total $40. Optimal is Y → total $34.

**Solution**: Branch-and-bound search
- **Branch** on exclusivity group choices
- **Bound** using optimistic per-group savings (admissible heuristic)
- **Seed** incumbent with greedy solution
- **Budget** node count (10k nodes) for determinism
- **Tie-break**: lexicographically smallest rule list by (-priority, id)

**Cost**: O(2^G × R) worst-case where G = groups, R = rules per group. Pruning makes it practical.

### 2.2 Non-Blocking Pricing
**Problem**: Pricing must not wait for database I/O.

**Solution**: 
- Pure `price()` function - no database imports
- Compiled rulesets cached in memory per version
- Load active version on startup + LISTEN/NOTIFY for updates
- Rules indexed by SKU/category to narrow 500 → ~20 candidates

### 2.3 Once-Per-30-Days Claims Across Replicas
**Problem**: Two replicas pricing the same customer concurrently must enforce "once per 30 days" without double-redemption.

**Solution**: Two-phase claim with TTL
- **Quote phase** (read-only): checks eligibility, never reserves
- **Order phase** (write): atomic upsert on `offer_claims`

```sql
INSERT INTO offer_claims (customer_id, claim_key, order_id, state, blocked_until)
VALUES (...)
ON CONFLICT (customer_id, claim_key) DO UPDATE
SET order_id = EXCLUDED.order_id, state = 'PENDING', ...
WHERE offer_claims.blocked_until <= NOW() OR state = 'RELEASED'
RETURNING *;
```

Zero rows returned = someone else holds it. Release taken claims and re-price with that offer excluded.

**Abandoned orders**: PENDING claims expire by time comparison. No cron needed.

### 2.4 Exact Money Arithmetic
**Problem**: $10.00 spread over 3 lines must refund correctly on partial return.

**Solution**: Largest-remainder spread
- All amounts in integer minor units (cents)
- Spread: `q = D×w÷W`, `r = D×w%W`, give +1 to items with largest r (ties to last)
- Example: 1000 over [1000,1000,1000] → [333, 333, 334]
- Store net per unit → partial return = gross − unit's discount (e.g., 1000 − 334 = 666)

**Invariant**: Σ line discounts = total discount, always.

## 3. Component Diagram

```
┌─────────────────────────────────────────────────────────┐
│  nginx :8080 (load balancer)                            │
└──────┬──────────────────────────────────────────────────┘
       │
       ├──────────┬──────────────────────────────────┐
       ▼          ▼                                  ▼
   ┌───────┐  ┌───────┐                        ┌──────────┐
   │ api1  │  │ api2  │                        │ postgres │
   │ :8001 │  │ :8002 │                        │   :5432  │
   └───┬───┘  └───┬───┘                        └────┬─────┘
       │          │                                  │
       └──────────┴──────────────────────────────────┘

Each API replica:
  api/ ──> store/ ──> postgres
    │
    └──> engine/ (pure, no I/O)
           ├─ money.py
           ├─ compiler.py
           ├─ search.py (B&B)
           └─ pricer.py
```

## 4. Data Model

### rule_sets
- `version` PK, `status`, `rules` JSONB, `content_hash`, `published_at`
- Immutable once published (trigger enforces)

### active_ruleset
- Single-row table: `id=1`, `version`
- Publish flips this pointer atomically

### quotes
- `id`, `ruleset_version`, `engine_version`, `input` JSONB, `result` JSONB, `result_hash`, `total_minor`
- Stores full input → enables replay

### orders
- `id`, `quote_id` UNIQUE, `customer_id`, `status`, `total_minor`
- quote_id UNIQUE makes order creation idempotent

### offer_claims
- PK `(customer_id, claim_key)`
- `order_id`, `state` (PENDING/CONFIRMED/RELEASED), `blocked_until`
- Atomic upsert serializes races

### return_units
- PK `(order_id, line_id, unit_index)`
- Primary key prevents double refunds

## 5. Consistency Model

### Versioning
- **Immutable versions**: Once published, a ruleset never changes
- **Atomic publish**: One transaction updates status + flips pointer + NOTIFY
- **Single-version quotes**: Each quote reads active version once, records it
- **Eventual replica sync**: LISTEN + 250ms poll. Stale replica serves old version for ≤250ms, but quote is single-version and replayable

### Claims
- **Quoting**: Read-only, checks eligibility, never reserves
- **Ordering**: Atomic upsert with row-level locking
- **Idempotency**: `orders.quote_id UNIQUE`

## 6. Failure Modes and Handling

| Failure | Impact | Mitigation |
|---------|--------|-----------|
| Stale replica (publish lag) | Quote uses v(N-1) for ≤250ms | Acceptable - quote records version, replay works |
| Claim holder crashes | Claim stays PENDING | TTL expiry by time comparison, no cron |
| Search cap hit | Returns greedy result | Never worse than greedy, trace flags `exhaustive:false` |
| Bad publish | Invalid rules go active | Strict validation on publish, reject bad rule sets |
| Replica kill mid-request | In-flight quote lost | Idempotent - client retries |
| Concurrent double-redemption | Both replicas see eligible | Atomic upsert, one succeeds, other re-prices |

## 7. Deliberately Left Out

- **Multi-currency**: Assumes single currency, rounding rules differ per currency
- **Scheduled publish**: Publishes are immediate; scheduled publish needs effective_at column
- **Rule conflict detection**: Marketing must ensure rules don't conflict; linting tool needed
- **Customer context cache**: Each request queries customer visit count; cache would help
- **Partial order confirm**: Confirm is all-or-nothing; splitting an order needs design
- **Re-evaluation on return**: Returns use original prices; re-eval would need policy

**Residual risks**:
- Marketing can publish conflicting rules
- Large carts (>100 lines) may hit node budget
- Flash sales on one SKU concentrate load on one replica

## 8. Testing Strategy

### Golden Carts (40 carts)
- 8+ where greedy is wrong
- Tie-break cases (same total, different rule lists)
- Exact spread scenarios (333/333/334)
- Exclusivity groups
- Partial returns (refund = 666)

### Property Tests (Hypothesis)
- Σ line discounts = total discount
- discount ≤ gross
- no negative nets
- 1000 runs of same cart → identical hash

### Concurrency Tests
- 200 simultaneous orders for one customer, one offer → exactly 1 succeeds
- Replay 500 random idempotency keys → identical responses

### Load Tests
- 200 rps open-loop, 30-line carts, 500 rules
- Mid-run publish v2
- Target: p95 < 50ms

## 9. Performance Budget

**Hot path**: `price()` + one quote INSERT
- **Index narrowing**: 500 rules → ~20 candidates
- **Search budget**: 10k nodes cap, deterministic
- **Target**: p95 < 50ms @ 200 rps

**If p95 misses**:
- Profile shows time in search → tighten node budget or bound
- Profile shows time in DB → check indexes, connection pool
- Profile shows time in rule eval → precompute per-rule structures

## 10. What Would I Do Next (Another Week)

1. **Simulation endpoint**: POST /simulate reprices historical orders under draft ruleset
2. **Property-based tests**: Full hypothesis suite for spread, bounds, exclusivity
3. **Allocation explanation API**: GET /quotes/{id}/explain → "why this price?"
4. **Hot-SKU optimization**: Shard stock counters or queue-per-SKU (not needed for P3)
5. **Rule linting**: Detect conflicts before publish
6. **Observability**: Per-tenant latency dashboard, search node distribution

---

**Author**: Implementation for Aptos P3  
**Date**: December 2026  
**Version**: 1.0
