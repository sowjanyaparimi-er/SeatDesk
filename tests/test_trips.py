import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import main
import llm_client
import models
import seed_data
from algo import merge_sorted
from db import Base, get_db


TRIP_ITEM_FIELDS = {
    "id",
    "origin",
    "destination",
    "operator",
    "departure_at",
    "bus_type",
    "fare_inr",
    "seats_left",
}


@pytest.fixture
def test_sessionmaker(tmp_path):
    database_path = tmp_path / "trips-tests.sqlite"
    engine = create_engine(
        f"sqlite:///{database_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    testing_session_local = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
    )

    Base.metadata.create_all(bind=engine)
    data = seed_data.build()

    with testing_session_local() as db:
        db.add_all(
            models.User(
                **{**user, "password_hash": "test-only-hash"}
            )
            for user in data["users"]
        )
        db.add_all(models.Route(**route) for route in data["routes"])
        db.add_all(models.Trip(**trip) for trip in data["trips"])
        db.add_all(
            models.Booking(**booking) for booking in data["bookings"]
        )
        db.commit()

    try:
        yield testing_session_local
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def client(test_sessionmaker):
    previous_overrides = main.app.dependency_overrides.copy()

    def override_get_db():
        db = test_sessionmaker()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(main.app) as test_client:
            yield test_client
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(previous_overrides)


def test_w08_initial_trip_list_checkpoint(client):
    response = client.get("/trips")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 40
    assert body["page"] == 1
    assert body["limit"] == 10
    assert [item["id"] for item in body["items"]] == [
        2, 3, 4, 5, 7, 8, 9, 10, 12, 13
    ]


