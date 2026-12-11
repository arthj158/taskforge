from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from taskforge.config import settings


class Base(DeclarativeBase):
    pass


connect_args = {}
if settings.database_schema:
    schema = settings.database_schema
    if not schema.replace("_", "").isalnum():
        raise ValueError("DATABASE_SCHEMA must contain only letters, numbers, and underscores")
    connect_args["options"] = f"-csearch_path={schema}"

engine = create_engine(
    settings.sqlalchemy_database_url,
    pool_pre_ping=True,
    connect_args=connect_args,
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_session() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session


def create_tables() -> None:
    from taskforge import models  # noqa: F401 - register mapped classes

    if settings.database_schema and engine.dialect.name == "postgresql":
        from sqlalchemy import text

        with engine.begin() as connection:
            connection.execute(
                text(f'CREATE SCHEMA IF NOT EXISTS "{settings.database_schema}"')
            )
    Base.metadata.create_all(bind=engine)

