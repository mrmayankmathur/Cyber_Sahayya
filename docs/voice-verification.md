# Nagrik Saathi voice verification

The voice tests on 29 November 2026 used the Burari income-certificate workflow. The host was an Apple M1 with 8 GB RAM, macOS 27.2.1 (26B131). Browser runs used Google Chrome 158.0.8127.38. The citizen page uses the same-origin Next.js proxy for recognition, playback and private PDFs.

## Current speech and review

The shipped backend uses Sarvam Saaras v4 for microphone input, Bulbul v3/Shubh for speech and Gemini 4 Hydrogen via LiteLLM for model-assisted extraction. The provider checks used real requests with synthetic data, including Hindi, Tamil and English transcriptions. The image contains no Whisper or eSpeak executable or speech model. With both keys cleared, a new microphone upload returned HTTP 503, preserved the application fields and produced no audio. Typed answers and the six explicitly selected, checksum-checked Sarvam sample recordings remained available.

In Chrome, a complete Hindi session reopened on the review screen played a 34.233-second Bulbul WAV to the browser's `ended` event. A separate test simulated blocked autoplay, then played the authenticated review from one tap with one audio fetch and one review turn.

Two new, independent Bulbul stimuli were uploaded to the production microphone endpoint as ordinary recordings. Auto-detected Hindi supplied “मेरी इनकम 1,00,000 है।” After language selection the assistant spoke the amount and asked its period. The second Saaras transcript was “नहीं, मेरी इनकम 1,20,000 रुपये है महीने की।” The saved amount became ₹1,20,000 monthly immediately. The citizen separately stated annual family income of ₹14,00,000. The last document answer produced the final review and a non-silent 32.697-second Hindi Bulbul WAV. Explicit approval then returned both values in the application PDF. The authenticated macOS HTTP test deleted its synthetic session. The final Docker/PostgreSQL regression run passed all 132 tests.

A separate Chrome run on the production page used the same correction and a separately stated annual family income of ₹15,00,000. Its last document answer triggered one authenticated Bulbul audio request. The 487-character Hindi summary reached the browser's `ended` event at 33.295 seconds. Opening the review while it was playing preserved playback and did not add another turn.

All ten mobile Chrome regression checks passed, including private PDF downloads, partial review, recording limits, replay after a playback failure and language switching. The suite separately simulated consent revocation and blocked autoplay. [Chrome results and 19 per-turn diagnostics](voice-sarvam-browser.json)

The following sections document earlier builds and their adapter selections.

## Judge flow

A fresh session started without Sarvam or Gemini credentials. In a Hindi run, the labelled ₹15,000 clip supplied the first amount. A typed correction to ₹16,500 reached the read-back and the downloaded five-page application. The separately confirmed annual family total was ₹1,20,000. The one-page slip contained the demo reference, time and unsubmitted status. Independent silence and white-noise uploads returned HTTP 422 and preserved the full session state, including the pending question. These tests used the local HTTP endpoint and eSpeak NG. The first keyless API check took place within the first 3 minutes of the work; the integrated mobile service was up within 12 minutes.

## Language coverage

**Smoke-tested** means the component was exercised with synthetic input. Failed probes are marked explicitly. For eSpeak, the number is the duration in seconds of a non-silent WAV synthesized from a greeting in native script, one trial per locale in the installed 1.52.0 binary. A failed probe returned exit 1 and produced no usable voice. The three offered UI locales were also exercised with dynamic field read-backs. **Text-only** describes verified workflow input and localized responses. **Untested** means there is no successful inference or workflow evidence for that component and locale. **Live-tested** is reserved for a person speaking and checking the read-back. The manually operated microphone trial is pending.

