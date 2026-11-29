# Nagrik Saathi · Burari income-certificate demo

A citizen can speak, type, correct and review a private Burari income-certificate draft on a phone. The page offers Hindi/Hinglish, Tamil and English. Each visitor gets a private session and can download a filled application and demo slip after approving the current review. PostgreSQL 16 holds the draft until deletion or expiry.

```sh
docker compose up --build -d --wait
docker compose exec backend python -m pytest -q
```

Open the mobile page, choose a language or hold the microphone and confirm the detected language. Release to send. Each recording stops at 25 seconds. The page also offers typed answers, choices and labelled synthetic examples with separate preview and send controls. Live microphone input and spoken replies use the server’s Sarvam account. Typed answers, the labelled examples, review and PDF generation also work with empty provider settings. [Local mobile page](http://localhost:3000) · [Local API docs](http://127.0.0.1:8000/docs)

Compose applies Alembic before starting the API. Each new browser session starts fresh. To load the two isolated developer fixtures, run `docker compose exec backend python -m app.seed`. To host the judge page on a server, serve the web service behind HTTPS and route the entire origin, including `/v1/`, to that service. The browser uses the same origin for the microphone, approved documents and authenticated turns. The published Compose ports bind to loopback for the host's reverse proxy.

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

For an existing LiteLLM gateway, leave `GEMINI_API_KEY` blank and set `LITELLM_BASE_URL` to its API root, `LITELLM_MODEL` to the Gemini model ID exposed by that gateway, and `LITELLM_API_KEY` if the gateway requires authentication. [Gemini model IDs](https://aistudio.google.com/docs/models) · [LiteLLM Gemini provider](https://docs.litellm.ai/docs/providers/gemini)

For language coverage, microphone trials and latency measurements on the 8 GB M1, see the [voice verification report](docs/voice-verification.md).

## Citizen API

Every call after session creation takes `Authorization: Bearer <secret>`. All responses containing citizen data use `Cache-Control: no-store`.

| Method and path | Request or result |
| --- | --- |
| `POST /v1/sessions` | Creates a fresh private session. Returns its ID, secret, revision and expiry. |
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

Choose Hindi, Tamil or English and describe what you need. For an income certificate the assistant asks where you live, so it can select the applicable workflow. You can also name the service and locality together. The current application demo covers Burari. This correction example uses the revision returned by the preceding turn.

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

Run `./scripts/test-offline.sh` to test the backend with PostgreSQL 16. After preparing the Docker images, the script starts PostgreSQL and pytest with `--network none` and shares a Unix socket between them. It removes the temporary containers and socket volume on exit.

### Retry and privacy

A committed turn is looked up by session and turn ID before revision and lock checks. Its fingerprint covers normalized text (Unicode NFC and whitespace), expected revision, review hash and, for uploads, content type and SHA-256 of the audio. Filenames are ignored. Exact retries return the original result. A reused ID with different input or a stale revision returns 409. A busy session returns 423 with `Retry-After`; retry the same ID and body. If the pending question changed during speech recognition or extraction, read the current state before answering again.

The turn and its state change commit together. STT and the optional proposal run between transactions. TTS runs on a separate authenticated read. PostgreSQL stores the replayable text outcome and digests. The session secret, private audio, audio URLs and provider credentials are excluded. A reviewed edit invalidates old download links immediately and requires a new final review. Sessions expire after 24 hours. The API refuses expired credentials immediately and purges expired data on startup and every minute while running.

## Judge fixture and form mapping

The synthetic judge starts before the correction, with ₹15,000 unconfirmed. The second fixture belongs to a different applicant. Use the corresponding test secret to inspect a fixture. To restart the judge from the beginning, confirm deletion of that fixture and rerun the seed. [Demo sessions and turns](backend/fixtures/sessions.v1.yaml)

The versioned Burari registry maps the beneficiary's name, present address, purpose and annual family total to items 3, 10, 13 and 16(b). The official four-page form is pinned by SHA-256. Its accompanying sheet preserves the earner, source, stated amount, period, frequency and checklist. It leaves uncollected form boxes blank. The slip carries the demo reference, date and unsubmitted status. [Service registry](backend/fixtures/registry.v2.yaml) · [Official Delhi form index](https://dmolddelhi.delhi.gov.in/form-2/)

## Tests outside Docker

Use Python 3.12, `backend/requirements-test.txt`, Chromium with Hindi fonts, and PostgreSQL 16. Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to Chromium's executable or install Playwright's Chromium. Set `TEST_DATABASE_URL` to a database using a role with `CREATEDB`, then run `python -m pytest -q` from the repository root. The suite creates and drops its own databases. For migrations, seeding and local API startup, set `DATABASE_URL` and run from `backend/`.

To repeat the mobile checks with the running stack and Python Playwright, run the browser suite from the repository root. It exercises a new private session, a labelled example, a freely typed correction, review playback, approval and both PDF downloads. Use the optional report to inspect browser, OS and adapter evidence. To measure push-to-talk latency with independent recordings, follow the [browser timing procedure](docs/voice-latency.md).

```sh
python frontend/tests/browser_checks.py --url http://localhost:3000 --report /tmp/nagrik-browser.json
```