def test_w09_pune_to_goa_filter_checkpoint(client):
    response = client.get(
        "/trips",
        params={"origin": "Pune", "destination": "Goa"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 4
    assert [item["id"] for item in body["items"]] == [42, 43, 44, 45]


def test_combined_filters_checkpoint(client):
    response = client.get(
        "/trips",
        params={
            "origin": "pune",
            "destination": "goa",
            "max_fare": 800,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [42, 43]


def test_w10_max_fare_checkpoint(client):
    response = client.get("/trips", params={"max_fare": 600})

    assert response.status_code == 200
    assert response.json()["total"] == 12


def test_w12_second_page_checkpoint_and_ascending_id_sort(client):
    response = client.get("/trips", params={"page": 2, "limit": 15})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 40
    assert body["page"] == 2
    assert body["limit"] == 15
    assert [item["id"] for item in body["items"]] == [
        20, 22, 23, 24, 25, 27, 28, 29, 30, 32, 33, 34, 35, 37, 38
    ]


def test_origin_destination_and_bus_type_filters_are_case_insensitive_exact(
    client,
):
    route_response = client.get(
        "/trips",
        params={"origin": "pUnE", "destination": "gOA"},
    )

    assert route_response.status_code == 200
    assert [item["id"] for item in route_response.json()["items"]] == [
        42, 43, 44, 45
    ]

    seeded = seed_data.build()
    expected_sleeper_ids = [
        trip["id"]
        for trip in seeded["trips"]
        if trip["departure_at"] >= seed_data.DESK_NOW
        and trip["bus_type"] == "AC Sleeper"
    ]
    bus_response = client.get(
        "/trips",
        params={"bus_type": "ac sleeper", "limit": 50},
    )

    assert bus_response.status_code == 200
    assert [item["id"] for item in bus_response.json()["items"]] == (
        expected_sleeper_ids
    )

    partial_origin = client.get("/trips", params={"origin": "Pun"})
    partial_bus_type = client.get("/trips", params={"bus_type": "Sleeper"})
    assert partial_origin.status_code == 200
    assert partial_origin.json()["total"] == 0
    assert partial_bus_type.status_code == 200
    assert partial_bus_type.json()["total"] == 0


@pytest.mark.parametrize(
    ("params", "expected_status"),
    [
        ({"max_fare": 0}, 422),
        ({"limit": 51}, 422),
        ({"limit": 0}, 422),
        ({"page": 0}, 422),
    ],
)
def test_trip_list_query_validation(client, params, expected_status):
    response = client.get("/trips", params=params)

    assert response.status_code == expected_status


def test_list_includes_exact_desk_now_boundary_only(client, test_sessionmaker):
    with test_sessionmaker() as db:
        route = models.Route(
            origin="Boundary",
            destination="Test",
            distance_km=1,
        )
        db.add(route)
        db.flush()
        db.add_all(
            [
                models.Trip(
                    id=1001,
                    route_id=route.id,
                    operator="Boundary Operator",
                    departure_at="2026-12-01 09:00:00",
                    bus_type="AC Seater",
                    fare_inr=100,
                    total_seats=40,
                ),
                models.Trip(
                    id=1002,
                    route_id=route.id,
                    operator="Boundary Operator",
                    departure_at="2026-12-01 08:59:59",
                    bus_type="AC Seater",
                    fare_inr=100,
                    total_seats=40,
                ),
            ]
        )
        db.commit()

    response = client.get(
        "/trips",
        params={"origin": "Boundary"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [1001]


def test_list_and_detail_have_exact_response_fields(client):
    list_response = client.get("/trips")

    assert list_response.status_code == 200
    list_body = list_response.json()
    assert set(list_body) == {"items", "total", "page", "limit"}
    assert list_body["items"]
    assert all(set(item) == TRIP_ITEM_FIELDS for item in list_body["items"])

    detail_response = client.get("/trips/22")

    assert detail_response.status_code == 200
    assert set(detail_response.json()) == TRIP_ITEM_FIELDS


def test_seats_left_counts_held_confirmed_and_completed_but_not_cancelled(
    client,
    test_sessionmaker,
):
    with test_sessionmaker() as db:
        trip = db.get(models.Trip, 50)
        assert trip is not None
        total_seats = trip.total_seats

        db.add_all(
            [
                models.Booking(
                    trip_id=trip.id,
                    passenger_id=5,
                    seats=1,
                    amount_inr=trip.fare_inr,
                    status="held",
                    created_at="2026-12-01 01:00:00",
                ),
                models.Booking(
                    trip_id=trip.id,
                    passenger_id=5,
                    seats=2,
                    amount_inr=trip.fare_inr * 2,
                    status="confirmed",
                    created_at="2026-12-01 01:00:00",
                ),
                models.Booking(
                    trip_id=trip.id,
                    passenger_id=5,
                    seats=3,
                    amount_inr=trip.fare_inr * 3,
                    status="completed",
                    created_at="2026-12-01 01:00:00",
                ),
                models.Booking(
                    trip_id=trip.id,
                    passenger_id=5,
                    seats=4,
                    amount_inr=trip.fare_inr * 4,
                    status="cancelled",
                    created_at="2026-12-01 01:00:00",
                ),
            ]
        )
        db.commit()

    response = client.get("/trips/50")

    assert response.status_code == 200
    assert response.json()["seats_left"] == total_seats - (1 + 2 + 3)


def test_detail_returns_departed_trip_without_future_filter(client):
    response = client.get("/trips/22")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == 22
    assert body["fare_inr"] == 280
    assert body["seats_left"] == 35


def test_unknown_trip_detail_returns_404(client):
    response = client.get("/trips/999")

    assert response.status_code == 404


def test_merge_sorted_keeps_stable_order_for_equal_keys():
    list_a = [
        {"key": 1, "label": "a1"},
        {"key": 2, "label": "a2"},
    ]
    list_b = [
        {"key": 1, "label": "b1"},
        {"key": 2, "label": "b2"},
    ]

    assert [
        item["label"]
        for item in merge_sorted(list_a, list_b, key=lambda item: item["key"])
    ] == ["a1", "b1", "a2", "b2"]


def test_route_timetable_w01_checkpoint(client):
    response = client.get(
        "/routes/1/timetable",
        params={
            "operator_a": "Coastline Express",
            "operator_b": "Highway Kings",
        },
    )

    assert response.status_code == 200
    assert response.json() == [
        {
            "trip_id": 2,
            "operator": "Highway Kings",
            "departure_at": "2026-12-01 18:00:00",
        },
        {
            "trip_id": 3,
            "operator": "Coastline Express",
            "departure_at": "2026-12-02 06:15:00",
        },
        {
            "trip_id": 4,
            "operator": "Highway Kings",
            "departure_at": "2026-12-02 21:45:00",
        },
        {
            "trip_id": 5,
            "operator": "Coastline Express",
            "departure_at": "2026-12-03 10:00:00",
        },
    ]


def test_route_timetable_is_identical_when_operator_parameters_are_swapped(
    client,
):
    first = client.get(
        "/routes/1/timetable",
        params={
            "operator_a": "Coastline Express",
            "operator_b": "Highway Kings",
        },
    )
    swapped = client.get(
        "/routes/1/timetable",
        params={
            "operator_a": "Highway Kings",
            "operator_b": "Coastline Express",
        },
    )

    assert first.status_code == swapped.status_code == 200
    assert swapped.json() == first.json()


def test_route_timetable_orders_equal_departures_by_stable_merge(
    client,
    test_sessionmaker,
):
    with test_sessionmaker() as db:
        route = models.Route(
            origin="Tie",
            destination="Test",
            distance_km=1,
        )
        db.add(route)
        db.flush()

        operator_a_early = models.Trip(
            route_id=route.id,
            operator="Operator A",
            departure_at="2026-12-01 10:00:00",
            bus_type="AC Seater",
            fare_inr=100,
            total_seats=40,
        )
        operator_a_tied = models.Trip(
            route_id=route.id,
            operator="Operator A",
            departure_at="2026-12-01 11:00:00",
            bus_type="AC Seater",
            fare_inr=100,
            total_seats=40,
        )
        operator_b_tied = models.Trip(
            route_id=route.id,
            operator="Operator B",
            departure_at="2026-12-01 11:00:00",
            bus_type="AC Seater",
            fare_inr=100,
            total_seats=40,
        )
        db.add_all([operator_a_early, operator_a_tied, operator_b_tied])
        db.commit()
        route_id = route.id
        expected_trip_ids = [
            operator_a_early.id,
            operator_a_tied.id,
            operator_b_tied.id,
        ]

    response = client.get(
        f"/routes/{route_id}/timetable",
        params={"operator_a": "Operator A", "operator_b": "Operator B"},
    )

    assert response.status_code == 200
    results = response.json()
    assert [trip["trip_id"] for trip in results] == expected_trip_ids
    assert [trip["departure_at"] for trip in results] == [
        "2026-12-01 10:00:00",
        "2026-12-01 11:00:00",
        "2026-12-01 11:00:00",
    ]
    assert [trip["operator"] for trip in results] == [
        "Operator A",
        "Operator A",
        "Operator B",
    ]


def test_route_timetable_returns_matching_operator_trips_when_other_is_unknown(
    client,
):
    response = client.get(
        "/routes/1/timetable",
        params={"operator_a": "Highway Kings", "operator_b": "Nobody"},
    )

    assert response.status_code == 200
    assert [trip["trip_id"] for trip in response.json()] == [2, 4]


@pytest.mark.parametrize(
    "params",
    [
        {"operator_b": "Highway Kings"},
        {"operator_a": "Coastline Express"},
    ],
)
def test_route_timetable_requires_both_operators(client, params):
    response = client.get("/routes/1/timetable", params=params)

    assert response.status_code == 422


def test_route_timetable_returns_404_for_missing_route(client):
    response = client.get(
        "/routes/999/timetable",
        params={
            "operator_a": "Coastline Express",
            "operator_b": "Highway Kings",
        },
    )

    assert response.status_code == 404


def test_ai_search_pune_to_goa_under_800_checkpoint(client, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "mock")
    response = client.post(
        "/ai/search",
        json={"query": "Pune to Goa under 800"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["parsed"] == {
        "origin": "Pune",
        "destination": "Goa",
        "max_fare_inr": 800,
        "bus_type": None,
    }
    assert body["total"] == 2
    assert [trip["id"] for trip in body["trips"]] == [42, 43]
    assert all(set(trip) == TRIP_ITEM_FIELDS for trip in body["trips"])


def test_ai_search_mumbai_goa_sleeper_below_1200_checkpoint(
    client,
    monkeypatch,
):
    monkeypatch.setenv("LLM_MODE", "mock")
    response = client.post(
        "/ai/search",
        json={
            "query": (
                "I need an AC sleeper from Mumbai to Goa below INR 1,200"
            )
        },
    )

    assert response.status_code == 200
    assert response.json()["parsed"] == {
        "origin": "Mumbai",
        "destination": "Goa",
        "max_fare_inr": 1200,
        "bus_type": "AC Sleeper",
    }
    assert response.json()["total"] == 0
    assert response.json()["trips"] == []


def test_ai_search_non_ac_hyderabad_to_pune_checkpoint(client, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "mock")
    response = client.post(
        "/ai/search",
        json={"query": "non ac bus Hyderabad to Pune"},
    )

    assert response.status_code == 200
    assert response.json()["parsed"] == {
        "origin": "Hyderabad",
        "destination": "Pune",
        "max_fare_inr": None,
        "bus_type": "Non-AC Seater",
    }
    assert response.json()["total"] == 2
    assert [trip["id"] for trip in response.json()["trips"]] == [47, 48]


def test_ai_search_anything_leaving_chennai_checkpoint(client, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "mock")
    response = client.post(
        "/ai/search",
        json={"query": "anything leaving Chennai"},
    )

    assert response.status_code == 200
    assert response.json()["parsed"] == {
        "origin": "Chennai",
        "destination": None,
        "max_fare_inr": None,
        "bus_type": None,
    }
    assert response.json()["total"] == 4
    assert [trip["id"] for trip in response.json()["trips"]] == [
        7, 8, 9, 10
    ]


def test_ai_search_cheap_bus_to_bengaluru_checkpoint(client, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "mock")
    response = client.post(
        "/ai/search",
        json={"query": "cheap bus to Bengaluru within 600 rupees"},
    )

    assert response.status_code == 200
    assert response.json()["parsed"] == {
        "origin": None,
        "destination": "Bengaluru",
        "max_fare_inr": 600,
        "bus_type": None,
    }
    assert response.json()["total"] == 3
    assert [trip["id"] for trip in response.json()["trips"]] == [
        8, 9, 10
    ]


def test_ai_search_limits_trips_to_five_but_reports_all_matches(
    client,
    monkeypatch,
):
    monkeypatch.setenv("LLM_MODE", "mock")
    response = client.post(
        "/ai/search",
        json={"query": "buses under 5000"},
    )

    assert response.status_code == 200
    assert response.json()["total"] == 40
    assert len(response.json()["trips"]) == 5
    assert [trip["id"] for trip in response.json()["trips"]] == [
        2, 3, 4, 5, 7
    ]


@pytest.mark.parametrize("query", ["hello there", "Delhi to Jaipur under 500"])
def test_ai_search_unparseable_checkpoint_returns_502(
    client,
    monkeypatch,
    query,
):
    monkeypatch.setenv("LLM_MODE", "mock")
    response = client.post("/ai/search", json={"query": query})

    assert response.status_code == 502


def test_ai_search_invalid_mock_json_returns_502(client, monkeypatch):
    monkeypatch.setenv("LLM_MODE", "mock")
    monkeypatch.setattr(
        llm_client,
        "mock_parse_trip_request",
        lambda text: "{invalid json",
    )

    response = client.post(
        "/ai/search",
        json={"query": "Pune to Goa"},
    )

    assert response.status_code == 502
