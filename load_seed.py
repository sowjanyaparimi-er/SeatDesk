
import bcrypt

import seed_data
from db import Base, SessionLocal, engine
import models


def load():
    # Recreate all database tables.
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    # Get the deterministic seed data.
    data = seed_data.build()

    db = SessionLocal()

    try:
        # 1. Insert users with bcrypt-hashed passwords.
        password = data["demo_password"].encode("utf-8")
        password_hash = bcrypt.hashpw(
            password, bcrypt.gensalt()
        ).decode("utf-8")

        users = [
            models.User(
                **user,
                password_hash=password_hash
            )
            for user in data["users"]
        ]
        db.add_all(users)
        db.commit()

        # 2. Insert routes.
        routes = [
            models.Route(**route)
            for route in data["routes"]
        ]
        db.add_all(routes)
        db.commit()

        # 3. Insert trips.
        trips = [
            models.Trip(**trip)
            for trip in data["trips"]
        ]
        db.add_all(trips)
        db.commit()

        # 4. Insert bookings.
        bookings = [
            models.Booking(**booking)
            for booking in data["bookings"]
        ]
        db.add_all(bookings)
        db.commit()

        # 5. Insert ledger entries.
        ledger_entries = [
            models.Ledger(**entry)
            for entry in data["ledger"]
        ]
        db.add_all(ledger_entries)
        db.commit()

        print(
            f"loaded: users={len(users)} "
            f"routes={len(routes)} "
            f"trips={len(trips)} "
            f"bookings={len(bookings)} "
            f"ledger={len(ledger_entries)}"
        )

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


if __name__ == "__main__":
    load()
