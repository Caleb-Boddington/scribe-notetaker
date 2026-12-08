"""Speech to text with faster-whisper (a local model, never downloaded here), then caption names matched by time."""
import io
import json
import subprocess
import wave
from pathlib import Path

from .config import clean_env

LAG = 2.0       # captions appear a moment after the words are spoken
TAIL = 0.5
GAP = 6.0       # a pause longer than this ends one person's turn in the caption log


def load_spans(captions_path):
    """{name: [(start, end)]} in seconds from the recording start, from the caption log."""
    events = []
    p = Path(captions_path)
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                e = json.loads(line)
                events.append((float(e["t"]), str(e["name"])))
            except (ValueError, KeyError, TypeError):
                continue
    events.sort()
    spans, cur = {}, None
    for t, name in events:
        if cur and cur[0] == name and t - cur[2] <= GAP:
            cur[2] = t
            continue
        if cur:
            spans.setdefault(cur[0], []).append((cur[1] - LAG, cur[2] + TAIL))
        cur = [name, t, t]
    if cur:
        spans.setdefault(cur[0], []).append((cur[1] - LAG, cur[2] + TAIL))
    return spans


def speaker_for(a, b, spans):
    best, most = "Unknown speaker", 0.0
    for who, iv in spans.items():
        o = sum(max(0.0, min(b, e) - max(a, s)) for s, e in iv)
        if o > most:
            best, most = who, o
    return best


def assign(words, spans):
    """words: [(start, end, text)] -> lines [{t, end, who, text}], one per run of the same speaker."""
    lines = []
    for a, b, text in words:
        who = speaker_for(a, b, spans)
        if who == "Unknown speaker" and lines and a - lines[-1]["end"] < 2:
            who = lines[-1]["who"]
        if lines and lines[-1]["who"] == who and a - lines[-1]["end"] < 2:
            lines[-1]["text"] += text
        else:
            lines.append({"t": round(a, 1), "who": who, "text": text.strip()})
        lines[-1]["end"] = b
    for ln in lines:
        ln["text"] = ln["text"].strip()
    return [ln for ln in lines if ln["text"]]


def run_whisper(audio, cfg):
    import numpy as np
    from faster_whisper import WhisperModel
    # ffmpeg decodes (faster-whisper's own decoder is not used) to 16 kHz mono wav
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(audio), "-ac", "1", "-ar", "16000", "-f", "wav", "-"],
                         check=True, capture_output=True, env=clean_env()).stdout
    with wave.open(io.BytesIO(out)) as w:
        samples = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
    model = WhisperModel(str(cfg.models / f"whisper-{cfg.whisper_model}"), device="cpu", compute_type="int8",
                         cpu_threads=cfg.cpu_threads, local_files_only=True)
    segs, _ = model.transcribe(samples, language=cfg.language, word_timestamps=True,
                               vad_filter=True, condition_on_previous_text=False)
    return [(w.start, w.end, w.word) for s in segs for w in (s.words or [])]


def transcribe(audio, captions, cfg):
    return assign(run_whisper(audio, cfg), load_spans(captions))
