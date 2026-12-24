"""End-to-end tests for Episode Assembler, topic continuity, Memory Palace, Duet Context Pack & MCP."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from siki.analysis.duet_bridge import ClaudeDuetMacBridge
from siki.config import SikiSettings
from siki.domain.models import (
    ActionTier,
    ContinuityAction,
    EpisodeStatus,
    MemoryFactKind,
    MemoryFactStatus,
    utc_now,
)
from siki.main import create_app
from siki.stt.base import RawSegment, STTResult, Transcriber
from tests.conftest import make_wav_bytes


class ScriptedTranscriber(Transcriber):
    """Returns scripted Korean utterances in sequence for deterministic conversation tests."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = list(lines)
        self._idx = 0

    @property
    def name(self) -> str:
        return "scripted:ko"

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
                RawSegment(
                    start_ms=0,
                    end_ms=2000,
                    text=text,
                    speaker_id="speaker_0",
                    confidence=0.95,
                )
            ],
        )


@pytest.mark.asyncio
async def test_fragmented_chunks_assemble_into_one_episode_and_continue_merges_and_supersedes(
    tmp_path: Path,
) -> None:
    stt = ScriptedTranscriber(
        [
            "5월에 가족끼리 도쿄 여행 가자고 얘기 나왔어.",
            "유모차 끌기 편한 숙소여야 해서 1박 25만원 이하로 선호해.",
            "도쿄 시부야 근처 숙소 좀 알아봐야겠다.",
            "아까 말한 도쿄 여행 너무 비싸서 대신 제주도로 바꾸자. 제주도 유모차 편한 호텔 찾아줘.",
        ]
    )
    settings = SikiSettings(
        data_dir=tmp_path / "palace_data",
        api_key="palace-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        episode_silence_seconds=75.0,
        episode_continuity_window_minutes=60,
    )
    app = create_app(settings, transcriber=stt, mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    wav = make_wav_bytes(duration_seconds=1.5, base_freq=180.0)
    t0 = utc_now() - timedelta(minutes=10)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Three fragmented VAD chunks arrive 5 seconds apart -> must stay buffered in ONE open episode!
        for i in range(3):
            start = t0 + timedelta(seconds=i * 5)
            end = start + timedelta(seconds=2)
            up = await client.post(
                "/v1/chunks/upload",
                headers=headers,
                data={
                    "session_id": "sess_palace_1",
                    "started_at": start.isoformat(),
                    "ended_at": end.isoformat(),
                    "duration_seconds": "2.0",
                },
                files={"audio": (f"c{i}.wav", wav, "audio/wav")},
            )
            assert up.status_code == 202
            await app.state.processor.process_chunk(up.json()["chunk_id"])

        open_eps = app.state.db.list_open_episodes()
        assert len(open_eps) == 1
        assert len(open_eps[0].transcript_ids) == 3
        # No premature fragmented handoffs before conversation ends!
        assert app.state.db.list_handoffs() == []

        # 2. Silence window elapses -> flush finalizes all 3 chunks into ONE Episode & ONE MemoryRoom
        flush_resp = await client.post("/v1/episodes/flush", headers=headers, json={"force": True})
        assert flush_resp.status_code == 200
        flush_body = flush_resp.json()
        assert flush_body["finalized_count"] == 1
        first_ep_id = flush_body["items"][0]["episode"]["episode_id"]
        room_id = flush_body["items"][0]["room"]["room_id"]
        assert flush_body["items"][0]["continuity_action"] == ContinuityAction.NEW.value
        assert len(flush_body["items"][0]["episode"]["transcript_ids"]) == 3

        rooms = app.state.db.list_memory_rooms()
        assert len(rooms) == 1
        assert rooms[0].room_id == room_id
        assert rooms[0].domain == "travel"

        # Handoff carries Memory Palace Context Pack for Duet
        handoffs = app.state.db.list_handoffs(action_tier=ActionTier.PROACTIVE_PREP)
        assert len(handoffs) >= 1
        first_ho = handoffs[0]
        assert first_ho.structured_payload["memory_context"]["room_id"] == room_id

        # 3. Duet reports back prep result via MCP -> automatically archived into MemoryRoom!
        mcp = app.state.mcp_server
        prep_rep = await mcp.call_tool(
            "report_prep_result",
            {
                "handoff_id": first_ho.handoff_id,
                "result_summary": "시부야 유모차 접근성 좋은 호텔 3곳 비교 완료 (셀룰리안 타워 등)",
            },
        )
        assert prep_rep.structured_content["result_summary"].startswith("시부야")
        prep_facts = app.state.db.list_memory_facts(room_id=room_id, kind=MemoryFactKind.PREP_RESULT)
        assert len(prep_facts) == 1

        # 4. 3 minutes later, user continues same topic & changes destination Tokyo -> Jeju!
        t_cont = t0 + timedelta(minutes=3)
        up4 = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={
                "session_id": "sess_palace_1",
                "started_at": t_cont.isoformat(),
                "ended_at": (t_cont + timedelta(seconds=3)).isoformat(),
                "duration_seconds": "3.0",
            },
            files={"audio": ("c4.wav", wav, "audio/wav")},
        )
        await app.state.processor.process_chunk(up4.json()["chunk_id"])

        flush2 = await client.post("/v1/episodes/flush", headers=headers, json={"force": True})
        assert flush2.status_code == 200
        body2 = flush2.json()
        assert body2["finalized_count"] == 1
        assert body2["items"][0]["continuity_action"] == ContinuityAction.CONTINUE.value
        # Merged into the exact same Episode ID and same Memory Room!
        assert body2["items"][0]["episode"]["episode_id"] == first_ep_id
        assert len(body2["items"][0]["episode"]["transcript_ids"]) == 4
        assert body2["items"][0]["room"]["room_id"] == room_id

        # Old "여행지" (Tokyo) decision is SUPERSEDED by new Jeju decision!
        all_facts = app.state.db.list_memory_facts(room_id=room_id, include_superseded=True)
        dest_facts = [f for f in all_facts if f.fact_key == "여행지"]
        active_dest = [f for f in dest_facts if f.status == MemoryFactStatus.ACTIVE]
        superseded_dest = [f for f in dest_facts if f.status == MemoryFactStatus.SUPERSEDED]
        assert len(active_dest) == 1 and "제주도" in active_dest[0].content
        assert len(superseded_dest) >= 1 and "도쿄" in superseded_dest[0].content

        # 5. Verify ClaudeDuetMacBridge formats rich Memory Palace Context Pack + prior prep history
        latest_handoffs = app.state.db.list_handoffs(action_tier=ActionTier.PROACTIVE_PREP)
        jeju_ho = next(h for h in latest_handoffs if "제주도" in h.source_excerpt)
        bridge = ClaudeDuetMacBridge(settings)
        msg = bridge.format_message(jeju_ho)
        assert "기억 궁전 주제:" in msg
        assert "직전 대화 이어짐" in msg
        assert "기존 기억 맥락:" in msg
        assert "이전 조사 이력:" in msg
        assert "시부야" in msg

        # 6. Verify MCP Memory Palace tools
        rooms_mcp = (await mcp.call_tool("list_memory_rooms", {})).structured_content["result"]
        assert len(rooms_mcp) == 1
        room_detail = (
            await mcp.call_tool("get_memory_room", {"room_id": room_id, "include_superseded": True})
        ).structured_content
        assert room_detail["room"]["room_id"] == room_id
        assert len(room_detail["episodes"]) == 1

        search_res = (
            await mcp.call_tool("search_memory_palace", {"query": "제주도"})
        ).structured_content
        assert len(search_res["facts"]) >= 1
        assert len(search_res["episodes"]) == 1

        ep_mcp = (await mcp.call_tool("list_episodes", {})).structured_content["result"]
        assert len(ep_mcp) == 1
        assert ep_mcp[0]["episode_id"] == first_ep_id

    app.state.db.close()


