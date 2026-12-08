"""M1: every model file is pinned to a commit and a hash in the repo, checked before it is used, and never fetched by the loader."""
import hashlib
import re
from pathlib import Path

import pytest

from scribe import models
from scribe.config import Stop

ROOT = Path(__file__).parent.parent


class Body:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def read(self, n):
        out, self.pos = self.data[self.pos:self.pos + n], self.pos + n
        return out

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_lock_file_pins_a_commit_and_a_hash_for_every_file():
    entries = models.lock_entries()
    assert entries
    for e in entries:
        assert re.fullmatch(r"[0-9a-f]{64}", e["sha256"])
        assert re.match(r"https://huggingface\.co/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/", e["url"]), e["url"]


def test_good_download_is_renamed_and_wrong_one_is_deleted(tmp_path):
    data = b"model bytes"
    dest = tmp_path / "m.bin"
    assert models.fetch("https://x.example/m", hashlib.sha256(data).hexdigest(), dest, opener=lambda *a, **k: Body(data))
    assert dest.read_bytes() == data and not (tmp_path / "m.bin.part").exists()
    bad = tmp_path / "bad.bin"
    with pytest.raises(Stop):
        models.fetch("https://x.example/m", "0" * 64, bad, opener=lambda *a, **k: Body(data))
    assert not bad.exists() and not (tmp_path / "bad.bin.part").exists()


def test_an_existing_file_with_the_wrong_hash_is_not_trusted(tmp_path):
    dest = tmp_path / "m.bin"
    dest.write_bytes(b"tampered")
    with pytest.raises(Stop):
        models.fetch("", hashlib.sha256(b"original").hexdigest(), dest)
    assert not dest.exists()


def test_the_loader_cannot_download():
    t = (ROOT / "scribe" / "transcribe.py").read_text()
    assert "local_files_only=True" in t and 'WhisperModel("' not in t
    assert "HF_HUB_OFFLINE=1" in (ROOT / "Dockerfile").read_text()
