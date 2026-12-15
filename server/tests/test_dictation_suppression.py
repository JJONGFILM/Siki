"""Tests for Mac dictation (Genspark Speakly) overlap suppression."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from siki.config import SikiSettings
from siki.domain.models import ConversationKind, utc_now
from siki.main import create_app
from siki.pipeline.suppression import DictationSuppressionTracker
from siki.stt.base import RawSegment, STTResult, Transcriber
from tests.conftest import make_wav_bytes


class CountingTranscriber(Transcriber):
    def __init__(self) -> None:
        self.calls = 0

    @property
    def name(self) -> str:
        return "counting:ko"

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
    ) -> STTResult:
        self.calls += 1
        txt = "내일 오후 3시에 강남역 식당 예약해줘."
        return STTResult(
            engine=self.name,
            language="ko-KR",
            full_text=txt,
            segments=[RawSegment(start_ms=0, end_ms=1500, text=txt, speaker_id="speaker_0")],
        )


def test_suppression_tracker_handles_overlap_tail_and_stale_timeout() -> None:
    tracker = DictationSuppressionTracker(lead_seconds=1.5, tail_seconds=2.0, stale_timeout_seconds=30.0)
    t0 = utc_now()

    tracker.report_state(active=True, app_bundle_id="ai.mainfunc.genspark.voice.beta", observed_at=t0)
    assert tracker.is_active(now=t0 + timedelta(seconds=2)) is True

    # Chunk recorded during Speakly window overlaps
    ov = tracker.find_overlap(
        t0 + timedelta(seconds=1),
        t0 + timedelta(seconds=4),
        now=t0 + timedelta(seconds=5),
    )
    assert ov is not None
    assert ov.app_bundle_id == "ai.mainfunc.genspark.voice.beta"

    # Close window at t0 + 6s; chunk arriving late from phone (recorded at t0+2..t0+5) STILL overlaps!
    tracker.report_state(
        active=False,
        app_bundle_id="ai.mainfunc.genspark.voice.beta",
        observed_at=t0 + timedelta(seconds=6),
    )
    assert tracker.is_active(now=t0 + timedelta(seconds=7)) is False
    late_ov = tracker.find_overlap(
        t0 + timedelta(seconds=2),
        t0 + timedelta(seconds=5),
        now=t0 + timedelta(seconds=20),
    )
    assert late_ov is not None

    # Unrelated chunk 15s later does NOT overlap
    no_ov = tracker.find_overlap(
        t0 + timedelta(seconds=15),
        t0 + timedelta(seconds=18),
        now=t0 + timedelta(seconds=20),
    )
    assert no_ov is None

    # Stale open window auto-closes after stale_timeout_seconds if Mac app crashes
    t_crash = t0 + timedelta(seconds=40)
    tracker.report_state(active=True, app_bundle_id="ai.mainfunc.genspark.voice.beta", observed_at=t_crash)
    assert tracker.is_active(now=t_crash + timedelta(seconds=35)) is False


@pytest.mark.asyncio
async def test_pipeline_skips_phone_chunk_overlapping_speakly_and_processes_normal_chunk(
    tmp_path: Path,
) -> None:
    stt = CountingTranscriber()
    settings = SikiSettings(
        data_dir=tmp_path / "sup_test",
        api_key="sup-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        episode_silence_seconds=75.0,
        stt_polish_enabled=False,
    )
    app = create_app(settings, transcriber=stt, mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    wav = make_wav_bytes(duration_seconds=2.0, base_freq=180.0)
    base = utc_now()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1) Mac reports Speakly dictation active from base..base+5s
        r1 = await client.post(
            "/v1/capture/suppression",
            headers=headers,
            json={
                "active": True,
                "app_bundle_id": "ai.mainfunc.genspark.voice.beta",
                "observed_at": base.isoformat(),
            },
        )
        assert r1.status_code == 200
        assert r1.json()["active"] is True

        h = (await client.get("/health")).json()
        assert h["dictation_suppression_active"] is True

        r2 = await client.post(
            "/v1/capture/suppression",
            headers=headers,
            json={
                "active": False,
                "app_bundle_id": "ai.mainfunc.genspark.voice.beta",
                "observed_at": (base + timedelta(seconds=5)).isoformat(),
            },
        )
        assert r2.status_code == 200
        assert r2.json()["active"] is False

        # 2) Phone uploads chunk recorded during Speakly (base+1s .. base+4s) -> MUST be skipped!
        up1 = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={
                "session_id": "sess_sup",
                "started_at": (base + timedelta(seconds=1)).isoformat(),
                "ended_at": (base + timedelta(seconds=4)).isoformat(),
                "duration_seconds": "3.0",
            },
            files={"audio": ("speakly.wav", wav, "audio/wav")},
        )
        tr1 = await app.state.processor.process_chunk(up1.json()["chunk_id"])
        assert tr1 is not None
        assert tr1.kind == ConversationKind.BACKGROUND
        assert tr1.full_text == ""
        assert "suppressed:mac_dictation" in tr1.stt_engine
        assert stt.calls == 0
        assert app.state.db.list_handoffs(limit=20) == []

        st = (await client.get("/v1/capture/suppression", headers=headers)).json()
        assert st["skipped_chunks"] == 1

        # 3) Phone uploads normal chunk 20s later -> processed normally!
        up2 = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={
                "session_id": "sess_sup",
                "started_at": (base + timedelta(seconds=20)).isoformat(),
                "ended_at": (base + timedelta(seconds=22)).isoformat(),
                "duration_seconds": "2.0",
            },
            files={"audio": ("normal.wav", wav, "audio/wav")},
        )
        tr2 = await app.state.processor.process_chunk(up2.json()["chunk_id"])
        assert tr2 is not None
        assert "강남역" in tr2.full_text
        assert stt.calls == 1

    app.state.db.close()
