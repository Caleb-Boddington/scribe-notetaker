"""One whole run: the bot joins the local page, a generated speech file is played into the call sink, and the note
comes out with two named speakers. Needs the built image, the models in /models and a few minutes."""
import subprocess
import threading
import time

from conftest import needs_chrome, needs_models

from scribe import join, main

pytestmark = [needs_chrome, needs_models]

FIRST = "Hello Kit. Thanks for joining. Let us go over the plan for the product launch next month."
SECOND = "Thank you Robin. I will send the budget figures to the team by Friday, and we agree to launch in March."


def say(voice, text, out):
    subprocess.run(["espeak-ng", "-v", voice, "-s", "140", "-w", str(out), text], check=True)


def seconds(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out)


def test_two_named_speakers_in_the_note(tmp_path, meet, cfg, run_dir):
    a, s, both = tmp_path / "first.wav", tmp_path / "second.wav", tmp_path / "both.wav"
    say("en-us+m3", FIRST, a)
    say("en-us+f3", SECOND, s)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(a), "-f", "lavfi", "-t", "1.5", "-i", "anullsrc=r=22050:cl=mono",
                    "-i", str(s), "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1", str(both)], check=True)
    la, ls = seconds(a), seconds(s)
    script = [[1.0, "Robin", FIRST[:30]], [la * 0.8, "Robin", FIRST], [la + 2.0, "Kit", SECOND[:30]], [la + 1.5 + ls * 0.8, "Kit", SECOND]]

    def play():
        for _ in range(200):
            if (run_dir / "audio.wav").exists():
                break
            time.sleep(0.1)
        subprocess.run(["paplay", "--device=meet", str(both)])
    threading.Thread(target=play, daemon=True).start()

    timing = join.Timing(poll=0.5, ui_wait=10, admit_timeout=30, alone_secs=30, notice_wait=3)
    res = join.run_call(cfg, meet.url(script=script, end=str(la + ls + 6)), run_dir, allowed_host="127.0.0.1", timing=timing)
    assert res.reason == "call ended" and res.audio.stat().st_size > 100000

    path = main.process(cfg, res, run_dir)
    note = path.read_text()
    print(note)
    assert "**Robin:**" in note and "**Kit:**" in note
    assert "## Summary" in note and "## Actions" in note and "## Transcript" in note
    assert not run_dir.exists()                                    # recording and captions are gone
    assert oct(path.stat().st_mode & 0o777) == "0o600"
