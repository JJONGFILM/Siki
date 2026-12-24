"""Tests for Adaptive Speech Memory, Week-1 Calibration, voiceprint blending & CER."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from siki.config import SikiSettings
from siki.main import create_app
from siki.memory.speech_memory import compute_korean_cer, extract_correction_pairs
from siki.stt.base import RawSegment, STTResult, Transcriber
from tests.conftest import make_wav_bytes


class VocabCapturingTranscriber(Transcriber):
    def __init__(self) -> None:
        self.seen_vocabs: list[list[str] | None] = []

    @property
    def name(self) -> str:
        return "capturing:ko"

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
    ) -> STTResult:
        self.seen_vocabs.append(list(custom_vocab) if custom_vocab else None)
        text = (
            "중급반 무조건 오픈해야 되고 중급반 모집이라"
            if custom_vocab and "중급반" in custom_vocab
            else "중국어 무조건 오픈해야 되고 중국반 모집이라"
        )
        return STTResult(
            engine=self.name,
            language="ko-KR",
            full_text=text,
            segments=[RawSegment(start_ms=0, end_ms=1500, text=text, speaker_id="speaker_0", confidence=0.9)],
        )


def test_extract_correction_pairs_and_korean_cer() -> None:
    orig = "내일 중국어 무조건 오픈해야 되고 오픈 소스 등록하고 중국반 모집이라"
    corr = "내일 중급반 무조건 오픈해야 되고 오픈소스 등록하고 중급반 모집이라"
    pairs = extract_correction_pairs(orig, corr)
    as_tuples = {(p.wrong, p.right) for p in pairs}

    assert ("중국어", "중급반") in as_tuples
    assert ("중국반", "중급반") in as_tuples
    assert ("오픈 소스", "오픈소스") in as_tuples

    assert compute_korean_cer(corr, corr) == 0.0
    assert 0.0 < compute_korean_cer(corr, orig) < 0.25


@pytest.mark.asyncio
async def test_week1_calibration_learns_memory_blends_voiceprint_and_injects_on_retranscribe(
    settings: SikiSettings,
) -> None:
    stt = VocabCapturingTranscriber()
    app = create_app(settings, transcriber=stt, mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    wav = make_wav_bytes(duration_seconds=2.0, base_freq=180.0)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Enroll initial self voice
        en = await client.post(
            "/v1/voice-profile/enroll",
            headers=headers,
            data={"label": "self", "is_self": "true"},
            files={"audio": ("self.wav", wav, "audio/wav")},
        )
        assert en.status_code == 200
        initial_sec = en.json()["sample_duration_seconds"]

        # 2. Upload & transcribe without any learned speech memory yet
        up = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={"session_id": "sess_cal", "duration_seconds": "2.0"},
            files={"audio": ("seg.wav", wav, "audio/wav")},
        )
        chunk_id = up.json()["chunk_id"]
        tr = await app.state.processor.process_chunk(chunk_id)
        assert tr is not None
        assert "중국어" in tr.full_text
        assert stt.seen_vocabs[-1] is None

        # 3. User corrects 중국어/중국반 -> 중급반 and confirms self voice
        cal = await client.post(
            f"/v1/transcripts/{tr.transcript_id}/calibrate",
            headers=headers,
            json={
                "corrected_text": "중급반 무조건 오픈해야 되고 중급반 모집이라",
                "is_self_confirmed": True,
            },
        )
        assert cal.status_code == 200
        cal_body = cal.json()
        assert cal_body["voiceprint_updated"] is True
        learned_rights = {p["right"] for p in cal_body["learned_pairs"]}
        assert "중급반" in learned_rights

        # 4. Speech memory endpoint & MCP tool reflect learned confusion pairs & expanded voiceprint
        mem_resp = await client.get("/v1/memory/speech", headers=headers)
        assert mem_resp.status_code == 200
        mem = mem_resp.json()
        assert mem["total_corrections"] == 1
        assert mem["ground_truth_samples"] == 1
        assert mem["self_voice_seconds"] > initial_sec
        term_entry = next(t for t in mem["terms"] if t["term"] == "중급반")
        assert set(term_entry["confused_forms"]) == {"중국어", "중국반"}

        mcp_mem = await app.state.mcp_server.call_tool("get_speech_memory", {"limit": 10})
        assert any(t["term"] == "중급반" for t in mcp_mem.structured_content["result"])

        # 5. Retranscribing automatically injects learned memory AND preserves ground-truth corrections
        re_resp = await client.post(
            f"/v1/transcripts/{tr.transcript_id}/retranscribe",
            headers=headers,
        )
        assert re_resp.status_code == 200
        assert "중급반" in re_resp.json()["active_memory_terms"]
        assert "중급반" in re_resp.json()["transcript"]["full_text"]
        assert stt.seen_vocabs[-1] is not None and "중급반" in stt.seen_vocabs[-1]

        # Ground-truth correction must NOT be cascade-deleted by retranscription
        assert len(app.state.db.list_corrections()) == 1

    app.state.db.close()


@pytest.mark.asyncio
async def test_negative_speaker_feedback_learns_non_self_profile_and_text_only_does_not_mutate_voiceprint(
    settings: SikiSettings,
) -> None:
    stt = VocabCapturingTranscriber()
    app = create_app(settings, transcriber=stt, mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    self_wav = make_wav_bytes(duration_seconds=2.0, base_freq=180.0)
    other_wav = make_wav_bytes(duration_seconds=2.0, base_freq=420.0)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        en = await client.post(
            "/v1/voice-profile/enroll",
            headers=headers,
            data={"label": "self", "is_self": "true"},
            files={"audio": ("self.wav", self_wav, "audio/wav")},
        )
        assert en.status_code == 200
        before_sec = en.json()["sample_duration_seconds"]

        up = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={"session_id": "sess_neg", "duration_seconds": "2.0"},
            files={"audio": ("other.wav", other_wav, "audio/wav")},
        )
        chunk_id = up.json()["chunk_id"]
        tr = await app.state.processor.process_chunk(chunk_id, bypass_pre_gate=True)
        assert tr is not None

        # 1. Text-only correction (is_self_confirmed=None) must NOT touch voiceprint
        text_only = await client.post(
            f"/v1/transcripts/{tr.transcript_id}/calibrate",
            headers=headers,
            json={"corrected_text": "중급반 무조건 오픈해야 되고 중급반 모집이라"},
        )
        assert text_only.status_code == 200
        assert text_only.json()["voiceprint_updated"] is False
        assert text_only.json()["negative_profile_saved"] is False
        assert app.state.db.get_self_voice_profile().sample_duration_seconds == before_sec

        # 2. Marking "not my voice" (is_self_confirmed=False) flips has_self_speech & saves non-self profile
        neg = await client.post(
            f"/v1/transcripts/{tr.transcript_id}/calibrate",
            headers=headers,
            json={"is_self_confirmed": False},
        )
        assert neg.status_code == 200
        neg_body = neg.json()
        assert neg_body["voiceprint_updated"] is False
        assert neg_body["negative_profile_saved"] is True
        assert neg_body["transcript"]["has_self_speech"] is False
        assert neg_body["transcript"]["kind"] in ("background", "conversation")

        # Verify the saved non-self profile now exists and rejects other_wav
        profiles = app.state.db.list_voice_profiles()
        assert any(p.profile_id == f"other_{chunk_id}" and not p.is_self for p in profiles)
        other_emb, _ = app.state.speaker_verifier.extract_from_audio(other_wav)
        is_self_after, _ = app.state.speaker_verifier.match_embedding(other_emb, profiles)
        assert is_self_after is False

    app.state.db.close()


@pytest.mark.asyncio
async def test_registered_corrections_reach_background_speech(settings: SikiSettings) -> None:
    class NameTranscriber(VocabCapturingTranscriber):
        async def transcribe(self, audio_path: Path, **_: object) -> STTResult:
            text = "하영이한테 모르게 전화해"
            segment = RawSegment(start_ms=0, end_ms=2000, text=text, speaker_id="speaker_0", confidence=0.9)
            return STTResult(engine=self.name, language="ko-KR", full_text=text, segments=[segment])

    app = create_app(settings, transcriber=NameTranscriber(), mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post(
            "/v1/voice-profile/enroll",
            headers=headers,
            data={"label": "self", "is_self": "true"},
            files={"audio": ("self.wav", make_wav_bytes(duration_seconds=2.0, base_freq=180.0), "audio/wav")},
        )
        await client.post(
            "/v1/memory/speech/terms",
            headers=headers,
            json={"term": "하용", "confused_forms": ["하영"]},
        )
        app.state.db.learn_speech_term("물게", confused_form="모르게")
        up = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={"session_id": "sess_bg", "duration_seconds": "2.0"},
            files={"audio": ("other.wav", make_wav_bytes(duration_seconds=2.0, base_freq=420.0), "audio/wav")},
        )
        tr = await app.state.processor.process_chunk(up.json()["chunk_id"], bypass_pre_gate=True)

    assert tr is not None and tr.kind.value == "background"
    # The registered name is fixed; the pair learned from an edit is left to the polisher
    assert tr.full_text == "하용이한테 모르게 전화해"
    assert tr.segments[0].text == tr.full_text
    app.state.db.close()
