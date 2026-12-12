
import logging
import time
from datetime import datetime, timedelta

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session
from fastapi.middleware.cors import CORSMiddleware
import jwt
from advisories import ADVISORIES
from algo import cosine_similarity, merge_sorted
from llm_client import extract_trip_query
from mock_llm import mock_embed

from db import Base, engine, get_db

# Import models so SQLAlchemy registers all database tables.
import models
from schemas import (
    AISearchRequest,
    BookingResponse,
    BookingCreate,
    BookingStatusUpdate,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


logging.basicConfig(
    filename="notifications.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

app = FastAPI(
    title="SeatDesk API",
    description="Secured intercity bus seat-booking desk",
    version="1.0.0"
)

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> models.User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized

    try:
        payload = decode_access_token(credentials.credentials)
    except jwt.PyJWTError:
        raise unauthorized

    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject.isdecimal():
        raise unauthorized

    user = db.get(models.User, int(subject))
    if user is None:
        raise unauthorized

    return user

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5500"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


@app.middleware("http")
async def process_time_middleware(request: Request, call_next):
    start_time = time.perf_counter()

    response = await call_next(request)

    elapsed = time.perf_counter() - start_time
    response.headers["X-Process-Time"] = str(elapsed)

    logging.info(
        "%s %s %s %.6f seconds",
        request.method,
        request.url.path,
        response.status_code,
        elapsed
    )

    return response


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post(
    "/auth/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    details: RegisterRequest,
    db: Session = Depends(get_db),
):
    existing_user = db.scalar(
        select(models.User).where(models.User.email == details.email)
    )
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    user = models.User(
        email=details.email,
        password_hash=hash_password(details.password),
        full_name=details.full_name,
        role="passenger",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
    )


@app.post("/auth/login", response_model=TokenResponse)
def login(
    credentials: LoginRequest,
    db: Session = Depends(get_db),
):
    user = db.scalar(
        select(models.User).where(models.User.email == credentials.email)
    )
    if user is None or not verify_password(
        credentials.password, user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Wrong email or password",
        )

    return TokenResponse(
        access_token=create_access_token(user.id, user.role),
        user=UserResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role,
        ),
    )


@app.get("/auth/me", response_model=UserResponse)
def get_me(current_user: models.User = Depends(get_current_user)):
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        full_name=current_user.full_name,
        role=current_user.role,
    )


DESK_NOW = "2026-12-01 09:00:00"
NOTIFICATIONS_LOG = "notifications.log"


def _trip_item(db: Session, trip: models.Trip) -> dict:
    occupied_seats = db.scalar(
        select(func.coalesce(func.sum(models.Booking.seats), 0)).where(
            models.Booking.trip_id == trip.id,
            models.Booking.status != "cancelled",
        )
    )

    return {
        "id": trip.id,
        "origin": trip.route.origin,
        "destination": trip.route.destination,
        "operator": trip.operator,
        "departure_at": trip.departure_at,
        "bus_type": trip.bus_type,
        "fare_inr": trip.fare_inr,
        "seats_left": max(0, trip.total_seats - occupied_seats),
    }


def _trip_search_query(
    origin: str | None = None,
    destination: str | None = None,
    max_fare: int | None = None,
    bus_type: str | None = None,
):
    query = (
        select(models.Trip)
        .join(models.Trip.route)
        .where(models.Trip.departure_at >= DESK_NOW)
    )

    if origin is not None:
        query = query.where(func.lower(models.Route.origin) == origin.lower())
    if destination is not None:
        query = query.where(
            func.lower(models.Route.destination) == destination.lower()
        )
    if bus_type is not None:
        query = query.where(
            func.lower(models.Trip.bus_type) == bus_type.lower()
        )
    if max_fare is not None:
        query = query.where(models.Trip.fare_inr <= max_fare)

    return query


@app.get("/trips")
def list_trips(
    origin: str | None = None,
    destination: str | None = None,
    max_fare: int | None = Query(default=None, gt=0),
    bus_type: str | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    query = _trip_search_query(origin, destination, max_fare, bus_type)

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    trips = db.scalars(
        query.order_by(models.Trip.id.asc())
        .offset((page - 1) * limit)
        .limit(limit)
    ).all()

    return {
        "items": [_trip_item(db, trip) for trip in trips],
        "total": total,
        "page": page,
        "limit": limit,
    }


@app.post("/ai/search")
def ai_search(
    details: AISearchRequest,
    db: Session = Depends(get_db),
):
    try:
        parsed = extract_trip_query(details.query)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to parse trip search query",
        ) from exc

    query = _trip_search_query(
        origin=parsed.origin,
        destination=parsed.destination,
        max_fare=parsed.max_fare_inr,
        bus_type=parsed.bus_type,
    )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    trips = db.scalars(
        query.order_by(models.Trip.id.asc()).limit(5)
    ).all()

    return {
        "parsed": parsed.model_dump(),
        "total": total,
        "trips": [_trip_item(db, trip) for trip in trips],
    }


