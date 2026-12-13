"""Pluggable Analysis Layer with 3-tier safety enforcement (AGENTS.md Sections 4.4 & 5)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass

import httpx

from siki.config import SikiSettings
from siki.domain.models import (
    ActionTier,
    AgentHandoffEnvelope,
    AnalysisMode,
    AnalyzedContext,
    ApprovalState,
    DeliveryStatus,
    ScheduleItem,
    SensitivityLevel,
    TargetAgent,
    TaskItem,
    Transcript,
)

logger = logging.getLogger(__name__)


@dataclass
class AnalysisOutput:
    context: AnalyzedContext
    handoffs: list[AgentHandoffEnvelope]


# Korean intent cues for zero-cost passthrough/baseline triage
_COMMIT_PATTERNS = re.compile(
    r"(예약해\s*줘|예약해줘|결제해\s*줘|결제해줘|주문해\s*줘|주문해줘|문자\s*보내|카톡\s*보내|메일\s*보내|이메일\s*보내|전화\s*걸어|초대장\s*보내)",
    re.IGNORECASE,
)
_PROACTIVE_PATTERNS = re.compile(
    r"(갈까\??|가볼까\??|찾아봐야|알아봐야|알아봐|비교해봐야|어떨까\??|사볼까\??|읽어봐야|여행이나|"
    r"찾아\s*줘|찾아줘|찾아봐\s*줘|추천해\s*줘|추천해줘|추천\s*좀|맛집\s*좀|식당\s*좀|검색해\s*줘|"
    r"조사해\s*줘|조사가\s*필요|조사해야|필요하겠다|알려\s*줘|어디가\s*좋|뭐가\s*좋)",
    re.IGNORECASE,
)
_SCHEDULE_PATTERNS = re.compile(
    r"(내일|모레|다음\s*주|이번\s*주|주말|(?:월|화|수|목|금|토|일)요일|오전\s*\d+시|오후\s*\d+시|\d+시\s*반|\d+월\s*\d+일)",
    re.IGNORECASE,
)


_VAGUE_PREP_PATTERNS = re.compile(
    r"(문맥이\s*불충분|맥락이\s*불충분|전사문이\s*불완전|전사문에\s*없으므로|"
    r"구체적인\s*(?:상품명|대상|내용|정보)이\s*없|무엇을\s*(?:살|말|찾|조사)|의미를\s*파악할\s*수\s*없)",
    re.IGNORECASE,
)


def extract_json_object(raw: str) -> dict:
    """Extract a JSON object from plain text, Claude CLI envelopes, or fenced code blocks."""
    text = raw.strip()
    if not text:
        raise ValueError("Empty LLM response")
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and "result" in parsed and isinstance(parsed["result"], str):
            if parsed.get("is_error"):
                raise RuntimeError(parsed["result"])
            text = parsed["result"].strip()
        elif isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        return json.loads(fence.group(1))
    brace = re.search(r"\{.*\}", text, re.DOTALL)
    if brace:
        return json.loads(brace.group(0))
    raise ValueError(f"Could not find JSON object in output: {text[:160]}")


def build_handoff_envelope(
    *,
    transcript_id: str,
    action_tier: ActionTier,
    target_agent: TargetAgent,
    instruction: str,
    source_excerpt: str,
    structured_payload: dict | None = None,
) -> AgentHandoffEnvelope:
    """Construct a handoff envelope enforcing Siki's 3-tier safety invariants.

    - Tier 1 (record): automatic storage, not an external execution command.
    - Tier 2 (proactive_prep): automatic delivery with execution_allowed=False (research/draft only!).
    - Tier 3 (commit_action): held in approval_state=PENDING with execution_allowed=False until
      user approves via Android one-tap notification.
    """
    if action_tier == ActionTier.COMMIT_ACTION:
        execution_allowed = False
        requires_approval = True
        approval_state = ApprovalState.PENDING
    elif action_tier == ActionTier.PROACTIVE_PREP:
        execution_allowed = False
        requires_approval = False
        approval_state = ApprovalState.NOT_REQUIRED
    else:
        execution_allowed = False
        requires_approval = False
        approval_state = ApprovalState.NOT_REQUIRED

    return AgentHandoffEnvelope(
        handoff_id=f"ho_{uuid.uuid4().hex[:12]}",
        transcript_id=transcript_id,
        target_agent=target_agent,
        action_tier=action_tier,
        execution_allowed=execution_allowed,
        requires_approval=requires_approval,
        approval_state=approval_state,
        instruction=instruction,
        structured_payload=structured_payload or {},
        source_excerpt=source_excerpt,
        delivery_status=DeliveryStatus.READY,
    )


class AnalysisEngine:
    """Runs local LLM, BYOK API, or zero-cost Passthrough triage on Korean transcripts."""

    def __init__(self, settings: SikiSettings) -> None:
        self.settings = settings

    async def analyze(self, transcript: Transcript) -> AnalysisOutput:
        mode = AnalysisMode(self.settings.analysis_mode)
        if mode in (AnalysisMode.LOCAL_LLM, AnalysisMode.BYOK_API):
            try:
                return await self._analyze_via_openai_compatible(transcript, mode)
            except Exception:
                logger.warning("LLM API analysis failed; falling back to Korean triage", exc_info=True)
                return self._analyze_passthrough(transcript, mode)
        if mode == AnalysisMode.CLI_PLUGIN:
            try:
                return await self._analyze_via_cli_plugin(transcript)
            except Exception as exc:
                logger.warning("CLI plugin analysis unavailable (%s); falling back to Korean triage", exc)
                return self._analyze_passthrough(transcript, mode)
        return self._analyze_passthrough(transcript, mode)

    def _build_system_prompt(self) -> str:
        return (
            "당신은 한국어 일상 대화 분석기 Siki입니다. 반드시 JSON 객체 하나만 출력하세요. "
            "키: summary(문자열), entities(문자열 배열), "
            "schedule_items([{title, start_iso, location, source_excerpt}]), "
            "task_items([{title, due_iso, notes, source_excerpt}]), "
            "handoffs([{target_agent: claude_duet|dot|grok_bot|pickle|any, "
            "action_tier: record|proactive_prep|commit_action, instruction, source_excerpt}]). "
            "중요한 잡음 방지 규칙: 일상 잡담, 감탄사, 한두 단어 조각, 단순 확인 질문('40분에 출발?'), "
            "농담·하소연, 무엇을 조사할지 문맥이 불충분해 추측해야 하는 발화는 "
            "절대 proactive_prep을 만들지 말고 handoffs를 빈 배열([])로 두거나 "
            "꼭 기록할 내용만 record로 남기세요. "
            "proactive_prep(실행 금지·조사만, target_agent=claude_duet)은 "
            "구체적인 대상(장소·상품·여행지·책·인물·주제)이 명확하고 "
            "실제로 조사·비교·추천·사실 확인이 도움이 될 때만 생성하세요. "
            "실제 예약·결제·주문·문자/이메일 발송·타인 초대처럼 명확한 실세계 실행 요청은 "
            "반드시 commit_action(예약/주문/결제는 target_agent=pickle)으로 분류하세요."
        )

    def _parse_structured_output(
        self,
        transcript: Transcript,
        mode: AnalysisMode,
        parsed: dict,
    ) -> AnalysisOutput:
        handoffs: list[AgentHandoffEnvelope] = []
        for item in parsed.get("handoffs", []):
            if not isinstance(item, dict) or not item.get("instruction"):
                continue
            raw_tier = str(item.get("action_tier", "record"))
            raw_agent = str(item.get("target_agent", "claude_duet"))
            tier = (
                ActionTier(raw_tier)
                if raw_tier in {t.value for t in ActionTier}
                else ActionTier.RECORD
            )
            instruction = str(item.get("instruction", "")).strip()
            source_excerpt = str(item.get("source_excerpt", transcript.full_text[:120])).strip()

            # Guardrail: downgrade vague/fragmentary proactive_prep hallucinations to record
            # so casual 1-word mumbles never spam real-time phone notifications or Claude Duet.
            if tier == ActionTier.PROACTIVE_PREP and (
                len(transcript.full_text.strip()) < 8
                or _VAGUE_PREP_PATTERNS.search(instruction)
            ):
                tier = ActionTier.RECORD

            agent = (
                TargetAgent(raw_agent)
                if raw_agent in {a.value for a in TargetAgent}
                else TargetAgent.CLAUDE_DUET
            )
            handoffs.append(
                build_handoff_envelope(
                    transcript_id=transcript.transcript_id,
                    action_tier=tier,
                    target_agent=agent,
                    instruction=instruction,
                    source_excerpt=source_excerpt,
                )
            )
        has_commit = any(h.action_tier == ActionTier.COMMIT_ACTION for h in handoffs)
        has_prep = any(h.action_tier == ActionTier.PROACTIVE_PREP for h in handoffs)
        sensitivity = (
            SensitivityLevel.HIGH
            if has_commit
            else (SensitivityLevel.MEDIUM if has_prep else SensitivityLevel.LOW)
        )
        context = AnalyzedContext(
            analysis_id=f"an_{uuid.uuid4().hex[:12]}",
            transcript_id=transcript.transcript_id,
            analysis_mode=mode,
            summary=str(parsed.get("summary", transcript.full_text[:160])),
            entities=[str(e) for e in parsed.get("entities", []) if e],
            schedule_items=[
                ScheduleItem(**i)
                for i in parsed.get("schedule_items", [])
                if isinstance(i, dict) and i.get("title")
            ],
            task_items=[
                TaskItem(**i)
                for i in parsed.get("task_items", [])
                if isinstance(i, dict) and i.get("title")
            ],
            sensitivity_level=sensitivity,
        )
        return AnalysisOutput(context=context, handoffs=handoffs)

    async def _analyze_via_cli_plugin(self, transcript: Transcript) -> AnalysisOutput:
        """Analyze Korean transcript using the user's logged-in official CLI (e.g., `claude -p`)."""
        prompt = f"{self._build_system_prompt()}\n\n전사문:\n{transcript.full_text}"
        argv = [
            self.settings.cli_command,
            "-p",
            "--model",
            self.settings.cli_model,
            "--no-session-persistence",
            "--output-format",
            "json",
            "--tools",
            "",
            "--",
            prompt,
        ]
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=45.0)
        stdout_text = stdout_b.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            err_msg = stderr_b.decode("utf-8", errors="replace").strip() or stdout_text
            raise RuntimeError(f"CLI exited {proc.returncode}: {err_msg[:200]}")
        parsed = extract_json_object(stdout_text)
        return self._parse_structured_output(transcript, AnalysisMode.CLI_PLUGIN, parsed)

    def _analyze_passthrough(self, transcript: Transcript, mode: AnalysisMode) -> AnalysisOutput:
        text = transcript.full_text.strip()
        summary = text if len(text) <= 160 else f"{text[:157]}..."
        schedules: list[ScheduleItem] = []
        tasks: list[TaskItem] = []
        handoffs: list[AgentHandoffEnvelope] = []
        sensitivity = SensitivityLevel.LOW

        # Only generate personal schedule/action handoffs when self-speech is present or no profile exists
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
        for sentence in sentences:
            if _SCHEDULE_PATTERNS.search(sentence):
                schedules.append(ScheduleItem(title=sentence[:80], source_excerpt=sentence))

            if _COMMIT_PATTERNS.search(sentence):
                sensitivity = SensitivityLevel.HIGH
                is_pickle = any(k in sentence for k in ("예약", "주문", "전화", "결제"))
                target = TargetAgent.PICKLE if is_pickle else TargetAgent.CLAUDE_DUET
                handoffs.append(
                    build_handoff_envelope(
                        transcript_id=transcript.transcript_id,
                        action_tier=ActionTier.COMMIT_ACTION,
                        target_agent=target,
                        instruction=sentence,
                        source_excerpt=sentence,
                        structured_payload={"origin": "korean_commit_trigger", "requires_user_confirm": True},
                    )
                )
            elif _PROACTIVE_PATTERNS.search(sentence):
                if sensitivity == SensitivityLevel.LOW:
                    sensitivity = SensitivityLevel.MEDIUM
                tasks.append(TaskItem(title=f"선제 조사: {sentence[:60]}", source_excerpt=sentence))
                prep_instruction = (
                    "가벼운 언급을 바탕으로 실행 없이 미리 조사하고 "
                    f"제안 초안만 준비하세요: {sentence}"
                )
                handoffs.append(
                    build_handoff_envelope(
                        transcript_id=transcript.transcript_id,
                        action_tier=ActionTier.PROACTIVE_PREP,
                        target_agent=TargetAgent.CLAUDE_DUET,
                        instruction=prep_instruction,
                        source_excerpt=sentence,
                        structured_payload={"mode": "research_and_propose_only"},
                    )
                )

        context = AnalyzedContext(
            analysis_id=f"an_{uuid.uuid4().hex[:12]}",
            transcript_id=transcript.transcript_id,
            analysis_mode=mode,
            summary=summary or "(내용 없음)",
            schedule_items=schedules,
            task_items=tasks,
            sensitivity_level=sensitivity,
        )
        return AnalysisOutput(context=context, handoffs=handoffs)

    async def _analyze_via_openai_compatible(
        self,
        transcript: Transcript,
        mode: AnalysisMode,
    ) -> AnalysisOutput:
        if mode == AnalysisMode.LOCAL_LLM:
            base_url = f"{self.settings.ollama_base_url.rstrip('/')}/v1"
            model = self.settings.ollama_model
            api_key = "ollama"
        else:
            base_url = (self.settings.llm_base_url or "https://api.openai.com/v1").rstrip("/")
            model = self.settings.llm_model or "gpt-4o-mini"
            api_key = self.settings.llm_api_key
            if not api_key:
                raise ValueError("SIKI_LLM_API_KEY is required for byok_api mode")

        system_prompt = (
            "당신은 한국어 일상 대화 분석기 Siki입니다. 반드시 JSON으로만 답하세요. "
            "키: summary(문자열), entities(문자열 배열), "
            "schedule_items([{title, start_iso, location, source_excerpt}]), "
            "task_items([{title, due_iso, notes, source_excerpt}]), "
            "handoffs([{target_agent: claude_duet|dot|grok_bot|pickle|any, "
            "action_tier: record|proactive_prep|commit_action, instruction, source_excerpt}]). "
            "가벼운 언급·아이디어는 proactive_prep(실행 금지·조사만), "
            "실제 예약·결제·메시지 발송·타인 초대는 반드시 commit_action으로 분류하세요."
        )

        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": transcript.full_text},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)

        handoffs = [
            build_handoff_envelope(
                transcript_id=transcript.transcript_id,
                action_tier=ActionTier(item.get("action_tier", "record")),
                target_agent=TargetAgent(item.get("target_agent", "any")),
                instruction=str(item.get("instruction", "")),
                source_excerpt=str(item.get("source_excerpt", "")),
            )
            for item in parsed.get("handoffs", [])
            if item.get("instruction")
        ]
        has_commit = any(h.action_tier == ActionTier.COMMIT_ACTION for h in handoffs)
        context = AnalyzedContext(
            analysis_id=f"an_{uuid.uuid4().hex[:12]}",
            transcript_id=transcript.transcript_id,
            analysis_mode=mode,
            summary=str(parsed.get("summary", transcript.full_text[:160])),
            entities=[str(e) for e in parsed.get("entities", [])],
            schedule_items=[ScheduleItem(**i) for i in parsed.get("schedule_items", []) if i.get("title")],
            task_items=[TaskItem(**i) for i in parsed.get("task_items", []) if i.get("title")],
            sensitivity_level=SensitivityLevel.HIGH if has_commit else SensitivityLevel.LOW,
        )
        return AnalysisOutput(context=context, handoffs=handoffs)
