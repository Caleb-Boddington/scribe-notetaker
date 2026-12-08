import json
import shutil
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from pytest import fixture

from scribe import config, join

HERE = Path(__file__).parent
CHROME = Path("/opt/google/chrome/chrome")


def addr(local="a"):
    return f"{local}{chr(64)}example.com"


def pulse_up():
    try:
        return subprocess.run(["pactl", "info"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


needs_chrome = pytest.mark.skipif(not CHROME.exists() or not pulse_up(), reason="needs Chrome, Xvfb and PulseAudio (the built image)")
needs_models = pytest.mark.skipif(not (Path("/models/whisper-small/model.bin").exists()
                                       and Path("/models/Qwen3.5-4B-Q4_K_M.gguf").exists()),
                                  reason="needs the models in /models")


class FakeMeet:
    """Serves fake_meet.html and records every event the page posts."""

    def __init__(self):
        events = self.events = []
        page = (HERE / "fake_meet.html").read_bytes()

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(page)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                events.append({**json.loads(body), "at": time.time()})
                self.send_response(204)
                self.end_headers()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self, **params):
        q = {k: v if isinstance(v, str) else json.dumps(v) for k, v in params.items()}
        return f"http://127.0.0.1:{self.port}/fake_meet.html?{urllib.parse.urlencode(q)}"

    def of(self, kind):
        return [e for e in self.events if e["type"] == kind]


@fixture
def meet():
    m = FakeMeet()
    yield m
    m.server.shutdown()


@fixture
def make_cfg(tmp_path):
    def make(**env):
        for d in ("data/profile", "data/out", "data/work", "models"):
            (tmp_path / d).mkdir(parents=True, exist_ok=True)
        return config.load({"SCRIBE_DATA": str(tmp_path / "data"), "SCRIBE_MODELS": "/models" if Path("/models").exists() else str(tmp_path / "models"),
                            "OWNER_NAME": "Robin", "MAX_HOURS": "0.01", **env})
    return make


@fixture
def cfg(make_cfg):
    return make_cfg()


FAST = join.Timing(poll=0.3, ui_wait=5, admit_timeout=15, alone_secs=2, notice_wait=2, renotice_gap=1, end_confirm=2)


@fixture
def run_dir(tmp_path):
    d = tmp_path / "data" / "work" / "run1"
    d.mkdir(parents=True, exist_ok=True)
    return d


@fixture
def call(meet, cfg, run_dir):
    """Run one call against the fake page. Returns (result or Stop, run_dir)."""
    def go(timing=FAST, settings=None, **params):
        try:
            return join.run_call(settings or cfg, meet.url(**params), run_dir, allowed_host="127.0.0.1", timing=timing)
        except config.Stop as e:
            return e
    return go
