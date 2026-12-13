"""Verify one-tap Forget window and 7-day raw audio auto-expiry."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from siki.domain.models import utc_now
from tests.conftest import make_wav_bytes


@pytest.mark.asyncio
async def test_forget_recent_deletes_audio_and_transcript(app, settings) -> None:
    wav = make_wav_bytes(duration_seconds=1.0, base_freq=180.0)
    headers = {"X-API-Key": settings.api_key}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        up = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={"session_id": "sess_forget", "duration_seconds": "1.0"},
            files={"audio": ("recent.wav", wav, "audio/wav")},
        )
        chunk_id = up.json()["chunk_id"]
        chunk = app.state.db.get_chunk(chunk_id)
        assert chunk and chunk.audio_path and Path(chunk.audio_path).exists()

        await app.state.processor.process_chunk(chunk_id)
        assert len(app.state.db.list_transcripts()) == 1

        forget_resp = await client.post(
            "/v1/forget",
            headers=headers,
            json={"minutes": 5},
        )
        assert forget_resp.status_code == 200
        assert forget_resp.json()["deleted_chunks"] == 1
        assert forget_resp.json()["deleted_audio_files"] == 1

        assert not Path(chunk.audio_path).exists()
        assert app.state.db.get_chunk(chunk_id) is None
        assert app.state.db.list_transcripts() == []

    app.state.db.close()


@pytest.mark.asyncio
async def test_retention_expiry_removes_raw_audio_but_keeps_transcript(app, settings) -> None:
    wav = make_wav_bytes(duration_seconds=1.0, base_freq=180.0)
    headers = {"X-API-Key": settings.api_key}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        up = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={"session_id": "sess_ret", "duration_seconds": "1.0"},
            files={"audio": ("old.wav", wav, "audio/wav")},
        )
        chunk_id = up.json()["chunk_id"]
        await app.state.processor.process_chunk(chunk_id)

        chunk = app.state.db.get_chunk(chunk_id)
        assert chunk and chunk.audio_path
        audio_file = Path(chunk.audio_path)
        assert audio_file.exists()

        # Simulate 8 days passing so expires_at is in the past
        past_iso = (utc_now() - timedelta(days=1)).isoformat()
        app.state.db._conn.execute(
            "UPDATE audio_chunks SET expires_at = ? WHERE chunk_id = ?",
            (past_iso, chunk_id),
        )
        app.state.db._conn.commit()

        deleted = app.state.processor.sweep_expired_audio()
        assert deleted == 1
        assert not audio_file.exists()

        # Transcript & summary MUST remain permanently
        transcripts = app.state.db.list_transcripts()
        assert len(transcripts) == 1
        assert "도쿄" in transcripts[0].full_text

    app.state.db.close()
