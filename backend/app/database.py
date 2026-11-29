import os

from sqlalchemy import create_engine, make_url
from sqlalchemy.orm import sessionmaker


url = make_url(os.environ["DATABASE_URL"])
if url.drivername in {"postgresql", "postgres"}:
    url = url.set(drivername="postgresql+psycopg")
engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)
