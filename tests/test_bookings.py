import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import main
import models
import seed_data
import security
from db import Base, get_db


TEST_JWT_SECRET = "seatdesk-booking-test-secret-2026"


@pytest.fixture
def test_sessionmaker(tmp_path):
    database_path = tmp_path / "bookings-tests.sqlite"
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
        db.add_all(models.Ledger(**entry) for entry in data["ledger"])
        db.commit()

    try:
        yield testing_session_local
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def client(test_sessionmaker, monkeypatch, tmp_path):
    previous_overrides = main.app.dependency_overrides.copy()
    monkeypatch.setattr(security, "JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setattr(
        main,
        "NOTIFICATIONS_LOG",
        str(tmp_path / "notifications.log"),
    )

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


def authorization_header(user_id=5, role="passenger"):
    token = security.create_access_token(user_id, role)
    return {"Authorization": f"Bearer {token}"}


def make_held_booking(test_sessionmaker, passenger_id=5):
    with test_sessionmaker() as db:
        booking = models.Booking(
            trip_id=50,
            passenger_id=passenger_id,
            seats=1,
            amount_inr=1234,
            status="held",
            created_at=seed_data.DESK_NOW,
        )
        db.add(booking)
        db.commit()
        db.refresh(booking)
        return booking.id


def make_booking_with_status(test_sessionmaker, booking_status):
    with test_sessionmaker() as db:
        booking = models.Booking(
            trip_id=50,
            passenger_id=5,
            seats=1,
            amount_inr=1234,
            status=booking_status,
            created_at=seed_data.DESK_NOW,
        )
        db.add(booking)
        db.commit()
        db.refresh(booking)
        return booking.id


def make_cancellable_booking(
    test_sessionmaker,
    booking_status,
    departure_at,
    passenger_id=5,
):
    with test_sessionmaker() as db:
        trip = db.get(models.Trip, 50)
        trip.departure_at = departure_at
        booking = models.Booking(
            trip_id=trip.id,
            passenger_id=passenger_id,
            seats=1,
            amount_inr=1000,
            status=booking_status,
            created_at=seed_data.DESK_NOW,
        )
        db.add(booking)
        db.commit()
        db.refresh(booking)
        return booking.id


def test_pay_booking_confirms_booking_and_creates_one_charge(
    client,
    test_sessionmaker,
):
    booking_id = make_held_booking(test_sessionmaker)

    response = client.post(
        f"/bookings/{booking_id}/pay",
        headers=authorization_header(),
    )

    assert response.status_code == 200
    assert response.json() == {
        "message": "Payment successful",
        "booking_id": booking_id,
        "amount_inr": 1234,
        "status": "confirmed",
    }
    with test_sessionmaker() as db:
        booking = db.get(models.Booking, booking_id)
        charges = db.scalars(
            select(models.Ledger).where(
                models.Ledger.booking_id == booking_id,
                models.Ledger.entry_type == "charge",
            )
        ).all()
        assert booking.status == "confirmed"
        assert len(charges) == 1
        assert charges[0].amount_inr == 1234


def test_pay_booking_requires_valid_authentication(client, test_sessionmaker):
    booking_id = make_held_booking(test_sessionmaker)

    for headers in ({}, {"Authorization": "Bearer invalid"}):
        response = client.post(
            f"/bookings/{booking_id}/pay",
            headers=headers,
        )
        assert response.status_code == 401


def test_pay_booking_rejects_another_passenger(
    client,
    test_sessionmaker,
):
    booking_id = make_held_booking(test_sessionmaker, passenger_id=5)

    response = client.post(
        f"/bookings/{booking_id}/pay",
        headers=authorization_header(user_id=6),
    )

    assert response.status_code == 403
    with test_sessionmaker() as db:
        assert db.get(models.Booking, booking_id).status == "held"
        assert db.scalar(
            select(models.Ledger).where(
                models.Ledger.booking_id == booking_id,
                models.Ledger.entry_type == "charge",
            )
        ) is None


