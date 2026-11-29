# Cyber Sahayya

Cyber Sahayya is a voice-first, multilingual assistant for everyday online services people often visit a cyber café for. We’re building it so people can pay college fees, file grievances, and fill out forms on their phones in their own language. A person should be able to start with “Mujhe college ki fees bharni hai” or “Meri gali mein kachra nahi utha” and get help finding the right portal and next step.

## Run the demo without keys

The first working example prepares an income-certificate application for Burari, North Delhi. In the keyless demo, use typed answers or labelled audio samples in Hindi/Hinglish, Tamil or English. You can correct an answer, review the summary, and approve the draft to download a filled application and demo slip. PostgreSQL 16 holds the draft until deletion or expiry.

From the root of a fresh checkout, with Docker and Docker Compose running and ports 3000 and 8000 available, run the commands below. Leave `.env` absent. If your shell normally exports provider credentials, clear those variables for this terminal.

```sh
unset SARVAM_API_KEY GEMINI_API_KEY LITELLM_BASE_URL LITELLM_API_KEY LITELLM_MODEL PUBLIC_ORIGIN COMPOSE_PROFILES
docker compose up --build -d --wait
docker compose ps
docker compose exec -T backend alembic current
```

On first build Docker needs internet access for images and dependencies. Compose starts PostgreSQL, applies migrations, then starts the API and web page. The supplied synthetic database fixture configures local PostgreSQL. The judge can use the demo without a provider account or a seed command. [Open the demo](http://127.0.0.1:3000) · [API docs](http://127.0.0.1:8000/docs) · [Local database fixture](backend/fixtures/compose.local.env)

1. Choose **English**, ask for an income certificate and give **Burari** as your locality. Enter a fictional name, scholarship purpose and a fictional Burari address. For the individual income, answer **Myself** and **Tailoring**.
2. Enter **My income is 15000 rupees**. When asked which period that covers, answer **Last month**. Alternatively, open **Try sample audio**, preview a labelled recording and choose **Use sample answer** to send it.
3. Select **Make a correction** and enter **Not 15000, it was 12000**. Give the income frequency when prompted. For annual family income, enter **242000**. Choose the document response that fits your example, including unknown availability.
4. Review the summary. Check **₹12,000** for the individual income and **₹2,42,000** for annual family income. Approve and download **Filled application** and **Demo acknowledgement**. Both carry **DEMO DRAFT — NOT SUBMITTED**. Approval plays a bundled status recording, including in keyless mode.

With blank keys, typed answers and choices work throughout. Labelled samples have known transcripts. Fresh microphone recordings and dynamic spoken summaries require the optional Sarvam configuration below. Use `docker compose down` to stop the stack. To load the two independent developer fixtures, run `docker compose exec -T backend python -m app.seed`. [Release results and untested devices](PROGRESS.md)

## Speech paths

The backend sends consented microphone recordings to Sarvam Saaras for transcription in the original language. Sarvam Bulbul speaks the prompts and final summary. Hindi prompts use Devanagari and pronounce amounts in words. An unavailable speech service leaves typing and choices available. Six digest-checked examples use the normal turn endpoint. An uploaded microphone recording always enters the real recognizer. A failed or unclear recording offers another attempt and text entry. Replay fetches the saved turn's reply without resubmitting the answer. The session help panel exports browser, OS, paths and time from microphone release to first playback.

### Use server-side provider keys

From the repository root, run `cp -n .env.example .env`, then edit `.env`. Set the Sarvam key for live voice and the Gemini key for model-assisted field extraction. Deterministic text input remains available with both keys blank. [Environment template](.env.example)

| Variable | Used by | Key to supply |
| --- | --- | --- |
| `SARVAM_API_KEY` | FastAPI | Sarvam subscription key with Saaras STT and Bulbul TTS access. [Sarvam authentication](https://docs.sarvam.ai/api-reference/authentication) |
| `GEMINI_API_KEY` | Bundled LiteLLM gateway | Google AI Studio key with access to the configured Gemini model. [Gemini API keys](https://aistudio.google.com/apikey) |

Run `docker compose up --build -d --wait` after saving the keys. On the first Gemini-enabled start, Compose pulls the LiteLLM gateway image. It waits for the gateway's health check before starting FastAPI. Docker passes the Sarvam key to FastAPI and the Gemini key to LiteLLM. The gateway generates its own internal authentication token and shares it with FastAPI through a private Docker volume. Visitors open the page with their own private session.

Open the voice configuration and check `locales[].stt_path`, `locales[].tts_path` and `llm_path` to see the selected routes. Startup probes each configured provider with synthetic data. A successful Sarvam probe enables that locale's cloud speech path. A successful Gemini probe enables its typed field proposals for inputs the parser needs help interpreting. The citizen grants consent before a microphone recording goes to Sarvam. [Active speech configuration](http://localhost:3000/v1/voice-config) · [Saaras REST](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) · [Bulbul REST](https://docs.sarvam.ai/api-reference/text-to-speech/convert)

The bundled configuration requests Saaras `saaras:v4` in transcription mode, Bulbul `bulbul:v3` with speaker `shubh`, and `gemini-4-hydrogen` via LiteLLM. For an existing LiteLLM gateway, leave `GEMINI_API_KEY` blank and set `LITELLM_BASE_URL` to its API root, `LITELLM_MODEL` to the Gemini model ID exposed by that gateway, and `LITELLM_API_KEY` if it requires authentication. [Saaras transcription](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) · [Bulbul synthesis](https://docs.sarvam.ai/api-reference/text-to-speech/convert) · [Gemini model](https://aistudio.google.com/docs/models/gemini-4-hydrogen) · [LiteLLM Gemini provider](https://docs.litellm.ai/docs/providers/gemini)

For a physical phone test, use an HTTPS origin the handset trusts. Set `PUBLIC_ORIGIN` to that exact origin and route the entire origin, including `/v1/`, through the same reverse proxy to the web service. Re-run Compose after changing the setting. For a desktop browser on the Docker host, the supplied HTTP loopback URL is a secure context. On a phone, loopback points to the phone itself. [Secure contexts specification](https://www.w3.org/TR/secure-contexts/#is-origin-trustworthy)

For language coverage, microphone trials and latency measurements on the 8 GB M1, see the [voice verification report](docs/voice-verification.md).

## Citizen API

The browser accesses the API through the same origin as the page. The API sets an HttpOnly, SameSite=Strict session cookie. Hosted deployments set `PUBLIC_ORIGIN` to the public HTTPS origin and receive a Secure cookie. Local Compose supports loopback HTTP. Citizen responses use `Cache-Control: no-store`.

Every write supplies the allowed `Origin` and an `X-CSRF-Token` header. To start a session send `X-CSRF-Token: create`; for subsequent writes use the session-bound `csrf_token` returned by creation or by `GET /v1/sessions/current`. The browser keeps this proof in memory. Cookie authentication also applies to document and audio downloads.

| Method and path | Request or result |
| --- | --- |
| `POST /v1/sessions` | Creates a fresh private session, sets the cookie and returns its ID, CSRF proof, revision and expiry. |
| `GET /v1/sessions/current` | Reads the visitor's fields, confirmation flags, selected language and pending question. |
| `POST /v1/voice-turns` | Accepts JSON text, or multipart with `audio`. Supply a fresh UUID `turn_id` and the last seen `expected_revision`. |
| `GET /v1/voice-config` | Public supported UI locales, active adapters and synthetic sample catalogue. |
| `GET /v1/voice-samples/{id}` | Public synthetic WAV from that catalogue. |
| `POST /v1/sessions/current/voice-consent` | Send `{"allow":true}` to allow or `{"allow":false}` to revoke Sarvam microphone transcription. |
| `GET /v1/review` | Reads progress and outstanding confirmations. |
| `POST /v1/review` | Send `{"expected_revision": n}` to present the current summary. Returns the reviewed payload, revision, SHA-256 hash, completeness and missing fields. |
| `POST /v1/approve` | After hearing the final review, send `{"revision": n, "snapshot_hash": "…", "confirm": true}`. Returns two private artifact links. |
| `GET /v1/artifacts/{kind}` | Downloads `filled_application` or `demo_slip` for the current approval. Returned links also bind the approval ID. |
| `GET /v1/voice-turns/{turn_id}/audio` | Returns private WAV audio on demand when the turn response includes an audio link. |
| `DELETE /v1/sessions/current` | Send `{"confirm": true}` to erase the session, turns, reviews, approvals and PDFs in one transaction. |

### Text and audio turns

Choose Hindi, Tamil or English and describe what you need. In this example, the citizen asks for an income certificate and gives Burari as their locality so the assistant can select the applicable form. They can give both details in one turn. The correction below uses the revision returned by the preceding turn.

```json
{
  "turn_id": "b2de5a3a-6e7d-43fb-b08f-9dbd7613081f",
  "expected_revision": 1,
  "text": "Pandrah nahi, baarah hazaar the. Sirf pichhle mahine."
}
```

The reply includes `transcript`, `system_action`, a `changed_fields` patch, `revision`, `display_text`, `tts_text` and `audio`. Explicitly stated details are recorded as the citizen speaks. “Meri income 1 lakh hai” records ₹1,00,000 and asks which period it covers. “Nahi meri income 1 lakh 20 hazaar hai mahine ki” updates it to ₹1,20,000 per month. The annual family total has its own question. The final required answer opens the current review and starts its spoken summary. Saying proof availability is unknown records `UNKNOWN` in the checklist. A spoken approval in the final review also requires the current `snapshot_hash` on that turn.

`Phir bolo`, `samjhao`, `pause`, `jaari rakho`, `switch to English` and `review karo` are supported. Choosing `use example profile` explicitly fills the example's available name and address, identifies their form sections, and leaves the imported fields awaiting confirmation.

For audio, send multipart form fields `turn_id`, `expected_revision`, optional `snapshot_hash`, and a single `audio` file up to 8 MiB. A labelled example also supplies its `sample_id`. The backend checks the bytes against that sample's SHA-256. Each actual recording has one STT dispatch, including concurrent retries. Silence or an unclear recording returns 422. A temporary provider failure can be retried once for TTS or Gemini. The reply's `speech_meta` identifies the chosen adapters and spoken locale.

### Offline answers about rules

During intake or review, ask “Salary slip nahi hai”, “Kya officer se attest karana hai?” or “Kya mere client ka WhatsApp message proof chalega?” The same voice-turn endpoint returns a `rule_answer` with a localized reply. Open **Official sources** under the answer to see the excerpt, section, link and date checked. The `knowledge` object includes the corpus version and evidence status.

BM25 searches locally packaged, reviewed passages for the selected service and the locality or its parent jurisdictions. The corpus includes the Delhi order of 26 November 2015 and the e-District guideline on original documents. A rule question preserves the pending form question, fields, review and approval. Workflow requirements come from the service registry. [Official excerpts](backend/fixtures/official_excerpts.v1.yaml) · [Workflow registry](backend/fixtures/registry.v2.yaml)

The offline corpus cites the application fields, income-proof guidance, self-attestation order and Burari jurisdiction individually. [Delhi application form](https://dmolddelhi.delhi.gov.in/form-2/) · [e-District income guidelines](https://edistrict.delhi.gov.in/Public/ViewUploadScanDocumentTemplate?q=riKGp6qbpouao2hGbLw4dJUtjAFtwDFpZutrIuogId0%3D) · [Revenue order, 26 November 2015](https://edistrict.delhi.gov.in/Downloads/Abstract/CabinateNote20151126.pdf) · [Burari jurisdiction](https://revenue.delhi.gov.in/revenue/list-villages)

Run `./scripts/test-offline.sh` to test the backend with PostgreSQL 16. After preparing the Docker images, the script starts PostgreSQL and pytest with `--network none` and shares a Unix socket between them. It removes the temporary containers and socket volume on exit.

### Retry and privacy

A committed turn is looked up by session and turn ID before revision and lock checks. Its fingerprint covers normalized text (Unicode NFC and whitespace), expected revision, review hash and, for uploads, content type and SHA-256 of the audio. Filenames are ignored. Exact retries return the original result. A reused ID with different input or a stale revision returns 409. A busy session returns 423 with `Retry-After`; retry the same ID and body. If the pending question changed during speech recognition or extraction, read the current state before answering again.

The turn and its state change commit together. STT and the optional proposal run between transactions. TTS runs on a separate authenticated read. PostgreSQL stores the replayable text outcome and digests. The application discards microphone bytes after recognition. Each temporary session expires two hours after creation, including its conversation, reviews, approvals and PDFs. The API checks expiry per request and purges expired records on startup and every minute. Confirmed deletion removes the session and all dependent rows in one transaction. Longer retention would require separate opt-in.

## Judge fixture and form mapping

The synthetic judge starts before the correction, with ₹15,000 unconfirmed. The second fixture belongs to a different applicant. Local fixture tests can supply the synthetic secret as the session cookie and read the CSRF proof from the current-session endpoint. To restart the judge from the beginning, confirm deletion of that fixture and rerun the seed. [Demo sessions and turns](backend/fixtures/sessions.v1.yaml)

The Burari registry maps the beneficiary’s name, present address, purpose and annual family total to items 3, 10, 13 and 16(b). The official form template is pinned by SHA-256. The approved snapshot freezes the confirmed fields, source references, document guidance and coverage of official sections. The application PDF distinguishes the individual earning and period from the annual family total, and leaves uncollected boxes blank. The slip carries the same demo reference as the form, the generation date, service and jurisdiction. Both PDFs carry **DEMO DRAFT — NOT SUBMITTED**. [Service registry](backend/fixtures/registry.v2.yaml) · [Official Delhi form index](https://dmolddelhi.delhi.gov.in/form-2/)

Opening the review creates no artifacts. The server checks the current approval, renders both documents with Chromium and bundled Indic fonts, then commits the PDF pair together. A failed second render rolls back the operation. Retrying a successful approval reuses its files. Editing the reviewed content requires a new approval and disables the old download links. After a successful UI approval, the same authenticated turn plays the localized completion announcement. Its three fixed Sarvam Bulbul clips also work without provider keys. [Completion recordings](backend/fixtures/speech/completion/manifest.json)

## Repeat the release checks

With the Compose stack running, execute the migration check and the full backend suite. The tests create disposable PostgreSQL databases, including one for downgrade, upgrade and repeat-seed checks.

```sh
docker compose exec -T backend alembic upgrade head
docker compose exec -T backend alembic check
docker compose exec -T backend python -m pytest -q
```

To drive the production page from a fresh Chromium profile, install the browser test runner on the host. The browser check downloads and inspects both PDFs. It also records initial-route JavaScript against the 200 KiB compressed budget.

```sh
python3.12 -m venv /tmp/cyber-sahayya-browser-venv
/tmp/cyber-sahayya-browser-venv/bin/python -m pip install -r backend/requirements-test.txt
/tmp/cyber-sahayya-browser-venv/bin/python -m playwright install chromium
/tmp/cyber-sahayya-browser-venv/bin/python frontend/tests/browser_checks.py --url http://127.0.0.1:3000 --report /tmp/cyber-sahayya-browser.json
```

To use an installed Chrome or Chromium, set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to its executable path before running the browser check. The project also includes a [procedure for measuring microphone release and playback latency](docs/voice-latency.md).

### Backend outside Docker

Use Python 3.12, `backend/requirements-test.txt`, Chromium with Hindi fonts, and PostgreSQL 16. Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to Chromium's executable or install Playwright's Chromium. Set `TEST_DATABASE_URL` to a database using a role with `CREATEDB`, then run `python -m pytest -q` from the repository root. The suite creates and drops its own databases. For migrations, seeding and local API startup, set `DATABASE_URL` and run from `backend/`.
