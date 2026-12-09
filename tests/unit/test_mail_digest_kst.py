"""The digest card reads MailOn's naive received and reply times in the mail host's zone.

2026-12-09: MailOn stores ``recv_date`` naive in the host's local time (``parse_millis`` uses
``datetime.fromtimestamp``), which is KST on a host in Asia/Seoul. ``triage_digest._kst_stamp``
read a naive value as UTC, so a mail stored as ``2026-12-09T15:19:19`` showed ``수신 12-10 00:19``
and a reply sent at 08:06 showed ``회신함 · 17:06``. New file because test_mail_digest.py is an
FS3-recorded file (tests/AGENTS.md).
"""
from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/mail/scripts"))

import triage_digest  # noqa: E402

_KST_NOW = datetime(2026, 12, 9, 16, 0, tzinfo=ZoneInfo("Asia/Seoul"))


@pytest.fixture
def host_zone(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str], None]]:
    def use(zone: str) -> None:
        monkeypatch.setenv("TZ", zone)
        time.tzset()

    yield use
    monkeypatch.undo()
    time.tzset()


def _card(*, recv_date: str = "", replied_at: str = "") -> list[str]:
    item = {
        "item_no": 1, "subject": "Synthetic subject", "category": "important",
        "flags": ("replied",) if replied_at else (), "summary": "x", "note": "",
        "recv_date": recv_date, "replied_at": replied_at,
    }
    return triage_digest.render_item(item, kst_now=_KST_NOW).splitlines()


@pytest.mark.parametrize(("zone", "recv_date", "shown"), [
    # A naive value on a Seoul host is already Korea time.
    ("Asia/Seoul", "2026-12-09T15:19:19", "수신 12-09 15:19"),
    ("Asia/Seoul", "2026-12-09 15:19:19", "수신 12-09 15:19"),
    ("Asia/Seoul", "2026-12-09T15:19:19.250000", "수신 12-09 15:19"),
    ("Asia/Seoul", "2026-12-09T23:59:00", "수신 12-09 23:59"),  # no day roll-over
    # A host on UTC stores UTC, and that still shows as Korea time.
    ("UTC", "2026-12-09T06:19:19", "수신 12-09 15:19"),
    # A value that carries its zone is read as written on any host.
    ("Asia/Seoul", "2026-12-09T06:19:19Z", "수신 12-09 15:19"),
    ("UTC", "2026-12-09T06:19:19Z", "수신 12-09 15:19"),
    ("Asia/Seoul", "2026-12-09T15:19:19+09:00", "수신 12-09 15:19"),
    ("UTC", "2026-12-09T15:19:19+09:00", "수신 12-09 15:19"),
])
def test_received_time_is_read_in_the_mail_hosts_zone(host_zone, zone, recv_date, shown) -> None:
    # Given: a mail host clock in ``zone`` and one stored received time.
    host_zone(zone)
    # When: its digest card is rendered.
    lines = _card(recv_date=recv_date)
    # Then: the card shows the Korea time the mail actually arrived.
    assert shown in lines


@pytest.mark.parametrize("zone", ["Asia/Seoul", "UTC"])
def test_unreadable_received_time_is_left_out(host_zone, zone) -> None:
    host_zone(zone)
    assert not any(line.startswith("수신") for line in _card(recv_date="not-a-date"))


@pytest.mark.parametrize(("zone", "replied_at", "stamp"), [
    ("Asia/Seoul", "2026-12-09T08:06:14", "12-09 08:06"),
    ("UTC", "2026-12-08T23:06:14", "12-09 08:06"),
])
def test_reply_time_is_read_in_the_mail_hosts_zone(host_zone, zone, replied_at, stamp) -> None:
    # Given: the owner's reply, stored naive by the same MailOn on a host in ``zone``.
    host_zone(zone)
    # When: the answered mail's card is rendered.
    lines = _card(recv_date="", replied_at=replied_at)
    # Then: both the title mark and the badge carry the Korea time of the reply.
    assert lines[0] == f"### 1. ✅ 회신 완료({stamp}) · Synthetic subject"
    assert lines[2] == f"🔴 중요 · 📤 회신함 · {stamp}"