@pytest.mark.parametrize(
    ("user_id", "role"),
    [(1, "operator"), (3, "conductor")],
)
def test_pay_booking_rejects_non_passenger_owner_without_charge(
    client,
    test_sessionmaker,
    user_id,
    role,
):
    booking_id = make_held_booking(
        test_sessionmaker,
        passenger_id=user_id,
    )

    response = client.post(
        f"/bookings/{booking_id}/pay",
        headers=authorization_header(user_id=user_id, role=role),
    )

    assert response.status_code == 403
    with test_sessionmaker() as db:
        assert db.get(models.Booking, booking_id).status == "held"
        assert db.scalar(
            select(models.Ledger).where(
                models.Ledger.booking_id == booking_id,
                models.Ledger.entry_type == "charge",
            )
        ) is None


def test_pay_booking_returns_404_for_missing_booking(client):
    response = client.post(
        "/bookings/999999/pay",
        headers=authorization_header(),
    )

    assert response.status_code == 404


def test_pay_booking_rejects_booking_not_held(
    client,
    test_sessionmaker,
):
    booking_id = make_held_booking(test_sessionmaker)
    with test_sessionmaker() as db:
        db.get(models.Booking, booking_id).status = "confirmed"
        db.commit()

    response = client.post(
        f"/bookings/{booking_id}/pay",
        headers=authorization_header(),
    )

    assert response.status_code == 400
    with test_sessionmaker() as db:
        assert db.scalar(
            select(models.Ledger).where(
                models.Ledger.booking_id == booking_id,
                models.Ledger.entry_type == "charge",
            )
        ) is None


