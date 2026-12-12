
from pydantic import BaseModel, Field, field_validator
from typing import Literal


# User registration
class RegisterRequest(BaseModel):
    email: str
    password: str = Field(min_length=8)

    @field_validator("password")
    @classmethod
    def password_must_fit_in_72_bytes(cls, password: str) -> str:
        if len(password.encode("utf-8")) > 72:
            raise ValueError("Password cannot exceed 72 UTF-8 bytes")
        return password
    full_name: str = Field(min_length=1, max_length=100)


# User login
class LoginRequest(BaseModel):
    email: str
    password: str


# Safe user information returned by the API
class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    role: str


# Login response
class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# Trip search filters
class TripQuery(BaseModel):
    origin: str | None = None
    destination: str | None = None
    max_fare_inr: int | None = None
    bus_type: str | None = None


class AISearchRequest(BaseModel):
    query: str


# Booking request
class BookingCreate(BaseModel):
    trip_id: int
    seats: int = Field(ge=1, le=6)


# Booking response
class BookingResponse(BaseModel):
    id: int
    trip_id: int
    passenger_id: int
    seats: int
    amount_inr: int
    status: str


class BookingStatusUpdate(BaseModel):
    status: Literal["boarded", "completed"]
