"""Integer money helpers. All amounts are minor units (cents); floats never touch money."""


def percent_of(amount_minor: int, basis_points: int) -> int:
    """basis_points / 10000 of amount, rounded down (the customer never gets a fractional cent)."""
    return (amount_minor * basis_points) // 10000


def spread(total: int, weights: list[int]) -> list[int]:
    """Split `total` across `weights` so the parts sum to exactly `total`.

    Largest-remainder method: every part gets floor(total * w / W); the cents left over
    go one each to the parts with the largest remainders, ties broken towards the LAST
    part. 1000 over [1000, 1000, 1000] -> [333, 333, 334].

    If all weights are zero the total is split evenly by count (same tie rule).
    """
    if total < 0:
        raise ValueError("total must be non-negative")
    n = len(weights)
    if n == 0:
        if total != 0:
            raise ValueError("cannot spread a non-zero amount over nothing")
        return []
    if any(w < 0 for w in weights):
        raise ValueError("weights must be non-negative")
    if sum(weights) == 0:
        weights = [1] * n
    weight_sum = sum(weights)

    parts = [(total * w) // weight_sum for w in weights]
    remainders = [(total * w) % weight_sum for w in weights]
    leftover = total - sum(parts)
    by_remainder = sorted(range(n), key=lambda i: (-remainders[i], -i))
    for i in by_remainder[:leftover]:
        parts[i] += 1
    return parts
