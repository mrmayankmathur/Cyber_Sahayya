from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.models import DemoSession


ORIGIN = "http://localhost:3000"
CREATE = {"Origin": ORIGIN, "X-CSRF-Token": "create"}


def test_visitors_receive_private_cookie_and_independent_csrf_proof(pg_engine, monkeypatch):
    from app.main import app
    from app.storage import hash_secret

    monkeypatch.setattr("app.main.sweep", lambda: None)
    with TestClient(app, base_url=ORIGIN) as first, TestClient(app, base_url=ORIGIN) as second:
        r1 = first.post("/v1/sessions", headers=CREATE)
        r2 = second.post("/v1/sessions", headers=CREATE)
        assert r1.status_code == r2.status_code == 201
        session, other = r1.json(), r2.json()
        cookie = r1.cookies["nagrik_session"]
        assert session["session_id"] != other["session_id"]
        assert session["csrf_token"] != other["csrf_token"]
        assert set(session) == {"session_id", "revision", "expires_at", "csrf_token"}
        assert cookie not in str(session)
        attributes = r1.headers["set-cookie"].lower()
        assert "httponly" in attributes and "samesite=strict" in attributes and "max-age=7200" in attributes
        assert "domain=" not in attributes
        with pg_engine.connect() as conn:
            digest, created, expires = conn.execute(select(
                DemoSession.token_hash, DemoSession.created_at, DemoSession.expires_at,
            ).where(DemoSession.session_id == UUID(session["session_id"]))).one()
        assert bytes(digest) == hash_secret(cookie)
        assert expires - created == timedelta(hours=2)
        for client, expected in ((first, session), (second, other)):
            state = client.get("/v1/sessions/current").json()
            assert state["session_id"] == expected["session_id"] and state["csrf_token"] == expected["csrf_token"]
            assert "secret" not in state and "token_hash" not in state
        path = "/v1/sessions/current"
        valid = {"Origin": ORIGIN, "X-CSRF-Token": session["csrf_token"]}
        for invalid in ({}, {"X-CSRF-Token": session["csrf_token"]}, {"Origin": ORIGIN},
                        {**valid, "Origin": "https://other.example"}, {**valid, "Sec-Fetch-Site": "cross-site"},
                        {**valid, "X-CSRF-Token": other["csrf_token"]}):
            assert first.request("DELETE", path, headers=invalid, json={"confirm": True}).status_code == 403
        assert first.request("DELETE", path, headers=valid, json={}).status_code == 422
        assert first.request("DELETE", path, headers=valid, json={"confirm": False}).status_code == 409
        assert first.get(path).is_success
        deleted = first.request("DELETE", path, headers=valid, json={"confirm": True})
        assert deleted.status_code == 204 and "Max-Age=0" in deleted.headers["set-cookie"]
        assert not first.cookies and first.get(path).status_code == 401
        assert first.get(path, headers={"Cookie": "nagrik_session=" + cookie}).status_code == 401
        assert second.get(path).is_success
        second_id = UUID(other["session_id"])
        with pg_engine.begin() as conn:
            conn.execute(update(DemoSession).where(DemoSession.session_id == second_id)
                         .values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        assert second.get(path).status_code == 401
        with pg_engine.connect() as conn:
            assert conn.scalar(select(DemoSession.session_id).where(DemoSession.session_id == second_id)) == second_id


def test_hosted_cookie_and_origin_policy(postgres_url, monkeypatch):
    from app.main import app

    origin = "https://citizens.example"
    monkeypatch.setenv("PUBLIC_ORIGIN", origin)
    with TestClient(app, base_url=origin) as client:
        for headers in ({}, CREATE, {"Origin": origin}, {"Origin": "null", "X-CSRF-Token": "create"}):
            assert client.post("/v1/sessions", headers=headers).status_code == 403
        accepted = client.post("/v1/sessions", headers={"Origin": origin, "X-CSRF-Token": "create"})
        assert accepted.status_code == 201 and "secure" in accepted.headers["set-cookie"].lower()
        credential = client.cookies["nagrik_session"]
        assert client.get("/v1/sessions/current", headers={"Origin": "https://elsewhere.example"}).status_code == 403
        client.cookies.clear()
        assert client.get("/v1/sessions/current", headers={"Authorization": "Bearer " + credential}).status_code == 401


def test_exceptions_dont_log_input_or_cookies(postgres_url, monkeypatch, caplog):
    from app.main import app

    def fail(_):
        raise RuntimeError("fictional applicant private note")

    with TestClient(app, base_url=ORIGIN) as client:
        response = client.post("/v1/sessions", headers=CREATE)
        monkeypatch.setattr("app.engine.state", fail)
        failure = client.get("/v1/sessions/current")
        assert failure.status_code == 500
        assert "fictional applicant private note" not in caplog.text + failure.text
        assert response.cookies["nagrik_session"] not in caplog.text + failure.text
