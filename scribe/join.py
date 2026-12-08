"""Join a Meet call as the signed-in spare account (or as a guest), announce the recording, then record audio and read the captions.

Chrome is always started by Playwright's pipe (never a debugging port) with its own sandbox on. Nothing here changes how
Chrome presents itself: no stealth flags, no user-agent or navigator overrides, no retry after a block screen.
"""
import json
import os
import re
import shutil
import tempfile
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from . import meet_selectors as S
from .config import Stop, clean_env, name_says_recording, one_line
from .record import Recorder

NAME_MESSAGE = ("The bot's Google account name must say it is recording (for example 'Scribe (recording)'). "
                "Change it at myaccount.google.com, then try again.")
SIGNED_OUT = "The bot is not signed in to Google. Run 'scribe login' first (see the README)."
NO_GUESTS = ("Meet did not offer a way to join as a guest (the organisation may block guests). Ask the host to allow guests, "
             "or drop --guest and sign a spare account in with 'scribe login'.")
BLOCKED = ("Google is showing a block or 'verify it's you' screen. Scribe stops here and does not try again. "
           "Sign in to the spare account yourself in a normal browser and check it is not locked.")


@dataclass
class Timing:
    poll: float = 1.0
    ui_wait: float = 20.0
    admit_timeout: float = 600.0
    alone_secs: float = 60.0
    notice_wait: float = 15.0
    renotice_gap: float = 120.0
    end_confirm: int = 3
    unreadable_secs: float = 60.0
    fallback_gap: float = 600.0


@dataclass
class Result:
    audio: Path = None
    captions: Path = None
    started: float = None
    ended: float = None
    reason: str = ""


def clear_profile_locks(profile):
    """Chrome leaves lock files naming the container that last used the profile; a new container has another name, so
    Chrome would refuse to start. One bot uses the profile at a time, so a lock left behind is always stale."""
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        p = Path(profile) / name
        if os.path.lexists(p):
            os.unlink(p)


def launch_kwargs(profile, env):
    """Everything passed to Playwright's launch. The sandbox is on; the list of what must never appear is tested."""
    return dict(
        user_data_dir=str(profile), channel="chrome", headless=False, chromium_sandbox=True, env=env,
        viewport={"width": 1280, "height": 720}, permissions=[], accept_downloads=False,
        args=["--window-size=1280,800", "--password-store=basic", "--autoplay-policy=no-user-gesture-required"],
    )


def read_self_name(page, wait):
    deadline = time.monotonic() + wait
    try:    # the page is still drawing until the join button is there, and a half-drawn page can show other text
        page.wait_for_selector(", ".join(S.JOIN_BUTTONS), state="visible", timeout=wait * 1000)
    except Exception:
        pass
    while time.monotonic() < deadline:
        try:
            name = one_line(page.evaluate(S.SELF_NAME_JS), 80)
        except Exception:
            name = ""
        if name:
            return name
        time.sleep(0.5)
    return ""


def _page_text(page):
    try:
        return page.evaluate(S.PAGE_TEXT_JS)
    except Exception:
        return ""


def _any(text, phrases):
    return any(p in text for p in phrases)


def _host_ok(page, allowed_host):
    return urllib.parse.urlsplit(page.url).hostname == allowed_host


def _visible(page, selector):
    try:
        return page.locator(selector).first.is_visible()
    except Exception:
        return False


def post_notice(page, text, wait=15.0):
    """True only when the message shows in the chat list within `wait` seconds."""
    count = ("(a) => { const l = document.querySelector(a[0]); "
             "return l ? (l.textContent || '').split(a[1]).length - 1 : 0; }")
    try:
        if not _visible(page, S.CHAT_INPUT):
            button = page.locator(S.CHAT_BUTTON)
            if button.count() == 0:
                return False
            button.first.click(timeout=3000)
        box = page.locator(S.CHAT_INPUT).first
        box.wait_for(state="visible", timeout=5000)
        if not box.is_enabled():
            return False
        before = page.evaluate(count, [S.CHAT_LIST, text])
        box.fill(text)
        box.press("Enter")
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if page.evaluate(count, [S.CHAT_LIST, text]) > before:
                return True
            time.sleep(0.25)
    except Exception:
        return False
    return False


