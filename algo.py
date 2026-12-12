from math import sqrt


def merge_sorted(a, b, key=lambda x: x):
    merged = []
    a_index = 0
    b_index = 0

    while a_index < len(a) and b_index < len(b):
        if key(a[a_index]) <= key(b[b_index]):
            merged.append(a[a_index])
            a_index += 1
        else:
            merged.append(b[b_index])
            b_index += 1

    merged.extend(a[a_index:])
    merged.extend(b[b_index:])
    return merged


def cosine_similarity(a, b):
    dot_product = sum(left * right for left, right in zip(a, b))
    magnitude_a = sqrt(sum(value * value for value in a))
    magnitude_b = sqrt(sum(value * value for value in b))

    if magnitude_a == 0 or magnitude_b == 0:
        return 0.0

    return dot_product / (magnitude_a * magnitude_b)


def second_highest_fare(fares):
    highest = None
    second_highest = None

    for fare in fares:
        if highest is None or fare > highest:
            second_highest = highest
            highest = fare
        elif fare != highest and (
            second_highest is None or fare > second_highest
        ):
            second_highest = fare

    return second_highest


def duplicate_bookings(bookings):
    counts = {}
    for booking in bookings:
        pair = (booking["passenger_id"], booking["trip_id"])
        counts[pair] = counts.get(pair, 0) + 1

    return sorted(pair for pair, count in counts.items() if count > 1)


def pairs_for_budget_nested(fares, budget):
    pairs = []
    comparisons = 0

    for i in range(len(fares)):
        for j in range(i + 1, len(fares)):
            comparisons += 1
            if fares[i] + fares[j] == budget:
                pairs.append((i, j))

    return pairs, comparisons


def pairs_for_budget_hashed(fares, budget):
    pairs = []
    earlier_indices = {}
    lookups = 0

    for j, fare in enumerate(fares):
        complement_indices = earlier_indices.get(budget - fare, [])
        lookups += 1
        pairs.extend((i, j) for i in complement_indices)
        earlier_indices.setdefault(fare, []).append(j)

    pairs.sort()
    return pairs, lookups
