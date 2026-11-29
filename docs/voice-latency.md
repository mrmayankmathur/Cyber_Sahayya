# Voice latency measurements

The browser clock starts when push-to-talk is released and stops on the first `playing` event for the downloaded reply. This includes WAV encoding, multipart upload, speech recognition, dialogue processing, synthesized speech, download and browser startup. For synthetic WAVs, the report also estimates time from the end of voicing. It adds the file's quiet tail after its last 10 ms window above −45 dBFS and the delay from file completion to button release. The physical time at which sound reaches a listener requires a separate microphone/speaker loopback test.

Each attempt creates a fresh private session, pins its language, opens the specified field, presses the page's microphone button, plays a synthetic mono PCM16 WAV through a browser MediaStream and releases the button. Chrome's virtual output device drives its playback clock. The recorder, authenticated multipart endpoint, STT, parser and TTS all run through the normal application. The script captures the exact paths reported by the turn and deletes the session in a `finally` block. An incorrect transcript or a playback failure remains in the results.

## Keyless run

This benchmark used the earlier local speech build. The current deployment uses Sarvam for microphone input and spoken replies. [Current voice setup](../README.md#speech-paths)

Runs used macOS 27.2.1 on an 8 GB Apple M1 with Google Chrome 158.0.8127.38 headless, the production Next.js page at port 3000, and the CPU-only ARM64 Docker backend. Every successful playback used whisper.cpp small-q5_1 and eSpeak NG, with the actual synthesizer confirmed from the audio response header. Raw timings, transcripts, field values, OS, browser and paths are recorded per attempt in [the result file](voice-latency-results.jsonl).

| Actual path | Recordings / sessions | Target | Estimated end of voicing → first playing, median (range) | Release → first playing, median (range) | Within target from estimated end of voicing |
| --- | ---: | ---: | --- | --- | ---: |
| Deterministic amount parser, Hindi and Tamil | 5 / 4 | 3 s | **17.036 s** (7.128–18.473) | **16.814 s** (6.925–18.236) | 0/5 |
| Mock field proposal, English | 3 / 3 | 7 s | **6.809 s** (6.680–9.840) | **6.568 s** (6.444–9.600) | 2/3 |
| Live Gemini 4 Hydrogen via LiteLLM | 0 / 0 | 7 s | Unmeasured | Unmeasured | — |

**Hindi.** One session proposed ₹5,000 at revision 2, then corrected it to ₹10,000 at revision 3. Both responses retained the pending confirmation. The final playback said “इस अवधि की रकम — दस हज़ार रुपये। क्या यह सही है?” The two release times were 18.136 s and 16.814 s. In another session a held-out ₹18,750 recording was correctly proposed and read back in 18.236 s.

**Tamil.** Two independent sessions started with ₹10,000 entered as text. The same held-out recording corrected both to ₹9,000 with spoken “ஒன்பதாயிரம் ரூபாய்” in 7.987 s and 6.925 s from release.

**English.** The synthetic request “Please write Anita on my form” reached the mock proposal path in each of three sessions. All three proposed Anita and played the read-back. The server had no verified Gemini key during these runs.

**Earlier failures.** The raw results include nine sessions and eleven microphone recordings across incremental builds. The table above includes the eight recordings whose effective code paths match the release. An earlier Hindi ₹18,750 recording yielded “पिछली महीने मैंने अथारे हदार साथ सो पचास रुपे कमाए.” The engine proposed an incorrect, unconfirmed ₹50 after 23.148 s. A regression now requires clarification and no field changes for that exact transcript, including when a model proposes the trailing ₹50. Clearly spoken ₹50 still parses. In a separate early paired trial, “मैंने 5 हाजार रुपे कमाए” initially produced a clarification (25.476 s). The following ₹10,000 was the first amount saved (17.945 s). After adding the exact thousand spelling हाजार to the general number parser, the same pair passed in one fresh session; the values and times are included above.

## Reproduce

Start the stack with `docker compose up --build -d`. Use Python Playwright (included in the backend requirements), run `playwright install chromium` if needed, and provide the path to a synthetic WAV. These examples send synthetic microphone audio through STT without a sample ID.

```sh
python scripts/voice_latency.py --locale ta-IN --field amount --prior 10000 \
  --expected 9000 --wav /path/to/synthetic-nine-thousand.wav \
  --attempts 3 --out /tmp/ta-correction.jsonl
python scripts/voice_latency.py --locale en-IN --field name --expected Anita \
  --wav /path/to/synthetic-please-write-anita.wav --attempts 3 --out /tmp/en-proposal.jsonl
```

Use `--chrome /path/to/chrome` for a particular browser build. A Mac with the Samantha voice can recreate the English proposal stimulus:

```sh
say -v Samantha -r 145 -o /tmp/please-write-anita.aiff 'Please write Anita on my form.'
afconvert -f WAVE -d LEI16@16000 -c 1 /tmp/please-write-anita.aiff /tmp/please-write-anita.wav
```

For a two-recording correction in a single session, add `--prior-wav /path/to/first-utterance.wav` and its expected `--prior` value. The JSON includes the first recording, its transcript, and whether the same field was successfully corrected by the second recording.

The cloud test requires a server with verified Sarvam or Gemini credentials. For a synthetic WAV sent to an external speech service, pass `--external-synthetic` to grant session consent. The per-attempt `llm_path` shows whether the server used the deterministic parser, a mock proposal, or the verified LiteLLM/Gemini route.

The other held-out inputs use the same `say` and `afconvert` commands with these voices and scripts. Per-attempt results include the WAV digest.

| Locale and field | macOS voice | Words/minute | Synthetic utterance |
| --- | --- | ---: | --- |
| Hindi amount | Lekha | 145 | पिछले महीने मैंने अठारह हज़ार सात सौ पचास रुपये कमाए। |
| Hindi paired amount | Lekha | 145 | मैंने पाँच हज़ार रुपये कमाए। |
| Hindi correction | Lekha | 155 | नहीं, पिछले महीने मैंने दस हज़ार रुपये कमाए। |
| Hindi name | Lekha | 145 | मेरा नाम कमला देवी है। |
| Tamil amount | Vani | 145 | எனது வருமானம் பத்தாயிரம் ரூபாய். |
| Tamil correction | Vani | 145 | இல்லை, எனது வருமானம் ஒன்பதாயிரம் ரூபாய். |

## Measurements with server credentials, 29 November 2026

The production page on the same 8 GB M1 and Chrome 158 used Saaras v4 and Bulbul v3/Shubh for two Hindi recordings in one session. The browser measured **4.552 s** from estimated end of speech to first playback for ₹18,750 and **5.015 s** for the correction to ₹10,000 (median **4.784 s**, 0/2 within the 3 s target). Release to playback took 4.293 s and 4.603 s. The listener-facing text for the corrected amount contained “दस हज़ार रुपये”. Both responses came through the deterministic parser.

An earlier pair recorded during a Docker build took 23.013 s and 20.175 s. Its second file says ₹17,500 and the application returned ₹17,500. The benchmark invocation expected ₹10,000 in error. The later run above selected the intended correction recording. Both browser runs used synthetic audio and confirmed session deletion. [Cloud browser results](voice-cloud-results.jsonl)

Three fresh English sessions sent “Please write Anita on my form” through Saaras v4, Gemini 4 Hydrogen via LiteLLM, and Bulbul v3/Shubh. Each proposed `Anita` and requested confirmation. Estimated end of speech to first playback took **4.716 s**, **4.913 s** and **6.915 s** (median **4.913 s**, 3/3 within the 7 s target). Release to playback took 4.476 s, 4.676 s and 6.678 s. All three test sessions were deleted. The first benchmark process needed an interrupt during browser shutdown after saving both results. The runner then delegated shutdown to Playwright's context manager, and the third run exited normally. [Per-turn traces](voice-cloud-results.jsonl)
