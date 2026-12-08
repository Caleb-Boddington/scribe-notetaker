"""H1 inside the built image: Chrome's own sandbox is on, as the non-root user, with the repo's seccomp profile."""
import os

from conftest import needs_chrome

from scribe import config, join

pytestmark = needs_chrome


def test_not_root():
    assert os.getuid() == 10001


def test_chrome_reports_it_is_adequately_sandboxed(tmp_path):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(**join.launch_kwargs(tmp_path / "p", config.clean_env()))
        try:
            page = ctx.new_page()
            page.goto("chrome://sandbox")
            text = page.evaluate("document.body.innerText")
        finally:
            ctx.close()
    assert "You are adequately sandboxed." in text


def test_default_source_is_silence_and_default_sink_is_meet():
    import subprocess
    info = subprocess.run(["pactl", "info"], capture_output=True, text=True).stdout
    assert "Default Source: silence.monitor" in info and "Default Sink: meet" in info


def test_chrome_actually_loads_every_policy_in_the_file(tmp_path):
    import json
    from pathlib import Path
    from playwright.sync_api import sync_playwright
    keys = json.loads((Path(__file__).parent.parent / "chrome-policy.json").read_text()).keys()
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(**join.launch_kwargs(tmp_path / "p", config.clean_env()))
        try:
            page = ctx.new_page()
            page.goto("chrome://policy")
            page.wait_for_timeout(1500)
            missing = [k for k in keys if page.locator(f"text={k} >> visible=true").count() < 1]
        finally:
            ctx.close()
    assert not missing, missing
