"""scribe: the command line. `scribe join --url <meet link> --start <time>` and `scribe login`."""
import argparse
import dataclasses
import os
import shutil
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, config, join, models, output, summarise, transcribe
from .config import Stop


def parser():
    p = argparse.ArgumentParser(
        prog="scribe", description="Join a Google Meet call as a visible notetaker, record it, and write a Markdown note.",
        epilog="Settings are environment variables; see .env.example and the README.")
    p.add_argument("--version", action="store_true", help="print the Scribe and Chrome versions")
    sub = p.add_subparsers(dest="cmd")
    j = sub.add_parser("join", help="join one call at a start time")
    j.add_argument("--url", default=os.environ.get("MEET_URL"), help="https://meet.google.com/abc-defg-hij (or MEET_URL)")
    j.add_argument("--start", default=os.environ.get("START_AT"),
                   help="start time with a zone, for example 2026-12-06T10:00:00+00:00 (or START_AT)")
    j.add_argument("--guest", action="store_true",
                   help="join as a guest with no sign-in instead of as the spare account saved by 'scribe login' (or GUEST=yes); "
                        "Google refused guests in testing")
    sub.add_parser("login", help="sign the bot's spare Google account in once (see the README)")
    return p


def chrome_version(app=Path("/app")):
    try:
        return (app / "chrome-version").read_text().strip()
    except OSError:
        return "not installed here"


def tidy_work(cfg, now=None):
    """Every start removes work folders older than KEEP_FAILED_DAYS."""
    now = now or time.time()
    if cfg.work.is_dir():
        for d in cfg.work.iterdir():
            if d.is_dir() and now - d.stat().st_mtime > cfg.keep_failed_days * 86400:
                shutil.rmtree(d, ignore_errors=True)


def wait_until(start):
    target = start.timestamp() - 60
    first = True
    while (left := target - time.time()) > 0:
        if first:
            print(f"waiting until a minute before {start:%Y-%m-%d %H:%M} UTC", flush=True)
            first = False
        time.sleep(min(left, 30))


def process(cfg, res, run_dir, ask_fn=None, whisper=None):
    """Audio to note. The whole work folder goes afterwards (only the audio stays with KEEP_AUDIO=1)."""
    when = datetime.fromtimestamp(res.started).astimezone()
    minutes = max(1, round(((res.ended or time.time()) - res.started) / 60))
    lines = (whisper or transcribe.transcribe)(res.audio, res.captions, cfg)
    summary = summarise.summarise(cfg, lines, ask_fn or summarise.ask)
    text = output.render_note(when, minutes, lines, summary)
    path = output.write_note(output.note_path(cfg.out, when), text)
    print(f"note written: {path}", flush=True)
    if cfg.email_on:
        output.send_email(cfg, when, summary, text, path.name)
    if cfg.keep_audio:
        res.captions.unlink(missing_ok=True)
    else:
        shutil.rmtree(run_dir, ignore_errors=True)
    return path


def cmd_join(args, cfg):
    if getattr(args, "guest", False):
        cfg = dataclasses.replace(cfg, signed_in=False)
    if cfg.email_on and cfg.smtp_password_file:
        config.smtp_password(cfg)    # fails now, in plain words, not after the call
    code, url = config.parse_meet_url(args.url)
    start = config.parse_start(args.start)
    models.check_settings(cfg)
    tidy_work(cfg)
    models.ensure(cfg)
    wait_until(start)
    cfg.work.mkdir(parents=True, exist_ok=True)
    run_dir = cfg.work / f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}"
    run_dir.mkdir(mode=0o700)
    print(f"joining meeting {code[:3]}-... in the work folder {run_dir.name}", flush=True)
    try:
        res = join.run_call(cfg, url, run_dir)
    except Stop:
        shutil.rmtree(run_dir, ignore_errors=True)  # nothing was recorded
        raise
    except Exception as e:
        print(f"The browser failed ({type(e).__name__}). Any recording is in {run_dir}", flush=True)
        return 5
    print(f"call finished: {res.reason}", flush=True)
    try:
        process(cfg, res, run_dir)
    except Exception as e:
        print(f"Processing failed ({type(e).__name__}). The folder {run_dir} holds a recording of the call: "
              "delete it when you no longer need it.", flush=True)
        return 6
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    if args.version:
        print(f"scribe {__version__}\nChrome {chrome_version()}")
        return 0
    if not args.cmd:
        parser().print_help()
        return 0
    try:
        cfg = config.load()
        if cfg.smtp_password_env:
            print("warning: SMTP_PASSWORD is set in the environment; SMTP_PASSWORD_FILE is safer.", flush=True)
        config.scrub_environment()
        if args.cmd == "login":
            from . import login
            return login.run(cfg)
        return cmd_join(args, cfg)
    except Stop as e:
        print(e.message, file=sys.stderr, flush=True)
        return e.code