def _leave(page):
    try:
        page.locator(S.LEAVE_BUTTON).first.click(timeout=3000)
    except Exception:
        pass


def _turn_off_media(page):
    for sel in (S.MIC_ON, S.CAM_ON):
        try:
            if page.locator(sel).count():
                page.locator(sel).first.click(timeout=2000)
        except Exception:
            pass


def _wait_admitted(page, allowed_host, t):
    deadline = time.monotonic() + t.admit_timeout
    while time.monotonic() < deadline:
        if not _host_ok(page, allowed_host):
            raise Stop("The page left meet.google.com, so Scribe stopped.", 5)
        if _visible(page, S.LEAVE_BUTTON) and _visible(page, S.CAPTIONS_MENU_BUTTON):   # the waiting room has a Leave button too
            return
        text = _page_text(page)
        if _any(text, S.BLOCKED_PHRASES):
            raise Stop(BLOCKED, 5)
        if _any(text, S.DENIED_PHRASES):
            raise Stop("The host did not let the bot in.", 5)
        time.sleep(t.poll)
    raise Stop(f"Nobody admitted the bot within {int(t.admit_timeout // 60)} minutes.", 5)


def _log_captions(page, state, fh, t0):
    try:
        items = page.evaluate(S.CAPTIONS_JS, S.CAPTION_REGION)
    except Exception:
        return
    for i, (name, text) in enumerate(items):
        pair = (one_line(name, 80), one_line(text, 2000))
        if state.get(i) != pair:
            state[i] = pair
            fh.write(json.dumps({"t": round(time.time() - t0, 2), "name": pair[0], "text": pair[1]}) + "\n")
            fh.flush()


def _captions_on(page):
    """The toolbar button opens a small dialog; its 'Turn on captions' button does the work."""
    try:
        if _visible(page, S.CAPTION_REGION):
            return
        page.locator(S.CAPTIONS_MENU_BUTTON).first.click(timeout=3000)
        page.locator(S.CAPTIONS_ON_BUTTON).first.click(timeout=3000)
        page.keyboard.press("Escape")
    except Exception:
        pass


def _in_call(page, cfg, t, rec, res, allowed_host, base_count=-1):
    t0 = rec.start()
    res.audio, res.started = rec.path, t0
    try:
        _captions_on(page)
        started = time.monotonic()
        state, gone, alone_since, last_count, last_notice = {}, 0, None, (base_count if base_count >= 0 else None), time.monotonic()
        pending, unreadable_since, said = False, None, False
        with open(res.captions, "a") as fh:
            while True:
                now = time.monotonic()
                if now - started > cfg.max_hours * 3600:
                    return "maximum length reached"
                if not _host_ok(page, allowed_host):
                    return "page left meet.google.com"
                gone = 0 if _visible(page, S.LEAVE_BUTTON) else gone + 1
                if gone >= t.end_confirm or _any(_page_text(page), S.ENDED_PHRASES):
                    return "call ended"
                _log_captions(page, state, fh, t0)
                count = page.evaluate(S.PEOPLE_COUNT_JS, S.PEOPLE_BUTTON)
                due = False
                if count >= 0:
                    unreadable_since = None
                    if last_count is not None and count > last_count:
                        pending = True          # someone arrived: they are owed the notice, now or when the gap is over
                    last_count = count
                    if count <= 1:
                        alone_since = alone_since or now
                        if now - alone_since >= t.alone_secs:
                            return "alone in the call"
                    else:
                        alone_since = None
                    due = pending and now - last_notice >= t.renotice_gap
                else:
                    unreadable_since = unreadable_since or now
                    if now - unreadable_since >= t.unreadable_secs:
                        if not said:
                            said = True
                            print("Cannot read the number of people, so the notice is repeated every 10 minutes.", flush=True)
                        due = now - last_notice >= t.fallback_gap
                if due:
                    if not post_notice(page, cfg.notice, t.notice_wait) and not cfg.record_without_notice:
                        return "chat notice could not be posted again"
                    last_notice, pending = time.monotonic(), False
                time.sleep(t.poll)
    except Exception as e:  # the browser died or the page changed: keep what was recorded
        return f"stopped by {type(e).__name__}"


