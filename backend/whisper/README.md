# Archived local speech trials

These measurements describe an earlier CPU-only prototype. Its image built the tools and downloaded the two models listed below. The current backend uses Sarvam for recognition and synthesis and excludes this directory from its Docker build. [Current voice setup](../../README.md#speech-paths)

| Component | Pinned artifact | SHA-256 |
| --- | --- | --- |
| whisper.cpp CPU CLI and VAD tool | [v1.8.2 source archive](https://codeload.github.com/ggml-org/whisper.cpp/tar.gz/refs/tags/v1.8.2) | `bcee25589bb8052d9e155369f6759a05729a2022d2a8085c1aa4345108523077` |
| Multilingual Whisper small, Q5_1 | [181 MiB GGML weights](https://huggingface.co/ggerganov/whisper.cpp/blob/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-small-q5_1.bin) | `ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb` |
| Silero speech activity detector v5.1.2 | [GGML weights](https://huggingface.co/ggml-org/whisper-vad/blob/9ffd54a1e1ee413ddf265af9913beaf518d1639b/ggml-silero-v5.1.2.bin) | `29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf` |

On the host that will run the app, `docker compose build backend` builds whisper.cpp for that CPU and links OpenBLAS. For images distributed to potentially different CPUs, build with `--build-arg SPEECH_NATIVE=OFF`. To build a smaller image, pass `--build-arg WITH_WHISPER=0`. The detector, labelled recordings, text entry and dynamic local playback remain available.

For native Apple Silicon, install CMake, FFmpeg and eSpeak NG. Unpack the verified whisper.cpp archive above, then build from inside that source directory.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON -DGGML_METAL=OFF -DGGML_BLAS=ON -DGGML_BLAS_VENDOR=Apple
cmake --build build --target whisper-cli vad-speech-segments --parallel 2
export PATH="$PWD/build/bin:$PATH"
```

From the app checkout run `python3.12 backend/whisper/download_models.py /path/to/models` once and export `NAGRIK_MODEL_DIR=/path/to/models`. The installer checks the content even when a target file already exists.

The six bundled WAV files were generated with eSpeak NG 1.52.0, 145 words per minute, with voices `hi`, `en` and `ta`. The sample adapter requires an explicit sample ID and the matching bytes. Free recordings always use the selected recognizer. New eSpeak replies use the current turn's spoken text and 150 words per minute. [Sample manifest](../fixtures/speech/manifest.json) · [eSpeak NG languages](https://github.com/espeak-ng/espeak-ng/blob/master/docs/languages.md)

## M1 component trials

On 29 November 2026 the test machine was an 8 GB Apple M1 MacBook Air running macOS 27.2.1 (26B131). Docker Desktop used Debian Linux arm64 with eight virtual CPUs and 3.825 GiB available. These CLI trials used synthetic Apple voices, one trial per table cell, with no browser, cloud calls or human listener. The WAVs bypassed the labelled sample adapter. The separate browser report measures through first playback. [Browser latency trials](../../docs/voice-latency.md) · [Component and language coverage](../../docs/voice-verification.md)

Both production builds use whisper.cpp v1.8.2 small Q5_1 on CPU, with four threads, one greedy decode, one best candidate, temperature fallback disabled and no translation. Native macOS used Accelerate with Metal disabled. Linux used OpenBLAS, detected NEON/FP16/DOTPROD, and had OpenMP disabled. Silero v5.1.2 filters microphone bytes before transcription. The final settings keep the full 1,500-frame encoder context for Hindi and detection. English and Tamil retain the entire clip plus two seconds of padding, with a 768-frame minimum and 1,500-frame maximum.

| Intended answer | Native macOS, full 1,500-frame encoder, CLI seconds | Linux Docker, tuned build |
| --- | --- | --- |
| Hindi ₹18,750 | Recognized `18,750`, 4.120 s | Full context recognized `18,750` in 22.634 s. CLI reported 2.698 s model load and 18.338 s encoder time. At 768 frames it produced `अथारे हाद्थार साथ सो पचास` and lost the amount. |
| Hindi correction to ₹10,000 | Recognized `दस हजार`, 4.084 s | Recognized `दस हजार` with 768 frames in 29.559 s. The earlier generic Linux build also recognized it with the full window in 16.790 s. |
| Hindi name कमला देवी | Exact native spelling, 3.452 s | Exact at 768 frames in 11.722 s. The earlier generic Linux build also returned the exact spelling with the full window in 12.623 s. |
| Tamil ₹10,000 → ₹9,000 | Recognized `10,000` and `9000`, 3.574 s and 3.639 s | Final 768-frame setting recognized both numbers in 10.968 s and 12.532 s. The dialogue engine proposed and corrected the amount. The spoken reply contained `ஒன்பதாயிரம் ரூபாய்`. |
| English ₹23,000 → ₹22,000 | Both amounts correct, 3.482 s and 3.511 s | Final 768-frame setting recognized ₹23,000 in 15.122 s. |

The native column times Whisper alone, one process per clip. Linux's 22.634 s figure is Whisper's own timer. Other Linux figures include decoding and the speech gate. Variability during builds on this memory-constrained host was substantial.

A separate full-window native trial misheard the English name “Asha Udaharan” as “Aasha Udavaran”. The early three-beam native decoder also mangled Hindi ₹17,500 and Tamil ₹18,000 and ₹17,000. The parser asked for clarification on those corrupted amounts. In a short confirmation trial the native decoder returned `हाँ` for Hindi and `அம்!` for Tamil `ஆம்`. These results leave name spelling, corrections and one-word confirmations for human acceptance.

In a network-disabled Docker session the three eSpeak voices produced new non-silent WAVs for off-fixture replies. The generation times for English, Hindi and Tamil were 35 ms, 17 ms and 19 ms. The resulting clips lasted 3.22 s, 2.81 s and 3.41 s. Silence and seeded white noise were rejected by the speech gate before Whisper. The six automated checks cover paired sample IDs and bytes, duration, silence, white noise and dynamic synthesis.

Regenerate the five Hindi and Tamil trial files on a Mac with the Lekha and Vani voices. These commands reproduced the original AIFF audio payloads byte for byte.

```sh
mkdir -p /tmp/nagrik-asr-trials
cd /tmp/nagrik-asr-trials
say -v Lekha -r 145 -o hi-amount.aiff 'पिछले महीने मैंने अठारह हज़ार सात सौ पचास रुपये कमाए।'
say -v Lekha -r 155 -o hi-correction.aiff 'नहीं, पिछले महीने मैंने दस हज़ार रुपये कमाए।'
say -v Lekha -r 145 -o hi-name.aiff 'मेरा नाम कमला देवी है।'
say -v Vani -r 145 -o ta-amount.aiff 'எனது வருமானம் பத்தாயிரம் ரூபாய்.'
say -v Vani -r 145 -o ta-correction.aiff 'இல்லை, எனது வருமானம் ஒன்பதாயிரம் ரூபாய்.'
for utterance in *.aiff
do
  afconvert -f WAVE -d LEI16@16000 -c 1 "$utterance" "${utterance%.aiff}.wav"
done
```
