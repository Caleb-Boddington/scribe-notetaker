"""M7: the link and the start time."""
from datetime import datetime, timedelta, timezone

import pytest
from pytest import mark

parametrize = mark.parametrize

from scribe.config import Stop, parse_meet_url, parse_start

AT = chr(64)
NOW = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)


def test_good_link_is_rebuilt_from_the_code():
    code, url = parse_meet_url("https://meet.google.com/abc-defg-hij?authuser=1#x")
    assert code == "abc-defg-hij" and url == "https://meet.google.com/abc-defg-hij"


@parametrize("bad", [
    "https://meet.google.com.evil.example/abc-defg-hij",
    f"https://meet.google.com{AT}evil.example/abc-defg-hij",
    f"https://user:pw{AT}meet.google.com/abc-defg-hij",
    "https://meet.google.com:8443/abc-defg-hij",
    "http://meet.google.com/abc-defg-hij",
    "HTTPS://meet.google.com/abc-defg-hij",
    "https://MEET.google.com/abc-defg-hij",
    "https://meet.google.com/ABC-DEFG-HIJ",
    "https://meet.google.com/abc-defg-hij/extra",
    "https://meet.google.com/abc-defg-hij\n",
    "https://meet.google.com/abc-defg-hij ",
    f"https://meet.google.com\\{AT}evil.example/abc-defg-hij",
    "https://meet.google.com/",
    "https://meet.google.com/abcd-efgh-ijkl",
    "javascript:alert(1)",
    "", None,
])
def test_bad_links_refused(bad):
    with pytest.raises(Stop):
        parse_meet_url(bad)


def test_start_with_zone_accepted():
    assert parse_start("2026-12-06T10:00:00+00:00", NOW) == datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
    assert parse_start("2026-12-06T10:00:00Z", NOW).hour == 10


def test_naive_start_refused_without_tz_and_read_with_it():
    with pytest.raises(Stop):
        parse_start("2026-12-06T10:00:00", NOW, env={})
    got = parse_start("2026-12-06T10:00:00", NOW, env={"TZ": "UTC"})
    assert got.tzinfo is not None


def test_past_and_far_future_refused():
    with pytest.raises(Stop):
        parse_start((NOW - timedelta(minutes=11)).isoformat(), NOW)
    parse_start((NOW - timedelta(minutes=9)).isoformat(), NOW)
    with pytest.raises(Stop):
        parse_start((NOW + timedelta(days=14, minutes=1)).isoformat(), NOW)


def test_rubbish_start_refused():
    with pytest.raises(Stop):
        parse_start("tomorrow", NOW)
