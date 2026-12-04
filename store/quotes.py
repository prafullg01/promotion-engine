"""Quote persistence and the per-quote context read."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from psycopg.types.json import Json

from .db import pool


async def read_context(customer_id: Optional[str]) -> dict:
    """One round trip: active version, DB clock, customer's live claims, visit number.

    The DB clock (not the replica's) is the quote's as_of, so two replicas with skewed
    clocks agree on validity windows and claim expiry."""
    async with pool().connection() as conn:
        cur = await conn.execute(
            """
            SELECT (SELECT version FROM active_rule_set WHERE id = 1) AS version,
                   now() AS as_of,
                   COALESCE((SELECT array_agg(rule_id ORDER BY rule_id) FROM offer_claims
                             WHERE customer_id = %(c)s AND state <> 'RELEASED' AND expires_at > now()),
                            '{}') AS claimed,
                   (SELECT count(*) FROM orders
                     WHERE customer_id = %(c)s AND status = 'CONFIRMED'
                       AND confirmed_at >= date_trunc('month', now())) AS visits
            """,
            {"c": customer_id},
        )
        return await cur.fetchone()


async def insert(version: int, engine_version: str, customer_id: Optional[str], request: dict,
                 result: dict, supersedes: Optional[int] = None) -> tuple[int, datetime]:
    async with pool().connection() as conn, conn.transaction():
        # Quotes are an audit trail, not money: commit without waiting for the WAL
        # flush. A database crash can lose the last few hundred ms of quotes (never
        # orders or claims, which commit synchronously); such a quote cannot be
        # redeemed or replayed and the client simply quotes again.
        await conn.execute("SET LOCAL synchronous_commit = off")
        cur = await conn.execute(
            "INSERT INTO quotes (ruleset_version, engine_version, customer_id, request, result,"
            " total_minor, discount_minor, result_hash, supersedes)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, created_at",
            (version, engine_version, customer_id, Json(request), Json(result),
             result["total_minor"], result["discount_minor"], result["result_hash"], supersedes))
        row = await cur.fetchone()
    return row["id"], row["created_at"]


async def get(quote_id: int) -> Optional[dict]:
    async with pool().connection() as conn:
        cur = await conn.execute(
            "SELECT id, ruleset_version, engine_version, customer_id, request, result, total_minor,"
            " discount_minor, result_hash, supersedes, created_at,"
            " extract(epoch FROM now() - created_at)::float AS age_seconds FROM quotes WHERE id = %s",
            (quote_id,))
        return await cur.fetchone()


async def in_window(since: datetime, until: datetime, limit: int) -> list[dict]:
    async with pool().connection() as conn:
        cur = await conn.execute(
            "SELECT id, ruleset_version, request, total_minor FROM quotes"
            " WHERE created_at >= %s AND created_at < %s ORDER BY id LIMIT %s",
            (since, until, limit))
        return await cur.fetchall()
