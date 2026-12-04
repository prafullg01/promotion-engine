"""Quote storage operations"""
import json
from typing import Optional
from psycopg.types.json import Jsonb
from .database import get_connection
import logging

logger = logging.getLogger(__name__)


def create_quote(
    ruleset_version: int,
    engine_version: str,
    input_data: dict,
    result_data: dict,
    result_hash: str,
    total_minor: int
) -> int:
    """Store a quote and return its ID"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO quotes 
                (ruleset_version, engine_version, input, result, result_hash, total_minor)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    ruleset_version,
                    engine_version,
                    Jsonb(input_data),
                    Jsonb(result_data),
                    result_hash,
                    total_minor
                )
            )
            quote_id = cur.fetchone()['id']
            conn.commit()
            
            logger.info(f"Created quote {quote_id} with ruleset v{ruleset_version}")
            return quote_id


def get_quote(quote_id: int) -> Optional[dict]:
    """Retrieve a quote by ID"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, ruleset_version, engine_version, input, result, 
                       result_hash, total_minor, created_at
                FROM quotes
                WHERE id = %s
                """,
                (quote_id,)
            )
            row = cur.fetchone()
            
            if not row:
                return None
            
            return {
                "id": row['id'],
                "ruleset_version": row['ruleset_version'],
                "engine_version": row['engine_version'],
                "input": row['input'],
                "result": row['result'],
                "result_hash": row['result_hash'],
                "total_minor": row['total_minor'],
                "created_at": row['created_at'].isoformat() if row['created_at'] else None
            }
