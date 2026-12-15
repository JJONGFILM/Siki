"""Pluggable Analysis Layer with 3-tier safety enforcement (AGENTS.md Sections 4.4 & 5)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass

import httpx

from siki.analysis.locale_guidance import analysis_prompt_rule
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
class ExtractedFactDraft:
    kind: str
    content: str
    fact_key: str = ""
    source_excerpt: str = ""


@dataclass
class AnalysisOutput:
    context: AnalyzedContext
    handoffs: list[AgentHandoffEnvelope]
    episode_title: str = ""
    facts: list[ExtractedFactDraft] | None = None


# Korean intent cues for zero-cost passthrough/baseline triage
_COMMIT_PATTERNS = re.compile(
    r"(예약해\s*줘|예약해줘|결제해\s*줘|결제해줘|주문해\s*줘|주문해줘|문자\s*보내|카톡\s*보내|메일\s*보내|이메일\s*보내|전화\s*걸어|초대장\s*보내)",
    re.IGNORECASE,
)
_PROACTIVE_PATTERNS = re.compile(
    r"(갈까\??|가볼까\??|가자고|가자\b|찾아봐야|알아봐야|알아봐|비교해봐야|어떨까\??|사볼까\??|읽어봐야|"
    r"여행이나|여행\s*갈|찾아\s*줘|찾아줘|찾아봐\s*줘|추천해\s*줘|추천해줘|추천\s*좀|맛집\s*좀|식당\s*좀|"
    r"검색해\s*줘|조사해\s*줘|조사가\s*필요|조사해야|필요하겠다|알려\s*줘|어디가\s*좋|뭐가\s*좋)",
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

VALID_HANDOFF_TOPICS = frozenset({"travel", "work", "shopping", "life", "general"})

_TOPIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "travel",
        re.compile(
            r"(여행|도쿄|오사카|교토|후쿠오카|일본|제주|부산|강릉|유럽|미국|태국|베트남|"
            r"항공권|비행기|호텔|숙소|에어비앤비|여권|환전|패스|신칸센|공항|렌터카)",
            re.IGNORECASE,
        ),
    ),
    (
        "work",
        re.compile(
            r"(개발|서버|코드|배포|커밋|깃허브|github|mcp|api|클로드|claude|에이전트|자동화|"
            r"셀러\s*센터|쇼피|shopee|쿠팡\s*윙|스마트스토어|마케팅|광고|회의|미팅|지원사업|"
            r"사업계획|클라이언트|보안|기획|제안서|계약|세금|발주|정산|검수)",
            re.IGNORECASE,
        ),
    ),
    (
        "shopping",
        re.compile(
            r"(사려고|사볼까|살까|구매|쇼핑|어디서\s*사|어디가\s*싸|가격\s*비교|쿠팡|네이버\s*쇼핑|"
            r"잠옷|옷|신발|가방|선물|장난감|제품|리뷰|추천\s*템|교환|환불|배송|주문)",
            re.IGNORECASE,
        ),
    ),
    (
        "life",
        re.compile(
            r"(산책|공원|나들이|맛집|식당|카페|점심|저녁|브런치|병원|약국|소아과|치과|미용실|"
            r"가족|아이|아기|유모차|키즈|어린이집|유치원|학교|주말|강남역|동탄)",
            re.IGNORECASE,
        ),
    ),
)


def infer_handoff_topic(text: str, instruction: str = "") -> str:
    """Classify a handoff into a coarse topic bucket for multi-channel agent routing."""
    combined = f"{text}\n{instruction}".strip()
    if not combined:
        return "general"
    for topic, pattern in _TOPIC_PATTERNS:
        if pattern.search(combined):
            return topic
    return "general"


def resolve_handoff_topic(handoff: AgentHandoffEnvelope) -> str:
    """Use the payload `topic` when valid, otherwise infer it from the excerpt and instruction."""
    raw_topic = str(handoff.structured_payload.get("topic", "")).strip().lower()
    if raw_topic in VALID_HANDOFF_TOPICS:
        return raw_topic
    return infer_handoff_topic(handoff.source_excerpt, handoff.instruction)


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

    async def analyze(
        self,
        transcript: Transcript,
        *,
        memory_context: dict | None = None,
    ) -> AnalysisOutput:
        mode = AnalysisMode(self.settings.analysis_mode)
        if mode in (AnalysisMode.LOCAL_LLM, AnalysisMode.BYOK_API):
            try:
                return await self._analyze_via_openai_compatible(
                    transcript, mode, memory_context=memory_context
                )
            except Exception:
                logger.warning("LLM API analysis failed; falling back to Korean triage", exc_info=True)
                return self._analyze_passthrough(transcript, mode)
        if mode == AnalysisMode.CLI_PLUGIN:
            try:
                return await self._analyze_via_cli_plugin(transcript, memory_context=memory_context)
            except Exception as exc:
                logger.warning("CLI plugin analysis unavailable (%s); falling back to Korean triage", exc)
                return self._analyze_passthrough(transcript, mode)
        return self._analyze_passthrough(transcript, mode)

    @staticmethod
    def _format_memory_context_block(memory_context: dict | None) -> str:
        if not memory_context:
            return ""
        parts: list[str] = []
        room_title = str(memory_context.get("room_title") or "").strip()
        living_summary = str(memory_context.get("living_summary") or "").strip()
        active_facts = [str(f).strip() for f in memory_context.get("active_facts", []) if str(f).strip()]
        prior_prep = [str(p).strip() for p in memory_context.get("prior_prep_results", []) if str(p).strip()]
        if room_title:
            parts.append(f"관련 기억 궁전 주제: {room_title}")
        if living_summary:
            parts.append(f"기존 누적 요약: {living_summary}")
        if active_facts:
            parts.append("기존 확정 사실/취향:\n- " + "\n- ".join(active_facts[:6]))
        if prior_prep:
            parts.append("이전 조사 결과:\n- " + "\n- ".join(prior_prep[:3]))
        return "\n".join(parts)

    def _build_system_prompt(self) -> str:
        prompt = (
            "당신은 한국어 일상 대화 분석기 Siki입니다. 반드시 JSON 객체 하나만 출력하세요. "
            "키: episode_title(짧은 한국어 주제명, 2~20자), summary(문자열), entities(문자열 배열), "
            "facts([{kind: fact|decision|preference|open_question, "
            "fact_key: 짧은 슬롯명(예: 여행지, 예산, 일정, 선호, 또는 빈 문자열), "
            "content, source_excerpt}]), "
            "schedule_items([{title, start_iso, location, source_excerpt}]), "
            "task_items([{title, due_iso, notes, source_excerpt}]), "
            "handoffs([{target_agent: claude_duet|dot|grok_bot|pickle|any, "
            "action_tier: record|proactive_prep|commit_action, "
            "topic: travel|work|shopping|life|general, instruction, source_excerpt}]). "
            "topic은 여행(travel)·업무/개발(work)·쇼핑/구매(shopping)·"
            "가족/식당/외출/생활(life)·그 외(general) 중 가장 알맞은 하나를 고르세요. "
            "중요한 잡음 방지 규칙: 일상 잡담, 감탄사, 한두 단어 조각('이따가', '한 2시쯤', 'frutti'), "
            "단순 확인 질문('40분에 출발?'), 농담·하소연, 대상 자체가 전혀 없는 파편은 "
            "절대 proactive_prep을 만들지 말고 handoffs를 빈 배열([])로 두거나 "
            "꼭 기록할 내용만 record로 남기세요. "
            "반면 대화 전체 결론을 보고 proactive_prep"
            "(실행 금지·조사/선제 제안 전용, target_agent=claude_duet)은 "
            "1) 명시적 조사·추천 요청('강남역 맛집 찾아줘', '동탄 산책 코스 찾아봐'), 또는 "
            "2) 구체적인 여행지·장소·상품·책·주제가 담긴 가벼운 계획·제안·아이디어"
            "('다음 주에 도쿄 가자고', '제주도 여행이나 갈까', '저 책 나중에 읽어봐야지')일 때 "
            "반드시 생성하세요! 앞부분 계획을 뒷부분에서 철회/변경했다면 "
            "최종 결론만 handoffs에 넣으세요. "
            "실제 예약·결제·주문·문자/이메일 발송·타인 초대처럼 명확한 실세계 실행 요청은 "
            "반드시 commit_action(예약/주문/결제는 target_agent=pickle)으로 분류하세요."
        )
        locale_rule = analysis_prompt_rule(self.settings)
        return f"{prompt} {locale_rule}" if locale_rule else prompt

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

            raw_topic = str(item.get("topic", "")).strip().lower()
            topic = (
                raw_topic
                if raw_topic in VALID_HANDOFF_TOPICS
                else infer_handoff_topic(source_excerpt, instruction)
            )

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
                    structured_payload={"topic": topic},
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
        fact_drafts: list[ExtractedFactDraft] = []
        for f_item in parsed.get("facts", []):
            if not isinstance(f_item, dict):
                continue
            content = str(f_item.get("content", "")).strip()
            if not content:
                continue
            fact_drafts.append(
                ExtractedFactDraft(
                    kind=str(f_item.get("kind", "fact")).strip().lower() or "fact",
                    content=content,
                    fact_key=str(f_item.get("fact_key", "")).strip(),
                    source_excerpt=str(f_item.get("source_excerpt", content[:120])).strip(),
                )
            )
        return AnalysisOutput(
            context=context,
            handoffs=handoffs,
            episode_title=str(parsed.get("episode_title", "")).strip()[:60],
            facts=fact_drafts or None,
        )

    @staticmethod
    def _format_transcript_for_llm(transcript: Transcript) -> str:
        distinct = {s.speaker_id for s in transcript.segments if s.text.strip()}
        if len(distinct) < 2:
            return transcript.full_text
        other_labels: dict[str, str] = {}
        lines: list[str] = []
        for seg in transcript.segments:
            txt = seg.text.strip()
            if not txt:
                continue
            if seg.is_self or seg.speaker_id == "self":
                label = "나"
            else:
                if seg.speaker_id not in other_labels:
                    idx = len(other_labels) + 1
                    other_labels[seg.speaker_id] = "상대방" if idx == 1 else f"상대방 {idx}"
                label = other_labels[seg.speaker_id]
            lines.append(f"{label}: {txt}")
        return "\n".join(lines) if lines else transcript.full_text

    async def _analyze_via_cli_plugin(
        self,
        transcript: Transcript,
        *,
        memory_context: dict | None = None,
    ) -> AnalysisOutput:
        """Analyze Korean transcript using the user's logged-in official CLI (e.g., `claude -p`)."""
        formatted = self._format_transcript_for_llm(transcript)
        ctx_block = self._format_memory_context_block(memory_context)
        context_section = f"\n\n기존 기억 궁전 맥락:\n{ctx_block}" if ctx_block else ""
        prompt = f"{self._build_system_prompt()}{context_section}\n\n전사문:\n{formatted}"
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
                        structured_payload={
                            "mode": "research_and_propose_only",
                            "topic": infer_handoff_topic(sentence),
                        },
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
        *,
        memory_context: dict | None = None,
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

        system_prompt = self._build_system_prompt()
        ctx_block = self._format_memory_context_block(memory_context)
        formatted = self._format_transcript_for_llm(transcript)
        user_content = (
            f"기존 기억 궁전 맥락:\n{ctx_block}\n\n전사문:\n{formatted}" if ctx_block else formatted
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
                        {"role": "user", "content": user_content},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)

        return self._parse_structured_output(transcript, mode, parsed)
