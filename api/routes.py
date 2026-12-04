"""API route handlers"""
from fastapi import APIRouter, HTTPException
from typing import Optional
import logging

from .models import *
from engine.models import CartLine, CustomerContext, Rule
from engine.compiler import compile_ruleset
from engine.pricer import price_cart, ENGINE_VERSION
from engine.parser import parse_rules, validate_ruleset
from store import rulesets, quotes, orders

logger = logging.getLogger(__name__)

router = APIRouter()

# In-memory cache of compiled rulesets
_compiled_cache = {}


def get_compiled_ruleset(version: int):
    """Get compiled ruleset from cache or compile it"""
    if version not in _compiled_cache:
        ruleset_data = rulesets.get_ruleset(version)
        if not ruleset_data:
            raise HTTPException(status_code=404, detail=f"Ruleset v{version} not found")
        
        # Parse rules from JSON
        rules_json = ruleset_data['rules']
        rules = parse_rules(rules_json)
        
        compiled = compile_ruleset(version, rules)
        _compiled_cache[version] = compiled
    
    return _compiled_cache[version]


@router.post("/quotes", response_model=QuoteResponse)
async def create_quote(request: QuoteRequest):
    """Create a pricing quote"""
    try:
        # Get active ruleset
        active_version = rulesets.get_active_version()
        compiled = get_compiled_ruleset(active_version)
        
        # Convert request to engine models
        cart_lines = [
            CartLine(
                line_id=line.line_id,
                sku=line.sku,
                category=line.category,
                quantity=line.quantity,
                price_minor=line.price_minor
            )
            for line in request.cart_lines
        ]
        
        customer = CustomerContext(
            customer_id=request.customer.customer_id,
            channel=request.customer.channel,
            branch=request.customer.branch,
            visit_count_this_month=request.customer.visit_count_this_month
        )
        
        # Get active claims if customer provided
        claimed_offers = set()
        if customer.customer_id:
            claimed_offers = orders.get_active_claims(customer.customer_id)
        
        # Price the cart
        result = price_cart(compiled, cart_lines, customer, claimed_offers=claimed_offers)
        
        # Store quote
        input_data = {
            "cart_lines": [line.dict() for line in request.cart_lines],
            "customer": request.customer.dict()
        }
        
        result_data = {
            "total_minor": result.total_minor,
            "gross_minor": result.gross_minor,
            "discount_minor": result.discount_minor,
            "trace": result.trace
        }
        
        quote_id = quotes.create_quote(
            ruleset_version=active_version,
            engine_version=ENGINE_VERSION,
            input_data=input_data,
            result_data=result_data,
            result_hash=result.result_hash,
            total_minor=result.total_minor
        )
        
        return QuoteResponse(
            quote_id=quote_id,
            total_minor=result.total_minor,
            gross_minor=result.gross_minor,
            discount_minor=result.discount_minor,
            ruleset_version=active_version,
            trace=result.trace,
            result_hash=result.result_hash
        )
    
    except Exception as e:
        logger.error(f"Error creating quote: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/quotes/{quote_id}")
async def get_quote(quote_id: int):
    """Get a quote by ID"""
    quote_data = quotes.get_quote(quote_id)
    if not quote_data:
        raise HTTPException(status_code=404, detail="Quote not found")
    return quote_data


@router.get("/quotes/{quote_id}/replay")
async def replay_quote(quote_id: int):
    """Replay a quote with its original version and input"""
    try:
        quote_data = quotes.get_quote(quote_id)
        if not quote_data:
            raise HTTPException(status_code=404, detail="Quote not found")
        
        # Get the ruleset version used
        version = quote_data['ruleset_version']
        compiled = get_compiled_ruleset(version)
        
        # Extract input data
        input_data = quote_data['input']
        cart_lines = [
            CartLine(**line) for line in input_data['cart_lines']
        ]
        customer = CustomerContext(**input_data['customer'])
        
        # Re-price with same version
        claimed_offers = set()
        if customer.customer_id:
            claimed_offers = orders.get_active_claims(customer.customer_id)
        
        result = price_cart(compiled, cart_lines, customer, claimed_offers=claimed_offers)
        
        # Compare hashes
        original_hash = quote_data['result_hash']
        replay_hash = result.result_hash
        
        matches = (original_hash == replay_hash)
        
        return {
            "quote_id": quote_id,
            "original_total_minor": quote_data['total_minor'],
            "replay_total_minor": result.total_minor,
            "original_hash": original_hash,
            "replay_hash": replay_hash,
            "matches": matches,
            "ruleset_version": version
        }
    
    except Exception as e:
        logger.error(f"Error replaying quote: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/orders", response_model=OrderResponse)
async def create_order(request: OrderRequest):
    """Create an order from a quote"""
    try:
        # Get quote
        quote_data = quotes.get_quote(request.quote_id)
        if not quote_data:
            raise HTTPException(status_code=404, detail="Quote not found")
        
        # Extract customer ID
        input_data = quote_data['input']
        customer_id = input_data['customer'].get('customer_id')
        
        # Create order
        order_id = orders.create_order(
            quote_id=request.quote_id,
            customer_id=customer_id,
            total_minor=quote_data['total_minor']
        )
        
        # TODO: Claim offers if any
        
        return OrderResponse(
            order_id=order_id,
            status="pending",
            total_minor=quote_data['total_minor']
        )
    
    except Exception as e:
        logger.error(f"Error creating order: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/orders/{order_id}/confirm")
async def confirm_order(order_id: int):
    """Confirm an order"""
    success = orders.confirm_order(order_id)
    if not success:
        raise HTTPException(status_code=404, detail="Order not found or already confirmed")
    return {"status": "confirmed", "order_id": order_id}


@router.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: int):
    """Cancel an order"""
    success = orders.cancel_order(order_id)
    if not success:
        raise HTTPException(status_code=404, detail="Order not found or already cancelled")
    return {"status": "cancelled", "order_id": order_id}


@router.post("/rule-sets", response_model=RuleSetResponse)
async def create_ruleset(request: RuleSetRequest):
    """Create a new draft ruleset"""
    # Validate rules before creating
    try:
        rules = parse_rules(request.rules)
        errors = validate_ruleset(rules)
        if errors:
            raise HTTPException(status_code=400, detail={"errors": errors})
        
        version = rulesets.create_ruleset(request.rules)
        return RuleSetResponse(
            version=version,
            status="draft",
            rule_count=len(request.rules)
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/rule-sets/{version}/publish")
async def publish_ruleset(version: int):
    """Publish a ruleset to make it active"""
    try:
        rulesets.publish_ruleset(version)
        # Clear cache
        if version in _compiled_cache:
            del _compiled_cache[version]
        return {"status": "published", "version": version}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/rule-sets/active")
async def get_active_ruleset():
    """Get the currently active ruleset"""
    return rulesets.get_active_ruleset()


@router.get("/metrics")
async def metrics():
    """Basic metrics endpoint"""
    return {
        "compiled_rulesets_cached": len(_compiled_cache)
    }
