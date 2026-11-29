# Release verification · 29 November 2026

## Checkout and startup

The tested runtime came from local commit `06ae5ab38a60f4423a0265c2ff765f3c7c32d8dc`. The current PDF and privacy milestone was still in the working tree. A local verification branch, `verify/keyless-ygn6abco`, made that code available to a clean Git clone. A separate fresh GitHub clone confirmed that upstream `main` was `f5cfcdef496dce860072b6a448a8160338d828f6`. The release verification branch is local.

The final Playwright harness ran at commit `3f6f92214dd8965e7e1c846a54b23f59bd88a669` in that separate clone. The only difference from the tested runtime commit was the browser test file. Both English browser runs passed the same nine checks and measured the same initial JS size. To reproduce the candidate on this machine, run these commands in the original project and use a new sibling directory.

```sh
git clone --no-local --single-branch --branch verify/keyless-ygn6abco . ../nagrik-release-check
cd ../nagrik-release-check
```

Follow the [keyless launch and test commands](README.md#run-the-demo-without-keys) in the new checkout.

The checkout contained no root `.env`, virtualenv, `node_modules`, or Next build output. Compose read the supplied `docker-compose.yml` without an override, with provider variables unset and automatic `.env` loading disabled. It built images using the host's existing Docker build cache and started web, backend and PostgreSQL on a new network and database volume. The configured project used the checked-in synthetic PostgreSQL fixture. The active API confirmed empty provider settings, six labelled samples and unavailable STT, TTS and LLM paths in keyless mode. The fresh application database initially had zero citizen sessions. After verification, the disposable stack and its volume were removed. The original live web and API were restored and passed their health checks.

The host was an 8 GB Apple M1 running macOS 27.2.1 (arm64), with Compose v5.7.1, backend Python 3.12.16 and PostgreSQL 16.16. Desktop browser automation used Google Chrome 158.0.8127.38 and Playwright. Build or dependency downloads on a machine with an empty Docker cache were not timed.

## Database, service and browser checks

Alembic upgraded the fresh database to `0002_two_hour_sessions`. Running `alembic upgrade head` again succeeded, and `alembic check` reported no new upgrade operations.

| Check | Result in the clean release |
| --- | --- |
| Full backend pytest on PostgreSQL 16 | **211 passed** in 260.10 s. Starlette's test client emitted one AnyIO deprecation warning. |
| Migration and seed | The suite downgraded a disposable database to base, upgraded back to head and ran the synthetic seed twice. Row counts matched. |
| Stale approval and private PDFs | A changed snapshot requires fresh approval. Old links, a second visitor, expired sessions and deleted sessions cannot download either artifact. A failed second render leaves zero artifacts. |
| Turn replay | An identical request returns the committed outcome once. Tests cover changed payloads, stale revisions, busy locks and competing requests during recognition. |
| Two-hour TTL and confirmed DELETE | Expiry denies access before scheduled purge. Confirmed deletion cascades through all five tables. |
| Provider outage and low-quality input | A new targeted test makes the Sarvam HTTP transport return 503 after a valid WAV passes voice detection. Replaying the same turn made one total STT call, left ₹15,000 intact and allowed a typed correction to ₹12,000. Existing tests cover silence, noise, malformed model output and bounded non-STT retries. |
| Offline retrieval | **31 passed** with both test containers on `--network none`, sharing only a PostgreSQL Unix socket. Coverage includes salary slips, self-attestation, unsupported WhatsApp evidence and cross-service filtering. |
| HTTPS gateway contract | **1 passed** using the locked frontend build-stage dependencies. The test verified origin enforcement and cookie attributes with a mocked upstream. |

On the production page at `http://127.0.0.1:3000`, Playwright completed the English flow at 390 × 844. After the citizen chose an income certificate and Burari, ₹14,300 prompted a question about the period. “Last month” filled that field. Previewing a labelled clip made zero turn requests. Sending it set ₹15,000. A new typed ₹18,700 was corrected to **₹12,000**. The final review kept annual family income at **₹2,42,000**.

Before approval the browser could download neither document. After approval both downloads opened as PDFs, contained the exact label `DEMO DRAFT — NOT SUBMITTED` and, on the application, the two correct amounts. A second session could not fetch either link. Confirmed deletion disabled both. The bundled completion WAV played following approval. Reopening the session and tapping replay fetched the authenticated WAV once more. The suite also simulated a blocked autoplay and recovered with a tap.

Additional touch-enabled Chromium runs exercised the Hindi UI at 320 CSS px and Tamil at 360 CSS px on the secure loopback origin. At every intake turn, in expanded review and on the download screen, the document width fit the viewport. The review dialog's scroll and client widths also matched (280 px Hindi, 320 px Tamil). In both cases the bundled completion audio reached `playing` and `ended` after the approval tap.

Each Indic run downloaded a six-page application and a one-page slip. In the rendered Hindi application, the individual amount was ₹12,000 and annual family income ₹2,40,000. The Tamil application displayed ₹17,500 and ₹1,20,000 in the corresponding fields. All 14 downloaded pages were rasterized at 96 dpi and inspected. Names, addresses and field labels were legible in their original script. Official section 16(b) contained the annual total, and the individual earning appeared on page 5. The exact `DEMO DRAFT — NOT SUBMITTED` label appeared on every page, including both slips. These were independent synthetic sessions with their own annual totals.

Two harness issues surfaced in this run. A simulated ordinary TTS failure could intercept the first bundled keyless completion clip. A partial-review **Continue** action could leave a previous turn pending when the next answer was sent. The harness now arms the failure only when ordinary speech is configured and waits for the continuation's own response. The deadline for measuring initial scripts is document load plus interactive session controls.

### Initial JavaScript

Cold Chromium requested six distinct scripts for the hydrated initial route. Resource Timing reported **153,740 encoded bytes** and 515,315 decoded bytes. The server used gzip or identity depending on the resource. Compressing the inline script bodies together with gzip level 6 added 1,503 bytes. The resulting **155,243 bytes (151.60 KiB)** are **48.40 KiB below** the 200 KiB target. The inline contribution is an estimate of its share within compressed HTML. [Runnable Playwright check](frontend/tests/browser_checks.py)

## Live speech and latency

The microphone trials below used a separate server with working Sarvam and Gemini credentials. On the same Mac/Chrome, synthetic PCM recordings entered the actual browser recorder as a MediaStream. The production recognizer, dialogue engine and synthesizer processed them. Playback is measured at the browser’s first `playing` event with a muted output device. The clock starts at the estimated end of speech in each synthetic file. All benchmark sessions were deleted.

| Language and route | Observed result | Speech end to playback | Within target |
| --- | --- | --- | --- |
| Hindi, deterministic | ₹18,750 corrected to ₹10,000. Both turns played Hindi Bulbul audio. | 3.422 s, 3.013 s | 0/2 within 3 s |
| Tamil, deterministic | ₹10,000 corrected to ₹9,000. Both turns played Tamil Bulbul audio. | 3.793 s, 7.197 s | 0/2 within 3 s |
| English, Gemini via LiteLLM | The utterance proposed the name Anita and requested confirmation. English Bulbul audio started. | 13.929 s | 0/1 within 7 s |

The four deterministic turns had a median of 3.608 s. The model-assisted result is a single observation. An initial Tamil invocation used the wrong pair of input files for the expected values. The Tamil row uses the rerun with matching recordings. [Timing method and runner](docs/voice-latency.md) · [Benchmark script](scripts/voice_latency.py)

## Device and language gaps

No paired Android or iOS handset was available and the user could not perform a physical microphone test during this run. Human speech capture, speaker audibility after a tap, and native PDF viewing on Android Chrome and iOS Safari remain **untested**. Desktop Chromium playback events and mobile-width Chromium renders are recorded separately.

| Language | Live Sarvam STT | Live Bulbul TTS | Gemini proposal | Human mic and listening |
| --- | --- | --- | --- | --- |
| Hindi | Live-tested with synthetic Hindi speech | Live-tested, browser playback | Untested in this run | Untested |
| Tamil | Live-tested with synthetic Tamil speech | Live-tested, browser playback | Untested in this run | Untested |
| English | Live-tested with synthetic English speech | Live-tested, browser playback | Live-tested through LiteLLM | Untested |

A separate live test of spontaneous Hinglish code-switching is **untested**. Assamese, Bengali, Bodo, Dogri, Gujarati, Kannada, Kashmiri, Konkani, Maithili, Malayalam, Manipuri (Meitei), Marathi, Nepali, Odia, Punjabi, Sanskrit, Santali, Sindhi, Telugu and Urdu are **untested** across the workflow, STT, TTS and model-assisted turns. The app currently exposes Hindi, Tamil and English. Provider catalogue coverage is documented separately from these runs.

## Source and configuration references

The Burari service configuration and the offline retrieval corpus pin the government sources and record applicability. [Application form index](https://dmolddelhi.delhi.gov.in/form-2/) · [e-District income guidelines](https://edistrict.delhi.gov.in/Public/ViewUploadScanDocumentTemplate?q=riKGp6qbpouao2hGbLw4dJUtjAFtwDFpZutrIuogId0%3D) · [Delhi Revenue self-attestation order](https://edistrict.delhi.gov.in/Downloads/Abstract/CabinateNote20151126.pdf) · [Burari jurisdiction](https://revenue.delhi.gov.in/revenue/list-villages) · [Reviewed excerpts](backend/fixtures/official_excerpts.v1.yaml)

The separate live server used `saaras:v4` transcription, `bulbul:v3/shubh` synthesis and `gemini-4-hydrogen` via LiteLLM for model-assisted extraction. The deployment checks model availability with synthetic requests at startup. A handset needs a trusted HTTPS origin to access a remote microphone page. [Saaras transcription modes](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) · [Bulbul models and speakers](https://docs.sarvam.ai/api-reference/text-to-speech/convert) · [Gemini model](https://aistudio.google.com/docs/models/gemini-4-hydrogen) · [LiteLLM provider](https://docs.litellm.ai/docs/providers/gemini) · [Secure contexts](https://www.w3.org/TR/secure-contexts/#is-origin-trustworthy)
