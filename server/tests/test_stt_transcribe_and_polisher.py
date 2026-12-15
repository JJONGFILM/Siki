"""Tests for gemini-3.5-transcribe native config, 429 fallback, and Speakly-style TranscriptPolisher."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from siki.config import SikiSettings
from siki.domain.models import EpisodeStatus, TranscriptSegment, utc_now
from siki.main import create_app
from siki.stt.base import RawSegment, STTResult, Transcriber
from siki.stt.cloud_plugins import GeminiTranscriber
from siki.stt.polisher import TranscriptPolisher, apply_heuristic_polish
from tests.conftest import make_wav_bytes


@pytest.mark.asyncio
async def test_gemini_35_transcribe_uses_audio_transcription_config_and_falls_back_on_429(
    tmp_path: Path,
) -> None:
    wav_path = tmp_path / "sample.wav"
    wav_path.write_bytes(make_wav_bytes(duration_seconds=1.2, base_freq=180.0))

    seen: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen.append((request.url.path, body))
        if "gemini-transcribe-1" in request.url.path:
            if len(seen) == 1:
                return httpx.Response(
                    200,
                    json={
                        "candidates": [
                            {"content": {"parts": [{"text": "메구미가 한국어로 뭐지?"}]}}
                        ]
                    },
                )
            return httpx.Response(429, json={"error": {"code": 429, "message": "quota"}})
        if "gemini-3.5-transcribe" in request.url.path:
            return httpx.Response(429, json={"error": {"code": 429, "message": "quota"}})
        # Final fallback gemini-3.5-flash receives context_hints & returns diarized JSON
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        [
                                            {
                                                "speaker": "speaker_1",
                                                "start_ms": 0,
                                                "end_ms": 1100,
                                                "text": "시부야 라멘집 브레이크 타임 확인해줘.",
                                            }
                                        ],
                                        ensure_ascii=False,
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    stt = GeminiTranscriber(
        api_key="test-gemini-key",
        model="gemini-transcribe-1",
        fallback_model="gemini-3.5-transcribe",
        http_transport=httpx.MockTransport(handler),
    )

    # 1) Primary call uses gemini-transcribe-1 with audioTranscriptionConfig (ko-KR & customVocabulary)
    res1 = await stt.transcribe(
        wav_path,
        language="ko",
        custom_vocab=["메구미", "중급반", "Siki"],
        context_hints=["일본 애니 보다가 나왔어"],
    )
    assert res1.engine == "google:gemini-transcribe-1"
    assert res1.full_text == "메구미가 한국어로 뭐지?"
    audio_cfg = seen[0][1]["generationConfig"]["audioTranscriptionConfig"]
    assert audio_cfg["languageCodes"] == ["ko-KR"]
    assert set(audio_cfg["customVocabulary"]) == {"메구미", "중급반", "Siki"}

    # 2) On 429 across transcribe models, cascades cleanly to gemini-3.5-flash WITH recent context hints
    res2 = await stt.transcribe(
        wav_path,
        language="ko",
        custom_vocab=["시부야"],
        context_hints=["도쿄 시부야 호텔 알아보자"],
    )
    assert res2.engine == "google:gemini-3.5-flash"
    assert "시부야 라멘집" in res2.full_text
    fallback_prompt = seen[-1][1]["contents"][0]["parts"][1]["text"]
    assert "도쿄 시부야 호텔 알아보자" in fallback_prompt


@pytest.mark.asyncio
async def test_speakly_polisher_cleans_utterances_episodes_and_rejects_hallucinations(
    tmp_path: Path,
) -> None:
    # 1) Deterministic heuristic polish (offline / zero-latency)
    cleaned = apply_heuristic_polish(
        "어... 그... 중국반 중국반 무조건 오픈해야 해.",
        confusion_pairs=[("중국반", "중급반")],
    )
    assert cleaned == "중급반 무조건 오픈해야 해."

    # 2) Gemini AI context polish (utterance + holistic episode + refusal guard)
    call_count = 0

    def polish_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        body = json.loads(request.content.decode("utf-8"))
        user_txt = body["contents"][0]["parts"][0]["text"]
        if "다듬을 segments 배열" in user_txt:
            if "거부테스트" in user_txt:
                return httpx.Response(
                    200,
                    json={
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": json.dumps(
                                                {"segments": ["죄송하지만 전사할 내용이 없습니다."]},
                                                ensure_ascii=False,
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {"segments": ["메구미가 한국어로 무슨 뜻이지?"]},
                                            ensure_ascii=False,
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        # Episode-level holistic polish (uses before + after context!)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "polished_text": (
                                                "일본 애니에 나오는 메구미가 한국어로 은혜라는 뜻이더라. "
                                                "5월 가족 여행은 도쿄 대신 제주도로 가기로 했어."
                                            )
                                        },
                                        ensure_ascii=False,
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    settings = SikiSettings(
        data_dir=tmp_path,
        gemini_api_key="test-gemini-key",
        stt_polish_enabled=True,
        stt_polish_backend="gemini",
        stt_polish_model="gemini-3.8-flash",
    )
    polisher = TranscriptPolisher(settings, http_transport=httpx.MockTransport(polish_handler))
    assert polisher.backend_name == "gemini:gemini-3.8-flash"

    seg = TranscriptSegment(
        speaker_id="self",
        is_self=True,
        start_ms=0,
        end_ms=2000,
        text="어... 매금이 가 한국어로 무슨 뜻이지",
    )
    out = await polisher.polish_utterance(
        [seg],
        recent_utterances=["일본 애니에 메구미가 나와"],
        confusion_pairs=[("매금이", "메구미")],
        palace_terms=["메구미"],
    )
    assert out.polished_text == "메구미가 한국어로 무슨 뜻이지?"
    assert out.segments[0].is_self is True
    assert out.changed is True

    # Guardrail: refusal hallucination must be rejected in favor of heuristic text
    bad_seg = TranscriptSegment(
        speaker_id="self",
        is_self=True,
        start_ms=0,
        end_ms=1000,
        text="거부테스트 문장",
    )
    safe_out = await polisher.polish_utterance([bad_seg])
    assert safe_out.polished_text == "거부테스트 문장"

    # Holistic episode polish
    ep_pol = await polisher.polish_episode(
        "어... 매금이가 한국어로 뭐더라.\n일본어로 메구미가 은혜래. 도쿄... 아니 제주도로 가자."
    )
    assert "메구미" in ep_pol and "제주도" in ep_pol
    assert call_count == 3


@pytest.mark.asyncio
async def test_pipeline_passes_recent_context_to_stt_and_stores_episode_polished_text(
    tmp_path: Path,
) -> None:
    seen_contexts: list[list[str] | None] = []

    class ContextRecordingTranscriber(Transcriber):
        def __init__(self) -> None:
            self.lines = [
                "어... 도쿄 시부야 호텔 알아봐야겠다.",
                "음... 시부야 라멘집 브레이크 타임도 확인해야 해.",
            ]
            self.i = 0

        @property
        def name(self) -> str:
            return "ctx-recorder:ko"

        async def transcribe(
            self,
            audio_path: Path,
            *,
            language: str = "ko",
            custom_vocab: list[str] | None = None,
            context_hints: list[str] | None = None,
        ) -> STTResult:
            seen_contexts.append(context_hints)
            text = self.lines[min(self.i, len(self.lines) - 1)]
            self.i += 1
            return STTResult(
                engine=self.name,
                language="ko-KR",
                full_text=text,
                segments=[RawSegment(start_ms=0, end_ms=1500, text=text, speaker_id="speaker_0")],
            )

    settings = SikiSettings(
        data_dir=tmp_path / "pipe_pol",
        api_key="pol-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        episode_silence_seconds=75.0,
        stt_polish_enabled=True,
        stt_polish_backend="auto",
    )
    app = create_app(settings, transcriber=ContextRecordingTranscriber(), mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    wav = make_wav_bytes(duration_seconds=1.5, base_freq=180.0)
    t0 = utc_now() - timedelta(minutes=2)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for idx in range(2):
            start = t0 + timedelta(seconds=idx * 4)
            up = await client.post(
                "/v1/chunks/upload",
                headers=headers,
                data={
                    "session_id": "sess_pol",
                    "started_at": start.isoformat(),
                    "ended_at": (start + timedelta(seconds=2)).isoformat(),
                    "duration_seconds": "2.0",
                },
                files={"audio": (f"p{idx}.wav", wav, "audio/wav")},
            )
            await app.state.processor.process_chunk(up.json()["chunk_id"])

        # Chunk 2 received chunk 1's polished utterance as context_hints!
        assert seen_contexts[0] is None
        assert seen_contexts[1] is not None
        assert "도쿄 시부야 호텔 알아봐야겠다." in seen_contexts[1][0]
        assert not seen_contexts[1][0].startswith("어...")

        flush = await client.post("/v1/episodes/flush", headers=headers, json={"force": True})
        assert flush.status_code == 200
        eps = app.state.db.list_episodes(status=EpisodeStatus.FINALIZED)
        assert len(eps) == 1
        assert "도쿄 시부야 호텔" in eps[0].polished_text
        assert "어..." not in eps[0].polished_text
        assert "음..." not in eps[0].polished_text

        h = (await client.get("/health")).json()
        assert h["stt_polish_backend"] == "heuristic"

    app.state.db.close()
