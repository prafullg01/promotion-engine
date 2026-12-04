"""Orders and once-per-N-days offer claims.

Where is a claim reserved? Not at quote time: quoting is read-only, so it scales and
an abandoned cart costs nothing. The claim is taken when the order is placed, in the
same transaction that inserts the order, as a conditional upsert on
(customer_id, rule_id). If the order is abandoned, the hold's expires_at passes and
the row is free again: no sweeper or cron job is needed for correctness.
"""
from __future__ import annotations

from typing import Optional

from .db import pool


class _ClaimLost(Exception):
    def __init__(self, rule_ids: list[str]):
        self.rule_ids = rule_ids


CLAIM_SQL = """
INSERT INTO offer_claims (customer_id, rule_id, order_id, state, claimed_at, expires_at)
VALUES (%(c)s, %(r)s, %(o)s, 'HELD', now(), %(exp)s)
ON CONFLICT (customer_id, rule_id) DO UPDATE
   SET order_id = EXCLUDED.order_id, state = 'HELD', claimed_at = now(), expires_at = EXCLUDED.expires_at
 WHERE offer_claims.state = 'RELEASED' OR offer_claims.expires_at <= now()
RETURNING order_id
"""


async def place(origin_quote_id: int, quote_id: int, customer_id: Optional[str], total_minor: int,
                limited_rule_ids: list[str], hold_seconds: int) -> tuple[str, object]:
    """Insert a PENDING order and hold its claims atomically.

    Returns ("created", order) | ("exists", order) | ("lost", [rule ids someone else holds]).
    """
    async with pool().connection() as conn:
        try:
            async with conn.transaction():
                cur = await conn.execute(
                    "INSERT INTO orders (origin_quote_id, quote_id, customer_id, status, total_minor, hold_expires_at)"
                    " VALUES (%s, %s, %s, 'PENDING', %s, now() + make_interval(secs => %s))"
                    " ON CONFLICT (origin_quote_id) DO NOTHING RETURNING *",
                    (origin_quote_id, quote_id, customer_id, total_minor, hold_seconds))
                order = await cur.fetchone()
                if order is None:
                    cur = await conn.execute("SELECT * FROM orders WHERE origin_quote_id = %s", (origin_quote_id,))
                    return "exists", await cur.fetchone()
                lost = []
                for rid in sorted(limited_rule_ids):  # fixed order: no deadlock between two orders
                    cur = await conn.execute(CLAIM_SQL, {"c": customer_id, "r": rid, "o": order["id"],
                                                         "exp": order["hold_expires_at"]})
                    if await cur.fetchone() is None:
                        lost.append(rid)
                    else:
                        await conn.execute(
                            "INSERT INTO claim_events (customer_id, rule_id, order_id, event) VALUES (%s, %s, %s, 'HELD')",
                            (customer_id, rid, order["id"]))
                if lost:
                    raise _ClaimLost(lost)  # rolls back the order and any claims taken
                return "created", order
        except _ClaimLost as exc:
            return "lost", exc.rule_ids


async def get(order_id: int) -> Optional[dict]:
    async with pool().connection() as conn:
        cur = await conn.execute("SELECT * FROM orders WHERE id = %s", (order_id,))
        return await cur.fetchone()


async def find_by_origin(origin_quote_id: int) -> Optional[dict]:
    async with pool().connection() as conn:
        cur = await conn.execute("SELECT * FROM orders WHERE origin_quote_id = %s", (origin_quote_id,))
        return await cur.fetchone()


async def returned_units(order_id: int, line_id: str) -> set[int]:
    async with pool().connection() as conn:
        cur = await conn.execute(
            "SELECT unit_index FROM returned_units WHERE order_id = %s AND line_id = %s", (order_id, line_id))
        return {r["unit_index"] for r in await cur.fetchall()}


async def claims_of(order_id: int) -> list[dict]:
    async with pool().connection() as conn:
        cur = await conn.execute(
            "SELECT customer_id, rule_id, state, claimed_at, expires_at FROM offer_claims"
            " WHERE order_id = %s ORDER BY rule_id", (order_id,))
        return await cur.fetchall()


