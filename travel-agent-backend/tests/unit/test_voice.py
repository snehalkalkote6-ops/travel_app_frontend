"""Voice upload: format and length checks, size limit, signed expiring URLs, 24 h cleanup.

The API tests run the app in-process (httpx ASGITransport) with the logged-in user overridden, so
no database is needed. Audio is generated here: a real WAV via the wave module and a minimal M4A
(ftyp + moov/mvhd boxes, all the duration check reads).
"""

from __future__ import annotations

import io
import os
import struct
import time
import wave
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from app.api.deps import get_current_user
from app.core.config import Settings
from app.data import voice_store
from app.data.db import get_session
from app.data.models import User
from app.main import create_app

MB = 1024 * 1024


def wav_bytes(seconds: float, rate: int = 16_000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return buf.getvalue()


def box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), kind) + body


def m4a_bytes(seconds: float, version: int = 0, timescale: int = 44_100) -> bytes:
    duration = int(seconds * timescale)
    if version == 1:
        mvhd = struct.pack(">B3xQQIQ", 1, 0, 0, timescale, duration)
    else:
        mvhd = struct.pack(">B3xIIII", 0, 0, 0, timescale, duration)
    ftyp = box(b"ftyp", b"M4A " + b"\x00\x00\x00\x00" + b"M4A isom")
    return ftyp + box(b"moov", box(b"mvhd", mvhd + b"\x00" * 80)) + box(b"mdat", b"\x00" * 64)


