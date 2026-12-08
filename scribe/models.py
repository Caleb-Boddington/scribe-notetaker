"""Download and check the models. A model file is code you run, so each one is checked against a SHA-256 written in
models.lock (or in your settings for a model you chose). A file that does not match is deleted and nothing loads."""
import hashlib
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import Stop

LOCK = Path(__file__).with_name("models.lock")


def lock_entries(path=LOCK):
    out = []
    for line in Path(path).read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            kind, name, rel, sha, url = line.split()
            out.append({"kind": kind, "name": name, "path": rel, "sha256": sha, "url": url})
    return out


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url, sha, dest, opener=urllib.request.urlopen):
    """Download to <file>.part, check the hash, then rename. A wrong file is deleted, never kept."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if sha256_of(dest) == sha:
            return False
        dest.unlink()
    if not url:
        raise Stop(f"{dest.name} is missing or does not match its SHA-256. Put the right file in the models folder.", 6)
    part = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    print(f"models: downloading {dest.name}", flush=True)
    try:
        with opener(url, timeout=60) as r, open(part, "wb") as f:
            shown, got = time.monotonic(), 0
            while block := r.read(1 << 20):
                h.update(block)
                f.write(block)
                got += len(block)
                if time.monotonic() - shown >= 30:
                    shown = time.monotonic()
                    print(f"models: {dest.name}: {got >> 20} MB", flush=True)
    except (urllib.error.URLError, OSError) as e:
        part.unlink(missing_ok=True)
        raise Stop(f"Could not download {dest.name} ({type(e).__name__}).", 6) from None
    if h.hexdigest() != sha:
        part.unlink(missing_ok=True)
        raise Stop(f"{dest.name} downloaded with the wrong SHA-256, so it was deleted. Nothing was loaded.", 6)
    part.replace(dest)
    return True


def plan(s, entries=None):
    """[(url, sha256, dest)] for the models these settings need."""
    entries = lock_entries() if entries is None else entries
    todo = []
    whisper = [x for x in entries if x["kind"] == "whisper" and x["name"] == s.whisper_model]
    if whisper:
        todo += [(x["url"], x["sha256"], s.models / x["path"]) for x in whisper]
    elif s.whisper_sha256:
        todo.append(("", s.whisper_sha256, s.models / f"whisper-{s.whisper_model}" / "model.bin"))
    else:
        raise Stop(f"WHISPER_MODEL {s.whisper_model} is not in models.lock, so WHISPER_MODEL_SHA256 must be set.", 2)
    gguf = [x for x in entries if x["kind"] == "summary" and x["name"] == s.summary_model]
    if gguf and not s.summary_url:
        todo += [(x["url"], x["sha256"], s.models / x["path"]) for x in gguf]
    elif s.summary_sha256:
        if s.summary_url and not s.summary_url.startswith("https://"):
            raise Stop("SUMMARY_MODEL_URL must start with https://.", 2)
        todo.append((s.summary_url, s.summary_sha256, s.models / s.summary_model))
    else:
        raise Stop(f"SUMMARY_MODEL {s.summary_model} is not in models.lock, so SUMMARY_MODEL_SHA256 must be set.", 2)
    return todo


def check_settings(s):
    """Refuse to start on a model setting that has no hash. No network."""
    plan(s)


def ensure(s):
    for url, sha, dest in plan(s):
        fetch(url, sha, dest)
