import pytest

from algo import (
    duplicate_bookings,
    merge_sorted,
    pairs_for_budget_hashed,
    pairs_for_budget_nested,
    second_highest_fare,
)
from seed_data import build


def test_merge_sorted_is_stable_for_equal_keys():
    left = [{"key": 1, "value": "left"}, {"key": 2, "value": "left-later"}]
    right = [{"key": 1, "value": "right"}, {"key": 2, "value": "right-later"}]

    assert [
        item["value"]
        for item in merge_sorted(left, right, key=lambda item: item["key"])
    ] == ["left", "right", "left-later", "right-later"]


def test_merge_sorted_uses_values_as_the_default_key():
    assert merge_sorted([1, 3, 5], [2, 4, 6]) == [1, 2, 3, 4, 5, 6]


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ([], [], []),
        ([], [1, 2], [1, 2]),
        ([1, 2], [], [1, 2]),
        ([1, 4, 7, 9], [2], [1, 2, 4, 7, 9]),
    ],
)
def test_merge_sorted_handles_empty_inputs_and_unequal_lengths(
    left,
    right,
    expected,
):
    assert merge_sorted(left, right) == expected


@pytest.mark.parametrize(
    ("fares", "expected"),
    [
        ([100, 80, 60], 80),
        ([100, 100, 80, 80, 60], 80),
        ([5, 5, 5], None),
        ([], None),
        ([42], None),
    ],
)
def test_second_highest_fare_returns_second_distinct_value(fares, expected):
    assert second_highest_fare(fares) == expected


def test_second_highest_fare_seed_checkpoint():
    data = build()
    fares = [trip["fare_inr"] for trip in data["trips"]]

    assert second_highest_fare(fares) == 1500


def test_duplicate_bookings_returns_sorted_repeated_pairs():
    bookings = [
        {"passenger_id": 5, "trip_id": 10},
        {"passenger_id": 2, "trip_id": 3},
        {"passenger_id": 5, "trip_id": 10},
        {"passenger_id": 1, "trip_id": 9},
        {"passenger_id": 2, "trip_id": 3},
    ]

    assert duplicate_bookings(bookings) == [(2, 3), (5, 10)]


def test_duplicate_bookings_returns_empty_when_no_pair_is_repeated():
    bookings = [
        {"passenger_id": 1, "trip_id": 2},
        {"passenger_id": 1, "trip_id": 3},
        {"passenger_id": 2, "trip_id": 2},
    ]

    assert duplicate_bookings(bookings) == []
    assert duplicate_bookings([]) == []


def test_duplicate_bookings_seed_checkpoint():
    data = build()

    assert duplicate_bookings(data["bookings"]) == [
        (6, 15),
        (15, 48),
        (18, 47),
        (20, 43),
    ]


def test_pairs_for_budget_nested_counts_every_comparison():
    pairs, comparisons = pairs_for_budget_nested([2, 4, 3, 1, 3], 5)

    assert pairs == [(0, 2), (0, 4), (1, 3)]
    assert comparisons == 5 * 4 // 2


def test_pairs_for_budget_nested_handles_no_pairs_and_short_inputs():
    assert pairs_for_budget_nested([1, 2, 3], 20) == ([], 3)
    assert pairs_for_budget_nested([5], 10) == ([], 0)
    assert pairs_for_budget_nested([], 10) == ([], 0)


def test_pairs_for_budget_hashed_matches_nested_and_counts_lookups():
    fares = [2, 4, 3, 1, 3]
    expected_pairs, _ = pairs_for_budget_nested(fares, 5)

    pairs, lookups = pairs_for_budget_hashed(fares, 5)

    assert pairs == expected_pairs
    assert pairs == [(0, 2), (0, 4), (1, 3)]
    assert lookups == len(fares)


def test_pairs_for_budget_hashed_preserves_index_order_with_duplicate_fares():
    fares = [1, 1, 2, 2]

    pairs, lookups = pairs_for_budget_hashed(fares, 3)

    assert pairs == [(0, 2), (0, 3), (1, 2), (1, 3)]
    assert lookups == len(fares)


def test_pairs_for_budget_hashed_handles_no_pairs_and_empty_input():
    assert pairs_for_budget_hashed([1, 2, 3], 20) == ([], 3)
    assert pairs_for_budget_hashed([], 10) == ([], 0)


@pytest.mark.parametrize(
    ("budget", "expected_pairs"),
    [
        (1000, [(0, 25), (2, 24), (23, 42), (27, 42)]),
        (
            1500,
            [
                (0, 34),
                (2, 33),
                (17, 29),
                (20, 30),
                (20, 43),
                (25, 40),
                (35, 45),
                (35, 47),
                (42, 44),
                (45, 46),
                (46, 47),
            ],
        ),
    ],
)
def test_budget_pair_seed_checkpoints(budget, expected_pairs):
    data = build()
    fares = [trip["fare_inr"] for trip in data["trips"]]
    assert len(fares) == 50

    nested_pairs, comparisons = pairs_for_budget_nested(fares, budget)
    hashed_pairs, lookups = pairs_for_budget_hashed(fares, budget)

    assert nested_pairs == expected_pairs
    assert hashed_pairs == expected_pairs
    assert comparisons == 1225
    assert lookups == 50
