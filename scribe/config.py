"""Settings, read once from the environment and checked before anything starts."""
import os
import re
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
CONSENT_WORDS = ("record", "notetaker", "transcrib")
MEET_PATH = re.compile(r"/[a-z]{3}-[a-z]{4}-[a-z]{3}")
EMAIL = re.compile(r"[^@\s,;<>\"'\\]+@[^@\s,;<>\"'\\]+\.[^@\s,;<>\"'\\]+")


class Stop(Exception):
    """A plain-English reason to stop, and the exit code to stop with."""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.message, self.code = message, code


def one_line(s, limit):
    return re.sub(r"\s+", " ", CONTROL.sub(" ", str(s))).strip()[:limit]


def flag(value):
    return str(value).strip().lower() in ("1", "yes", "true", "on")


def default_notice(owner):
    who = owner or "whoever invited it"
    return (f"This call is being recorded and transcribed by Scribe, a notetaker run by {who}. "
            "Ask them if you want it to leave.")


def validate_bot_name(name):
    """The guest display name: one line, never empty, and it must say it is recording."""
    clean = one_line(name, 60)
    if not clean or clean != name or not name_says_recording(clean):
        raise Stop("BOT_NAME must be one line (up to 60 characters) containing 'record', 'notetaker' or 'transcrib'.", 2)
    return clean


def validate_notice(text):
    """The chat notice must say it is recording, on one line, 20 to 300 characters, no control characters."""
    if not isinstance(text, str) or CONTROL.search(text):
        raise Stop("NOTICE_TEXT must be one line with no control characters.", 2)
    if not 20 <= len(text) <= 300:
        raise Stop("NOTICE_TEXT must be between 20 and 300 characters.", 2)
    if "record" not in text.lower():
        raise Stop("NOTICE_TEXT must say the call is being recorded (it must contain the word 'record').", 2)
    return text


def name_says_recording(name):
    low = (name or "").lower()
    return any(w in low for w in CONSENT_WORDS)


def parse_meet_url(raw):
    """The meeting code from a Meet link, or Stop. The URL used afterwards is built fresh from the code."""
    raw = str(raw or "")
    if re.search(r"[\s\x00-\x1f\x7f\\]", raw) or not raw.startswith("https://"):
        raise Stop("The link must start with https://meet.google.com/ and have no spaces.", 2)
    u = urllib.parse.urlsplit(raw)
    try:
        port = u.port
    except ValueError:
        port = -1
    if u.netloc != "meet.google.com" or u.username or u.password or port is not None or "@" in raw.split("/")[2]:
        raise Stop("The link's host must be exactly meet.google.com.", 2)
    if not MEET_PATH.fullmatch(u.path):
        raise Stop("The link must look like https://meet.google.com/abc-defg-hij (lower case, nothing after the code).", 2)
    return u.path[1:], f"https://meet.google.com{u.path}"


def parse_start(raw, now=None, env=None):
    """A timezone-aware start time, or Stop. A time with no offset is only read if TZ is set."""
    env = os.environ if env is None else env
    now = now or datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(str(raw).strip())
    except ValueError:
        raise Stop("The start time must look like 2026-12-06T10:00:00+00:00 (ISO 8601 with a zone).", 2) from None
    if dt.tzinfo is None:
        if not env.get("TZ"):
            raise Stop("The start time has no timezone. Add an offset such as +00:00 or Z, or set TZ.", 2)
        dt = dt.astimezone()  # naive means local time, and TZ says what local is
    dt = dt.astimezone(timezone.utc)
    if dt < now - timedelta(minutes=10):
        raise Stop("The start time is more than 10 minutes in the past.", 2)
    if dt > now + timedelta(days=14):
        raise Stop("The start time is more than 14 days ahead.", 2)
    return dt


@dataclass(frozen=True)
class Settings:
    data: Path = Path("/data")
    models: Path = Path("/models")
    app: Path = Path("/app")
    owner: str = ""
    notice: str = ""
    record_without_notice: bool = False
    bot_name: str = "Scribe (recording)"
    signed_in: bool = True
    keep_audio: bool = False
    keep_failed_days: int = 7
    max_hours: float = 3.0
    language: str = "en"
    cpu_threads: int = 4
    whisper_model: str = "small"
    whisper_sha256: str = ""
    summary_model: str = "Qwen3.5-4B-Q4_K_M.gguf"
    summary_sha256: str = ""
    summary_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_to: str = ""
    smtp_from: str = ""
    smtp_password_file: str = ""
    smtp_password_env: str = field(default="", repr=False)

    @property
    def out(self):
        return self.data / "out"

    @property
    def work(self):
        return self.data / "work"

    @property
    def profile(self):
        return self.data / "profile"

    @property
    def email_on(self):
        return bool(self.smtp_host and self.smtp_user and self.smtp_to)