| Locale | Page and deterministic engine | Local microphone STT, synthetic voice | Local eSpeak NG engine, voice / seconds | End-to-end product status |
| --- | --- | --- | --- | --- |
| Hindi/Hinglish (hi-IN) | text-only verified | smoke-tested, mixed recognition | smoke-tested, hi / 0.779 | smoke-tested |
| Tamil (ta-IN) | text-only verified | smoke-tested, mixed recognition | smoke-tested, ta / 0.912 | smoke-tested |
| English (en-IN) | text-only verified | smoke-tested, mixed name recognition | smoke-tested, en / 0.716 | smoke-tested |
| Assamese (as-IN) | untested | untested | smoke-tested, as / 0.945 | untested |
| Bengali (bn-IN) | untested | untested | smoke-tested, bn / 0.913 | untested |
| Bodo (brx-IN) | untested | untested | smoke-tested, failed (brx unavailable) | untested |
| Dogri (doi-IN) | untested | untested | smoke-tested, failed (doi unavailable) | untested |
| Gujarati (gu-IN) | untested | untested | smoke-tested, gu / 0.805 | untested |
| Kannada (kn-IN) | untested | untested | smoke-tested, kn / 0.931 | untested |
| Kashmiri (ks-IN) | untested | untested | smoke-tested, failed (ks unavailable) | untested |
| Konkani (kok-IN) | untested | untested | smoke-tested, kok / 1.504 | untested |
| Maithili (mai-IN) | untested | untested | smoke-tested, failed (mai unavailable) | untested |
| Malayalam (ml-IN) | untested | untested | smoke-tested, ml / 0.990 | untested |
| Manipuri (mni-IN) | untested | untested | smoke-tested, failed (mni unavailable) | untested |
| Marathi (mr-IN) | untested | untested | smoke-tested, mr / 0.788 | untested |
| Nepali (ne-IN) | untested | untested | smoke-tested, ne / 0.816 | untested |
| Odia (od-IN) | untested | untested | smoke-tested, or / 1.024 | untested |
| Punjabi (pa-IN) | untested | untested | smoke-tested, pa / 1.241 | untested |
| Sanskrit (sa-IN) | untested | untested | smoke-tested, failed (sa unavailable) | untested |
| Santali (sat-IN) | untested | untested | smoke-tested, failed (sat unavailable) | untested |
| Sindhi (sd-IN) | untested | untested | smoke-tested, sd / 0.796 | untested |
| Telugu (te-IN) | untested | untested | smoke-tested, te / 1.114 | untested |
| Urdu (ur-IN) | untested | untested | smoke-tested, ur / 0.754 | untested |

