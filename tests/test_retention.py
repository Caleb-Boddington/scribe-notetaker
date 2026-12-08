"""M8: recordings do not outlive the note; a failure keeps the folder and says so; old folders go."""
import os
import time
from datetime import datetime

import pytest

from scribe import join, main


def fake_run(cfg, tmp_work):
    d = tmp_work / "run1"
    d.mkdir(parents=True)
    audio, caps = d / "audio.wav", d / "captions.jsonl"
    audio.write_bytes(b"RIFF")
    caps.write_text("{}\n")
    return d, join.Result(audio=audio, captions=caps, started=time.time() - 120, ended=time.time(), reason="call ended")


def words(audio, captions, cfg):
    return [{"t": 1.0, "who": "Robin", "text": "Hello there"}]


def llm(cfg, prompts, then=None):
    return ["## Summary\n\nThey said hello."]


def test_success_deletes_the_whole_work_folder(cfg):
    d, res = fake_run(cfg, cfg.work)
    path = main.process(cfg, res, d, ask_fn=llm, whisper=words)
    assert path.exists() and not d.exists()
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert "Robin" in path.read_text()


def test_keep_audio_keeps_only_the_audio(make_cfg):
    cfg = make_cfg(KEEP_AUDIO="1")
    d, res = fake_run(cfg, cfg.work)
    main.process(cfg, res, d, ask_fn=llm, whisper=words)
    assert [p.name for p in d.iterdir()] == ["audio.wav"]


def test_failure_keeps_the_folder_and_says_where(cfg, monkeypatch, capsys):
    d, res = fake_run(cfg, cfg.work)

    def boom(*a):
        raise RuntimeError("whisper fell over")
    monkeypatch.setattr(join, "run_call", lambda *a, **k: res)
    monkeypatch.setattr(main.transcribe, "transcribe", boom)
    monkeypatch.setattr(main.models, "ensure", lambda c: None)
    monkeypatch.setattr(main, "wait_until", lambda s: None)
    from datetime import datetime, timedelta, timezone
    soon = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()
    args = main.parser().parse_args(["join", "--url", "https://meet.google.com/abc-defg-hij", "--start", soon])
    assert main.cmd_join(args, cfg) == 6
    out = capsys.readouterr().out
    assert "holds a recording" in out and "RuntimeError" in out
    assert d.exists() and "abc-defg-hij" not in out


def test_start_removes_old_work_folders_only(cfg):
    old, new = cfg.work / "old", cfg.work / "new"
    old.mkdir(parents=True)
    new.mkdir()
    ago = time.time() - 8 * 86400
    os.utime(old, (ago, ago))
    main.tidy_work(cfg)
    assert not old.exists() and new.exists()


def test_logs_and_messages_never_carry_the_whole_meeting_code(cfg, capsys, monkeypatch):
    from scribe import config
    monkeypatch.setattr(main.models, "ensure", lambda c: None)
    monkeypatch.setattr(main, "wait_until", lambda s: None)
    monkeypatch.setattr(join, "run_call", lambda *a, **k: (_ for _ in ()).throw(config.Stop("no", 5)))
    from datetime import datetime, timedelta, timezone
    soon = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()
    args = main.parser().parse_args(["join", "--url", "https://meet.google.com/abc-defg-hij", "--start", soon])
    with pytest.raises(config.Stop):
        main.cmd_join(args, cfg)
    assert "defg" not in capsys.readouterr().out
    assert not any(cfg.work.iterdir())     # nothing was recorded, so nothing is left
