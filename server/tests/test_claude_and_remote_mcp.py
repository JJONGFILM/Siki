"""Tests for Korean restaurant/search intent, Claude CLI proactive prep, and Remote MCP token auth."""

from __future__ import annotations

import json

import httpx
import pytest

from siki.analysis.engine import AnalysisEngine, build_handoff_envelope
from siki.analysis.proactive_runner import ProactivePrepRunner
from siki.config import SikiSettings
from siki.domain.models import (
    ActionTier,
    AudioChunk,
    DeliveryStatus,
    TargetAgent,
    Transcript,
    utc_now,
)
from siki.main import create_app


@pytest.mark.asyncio
async def test_korean_restaurant_search_extracts_schedule_and_proactive_prep(tmp_path) -> None:
    cfg = SikiSettings(data_dir=tmp_path, stt_backend="mock", analysis_mode="passthrough")
    engine = AnalysisEngine(cfg)
    tr = Transcript(
        transcript_id="tr_lunch",
        chunk_id="chk_lunch",
        session_id="sess_lunch",
        stt_engine="mock",
        full_text="월요일 점심에 점심 식사 강남역에서 할 건데 식당 좀 찾아줘, 맛집 좀.",
        has_self_speech=True,
    )
    out = await engine.analyze(tr)
    assert len(out.context.schedule_items) == 1
    assert any(h.action_tier == ActionTier.PROACTIVE_PREP for h in out.handoffs)
    prep = next(h for h in out.handoffs if h.action_tier == ActionTier.PROACTIVE_PREP)
    assert prep.target_agent == TargetAgent.CLAUDE_DUET
    assert prep.execution_allowed is False


@pytest.mark.asyncio
async def test_proactive_prep_runner_executes_tier2_and_blocks_tier3(tmp_path, monkeypatch) -> None:
    cfg = SikiSettings(
        data_dir=tmp_path,
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="cli_plugin",
    )
    app = create_app(cfg, mount_mcp=False)
    db = app.state.db
    runner = ProactivePrepRunner(cfg, db)

    now = utc_now()
    db.save_chunk(
        AudioChunk(
            chunk_id="chk_p1",
            session_id="sess_p1",
            started_at=now,
            ended_at=now,
            duration_seconds=2.0,
            sha256="deadbeef",
            byte_size=100,
            expires_at=now,
            created_at=now,
        )
    )
    tr = Transcript(
        transcript_id="tr_p1",
        chunk_id="chk_p1",
        session_id="sess_p1",
        stt_engine="mock",
        full_text="강남역 맛집 좀 찾아줘",
        has_self_speech=True,
    )
    db.save_transcript(tr)

    tier2 = build_handoff_envelope(
        transcript_id=tr.transcript_id,
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction="강남역 점심 맛집 추천 조사",
        source_excerpt=tr.full_text,
    )
    tier3 = build_handoff_envelope(
        transcript_id=tr.transcript_id,
        action_tier=ActionTier.COMMIT_ACTION,
        target_agent=TargetAgent.PICKLE,
        instruction="강남역 식당 예약해줘",
        source_excerpt="강남역 식당 예약해줘",
    )
    db.save_handoff(tier2)
    db.save_handoff(tier3)

    # Safety invariant: runner MUST refuse Tier 3 commit_action
    with pytest.raises(ValueError, match="Tier 2"):
        await runner.run_for_handoff(tier3.handoff_id)

    class _FakeProc:
        returncode = 0

        async def communicate(self):
            payload = json.dumps(
                {
                    "is_error": False,
                    "result": "• 정돈 강남점 — 두툼한 안심 돈카츠\n• 미즈컨테이너 — 점심 샐러드 파스타",
                },
                ensure_ascii=False,
            ).encode("utf-8")
            return payload, b""

    async def _fake_exec(*argv, **kwargs):
        assert "--allowedTools" in argv
        assert "WebSearch,WebFetch" in argv
        return _FakeProc()

    monkeypatch.setattr("asyncio.create_subprocess_exec", _fake_exec)

    updated = await runner.run_for_handoff(tier2.handoff_id)
    assert updated is not None
    assert updated.delivery_status == DeliveryStatus.COMPLETED
    assert "정돈 강남점" in (updated.result_summary or "")
    db.close()


