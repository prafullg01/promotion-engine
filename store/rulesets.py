"""Rule-set versions and the active pointer."""
from __future__ import annotations

from typing import Optional

from psycopg.types.json import Jsonb

from .db import content_hash, pool


async def create(rules: list[dict], note: Optional[str]) -> int:
    async with pool().connection() as conn:
        cur = await conn.execute(
            "INSERT INTO rule_sets (version, status, rules, content_hash, note)"
            " VALUES (nextval('rule_set_version_seq'), 'draft', %s, %s, %s) RETURNING version",
            (Jsonb(rules), content_hash(rules), note),
        )
        return (await cur.fetchone())["version"]


async def publish(version: int) -> Optional[dict]:
    """Make `version` active. One transaction: mark published and move the pointer.
    Every quote reads the pointer in its own first query, so from the moment this
    commits every replica prices new quotes with the new version, and a quote never
    sees half a publish. Re-publishing an older version is a rollback."""
    async with pool().connection() as conn:
        async with conn.transaction():
            cur = await conn.execute("SELECT version FROM rule_sets WHERE version = %s FOR UPDATE", (version,))
            if await cur.fetchone() is None:
                return None
            await conn.execute(
                "UPDATE rule_sets SET status = 'published', published_at = COALESCE(published_at, now())"
                " WHERE version = %s", (version,))
            cur = await conn.execute(
                "INSERT INTO active_rule_set (id, version) VALUES (1, %s)"
                " ON CONFLICT (id) DO UPDATE SET version = EXCLUDED.version, switched_at = now()"
                " RETURNING version, switched_at", (version,))
            return await cur.fetchone()


async def get(version: int) -> Optional[dict]:
    async with pool().connection() as conn:
        cur = await conn.execute(
            "SELECT version, status, rules, content_hash, note, created_at, published_at,"
            " version = (SELECT version FROM active_rule_set WHERE id = 1) AS active"
            " FROM rule_sets WHERE version = %s", (version,))
        return await cur.fetchone()


async def active_version() -> int:
    async with pool().connection() as conn:
        cur = await conn.execute("SELECT version FROM active_rule_set WHERE id = 1")
        return (await cur.fetchone())["version"]


async def list_all() -> list[dict]:
    async with pool().connection() as conn:
        cur = await conn.execute(
            "SELECT version, status, note, jsonb_array_length(rules) AS rule_count, created_at, published_at,"
            " version = (SELECT version FROM active_rule_set WHERE id = 1) AS active"
            " FROM rule_sets ORDER BY version DESC")
        return await cur.fetchall()
