
import jwt
import pytest
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import main
import models
import security
from db import Base, get_db


TEST_JWT_SECRET = "seatdesk-test-only-secret-key-2026-very-long"


@pytest.fixture
def test_sessionmaker(tmp_path):
    """Create an isolated SQLite database under pytest's temporary path."""
    database_path = tmp_path / "auth-tests.sqlite"
    engine = create_engine(
        f"sqlite:///{database_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    testing_session_local = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
    )

    try:
        Base.metadata.create_all(bind=engine)
        yield testing_session_local
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def client(test_sessionmaker, monkeypatch):
    previous_overrides = main.app.dependency_overrides.copy()

    def override_get_db():
        db = test_sessionmaker()
        try:
            yield db
        finally:
            db.close()

    try:
        monkeypatch.setattr(security, "JWT_SECRET", TEST_JWT_SECRET)
        main.app.dependency_overrides[get_db] = override_get_db

        with TestClient(main.app) as test_client:
            yield test_client
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(previous_overrides)


def registration_payload(**overrides):
    payload = {
        "email": "rider@example.com",
        "password": "password123",
        "full_name": "Test Rider",
    }
    payload.update(overrides)
    return payload


def test_registration_returns_safe_user_and_valid_token(client):
    response = client.post(
        "/auth/register",
        json=registration_payload(),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "rider@example.com"
    assert body["user"]["full_name"] == "Test Rider"
    assert body["user"]["role"] == "passenger"
    assert "password" not in body
    assert "password_hash" not in body
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]

    claims = jwt.decode(
        body["access_token"],
        TEST_JWT_SECRET,
        algorithms=["HS256"],
    )
    assert claims["sub"] == str(body["user"]["id"])
    assert claims["role"] == "passenger"
    assert "iat" in claims
    assert "exp" in claims


def test_registration_persists_a_verified_password_hash(
    client,
    test_sessionmaker,
):
    password = "password123"
    email = "stored-hash@example.com"
    response = client.post(
        "/auth/register",
        json=registration_payload(email=email, password=password),
    )

    assert response.status_code == 201

    with test_sessionmaker() as db:
        user = db.scalar(
            select(models.User).where(models.User.email == email)
        )
        assert user is not None
        assert user.password_hash != password
        assert security.verify_password(password, user.password_hash)


def test_registration_rejects_duplicate_email(client):
    payload = registration_payload()
    first = client.post("/auth/register", json=payload)
    duplicate = client.post(
        "/auth/register",
        json=registration_payload(full_name="Another Rider"),
    )

    assert first.status_code == 201
    assert duplicate.status_code == 400
    assert duplicate.json()["detail"] == "Email already registered"


def test_registration_ignores_attempted_role_escalation(client):
    response = client.post(
        "/auth/register",
        json=registration_payload(role="admin"),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["user"]["role"] == "passenger"

    claims = jwt.decode(
        body["access_token"],
        TEST_JWT_SECRET,
        algorithms=["HS256"],
    )
    assert claims["role"] == "passenger"


@pytest.mark.parametrize(
    "password",
    [
        "12345678",
        "é" * 36,
    ],
)
def test_registration_accepts_password_boundaries(client, password):
    response = client.post(
        "/auth/register",
        json=registration_payload(
            email=f"{len(password.encode('utf-8'))}@example.com",
            password=password,
        ),
    )

    assert response.status_code == 201


def test_registration_rejects_password_over_72_utf8_bytes(client):
    response = client.post(
        "/auth/register",
        json=registration_payload(password="é" * 37),
    )

    assert response.status_code == 422


def test_registration_rejects_password_shorter_than_8_characters(client):
    response = client.post(
        "/auth/register",
        json=registration_payload(password="1234567"),
    )

    assert response.status_code == 422


def test_login_returns_safe_user_and_valid_token(client):
    payload = registration_payload()
    client.post("/auth/register", json=payload)

    response = client.post(
        "/auth/login",
        json={
            "email": payload["email"],
            "password": payload["password"],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["user"]["email"] == payload["email"]
    assert body["user"]["role"] == "passenger"
    assert "password" not in body
    assert "password_hash" not in body
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]

    claims = jwt.decode(
        body["access_token"],
        TEST_JWT_SECRET,
        algorithms=["HS256"],
    )
    assert claims["sub"] == str(body["user"]["id"])
    assert claims["role"] == "passenger"
    assert "iat" in claims
    assert "exp" in claims


def test_login_rejects_wrong_password(client):
    payload = registration_payload()
    client.post("/auth/register", json=payload)

    response = client.post(
        "/auth/login",
        json={
            "email": payload["email"],
            "password": "wrong-password",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Wrong email or password"


def test_login_rejects_unknown_email(client):
    response = client.post(
        "/auth/login",
        json={
            "email": "unknown@example.com",
            "password": "password123",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Wrong email or password"


def test_auth_me_returns_current_user_without_password_hash(client):
    payload = registration_payload()
    registration = client.post("/auth/register", json=payload)
    user = registration.json()["user"]

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {registration.json()['access_token']}"},
    )

    assert response.status_code == 200
    assert response.json() == user
    assert "password_hash" not in response.json()


def test_auth_me_rejects_missing_token(client):
    response = client.get("/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_auth_me_rejects_invalid_token(client):
    response = client.get(
        "/auth/me",
        headers={"Authorization": "Bearer not-a-valid-token"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_auth_me_rejects_expired_token(client):
    expired_token = jwt.encode(
        {
            "sub": "1",
            "role": "passenger",
            "iat": datetime.now(timezone.utc) - timedelta(minutes=2),
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
        TEST_JWT_SECRET,
        algorithm="HS256",
    )

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_auth_me_rejects_token_for_nonexistent_user(client):
    token = security.create_access_token(999999, "passenger")

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_health_and_process_time_header(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert float(response.headers["X-Process-Time"]) >= 0


def test_cors_preflight_allows_configured_origin(client):
    response = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:5500",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == (
        "http://localhost:5500"
    )
    assert response.headers["access-control-allow-credentials"] == "true"