@app.get("/advisories/search")
def search_advisories(
    q: str = Query(..., min_length=3),
    top_k: int = Query(default=3, ge=1, le=8),
):
    query_embedding = mock_embed(q)
    scored_advisories = []

    for advisory in ADVISORIES:
        advisory_text = f"{advisory['title']} {advisory['text']}"
        score = cosine_similarity(query_embedding, mock_embed(advisory_text))
        scored_advisories.append(
            {
                "id": advisory["id"],
                "title": advisory["title"],
                "score": score,
            }
        )

    scored_advisories.sort(key=lambda item: (-item["score"], item["id"]))
    return [
        {
            "id": item["id"],
            "title": item["title"],
            "score": round(item["score"], 4),
        }
        for item in scored_advisories[:top_k]
    ]


@app.get("/trips/{trip_id}")
def get_trip(trip_id: int, db: Session = Depends(get_db)):
    trip = db.get(models.Trip, trip_id)
    if trip is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trip not found",
        )
    return _trip_item(db, trip)


@app.get("/routes/{route_id}/timetable")
def get_route_timetable(
    route_id: int,
    operator_a: str,
    operator_b: str,
    db: Session = Depends(get_db),
):
    route = db.get(models.Route, route_id)
    if route is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Route not found",
        )

    def operator_trips(operator: str) -> list[dict]:
        trips = db.scalars(
            select(models.Trip)
            .where(
                models.Trip.route_id == route_id,
                models.Trip.operator == operator,
                models.Trip.departure_at >= DESK_NOW,
            )
            .order_by(models.Trip.departure_at.asc())
        ).all()
        return [
            {
                "trip_id": trip.id,
                "operator": trip.operator,
                "departure_at": trip.departure_at,
            }
            for trip in trips
        ]

    list_a = operator_trips(operator_a)
    list_b = operator_trips(operator_b)
    return merge_sorted(
        list_a,
        list_b,
        key=lambda trip: trip["departure_at"],
    )


def _notify_booking_created(booking_id: int) -> None:
    with open(NOTIFICATIONS_LOG, "a", encoding="utf-8") as log_file:
        log_file.write(f"booking {booking_id}: created\n")


@app.post("/bookings", status_code=status.HTTP_201_CREATED)
def create_booking(
    details: BookingCreate,
    background_tasks: BackgroundTasks,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "passenger":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only passengers can create bookings",
        )

    trip = db.get(models.Trip, details.trip_id)
    if trip is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trip not found",
        )

    if trip.departure_at < DESK_NOW:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot book a trip that has already departed",
        )

    occupied_seats = db.scalar(
        select(func.coalesce(func.sum(models.Booking.seats), 0)).where(
            models.Booking.trip_id == trip.id,
            models.Booking.status != "cancelled",
        )
    )
    seats_left = max(0, trip.total_seats - occupied_seats)
    if details.seats > seats_left:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only {seats_left} seats remain",
        )

    booking = models.Booking(
        trip_id=trip.id,
        passenger_id=current_user.id,
        seats=details.seats,
        amount_inr=details.seats * trip.fare_inr,
        status="held",
        created_at=DESK_NOW,
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)

    background_tasks.add_task(_notify_booking_created, booking.id)

    return {
        "id": booking.id,
        "trip_id": booking.trip_id,
        "passenger_id": booking.passenger_id,
        "seats": booking.seats,
        "amount_inr": booking.amount_inr,
        "status": booking.status,
        "created_at": booking.created_at,
    }


@app.get("/bookings", response_model=list[BookingResponse])
def list_bookings(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role not in {"passenger", "operator"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This role cannot view bookings",
        )

    query = select(models.Booking)
    if current_user.role == "passenger":
        query = query.where(
            models.Booking.passenger_id == current_user.id
        )

    bookings = db.scalars(query.order_by(models.Booking.id.asc())).all()
    return [
        BookingResponse(
            id=booking.id,
            trip_id=booking.trip_id,
            passenger_id=booking.passenger_id,
            seats=booking.seats,
            amount_inr=booking.amount_inr,
            status=booking.status,
        )
        for booking in bookings
    ]


@app.post("/bookings/{booking_id}/pay")
def pay_booking(
    booking_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "passenger":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only passengers can pay for bookings",
        )

    booking = db.get(models.Booking, booking_id)
    if booking is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booking not found",
        )

    if booking.passenger_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only pay for your own bookings",
        )

    if booking.status != "held":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only held bookings can be paid",
        )

    existing_charge = db.scalar(
        select(models.Ledger).where(
            models.Ledger.booking_id == booking.id,
            models.Ledger.entry_type == "charge",
        )
    )
    if existing_charge is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Booking has already been paid",
        )

    try:
        booking.status = "confirmed"
        db.add(
            models.Ledger(
                booking_id=booking.id,
                entry_type="charge",
                amount_inr=booking.amount_inr,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "message": "Payment successful",
        "booking_id": booking.id,
        "amount_inr": booking.amount_inr,
        "status": booking.status,
    }


@app.patch(
    "/bookings/{booking_id}/status",
    response_model=BookingResponse,
)
def update_booking_status(
    booking_id: int,
    details: BookingStatusUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role not in {"operator", "conductor"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only operators and conductors can update booking status",
        )

    booking = db.get(models.Booking, booking_id)
    if booking is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booking not found",
        )

    allowed_next_status = {
        "confirmed": "boarded",
        "boarded": "completed",
    }
    if allowed_next_status.get(booking.status) != details.status:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid booking status transition",
        )

    booking.status = details.status
    db.commit()

    return BookingResponse(
        id=booking.id,
        trip_id=booking.trip_id,
        passenger_id=booking.passenger_id,
        seats=booking.seats,
        amount_inr=booking.amount_inr,
        status=booking.status,
    )


