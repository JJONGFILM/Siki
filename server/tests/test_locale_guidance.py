"""Tests for the Korea locale rule in the analysis prompt and the read-only research prompt."""

from __future__ import annotations

from pathlib import Path

from siki.analysis.engine import AnalysisEngine, build_handoff_envelope
from siki.analysis.proactive_runner import ProactivePrepRunner
from siki.config import SikiSettings
from siki.domain.models import ActionTier, TargetAgent


def test_analysis_prompt_includes_locale_rule_by_default(tmp_path: Path) -> None:
    prompt = AnalysisEngine(SikiSettings(data_dir=tmp_path))._build_system_prompt()
    assert "사용자는 대한민국에 살고 통화는 원(KRW)입니다." in prompt
    assert "(쿠팡, 네이버 쇼핑, 11번가 등)" in prompt
    assert "해외 쇼핑몰을 조사 대상으로 지시하지 마세요." in prompt


def test_analysis_prompt_omits_locale_rule_without_country(tmp_path: Path) -> None:
    prompt = AnalysisEngine(SikiSettings(data_dir=tmp_path, user_country=""))._build_system_prompt()
    assert "대한민국" not in prompt
    assert "KRW" not in prompt
    assert "쿠팡" not in prompt
    assert prompt.endswith("으로 분류하세요.")


def test_analysis_prompt_skips_empty_currency_and_sites(tmp_path: Path) -> None:
    settings = SikiSettings(data_dir=tmp_path, user_currency="", shopping_sites="")
    prompt = AnalysisEngine(settings)._build_system_prompt()
    assert "사용자는 대한민국에 살고 있습니다." in prompt
    assert "가격은" not in prompt
    assert "등)" not in prompt


def _prep(instruction: str, excerpt: str, topic: str | None = None):
    return build_handoff_envelope(
        transcript_id="tr_rp",
        action_tier=ActionTier.PROACTIVE_PREP,
        target_agent=TargetAgent.CLAUDE_DUET,
        instruction=instruction,
        source_excerpt=excerpt,
        structured_payload={"topic": topic} if topic else None,
    )


def _shopping_prep():
    return _prep("목걸이 거치대 후보 조사", "목걸이 거치대 찾아줘", "shopping")


def test_research_prompt_adds_shopping_guidance_only_for_shopping(tmp_path: Path) -> None:
    runner = ProactivePrepRunner(SikiSettings(data_dir=tmp_path), db=None)

    shop_prompt = runner.build_research_prompt(_shopping_prep())
    assert "기준: 사용자는 대한민국에 살고 있습니다." in shop_prompt
    assert "가격은 원(KRW) 기준으로 알려 주세요." in shop_prompt
    assert "쇼핑 기준: 쿠팡, 네이버 쇼핑, 11번가처럼" in shop_prompt

    travel_prompt = runner.build_research_prompt(
        _prep("다음 주 도쿄 항공권과 숙소 조사", "다음 주에 도쿄 가자고.", "travel")
    )
    assert "기준: 사용자는 대한민국에 살고 있습니다." in travel_prompt
    assert "쇼핑 기준" not in travel_prompt


def test_research_prompt_without_country_is_unchanged(tmp_path: Path) -> None:
    runner = ProactivePrepRunner(SikiSettings(data_dir=tmp_path, user_country=""), db=None)
    prompt = runner.build_research_prompt(_shopping_prep())
    assert prompt.endswith("원문 발화: 목걸이 거치대 찾아줘")
    assert "기준" not in prompt
