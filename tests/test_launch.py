"""H1 (sandbox on), H3 (no debug port, no VNC from join), H4 (no SMTP value reaches Chrome), M4 and M5 (no fake media, no stealth)."""
import os
import re
from pathlib import Path

import pytest

from scribe import config, join, login

ROOT = Path(__file__).parent.parent
SOURCES = [p for p in (ROOT / "scribe").glob("*.py")] + [ROOT / "Dockerfile", ROOT / "entrypoint.sh", ROOT / "compose.yaml"]


class Captured(Exception):
    pass


class FakePlaywright:
    def __init__(self):
        self.kwargs = None
        outer = self

        class Chromium:
            def launch_persistent_context(self, **kw):
                outer.kwargs = kw
                raise Captured

        self.chromium = Chromium()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def launched(cfg, tmp_path):
    fake = FakePlaywright()
    with pytest.raises(Captured):
        join.run_call(cfg, "https://meet.google.com/abc-defg-hij", tmp_path, playwright_factory=lambda: fake)
    return fake.kwargs


def test_chrome_is_launched_with_its_sandbox_on(cfg, tmp_path):
    kw = launched(cfg, tmp_path)
    assert kw["chromium_sandbox"] is True
    assert kw["channel"] == "chrome" and kw["headless"] is False


FORBIDDEN_ARGS = ["--no-sandbox", "--disable-setuid-sandbox", "--single-process", "--remote-debugging-port",
                  "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                  "--disable-blink-features", "AutomationControlled", "--user-agent"]


def test_no_forbidden_chrome_flags_in_the_launch(cfg, tmp_path):
    kw = launched(cfg, tmp_path)
    joined = " ".join(kw["args"])
    for bad in FORBIDDEN_ARGS:
        assert bad not in joined
    assert "ignore_default_args" not in kw and "user_agent" not in kw and "bypass_csp" not in kw


def test_no_forbidden_flags_anywhere_in_the_code():
    text = "\n".join(p.read_text() for p in SOURCES)
    for bad in FORBIDDEN_ARGS + ["connect_over_cdp", "enable-automation", "navigator.", "add_init_script", "webdriver", "xhost"]:
        assert bad not in text, bad


def test_no_smtp_value_reaches_the_chrome_launch(cfg, tmp_path, monkeypatch):
    for k in ("SMTP_PASSWORD", "SMTP_HOST", "SMTP_USER", "SMTP_TO", "SMTP_PASSWORD_FILE"):
        monkeypatch.setenv(k, "value")
    kw = launched(cfg, tmp_path)
    assert not [k for k in kw["env"] if k.startswith("SMTP_")]
    assert kw["env"]["PATH"]


def test_scrub_removes_smtp_from_the_process_environment(monkeypatch):
    monkeypatch.setenv("SMTP_PASSWORD", "value")
    config.scrub_environment()
    assert not [k for k in os.environ if k.startswith("SMTP_")]


def test_every_child_process_uses_the_clean_environment():
    for name in ("record", "summarise", "login", "transcribe"):
        text = (ROOT / "scribe" / f"{name}.py").read_text()
        spawns = len(re.findall(r"subprocess\.(Popen|run)\(", text))
        assert spawns == len(re.findall(r"env=clean_env\(\)", text)), name


def test_login_has_no_debug_port_and_keeps_the_password_off_the_command_line():
    cmds = login.commands("/data/profile")
    flat = " ".join(" ".join(c) for c in cmds.values())
    assert "remote-debugging" not in flat and "--no-sandbox" not in flat
    assert "-localhost" in cmds["vnc"] and "-passwdfile" in cmds["vnc"]
    assert cmds["web"][-1] == "127.0.0.1:5900"
    pw = login.make_password()
    assert len(pw) >= 12 and pw not in flat
    assert login.make_password() != pw


def test_only_login_touches_vnc():
    for p in ROOT.glob("scribe/*.py"):
        if p.name != "login.py":
            t = p.read_text()
            assert "x11vnc" not in t and "websockify" not in t, p.name
    assert "x11vnc" not in (ROOT / "entrypoint.sh").read_text()


def test_capture_is_off_and_default_source_is_silence():
    import json
    pol = json.loads((ROOT / "chrome-policy.json").read_text())
    assert pol["AudioCaptureAllowed"] is False and pol["VideoCaptureAllowed"] is False
    assert pol["PasswordManagerEnabled"] is False and pol["SyncDisabled"] is True and pol["BrowserSignin"] == 0
    assert pol["AutofillAddressEnabled"] is False and pol["AutofillCreditCardEnabled"] is False
    assert pol["MetricsReportingEnabled"] is False
    ep = (ROOT / "entrypoint.sh").read_text()
    assert "set-default-source silence.monitor" in ep and "module-native-protocol-tcp" not in ep
    assert "Xvfb :99 -screen 0 1280x800x24 -nolisten tcp" in ep and " -ac" not in ep
    assert "umask 077" in ep


def test_stale_profile_locks_from_another_container_are_cleared(tmp_path):
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        os.symlink("other-host-123", tmp_path / name)      # dangling, as Chrome leaves them
    (tmp_path / "Default").mkdir()
    join.clear_profile_locks(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["Default"]
    join.clear_profile_locks(tmp_path)                      # nothing to clear is fine


def test_join_clears_locks_before_launching_chrome(cfg, tmp_path):
    os.symlink("other-host-123", cfg.profile / "SingletonLock")
    launched(cfg, tmp_path)
    assert not os.path.lexists(cfg.profile / "SingletonLock")
