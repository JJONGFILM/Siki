"""Tests for gemini-transcribe-1 STT and Speakly-style TranscriptPolisher (Claude/Gemini)."""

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
from siki.stt.cloud_plugins import GeminiTranscriber, MaiTranscriber
from siki.stt.polisher import TranscriptPolisher, apply_heuristic_polish
from tests.conftest import make_wav_bytes


@pytest.mark.asyncio
async def test_gemini_transcribe_uses_audio_transcription_config_and_explicit_fallback(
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
        # Explicit multimodal fallback model receives context_hints & returns diarized JSON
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

    # 1) Default fallback_model is empty: never silently falls back to Gemini 3.x
    strict_stt = GeminiTranscriber(
        api_key="test-gemini-key",
        model="gemini-transcribe-1",
        http_transport=httpx.MockTransport(handler),
    )
    assert strict_stt.fallback_model == ""

    res1 = await strict_stt.transcribe(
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

    # 2) Explicit fallback model is used on 429 WITH recent context hints
    stt_with_fallback = GeminiTranscriber(
        api_key="test-gemini-key",
        model="gemini-transcribe-1",
        fallback_model="gemini-4-hydrogen",
        http_transport=httpx.MockTransport(handler),
    )
    res2 = await stt_with_fallback.transcribe(
        wav_path,
        language="ko",
        custom_vocab=["시부야"],
        context_hints=["도쿄 시부야 호텔 알아보자"],
    )
    assert res2.engine == "google:gemini-4-hydrogen"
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
        stt_polish_model="gemini-4-hydrogen",
    )
    polisher = TranscriptPolisher(settings, http_transport=httpx.MockTransport(polish_handler))
    assert polisher.backend_name == "gemini:gemini-4-hydrogen"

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
async def test_anthropic_claude_polisher_handles_fenced_json_and_episode_model_override(
    tmp_path: Path,
) -> None:
    seen_models: list[str] = []

    def claude_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.anthropic.com/v1/messages"
        assert request.headers.get("x-api-key") == "sk-ant-test"
        body = json.loads(request.content.decode("utf-8"))
        # Claude 5.x rejects deprecated `temperature` parameter with HTTP 400
        assert "temperature" not in body
        seen_models.append(body["model"])
        user_txt = body["messages"][0]["content"]
        if "다듬을 segments 배열" in user_txt:
            # Verify markdown ```json ... ``` fenced output from Claude Haiku is parsed cleanly
            fenced = (
                '```json\n'
                '{"segments": ["근데 Jev 붙여놓고 내일 중급반 수업 끝나고 Claude Duet한테 물어봐야지."]}\n'
                '```'
            )
            return httpx.Response(200, json={"content": [{"type": "text", "text": fenced}]})
        return httpx.Response(
            200,
            json={
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "polished_text": "내일 중급반 수업 끝나고 Jev와 Claude Duet 연동을 점검하자."
                            },
                            ensure_ascii=False,
                        ),
                    }
                ]
            },
        )

    settings = SikiSettings(
        data_dir=tmp_path,
        gemini_api_key="test-gemini-key",
        anthropic_api_key="sk-ant-test",
        stt_polish_enabled=True,
        stt_polish_backend="auto",
        stt_polish_model="claude-haiku-5-5",
        stt_episode_polish_model="claude-sonnet-5-5",
    )
    polisher = TranscriptPolisher(settings, http_transport=httpx.MockTransport(claude_handler))
    assert polisher.backend_name == "anthropic:claude-haiku-5-5"

    seg = TranscriptSegment(
        speaker_id="self",
        is_self=True,
        start_ms=0,
        end_ms=2500,
        text="어... 근데 제프 붙여놓고 내일 중국반 수업 끝나고 듀엣한테 물어봐야지",
    )
    out = await polisher.polish_utterance(
        [seg],
        confusion_pairs=[("중국반", "중급반"), ("제프", "Jev")],
        palace_terms=["Jev", "Claude Duet"],
    )
    assert out.backend == "anthropic:claude-haiku-5-5"
    assert "Jev" in out.polished_text and "중급반" in out.polished_text

    ep_out = await polisher.polish_episode("어... 내일 중국반 수업 끝나고 제프랑 듀엣 연동 점검하자.")
    assert "Jev" in ep_out and "Claude Duet" in ep_out
    assert seen_models == ["claude-haiku-5-5", "claude-sonnet-5-5"]

    # Without Anthropic key (default Claude model), auto mode must NOT fall back to Gemini 3.x
    no_claude = SikiSettings(
        data_dir=tmp_path,
        gemini_api_key="test-gemini-key",
        anthropic_api_key="",
        stt_polish_enabled=True,
        stt_polish_backend="auto",
    )
    assert TranscriptPolisher(no_claude).backend_name == "heuristic"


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


