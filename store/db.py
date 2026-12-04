"""Async Postgres pool and start-up migration."""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

import orjson
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb, set_json_dumps, set_json_loads
from psycopg_pool import AsyncConnectionPool

# orjson is several times faster than the stdlib for the ~16 KB quote documents.
set_json_dumps(orjson.dumps)
set_json_loads(orjson.loads)

log = logging.getLogger(__name__)

_pool: AsyncConnectionPool | None = None
MIGRATION_LOCK = 72_001
HERE = Path(__file__).parent


def database_url() -> str:
    return os.getenv("DATABASE_URL", "postgresql://promo:promo@localhost:5434/promotions")


async def open_pool() -> AsyncConnectionPool:
    global _pool
    if _pool is None:
        _pool = AsyncConnectionPool(
            database_url(),
            min_size=int(os.getenv("DB_POOL_MIN", "2")),
            max_size=int(os.getenv("DB_POOL_MAX", "10")),
            kwargs={"row_factory": dict_row, "autocommit": True},
            open=False,
        )
        await _pool.open(wait=True, timeout=60)
    return _pool


def pool() -> AsyncConnectionPool:
    if _pool is None:
        raise RuntimeError("database pool not open")
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def content_hash(rules: list) -> str:
    return hashlib.sha256(json.dumps(rules, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def migrate() -> None:
    """Apply schema.sql and seed a demo rule set as v1 on an empty database."""
    async with pool().connection() as conn:
        await conn.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK,))
        try:
            await conn.execute((HERE / "schema.sql").read_text())
            async with conn.transaction():
                cur = await conn.execute("SELECT count(*) AS n FROM rule_sets")
                if (await cur.fetchone())["n"] == 0:
                    rules = json.loads((HERE / "seed_rules.json").read_text())
                    cur = await conn.execute("SELECT nextval('rule_set_version_seq') AS v")
                    v = (await cur.fetchone())["v"]
                    await conn.execute(
                        "INSERT INTO rule_sets (version, status, rules, content_hash, note, published_at)"
                        " VALUES (%s, 'published', %s, %s, 'seed', now())",
                        (v, Jsonb(rules), content_hash(rules)),
                    )
                    await conn.execute("INSERT INTO active_rule_set (id, version) VALUES (1, %s)", (v,))
                    log.info("seeded rule set v%s with %d rules", v, len(rules))
        finally:
            await conn.execute("SELECT pg_advisory_unlock(%s)", (MIGRATION_LOCK,))