def guest_name(page, cfg, wait):
    """Type the bot's display name into Meet's guest box and read it back. Stops if there is no box."""
    box = page.locator(S.GUEST_NAME_INPUT).first
    try:
        box.wait_for(state="visible", timeout=wait * 1000)
    except Exception:
        text = _page_text(page)
        if _any(text, S.BLOCKED_PHRASES):
            raise Stop(BLOCKED, 5)
        raise Stop(NO_GUESTS, 5) from None
    box.fill(cfg.bot_name)
    if box.input_value() != cfg.bot_name or not name_says_recording(cfg.bot_name):
        raise Stop(NAME_MESSAGE, 3)
    return cfg.bot_name


def run_call(cfg, url, run_dir, *, allowed_host="meet.google.com", timing=None, playwright_factory=None):
    """Join, announce, record. Raises Stop before any recording starts; once recording, always returns a Result."""
    t = timing or Timing()
    run_dir = Path(run_dir)
    res = Result(captions=run_dir / "captions.jsonl")
    rec = Recorder(run_dir / "audio.wav")
    if playwright_factory is None:
        from playwright.sync_api import sync_playwright as playwright_factory
    # A guest leaves nothing behind: its profile is a throwaway folder. A signed-in bot uses the saved profile.
    guest_dir = None if cfg.signed_in else tempfile.mkdtemp(prefix="guest-", dir="/tmp")
    try:
        with playwright_factory() as pw:
            if cfg.signed_in:
                clear_profile_locks(cfg.profile)
            ctx = pw.chromium.launch_persistent_context(**launch_kwargs(guest_dir or cfg.profile, clean_env()))
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                if not _host_ok(page, allowed_host):
                    raise Stop("The page is not on meet.google.com (probably a sign-in page), so Scribe stopped.", 5)
                if cfg.signed_in:
                    name = read_self_name(page, t.ui_wait)
                    if _any(_page_text(page), S.BLOCKED_PHRASES):
                        raise Stop(BLOCKED, 5)
                    if not name or _visible(page, S.GUEST_NAME_INPUT):
                        raise Stop(SIGNED_OUT, 5)
                    if not name_says_recording(name):
                        raise Stop(NAME_MESSAGE, 3)
                else:
                    guest_name(page, cfg, t.ui_wait)
                _turn_off_media(page)
                for sel in S.JOIN_BUTTONS:
                    if page.locator(sel).count():
                        page.locator(sel).first.click(timeout=5000)
                        break
                else:
                    raise Stop("Could not find the join button. Meet may have changed (see scribe/meet_selectors.py).", 5)
                _wait_admitted(page, allowed_host, t)
                base = page.evaluate(S.PEOPLE_COUNT_JS, S.PEOPLE_BUTTON)
                if not post_notice(page, cfg.notice, t.notice_wait) and not cfg.record_without_notice:
                    _leave(page)
                    raise Stop("The recording notice could not be posted in the chat (the host may have turned chat off), "
                               "so Scribe left and recorded nothing.", 4)
                res.reason = _in_call(page, cfg, t, rec, res, allowed_host, base)
                res.ended = time.time()
                _leave(page)
            finally:
                rec.stop()
                try:
                    ctx.close()
                except Exception:
                    pass
    finally:
        if guest_dir:
            shutil.rmtree(guest_dir, ignore_errors=True)
    return res
