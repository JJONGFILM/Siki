"""Verify Chronicle's capture-durability invariant: audio persistence never fails on STT outage."""

from __future__ import annotations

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
