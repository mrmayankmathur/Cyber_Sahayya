# Nagrik Saathi storage

One temporary session holds one Burari income-certificate application. Start the local Python 3.12 API and PostgreSQL 16 from the repository root.

```sh
docker compose up --build -d
docker compose exec backend python -m app.seed
docker compose exec backend python -m pytest -q
```

Compose applies the migration before starting FastAPI at `http://127.0.0.1:8000`. Seeding is optional. Each `POST /sessions` returns a fresh ID, a random bearer secret and an expiry time. Keep the secret for the current visitor and send it in the `Authorization: Bearer …` header to `GET /sessions/current` or `DELETE /sessions/current`. Only the SHA-256 digest is stored. The initial locale is null and the fields are empty.

## Judge fixture

The versioned registry supplies the service fields, synthetic checklist and workflow version. The fictional judge starts with ₹15,000 recorded as unconfirmed tailoring income for the previous month. The ₹12,000 correction is the next example utterance. The second applicant has an independent session. Use the corresponding fixture secret with the current-session endpoint to inspect either fixture. Seeding again preserves existing progress. To restart the judge's scenario, delete that session using its fixture secret and rerun the seed. [Service registry](backend/fixtures/registry.v1.yaml) · [Demo sessions and turns](backend/fixtures/sessions.v1.yaml)

## Storage lifecycle

- `record_turn` accepts a typed update and hashes the original input for replay detection. A retry with the same input and turn ID returns the stored reply. A changed field value, confirmation flag, locale or workflow configuration advances the revision. Conversation state and consent updates alone retain the revision.
- `prepare_review` stores the exact review payload and binds its hash to the session and revision. `approve_review` takes the revision and hash from that review. `store_pdfs` accepts both rendered documents for the current approval. These operations take a session row lock and run in the caller's transaction. An edit requires another review and approval before new PDFs can be stored.
- Sessions expire after 24 hours. The API denies access at expiry and purges expired rows at startup and every 60 seconds while running. A parent deletion cascades to turns, reviews, approvals and both PDF kinds in one transaction.

## Running the suite locally

With Python 3.12 and the dependencies from `backend/requirements-test.txt` installed, set `TEST_DATABASE_URL` to a PostgreSQL 16 database using a role with `CREATEDB`, then run `python -m pytest -q` from the repository root. The tests create and drop their own uniquely named databases, exercise a full Alembic upgrade/downgrade/upgrade, seed twice, and check constraints and session isolation. To run the API, seed or migrations locally, set `DATABASE_URL` and run their commands from `backend/`.
