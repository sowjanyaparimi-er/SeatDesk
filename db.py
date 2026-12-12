
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# Load environment variables from .env, if available.
load_dotenv()

# Use the configured database URL or SQLite by default.
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./seatdesk.db"
)

# SQLite needs this option when used with FastAPI.
connect_args = (
    {"check_same_thread": False}
    if DATABASE_URL.startswith("sqlite")
    else {}
)

# Create the database engine.
engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args
)

# Create a reusable database session factory.
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

# Base class for all database models.
class Base(DeclarativeBase):
    pass


# Provide a database session to API requests.
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