def test_pay_booking_cannot_create_duplicate_charge(
    client,
    test_sessionmaker,
):
    booking_id = make_held_booking(test_sessionmaker)
    headers = authorization_header()

    first_response = client.post(
        f"/bookings/{booking_id}/pay",
        headers=headers,
    )
    second_response = client.post(
        f"/bookings/{booking_id}/pay",
        headers=headers,
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 400
    with test_sessionmaker() as db:
        charges = db.scalars(
            select(models.Ledger).where(
                models.Ledger.booking_id == booking_id,
                models.Ledger.entry_type == "charge",
            )
        ).all()
        assert len(charges) == 1
        assert charges[0].amount_inr == 1234


@pytest.mark.parametrize(
    ("initial_status", "requested_status"),
    [("confirmed", "boarded"), ("boarded", "completed")],
)
def test_update_booking_status_allows_valid_transitions(
    client,
    test_sessionmaker,
    initial_status,
    requested_status,
):
    booking_id = make_booking_with_status(test_sessionmaker, initial_status)
    with test_sessionmaker() as db:
        ledger_before = db.scalars(
            select(models.Ledger)
            .where(models.Ledger.booking_id == booking_id)
            .order_by(models.Ledger.id)
        ).all()
        ledger_before = [
            (entry.id, entry.entry_type, entry.amount_inr)
            for entry in ledger_before
        ]

    response = client.patch(
        f"/bookings/{booking_id}/status",
        json={"status": requested_status},
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    assert response.json()["status"] == requested_status
    with test_sessionmaker() as db:
        ledger_after = db.scalars(
            select(models.Ledger)
            .where(models.Ledger.booking_id == booking_id)
            .order_by(models.Ledger.id)
        ).all()
        assert [
            (entry.id, entry.entry_type, entry.amount_inr)
            for entry in ledger_after
        ] == ledger_before


def test_conductor_can_update_confirmed_booking_to_boarded(
    client,
    test_sessionmaker,
):
    booking_id = make_booking_with_status(test_sessionmaker, "confirmed")

    response = client.patch(
        f"/bookings/{booking_id}/status",
        json={"status": "boarded"},
        headers=authorization_header(user_id=3, role="conductor"),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "boarded"


def test_update_booking_status_requires_authentication(
    client,
    test_sessionmaker,
):
    booking_id = make_booking_with_status(test_sessionmaker, "confirmed")

    response = client.patch(
        f"/bookings/{booking_id}/status",
        json={"status": "boarded"},
    )

    assert response.status_code == 401


def test_update_booking_status_forbids_passenger(
    client,
    test_sessionmaker,
):
    booking_id = make_booking_with_status(test_sessionmaker, "confirmed")

    response = client.patch(
        f"/bookings/{booking_id}/status",
        json={"status": "boarded"},
        headers=authorization_header(user_id=5, role="passenger"),
    )

    assert response.status_code == 403


def test_update_booking_status_returns_404_for_missing_booking(client):
    response = client.patch(
        "/bookings/999999/status",
        json={"status": "boarded"},
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 404


def test_update_booking_status_rejects_invalid_transition(
    client,
    test_sessionmaker,
):
    booking_id = make_booking_with_status(test_sessionmaker, "held")

    response = client.patch(
        f"/bookings/{booking_id}/status",
        json={"status": "completed"},
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 400


@pytest.mark.parametrize("requested_status", ["held", "confirmed", "cancelled"])
def test_update_booking_status_rejects_unsupported_status(
    client,
    test_sessionmaker,
    requested_status,
):
    booking_id = make_booking_with_status(test_sessionmaker, "confirmed")

    response = client.patch(
        f"/bookings/{booking_id}/status",
        json={"status": requested_status},
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 422


def test_cancel_held_booking_returns_zero_and_creates_no_ledger_entry(
    client,
    test_sessionmaker,
):
    booking_id = make_cancellable_booking(
        test_sessionmaker, "held", "2026-12-02 09:00:00"
    )

    response = client.post(
        f"/bookings/{booking_id}/cancel",
        headers=authorization_header(user_id=5, role="passenger"),
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": booking_id,
        "status": "cancelled",
        "refund_inr": 0,
    }
    with test_sessionmaker() as db:
        assert db.scalars(
            select(models.Ledger).where(
                models.Ledger.booking_id == booking_id
            )
        ).all() == []


@pytest.mark.parametrize(
    ("departure_at", "expected_refund"),
    [
        ("2026-12-02 09:00:00", 900),  # 24 hours
        ("2026-12-02 08:59:00", 500),  # 23 hours 59 minutes
        ("2026-12-01 21:00:00", 500),  # 12 hours
        ("2026-12-01 20:59:00", 0),    # 11 hours 59 minutes
    ],
)
def test_cancel_confirmed_booking_calculates_refund_from_desk_time(
    client,
    test_sessionmaker,
    departure_at,
    expected_refund,
):
    booking_id = make_cancellable_booking(
        test_sessionmaker, "confirmed", departure_at
    )

    response = client.post(
        f"/bookings/{booking_id}/cancel",
        headers=authorization_header(user_id=5, role="passenger"),
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": booking_id,
        "status": "cancelled",
        "refund_inr": expected_refund,
    }
    with test_sessionmaker() as db:
        refunds = db.scalars(
            select(models.Ledger).where(
                models.Ledger.booking_id == booking_id,
                models.Ledger.entry_type == "refund",
            )
        ).all()
        if expected_refund > 0:
            assert len(refunds) == 1
            assert refunds[0].amount_inr == expected_refund
        else:
            assert refunds == []


def test_cancel_booking_returns_404_when_missing(client):
    response = client.post(
        "/bookings/999999/cancel",
        headers=authorization_header(user_id=5, role="passenger"),
    )

    assert response.status_code == 404


def test_cancel_booking_requires_authentication(
    client,
    test_sessionmaker,
):
    booking_id = make_cancellable_booking(
        test_sessionmaker, "held", "2026-12-02 09:00:00"
    )

    response = client.post(f"/bookings/{booking_id}/cancel")

    assert response.status_code == 401


def test_cancel_booking_forbids_another_passenger(
    client,
    test_sessionmaker,
):
    booking_id = make_cancellable_booking(
        test_sessionmaker,
        "held",
        "2026-12-02 09:00:00",
        passenger_id=6,
    )

    response = client.post(
        f"/bookings/{booking_id}/cancel",
        headers=authorization_header(user_id=5, role="passenger"),
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("user_id", "role"),
    [(1, "operator"), (3, "conductor")],
)
def test_cancel_booking_forbids_non_passenger_roles(
    client,
    test_sessionmaker,
    user_id,
    role,
):
    booking_id = make_cancellable_booking(
        test_sessionmaker, "held", "2026-12-02 09:00:00"
    )

    response = client.post(
        f"/bookings/{booking_id}/cancel",
        headers=authorization_header(user_id=user_id, role=role),
    )

    assert response.status_code == 403


def test_cancel_booking_rejects_status_other_than_held_or_confirmed(
    client,
    test_sessionmaker,
):
    booking_id = make_cancellable_booking(
        test_sessionmaker, "boarded", "2026-12-02 09:00:00"
    )

    response = client.post(
        f"/bookings/{booking_id}/cancel",
        headers=authorization_header(user_id=5, role="passenger"),
    )

    assert response.status_code == 400


def test_cancel_already_cancelled_booking_does_not_add_refund(
    client,
    test_sessionmaker,
):
    booking_id = make_cancellable_booking(
        test_sessionmaker, "cancelled", "2026-12-02 09:00:00"
    )
    with test_sessionmaker() as db:
        db.add(
            models.Ledger(
                booking_id=booking_id,
                entry_type="refund",
                amount_inr=500,
            )
        )
        db.commit()

    response = client.post(
        f"/bookings/{booking_id}/cancel",
        headers=authorization_header(user_id=5, role="passenger"),
    )

    assert response.status_code == 400
    with test_sessionmaker() as db:
        refunds = db.scalars(
            select(models.Ledger).where(
                models.Ledger.booking_id == booking_id,
                models.Ledger.entry_type == "refund",
            )
        ).all()
        assert len(refunds) == 1
        assert refunds[0].amount_inr == 500


@pytest.mark.parametrize(
    ("user_id", "role"),
    [(5, "passenger"), (3, "conductor")],
)
def test_operator_summary_forbids_non_operators(client, user_id, role):
    response = client.get(
        "/operator/summary",
        headers=authorization_header(user_id=user_id, role=role),
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "headers",
    [None, {"Authorization": "Bearer invalid"}],
)
def test_operator_summary_requires_authentication(client, headers):
    response = client.get("/operator/summary", headers=headers or {})

    assert response.status_code == 401


def test_operator_summary_matches_w16_seed_checkpoint(client):
    response = client.get(
        "/operator/summary",
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    assert response.json() == {
        "revenue_inr": 182705,
        "bookings_by_status": {
            "confirmed": 62,
            "cancelled": 18,
            "held": 14,
            "completed": 16,
        },
        "busiest_route": "Goa to Mumbai",
        "busiest_route_seats": 38,
    }


def test_operator_summary_calculates_revenue_as_charges_minus_refunds(
    client,
    test_sessionmaker,
):
    with test_sessionmaker() as db:
        booking_id = db.scalar(
            select(models.Booking.id).order_by(models.Booking.id)
        )
        baseline_revenue = sum(
            entry.amount_inr if entry.entry_type == "charge" else -entry.amount_inr
            for entry in db.scalars(select(models.Ledger)).all()
        )
        db.add_all(
            [
                models.Ledger(
                    booking_id=booking_id,
                    entry_type="charge",
                    amount_inr=1000,
                ),
                models.Ledger(
                    booking_id=booking_id,
                    entry_type="refund",
                    amount_inr=150,
                ),
            ]
        )
        db.commit()

    response = client.get(
        "/operator/summary",
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    assert response.json()["revenue_inr"] == baseline_revenue + 850


def test_operator_summary_sums_active_seats_and_breaks_ties_by_route_id(
    client,
    test_sessionmaker,
):
    target_seats = sum(
        booking["seats"]
        for booking in seed_data.build()["bookings"]
        if booking["status"] != "cancelled"
    ) + 1

    with test_sessionmaker() as db:
        db.add_all(
            [
                models.Route(
                    id=100,
                    origin="Tie Lower",
                    destination="Destination",
                    distance_km=100,
                ),
                models.Route(
                    id=101,
                    origin="Tie Higher",
                    destination="Destination",
                    distance_km=100,
                ),
            ]
        )
        db.add_all(
            [
                models.Trip(
                    id=1001,
                    route_id=100,
                    operator="Test Operator",
                    departure_at=seed_data.DESK_NOW,
                    bus_type="AC Seater",
                    fare_inr=100,
                    total_seats=40,
                ),
                models.Trip(
                    id=1002,
                    route_id=100,
                    operator="Test Operator",
                    departure_at=seed_data.DESK_NOW,
                    bus_type="AC Seater",
                    fare_inr=100,
                    total_seats=40,
                ),
                models.Trip(
                    id=1003,
                    route_id=101,
                    operator="Test Operator",
                    departure_at=seed_data.DESK_NOW,
                    bus_type="AC Seater",
                    fare_inr=100,
                    total_seats=40,
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                models.Booking(
                    trip_id=1001,
                    passenger_id=5,
                    seats=target_seats // 2,
                    amount_inr=100,
                    status="confirmed",
                    created_at=seed_data.DESK_NOW,
                ),
                models.Booking(
                    trip_id=1002,
                    passenger_id=5,
                    seats=target_seats - target_seats // 2,
                    amount_inr=100,
                    status="held",
                    created_at=seed_data.DESK_NOW,
                ),
                models.Booking(
                    trip_id=1003,
                    passenger_id=5,
                    seats=target_seats,
                    amount_inr=100,
                    status="confirmed",
                    created_at=seed_data.DESK_NOW,
                ),
                models.Booking(
                    trip_id=1001,
                    passenger_id=5,
                    seats=target_seats * 10,
                    amount_inr=100,
                    status="cancelled",
                    created_at=seed_data.DESK_NOW,
                ),
            ]
        )
        db.commit()

    response = client.get(
        "/operator/summary",
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    assert response.json()["busiest_route"] == "Tie Lower to Destination"
    assert response.json()["busiest_route_seats"] == target_seats


def test_operator_summary_empty_bookings_uses_empty_route_values(
    client,
    test_sessionmaker,
):
    with test_sessionmaker() as db:
        db.query(models.Ledger).delete()
        db.query(models.Booking).delete()
        db.commit()

    response = client.get(
        "/operator/summary",
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    assert response.json() == {
        "revenue_inr": 0,
        "bookings_by_status": {},
        "busiest_route": "",
        "busiest_route_seats": 0,
    }


@pytest.mark.parametrize(
    "headers",
    [None, {"Authorization": "Bearer invalid"}],
)
def test_release_stale_holds_requires_authentication(client, headers):
    response = client.post(
        "/operator/release-stale-holds",
        headers=headers or {},
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("user_id", "role"),
    [(5, "passenger"), (3, "conductor")],
)
def test_release_stale_holds_forbids_non_operators(
    client,
    user_id,
    role,
):
    response = client.post(
        "/operator/release-stale-holds",
        headers=authorization_header(user_id=user_id, role=role),
    )

    assert response.status_code == 403


def test_release_stale_holds_matches_w17_first_call_checkpoint(client):
    response = client.post(
        "/operator/release-stale-holds",
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    assert response.json() == {
        "released": 12,
        "booking_ids": [8, 11, 14, 25, 28, 58, 63, 78, 104, 105, 106, 107],
    }


def test_release_stale_holds_repeat_call_returns_empty_result(client):
    headers = authorization_header(user_id=1, role="operator")

    first_response = client.post(
        "/operator/release-stale-holds",
        headers=headers,
    )
    second_response = client.post(
        "/operator/release-stale-holds",
        headers=headers,
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert second_response.json() == {
        "released": 0,
        "booking_ids": [],
    }


def test_release_stale_holds_does_not_create_ledger_entries(
    client,
    test_sessionmaker,
):
    with test_sessionmaker() as db:
        ledger_before = [
            (entry.id, entry.booking_id, entry.entry_type, entry.amount_inr)
            for entry in db.scalars(
                select(models.Ledger).order_by(models.Ledger.id)
            ).all()
        ]

    response = client.post(
        "/operator/release-stale-holds",
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    with test_sessionmaker() as db:
        ledger_after = [
            (entry.id, entry.booking_id, entry.entry_type, entry.amount_inr)
            for entry in db.scalars(
                select(models.Ledger).order_by(models.Ledger.id)
            ).all()
        ]
    assert ledger_after == ledger_before


def test_release_stale_holds_uses_strict_cutoff_and_only_held_status(
    client,
    test_sessionmaker,
):
    stale_held_id = make_booking_with_status(test_sessionmaker, "held")
    at_cutoff_held_id = make_booking_with_status(test_sessionmaker, "held")
    newer_held_id = make_booking_with_status(test_sessionmaker, "held")
    stale_confirmed_id = make_booking_with_status(test_sessionmaker, "confirmed")

    with test_sessionmaker() as db:
        db.query(models.Booking).filter(
            models.Booking.status == "held",
            models.Booking.created_at < "2026-12-01 08:45:00",
        ).update(
            {models.Booking.created_at: "2026-12-01 08:45:00"},
            synchronize_session=False,
        )
        db.get(models.Booking, stale_held_id).created_at = (
            "2026-12-01 08:44:59"
        )
        db.get(models.Booking, at_cutoff_held_id).created_at = (
            "2026-12-01 08:45:00"
        )
        db.get(models.Booking, newer_held_id).created_at = (
            "2026-12-01 08:45:01"
        )
        db.get(models.Booking, stale_confirmed_id).created_at = (
            "2026-12-01 08:44:00"
        )
        db.commit()

    response = client.post(
        "/operator/release-stale-holds",
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    assert response.json() == {
        "released": 1,
        "booking_ids": [stale_held_id],
    }
    with test_sessionmaker() as db:
        assert db.get(models.Booking, stale_held_id).status == "cancelled"
        assert db.get(models.Booking, at_cutoff_held_id).status == "held"
        assert db.get(models.Booking, newer_held_id).status == "held"
        assert db.get(models.Booking, stale_confirmed_id).status == "confirmed"


def test_create_booking_returns_201_and_uses_fixed_desk_time(client):
    response = client.post(
        "/bookings",
        json={"trip_id": 50, "seats": 2},
        headers=authorization_header(),
    )

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "id",
        "trip_id",
        "passenger_id",
        "seats",
        "amount_inr",
        "status",
        "created_at",
    }
    assert body["trip_id"] == 50
    assert body["passenger_id"] == 5
    assert body["seats"] == 2
    assert body["amount_inr"] == 2 * seed_data.build()["trips"][49]["fare_inr"]
    assert body["status"] == "held"
    assert body["created_at"] == "2026-12-01 09:00:00"


def test_create_booking_appends_notification_in_background(client, tmp_path):
    response = client.post(
        "/bookings",
        json={"trip_id": 50, "seats": 1},
        headers=authorization_header(),
    )

    assert response.status_code == 201
    notification_lines = (tmp_path / "notifications.log").read_text(
        encoding="utf-8"
    ).splitlines()
    assert notification_lines
    assert notification_lines[0].startswith(
        f"booking {response.json()['id']}:"
    )


@pytest.mark.parametrize("headers", [None, {"Authorization": "Bearer invalid"}])
def test_create_booking_requires_valid_authentication(client, headers):
    response = client.post(
        "/bookings",
        json={"trip_id": 50, "seats": 1},
        headers=headers or {},
    )

    assert response.status_code == 401


def test_create_booking_rejects_non_passenger_role(client):
    response = client.post(
        "/bookings",
        json={"trip_id": 50, "seats": 1},
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 403


@pytest.mark.parametrize("seats", [0, 7])
def test_create_booking_rejects_seat_counts_outside_schema_range(
    client,
    seats,
):
    response = client.post(
        "/bookings",
        json={"trip_id": 50, "seats": seats},
        headers=authorization_header(),
    )

    assert response.status_code == 422


def test_create_booking_rejects_unknown_trip(client):
    response = client.post(
        "/bookings",
        json={"trip_id": 999, "seats": 1},
        headers=authorization_header(),
    )

    assert response.status_code == 404


def test_create_booking_rejects_departed_trip(client):
    response = client.post(
        "/bookings",
        json={"trip_id": 1, "seats": 1},
        headers=authorization_header(),
    )

    assert response.status_code == 400


def test_create_booking_reports_remaining_seats_when_capacity_is_insufficient(
    client,
    test_sessionmaker,
):
    with test_sessionmaker() as db:
        trip = db.get(models.Trip, 50)
        assert trip is not None
        db.add(
            models.Booking(
                trip_id=trip.id,
                passenger_id=5,
                seats=trip.total_seats - 1,
                amount_inr=(trip.total_seats - 1) * trip.fare_inr,
                status="confirmed",
                created_at=seed_data.DESK_NOW,
            )
        )
        db.commit()

    response = client.post(
        "/bookings",
        json={"trip_id": 50, "seats": 2},
        headers=authorization_header(),
    )

    assert response.status_code == 400
    assert "1 seats remain" in response.json()["detail"]


def test_cancelled_booking_seats_do_not_reduce_availability(
    client,
    test_sessionmaker,
):
    with test_sessionmaker() as db:
        trip = db.get(models.Trip, 50)
        assert trip is not None
        db.add(
            models.Booking(
                trip_id=trip.id,
                passenger_id=5,
                seats=trip.total_seats,
                amount_inr=trip.total_seats * trip.fare_inr,
                status="cancelled",
                created_at=seed_data.DESK_NOW,
            )
        )
        db.commit()

    response = client.post(
        "/bookings",
        json={"trip_id": 50, "seats": 1},
        headers=authorization_header(),
    )

    assert response.status_code == 201
    assert response.json()["seats"] == 1


def test_get_bookings_passenger_sees_only_own_bookings(
    client,
    test_sessionmaker,
):
    with test_sessionmaker() as db:
        expected_ids = [
            booking.id
            for booking in db.scalars(
                select(models.Booking)
                .where(models.Booking.passenger_id == 5)
                .order_by(models.Booking.id.asc())
            ).all()
        ]

    response = client.get(
        "/bookings",
        headers=authorization_header(user_id=5, role="passenger"),
    )

    assert response.status_code == 200
    body = response.json()
    assert [booking["id"] for booking in body] == expected_ids
    assert all(booking["passenger_id"] == 5 for booking in body)


def test_get_bookings_operator_sees_all_bookings(
    client,
    test_sessionmaker,
):
    with test_sessionmaker() as db:
        expected_ids = [
            booking.id
            for booking in db.scalars(
                select(models.Booking).order_by(models.Booking.id.asc())
            ).all()
        ]

    response = client.get(
        "/bookings",
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    assert [booking["id"] for booking in response.json()] == expected_ids


def test_get_bookings_conductor_is_forbidden(client):
    response = client.get(
        "/bookings",
        headers=authorization_header(user_id=3, role="conductor"),
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "headers",
    [None, {"Authorization": "Bearer invalid"}],
)
def test_get_bookings_requires_valid_authentication(client, headers):
    response = client.get("/bookings", headers=headers or {})

    assert response.status_code == 401


def test_get_bookings_returns_only_booking_response_fields(client):
    expected_fields = {
        "id",
        "trip_id",
        "passenger_id",
        "seats",
        "amount_inr",
        "status",
    }

    response = client.get(
        "/bookings",
        headers=authorization_header(user_id=1, role="operator"),
    )

    assert response.status_code == 200
    assert response.json()
    assert all(set(booking) == expected_fields for booking in response.json())
