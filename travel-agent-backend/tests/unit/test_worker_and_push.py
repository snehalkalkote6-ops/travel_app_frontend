"""The arq worker's schedule and voice job, and the FCM push client (no database, no network)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from app import worker
from app.clients.push_client import FCMPusher, make_pusher, push_all
from app.clients.service_errors import ServiceError
from app.core.config import Settings
from app.data import voice_store


def test_the_schedule() -> None:
    jobs = {job.name: job for job in worker.WorkerSettings.cron_jobs}
    assert set(jobs) == {"cron:delete_voice_files", "cron:purge_plan_results",
                         "cron:purge_plan_requests", "cron:trim_model_call_log",
                         "cron:purge_alerts", "cron:warm_model_cache",
                         "cron:export_feedback"}  # fmt: skip
    warm = jobs["cron:warm_model_cache"]
    assert warm.minute == 50 and warm.run_at_startup is False
    assert isinstance(warm.hour, set)
    assert {7, 8, 9, 16, 17, 18, 19} <= warm.hour  # :50 before each Pune peak hour
    hourly = (jobs["cron:delete_voice_files"], jobs["cron:purge_plan_results"],
              jobs["cron:purge_alerts"])  # fmt: skip
    timing = [(j.minute, j.hour, j.run_at_startup) for j in hourly]
    assert timing == [(5, None, True), (10, None, True), (15, None, True)]
    daily = (jobs["cron:purge_plan_requests"], jobs["cron:trim_model_call_log"])
    assert [(j.hour, j.minute) for j in daily] == [(3, 15), (3, 30)]
    export = jobs["cron:export_feedback"]  # yesterday's file, once the IST day is complete
    assert (export.hour, export.minute, export.run_at_startup) == (0, 30, False)
    assert str(worker.WorkerSettings.timezone) == "Asia/Kolkata"


async def test_delete_voice_files_job(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, voice_dir=str(tmp_path))
    old = voice_store.store_reply(b"ID3" + b"\x00" * 20, "mp3", settings)
    fresh = voice_store.store_reply(b"ID3" + b"\x00" * 20, "mp3", settings)
    day_ago = time.time() - 25 * 3600
    os.utime(tmp_path / old.file_name, (day_ago, day_ago))

    assert await worker.delete_voice_files({"settings": settings}) == 1
    assert not (tmp_path / old.file_name).exists() and (tmp_path / fresh.file_name).exists()


# --------------------------------------------------------------------------- FCM


class FakeCredentials:
    def __init__(self) -> None:
        self.valid, self.refreshed = False, 0
        self.token: str | None = None

    def refresh(self, request: Any) -> None:
        self.valid, self.token, self.refreshed = True, "oauth-token", self.refreshed + 1


async def test_fcm_sends_the_v1_message_with_an_oauth_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"name": "projects/p/messages/1"})

    creds = FakeCredentials()
    pusher = FCMPusher("travel-demo", creds, transport=httpx.MockTransport(handler))
    data = {"booking_id": "b_1", "alert_id": "7", "suggested_action": "rebook"}
    await pusher.send("device-token-123", title="Delay on your trip", body="Bus 125 ...",
                      data=data)  # fmt: skip
    await pusher.send("device-token-123", title="t", body="b", data={})

    assert creds.refreshed == 1  # the OAuth token is reused while valid
    request = seen[0]
    assert str(request.url) == "https://fcm.googleapis.com/v1/projects/travel-demo/messages:send"
    assert request.headers["Authorization"] == "Bearer oauth-token"
    assert json.loads(request.content) == {"message": {
        "token": "device-token-123",
        "notification": {"title": "Delay on your trip", "body": "Bus 125 ..."},
        "data": data,
    }}  # fmt: skip


async def test_a_failed_push_is_counted_not_raised() -> None:
    creds = FakeCredentials()
    broken = FCMPusher("p", creds, transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(ServiceError):
        await broken.send("tok", title="t", body="b", data={})
    assert await push_all(broken, [("tok", "t", "b", {}), ("tok2", "t", "b", {})]) == 0


def test_push_is_off_by_default_and_needs_its_settings() -> None:
    assert make_pusher(Settings(_env_file=None)) is None
    assert make_pusher(Settings(_env_file=None, fcm_enabled=True)) is None  # no project / file
    missing = Settings(_env_file=None, fcm_enabled=True, fcm_project_id="p",
                       fcm_credentials_file="does-not-exist.json")  # fmt: skip
    assert make_pusher(missing) is None  # logged, never a crash