@pytest.mark.asyncio
async def test_gemini_transcribe_native_diarization_splits_speakers(tmp_path: Path) -> None:
    wav_path = tmp_path / "conv.wav"
    wav_path.write_bytes(make_wav_bytes(duration_seconds=3.0, base_freq=200.0))

    seen_cfg: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_cfg.update(body["generationConfig"]["audioTranscriptionConfig"])
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": "와서 돈을 실제로 받아야 하는 건가요?",
                                    "audioTranscription": {
                                        "text": "와서 돈을 실제로 받아야 하는 건가요?",
                                        "speakerLabel": "spk:0",
                                    },
                                },
                                {
                                    "text": "네.",
                                    "audioTranscription": {
                                        "text": "네.",
                                        "speakerLabel": "spk:1",
                                    },
                                },
                            ]
                        }
                    }
                ]
            },
        )

    stt = GeminiTranscriber(
        api_key="test-gemini-key",
        model="gemini-transcribe-1",
        http_transport=httpx.MockTransport(handler),
    )
    res = await stt.transcribe(wav_path, language="ko")
    assert seen_cfg.get("diarization") is True
    assert len(res.segments) == 2
    assert res.segments[0].speaker_id == "spk_0"
    assert res.segments[1].speaker_id == "spk_1"
    assert res.segments[1].text == "네."


@pytest.mark.asyncio
async def test_glossary_and_palace_edit_auto_tuning_loop(tmp_path: Path) -> None:
    settings = SikiSettings(
        data_dir=tmp_path / "palace_edit",
        api_key="edit-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        episode_silence_seconds=75.0,
        stt_polish_enabled=True,
        stt_polish_backend="auto",
    )
    app = create_app(settings, mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    wav = make_wav_bytes(duration_seconds=1.5, base_freq=180.0)
    t0 = utc_now() - timedelta(minutes=2)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1) Register personal glossary entry (pet / family / colleague)
        reg = await client.post(
            "/v1/memory/speech/terms",
            headers=headers,
            json={
                "term": "제법이",
                "category": "반려동물",
                "description": "우리집 강아지",
                "aliases": ["제법"],
                "confused_forms": ["재법이"],
            },
        )
        assert reg.status_code == 200
        assert reg.json()["description"] == "우리집 강아지"
        assert reg.json()["aliases"] == ["제법"]

        # 2) Create and finalize an episode
        up = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={
                "session_id": "sess_edit",
                "started_at": t0.isoformat(),
                "ended_at": (t0 + timedelta(seconds=2)).isoformat(),
                "duration_seconds": "2.0",
            },
            files={"audio": ("e1.wav", wav, "audio/wav")},
        )
        await app.state.processor.process_chunk(up.json()["chunk_id"])
        flush = await client.post("/v1/episodes/flush", headers=headers, json={"force": True})
        assert flush.status_code == 200
        ep_id = flush.json()["items"][0]["episode"]["episode_id"]
        room_id = flush.json()["items"][0]["room"]["room_id"]

        # 3) Edit episode polished_text -> auto-learns diff into speech_memory_terms
        patch_ep = await client.patch(
            f"/v1/episodes/{ep_id}",
            headers=headers,
            json={
                "title": "도쿄 여행과 서빈이 일정",
                "polished_text": "도쿄 여행이나 갈까? 내일 오후 3시에 서빈이 식당 예약해줘.",
                "learn_from_edits": True,
            },
        )
        assert patch_ep.status_code == 200
        assert patch_ep.json()["episode"]["title"] == "도쿄 여행과 서빈이 일정"
        assert any(p["right"] == "서빈이" for p in patch_ep.json()["learned_pairs"])

        # 4) Edit a MemoryFact inside the room -> updates fact + refreshes room summary + learns diff
        room_detail = (await client.get(f"/v1/memory/palace/rooms/{room_id}", headers=headers)).json()
        assert room_detail["facts"]
        fact_id = room_detail["facts"][0]["fact_id"]
        patch_fact = await client.patch(
            f"/v1/memory/palace/facts/{fact_id}",
            headers=headers,
            json={"content": "박수지와 함께 도쿄 여행 계획 확정", "learn_from_edits": True},
        )
        assert patch_fact.status_code == 200
        assert "박수지" in patch_fact.json()["fact"]["content"]

        # 5) Delete a glossary term cleanly
        del_resp = await client.delete("/v1/memory/speech/terms/제법이", headers=headers)
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True

    app.state.db.close()


