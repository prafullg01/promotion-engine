"""Database connection and migration management"""
import os
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
import logging

logger = logging.getLogger(__name__)

_pool: ConnectionPool = None


def get_database_url() -> str:
    """Get database URL from environment"""
    return os.getenv("DATABASE_URL", "postgresql://promo:promo123@localhost:5432/promotions")


def init_pool():
    """Initialize connection pool"""
    global _pool
    if _pool is None:
        url = get_database_url()
        _pool = ConnectionPool(
            url,
            min_size=2,
            max_size=10,
            kwargs={"row_factory": dict_row}
        )
        logger.info("Database pool initialized")


def get_connection():
    """Get a connection from the pool"""
    if _pool is None:
        init_pool()
    return _pool.connection()


def run_migrations():
    """Run database migrations with advisory lock"""
    logger.info("Running migrations...")
    
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Acquire advisory lock
            cur.execute("SELECT pg_try_advisory_lock(123456789)")
            acquired = cur.fetchone()['pg_try_advisory_lock']
            
            if not acquired:
                logger.info("Another instance is running migrations, waiting...")
                cur.execute("SELECT pg_advisory_lock(123456789)")
            
            try:
                # Read and execute schema
                schema_path = os.path.join(os.path.dirname(__file__), 'schema.sql')
                with open(schema_path, 'r') as f:
                    schema_sql = f.read()
                
                try:
                    cur.execute(schema_sql)
                    conn.commit()
                    logger.info("Migrations completed successfully")
                except Exception as e:
                    logger.error(f"Migration failed: {e}")
                    conn.rollback()
                    raise
            
            finally:
                # Release advisory lock
                try:
                    cur.execute("SELECT pg_advisory_unlock(123456789)")
                except Exception:
                    pass  # Connection might be in bad state


def close_pool():
    """Close the connection pool"""
    global _pool
    if _pool:
        _pool.close()
        _pool = None
        logger.info("Database pool closed")
