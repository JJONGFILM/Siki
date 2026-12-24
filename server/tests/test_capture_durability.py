"""Verify Chronicle's capture-durability invariant: audio persistence never fails on STT outage."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from siki.config import SikiSettings
from siki.domain.models import ChunkStatus
from siki.main import create_app
from siki.stt.base import STTResult, Transcriber
from tests.conftest import make_wav_bytes


class CrashingTranscriber(Transcriber):
    @property
    def name(self) -> str:
        return "crashing:stt"

    async def transcribe(self, audio_path: Path, *, language: str = "ko", custom_vocab=None) -> STTResult:
        raise RuntimeError("Simulated STT engine crash")


@pytest.mark.asyncio
async def test_audio_survives_stt_crash_and_deduplicates_retries(settings: SikiSettings) -> None:
    app = create_app(settings, transcriber=CrashingTranscriber(), mount_mcp=False)
    wav = make_wav_bytes(duration_seconds=1.2, base_freq=185.0)
    headers = {"X-API-Key": settings.api_key}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={"session_id": "sess_1", "client_chunk_id": "wal_001", "duration_seconds": "1.2"},
            files={"audio": ("seg1.wav", wav, "audio/wav")},
        )
        assert resp.status_code == 202
        body = resp.json()
        assert body["deduplicated"] is False
        chunk_id = body["chunk_id"]

        # Retry with same client_chunk_id (offline WAL retry) must deduplicate
        retry_resp = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={"session_id": "sess_1", "client_chunk_id": "wal_001", "duration_seconds": "1.2"},
            files={"audio": ("seg1.wav", wav, "audio/wav")},
        )
        assert retry_resp.status_code == 202
        assert retry_resp.json()["chunk_id"] == chunk_id
        assert retry_resp.json()["deduplicated"] is True

        # Run processor directly — STT crashes, yet audio file MUST stay intact on disk
        result = await app.state.processor.process_chunk(chunk_id)
        assert result is None

        chunk = app.state.db.get_chunk(chunk_id)
        assert chunk is not None
        assert chunk.status == ChunkStatus.FAILED
        assert "Simulated STT engine crash" in (chunk.error_message or "")
        assert chunk.audio_path is not None
        assert Path(chunk.audio_path).exists()
        assert Path(chunk.audio_path).read_bytes() == wav

        # Verify interrupted PROCESSING chunks are listed for restart recovery
        app.state.db.update_chunk_status(chunk_id, ChunkStatus.PROCESSING)
        recovered_ids = [c.chunk_id for c in app.state.db.list_pending_chunks()]
        assert chunk_id in recovered_ids

    app.state.db.close()


class RateLimitedTranscriber(Transcriber):
    """Returns 429 for the first `failures` calls, like an exhausted Gemini quota."""

    def __init__(self, failures: int, message: str = "quota exceeded per minute") -> None:
        self.failures = failures
        self.message = message
        self.seen: list[str] = []

    @property
    def name(self) -> str:
        return "rate-limited:stt"

    async def transcribe(self, audio_path: Path, *, language: str = "ko", custom_vocab=None) -> STTResult:
        self.seen.append(audio_path.stem)
        if len(self.seen) <= self.failures:
            request = httpx.Request("POST", "https://stt.example/transcribe")
            response = httpx.Response(429, request=request, text=self.message)
            response.raise_for_status()
        return STTResult(engine=self.name, language="ko-KR", full_text="", segments=[])


async def _upload(client: httpx.AsyncClient, settings: SikiSettings, index: int) -> str:
    started = datetime(2026, 12, 21, 4, index, tzinfo=UTC)
    resp = await client.post(
        "/v1/chunks/upload",
        headers={"X-API-Key": settings.api_key},
        data={
            "session_id": "sess_1",
            "client_chunk_id": f"wal_{index}",
            "duration_seconds": "1.2",
            "started_at": started.isoformat(),
            "ended_at": (started + timedelta(seconds=1.2)).isoformat(),
        },
        files={"audio": ("seg.wav", make_wav_bytes(duration_seconds=1.2), "audio/wav")},
    )
    assert resp.status_code == 202
    return resp.json()["chunk_id"]


@pytest.mark.asyncio
async def test_rate_limited_chunks_are_retried_in_capture_order(
    settings: SikiSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("siki.pipeline.processor.STT_RETRY_DELAYS_SECONDS", (0.0, 0.0, 0.0))
    stt = RateLimitedTranscriber(failures=2)
    app = create_app(settings, transcriber=stt, mount_mcp=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        first = await _upload(client, settings, 1)
        second = await _upload(client, settings, 2)
        await asyncio.wait_for(app.state.processor._queue.join(), timeout=5)

        assert stt.seen == [first, first, first, second]
        for chunk_id in (first, second):
            assert app.state.db.get_chunk(chunk_id).status == ChunkStatus.TRANSCRIBED


@pytest.mark.asyncio
async def test_daily_quota_holds_the_oldest_chunk_until_quota_returns(
    settings: SikiSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("siki.pipeline.processor.STT_RETRY_DELAYS_SECONDS", (0.0,))
    monkeypatch.setattr("siki.pipeline.processor.DAILY_QUOTA_POLL_SECONDS", 0.0)
    quota_id = "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
    stt = RateLimitedTranscriber(failures=5, message=quota_id)
    app = create_app(settings, transcriber=stt, mount_mcp=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        first = await _upload(client, settings, 1)
        second = await _upload(client, settings, 2)
        await asyncio.wait_for(app.state.processor._queue.join(), timeout=5)

        assert stt.seen == [first] * 6 + [second]


@pytest.mark.asyncio
async def test_restart_recovers_failed_chunks_but_not_expired_ones(settings: SikiSettings) -> None:
    app = create_app(settings, transcriber=CrashingTranscriber(), mount_mcp=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        later = await _upload(client, settings, 2)
        earlier = await _upload(client, settings, 1)
        expired = await _upload(client, settings, 0)
    db = app.state.db
    for chunk_id in (later, earlier, expired):
        db.update_chunk_status(chunk_id, ChunkStatus.FAILED, "429 Too Many Requests")
    db._conn.execute("UPDATE audio_chunks SET audio_path = NULL WHERE chunk_id = ?", (expired,))
    db._conn.commit()
    db.close()

    stt = RateLimitedTranscriber(failures=0)
    restarted = create_app(settings, transcriber=stt, mount_mcp=False)
    async with restarted.router.lifespan_context(restarted):
        await asyncio.wait_for(restarted.state.processor._queue.join(), timeout=5)
        assert stt.seen == [earlier, later]
        assert restarted.state.db.get_chunk(earlier).status == ChunkStatus.TRANSCRIBED
