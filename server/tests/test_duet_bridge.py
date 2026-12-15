"""Tests for the direct real-time Claude Duet macOS bridge."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from siki.analysis.duet_bridge import ClaudeDuetMacBridge
from siki.analysis.engine import build_handoff_envelope
from siki.config import SikiSettings
from siki.domain.models import (
    ActionTier,
    ApprovalState,
    AudioChunk,
    ChunkStatus,
    ConversationKind,
    DeviceType,
    TargetAgent,
    Transcript,
    utc_now,
)
from siki.main import create_app


def _write_mock_bridge(tmp_path: Path, capture_file: Path) -> Path:
    script = tmp_path / "mock-duet-bridge"
    script.write_text(
        f"""#!{sys.executable}
import json, sys
args = sys.argv[1:]
if "--check" in args:
    print(json.dumps({{
        "ok": True,
        "trusted": True,
        "duet_running": True,
        "channel": "siki",
        "window_title": "siki",
        "composer_found": True,
        "composer_busy": False,
        "sent": False,
        "elapsed_ms": 12
    }}))
    sys.exit(0)
msg = sys.stdin.read()
with open({str(capture_file)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"args": args, "message": msg}}, ensure_ascii=False) + "\\n")
print(json.dumps({{
    "ok": True,
    "trusted": True,
    "duet_running": True,
    "channel": "siki",
    "window_title": "siki",
    "composer_found": True,
    "composer_busy": False,
    "sent": True,
    "elapsed_ms": 42
}}))
""",
        encoding="utf-8",
    )
    os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
    return script


@pytest.mark.asyncio
async def test_duet_bridge_tier_safety_and_dedup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("siki.analysis.duet_bridge.sys.platform", "darwin")
    capture = tmp_path / "sent.jsonl"
    mock_bin = _write_mock_bridge(tmp_path, capture)

    settings = SikiSettings(
        data_dir=tmp_path,
        duet_bridge_enabled=True,
        duet_bridge_channel="siki",
        duet_bridge_binary=str(mock_bin),
    )
    bridge = ClaudeDuetMacBridge(settings)
    assert bridge.enabled is True

    # 1) Tier 1 record must NOT be pushed
    record_h = build_handoff_envelope(
        transcript_id="tr_1",
        action_tier=ActionTier.RECORD,
        target_agent=TargetAgent.ANY,
        instruction="단순 메모",
        source_excerpt="오늘 날씨가 좋네",
    )
    res_rec = await bridge.notify(record_h)
    assert not res_rec.ok and res_rec.reason == "record_tier_not_pushed"

    # 2) Unapproved Tier 3 commit_action must NEVER be pushed
    commit_h = build_handoff_envelope(
        transcript_id="tr_2",
        action_tier=ActionTier.COMMIT_ACTION,
        target_agent=TargetAgent.PICKLE,
        instruction="강남역 식당 예약해줘",
        source_excerpt="강남역 식당 예약해줘",
    )
    res_unapproved = await bridge.notify(commit_h)
    assert not res_unapproved.ok and res_unapproved.reason == "commit_action_requires_approval"

    # 3) Low-signal fragment suppression
    noisy_h = build_handoff_envelope(
        transcript_id="tr_3",
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction="사용자가 '신발 같은 거'라고 언급함. 문맥이 불충분하므로 추가 정보 필요",
        source_excerpt="신발 같은 거",
    )
    res_noisy = await bridge.notify(noisy_h)
    assert not res_noisy.ok and res_noisy.reason == "low_signal_fragment_suppressed"

    # 4) Actionable Tier 2 proactive_prep pushes immediately and deduplicates
    prep_h = build_handoff_envelope(
        transcript_id="tr_4",
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction="도쿄 3박 4일 숙소 후보 3곳 조사해줘",
        source_excerpt="다음 달 도쿄 여행 숙소 좀 알아봐야지",
    )
    res_prep = await bridge.notify(prep_h)
    assert res_prep.ok and res_prep.sent
    res_dup = await bridge.notify(prep_h)
    assert not res_dup.ok and res_dup.reason == "already_delivered"

    # 5) Approved Tier 3 commit_action pushes with claim_approved_handoff prompt
    commit_h.approval_state = ApprovalState.APPROVED
    res_approved = await bridge.notify(commit_h)
    assert res_approved.ok and res_approved.sent

    lines = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    assert "report_prep_result" in lines[0]["message"]
    assert prep_h.handoff_id in lines[0]["message"]
    assert "claim_approved_handoff" in lines[1]["message"]
    assert commit_h.handoff_id in lines[1]["message"]


def test_duet_bridge_api_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("siki.analysis.duet_bridge.sys.platform", "darwin")
    capture = tmp_path / "api_sent.jsonl"
    mock_bin = _write_mock_bridge(tmp_path, capture)

    settings = SikiSettings(
        data_dir=tmp_path,
        api_key="test-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        duet_bridge_enabled=True,
        duet_bridge_channel="siki",
        duet_bridge_binary=str(mock_bin),
    )
    app = create_app(settings, mount_mcp=False)
    headers = {"X-API-Key": "test-key"}

    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["duet_bridge_enabled"] is True

        status_resp = client.get("/v1/duet-bridge/status", headers=headers)
        assert status_resp.status_code == 200
        assert status_resp.json()["ok"] is True

        db = app.state.db
        now = utc_now()
        db.save_chunk(
            AudioChunk(
                chunk_id="chk_api_1",
                client_chunk_id="cli_api_1",
                session_id="sess_api_1",
                device_type=DeviceType.ANDROID_PHONE,
                started_at=now,
                ended_at=now,
                duration_seconds=3.0,
                mime_type="audio/wav",
                audio_path=str(tmp_path / "dummy.wav"),
                sha256="a" * 64,
                byte_size=128,
                status=ChunkStatus.TRANSCRIBED,
                expires_at=now,
                created_at=now,
            )
        )
        db.save_transcript(
            Transcript(
                transcript_id="tr_api_1",
                chunk_id="chk_api_1",
                session_id="sess_api_1",
                stt_engine="mock",
                language="ko",
                kind=ConversationKind.MONOLOGUE,
                full_text="주말에 성수동 조용한 카페 좀 찾아봐야겠다",
                has_self_speech=True,
                segments=[],
            )
        )
        prep = build_handoff_envelope(
            transcript_id="tr_api_1",
            action_tier=ActionTier.PROACTIVE_PREP,
            target_agent=TargetAgent.CLAUDE_DUET,
            instruction="성수동 조용한 카페 후보 3곳 조사",
            source_excerpt="주말에 성수동 조용한 카페 좀 찾아봐야겠다",
        )
        commit = build_handoff_envelope(
            transcript_id="tr_api_1",
            action_tier=ActionTier.COMMIT_ACTION,
            target_agent=TargetAgent.PICKLE,
            instruction="내일 저녁 7시 예약",
            source_excerpt="내일 저녁 7시 예약해줘",
        )
        db.save_handoff(prep)
        db.save_handoff(commit)

        # Unapproved Tier 3 must return 400
        r_block = client.post(f"/v1/handoffs/{commit.handoff_id}/push-duet", headers=headers)
        assert r_block.status_code == 400

        # Tier 2 pushes cleanly
        r_ok = client.post(f"/v1/handoffs/{prep.handoff_id}/push-duet", headers=headers)
        assert r_ok.status_code == 200
        assert r_ok.json()["delivery"]["sent"] is True

        # Approving Tier 3 unlocks manual & automatic push cleanly
        r_app = client.post(f"/v1/handoffs/{commit.handoff_id}/approve", headers=headers)
        assert r_app.status_code == 200
        r_commit_push = client.post(f"/v1/handoffs/{commit.handoff_id}/push-duet", headers=headers)
        assert r_commit_push.status_code == 200
        assert r_commit_push.json()["delivery"]["sent"] is True


def test_vague_fragment_downgraded_from_proactive_prep_to_record(tmp_path: Path) -> None:
    from siki.analysis.engine import AnalysisEngine
    from siki.domain.models import AnalysisMode

    engine = AnalysisEngine(SikiSettings(data_dir=tmp_path))

    # 1) Single-word fragment ("frutti") must downgrade to record
    tr_short = Transcript(
        transcript_id="tr_vague_1",
        chunk_id="chk_1",
        session_id="sess_1",
        stt_engine="gemini",
        language="ko",
        kind=ConversationKind.MONOLOGUE,
        full_text="frutti",
        has_self_speech=True,
        segments=[],
    )
    out_short = engine._parse_structured_output(
        tr_short,
        AnalysisMode.CLI_PLUGIN,
        {
            "summary": "frutti 언급",
            "handoffs": [
                {
                    "target_agent": "claude_duet",
                    "action_tier": "proactive_prep",
                    "instruction": "frutti의 의미와 관련 장소를 조사만 할 것",
                    "source_excerpt": "frutti",
                }
            ],
        },
    )
    assert out_short.handoffs[0].action_tier == ActionTier.RECORD

    # 2) Vague monologue where LLM admits missing context must downgrade to record
    tr_vague = Transcript(
        transcript_id="tr_vague_2",
        chunk_id="chk_2",
        session_id="sess_1",
        stt_engine="gemini",
        language="ko",
        kind=ConversationKind.MONOLOGUE,
        full_text="좀 있으면 그냥 살 것 같아. 한 손으로 그냥.",
        has_self_speech=True,
        segments=[],
    )
    out_vague = engine._parse_structured_output(
        tr_vague,
        AnalysisMode.CLI_PLUGIN,
        {
            "summary": "구매 언급",
            "handoffs": [
                {
                    "target_agent": "claude_duet",
                    "action_tier": "proactive_prep",
                    "instruction": (
                        "구체적인 상품명이 없으므로 사용자가 무엇을 살 생각인지 확인할 후보 질문 정리"
                    ),
                    "source_excerpt": tr_vague.full_text,
                }
            ],
        },
    )
    assert out_vague.handoffs[0].action_tier == ActionTier.RECORD

    # 3) Specific research request stays proactive_prep
    tr_real = Transcript(
        transcript_id="tr_real_1",
        chunk_id="chk_3",
        session_id="sess_1",
        stt_engine="gemini",
        language="ko",
        kind=ConversationKind.MONOLOGUE,
        full_text="내일 강남역 가는데 점심 맛집 좀 찾아줘",
        has_self_speech=True,
        segments=[],
    )
    out_real = engine._parse_structured_output(
        tr_real,
        AnalysisMode.CLI_PLUGIN,
        {
            "summary": "강남역 맛집 조사 요청",
            "handoffs": [
                {
                    "target_agent": "claude_duet",
                    "action_tier": "proactive_prep",
                    "instruction": "강남역 점심 맛집 후보 5곳 조사·정리",
                    "source_excerpt": tr_real.full_text,
                }
            ],
        },
    )
    assert out_real.handoffs[0].action_tier == ActionTier.PROACTIVE_PREP

    # 4) Casual travel proposal with clear destination ("다음 주에 도쿄 가자고.") triggers proactive_prep
    tr_tokyo = Transcript(
        transcript_id="tr_tokyo_1",
        chunk_id="chk_4",
        session_id="sess_1",
        stt_engine="gemini",
        language="ko",
        kind=ConversationKind.MONOLOGUE,
        full_text="다음 주에 도쿄 가자고.",
        has_self_speech=True,
        segments=[],
    )
    out_tokyo = engine._analyze_passthrough(tr_tokyo, AnalysisMode.PASSTHROUGH)
    assert any(h.action_tier == ActionTier.PROACTIVE_PREP for h in out_tokyo.handoffs)
    assert out_tokyo.handoffs[0].structured_payload.get("topic") == "travel"


@pytest.mark.asyncio
async def test_duet_bridge_topic_channel_routing_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("siki.analysis.duet_bridge.sys.platform", "darwin")
    capture = tmp_path / "routed.jsonl"

    # Mock bridge that accepts #여행 and #siki, but reports channel_window_not_found for #쇼핑
    script = tmp_path / "mock-routed-bridge"
    script.write_text(
        f"""#!{sys.executable}
