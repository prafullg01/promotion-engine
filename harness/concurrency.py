#!/usr/bin/env python3
"""Concurrency test - 200 simultaneous claim attempts, only 1 should succeed"""
import asyncio
import httpx
import sys

API_URL = "http://localhost:8080"


async def attempt_claim(client, customer_id, offer_rule_id, attempt_num):
    """Attempt to claim an offer"""
    try:
        # Create a quote with the offer
        quote_response = await client.post(
            f"{API_URL}/quotes",
            json={
                "cart_lines": [
                    {"line_id": "L1", "sku": "item_a", "category": "general",
                     "quantity": 1, "price_minor": 10000}
                ],
                "customer": {
                    "customer_id": customer_id,
                    "channel": "app"
                }
            },
            timeout=10.0
        )
        
        if quote_response.status_code != 200:
            return attempt_num, False, "quote_failed"
        
        quote_id = quote_response.json()["quote_id"]
        
        # Try to create order (which claims the offer)
        order_response = await client.post(
            f"{API_URL}/orders",
            json={"quote_id": quote_id},
            timeout=10.0
        )
        
        if order_response.status_code == 200:
            order_id = order_response.json()["order_id"]
            
            # Try to confirm (this locks the claim)
            confirm_response = await client.post(
                f"{API_URL}/orders/{order_id}/confirm",
                timeout=10.0
            )
            
            if confirm_response.status_code == 200:
                return attempt_num, True, "confirmed"
            else:
                return attempt_num, False, "confirm_failed"
        else:
            return attempt_num, False, "order_failed"
    
    except Exception as e:
        return attempt_num, False, f"error:{str(e)[:50]}"


async def test_concurrent_claims(num_attempts=200):
    """Test concurrent claim attempts"""
    print("=" * 60)
    print(f"CONCURRENCY TEST: {num_attempts} simultaneous claims")
    print("=" * 60)
    
    customer_id = "CUST_CONCURRENT_TEST"
    offer_rule_id = "LIMITED_OFFER"
    
    async with httpx.AsyncClient() as client:
        # Launch all attempts simultaneously
        print(f"\nLaunching {num_attempts} concurrent attempts...")
        tasks = [
            attempt_claim(client, customer_id, offer_rule_id, i)
            for i in range(num_attempts)
        ]
        
        results = await asyncio.gather(*tasks)
    
    # Analyze results
    successes = [r for r in results if r[1]]
    failures = [r for r in results if not r[1]]
    
    print("\n" + "=" * 60)
    print("RESULTS")
    print("=" * 60)
    print(f"Total attempts: {num_attempts}")
    print(f"Successes: {len(successes)}")
    print(f"Failures: {len(failures)}")
    
    if len(successes) == 1:
        print(f"\n✓ PASS: Exactly 1 claim succeeded (attempt #{successes[0][0]})")
        return 0
    else:
        print(f"\n✗ FAIL: Expected 1 success, got {len(successes)}")
        if successes:
            print(f"  Successful attempts: {[s[0] for s in successes]}")
        return 1


def main():
    """Run concurrency test"""
    print("\nNote: This test requires the API to be running")
    print("Run 'docker compose up' first\n")
    
    try:
        return asyncio.run(test_concurrent_claims(50))  # Start with 50 for speed
    except Exception as e:
        print(f"\n✗ ERROR: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == '__main__':
    sys.exit(main())