@pytest.mark.asyncio
async def test_mid_episode_topic_shift_splits_into_separate_episodes_and_rooms(
    tmp_path: Path,
) -> None:
    stt = ScriptedTranscriber(
        [
            "다음 달 도쿄 항공권이랑 호텔 가격 비교해봐야겠다.",
            "아 맞다 회사 서버 배포 일정이랑 깃허브 코드 검수도 내일 챙겨야 해.",
        ]
    )
    settings = SikiSettings(
        data_dir=tmp_path / "split_data",
        api_key="split-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        episode_silence_seconds=75.0,
    )
    app = create_app(settings, transcriber=stt, mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    wav = make_wav_bytes(duration_seconds=1.5, base_freq=180.0)
    t0 = utc_now() - timedelta(minutes=5)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for i in range(2):
            start = t0 + timedelta(seconds=i * 4)
            up = await client.post(
                "/v1/chunks/upload",
                headers=headers,
                data={
                    "session_id": "sess_split",
                    "started_at": start.isoformat(),
                    "ended_at": (start + timedelta(seconds=2)).isoformat(),
                    "duration_seconds": "2.0",
                },
                files={"audio": (f"s{i}.wav", wav, "audio/wav")},
            )
            await app.state.processor.process_chunk(up.json()["chunk_id"])

        # Both utterances arrived back-to-back in 1 open episode, then split on finalize!
        assert len(app.state.db.list_open_episodes()) == 1
        flush_resp = await client.post("/v1/episodes/flush", headers=headers, json={"force": True})
        assert flush_resp.status_code == 200
        body = flush_resp.json()
        assert body["finalized_count"] == 2

        domains = {item["room"]["domain"] for item in body["items"]}
        assert domains == {"travel", "work"}

        # Test manual REST room update, merge, fact deletion & forget privacy invariant
        rooms = app.state.db.list_memory_rooms()
        assert len(rooms) == 2
        travel_room = next(r for r in rooms if r.domain == "travel")
        work_room = next(r for r in rooms if r.domain == "work")

        patch_resp = await client.patch(
            f"/v1/memory/palace/rooms/{travel_room.room_id}",
            headers=headers,
            json={"title": "2026 도쿄 출장 겸 여행"},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["title"] == "2026 도쿄 출장 겸 여행"

        # Manual merge of rooms
        merge_resp = await client.post(
            f"/v1/memory/palace/rooms/{work_room.room_id}/merge/{travel_room.room_id}",
            headers=headers,
        )
        assert merge_resp.status_code == 200
        assert merge_resp.json()["episode_count"] == 2
        assert len(app.state.db.list_memory_rooms()) == 1

        # Forget window cleans up episodes and facts too!
        forget_resp = await client.post("/v1/forget", headers=headers, json={"minutes": 10})
        assert forget_resp.status_code == 200
        assert app.state.db.list_episodes(status=EpisodeStatus.FINALIZED) == []
        assert app.state.db.list_memory_facts(room_id=travel_room.room_id) == []

    app.state.db.close()


@pytest.mark.asyncio
async def test_silence_gap_auto_flushes_and_manual_episode_merge_and_curiosity_gate(
    tmp_path: Path,
) -> None:
    from siki.decision.default_gate import DefaultDecisionGate

    stt = ScriptedTranscriber(
        [
            "성수동 브런치 카페 추천 좀 알아봐야겠다.",
            "회사 API 보안 검수 체크리스트 정리해야 해.",
        ]
    )
    settings = SikiSettings(
        data_dir=tmp_path / "gap_data",
        api_key="gap-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        episode_silence_seconds=60.0,
    )
    app = create_app(settings, transcriber=stt, mount_mcp=False)
    headers = {"X-API-Key": settings.api_key}
    wav = make_wav_bytes(duration_seconds=1.5, base_freq=180.0)
    t0 = utc_now() - timedelta(minutes=10)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Chunk 1 enters open episode
        up1 = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={
                "session_id": "sess_gap",
                "started_at": t0.isoformat(),
                "ended_at": (t0 + timedelta(seconds=2)).isoformat(),
                "duration_seconds": "2.0",
            },
            files={"audio": ("g1.wav", wav, "audio/wav")},
        )
        await app.state.processor.process_chunk(up1.json()["chunk_id"])
        assert len(app.state.db.list_open_episodes()) == 1

        # Chunk 2 arrives 2 minutes later (> 60s silence_seconds) -> automatically finalizes chunk 1!
        t2 = t0 + timedelta(minutes=2)
        up2 = await client.post(
            "/v1/chunks/upload",
            headers=headers,
            data={
                "session_id": "sess_gap",
                "started_at": t2.isoformat(),
                "ended_at": (t2 + timedelta(seconds=2)).isoformat(),
                "duration_seconds": "2.0",
            },
            files={"audio": ("g2.wav", wav, "audio/wav")},
        )
        await app.state.processor.process_chunk(up2.json()["chunk_id"])
        assert len(app.state.db.list_episodes(status=EpisodeStatus.FINALIZED)) == 1
        assert len(app.state.db.list_open_episodes()) == 1

        # Flush second episode, then manually merge ep2 into ep1 & delete a fact
        await client.post("/v1/episodes/flush", headers=headers, json={"force": True})
        eps = app.state.db.list_episodes(status=EpisodeStatus.FINALIZED)
        assert len(eps) == 2

        merge_ep = await client.post(
            f"/v1/episodes/{eps[0].episode_id}/merge/{eps[1].episode_id}",
            headers=headers,
        )
        assert merge_ep.status_code == 200
        assert len(merge_ep.json()["episode"]["transcript_ids"]) == 2
        assert len(app.state.db.list_episodes(status=EpisodeStatus.FINALIZED)) == 1

        facts = app.state.db.list_memory_facts(limit=10)
        assert len(facts) >= 1
        del_resp = await client.delete(
            f"/v1/memory/palace/facts/{facts[0].fact_id}",
            headers=headers,
        )
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True

    # Verify Jev-ready DecisionGate utterance contract on Korean curiosity vs rhetorical noise
    gate = DefaultDecisionGate(settings)
    curiosity = await gate.assess_utterance("메구미가 한국어로 뭐지?")
    assert curiosity.is_instant_curiosity is True
    assert curiosity.is_noise is False

    noise = await gate.assess_utterance("이게 뭐야 진짜")
    assert noise.is_noise is True
    assert noise.is_instant_curiosity is False

    app.state.db.close()


@pytest.mark.asyncio
async def test_late_backlog_chunk_does_not_join_the_live_episode(tmp_path: Path) -> None:
    settings = SikiSettings(
        data_dir=tmp_path / "palace_late",
        api_key="palace-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        episode_silence_seconds=75.0,
    )
    stt = ScriptedTranscriber(["오늘 저녁에 김치찌개 끓여 먹자.", "사흘 전에 세탁기 필터 청소했어."])
    app = create_app(settings, transcriber=stt, mount_mcp=False)
    wav = make_wav_bytes(duration_seconds=1.5, base_freq=180.0)
    now = utc_now()

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for start in (now - timedelta(seconds=5), now - timedelta(days=3)):
            up = await client.post(
                "/v1/chunks/upload",
                headers={"X-API-Key": settings.api_key},
                data={
                    "session_id": "sess_late",
                    "started_at": start.isoformat(),
                    "ended_at": (start + timedelta(seconds=2)).isoformat(),
                    "duration_seconds": "2.0",
                },
                files={"audio": ("c.wav", wav, "audio/wav")},
            )
            await app.state.processor.process_chunk(up.json()["chunk_id"])
        await client.post("/v1/episodes/flush", headers={"X-API-Key": settings.api_key}, json={"force": True})

    episodes = app.state.db.list_episodes(limit=10)
    assert sorted(len(ep.transcript_ids) for ep in episodes) == [1, 1]
    app.state.db.close()