async def _release(conn, order_id: int, event: str) -> None:
    cur = await conn.execute(
        "UPDATE offer_claims SET state = 'RELEASED' WHERE order_id = %s AND state = 'HELD'"
        " RETURNING customer_id, rule_id", (order_id,))
    for row in await cur.fetchall():
        await conn.execute(
            "INSERT INTO claim_events (customer_id, rule_id, order_id, event) VALUES (%s, %s, %s, %s)",
            (row["customer_id"], row["rule_id"], order_id, event))


async def confirm(order_id: int, window_days: dict[str, int]) -> tuple[str, Optional[dict]]:
    """PENDING -> CONFIRMED (payment taken). Claims become CONFIRMED for N days.
    Idempotent. Returns (outcome, order) with outcome in ok|not_found|conflict|expired."""
    async with pool().connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "SELECT *, hold_expires_at <= now() AS hold_over FROM orders WHERE id = %s FOR UPDATE",
                (order_id,))
            order = await cur.fetchone()
            if order is None:
                return "not_found", None
            if order["status"] == "CONFIRMED":
                return "ok", order
            if order["status"] != "PENDING":
                return "conflict", order
            if order["hold_over"]:
                await conn.execute("UPDATE orders SET status = 'EXPIRED' WHERE id = %s", (order_id,))
                await _release(conn, order_id, "EXPIRED")
                order["status"] = "EXPIRED"
                return "expired", order
            # The hold has not expired, so nobody else can have taken these rows.
            for rid, days in sorted(window_days.items()):
                await conn.execute(
                    "UPDATE offer_claims SET state = 'CONFIRMED', claimed_at = now(),"
                    " expires_at = now() + make_interval(days => %s)"
                    " WHERE customer_id = %s AND rule_id = %s AND order_id = %s AND state = 'HELD'",
                    (days, order["customer_id"], rid, order_id))
                await conn.execute(
                    "INSERT INTO claim_events (customer_id, rule_id, order_id, event) VALUES (%s, %s, %s, 'CONFIRMED')",
                    (order["customer_id"], rid, order_id))
            cur = await conn.execute(
                "UPDATE orders SET status = 'CONFIRMED', confirmed_at = now() WHERE id = %s RETURNING *",
                (order_id,))
            return "ok", await cur.fetchone()


async def cancel(order_id: int) -> tuple[str, Optional[dict]]:
    async with pool().connection() as conn:
        async with conn.transaction():
            cur = await conn.execute("SELECT * FROM orders WHERE id = %s FOR UPDATE", (order_id,))
            order = await cur.fetchone()
            if order is None:
                return "not_found", None
            if order["status"] in ("CANCELLED", "EXPIRED"):
                return "ok", order
            if order["status"] != "PENDING":
                return "conflict", order
            await _release(conn, order_id, "RELEASED")
            cur = await conn.execute("UPDATE orders SET status = 'CANCELLED' WHERE id = %s RETURNING *", (order_id,))
            return "ok", await cur.fetchone()


async def expire_stale() -> int:
    """Housekeeping only (correctness never depends on it): mark abandoned orders."""
    async with pool().connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "UPDATE orders SET status = 'EXPIRED' WHERE status = 'PENDING' AND hold_expires_at <= now()"
                " RETURNING id")
            ids = [r["id"] for r in await cur.fetchall()]
            for oid in ids:
                await _release(conn, oid, "EXPIRED")
            return len(ids)


async def record_return(order_id: int, line_id: str, refunds: dict[int, int]) -> list[dict]:
    """Insert returned units; already-returned units are ignored (no double refund)."""
    async with pool().connection() as conn:
        async with conn.transaction():
            new = []
            for unit_index, amount in sorted(refunds.items()):
                cur = await conn.execute(
                    "INSERT INTO returned_units (order_id, line_id, unit_index, refund_minor)"
                    " VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING unit_index, refund_minor",
                    (order_id, line_id, unit_index, amount))
                row = await cur.fetchone()
                if row:
                    new.append(row)
            return new
