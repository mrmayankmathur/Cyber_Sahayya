from uuid import UUID

from sqlalchemy import create_engine, func, inspect, select

from app.models import Base, DemoSession


EXPECTED_COLUMNS = {
    "demo_session": {
        "session_id", "token_hash", "locale", "service_id", "jurisdiction_id",
        "config_hash", "status", "revision", "fields", "pending_context",
        "consents", "expires_at", "updated_at", "created_at",
    },
    "voice_turn": {"session_id", "turn_id", "payload_hash", "response_json", "created_at"},
    "review_snapshot": {"session_id", "revision", "snapshot_hash", "payload", "created_at"},
    "approval": {"approval_id", "session_id", "revision", "snapshot_hash", "created_at"},
    "draft_artifact": {"approval_id", "kind", "pdf_bytes", "created_at"},
}


def test_fresh_migration_reverses_and_seed_repeats(disposable_database, run_backend):
    with disposable_database() as url:
        engine = create_engine(url)
        try:
            run_backend(url, "alembic", "upgrade", "0001_private_application")
            with engine.begin() as conn:
                conn.exec_driver_sql("""
                    INSERT INTO demo_session (token_hash, created_at, expires_at)
                    VALUES ('legacy-test', now() - interval '3 hours', now() + interval '21 hours')
                """)
            run_backend(url, "alembic", "upgrade", "head")
            with engine.connect() as conn:
                assert conn.exec_driver_sql("SELECT expires_at < now() FROM demo_session").scalar_one()
            inspector = inspect(engine)
            assert set(inspector.get_table_names()) == {*EXPECTED_COLUMNS, "alembic_version"}
            for name, expected in EXPECTED_COLUMNS.items():
                columns = {column["name"]: column for column in inspector.get_columns(name)}
                assert set(columns) == expected
                for key, column in columns.items():
                    if key.endswith("_at"):
                        assert column["type"].timezone
                        assert not column["nullable"]
            assert any(
                index["column_names"] == ["expires_at"]
                for index in inspector.get_indexes("demo_session")
            )

            run_backend(url, "alembic", "downgrade", "base")
            assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
            run_backend(url, "alembic", "upgrade", "head")
            run_backend(url, "alembic", "check")

            counts = []
            for _ in range(2):
                run_backend(url, "app.seed")
                with engine.connect() as conn:
                    counts.append({
                        table.name: conn.scalar(select(func.count()).select_from(table))
                        for table in Base.metadata.sorted_tables
                    })
            assert counts[0] == counts[1]
            assert counts[1]["demo_session"] == 2
            assert counts[1]["voice_turn"] >= 1
            assert counts[1]["approval"] == counts[1]["draft_artifact"] == 0
            with engine.connect() as conn:
                assert conn.exec_driver_sql(
                    "SELECT bool_and(expires_at = created_at + interval '2 hours') FROM demo_session"
                ).scalar_one()
                judge_fields = conn.scalar(
                    select(DemoSession.fields).where(
                        DemoSession.session_id == UUID("00000000-0000-4000-8000-000000000101")
                    )
                )
            income = judge_fields["last_month_income_inr"]
            assert income["value"] == 15_000 and income["confirmed"] is False
        finally:
            engine.dispose()
