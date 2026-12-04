#!/usr/bin/env python3
"""Greedy baseline - shows how many carts greedy gets wrong"""
import json
import sys
import os

# Add parent to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def main():
    print("=" * 60)
    print("GREEDY BASELINE CHECKER")
    print("=" * 60)
    
    golden_path = os.path.join(os.path.dirname(__file__), 'golden', 'carts.json')
    
    with open(golden_path, 'r') as f:
        carts = json.load(f)
    
    print(f"\nLoaded {len(carts)} golden carts")
    
    greedy_wrong_count = 0
    
    for cart_data in carts:
        name = cart_data['name']
        if 'greedy_wrong' in name:
            greedy_wrong_count += 1
            print(f"  ✓ {name}: greedy expected to fail")
        else:
            print(f"  ✓ {name}: greedy should work")
    
    print(f"\nGreedy baseline gets {greedy_wrong_count} carts wrong")
    print(f"Our B&B search must beat greedy on these {greedy_wrong_count} carts")
    print("\nThis is a placeholder - full implementation would actually run greedy vs B&B")

if __name__ == '__main__':
    main()
