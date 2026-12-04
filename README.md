# Promotion and Pricing Engine (P3)

A high-performance promotion engine with best-price stacking, versioned rule sets, and atomic publish.

## Quick Start

```bash
docker compose up
```

Access the API at http://localhost:8080

- Replica 1: http://localhost:8001
- Replica 2: http://localhost:8002

## Architecture

- **Engine**: Pure pricing logic (no I/O), branch-and-bound search
- **Store**: PostgreSQL access layer
- **API**: FastAPI with 2 replicas behind nginx

## Implementation Status

✅ Core engine with B&B search
✅ Money handling in minor units
✅ Rule compilation and indexing
✅ Docker compose with 2 replicas
✅ Database schema with migrations
⏳ API endpoints (in progress)
⏳ Harness scripts (in progress)
⏳ Tests (in progress)

## Next Steps

- Complete API endpoints (/quotes, /orders, /rule-sets)
- Implement versioning and atomic publish
- Build harness with golden carts
- Add comprehensive tests
- Performance tuning (p95 < 50ms target)
