#!/usr/bin/env python3
"""
Test the API once Docker is running
Run: docker compose up
Then: python test_api.py
"""
import requests
import json
import time

API_URL = "http://localhost:8090"

def test_api():
    print("=" * 70)
    print("API TEST - Testing promotion engine via HTTP")
    print("=" * 70)
    
    # Test 1: Health check
    print("\n1. HEALTH CHECK")
    print("-" * 70)
    try:
        response = requests.get(f"{API_URL}/health", timeout=5)
        if response.status_code == 200:
            print(f"✓ API is running: {response.json()}")
        else:
            print(f"✗ Health check failed: {response.status_code}")
            return False
    except Exception as e:
        print(f"✗ Cannot connect to API: {e}")
        print("\nMake sure Docker is running:")
        print("  docker compose up")
        return False
    
    # Test 2: Create a ruleset
    print("\n2. CREATE RULESET")
    print("-" * 70)
    
    ruleset_data = {
        "rules": [
            {
                "id": "SPRING25",
                "type": "percent_off",
                "priority": 10,
                "group": None,
                "stackable": True,
                "target": {"category": "general"},
                "percent_bp": 2500,
                "conditions": {"channels": ["app", "till"]}
            }
        ]
    }
    
    response = requests.post(f"{API_URL}/rule-sets", json=ruleset_data, timeout=5)
    if response.status_code == 200:
        ruleset = response.json()
        version = ruleset['version']
        print(f"✓ Created ruleset version {version}")
    else:
        print(f"✗ Failed to create ruleset: {response.status_code}")
        print(response.text)
        return False
    
    # Test 3: Publish ruleset
    print("\n3. PUBLISH RULESET")
    print("-" * 70)
    
    response = requests.post(f"{API_URL}/rule-sets/{version}/publish", timeout=5)
    if response.status_code == 200:
        print(f"✓ Published ruleset version {version}")
    else:
        print(f"✗ Failed to publish: {response.status_code}")
        return False
    
    # Test 4: Create a quote
    print("\n4. CREATE QUOTE")
    print("-" * 70)
    
    quote_data = {
        "cart_lines": [
            {
                "line_id": "L1",
                "sku": "ITEM001",
                "category": "general",
                "quantity": 2,
                "price_minor": 5000
            }
        ],
        "customer": {
            "customer_id": "CUST_TEST",
            "channel": "app",
            "visit_count_this_month": 1
        }
    }
    
    response = requests.post(f"{API_URL}/quotes", json=quote_data, timeout=5)
    if response.status_code == 200:
        quote = response.json()
        quote_id = quote['quote_id']
        print(f"✓ Created quote {quote_id}")
        print(f"  Gross:    ${quote['gross_minor']/100:.2f}")
        print(f"  Discount: ${quote['discount_minor']/100:.2f}")
        print(f"  Total:    ${quote['total_minor']/100:.2f}")
    else:
        print(f"✗ Failed to create quote: {response.status_code}")
        print(response.text)
        return False
    
    # Test 5: Get quote
    print("\n5. GET QUOTE")
    print("-" * 70)
    
    response = requests.get(f"{API_URL}/quotes/{quote_id}", timeout=5)
    if response.status_code == 200:
        print(f"✓ Retrieved quote {quote_id}")
    else:
        print(f"✗ Failed to get quote: {response.status_code}")
        return False
    
    # Test 6: Replay quote
    print("\n6. REPLAY QUOTE")
    print("-" * 70)
    
    response = requests.get(f"{API_URL}/quotes/{quote_id}/replay", timeout=5)
    if response.status_code == 200:
        replay = response.json()
        matches = replay['matches']
        print(f"✓ Replay {'MATCHES' if matches else 'DOES NOT MATCH'}")
        print(f"  Original total: ${replay['original_total_minor']/100:.2f}")
        print(f"  Replay total:   ${replay['replay_total_minor']/100:.2f}")
    else:
        print(f"✗ Failed to replay: {response.status_code}")
        return False
    
    # Test 7: Create order
    print("\n7. CREATE ORDER")
    print("-" * 70)
    
    order_data = {"quote_id": quote_id}
    response = requests.post(f"{API_URL}/orders", json=order_data, timeout=5)
    if response.status_code == 200:
        order = response.json()
        order_id = order['order_id']
        print(f"✓ Created order {order_id}")
    else:
        print(f"✗ Failed to create order: {response.status_code}")
        return False
    
    # Test 8: Check active ruleset
    print("\n8. GET ACTIVE RULESET")
    print("-" * 70)
    
    response = requests.get(f"{API_URL}/rule-sets/active", timeout=5)
    if response.status_code == 200:
        active = response.json()
        print(f"✓ Active ruleset version {active['version']}")
        print(f"  Rules: {len(active['rules'])}")
    else:
        print(f"✗ Failed to get active ruleset: {response.status_code}")
        return False
    
    print("\n" + "=" * 70)
    print("ALL API TESTS PASSED ✓")
    print("=" * 70)
    return True


if __name__ == '__main__':
    success = test_api()
    exit(0 if success else 1)