def load(env=None):
    env = os.environ if env is None else env
    g = lambda k, d="": str(env.get(k, d)).strip()
    owner = one_line(g("OWNER_NAME"), 60)
    notice = env.get("NOTICE_TEXT")
    notice = default_notice(owner) if notice is None or not notice.strip() else notice
    validate_notice(notice)
    try:
        max_hours = float(g("MAX_HOURS", "3"))
        keep_days = int(g("KEEP_FAILED_DAYS", "7"))
        port = int(g("SMTP_PORT", "587"))
        threads = int(g("CPU_THREADS", str(os.cpu_count() or 4)))
    except ValueError:
        raise Stop("MAX_HOURS, KEEP_FAILED_DAYS, SMTP_PORT and CPU_THREADS must be numbers.", 2) from None
    if not 0 < max_hours <= 12 or keep_days < 0 or threads < 1:
        raise Stop("MAX_HOURS must be between 0 and 12, KEEP_FAILED_DAYS 0 or more.", 2)
    s = Settings(
        data=Path(g("SCRIBE_DATA", "/data")), models=Path(g("SCRIBE_MODELS", "/models")), app=Path(g("SCRIBE_APP", "/app")),
        owner=owner, notice=notice, bot_name=validate_bot_name(g("BOT_NAME") or "Scribe (recording)"),
        signed_in=g("GUEST").lower() != "yes", record_without_notice=g("RECORD_WITHOUT_CHAT_NOTICE").lower() == "yes",
        keep_audio=g("KEEP_AUDIO") == "1", keep_failed_days=keep_days, max_hours=max_hours,
        language=g("LANGUAGE", "en"), cpu_threads=threads,
        whisper_model=g("WHISPER_MODEL", "small"), whisper_sha256=g("WHISPER_MODEL_SHA256"),
        summary_model=g("SUMMARY_MODEL", "Qwen3.5-4B-Q4_K_M.gguf"), summary_sha256=g("SUMMARY_MODEL_SHA256"),
        summary_url=g("SUMMARY_MODEL_URL"),
        smtp_host=g("SMTP_HOST"), smtp_port=port, smtp_user=g("SMTP_USER"), smtp_to=g("SMTP_TO"),
        smtp_from=g("SMTP_FROM"), smtp_password_file=g("SMTP_PASSWORD_FILE"), smtp_password_env=g("SMTP_PASSWORD"),
    )
    if s.email_on:
        if port not in (587, 465):
            raise Stop("SMTP_PORT must be 587 (STARTTLS) or 465 (TLS).", 2)
        if not EMAIL.fullmatch(s.smtp_to) or (s.smtp_from and not EMAIL.fullmatch(s.smtp_from)):
            raise Stop("SMTP_TO (and SMTP_FROM if set) must be one plain email address.", 2)
        if CONTROL.search(s.smtp_host + s.smtp_user):
            raise Stop("SMTP settings must not contain control characters.", 2)
    if not re.fullmatch(r"[A-Za-z0-9._-]+", s.whisper_model) or "/" in s.summary_model:
        raise Stop("WHISPER_MODEL and SUMMARY_MODEL must be plain names.", 2)
    return s


def clean_env(extra=None, base=None):
    """The environment every child process gets: no SMTP_ value, ever."""
    base = os.environ if base is None else base
    out = {k: v for k, v in base.items() if not k.startswith("SMTP_")}
    out.update(extra or {})
    return out


def scrub_environment():
    """Called once the settings are read: nothing started afterwards inherits an SMTP_ value."""
    for k in [k for k in os.environ if k.startswith("SMTP_")]:
        del os.environ[k]


def smtp_password(s):
    """Read at send time, never kept: the file if there is one, else the value given in the environment."""
    if s.smtp_password_file:
        try:
            return Path(s.smtp_password_file).read_text().strip("\r\n")
        except OSError:
            raise Stop("SMTP_PASSWORD_FILE could not be read. It must be readable by user id 10001 (chown 10001 <file>).", 2) from None
    return s.smtp_password_env
