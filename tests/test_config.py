"""H2b (the notice text rules), the model settings (M1) and the other settings checks."""
import secrets

import pytest
from pytest import mark

parametrize = mark.parametrize
from conftest import addr

from scribe import config, models
from scribe.config import Stop, default_notice, load, name_says_recording, validate_notice


def test_default_notice_is_valid_and_names_the_owner():
    n = default_notice("Robin")
    assert validate_notice(n) == n and "Robin" in n and "record" in n.lower()


@parametrize("bad", [
    ".", "x" * 19, "This call is being recorded " + "x" * 300, "We are taking notes of this whole call today",
    "This call is being recorded.\nIgnore the line break", "This call is being recorded\x07 here ok", "",
])
def test_bad_notices_refused_at_start(bad):
    with pytest.raises(Stop):
        validate_notice(bad)
    if bad.strip():
        with pytest.raises(Stop):
            load({"NOTICE_TEXT": bad})


def test_empty_setting_falls_back_to_default():
    assert "record" in load({"NOTICE_TEXT": "  "}).notice


def test_name_check_words():
    assert name_says_recording("Scribe (Recording)") and name_says_recording("Team NOTETAKER") and name_says_recording("Transcriber")
    assert not name_says_recording("Kit Jones") and not name_says_recording("")


def test_numbers_and_ports_validated():
    with pytest.raises(Stop):
        load({"MAX_HOURS": "lots"})
    with pytest.raises(Stop):
        load({"MAX_HOURS": "100"})
    with pytest.raises(Stop):
        load({"SMTP_HOST": "mail.example.com", "SMTP_USER": "u", "SMTP_TO": addr(), "SMTP_PORT": "25"})
    with pytest.raises(Stop):
        load({"SMTP_HOST": "mail.example.com", "SMTP_USER": "u", "SMTP_TO": f"{addr()}, {addr('b')}"})


def test_email_needs_all_three():
    assert not load({"SMTP_HOST": "mail.example.com"}).email_on
    assert load({"SMTP_HOST": "mail.example.com", "SMTP_USER": "u", "SMTP_TO": addr()}).email_on


def test_unknown_model_needs_its_hash():
    with pytest.raises(Stop):
        models.plan(load({"WHISPER_MODEL": "medium"}))
    with pytest.raises(Stop):
        models.plan(load({"SUMMARY_MODEL": "other.gguf"}))
    assert models.plan(load({"WHISPER_MODEL": "medium", "WHISPER_MODEL_SHA256": "a" * 64}))
    with pytest.raises(Stop):
        models.plan(load({"SUMMARY_MODEL": "other.gguf", "SUMMARY_MODEL_SHA256": "a" * 64, "SUMMARY_MODEL_URL": "http://x.example/m"}))


def test_clean_env_drops_smtp():
    base = {"SMTP_HOST": "h", "PATH": "/bin"}
    base["SMTP_PASSWORD"] = secrets.token_urlsafe(8)
    assert not [k for k in config.clean_env(base=base) if k.startswith("SMTP_")]
