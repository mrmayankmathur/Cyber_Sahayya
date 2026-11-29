import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.database import SessionLocal
from app.models import ApplicationStatus, DemoSession
from app.storage import Consent, FieldValue, create_session, hash_secret, purge_expired


def sweep() -> None:
    with SessionLocal.begin() as db:
        purge_expired(db)


async def periodic_sweep() -> None:
    while True:
        await asyncio.sleep(60)
        try:
            await run_in_threadpool(sweep)
        except SQLAlchemyError:
            logging.getLogger(__name__).exception("Could not purge expired sessions")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(sweep)
    task = asyncio.create_task(periodic_sweep())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Nagrik Saathi", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


class SessionCreated(BaseModel):
    session_id: UUID
    secret: str
    expires_at: datetime


class SessionState(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    session_id: UUID
    locale: str | None
    service_id: str | None
    jurisdiction_id: str | None
    config_hash: str | None
    status: ApplicationStatus
    revision: int
    fields: dict[str, FieldValue]
    pending_context: dict[str, str | None]
    consents: dict[str, Consent]
    expires_at: datetime


def current_session(db: Session, credentials: HTTPAuthorizationCredentials | None) -> DemoSession:
    if credentials:
        session = db.scalar(select(DemoSession).where(
            DemoSession.token_hash == hash_secret(credentials.credentials),
            DemoSession.expires_at > func.statement_timestamp(),
        ))
        if session is not None:
            return session
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="A current session secret is required",
        headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
    )


@app.post("/sessions", status_code=201)
def start_session(response: Response) -> SessionCreated:
    response.headers["Cache-Control"] = "no-store"
    with SessionLocal.begin() as db:
        session, secret = create_session(db)
        return SessionCreated(session_id=session.session_id, secret=secret, expires_at=session.expires_at)


@app.get("/sessions/current")
def read_session(response: Response, credentials: Credentials) -> SessionState:
    response.headers["Cache-Control"] = "no-store"
    with SessionLocal() as db:
        return SessionState.model_validate(current_session(db, credentials))


@app.delete("/sessions/current", status_code=204)
def delete_session(credentials: Credentials) -> Response:
    with SessionLocal.begin() as db:
        db.delete(current_session(db, credentials))
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
