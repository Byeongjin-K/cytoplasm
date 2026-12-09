"""Archive recovery reads MailOn's naive received time in the mail host's zone.

2026-12-09: MailOn stores ``messages.recv_date`` naive in the host's local time (``parse_millis``
uses ``datetime.fromtimestamp``), which is KST on a host in Asia/Seoul. ``_recent`` read it as UTC,
so a mail received less than 9 hours earlier looked like it came from the future and its failed
attachment was left out of recovery. New file so the recorded recovery cases keep their shape.
"""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from datetime import datetime, timezone

import pytest

from tests.unit.test_mail_attachment_retry import (
    FakeDrive, archive, old_state as old_state, syncer,
)

#: 2026-12-09 16:00 KST.
NOW = datetime(2026, 12, 9, 7, 0, tzinfo=timezone.utc)


@pytest.fixture
def host_zone(monkeypatch: pytest.MonkeyPatch) -> Iterator[object]:
    def use(zone: str) -> None:
        monkeypatch.setenv("TZ", zone)
        time.tzset()

    yield use
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize(("zone", "received", "expected"), [
    # A naive KST value on a Seoul host, around the 9-hour gap the UTC reading opened.
    ("Asia/Seoul", "2026-12-09T15:19:19", 1),  # 41 minutes old
    ("Asia/Seoul", "2026-12-09T07:01:00", 1),  # 8 h 59 min old
    ("Asia/Seoul", "2026-12-09T06:59:00", 1),  # 9 h 01 min old
    ("Asia/Seoul", "2026-12-09T16:00:01", 0),  # one second in the future
    # The 14-day edge sits on the same Korea-time basis.
    ("Asia/Seoul", "2026-11-25T16:00:01", 1),
    ("Asia/Seoul", "2026-11-25T15:59:59", 0),
    # Other shapes of the same naive value.
    ("Asia/Seoul", "2026-12-09 15:19:19", 1),
    ("Asia/Seoul", "2026-12-09T15:19:19.250000", 1),
    ("Asia/Seoul", "2026-12-09", 1),
    # A value that carries its zone is read as written.
    ("Asia/Seoul", "2026-12-09T15:30:00+09:00", 1),
    ("Asia/Seoul", "2026-12-09T06:30:00+00:00", 1),
    ("Asia/Seoul", "2026-12-09T15:30:00Z", 0),
    # A host on UTC stores UTC, and that still reads as UTC.
    ("UTC", "2026-12-09T06:30:00", 1),
    ("UTC", "2026-12-09T07:30:00", 0),
])
def test_naive_received_time_is_the_mail_hosts_local_time(
    old_state, host_zone, monkeypatch, zone, received, expected,
):
    # Given: a clock at 2026-12-09 16:00 KST and one failed attachment of a mail received then.
    host_zone(zone)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz) if tz else NOW.astimezone().replace(tzinfo=None)

    monkeypatch.setattr(syncer.retry, "datetime", Clock)
    with sqlite3.connect(old_state) as source:
        source.execute("UPDATE messages SET recv_date=?", (received,))
    calls = []
    monkeypatch.setattr(syncer.retry, "fetch_attachment", lambda *args: calls.append(args))
    # When: the archive tick runs recovery.
    result = syncer.sync(client=FakeDrive())
    # Then: a mail received in the last 14 days is fetched, one from the future or older is not.
    assert len(calls) == expected
    assert result["failed"] == 0
    with sqlite3.connect(archive.STATE_DB) as state:
        assert state.execute("SELECT attempts FROM download_retries").fetchall() == (
            [(1,)] if expected else []
        )
