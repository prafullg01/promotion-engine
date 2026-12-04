"""HTTP surface. Handlers are thin: parse, call service, map errors."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import orjson
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from api import service
from api.schemas import OrderIn, QuoteIn, ReturnIn, RuleSetIn, SimulateIn
from engine.pricer import ENGINE_VERSION
from engine.rules import RuleError, parse_ruleset
from store import db, orders, quotes, rulesets

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("api")
REPLICA = os.getenv("REPLICA_ID", "local")


async def _sweeper() -> None:
    while True:
        await asyncio.sleep(30)
        try:
            n = await orders.expire_stale()
            if n:
                log.info("expired %d abandoned orders", n)
        except Exception:  # housekeeping must never take the replica down
            log.exception("sweeper failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.open_pool()
    await db.migrate()
    await service.CACHE.get(await rulesets.active_version())  # warm the active version
    task = asyncio.create_task(_sweeper())
    log.info("replica %s ready", REPLICA)
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    await db.close_pool()


app = FastAPI(title="Promotion & Pricing Engine", version=ENGINE_VERSION, lifespan=lifespan)


@app.middleware("http")
async def stamp(request: Request, call_next):
    t0 = time.perf_counter()
    response: Response = await call_next(request)
    response.headers["X-Replica"] = REPLICA
    response.headers["X-Elapsed-Ms"] = f"{(time.perf_counter() - t0) * 1000:.2f}"
    return response


@app.exception_handler(service.NotFound)
async def _not_found(_, exc):
    return JSONResponse({"error": "not_found", "detail": str(exc)}, status_code=404)


@app.exception_handler(service.Conflict)
async def _conflict(_, exc):
    return JSONResponse({"error": exc.code, **exc.detail}, status_code=409)


@app.exception_handler(RuleError)
async def _rule_error(_, exc):
    return JSONResponse({"error": "invalid_rules", "detail": str(exc).split("; ")}, status_code=422)


@app.exception_handler(ValueError)
async def _value_error(_, exc):
    return JSONResponse({"error": "invalid_request", "detail": str(exc)}, status_code=422)


# --------------------------------------------------------------------------- ops

@app.get("/health")
async def health():
    async with db.pool().connection() as conn:
        await conn.execute("SELECT 1")
    return {"status": "ok", "replica": REPLICA, "engine_version": ENGINE_VERSION}


@app.get("/metrics")
async def metrics():
    return {"replica": REPLICA, "cached_versions": service.CACHE.versions(), **service.STATS.snapshot()}


# --------------------------------------------------------------------------- quotes

# Hot endpoints serialise with orjson directly: skipping FastAPI's recursive
# jsonable_encoder on a ~13 KB trace saves real CPU per request.
def fast_json(body, status_code: int = 200) -> Response:
    return Response(orjson.dumps(body), status_code=status_code, media_type="application/json")


@app.post("/quotes", status_code=201)
async def create_quote(body: QuoteIn):
    q = await service.create_quote([l.model_dump() for l in body.lines], body.customer.model_dump())
    return fast_json(q, 201)


@app.get("/quotes/{quote_id}")
async def get_quote(quote_id: int):
    q = await quotes.get(quote_id)
    if q is None:
        raise service.NotFound("quote not found")
    return {"quote_id": q["id"], "version": q["ruleset_version"], "engine_version": q["engine_version"],
            "created_at": q["created_at"].isoformat(), "supersedes": q["supersedes"],
            "request": q["request"], **q["result"]}


@app.get("/quotes/{quote_id}/replay")
async def replay_quote(quote_id: int):
    return fast_json(await service.replay_quote(quote_id))


# --------------------------------------------------------------------------- orders

@app.post("/orders")
async def create_order(body: OrderIn):
    created, order = await service.place_order(body.quote_id)
    return fast_json(order, 201 if created else 200)


@app.get("/orders/{order_id}")
async def get_order(order_id: int):
    order = await orders.get(order_id)
    if order is None:
        raise service.NotFound("order not found")
    return {**order, "claims": await orders.claims_of(order_id)}


@app.post("/orders/{order_id}/confirm")
async def confirm_order(order_id: int):
    return await service.confirm_order(order_id)


@app.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: int):
    return await service.cancel_order(order_id)


@app.post("/orders/{order_id}/returns")
async def return_units(order_id: int, body: ReturnIn):
    return await service.return_units(order_id, body.line_id, body.qty)


# --------------------------------------------------------------------------- rule sets

@app.post("/rule-sets", status_code=201)
async def create_rule_set(body: RuleSetIn):
    rules = parse_ruleset(body.rules)  # reject invalid JSON rules before they are stored
    version = await rulesets.create(body.rules, body.note)
    return {"version": version, "status": "draft", "rule_count": len(rules)}


@app.get("/rule-sets")
async def list_rule_sets():
    return await rulesets.list_all()


@app.get("/rule-sets/active")
async def active_rule_set():
    return await rulesets.get(await rulesets.active_version())


@app.get("/rule-sets/{version}")
async def get_rule_set(version: int):
    row = await rulesets.get(version)
    if row is None:
        raise service.NotFound(f"rule set v{version} not found")
    return row


@app.post("/rule-sets/{version}/publish")
async def publish_rule_set(version: int):
    await service.CACHE.get(version)  # compile (and validate) before it can go live
    row = await rulesets.publish(version)
    if row is None:
        raise service.NotFound(f"rule set v{version} not found")
    return {"status": "published", "active_version": row["version"], "switched_at": row["switched_at"]}


@app.post("/rule-sets/{version}/simulate")
async def simulate(version: int, body: SimulateIn):
    until = body.until or datetime.now(timezone.utc)
    since = body.since or until - timedelta(days=7)
    return await service.simulate(version, since, until, body.limit)
