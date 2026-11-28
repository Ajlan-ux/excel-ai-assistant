from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from starlette.requests import Request

from .config import settings


class Base(DeclarativeBase):
    pass


database_url = settings.database_url
if database_url.startswith("sqlite:///./"):
    database_path = Path(__file__).resolve().parents[3] / database_url.removeprefix("sqlite:///./")
    database_url = f"sqlite:///{database_path.as_posix()}"
elif database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
elif database_url.startswith("postgresql://"):
    database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)

connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db(request: Request):
    db = SessionLocal()
    db.info["user_id"] = getattr(request.state, "user_id", None)
    db.info["auth_mode"] = settings.auth_mode
    try:
        yield db
    finally:
        db.close()
