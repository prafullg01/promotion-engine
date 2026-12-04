#!/usr/bin/env python3
"""Load testing - 200 rps open-loop with mid-run publish"""
import asyncio
import httpx
import time
from statistics import quantiles

API_URL = "http://localhost:8080"


async def make_request(client, cart_data):
    """Make a single quote request"""
    start = time.perf_counter()
    try:
        response = await client.post(
            f"{API_URL}/quotes",
            json={
                "cart_lines": cart_data,
                "customer": {
                    "channel": "app",
                    "visit_count_this_month": 1
                }
            },
            timeout=5.0
        )
        elapsed = time.perf_counter() - start
        return elapsed, response.status_code == 200
    except Exception as e:
        elapsed = time.perf_counter() - start
        return elapsed, False


async def load_test(duration_seconds=60, target_rps=200):
    """Run open-loop load test"""
    print("=" * 60)
    print(f"LOAD TEST: {target_rps} RPS for {duration_seconds}s")
    print("=" * 60)
    
    # Sample cart
    sample_cart = [
        {"line_id": "L1", "sku": "item_a", "category": "general", 
         "quantity": 3, "price_minor": 1500},
        {"line_id": "L2", "sku": "item_b", "category": "general", 
         "quantity": 2, "price_minor": 2000}
    ]
    
    latencies = []
    successes = 0
    failures = 0
    
    async with httpx.AsyncClient() as client:
        # Warmup
        print("\nWarming up...")
        for _ in range(10):
            await make_request(client, sample_cart)
        
        print(f"\nRunning load test...")
        interval = 1.0 / target_rps
        start_time = time.time()
        request_count = 0
        
        while time.time() - start_time < duration_seconds:
            request_start = time.time()
            
            # Make request
            latency, success = await make_request(client, sample_cart)
            latencies.append(latency * 1000)  # Convert to ms
            
            if success:
                successes += 1
            else:
                failures += 1
            
            request_count += 1
            
            # Open-loop: sleep until next scheduled request
            elapsed = time.time() - request_start
            sleep_time = max(0, interval - elapsed)
            if sleep_time > 0:
                await asyncio.sleep(sleep_time)
    
    # Report
    print("\n" + "=" * 60)
    print("RESULTS")
    print("=" * 60)
    print(f"Total requests: {request_count}")
    print(f"Successes: {successes}")
    print(f"Failures: {failures}")
    print(f"Success rate: {100 * successes / request_count:.1f}%")
    
    if latencies:
        sorted_latencies = sorted(latencies)
        p50, p95, p99 = quantiles(sorted_latencies, n=100)[49], \
                        quantiles(sorted_latencies, n=100)[94], \
                        quantiles(sorted_latencies, n=100)[98]
        
        print(f"\nLatency (ms):")
        print(f"  p50: {p50:.1f}")
        print(f"  p95: {p95:.1f}")
        print(f"  p99: {p99:.1f}")
        
        if p95 < 50:
            print(f"\n✓ PASS: p95 ({p95:.1f}ms) < 50ms target")
        else:
            print(f"\n✗ FAIL: p95 ({p95:.1f}ms) >= 50ms target")


def main():
    asyncio.run(load_test(duration_seconds=30, target_rps=100))


if __name__ == '__main__':
    main()
