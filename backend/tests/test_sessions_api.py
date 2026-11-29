from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from app.models import DemoSession


def test_visitors_receive_fresh_private_sessions(pg_engine, monkeypatch):
    # Import after postgres_url has selected this run's disposable database.
    from app.main import app
    from app.storage import hash_secret

    # Exercise expiry authorization independently of background cleanup.
    monkeypatch.setattr("app.main.sweep", lambda: None)

    with TestClient(app) as client:
        first, second = [client.post("/sessions") for _ in range(2)]
        for response in (first, second):
            assert response.status_code in (200, 201)
        first, second = first.json(), second.json()
        assert first["session_id"] != second["session_id"]
        assert first["secret"] != second["secret"]
        with pg_engine.connect() as conn:
            digest = conn.scalar(select(DemoSession.token_hash).where(
                DemoSession.session_id == UUID(first["session_id"])
            ))
        assert digest and bytes(digest) != first["secret"].encode()
        assert bytes(digest) == hash_secret(first["secret"])

        first_auth = {"Authorization": f"Bearer {first['secret']}"}
        second_auth = {"Authorization": f"Bearer {second['secret']}"}
        assert client.get("/sessions/current").status_code in (401, 403)
        for visitor, auth in ((first, first_auth), (second, second_auth)):
            current = client.get("/sessions/current", headers=auth)
            assert current.status_code == 200
            assert current.json()["session_id"] == visitor["session_id"]
            assert "secret" not in current.json() and "token_hash" not in current.json()

        assert not client.delete("/sessions/current", headers=first_auth).is_success
        assert client.get("/sessions/current", headers=first_auth).status_code == 200
        assert client.request("DELETE", "/sessions/current", headers=first_auth,
                              json={"confirm": True}).is_success
        assert client.get("/sessions/current", headers=first_auth).status_code in (401, 403, 404)
        assert client.get("/sessions/current", headers=second_auth).status_code == 200
        second_id = UUID(second["session_id"])
        with pg_engine.begin() as conn:
            conn.execute(update(DemoSession).where(DemoSession.session_id == second_id)
                         .values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        assert client.get("/sessions/current", headers=second_auth).status_code == 401
        with pg_engine.begin() as conn:
            # The row still existed when authorization failed.
            assert conn.scalar(
                delete(DemoSession).where(DemoSession.session_id == second_id)
                .returning(DemoSession.session_id)
            ) == second_id
