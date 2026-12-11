"""Deterministic quota allocation and sampling helpers."""

from decimal import Decimal, ROUND_HALF_UP
import math
import random


def round_half_up(value):
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def largest_remainder(total, weights, order):
    """Allocate an exact integer total; ties follow the supplied order."""
    keys = list(order)
    values = [Decimal(str(weights[key])) for key in keys]
    if total < 0 or any(value < 0 for value in values) or sum(values) <= 0:
        raise ValueError("invalid quota inputs")
    if total == 0:
        return {key: 0 for key in keys}
    raw = [Decimal(total) * value / sum(values) for value in values]
    result = {key: int(value) for key, value in zip(keys, raw)}
    left = total - sum(result.values())
    ranking = sorted(range(len(keys)), key=lambda i: (-(raw[i] - result[keys[i]]), i))
    for index in ranking[:left]:
        result[keys[index]] += 1
    return result


def quota_labels(total, weights, order, rng):
    counts = largest_remainder(total, weights, order)
    labels = [key for key in order for _ in range(counts[key])]
    rng.shuffle(labels)
    return labels


def weighted_choice(rng, weights):
    keys = list(weights)
    values = [float(weights[key]) for key in keys]
    if any(value < 0 for value in values) or sum(values) <= 0:
        raise ValueError("invalid sampling weights")
    return rng.choices(keys, weights=values, k=1)[0]


def capped_line_weights(weights, cap):
    allowed = {key: value for key, value in weights.items() if int(key) <= cap}
    if not allowed:
        raise ValueError("line cap excludes every configured line count")
    return allowed


def submission_counts(shipments):
    submissions = round_half_up(Decimal(shipments) / Decimal("0.95"))
    duplicates = round_half_up(Decimal(submissions) * Decimal("0.05"))
    altered = round_half_up(Decimal(submissions) * Decimal("0.10"))
    clean = submissions - duplicates - altered
    if clean < 0:
        raise ValueError("negative clean quota")
    return {"submissions": submissions, "duplicates": duplicates, "altered": altered, "clean": clean}


def solve_skew_exponent(exporters, top_fraction, target_share):
    """Solve sum(top weights) / sum(all weights) for weights 1 / rank**s."""
    top = max(1, round_half_up(Decimal(exporters) * Decimal(str(top_fraction))))
    top = min(top, exporters - 1)

    def share(exponent):
        weights = [1.0 / (rank ** exponent) for rank in range(1, exporters + 1)]
        return sum(weights[:top]) / sum(weights)

    low, high = 0.0, 20.0
    target = float(target_share)
    if target < share(low) or target > share(high):
        raise ValueError("skew target is outside the attainable range")
    for _ in range(100):
        middle = (low + high) / 2
        if share(middle) > target:
            high = middle
        else:
            low = middle
    exponent = (low + high) / 2
    return exponent, share(exponent), top


def exporter_assignment(exporters, shipments, top_fraction, top_share, rng):
    """Use an exact top-group quota, then 1/rank**s weights for the rest."""
    exponent, theoretical_share, top = solve_skew_exponent(exporters, top_fraction, top_share)
    top_shipments = round_half_up(Decimal(shipments) * Decimal(str(top_share)))
    top_shipments = min(max(0, top_shipments), shipments)
    rest_total = shipments - top_shipments
    rest_weights = {rank: 1.0 / (rank ** exponent) for rank in range(top + 1, exporters + 1)}
    rest_counts = largest_remainder(rest_total, rest_weights, list(rest_weights))
    top_weights = {rank: 1.0 / (rank ** exponent) for rank in range(1, top + 1)}
    top_counts = largest_remainder(top_shipments, top_weights, list(top_weights))
    pool = []
    for rank, count in top_counts.items():
        pool.extend([rank - 1] * count)
    for rank, count in rest_counts.items():
        pool.extend([rank - 1] * count)
    rng.shuffle(pool)
    return pool, {
        "exponent": exponent,
        "theoretical_top_share": theoretical_share,
        "achieved_top_share": top_shipments / shipments,
        "top_exporters": top,
        "top_shipments": top_shipments,
    }


def family_splits(families, forced_test, proportions, rng):
    """Meet exact family quotas while forcing held-out alteration families to test."""
    order = ("train", "val", "test")
    targets = largest_remainder(len(families), proportions, order)
    forced = set(forced_test)
    if len(forced) > targets["test"]:
        raise ValueError("held-out families exceed the test quota")
    assignment = {family: "test" for family in forced}
    remaining_targets = {
        "train": targets["train"],
        "val": targets["val"],
        "test": targets["test"] - len(forced),
    }
    remaining = [family for family in families if family not in forced]
    rng.shuffle(remaining)
    cursor = 0
    for label in order:
        count = remaining_targets[label]
        for family in remaining[cursor:cursor + count]:
            assignment[family] = label
        cursor += count
    if cursor != len(remaining) or len(assignment) != len(families):
        raise AssertionError("family split allocation failed")
    return assignment


def loguniform(rng, lower, upper):
    low, high = float(lower), float(upper)
    if low <= 0 or high < low:
        raise ValueError("log-uniform bounds must be positive and ordered")
    return math.exp(rng.uniform(math.log(low), math.log(high)))