def settings_for(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "voice_enabled": True,
        "voice_dir": str(tmp_path / "voice"),
        "jwt_secret": "test-secret-" + "x" * 32,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- checks


def test_wav_and_m4a_durations_are_read_from_the_file(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    assert voice_store.check_audio(wav_bytes(4.2), s) == ("wav", 4.2)
    assert voice_store.check_audio(m4a_bytes(12.5), s) == ("m4a", 12.5)
    assert voice_store.check_audio(m4a_bytes(7.0, version=1), s) == ("m4a", 7.0)


@pytest.mark.parametrize(
    ("data", "code", "status"),
    [
        (b"", "validation_error", 422),
        (b"ID3\x04\x00" + b"\x00" * 100, "unsupported_media_type", 415),  # MP3
        (b"%PDF-1.7" + b"\x00" * 100, "unsupported_media_type", 415),
        (b"RIFF\x00\x00\x00\x00WAVE", "validation_error", 422),  # WAV without chunks
        (wav_bytes(31), "audio_too_long", 422),
        (m4a_bytes(45), "audio_too_long", 422),
    ],
)
def test_refused_audio(tmp_path: Path, data: bytes, code: str, status: int) -> None:
    with pytest.raises(voice_store.AudioError) as caught:
        voice_store.check_audio(data, settings_for(tmp_path))
    assert (caught.value.code, caught.value.status_code) == (code, status)


def test_size_limit_is_5_mb(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    assert s.voice_max_bytes == 5 * MB
    with pytest.raises(voice_store.AudioError) as caught:
        voice_store.check_audio(b"\x00" * (5 * MB + 1), s)
    assert caught.value.code == "payload_too_large"


# --------------------------------------------------------------------------- signing and cleanup


def test_signed_url_checks_name_expiry_and_signature(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    expires = int(time.time()) + 3600
    sig = voice_store.sign("v_abc.wav", expires, s)
    assert voice_store.verify("v_abc.wav", expires, sig, s) == "ok"
    assert voice_store.verify("v_xyz.wav", expires, sig, s) == "bad_signature"
    assert voice_store.verify("v_abc.wav", expires + 1, sig, s) == "bad_signature"
    assert voice_store.verify("v_abc.wav", expires, sig, s, now=expires + 1) == "expired"


def test_path_of_refuses_anything_path_like(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    stored = voice_store.store(wav_bytes(1), s)
    assert voice_store.path_of(stored.file_name, s) is not None
    for bad in ("../.env", "..\\x.wav", "v_/../x", "notes.txt", "v_missing.wav"):
        assert voice_store.path_of(bad, s) is None


def test_cleanup_deletes_only_files_older_than_24_h(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    old = voice_store.store(wav_bytes(1), s)
    new = voice_store.store(wav_bytes(1), s)
    folder = Path(s.voice_dir)
    day_ago = time.time() - 24 * 3600 - 60
    os.utime(folder / old.file_name, (day_ago, day_ago))
    (folder / "keep.txt").write_text("not a voice file")

    assert voice_store.delete_expired(s) == 1
    assert sorted(p.name for p in folder.iterdir()) == sorted([new.file_name, "keep.txt"])
    assert voice_store.delete_expired(settings_for(tmp_path / "nothing")) == 0


async def test_cleanup_job_uses_the_worker_settings(tmp_path: Path) -> None:
    s = settings_for(tmp_path)
    stored = voice_store.store(wav_bytes(1), s)
    past = time.time() - 25 * 3600
    os.utime(Path(s.voice_dir) / stored.file_name, (past, past))
    assert await voice_store.cleanup_voice_job({"settings": s}) == 1


# --------------------------------------------------------------------------- API


@pytest.fixture
async def api(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings_for(tmp_path))
    app.dependency_overrides[get_current_user] = lambda: User(id="u_test", phone_hash="h")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def upload(api: httpx.AsyncClient, data: bytes, name: str = "note.wav") -> httpx.Response:
    return await api.post("/v1/voice/upload", files={"file": (name, data, "audio/wav")})


async def test_upload_returns_a_signed_url_that_serves_the_file(api: httpx.AsyncClient) -> None:
    data = wav_bytes(4.2)
    r = await upload(api, data)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["format"] == "wav" and body["duration_s"] == 4.2
    assert body["size_bytes"] == len(data)
    assert body["expires_at"].endswith("+05:30")
    assert "/v1/voice/files/v_" in body["audio_url"] and "sig=" in body["audio_url"]

    fetched = await api.get(body["audio_url"])
    assert fetched.status_code == 200
    assert fetched.content == data
    assert fetched.headers["content-type"] == "audio/wav"


async def test_m4a_upload_is_accepted(api: httpx.AsyncClient) -> None:
    r = await upload(api, m4a_bytes(9.5), name="note.m4a")
    assert r.status_code == 200, r.text
    assert r.json()["format"] == "m4a"


async def test_too_large_file_is_rejected(api: httpx.AsyncClient) -> None:
    r = await upload(api, wav_bytes(1) + b"\x00" * (5 * MB))
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "payload_too_large"


async def test_wrong_format_is_rejected_even_with_a_wav_name(api: httpx.AsyncClient) -> None:
    r = await upload(api, b"ID3\x04\x00" + b"\x00" * 1000, name="note.wav")
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "unsupported_media_type"


async def test_longer_than_30_s_is_rejected(api: httpx.AsyncClient) -> None:
    r = await upload(api, wav_bytes(30.5))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "audio_too_long"


async def test_tampered_or_expired_links_do_not_serve(
    api: httpx.AsyncClient, tmp_path: Path
) -> None:
    url = (await upload(api, wav_bytes(1))).json()["audio_url"]
    good_sig = url.rsplit("sig=", 1)[1]
    bad_sig = ("0" if good_sig[0] != "0" else "1") + good_sig[1:]
    assert (await api.get(url.replace(good_sig, bad_sig))).status_code == 404

    name = url.split("/files/")[1].split("?")[0]
    past = int(time.time()) - 10
    sig = voice_store.sign(name, past, settings_for(tmp_path))  # same secret as the app
    expired = await api.get(f"/v1/voice/files/{name}", params={"expires": past, "sig": sig})
    assert expired.status_code == 410
    assert expired.json()["error"]["code"] == "expired"


async def test_upload_needs_voice_enabled(tmp_path: Path) -> None:
    app = create_app(settings_for(tmp_path, voice_enabled=False))
    app.dependency_overrides[get_current_user] = lambda: User(id="u_test", phone_hash="h")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await upload(client, wav_bytes(1))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "voice_disabled"


async def test_upload_needs_a_logged_in_user(tmp_path: Path) -> None:
    app = create_app(settings_for(tmp_path))
    # the auth dependency opens a DB session before reading the token; no DB here (no lifespan)
    app.dependency_overrides[get_session] = lambda: None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await upload(client, wav_bytes(1))
    assert r.status_code == 401