@pytest.mark.asyncio
async def test_polisher_never_corrupts_substrings_or_pre_mutates_before_llm(tmp_path: Path) -> None:
    from siki.memory.speech_memory import extract_correction_pairs

    # 1) 1-char confusion pairs (e.g., 뭐 -> 여보) must never corrupt 뭐야 -> 여보야
    out = apply_heuristic_polish(
        "너 컴퓨터? 뭐야? 뭐라고 물어봐야 될지도 모르겠네.",
        confusion_pairs=[("뭐", "여보"), ("중국반", "중급반")],
    )
    assert "여보" not in out
    assert "뭐야?" in out

    # 2) extract_correction_pairs ignores 1-char wrong tokens & particle-only edits
    assert extract_correction_pairs("뭐 먹어", "여보 먹어") == []
    assert extract_correction_pairs("군만두를 먹었어", "군만두가 맛있어") == [
        p
        for p in extract_correction_pairs("군만두를 먹었어", "군만두가 맛있어")
        if p.wrong != "군만두를"
    ]

    # 3) Active LLM receives unmutated text (only filler stripped) and gets confusion_pairs as hints
    seen_prompt: list[str] = []

    def claude_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_prompt.append(body["messages"][0]["content"])
        return httpx.Response(
            200,
            json={
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {"polished_text": "내 컴퓨터 좀 볼래?\n너 컴퓨터? 뭐야?"},
                            ensure_ascii=False,
                        ),
                    }
                ]
            },
        )

    settings = SikiSettings(
        data_dir=tmp_path,
        anthropic_api_key="sk-ant-test",
        stt_polish_enabled=True,
        stt_polish_backend="anthropic",
    )
    polisher = TranscriptPolisher(settings, http_transport=httpx.MockTransport(claude_handler))
    res = await polisher.polish_episode(
        "내 컴퓨터 좀 볼래?\n너 컴퓨터? 뭐야?",
        confusion_pairs=[("뭐", "여보"), ("족발", "즉발")],
    )
    assert "너 컴퓨터? 뭐야?" in seen_prompt[0]
    assert "여보야" not in seen_prompt[0]
    assert "뭐→여보" not in seen_prompt[0]
    assert "여보야" not in res


@pytest.mark.asyncio
async def test_mai_transcriber_sends_vocabulary_and_keeps_speaker_turns(tmp_path: Path) -> None:
    seen: dict[str, str] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = (await request.aread()).decode("utf-8", errors="replace")
        return httpx.Response(
            200,
            json={
                "durationMilliseconds": 3000,
                "phrases": [
                    {
                        "speaker": 1,
                        "offsetMilliseconds": 100,
                        "durationMilliseconds": 900,
                        "text": "중급반 몇 시야?",
                    },
                    {
                        "speaker": 2,
                        "offsetMilliseconds": 1200,
                        "durationMilliseconds": 800,
                        "text": "네 시요.",
                    },
                ],
            },
        )

    clip = tmp_path / "clip.wav"
    clip.write_bytes(make_wav_bytes(duration_seconds=3.0))
    stt = MaiTranscriber(
        "https://siki.example/", "test-key", http_transport=httpx.MockTransport(handler)
    )
    result = await stt.transcribe(clip, custom_vocab=["중급반", "중급반"])

    assert seen["url"].startswith("https://siki.example/speechtotext/transcriptions:transcribe?")
    assert '"phrases": ["중급반"]' in seen["body"]
    assert result.full_text == "중급반 몇 시야? 네 시요."
    assert [(s.speaker_id, s.start_ms, s.end_ms) for s in result.segments] == [
        ("speaker_1", 100, 1000),
        ("speaker_2", 1200, 2000),
    ]
