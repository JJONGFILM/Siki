"""Read-only proactive research runner for Tier 2 (proactive_prep) handoffs via official CLI."""

from __future__ import annotations

import asyncio
import json
import logging

from siki.analysis.engine import resolve_handoff_topic
from siki.analysis.locale_guidance import research_prompt_guidance
from siki.config import SikiSettings
from siki.domain.models import ActionTier, AgentHandoffEnvelope, DeliveryStatus
from siki.memory.palace import MemoryPalaceEngine
from siki.storage.database import SikiDatabase

logger = logging.getLogger(__name__)


class ProactivePrepRunner:
    """Executes read-only web research for Tier 2 proactive_prep handoffs using Claude CLI.

    Strict safety invariant (AGENTS.md Section 5):
    - Only ever runs on `action_tier == ActionTier.PROACTIVE_PREP` with `execution_allowed == False`.
    - Only permits read-only tools (`WebSearch,WebFetch`). Never commits real-world actions.
    """

    def __init__(
        self,
        settings: SikiSettings,
        db: SikiDatabase,
        memory_palace: MemoryPalaceEngine | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.memory_palace = memory_palace

    async def run_for_handoff(self, handoff_id: str) -> AgentHandoffEnvelope | None:
        handoff = self.db.get_handoff(handoff_id)
        if handoff is None:
            return None
        if handoff.action_tier != ActionTier.PROACTIVE_PREP or handoff.execution_allowed:
            raise ValueError("ProactivePrepRunner only executes read-only Tier 2 proactive_prep items")

        prompt = self.build_research_prompt(handoff)

        argv = [
            self.settings.cli_command,
            "-p",
            "--model",
            self.settings.cli_model,
            "--no-session-persistence",
            "--output-format",
            "json",
            "--allowedTools",
            "WebSearch,WebFetch",
            "--",
            prompt,
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=90.0)
            stdout_text = stdout_b.decode("utf-8", errors="replace").strip()
            stderr_text = stderr_b.decode("utf-8", errors="replace").strip()
            briefing, is_auth_error = self._parse_cli_result(stdout_text, stderr_text, proc.returncode)
            if is_auth_error:
                return self.db.report_handoff_result(
                    handoff_id,
                    status=DeliveryStatus.READY,
                    result_summary=briefing,
                )
            updated = self.db.report_handoff_result(
                handoff_id,
                status=DeliveryStatus.COMPLETED,
                result_summary=briefing,
            )
            if updated is not None and self.memory_palace is not None:
                self.memory_palace.record_prep_result_to_palace(updated, briefing)
            return updated
        except Exception as exc:
            logger.warning("Proactive prep failed for %s: %s", handoff_id, exc)
            return self.db.report_handoff_result(
                handoff_id,
                status=DeliveryStatus.READY,
                result_summary=f"⚠️ 자동 조사 중 오류: {exc}",
            )

    def build_research_prompt(self, handoff: AgentHandoffEnvelope) -> str:
        prompt = (
            "당신은 Siki의 선제적 리서치 비서입니다. "
            "실제 예약·결제·문자 발송 등 실세계 실행은 절대 하지 말고, 조사·추천 초안만 작성하세요.\n"
            "사용자의 요청을 웹 검색(WebSearch)으로 조사해 핵심 후보 3~5곳(이름, 특징/메뉴, 위치/팁)을 "
            "모바일 화면에서 한눈에 보기 좋은 간결한 한국어 불릿으로 정리해 주세요.\n\n"
            f"요청: {handoff.instruction}\n"
            f"원문 발화: {handoff.source_excerpt}"
        )
        guidance = research_prompt_guidance(self.settings, resolve_handoff_topic(handoff))
        return f"{prompt}\n\n{guidance}" if guidance else prompt

    @staticmethod
    def _parse_cli_result(stdout_text: str, stderr_text: str, returncode: int | None) -> tuple[str, bool]:
        if stdout_text:
            try:
                data = json.loads(stdout_text)
                if isinstance(data, dict) and "result" in data:
                    result_str = str(data.get("result") or "").strip()
                    if data.get("is_error"):
                        if "authenticate" in result_str.lower() or "login" in result_str.lower():
                            return (
                                "🔐 Claude CLI 로그인이 필요합니다. Mac 터미널에서 `claude auth login`을 "
                                "한 번 완료한 뒤 '🔍 지금 조사하기'를 눌러주세요.",
                                True,
                            )
                        return (f"⚠️ Claude 조사 오류: {result_str[:240]}", True)
                    if result_str:
                        return (result_str[:2500], False)
            except json.JSONDecodeError:
                pass

        if returncode != 0:
            err = stderr_text or stdout_text or f"exit code {returncode}"
            if "authenticate" in err.lower() or "login" in err.lower():
                return (
                    "🔐 Claude CLI 로그인이 필요합니다. Mac 터미널에서 `claude auth login`을 "
                    "한 번 완료한 뒤 '🔍 지금 조사하기'를 눌러주세요.",
                    True,
                )
            return (f"⚠️ 조사 실행 실패: {err[:240]}", True)

        return (stdout_text[:2500] or "(조사 결과 없음)", False)
