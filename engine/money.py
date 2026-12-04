"""Money handling in minor units (cents) - no floats allowed"""

def to_minor(dollars: float) -> int:
    """Convert dollars to minor units (cents)"""
    return int(round(dollars * 100))


def from_minor(minor: int) -> float:
    """Convert minor units to dollars for display only"""
    return minor / 100.0


def apply_percent_bp(amount: int, basis_points: int) -> int:
    """Apply percentage discount in basis points (10000 = 100%)"""
    return (amount * basis_points) // 10000


def spread_discount(total_discount: int, weights: list[int]) -> list[int]:
    """
    Spread discount across items using largest remainder method.
    Ensures sum of allocations equals total_discount exactly.
    
    Example: 1000 spread over [1000, 1000, 1000] -> [333, 333, 334]
    """
    if not weights or total_discount == 0:
        return [0] * len(weights)
    
    total_weight = sum(weights)
    if total_weight == 0:
        return [0] * len(weights)
    
    # Initial allocation (floor division)
    quotients = [(total_discount * w) // total_weight for w in weights]
    remainders = [(total_discount * w) % total_weight for w in weights]
    
    # Distribute the difference to items with largest remainders
    allocated = sum(quotients)
    diff = total_discount - allocated
    
    # Create list of (index, remainder) sorted by remainder desc, then by index desc (ties to last)
    indexed_remainders = [(i, r) for i, r in enumerate(remainders)]
    indexed_remainders.sort(key=lambda x: (-x[1], -x[0]))
    
    # Give +1 to top diff items
    for i in range(diff):
        idx = indexed_remainders[i][0]
        quotients[idx] += 1
    
    return quotients


def validate_minor(value: int, name: str = "value") -> None:
    """Validate that value is a non-negative integer"""
    if not isinstance(value, int):
        raise ValueError(f"{name} must be integer, got {type(value)}")
    if value < 0:
        raise ValueError(f"{name} must be non-negative, got {value}")
