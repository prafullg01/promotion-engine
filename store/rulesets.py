"""Rule set storage and versioning operations"""
import json
import hashlib
from typing import Optional
from datetime import datetime
from psycopg.types.json import Jsonb
from .database import get_connection
import logging

logger = logging.getLogger(__name__)


def create_ruleset(rules: list[dict]) -> int:
    """Create a new draft ruleset, returns version number"""
    rules_json = json.dumps(rules, sort_keys=True)
    content_hash = hashlib.sha256(rules_json.encode()).hexdigest()
    
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Get next version number
            cur.execute("SELECT COALESCE(MAX(version), 0) + 1 AS next_version FROM rule_sets")
            version = cur.fetchone()['next_version']
            
            cur.execute(
                """
                INSERT INTO rule_sets (version, status, rules, content_hash)
                VALUES (%s, %s, %s, %s)
                """,
                (version, 'draft', Jsonb(rules), content_hash)
            )
            conn.commit()
            
            logger.info(f"Created ruleset v{version} with {len(rules)} rules")
            return version


def publish_ruleset(version: int) -> bool:
    """
    Publish a ruleset - makes it active atomically.
    Updates version status, flips active pointer, sends NOTIFY.
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Check ruleset exists and is draft
            cur.execute(
                "SELECT status, rules FROM rule_sets WHERE version = %s",
                (version,)
            )
            row = cur.fetchone()
            
            if not row:
                raise ValueError(f"Ruleset v{version} not found")
            
            if row['status'] == 'published':
                raise ValueError(f"Ruleset v{version} already published")
            
            # Validate rules (basic check)
            rules = row['rules']
            if not isinstance(rules, list):
                raise ValueError("Rules must be a list")
            
            # Update status and flip pointer in one transaction
            cur.execute(
                """
                UPDATE rule_sets 
                SET status = 'published', published_at = NOW()
                WHERE version = %s
                """,
                (version,)
            )
            
            cur.execute(
                """
                INSERT INTO active_ruleset (id, version)
                VALUES (1, %s)
                ON CONFLICT (id) DO UPDATE SET version = %s
                """,
                (version, version)
            )
            
            # Send notification
            cur.execute("NOTIFY ruleset_updated")
            
            conn.commit()
            
            logger.info(f"Published ruleset v{version}")
            return True


def get_active_version() -> int:
    """Get the currently active ruleset version"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version FROM active_ruleset WHERE id = 1")
            row = cur.fetchone()
            return row['version'] if row else 1


def get_ruleset(version: int) -> Optional[dict]:
    """Get a ruleset by version"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT version, status, rules, content_hash, 
                       created_at, published_at
                FROM rule_sets
                WHERE version = %s
                """,
                (version,)
            )
            row = cur.fetchone()
            
            if not row:
                return None
            
            return {
                "version": row['version'],
                "status": row['status'],
                "rules": row['rules'],
                "content_hash": row['content_hash'],
                "created_at": row['created_at'].isoformat() if row['created_at'] else None,
                "published_at": row['published_at'].isoformat() if row['published_at'] else None
            }


def get_active_ruleset() -> dict:
    """Get the currently active ruleset"""
    version = get_active_version()
    return get_ruleset(version)