import json, sys
args = sys.argv[1:]
channel = args[args.index("--channel") + 1] if "--channel" in args else "siki"
msg = sys.stdin.read()
with open({str(capture)!r}, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"channel": channel, "message": msg}}, ensure_ascii=False) + "\\n")
if channel == "쇼핑":
    print(json.dumps({{
        "ok": False, "reason": "channel_window_not_found",
        "trusted": True, "duet_running": True, "channel": channel, "sent": False, "elapsed_ms": 15
    }}))
    sys.exit(4)
print(json.dumps({{
    "ok": True, "trusted": True, "duet_running": True, "channel": channel,
    "window_title": channel, "sent": True, "elapsed_ms": 30
}}))
""",
        encoding="utf-8",
    )
    os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)

    settings = SikiSettings(
        data_dir=tmp_path,
        duet_bridge_enabled=True,
        duet_bridge_channel="siki",
        duet_bridge_channel_routes="travel=여행,work=업무,shopping=쇼핑,life=일상",
        duet_bridge_binary=str(script),
    )
    bridge = ClaudeDuetMacBridge(settings)

    # 1) Travel routes directly to #여행 with independent-topic guard
    h_travel = build_handoff_envelope(
        transcript_id="tr_r1",
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction="다음 주 도쿄 항공권과 숙소 조사",
        source_excerpt="다음 주에 도쿄 가자고.",
        structured_payload={"topic": "travel"},
    )
    r_travel = await bridge.notify(h_travel)
    assert r_travel.ok and r_travel.sent and r_travel.channel == "여행" and r_travel.topic == "travel"

    # 2) Shopping tries #쇼핑 first, then cleanly falls back to #siki when #쇼핑 is missing
    h_shop = build_handoff_envelope(
        transcript_id="tr_r2",
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction="서비니 잠옷 어디서 사면 좋을지 비교",
        source_excerpt="서비니 잠옷 사려고 하는데 어디서 사면 좋을까?",
    )
    r_shop = await bridge.notify(h_shop)
    assert r_shop.ok and r_shop.sent and r_shop.channel == "siki" and r_shop.topic == "shopping"

    events = [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines()]
    assert [e["channel"] for e in events] == ["여행", "쇼핑", "siki"]
    assert "이전 대화와 무관한 새 주제라면" in events[0]["message"]
    assert "#여행" in events[0]["message"]
    assert "#siki" in events[2]["message"]


def _locale_bridge(tmp_path: Path, **overrides: str) -> ClaudeDuetMacBridge:
    return ClaudeDuetMacBridge(SikiSettings(data_dir=tmp_path, duet_bridge_channel="siki", **overrides))


def test_duet_message_carries_korea_locale_for_shopping_only_where_relevant(tmp_path: Path) -> None:
    bridge = _locale_bridge(tmp_path)

    shop = build_handoff_envelope(
        transcript_id="tr_loc1",
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction="목걸이 거치대 후보 조사",
        source_excerpt="목걸이 거치대 찾아줘",
        structured_payload={"topic": "shopping"},
    )
    shop_msg = bridge.format_message(shop)
    general_line = next(line for line in shop_msg.splitlines() if line.startswith("• 기준: "))
    assert "대한민국" in general_line and "원(KRW)" in general_line
    shop_line = next(line for line in shop_msg.splitlines() if line.startswith("• 쇼핑 기준: "))
    assert "쿠팡, 네이버 쇼핑, 11번가" in shop_line
    assert "관부가세" in shop_line
    # Locale lines sit between the excerpt line and the guidance paragraph
    lines = shop_msg.splitlines()
    excerpt_idx = next(i for i, line in enumerate(lines) if line.startswith("• 발화 원문:"))
    assert lines[excerpt_idx + 1].startswith("• 기준: ")
    assert lines[excerpt_idx + 2].startswith("• 쇼핑 기준: ")
    assert lines[excerpt_idx + 3] == ""

    travel = build_handoff_envelope(
        transcript_id="tr_loc2",
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction="다음 주 도쿄 항공권과 숙소 조사",
        source_excerpt="다음 주에 도쿄 가자고.",
        structured_payload={"topic": "travel"},
    )
    travel_msg = bridge.format_message(travel)
    assert "• 기준: 사용자는 대한민국에 살아." in travel_msg
    assert "쇼핑 기준" not in travel_msg

    approved = build_handoff_envelope(
        transcript_id="tr_loc3",
        action_tier=ActionTier.COMMIT_ACTION,
        target_agent=TargetAgent.PICKLE,
        instruction="강남역 식당 예약",
        source_excerpt="강남역 식당 예약해줘",
    )
    approved.approval_state = ApprovalState.APPROVED
    approved_msg = bridge.format_message(approved)
    assert "사용자 승인 완료" in approved_msg
    assert "• 기준: 사용자는 대한민국에 살아." in approved_msg


def test_duet_message_without_country_has_no_locale_lines(tmp_path: Path) -> None:
    bridge = _locale_bridge(tmp_path, user_country="")
    shop = build_handoff_envelope(
        transcript_id="tr_loc4",
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction="목걸이 거치대 후보 조사",
        source_excerpt="목걸이 거치대 찾아줘",
        structured_payload={"topic": "shopping"},
    )
    msg = bridge.format_message(shop)
    assert "• 기준" not in msg
    assert "쇼핑 기준" not in msg
    assert "대한민국" not in msg
    assert '• 발화 원문: "목걸이 거치대 찾아줘"\n\n' in msg


def test_fast_lane_shopping_question_carries_korea_locale(tmp_path: Path) -> None:
    handoff = build_handoff_envelope(
        transcript_id="tr_loc5",
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction="즉석 궁금증에 대해 핵심 답변을 간결하게 바로 알려 주세요: 저 무선 이어폰 어디서 사?",
        source_excerpt="저 무선 이어폰 어디서 사?",
        structured_payload={"fast_lane": True, "topic": "shopping", "recent_context": []},
    )

    lines = _locale_bridge(tmp_path).format_message(handoff).splitlines()
    assert lines[0].startswith("[Siki 즉답 요청")
    request_idx = next(i for i, line in enumerate(lines) if line.startswith("• 요청:"))
    assert lines[request_idx + 1].startswith("• 기준: 사용자는 대한민국에 살아.")
    assert lines[request_idx + 2].startswith("• 쇼핑 기준: 쿠팡, 네이버 쇼핑, 11번가처럼")
    assert lines[request_idx + 3] == ""

    plain = _locale_bridge(tmp_path, user_country="").format_message(handoff)
    assert "• 기준" not in plain
    assert f"• 요청: {handoff.instruction}\n\n" in plain
