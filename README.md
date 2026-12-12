# SeatDesk – Secured Intercity Bus Seat-Booking Desk

## 1. Run

### Prerequisites
- Python 3.11 or later
- Git
- A web browser

### Setup

Open PowerShell in the project root directory.

Create and activate a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
python -m pip install -r requirements-dev.txt
```

Create the environment file:

```powershell
Copy-Item .env.example .env
```

Load the seed data:

```powershell
python load_seed.py
```

Expected output:

```text
loaded: users=20 routes=10 trips=50 bookings=110 ledger=102
```

**Important:** Running `load_seed.py` drops and recreates all database tables before loading the seed data. Existing database records will be erased.

### Start the backend

In the project root, run:

```powershell
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

The API will be available at:

```text
http://127.0.0.1:8000
```

### Start the frontend

Open a second PowerShell terminal in the project root and run:

```powershell
python -m http.server 5500 --directory web
```

Open the application in your browser:

```text
http://localhost:5500
```

Keep both servers running while using the application.

## 2. Configuration

SeatDesk loads configuration from `.env` using `python-dotenv`.

| Variable | Default / Example | Description |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./seatdesk.db` | Database connection URL |
| `JWT_SECRET` | Replace with a secure random secret | Secret used for JWT authentication |
| `JWT_EXPIRE_MINUTES` | `60` | JWT token expiration time in minutes |
| `LLM_MODE` | `mock` | Selects the language-model mode |
| `GEMINI_API_KEY` | Empty | API key when an external Gemini integration is configured |

The supplied `.env.example` contains placeholder configuration values. Replace the JWT secret with a secure value for local use.

The default database is SQLite. The application uses SQLAlchemy for database access.

The frontend is served from `http://localhost:5500`, and the backend runs at `http://127.0.0.1:8000`.

CORS is configured to allow the frontend origin:

```text
http://localhost:5500
```

The backend uses Bearer JWT authentication for protected endpoints.

## 3. Endpoint Table

Base URL: `http://127.0.0.1:8000`

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Checks API health |
| POST | `/auth/register` | Registers a new passenger |
| POST | `/auth/login` | Authenticates a user and returns a JWT |
| GET | `/auth/me` | Returns the authenticated user's details |
| GET | `/trips` | Searches and filters available trips |
| POST | `/ai/search` | Searches trips using natural-language query parsing |
| GET | `/advisories/search` | Searches travel advisories using cosine similarity |
| GET | `/trips/{trip_id}` | Retrieves trip details |
| GET | `/routes/{route_id}/timetable` | Retrieves a route timetable |
| POST | `/bookings` | Creates a seat hold for a passenger |
| GET | `/bookings` | Retrieves bookings according to the authenticated user's role |
| POST | `/bookings/{booking_id}/pay` | Confirms a held booking and records a payment ledger entry |
| PATCH | `/bookings/{booking_id}/status` | Updates booking status |
| POST | `/bookings/{booking_id}/cancel` | Cancels an eligible booking and processes applicable refunds |
| GET | `/operator/summary` | Retrieves operator booking and revenue summaries |
| POST | `/operator/release-stale-holds` | Releases expired seat holds |

Protected endpoints require a valid Bearer JWT token. Passenger and operator permissions are enforced by the backend according to the endpoint's access rules.

Payment is simulated locally; no external payment gateway is integrated.

## 4. Algorithms

| Algorithm | Purpose | Time Complexity |
|---|---|---|
| `merge_sorted` | Merges two sorted lists | O(n + m) |
| `cosine_similarity` | Calculates similarity between two vectors | O(d) |
| `second_highest_fare` | Finds the second-highest distinct fare | O(n) |
| `duplicate_bookings` | Identifies duplicate passenger-trip combinations | O(n + k log k) |
| `pairs_for_budget_nested` | Finds fare pairs using nested loops | O(n²) |
| `pairs_for_budget_hashed` | Finds fare pairs using a hash map | Expected O(n + p log p) |

Where:
- `n` = number of input elements.
- `m` = number of elements in the second list.
- `d` = vector dimension.
- `k` = number of distinct passenger-trip combinations.
- `p` = number of matching pairs.

### Nested-loop and hash-map comparison

The nested-loop approach checks every possible pair of fares.

The hash-map approach stores previously encountered fares and looks up the required complement.

For 50 input fares:
- Nested-loop approach: 1,225 pair comparisons.
- Hash-map approach: 50 complement lookups.

The hash-map approach reduces the number of lookup operations for this example. Its implementation also sorts the resulting pairs, which contributes to its overall complexity.

## 5. Verification Log

### Seed verification

The seed-loading script completed successfully with the expected record counts:

| Table | Records |
|---|---:|
| Users | 20 |
| Routes | 10 |
| Trips | 50 |
| Bookings | 110 |
| Ledger | 102 |

### Database and report verification

- R2: AC Seater – INR 67,750; AC Sleeper – INR 70,000.
- R3: Identified 4 trips without bookings (trip IDs: 13, 17, 20, 50) out of 50 trips. The remaining 46 trips have bookings. Used a LEFT JOIN and HAVING condition.
- R4: Identified 12 held bookings from the seeded dataset. Booking IDs: 8, 11, 14, 25, 28, 58, 63, 78, 104, 105, 106, 107.
- R5: 90 charge entries totalling INR 195,670 and 12 refund entries totalling INR 12,965.

### Automated tests

The full automated test suite completed with:

```text
152 passed, 1 warning
```

The warning was a Starlette deprecation warning related to the test client dependency.

### Manual frontend verification

The following application flows were manually checked:

- Initial trip listing.
- Trip search using origin, destination, and maximum fare.
- Validation of an invalid maximum fare.
- Passenger login.
- Booking creation and confirmation popup.
- Booking attempt while signed out.
- Empty search results.
- Backend-unavailable error handling.
- Registration success feedback.
- Logout and clearing login and registration form fields.

The application uses a local mock assistant by default and does not require a hosted language model for the mock workflow.