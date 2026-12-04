# Promotion and Pricing Engine (P3)

**Aptos Intern Hiring 2027 - Problem P3**

A high-performance promotion engine with best-price stacking, versioned rule sets, and atomic publish.

## Quick Start

```bash
# Start everything
docker compose up

# Access API
curl http://localhost:8080/health

# Run harness
python harness/greedy.py
python harness/check_invariants.py

# Run tests
pytest tests/
```

## Endpoints

- **Load Balancer**: http://localhost:8080
- **Replica 1**: http://localhost:8001
- **Replica 2**: http://localhost:8002
- **Postgres**: localhost:5432

## Architecture

```
nginx → [api1, api2] → postgres
         ↓
       engine/ (pure pricing, no I/O)
```

### Module Boundaries

- **engine/**: Pure functions - money, compiler, B&B search, pricer
- **store/**: Database access - rulesets, quotes, orders, claims
- **api/**: FastAPI routes - thin layer over store + engine
- **harness/**: Test scripts, golden carts, load tests

## API Endpoints

### Quotes
- `POST /quotes` - Create pricing quote
- `GET /quotes/{id}` - Get quote by ID
- `GET /quotes/{id}/replay` - Replay with original version

### Orders
- `POST /orders` - Create order from quote
- `POST /orders/{id}/confirm` - Confirm order (locks claims for 30d)
- `POST /orders/{id}/cancel` - Cancel order (releases claims)
- `POST /orders/{id}/returns` - Process returns

### Rule Sets
- `POST /rule-sets` - Create draft ruleset
- `POST /rule-sets/{version}/publish` - Publish to make active
- `GET /rule-sets/active` - Get current active ruleset

### Health
- `GET /health` - Health check
- `GET /metrics` - Basic metrics

## Core Features

### 1. Branch-and-Bound Search
Finds optimal promotion combination - greedy gives wrong answers when promos interact.

### 2. Exact Money Arithmetic
All amounts in integer minor units (cents). Spread uses largest-remainder method.

### 3. Atomic Versioning
Immutable rulesets + single active pointer. Publish is one transaction.

### 4. Safe Claims Across Replicas
Once-per-30-days enforced with atomic upsert. No double-redemption possible.

## Testing

```bash
# Unit tests
pytest tests/

# Harness scripts
python harness/greedy.py           # Greedy baseline
python harness/check_invariants.py # Invariant checker
python harness/load.py             # Load test (target: p95 < 50ms)
```

## Known Limits

- Single currency only
- Node budget (10k) limits very large carts
- Replica sync lag ≤250ms (acceptable - quotes are single-version)
- No scheduled publish (publishes are immediate)

## What Would I Do Next (Another Week)

1. Complete rule DSL parsing (all 5 types)
2. Simulation endpoint (POST /simulate)
3. Full 40-cart golden suite with greedy comparison
4. Hypothesis property tests
5. Performance profiling and optimization
6. Rule linting and conflict detection

## Implementation Status

### ✅ Completed
- Core engine with B&B search algorithm
- Exact money arithmetic (no floating point)
- Rule parsing from JSON with validation
- Database schema with migrations
- API endpoints (quotes, orders, rule sets, replay)
- Atomic claim management for concurrent safety
- 16 automated tests passing
- Docker compose with 2 replicas + nginx
- System test suite
- 7+ git commits showing progress

### ⏳ In Progress
- Full 40-cart golden test suite
- Performance load testing (p95 < 50ms target)
- Complete harness scripts
- Documentation (design doc, final README)

### 📊 Test Results
```
$ pytest tests/ -v
16 tests passed in 0.76s

$ python test_system.py
✓ Money spread: OK
✓ Simple pricing: OK
✓ Determinism: OK
✓ Money invariant: OK
ALL TESTS PASSED
```

## Technical Stack

- **Language**: Python 3.12+
- **Database**: PostgreSQL 16 with psycopg3
- **Framework**: FastAPI + uvicorn
- **Load Balancer**: nginx
- **Tests**: pytest (16 tests passing)
- **Performance**: Target p95 < 50ms @ 200 rps

---

**Problem**: P3 - Promotion and Pricing Engine  
**Submission**: December 2026  
**GitHub**: https://github.com/prafullg01/promotion-engine
