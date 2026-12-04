#!/usr/bin/env python3
"""200 concurrent redemptions of a once-per-30-days offer by ONE customer, split across
both replicas. Exactly one order may get the offer; the rest are re-priced without it.

    python -m harness.concurrency
"""
import asyncio
import os
import sys
import uuid

import httpx

API = os.getenv("API_URL", "http://localhost:8080")
REPLICAS = [os.getenv("API1_URL", "http://localhost:8001"), os.getenv("API2_URL", "http://localhost:8002")]
N = 200


async def redeem(client: httpx.AsyncClient, customer: str, offer: str) -> bool:
    cart = [{"line_id": "L1", "sku": "A", "category": "x", "qty": 1, "price_minor": 10000}]
    q = (await client.post("/quotes", json={"lines": cart, "customer": {"customer_id": customer}})).json()
    o = (await client.post("/orders", json={"quote_id": q["quote_id"]})).json()
    (await client.post(f"/orders/{o['order_id']}/confirm")).raise_for_status()
    return offer in o["applied_rule_ids"]


async def main() -> int:
    offer = f"ONCE30-{uuid.uuid4().hex[:6]}"
    customer = f"race-{uuid.uuid4().hex[:6]}"
    async with httpx.AsyncClient(base_url=API, timeout=60) as admin:
        r = await admin.post("/rule-sets", json={"rules": [
            {"id": offer, "type": "percent_off", "percent_bp": 2000, "limits": {"once_per_days": 30}}]})
        await admin.post(f"/rule-sets/{r.json()['version']}/publish")

    clients = [httpx.AsyncClient(base_url=b, timeout=60, limits=httpx.Limits(max_connections=200))
               for b in REPLICAS]
    results = await asyncio.gather(*(redeem(clients[i % 2], customer, offer) for i in range(N)),
                                   return_exceptions=True)
    for c in clients:
        await c.aclose()

    errors = [r for r in results if isinstance(r, Exception)]
    won = sum(1 for r in results if r is True)
    print(f"{N} concurrent redemptions across 2 replicas: {won} got the offer, "
          f"{N - won - len(errors)} re-priced without it, {len(errors)} errors")
    ok = won == 1 and not errors
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
