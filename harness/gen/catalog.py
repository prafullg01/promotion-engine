"""Generate test catalog and rules"""
import random
import json


def generate_catalog(num_skus=100):
    """Generate a test product catalog"""
    categories = ["shirt", "pants", "shoes", "accessories", "general"]
    
    catalog = []
    for i in range(num_skus):
        sku = f"SKU{i:04d}"
        category = random.choice(categories)
        price = random.randint(500, 20000)  # $5 to $200
        
        catalog.append({
            "sku": sku,
            "category": category,
            "price_minor": price
        })
    
    return catalog


def generate_rules(num_rules=500):
    """Generate a test ruleset with all 5 types"""
    rules = []
    
    # Generate various rule types
    for i in range(num_rules):
        rule_id = f"RULE{i:04d}"
        rule_type = random.choice([
            "percent_off", "percent_off", "fixed_off",  # weight toward common types
            "buy_x_get_y", "bundle_price", "order_threshold"
        ])
        
        rule = {
            "id": rule_id,
            "type": rule_type,
            "priority": random.randint(1, 20),
            "group": f"G{i % 10}" if i % 3 == 0 else None,  # Some exclusivity groups
            "stackable": random.choice([True, False])
        }
        
        if rule_type == "percent_off":
            rule["target"] = {"category": random.choice(["shirt", "pants", "shoes"])}
            rule["percent_bp"] = random.choice([1000, 1500, 2000, 3000])  # 10-30%
        
        elif rule_type == "fixed_off":
            rule["target"] = {"category": "general"}
            rule["fixed_minor"] = random.choice([500, 1000, 2000])
        
        # TODO: Add buy_x_get_y, bundle_price, order_threshold specs
        
        rules.append(rule)
    
    return rules


def main():
    """Generate and save test data"""
    catalog = generate_catalog(100)
    rules = generate_rules(500)
    
    print(f"Generated {len(catalog)} products and {len(rules)} rules")


if __name__ == '__main__':
    main()
