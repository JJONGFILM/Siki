"""Tests for TypeSafe AI Jev DecisionGate (System One) and real-time Fast Lane."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from siki.config import SikiSettings
from siki.decision.jev_gate import JevDecisionGate
from siki.domain.models import (
    ActionTier,
    ApprovalState,
    ContinuityAction,
    ConversationEpisode,
    EpisodeStatus,
    MemoryRoom,
    Transcript,
    utc_now,
)
from siki.main import create_app
from siki.stt.base import RawSegment, STTResult, Transcriber
from tests.conftest import make_wav_bytes


class ScriptedTranscriber(Transcriber):
    def __init__(self, lines: list[str]) -> None:
        self._lines = list(lines)
        self._idx = 0

    @property
    def name(self) -> str:
        return "scripted:jev"

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
    ) -> STTResult:
        text = self._lines[self._idx] if self._idx < len(self._lines) else self._lines[-1]
        self._idx += 1
        return STTResult(
            engine=self.name,
            language="ko-KR",
            full_text=text,
            segments=[
                RawSegment(start_ms=0, end_ms=1500, text=text, speaker_id="speaker_0", confidence=0.95)
            ],
        )


def _write_mock_duet_bridge(tmp_path: Path, capture_file: Path) -> Path:
    script = tmp_path / "mock-fastlane-bridge"
    script.write_text(
        f"""#!{sys.executable}
