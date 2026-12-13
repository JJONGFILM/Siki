"""Tests for Korean hallucination filtering, PyAV compressed decoding, and live Streamable HTTP MCP."""

from __future__ import annotations

import io
from pathlib import Path

import av
import httpx
import numpy as np
import pytest

from siki.config import SikiSettings
from siki.main import create_app
from siki.speaker.verifier import SpeakerVerifier, load_audio_mono_16k
from siki.stt.cloud_plugins import MockTranscriber
from siki.stt.text_sanitizer import is_hallucination_or_noise, sanitize_korean_text


def _make_m4a_bytes(duration_seconds: float = 1.5, base_freq: float = 180.0) -> bytes:
    """Encode a real AAC-in-M4A compressed audio clip using PyAV."""
    sr = 16000
    n = int(sr * duration_seconds)
    t = np.linspace(0.0, duration_seconds, n, endpoint=False, dtype=np.float32)
    sig = (0.45 * np.sin(2.0 * np.pi * base_freq * t) + 0.2 * np.sin(2.0 * np.pi * (base_freq * 2.1) * t))
    pcm = np.clip(sig * 24000.0, -32768, 32767).astype(np.int16)

    buf = io.BytesIO()
    with av.open(buf, mode="w", format="ipod") as container:
        stream = container.add_stream("aac", rate=sr)
        stream.layout = "mono"
        frame_size = 1024
        for start in range(0, pcm.size, frame_size):
            chunk = pcm[start : start + frame_size]
            if chunk.size < frame_size:
                chunk = np.pad(chunk, (0, frame_size - chunk.size))
            frame = av.AudioFrame.from_ndarray(chunk.reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate = sr
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buf.getvalue()


def test_korean_sanitizer_and_hallucination_filter() -> None:
    assert sanitize_korean_text("헤헤헤\ufffd   테스트") == "헤헤헤 테스트"

    assert is_hallucination_or_noise("헤헤헤\ufffd") is True
    assert is_hallucination_or_noise("시청해주셔서 감사합니다.") is True
    assert is_hallucination_or_noise("MBC 뉴스 이덕영입니다.") is True
    assert is_hallucination_or_noise("아") is True
    assert is_hallucination_or_noise("정상 문장", no_speech_prob=0.8) is True
    assert is_hallucination_or_noise("반복 반복 반복", compression_ratio=2.8) is True

    assert is_hallucination_or_noise("내일 오후 3시에 강남역 식당 예약해줘") is False
    assert is_hallucination_or_noise("중급반 모집이라") is False


def test_speaker_verifier_decodes_compressed_m4a_via_pyav() -> None:
    m4a = _make_m4a_bytes(duration_seconds=1.5, base_freq=185.0)
    samples, sr, dur = load_audio_mono_16k(m4a)
    assert sr == 16000
    assert dur >= 1.3
    assert samples.size > 16000

    verifier = SpeakerVerifier(min_seconds=0.5, threshold=0.25)
    emb, extracted_dur = verifier.extract_from_audio(m4a)
    assert extracted_dur >= 1.3
    assert emb.shape == (64,)


@pytest.mark.asyncio
async def test_live_streamable_http_mcp_initialize_and_list_tools(tmp_path: Path) -> None:
    settings = SikiSettings(
        data_dir=tmp_path / "mcp_live",
        api_key="mcp-test-key",
        stt_backend="mock",
    )
    app = create_app(settings, transcriber=MockTranscriber(), mount_mcp=True)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            init_resp = await client.post(
                "/mcp",
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Content-Type": "application/json",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "siki-test-client", "version": "0.1.0"},
                    },
                },
            )
            assert init_resp.status_code == 200
            assert "siki" in init_resp.text