@pytest.mark.asyncio
async def test_remote_mcp_token_guard_for_claude_duet(tmp_path) -> None:
    cfg = SikiSettings(
        data_dir=tmp_path,
        stt_backend="mock",
        speaker_backend="spectral",
        mcp_token="siki-duet-secret-12345",
    )
    app = create_app(cfg, mount_mcp=True)
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "claude-duet-test", "version": "1.0"},
        },
    }
    mcp_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            bad = await client.post("/mcp/wrong-token", headers=mcp_headers, json=init_body)
            assert bad.status_code == 401

            # Public tunnel must hide Web UI and local REST routes
            hidden_ui = await client.get("/", headers={"CF-Connecting-IP": "198.51.100.7"})
            assert hidden_ui.status_code == 404
            hidden_health = await client.get("/health", headers={"CF-Connecting-IP": "198.51.100.7"})
            assert hidden_health.status_code == 404

            unauth_remote = await client.post(
                "/mcp",
                headers={**mcp_headers, "X-Forwarded-For": "203.0.113.10"},
                json=init_body,
            )
            assert unauth_remote.status_code == 401

            ok_path = await client.post(
                "/mcp/siki-duet-secret-12345",
                headers={**mcp_headers, "X-Forwarded-For": "203.0.113.10"},
                json=init_body,
            )
            assert ok_path.status_code == 200
            assert "siki" in ok_path.text.lower()

            ok_bearer = await client.post(
                "/mcp",
                headers={
                    **mcp_headers,
                    "X-Forwarded-For": "203.0.113.10",
                    "Authorization": "Bearer siki-duet-secret-12345",
                },
                json=init_body,
            )
            assert ok_bearer.status_code == 200


@pytest.mark.asyncio
async def test_korean_research_needed_cue_and_realtime_webhook_safety(tmp_path, monkeypatch) -> None:
    from siki.analysis.webhook_notifier import HandoffWebhookNotifier

    cfg = SikiSettings(
        data_dir=tmp_path,
        stt_backend="mock",
        analysis_mode="passthrough",
        handoff_webhook_url="https://api.anthropic.com/v1/claude_code/routines/trig_test123/fire",
        handoff_webhook_token="sk-ant-test-token",
    )
    engine = AnalysisEngine(cfg)
    tr = Transcript(
        transcript_id="tr_need",
        chunk_id="chk_need",
        session_id="sess_need",
        stt_engine="mock",
        full_text="강남역 맛집 조사가 필요하겠다.",
        has_self_speech=True,
    )
    out = await engine.analyze(tr)
    prep = next(h for h in out.handoffs if h.action_tier == ActionTier.PROACTIVE_PREP)
    assert prep.execution_allowed is False

    # Unapproved Tier 3 commit_action MUST NEVER fire webhook
    unapproved_tier3 = build_handoff_envelope(
        transcript_id="tr_need",
        action_tier=ActionTier.COMMIT_ACTION,
        target_agent=TargetAgent.PICKLE,
        instruction="식당 예약해줘",
        source_excerpt="식당 예약해줘",
    )

    captured: list[tuple[str, dict, dict]] = []

    class _FakeResp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, headers=None, json=None):
            captured.append((url, headers or {}, json or {}))
            return _FakeResp()

    monkeypatch.setattr("httpx.AsyncClient", _FakeAsyncClient)

    notifier = HandoffWebhookNotifier(cfg)
    assert await notifier.notify(unapproved_tier3) is False
    assert captured == []

    assert await notifier.notify(prep) is True
    assert len(captured) == 1
    url, headers, body = captured[0]
    assert url.endswith("/routines/trig_test123/fire")
    assert headers["Authorization"] == "Bearer sk-ant-test-token"
    assert headers["anthropic-beta"] == "experimental-cc-routine-2026-04-01"
    assert prep.handoff_id in body["text"]