import json, sys
args = sys.argv[1:]
msg = sys.stdin.read()
with open({str(capture_file)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"args": args, "message": msg}}, ensure_ascii=False) + "\\n")
print(json.dumps({{
    "ok": True, "trusted": True, "duet_running": True,
    "channel": "siki", "window_title": "siki", "sent": True, "elapsed_ms": 18
}}))
""",
        encoding="utf-8",
    )
    os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
    return script


@pytest.mark.asyncio
async def test_jev_gate_systemone_protocol_and_fallback(tmp_path: Path) -> None:
    seen_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/systemone"
        assert request.headers["authorization"] == "Bearer test-jev-token"
        body = json.loads(request.content.decode("utf-8"))
        seen_requests.append(body)
        q = body["questions"]

        # 1) Utterance triage
        if "is_instant_curiosity" in q:
            utt = body["state"]["latest_utterance"]
            if "메구미" in utt:
                return httpx.Response(
                    200,
                    json={
                        "model": "jev-1.14.0",
                        "answers": {
                            "is_instant_curiosity": {"type": "noul", "noul": 0.94},
                            "is_urgent_action": {"type": "noul", "noul": 0.03},
                            "is_noise": {"type": "noul", "noul": 0.04},
                        },
                    },
                )
            if "이게 뭐야" in utt:
                return httpx.Response(
                    200,
                    json={
                        "model": "jev-1.14.0",
                        "answers": {
                            "is_instant_curiosity": {"type": "noul", "noul": 0.12},
                            "is_urgent_action": {"type": "noul", "noul": 0.01},
                            "is_noise": {"type": "noul", "noul": 0.91},
                        },
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "jev-1.14.0",
                    "answers": {
                        "is_instant_curiosity": {"type": "noul", "noul": 0.08},
                        "is_urgent_action": {"type": "noul", "noul": 0.89},
                        "is_noise": {"type": "noul", "noul": 0.05},
                    },
                },
            )

        # 2) Continuity decision
        if "has_internal_topic_shift" in q or "prev_relation" in q:
            if "has_internal_topic_shift" in q:
                return httpx.Response(
                    200,
                    json={
                        "model": "jev-1.14.0",
                        "answers": {
                            "has_internal_topic_shift": {"type": "noul", "noul": 0.88},
                            "split_index": {"type": "choice", "choice": "1", "confidence": 0.91},
                        },
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "jev-1.14.0",
                    "answers": {
                        "prev_relation": {"type": "choice", "choice": "continue", "confidence": 0.86},
                    },
                },
            )

        # 3) Topic room routing
        if "room" in q:
            return httpx.Response(
                200,
                json={
                    "model": "jev-1.14.0",
                    "answers": {
                        "domain": {"type": "choice", "choice": "travel", "confidence": 0.93},
                        "room": {"type": "choice", "choice": "rm_tokyo", "confidence": 0.89},
                    },
                },
            )
        return httpx.Response(500, json={"error": "unexpected"})

    settings = SikiSettings(
        data_dir=tmp_path,
        jev_api_key="test-jev-token",
        jev_model="jev-latest",
    )
    gate = JevDecisionGate(settings, http_transport=httpx.MockTransport(handler))
    assert gate.enabled is True
    assert gate.name == "jev:jev-latest"

    # Utterance checks
    cur = await gate.assess_utterance("메구미가 한국어로 뭐지?", ["일본어 단어 보다가 생각났어"])
    assert cur.is_instant_curiosity is True
    assert cur.is_noise is False
    assert cur.confidence >= 0.9

    noise = await gate.assess_utterance("이게 뭐야 진짜")
    assert noise.is_noise is True
    assert noise.is_instant_curiosity is False

    urgent = await gate.assess_utterance("지금 강남역 식당 예약해줘")
    assert urgent.is_urgent_action is True

    # Continuity SPLIT check
    tr1 = Transcript(
        transcript_id="tr_1",
        chunk_id="chk_1",
        session_id="s",
        stt_engine="m",
        full_text="도쿄 숙소 알아보자",
    )
    tr2 = Transcript(
        transcript_id="tr_2",
        chunk_id="chk_2",
        session_id="s",
        stt_engine="m",
        full_text="아 맞다 서버 배포 확인해야 해",
    )
    split_dec = await gate.assess_continuity(None, [tr1, tr2])
    assert split_dec.action == ContinuityAction.SPLIT
    assert split_dec.split_index == 1

    # Continuity CONTINUE check
    prev_ep = ConversationEpisode(
        episode_id="ep_prev",
        session_id="s",
        status=EpisodeStatus.FINALIZED,
        title="도쿄 여행",
        topic_bucket="travel",
        combined_text="도쿄 여행 숙소 얘기",
    )
    cont_dec = await gate.assess_continuity(prev_ep, [tr1])
    assert cont_dec.action == ContinuityAction.CONTINUE

    # Topic room routing check
    room = MemoryRoom(
        room_id="rm_tokyo",
        slug="도쿄-여행",
        title="도쿄 여행",
        domain="travel",
        living_summary="5월 가족 도쿄 여행 계획",
        keywords=["도쿄", "여행"],
    )
    route = await gate.route_topic(
        episode_title="도쿄 호텔",
        episode_summary="시부야 숙소 비교",
        entities=["도쿄", "시부야"],
        combined_text="도쿄 시부야 숙소 알아보기",
        candidate_rooms=[room],
    )
    assert route.matched_room_id == "rm_tokyo"
    assert route.suggested_domain == "travel"
    assert len(seen_requests) == 6

    # Graceful fallback when Jev endpoint errors out (HTTP 503)
    broken_gate = JevDecisionGate(
        settings,
        http_transport=httpx.MockTransport(lambda req: httpx.Response(503, text="down")),
    )
    fb_cur = await broken_gate.assess_utterance("메구미가 한국어로 뭐지?")
    assert fb_cur.is_instant_curiosity is True
    assert "korean_curiosity_pattern" in fb_cur.reason


@pytest.mark.asyncio
async def test_fast_lane_pushes_curiosity_immediately_to_duet_and_dedups_on_episode_flush(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("siki.analysis.duet_bridge.sys.platform", "darwin")
    capture = tmp_path / "duet_fast_lane.jsonl"
    mock_bin = _write_mock_duet_bridge(tmp_path, capture)

    stt = ScriptedTranscriber(
        [
            "방금 일본 애니메이션 보는데 메구미라는 캐릭터가 나오네.",
            "어, 메구미가 한국어로 뭐지?",
            "이게 뭐야 진짜",
            "어, 메구미가 한국어로 뭐지?",
            "지금 바로 강남역 식당 예약해줘.",
        ]
    )

    def jev_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        q = body["questions"]
        if "is_instant_curiosity" in q:
            utt = body["state"]["latest_utterance"]
            if "메구미가 한국어로" in utt:
                return httpx.Response(
                    200,
                    json={
                        "model": "jev-1.14.0",
                        "answers": {
                            "is_instant_curiosity": {"type": "noul", "noul": 0.95},
                            "is_urgent_action": {"type": "noul", "noul": 0.02},
                            "is_noise": {"type": "noul", "noul": 0.02},
                        },
                    },
                )
            if "이게 뭐야" in utt:
                return httpx.Response(
                    200,
                    json={
                        "model": "jev-1.14.0",
                        "answers": {
                            "is_instant_curiosity": {"type": "noul", "noul": 0.05},
                            "is_urgent_action": {"type": "noul", "noul": 0.01},
                            "is_noise": {"type": "noul", "noul": 0.94},
                        },
                    },
                )
            if "예약해줘" in utt:
                return httpx.Response(
                    200,
                    json={
                        "model": "jev-1.14.0",
                        "answers": {
                            "is_instant_curiosity": {"type": "noul", "noul": 0.04},
                            "is_urgent_action": {"type": "noul", "noul": 0.92},
                            "is_noise": {"type": "noul", "noul": 0.02},
                        },
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "jev-1.14.0",
                    "answers": {
                        "is_instant_curiosity": {"type": "noul", "noul": 0.15},
                        "is_urgent_action": {"type": "noul", "noul": 0.02},
                        "is_noise": {"type": "noul", "noul": 0.10},
                    },
                },
            )
        # Continuity / room routing fallback response
        if "has_internal_topic_shift" in q:
            return httpx.Response(
                200,
                json={
                    "model": "jev-1.14.0",
                    "answers": {
                        "has_internal_topic_shift": {"type": "noul", "noul": 0.10},
                        "split_index": {"type": "choice", "choice": "1", "confidence": 0.4},
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "jev-1.14.0",
                "answers": {
                    "domain": {"type": "choice", "choice": "general", "confidence": 0.8},
                },
            },
        )

    settings = SikiSettings(
        data_dir=tmp_path / "fl_data",
        api_key="fl-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        episode_silence_seconds=75.0,
        decision_backend="auto",
        jev_api_key="live-jev-key",
        fast_lane_enabled=True,
        fast_lane_cooldown_seconds=30.0,
        duet_bridge_enabled=True,
        duet_bridge_channel="siki",
        duet_bridge_binary=str(mock_bin),
    )
    jev_gate = JevDecisionGate(settings, http_transport=httpx.MockTransport(jev_handler))
    app = create_app(settings, transcriber=stt, decision_gate=jev_gate, mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    wav = make_wav_bytes(duration_seconds=1.5, base_freq=180.0)
    t0 = utc_now() - timedelta(minutes=2)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Health confirms Jev + Fast Lane active
        h = (await client.get("/health")).json()
        assert h["decision_backend"] == "jev:jev-latest"
        assert h["fast_lane_enabled"] is True

        # Diagnostic endpoint works live
        ev = await client.post(
            "/v1/decision/evaluate",
            headers=headers,
            json={"text": "어, 메구미가 한국어로 뭐지?", "recent_utterances": ["애니 보다가"]},
        )
        assert ev.status_code == 200
        assert ev.json()["decision"]["is_instant_curiosity"] is True

        # Process 5 chunks during an active buffered episode
        for i in range(5):
            start = t0 + timedelta(seconds=i * 3)
            up = await client.post(
                "/v1/chunks/upload",
                headers=headers,
                data={
                    "session_id": "sess_fl",
                    "started_at": start.isoformat(),
                    "ended_at": (start + timedelta(seconds=2)).isoformat(),
                    "duration_seconds": "2.0",
                },
                files={"audio": (f"f{i}.wav", wav, "audio/wav")},
            )
            await app.state.processor.process_chunk(up.json()["chunk_id"])

        # Let background Duet push tasks finish while episode is STILL OPEN!
        if app.state.processor._bg_tasks:
            await asyncio.gather(*list(app.state.processor._bg_tasks))

        # Episode is still open (waiting for 75s silence), YET Duet already received Fast Lane curiosity ONCE!
        assert len(app.state.db.list_open_episodes()) == 1
        delivered = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
        assert len(delivered) == 1
        assert "⚡ Fast Lane" in delivered[0]["message"]
        assert "메구미가 한국어로 뭐지?" in delivered[0]["message"]
        assert "직전 대화 맥락:" in delivered[0]["message"]
        assert "일본 애니메이션" in delivered[0]["message"]

        # Urgent Tier 3 booking created PENDING immediately, NEVER pushed to Duet without approval!
        commits = app.state.db.list_handoffs(action_tier=ActionTier.COMMIT_ACTION)
        assert len(commits) == 1
        assert commits[0].approval_state == ApprovalState.PENDING
        assert commits[0].execution_allowed is False

        # Flush episode -> Memory Palace finalizes and MUST NOT duplicate the Fast Lane commit or curiosity!
        fl_resp = await client.post("/v1/episodes/flush", headers=headers, json={"force": True})
        assert fl_resp.status_code == 200
        if app.state.processor._bg_tasks:
            await asyncio.gather(*list(app.state.processor._bg_tasks))

        # Still only 1 commit handoff (deduped!) and 1 Duet Fast Lane push (no duplicate!)
        assert len(app.state.db.list_handoffs(action_tier=ActionTier.COMMIT_ACTION)) == 1
        delivered_after = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
        assert len(delivered_after) == 1

    app.state.db.close()
