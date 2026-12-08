# Scribe: one image with Google Chrome, Xvfb, PulseAudio, ffmpeg, faster-whisper and llama.cpp. x86-64 only.
# Models are not in the image; they download on first run and are checked against scribe/models.lock.
FROM python:3.13.18-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp HF_HUB_OFFLINE=1 DISPLAY=:99 XDG_RUNTIME_DIR=/tmp/xdg PYTHONPATH=/app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg ffmpeg libgomp1 tzdata xvfb x11vnc \
       novnc websockify pulseaudio pulseaudio-utils fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

# Real Google Chrome from Google's signed apt repository. The key must contain Google's published fingerprint.
RUN curl -fsSL https://dl.google.com/linux/linux_signing_key.pub -o /tmp/google.pub \
    && gpg --show-keys --with-colons /tmp/google.pub | awk -F: '$1=="fpr"{print $10}' \
       | grep -qx EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 \
    && gpg --dearmor < /tmp/google.pub > /usr/share/keyrings/google-chrome.gpg \
    && echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-chrome.gpg] https://dl.google.com/linux/chrome/deb/ stable main" \
       > /etc/apt/sources.list.d/google-chrome.list \
    && apt-get update && apt-get install -y --no-install-recommends google-chrome-stable \
    && rm -rf /var/lib/apt/lists/* /tmp/google.pub \
    && mkdir -p /app && google-chrome-stable --version > /app/chrome-version
COPY --chmod=0644 chrome-policy.json /etc/opt/chrome/policies/managed/scribe.json

COPY requirements.txt /tmp/requirements.txt
RUN pip install --require-hashes --only-binary :all: --no-deps -r /tmp/requirements.txt && rm /tmp/requirements.txt

# llama.cpp release b12651, checked by SHA-256 before it is unpacked.
ARG LLAMA_URL=https://github.com/ggml-org/llama.cpp/releases/download/b12651/llama-b12651-bin-ubuntu-x64.tar.gz
ARG LLAMA_SHA256=17b242259181d5b1b1f7719aba27929700a8b0dab39bfaef1b971a992b397b38
RUN python - "$LLAMA_URL" "$LLAMA_SHA256" <<'PY'
import hashlib, sys, tarfile, urllib.request
url, want = sys.argv[1], sys.argv[2]
data = urllib.request.urlopen(url, timeout=120).read()
got = hashlib.sha256(data).hexdigest()
if got != want:
    sys.exit(f"llama.cpp download has SHA-256 {got}, expected {want}")
open("/tmp/llama.tar.gz", "wb").write(data)
with tarfile.open("/tmp/llama.tar.gz") as t:
    t.extractall("/tmp/llama", filter="data")
PY
RUN mkdir -p /app/llama && mv /tmp/llama/llama-b12651/* /app/llama/ && rm -rf /tmp/llama /tmp/llama.tar.gz \
    && /app/llama/llama-server --version

# Nothing runs as root at runtime. Fixed id 10001 so volumes can be given to it.
RUN groupadd -g 10001 scribe && useradd -u 10001 -g 10001 -d /tmp -s /usr/sbin/nologin scribe \
    && mkdir -p /data/profile /data/out /data/work /models && chown -R 10001:10001 /data /models

COPY scribe /app/scribe
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod 755 /app/entrypoint.sh && chmod -R a+rX /app
WORKDIR /app
USER scribe
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["--help"]

# The tests run in this image, so Chrome, Xvfb and PulseAudio are the real ones.
FROM base AS test
USER root
COPY requirements.txt requirements-test.txt /tmp/
RUN pip install --require-hashes --only-binary :all: --no-deps -r /tmp/requirements-test.txt \
    && apt-get update && apt-get install -y --no-install-recommends espeak-ng openssl \
    && rm -rf /var/lib/apt/lists/*
COPY tests /app/tests
COPY compose.yaml Dockerfile chrome-policy.json requirements.txt /app/
COPY .github /app/.github
RUN chmod -R a+rX /app
USER scribe

FROM base AS final