@app.post("/bookings/{booking_id}/cancel")
def cancel_booking(
    booking_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "passenger":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only passengers can cancel bookings",
        )

    booking = db.get(models.Booking, booking_id)
    if booking is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booking not found",
        )

    if booking.passenger_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only cancel your own bookings",
        )

    if booking.status not in {"held", "confirmed"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only held or confirmed bookings can be cancelled",
        )

    refund_inr = 0
    if booking.status == "confirmed":
        desk_now = datetime.strptime(DESK_NOW, "%Y-%m-%d %H:%M:%S")
        departure_at = datetime.strptime(
            booking.trip.departure_at,
            "%Y-%m-%d %H:%M:%S",
        )
        hours_remaining = (departure_at - desk_now).total_seconds() / 3600

        if hours_remaining >= 24:
            refund_inr = booking.amount_inr * 90 // 100
        elif hours_remaining >= 12:
            refund_inr = booking.amount_inr * 50 // 100

    booking.status = "cancelled"
    if refund_inr > 0:
        db.add(
            models.Ledger(
                booking_id=booking.id,
                entry_type="refund",
                amount_inr=refund_inr,
            )
        )
    db.commit()

    return {
        "id": booking.id,
        "status": booking.status,
        "refund_inr": refund_inr,
    }


@app.get("/operator/summary")
def operator_summary(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "operator":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only operators can view the summary",
        )

    revenue_inr = db.scalar(
        select(
            func.coalesce(
                func.sum(
                    case(
                        (
                            models.Ledger.entry_type == "charge",
                            models.Ledger.amount_inr,
                        ),
                        (
                            models.Ledger.entry_type == "refund",
                            -models.Ledger.amount_inr,
                        ),
                        else_=0,
                    )
                ),
                0,
            )
        )
    )

    bookings_by_status = dict(
        db.execute(
            select(
                models.Booking.status,
                func.count(models.Booking.id),
            ).group_by(models.Booking.status)
        ).all()
    )

    busiest_route_row = db.execute(
        select(
            models.Route.id,
            models.Route.origin,
            models.Route.destination,
            func.sum(models.Booking.seats).label("seats_booked"),
        )
        .join(models.Trip, models.Trip.route_id == models.Route.id)
        .join(models.Booking, models.Booking.trip_id == models.Trip.id)
        .where(models.Booking.status != "cancelled")
        .group_by(
            models.Route.id,
            models.Route.origin,
            models.Route.destination,
        )
        .order_by(
            func.sum(models.Booking.seats).desc(),
            models.Route.id.asc(),
        )
        .limit(1)
    ).first()

    return {
        "revenue_inr": revenue_inr,
        "bookings_by_status": bookings_by_status,
        "busiest_route": (
            f"{busiest_route_row.origin} to "
            f"{busiest_route_row.destination}"
            if busiest_route_row is not None
            else ""
        ),
        "busiest_route_seats": (
            busiest_route_row.seats_booked
            if busiest_route_row is not None
            else 0
        ),
    }


@app.post("/operator/release-stale-holds")
def release_stale_holds(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "operator":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only operators can release stale holds",
        )

    cutoff = (
        datetime.strptime(DESK_NOW, "%Y-%m-%d %H:%M:%S")
        - timedelta(minutes=15)
    ).strftime("%Y-%m-%d %H:%M:%S")

    try:
        booking_ids = db.scalars(
            select(models.Booking.id)
            .where(
                models.Booking.status == "held",
                models.Booking.created_at < cutoff,
            )
            .order_by(models.Booking.id.asc())
        ).all()

        if booking_ids:
            db.execute(
                update(models.Booking)
                .where(
                    models.Booking.id.in_(booking_ids),
                    models.Booking.status == "held",
                )
                .values(status="cancelled")
            )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "released": len(booking_ids),
        "booking_ids": booking_ids,
    }
