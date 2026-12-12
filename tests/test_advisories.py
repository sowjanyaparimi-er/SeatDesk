import pytest
from fastapi.testclient import TestClient

import main
from algo import cosine_similarity


@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ([1, 0], [1, 0], 1.0),
        ([1, 0], [0, 1], 0.0),
        ([0, 0], [1, 1], 0.0),
        ([1, 2, 3], [2, 4, 6], 1.0),
        ([1, 1, 0], [1, 0, 1], 0.5),
    ],
)
def test_cosine_similarity_checkpoints(a, b, expected):
    assert cosine_similarity(a, b) == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": "ab"},
    ],
)
def test_advisory_search_requires_query_of_at_least_three_characters(
    client,
    params,
):
    response = client.get("/advisories/search", params=params)

    assert response.status_code == 422


def test_advisory_search_top_k_defaults_to_three(client):
    response = client.get(
        "/advisories/search",
        params={"q": "refund for cancelling a ticket"},
    )

    assert response.status_code == 200
    assert len(response.json()) == 3


@pytest.mark.parametrize("top_k", [1, 8])
def test_advisory_search_accepts_top_k_boundaries(client, top_k):
    response = client.get(
        "/advisories/search",
        params={"q": "luggage kg allowance", "top_k": top_k},
    )

    assert response.status_code == 200
    assert len(response.json()) == top_k


@pytest.mark.parametrize("top_k", [0, 9])
def test_advisory_search_rejects_top_k_outside_bounds(client, top_k):
    response = client.get(
        "/advisories/search",
        params={"q": "luggage kg allowance", "top_k": top_k},
    )

    assert response.status_code == 422


def test_advisory_search_returns_exact_fields_and_sorted_results(client):
    response = client.get(
        "/advisories/search",
        params={"q": "luggage kg allowance", "top_k": 8},
    )

    assert response.status_code == 200
    results = response.json()
    assert all(set(item) == {"id", "title", "score"} for item in results)
    assert results == sorted(
        results,
        key=lambda item: (-item["score"], item["id"]),
    )
    assert all(
        item["score"] == round(item["score"], 4)
        for item in results
    )


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (
            "refund for cancelling a ticket",
            [(1, "Cancellation and refund policy", 0.4042),
             (3, "Boarding time", 0.3397),
             (8, "Delayed departure", 0.2981)],
        ),
        (
            "luggage kg allowance",
            [(2, "Luggage allowance", 0.6236),
             (6, "Rest stops", 0.2722),
             (3, "Boarding time", 0.2265)],
        ),
        (
            "pay seat hold within minutes",
            [(5, "Seat hold timer", 0.6025),
             (7, "Child fares", 0.2683),
             (3, "Boarding time", 0.2631)],
        ),
        (
            "child ticket",
            [(7, "Child fares", 0.4243),
             (3, "Boarding time", 0.2774),
             (8, "Delayed departure", 0.1826)],
        ),
    ],
)
def test_official_advisory_search_checkpoints(client, query, expected):
    response = client.get("/advisories/search", params={"q": query})

    assert response.status_code == 200
    results = response.json()
    assert [(item["id"], item["title"]) for item in results] == [
        (id_, title) for id_, title, _ in expected
    ]
    for item, (_, _, expected_score) in zip(results, expected):
        assert item["score"] == pytest.approx(expected_score, abs=0.0005)
