# Repository Guidelines

## Product scope

Nagrik Saathi is a voice-first, multilingual assistant for everyday tasks people take to a cyber café. Its scope includes paying college fees, filing grievances, and completing online forms. Keep the welcome question open-ended. Introduce a specific form or locality when it matters to the task the person describes.

## Project structure

FastAPI routes live in `backend/app/main.py`. Keep turn handling in `engine.py`, dialogue in `dialogue.py`, and external speech and model calls in `providers.py`. PostgreSQL models live in `models.py`, with reversible Alembic migrations in `backend/migrations/versions/`.

The Next.js mobile UI lives in `frontend/app/`. Its API client, recorder, and session hook live in `frontend/lib/`. The first working example is a Burari income-certificate draft. Under `backend/fixtures/`, `registry.v2.yaml` defines its requirements and `official_excerpts.v1.yaml` supplies cited guidance. Keep the approval decision in the workflow engine. This directory also contains the official form, bundled fonts, and synthetic audio.

## Build and development

- From the repository root, run `docker compose up --build -d --wait` to build the app, apply migrations, and serve the UI at `http://127.0.0.1:3000`. The keyless demo supports typed answers and labelled audio samples.
- For frontend hot reload, start just the API with `docker compose up -d --build --wait backend`, then run `cd frontend && npm ci && npm run dev`. From `frontend/`, use `npm run typecheck` for strict TypeScript checks and `npm run build` for a production build.

## Coding conventions

Use four spaces and `snake_case` for Python functions and variables. Use SQLAlchemy 2 `Mapped[...]` annotations for model columns. In TypeScript, use two spaces, `camelCase` for functions, and `PascalCase` for components and types. Preserve API field names such as `expected_revision` across the client boundary.

## Testing

Run `docker compose exec -T backend python -m pytest -q` against disposable PostgreSQL 16 databases. Put targeted regressions in `backend/tests/test_*.py` with `test_*` function names. Use `./scripts/test-offline.sh tests/test_knowledge.py` for retrieval changes.

For changes to review or approval, run `python frontend/tests/browser_checks.py --url http://127.0.0.1:3000` against the running stack. It checks a correction through both PDF downloads. [Browser setup](README.md#repeat-the-release-checks)

## Commits and pull requests

Use short, imperative commit subjects such as “Add reviewed Delhi excerpts.” In a PR, describe the behavior change, link any related issue, and list the checks you ran. Include a mobile screenshot for visible UI changes. Use fictional applicant data in examples and screenshots. Keep provider keys in the server’s ignored `.env`. [Configuration template](.env.example)
