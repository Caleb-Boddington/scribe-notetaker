"""Joining, the consent rules (H2) and the call loop, against a local page that mimics Meet. Headed Chrome under Xvfb."""
import json
import subprocess
from dataclasses import replace
import time

import pytest
from pytest import fixture, mark

parametrize = mark.parametrize
from conftest import FAST, needs_chrome

from scribe import config, join

pytestmark = needs_chrome

SCRIPT = [[1, "Robin", "Hello Kit"], [3, "Kit", "Hello Robin"]]


def audio_files(run_dir):
    return [p for p in run_dir.iterdir() if p.suffix == ".wav"]


def test_good_call_announces_then_records(call, meet, run_dir):
    r = call(script=SCRIPT, end="10")
    assert not isinstance(r, config.Stop), getattr(r, "message", "")
    assert r.reason == "call ended" and r.audio.exists()
    join_ev = meet.of("join")[0]
    assert join_ev["mic"] is False and join_ev["cam"] is False           # joined with mic and camera off
    assert not [e for e in meet.of("mic") + meet.of("cam") if e["on"]]   # nothing was ever switched on
    notice = meet.of("chat")[0]
    assert "record" in notice["text"].lower() and notice["at"] < r.started   # posted before ffmpeg started
    names = [json.loads(x)["name"] for x in r.captions.read_text().splitlines()]
    assert names[:2] == ["Robin", "Kit"]


@parametrize("chat", ["off", "disabled", "silent"])
def test_chat_notice_cannot_be_posted_so_the_bot_leaves_and_records_nothing(call, meet, run_dir, chat):
    r = call(chat=chat, end="8")
    assert isinstance(r, config.Stop) and r.code == 4
    assert audio_files(run_dir) == [] and not list(run_dir.glob("captions*"))
    assert meet.of("admitted")              # it did get in, so the check really ran after admission


def test_record_without_notice_when_the_owner_says_so(call, make_cfg, run_dir):
    r = call(settings=make_cfg(RECORD_WITHOUT_CHAT_NOTICE="yes"), chat="off", end="6")
    assert not isinstance(r, config.Stop) and r.audio.exists()


def test_wrongly_named_account_never_joins_or_records(call, meet, run_dir):
    r = call(name="Kit Jones", end="8")
    assert isinstance(r, config.Stop) and r.code == 3
    assert "must say it is recording" in r.message
    assert meet.of("join") == [] and audio_files(run_dir) == []


@parametrize("name", ["Scribe (recording)", "Team Notetaker", "Transcriber bot"])
def test_names_that_say_so_are_accepted(call, name):
    assert not isinstance(call(name=name, end="6"), config.Stop)


def test_signed_out_account_stops_with_a_clear_message(call, meet, run_dir):
    r = call(mode="signedout")
    assert isinstance(r, config.Stop) and "scribe login" in r.message and audio_files(run_dir) == []


def test_block_screen_stops_and_does_not_retry(call, meet, run_dir):
    r = call(mode="blocked")
    assert isinstance(r, config.Stop) and "does not try again" in r.message
    assert len(meet.of("load")) == 1 and meet.of("join") == []


def test_page_that_leaves_the_allowed_host_stops(call, meet, run_dir):
    r = call(redirect=f"http://localhost:{meet.port}/fake_meet.html")
    assert isinstance(r, config.Stop) and "not on meet.google.com" in r.message and meet.of("join") == []


def test_denied_and_never_admitted(call, meet):
    r = call(mode="denied")
    assert isinstance(r, config.Stop) and "did not let the bot in" in r.message
    slow = join.Timing(poll=0.3, ui_wait=5, admit_timeout=2, alone_secs=2, notice_wait=2)
    r = call(timing=slow, mode="never")
    assert isinstance(r, config.Stop) and "admitted" in r.message


def test_leaves_when_alone(call):
    r = call(people=[[0, 2], [1, 1]])
    assert not isinstance(r, config.Stop) and r.reason == "alone in the call"


