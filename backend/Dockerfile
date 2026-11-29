FROM python:3.12-slim AS whisper-build
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates cmake g++ make \
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends pkg-config libopenblas-pthread-dev \
    && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:bcee25589bb8052d9e155369f6759a05729a2022d2a8085c1aa4345108523077 https://codeload.github.com/ggml-org/whisper.cpp/tar.gz/refs/tags/v1.8.2 /tmp/whisper.tar.gz
ARG SPEECH_NATIVE=ON
RUN mkdir /src && tar -xzf /tmp/whisper.tar.gz -C /src --strip-components=1 \
    && cmake -S /src -B /build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
       -DGGML_NATIVE=${SPEECH_NATIVE} -DGGML_BLAS=ON -DGGML_BLAS_VENDOR=OpenBLAS \
       -DGGML_OPENMP=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF \
    && cmake --build /build --target whisper-cli vad-speech-segments --parallel 2

FROM python:3.12-slim AS speech-models
COPY whisper/download_models.py /tmp/download_models.py
ARG WITH_WHISPER=1
RUN if [ "$WITH_WHISPER" = "1" ]; then python /tmp/download_models.py /models; \
    else python /tmp/download_models.py /models --vad-only; fi

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium
RUN apt-get update && apt-get install -y --no-install-recommends chromium fonts-noto-core \
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends espeak-ng ffmpeg icu-devtools \
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends libopenblas0-pthread \
    && rm -rf /var/lib/apt/lists/*
COPY --from=whisper-build /build/bin/whisper-cli /build/bin/vad-speech-segments /usr/local/bin/
COPY --from=whisper-build /src/LICENSE /usr/share/doc/whisper.cpp/LICENSE
COPY --from=speech-models /models /opt/nagrik/models
WORKDIR /app
COPY requirements.txt requirements-test.txt ./
RUN pip install --no-cache-dir -r requirements-test.txt
COPY . .
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