The table records the keyless run. Its unauthenticated probes of Saaras, Bulbul and Google Gemini returned HTTP 403. A later run with server credentials exercised Saaras v4 for Hindi and English, and Bulbul v3/Shubh for Hindi, Tamil and English. The Tamil STT probe failed, so Tamil and automatic recognition used whisper.cpp. The remaining 20 target locales still have no cloud inference test. [Configured Sarvam results](#configured-sarvam-verification-29-november-2026)

| Component | Configured model | Scope in official documentation |
| --- | --- | --- |
| Sarvam STT | `saaras:v4`, transcribe | 22 Indic languages plus English. [STT request and locale list](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) |
| Sarvam TTS | `bulbul:v3` / `shubh` for hi-IN, ta-IN and en-IN | The API documents 11 synthesis languages and model-specific voices. [Bulbul request and voice list](https://docs.sarvam.ai/api-reference/text-to-speech/convert) |
| Google Gemini through LiteLLM | `gemini-4-hydrogen` | Stable Flash model. The engine validates evidence and asks the citizen to confirm the value. [Google model index](https://aistudio.google.com/docs/models) · [LiteLLM Gemini configuration](https://docs.litellm.ai/docs/providers/gemini) |

Each bundled example is explicitly labelled, uses a public synthetic WAV with a recorded SHA-256, and identifies its STT path as `sample-replay`. It exercises the normal correction, confirmation and PDF paths. Microphone trials use different audio. [Sample catalogue](../backend/fixtures/speech/manifest.json) · [Local CPU binaries, model files and checksums](../backend/whisper/README.md)

To repeat the 23 standalone synthesis probes in the built image, run `docker compose exec -T backend python - < scripts/check_espeak.py`. It selects each named voice explicitly, checks for non-silent PCM samples and reports the exit status. Human intelligibility has a separate acceptance step. [Probe utterances and executable](../scripts/check_espeak.py)

## Session and playback checks

The Chrome suite separately exercises a failed playback after a committed field edit, a failed summary playback and subsequent replay. In the English workflow it checks a sample of ₹15,000, editable amounts of ₹18,700 and ₹16,400, the separately confirmed annual family income of ₹2,42,000 and the downloaded PDF content. The PostgreSQL suite covers duplicate turn delivery before and after recognition, a busy session, stale revisions, rejected approvals, consent, deletion and cross-session document access. [Mobile browser checks](../frontend/tests/browser_checks.py) · [HTTP integration tests](../backend/tests/test_voice_api.py)

The page records a result per submitted utterance. Session help exports the OS, browser, locale, input source, actual speech paths and first-playback timing. These diagnostics contain no transcript or recording. The latency benchmark uses only fictional test speech and includes its transcript so recognition errors remain visible. [Latency protocol and observed times](voice-latency.md)

## Independent Hindi recordings on the running API

A single Hindi session received three new synthetic Apple-voice WAVs as ordinary microphone uploads, with no sample ID. whisper.cpp returned “मेरा नाम कमला देवी है”, a transcript containing 18,750, and a correction containing “दस हजार”. The engine showed कमला देवी, ₹18,750 and then ₹10,000. eSpeak NG rendered the three corresponding read-backs as 4.47, 5.80 and 4.53 seconds of playable WAV. These figures are audio lengths. The correction stayed unconfirmed until the following answer. [Stimulus text, CPU settings and misrecognitions](../backend/whisper/README.md#m1-component-trials)

After confirmation and review, the downloaded application had five pages and contained ₹10,000, the Hindi name and the independently confirmed ₹1,20,000 annual total. The original ₹18,750 was absent from the filled details. The private demo slip had one page. A pause of silence and independent random noise each returned 422 with the entire saved state unchanged.

## Reproducibility

A literal local git clone of the working source was built with a new Compose project and PostgreSQL volume. The clone contained no node_modules, .next output or private environment file. It reused the machine's Docker build cache, including the model layer downloaded and checksum-verified on the initial build. All provider settings were empty. Both model files in the newly started container matched their pinned SHA-256. The mobile browser suite completed on the clone with all seven scenario checks passing, including a held recording cut off at 24.875 seconds and a returned 16 kHz mono WAV. A simulated remote-provider configuration exercised consent, rejection, revocation and browser microphone denial. [Fresh-clone Chrome results, including 27 individual turns](voice-browser-results.json)

On the final PostgreSQL image, 95 tests passed in 22.65 seconds. The suite also exercises a clean migration, downgrade and re-upgrade, two seed runs, uniqueness and composite-foreign-key violations, stale approvals and authenticated downloads. The runner emitted one Starlette test-client deprecation warning. The host used Python 3.12.16 in the Linux container, FastAPI 0.116.1, Pydantic 2.11.7, SQLAlchemy 2.0.43 and Alembic 1.16.5.

## Spoken language confirmation

With the locale unset, whisper.cpp detected the independent synthetic Hindi name recording as Hindi. The API returned the spoken question “क्या हम हिंदी में बात करें?”, kept the locale null and left the application fields empty. A very short synthetic “जी हाँ” was misheard. On the initial implementation, auto-detect even decoded it as Korean. In that build the confirmation turn hinted the pending language to the recognizer, kept ambiguous words unconfirmed and accepted an explicit spoken language choice. In the final Docker endpoint test, the Hindi hint yielded an unclear transcription of “हिंदी में बात करो”; the locale remained null. A subsequent recording of “हिंदी” pinned hi-IN and advanced to service confirmation. This test used whisper.cpp and eSpeak NG from a macOS HTTP client. A separate Chrome permission test exercised a simulated cloud route for the pending Hindi hint and observed zero microphone accesses before consent.

The final source checkout (manifest SHA-256 `50960183ca55fcea20f5db5e5db7c3e067e4d2f2f3e1b7fb6983574dc3afc7e6`, 77 files at test time) started all three healthy services from a new volume with empty key settings. Its ₹15,000 sample → ₹16,500 editable correction produced the five-page application and one-page slip. Silence and new noise left the approved state unchanged. Both scratch projects and their temporary database volumes were removed after verification.


## English confirmation loop investigation

On the same 8 GB M1, five independent synthetic WAVs went through the native macOS CPU build of whisper.cpp v1.8.2, small Q5_1, with automatic language detection and one decode per recording. The CLI reported original-language transcription. No browser, human speaker or cloud provider was involved in this batch. The running page's public configuration at diagnosis reported whisper.cpp STT, eSpeak NG TTS and the keyless proposal adapter.

| Synthetic input | Whisper transcript | Detected language | Detector probability |
| --- | --- | --- | ---: |
| Hindi name, कमला देवी | मेरा नाम कमला देवी है | hi | 0.885379 |
| Tamil income, ₹10,000 | ஏன்னது வருமானம் 10,000 ரூப்பாய் | ta | 0.613423 |
| English form request, Asha Udaharan | Please write Aasha Udavaran on the form. | en | 0.986654 |
| Hindi confirmation, जी हाँ | 记下 | zh | 0.153432 |
| Hindi language choice, हिंदी | Hindi | en | 0.725593 |

The final row reproduces the reported English-language prompt with synthetic input. Whisper recognized the language's *name* and independently tagged the utterance English. The workflow now uses the explicitly named language for its confirmation question. For other automatic suggestions the adapter uses a reported probability above 0.5, where the candidate outweighs all other languages combined. The three longer recordings above met that threshold. The short affirmative did not. An English tag attached to a transcript written wholly with Hindi or Tamil letters also leaves the language unresolved. The adapter preserves the transcript for the workflow and uses one transcription per recording.

Saaras receives the original-language `transcribe` mode and either the selected language or `unknown`. When Sarvam supplies an optional detection probability it follows the same majority rule. Provider request-shape tests used a synthetic response. [Saaras REST request and response fields](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe)

## Configured Sarvam verification, 29 November 2026

The running server selected Saaras v4 for Hindi and English after its startup probes. Tamil and unpinned input used whisper.cpp. At 19:22 IST one additional real Saaras request sent the bundled synthetic Tamil income clip in original-language transcription mode with automatic language detection. The clip says ₹18,000. The service returned `en-IN` at probability 0.968 and the transcript “Kagandamadampaditla iram rubai sambadithen.” The application's parser read 18000 from the reference transcript and found no amount in the returned one. The Tamil probe therefore failed on both the detected language and the transcribed amount. The server retains local Tamil and automatic STT until all offered locales pass the synthetic automatic-language checks. This was a server-side HTTP test without a browser or human speaker.

In a separate authenticated FastAPI session, Hindi was explicitly selected and external voice consent granted. Two independent synthetic M1 recordings went through Saaras v4 on the regular microphone endpoint. The first returned “पिछले महीने मैंने 18,750 रुपये कमाए।” and proposed ₹18,750 at revision 14. The second returned “नहीं, पिछले महीने मैंने ₹10,000 कमाए।” and corrected the saved amount to ₹10,000 at revision 15. Both values awaited confirmation. A text “हाँ” confirmed ₹10,000 at revision 16. The actual private Bulbul v3/Shubh playback resources contained non-silent WAVs of 4.608 and 3.328 seconds; the second spoken text included “दस हज़ार रुपये”. These are audio durations. The deterministic parser handled both utterances. Confirmed deletion returned HTTP 204 and subsequent authenticated access returned 401. The test used scripted HTTP from macOS 27.2.1 with no browser or human listener.

## Keyless mobile language recovery, 29 November 2026

Headless Chrome 158.0.8127.38 ran the mobile page at 390 × 844 on macOS 27.2.1 arm64 against a separate backend with empty provider settings. The API advertised whisper.cpp and eSpeak NG. A labelled English sample triggered the language confirmation question. After reloading that session, the test selected हिन्दी, confirmed the service with हाँ, then switched to தமிழ் using the language selector. The Hindi and Tamil prompts matched the API replies, the confirmed service remained in the draft, and all three choices used text turns.

All nine browser checks passed. The main application session exported 29 diagnostic entries. Chrome's virtual microphone supplied silence, which the recorder capped at 24.875 seconds. Consent checks used simulated Sarvam routing, including a switch from local to external processing in an open tab. The test verified the retry reused the same recording and turn ID after explicit consent. [Browser run and per-turn diagnostics](voice-language-recovery.json) · [Test procedure](../frontend/tests/browser_checks.py)

Using a fresh session on the configured production page, a macOS HTTP client also uploaded the same independently synthesized “हिंदी” recording twice. The first decode returned `Hindi` from whisper.cpp and prompted for confirmation in Hindi. The second returned “हिंदी।” from Saaras and pinned Hindi. Two “हाँ” text turns confirmed service and jurisdiction separately. Saaras returned “मेरा नाम कमला देवी है।” on the subsequent recording. All five questions advanced, and their authenticated Bulbul playback links returned WAV audio.

## Gemini through LiteLLM, 29 November 2026

The pinned ARM64 gateway started with a generated private credential and accepted an authenticated model-list request. Its first real Flash proposal rejected an explicit temperature setting with HTTP 400. Sending the request with the model's default sampling settings returned `gemini-4-hydrogen` and a grounded `applicant_name` proposal of `Asha` for “Please write Asha on the form”. The response contained no approval or workflow decision. [Model documentation](https://aistudio.google.com/docs/models/gemini-4-hydrogen)

The deployed page selected the live gateway after startup. Three independent Chrome sessions each proposed the unconfirmed name Anita from a recording, with verified Saaras input and Bulbul playback. The final backend build also passed all 112 PostgreSQL and provider regression tests with credentials cleared (35.91 s, one Starlette test-client deprecation warning). [Browser times and adapter traces](voice-latency.md#measurements-with-server-credentials-29-november-2026)
