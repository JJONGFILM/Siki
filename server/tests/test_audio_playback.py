"""Tests for authenticated audio playback streaming endpoint."""

from __future__ import annotations

import httpx
import pytest

from tests.conftest import make_wav_bytes


@pytest.mark.asyncio
async def test_stream_chunk_audio_playback_auth_and_forget(app, settings) -> None:
    wav_bytes = make_wav_bytes(duration_seconds=1.2, base_freq=260.0)
    headers = {"X-API-Key": settings.api_key}
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        upload = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={"session_id": "sess-play", "duration_seconds": "1.2"},
            files={"audio": ("clip.wav", wav_bytes, "audio/wav")},
        )
        assert upload.status_code == 202
        chunk_id = upload.json()["chunk_id"]

        # Unauthenticated request must be rejected
        unauth = await client.get(f"/v1/chunks/{chunk_id}/audio")
        assert unauth.status_code == 401

        # Authenticated HEAD & GET stream exact audio bytes
        head_resp = await client.head(f"/v1/chunks/{chunk_id}/audio", headers=headers)
        assert head_resp.status_code == 200
        assert int(head_resp.headers["content-length"]) == len(wav_bytes)

        get_resp = await client.get(f"/v1/chunks/{chunk_id}/audio", headers=headers)
        assert get_resp.status_code == 200
        assert get_resp.content == wav_bytes

        # After Forget, audio must return 404
        forget = await client.post("/v1/forget", headers=headers, json={"minutes": 5})
        assert forget.status_code == 200
        missing = await client.get(f"/v1/chunks/{chunk_id}/audio", headers=headers)
        assert missing.status_code == 404

    app.state.db.close()
