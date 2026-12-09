from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings


def make_engine(url: str | None = None):
    from app.db.base import schema_name

    target = url or get_settings().database_url
    if not target:
        raise RuntimeError("DATABASE_URL is not set")
    return create_engine(
        target,
        future=True,
        pool_pre_ping=True,
        connect_args={"options": f"-csearch_path={schema_name()}"},
    )


def make_session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)
