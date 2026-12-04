"""Order and claim management"""
from typing import Optional, list as List
from datetime import datetime, timedelta
from .database import get_connection
import logging

logger = logging.getLogger(__name__)


def create_order(quote_id: int, customer_id: Optional[str], total_minor: int) -> int:
    """Create a new order"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO orders (quote_id, customer_id, status, total_minor)
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (quote_id, customer_id, 'pending', total_minor)
            )
            order_id = cur.fetchone()['id']
            conn.commit()
            
            logger.info(f"Created order {order_id} for quote {quote_id}")
            return order_id


def try_claim_offer(
    customer_id: str,
    claim_key: str,
    order_id: int,
    hold_ttl_seconds: int = 300
) -> bool:
    """
    Try to claim an offer for a customer.
    Returns True if claim succeeded, False if already claimed by another order.
    Uses atomic upsert with conflict handling.
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            blocked_until = datetime.utcnow() + timedelta(seconds=hold_ttl_seconds)
            
            cur.execute(
                """
                INSERT INTO offer_claims 
                (customer_id, claim_key, order_id, state, blocked_until)
                VALUES (%s, %s, %s, 'PENDING', %s)
                ON CONFLICT (customer_id, claim_key) DO UPDATE
                SET order_id = EXCLUDED.order_id,
                    state = 'PENDING',
                    claimed_at = NOW(),
                    blocked_until = EXCLUDED.blocked_until
                WHERE offer_claims.blocked_until <= NOW() 
                   OR offer_claims.state = 'RELEASED'
                RETURNING customer_id
                """,
                (customer_id, claim_key, order_id, blocked_until)
            )
            
            result = cur.fetchone()
            success = result is not None
            
            if success:
                # Log event
                cur.execute(
                    """
                    INSERT INTO offer_claim_events 
                    (customer_id, claim_key, order_id, event_type)
                    VALUES (%s, %s, %s, 'CLAIMED')
                    """,
                    (customer_id, claim_key, order_id)
                )
            
            conn.commit()
            return success


def confirm_order(order_id: int, days: int = 30) -> bool:
    """Confirm an order and lock claims for N days"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Update order status
            cur.execute(
                """
                UPDATE orders
                SET status = 'confirmed', confirmed_at = NOW()
                WHERE id = %s AND status = 'pending'
                RETURNING id
                """,
                (order_id,)
            )
            
            if not cur.fetchone():
                return False
            
            # Update claims to CONFIRMED
            blocked_until = datetime.utcnow() + timedelta(days=days)
            cur.execute(
                """
                UPDATE offer_claims
                SET state = 'CONFIRMED', blocked_until = %s
                WHERE order_id = %s AND state = 'PENDING'
                """,
                (blocked_until, order_id)
            )
            
            conn.commit()
            logger.info(f"Confirmed order {order_id}")
            return True


def cancel_order(order_id: int) -> bool:
    """Cancel an order and release its claims"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Update order status
            cur.execute(
                """
                UPDATE orders
                SET status = 'cancelled'
                WHERE id = %s AND status = 'pending'
                RETURNING id
                """,
                (order_id,)
            )
            
            if not cur.fetchone():
                return False
            
            # Release claims
            cur.execute(
                """
                UPDATE offer_claims
                SET state = 'RELEASED'
                WHERE order_id = %s
                """,
                (order_id,)
            )
            
            conn.commit()
            logger.info(f"Cancelled order {order_id}")
            return True


def get_active_claims(customer_id: str) -> set[str]:
    """Get active claim keys for a customer"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT claim_key
                FROM offer_claims
                WHERE customer_id = %s
                  AND state = 'CONFIRMED'
                  AND blocked_until > NOW()
                """,
                (customer_id,)
            )
            return {row['claim_key'] for row in cur.fetchall()}


def record_return(order_id: int, line_id: str, unit_index: int, refund_minor: int) -> bool:
    """Record a unit return - primary key prevents double refunds"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    INSERT INTO return_units 
                    (order_id, line_id, unit_index, refund_minor)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (order_id, line_id, unit_index, refund_minor)
                )
                conn.commit()
                logger.info(f"Recorded return for order {order_id}, line {line_id}, unit {unit_index}")
                return True
            except Exception as e:
                logger.error(f"Failed to record return: {e}")
                conn.rollback()
                return False