def test_joiner_inside_the_gap_is_told_once_the_gap_is_over(call, meet):
    r = call(timing=replace(FAST, renotice_gap=1.0), chatpeople=[[0.3, 3]], end="10")
    assert not isinstance(r, config.Stop)
    posts = meet.of("chat")
    assert len(posts) == 2 and posts[1]["at"] - posts[0]["at"] >= 1.0 and posts[0]["text"] == posts[1]["text"]


def test_two_arrivals_inside_one_gap_get_one_repost(call, meet):
    r = call(timing=replace(FAST, renotice_gap=1.0), chatpeople=[[0.2, 3], [0.5, 4]], end="10")
    assert not isinstance(r, config.Stop)
    assert len(meet.of("chat")) == 2


def test_unreadable_count_falls_back_to_the_timer(call, meet, capsys):
    r = call(timing=replace(FAST, unreadable_secs=1.0, fallback_gap=2.0), nocount="1", end="10")
    assert not isinstance(r, config.Stop)
    assert len(meet.of("chat")) >= 2
    assert "repeated every 10 minutes" in capsys.readouterr().out


def test_maximum_length_ends_the_call(call, make_cfg):
    r = call(settings=make_cfg(MAX_HOURS="0.0006"))      # about two seconds
    assert not isinstance(r, config.Stop) and r.reason == "maximum length reached"


def test_the_recording_really_has_audio_from_the_sink(call, run_dir, tmp_path):
    wav = tmp_path / "t.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", str(wav)], check=True)
    import threading

    def play():
        for _ in range(100):
            if (run_dir / "audio.wav").exists():
                break
            time.sleep(0.1)
        subprocess.run(["paplay", "--device=meet", str(wav)])
    threading.Thread(target=play, daemon=True).start()
    r = call(end="10")
    assert r.audio.stat().st_size > 50000


# ---- guest mode (the default): no Google sign-in, the bot types its own name ----

@fixture
def guest(make_cfg):
    return make_cfg(GUEST="yes")


def test_guest_types_its_name_asks_to_join_and_announces(call, meet, guest):
    r = call(settings=guest, guest="1", end="8")
    assert not isinstance(r, config.Stop), getattr(r, "message", "")
    ev = meet.of("join")[0]
    assert ev["name"] == "Scribe (recording)" and ev["mic"] is False and ev["cam"] is False
    assert "record" in meet.of("chat")[0]["text"].lower() and meet.of("chat")[0]["at"] < r.started
    assert r.audio.exists()


def test_guest_name_can_be_changed_but_must_say_recording(call, meet, make_cfg):
    r = call(settings=make_cfg(GUEST="yes", BOT_NAME="Team Notetaker"), guest="1", end="6")
    assert not isinstance(r, config.Stop) and meet.of("join")[0]["name"] == "Team Notetaker"
    for bad in ("", "Kit Jones", "x" * 70, "Scribe\n(recording)"):
        if bad.strip():
            with pytest.raises(config.Stop):
                config.load({"BOT_NAME": bad})


def test_guest_with_chat_off_leaves_and_records_nothing(call, meet, guest, run_dir):
    r = call(settings=guest, guest="1", chat="off", end="8")
    assert isinstance(r, config.Stop) and r.code == 4 and audio_files(run_dir) == []


def test_guest_blocked_by_the_meeting_points_to_login(call, meet, guest, run_dir):
    r = call(settings=guest, mode="noguest")
    assert isinstance(r, config.Stop) and "scribe login" in r.message and meet.of("join") == []


def test_guest_leaves_no_profile_behind(call, meet, guest, cfg, tmp_path):
    import glob
    before = set(glob.glob("/tmp/guest-*"))
    call(settings=guest, guest="1", end="6")
    assert set(glob.glob("/tmp/guest-*")) == before
    assert list((cfg.profile).iterdir()) == []
