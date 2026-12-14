"""Default DecisionGate combining Korean linguistic heuristics with optional LLM classification."""

from __future__ import annotations

import asyncio
import json
import logging
import re

import httpx

from siki.analysis.engine import (
    VALID_HANDOFF_TOPICS,
    extract_json_object,
    infer_handoff_topic,
)
from siki.config import SikiSettings
from siki.decision.base import (
    ContinuityDecision,
    DecisionGate,
    TopicRouteDecision,
    UtteranceDecision,
)
from siki.domain.models import (
    AnalysisMode,
    ContinuityAction,
    ConversationEpisode,
    MemoryRoom,
    Transcript,
)

logger = logging.getLogger(__name__)

_CURIOSITY_PATTERNS = re.compile(
    r"(한국어로\s*뭐|영어로\s*뭐|일본어로\s*뭐|무슨\s*뜻이|뜻이\s*뭐|뭐지\??$|뭐더라\??$|"
    r"누구더라\??$|어디더라\??$|몇\s*시까지|영업\s*시간|언제\s*열|날씨\s*어떻|얼마나\s*걸|"
    r"얼마더라|이름이\s*뭐)",
    re.IGNORECASE,
)
_RHETORICAL_NOISE_PATTERNS = re.compile(
    r"^(이게\s*뭐야(?:\s*진짜)?|뭐야\s*진짜|아\s*진짜|어휴|헐|대박|응|어|음|그치|맞아|알았어)[.!?~]*$",
    re.IGNORECASE,
)
_URGENT_COMMIT_PATTERNS = re.compile(
    r"(지금\s*(?:바로\s*)?(?:예약|결제|주문|문자|카톡|메일|전화)|예약해\s*줘|결제해\s*줘|주문해\s*줘|"
    r"문자\s*보내|카톡\s*보내|이메일\s*보내)",
    re.IGNORECASE,
)
_TOPIC_SHIFT_PREFIX = re.compile(
    r"^(?:아\s*맞다|아\s*참|그건\s*그렇고|다른\s*얘기인데|딴\s*얘기인데|별개로|화제\s*바꿔서|"
    r"갑자기\s*생각났는데|잠깐\s*딴\s*얘기|근데\s*완전\s*다른\s*얘기)",
    re.IGNORECASE,
)
_CONTINUATION_CUES = re.compile(
    r"(아까|방금|거기|그거|그쪽|그곳|이어서|추가로|아\s*그리고|근데\s*거기|아까\s*말한|"
    r"방금\s*얘기한|대신에|말고\s*그냥|그러면\s*거기|아까\s*그)",
    re.IGNORECASE,
)

_KOREAN_PARTICLES = re.compile(
    r"(에서|으로|에게|한테|까지|부터|처럼|보다|하고|이랑|랑|은|는|이|가|을|를|의|에|도|만|와|과|로|야|요|죠|네)$"
)
_STOPWORDS = frozenset(
    {
        "그냥",
        "진짜",
        "너무",
        "조금",
        "약간",
        "많이",
        "정말",
        "이제",
        "아까",
        "방금",
        "오늘",
        "내일",
        "모레",
        "이번",
        "다음",
        "저번",
        "요즘",
        "지금",
        "나중",
        "나중에",
        "일단",
        "근데",
        "그래서",
        "그리고",
        "그러면",
        "아니",
        "맞아",
        "그래",
        "있어",
        "없어",
        "같아",
        "해야",
        "할까",
        "갈까",
        "볼까",
        "살까",
        "먹을까",
        "알아봐",
        "알아봐야",
        "찾아봐",
        "찾아봐야",
        "찾아줘",
        "알려줘",
        "예약해줘",
        "생각",
        "얘기",
        "대화",
        "내용",
        "것",
        "거",
        "수",
        "좀",
        "잘",
        "더",
        "다",
        "안",
        "못",
        "우리",
        "내가",
        "나는",
        "너는",
        "여기",
        "거기",
        "저기",
        "하나",
        "정도",
        "관련",
        "부분",
        "쪽",
    }
)

_DOMAIN_DEFAULT_TITLES: dict[str, str] = {
    "travel": "여행 계획",
    "work": "업무 · 프로젝트",
    "shopping": "쇼핑 · 구매",
    "life": "일상 · 생활",
    "people": "사람 · 약속",
    "ideas": "아이디어 메모",
    "general": "일반 메모",
}

_DOMAIN_SUFFIXES: dict[str, str] = {
    "travel": "여행",
    "work": "업무",
    "shopping": "쇼핑",
    "life": "일상",
    "people": "약속",
    "ideas": "아이디어",
}

VALID_PALACE_DOMAINS = frozenset(VALID_HANDOFF_TOPICS | {"people", "ideas"})


def extract_salient_keywords(text: str, *, max_terms: int = 12) -> list[str]:
    """Extract normalized Korean/English content keywords for lightweight overlap scoring."""
    raw_tokens = re.findall(r"[가-힣A-Za-z0-9]{2,}", text or "")
    counts: dict[str, int] = {}
    order: list[str] = []
    for tok in raw_tokens:
        norm = tok.lower() if tok.isascii() else _KOREAN_PARTICLES.sub("", tok)
        if len(norm) < 2 or norm in _STOPWORDS or norm.isdigit():
            continue
        if norm not in counts:
            order.append(norm)
            counts[norm] = 0
        counts[norm] += 1

    ranked = sorted(order, key=lambda k: (-counts[k], -len(k)))
    return ranked[:max_terms]


def infer_palace_domain(text: str, entities: list[str] | None = None) -> str:
    combined = f"{text} {' '.join(entities or [])}".strip()
    coarse = infer_handoff_topic(combined)
    if coarse != "general":
        return coarse
    if re.search(r"(아이디어|생각해\s*봤|만들어\s*볼까|기획해|컨셉|콘셉트)", combined, re.IGNORECASE):
        return "ideas"
    if re.search(r"(친구|대표님|팀장님|선배|후배|선생님|부모님|엄마|아빠|약속)", combined, re.IGNORECASE):
        return "people"
    return "general"


class DefaultDecisionGate(DecisionGate):
    """Hybrid DecisionGate: uses configured LLM when active, with fast Korean heuristics as fallback."""

    def __init__(self, settings: SikiSettings) -> None:
        self.settings = settings

    @property
    def name(self) -> str:
        return f"default:{self.settings.analysis_mode}"

    async def assess_utterance(
        self,
        text: str,
        recent_utterances: list[str] | None = None,
    ) -> UtteranceDecision:
        clean = (text or "").strip()
        if not clean or len(clean) < 3 or _RHETORICAL_NOISE_PATTERNS.match(clean):
            return UtteranceDecision(
                is_noise=True,
                confidence=0.85,
                reason="short_or_rhetorical_noise",
            )

        is_urgent = bool(_URGENT_COMMIT_PATTERNS.search(clean))
        is_curiosity = bool(_CURIOSITY_PATTERNS.search(clean))
        if is_urgent:
            return UtteranceDecision(
                is_instant_curiosity=is_curiosity,
                is_urgent_action=True,
                confidence=0.88,
                reason="urgent_commit_pattern",
            )
        if is_curiosity:
            return UtteranceDecision(
                is_instant_curiosity=True,
                confidence=0.82,
                reason="korean_curiosity_pattern",
            )
        return UtteranceDecision(confidence=0.6, reason="normal_utterance")

    async def assess_continuity(
        self,
        previous_episode: ConversationEpisode | None,
        current_transcripts: list[Transcript],
    ) -> ContinuityDecision:
        if not current_transcripts:
            return ContinuityDecision(action=ContinuityAction.NEW, confidence=1.0, reason="empty")

        mode = AnalysisMode(self.settings.analysis_mode)
        if mode != AnalysisMode.PASSTHROUGH:
            try:
                llm_decision = await self._assess_continuity_llm(previous_episode, current_transcripts, mode)
                if llm_decision is not None:
                    return llm_decision
            except Exception:
                logger.warning("LLM continuity check failed; falling back to Korean heuristic", exc_info=True)

        return self._assess_continuity_heuristic(previous_episode, current_transcripts)

    async def route_topic(
        self,
        *,
        episode_title: str,
        episode_summary: str,
        entities: list[str],
        combined_text: str,
        candidate_rooms: list[MemoryRoom],
    ) -> TopicRouteDecision:
        mode = AnalysisMode(self.settings.analysis_mode)
        if mode != AnalysisMode.PASSTHROUGH:
            try:
                llm_route = await self._route_topic_llm(
                    episode_title=episode_title,
                    episode_summary=episode_summary,
                    entities=entities,
                    combined_text=combined_text,
                    candidate_rooms=candidate_rooms,
                    mode=mode,
                )
                if llm_route is not None:
                    return llm_route
            except Exception:
                logger.warning("LLM topic routing failed; falling back to Korean heuristic", exc_info=True)

        return self._route_topic_heuristic(
            episode_title=episode_title,
            episode_summary=episode_summary,
            entities=entities,
            combined_text=combined_text,
            candidate_rooms=candidate_rooms,
        )

    # ------------------------------------------------------------------
    # Heuristic implementations (zero-latency, deterministic, offline-safe)
    # ------------------------------------------------------------------

    def _assess_continuity_heuristic(
        self,
        previous_episode: ConversationEpisode | None,
        current_transcripts: list[Transcript],
    ) -> ContinuityDecision:
        # 1. Intra-episode topic shift detection (SPLIT)
        if len(current_transcripts) >= 2:
            prefix_texts: list[str] = []
            prefix_keywords: set[str] = set()
            prefix_domain = "general"

            for idx, tr in enumerate(current_transcripts):
                txt = tr.full_text.strip()
                if not txt:
                    continue
                cur_kw = set(extract_salient_keywords(txt))
                cur_domain = infer_palace_domain(txt)

                if idx > 0 and prefix_texts:
                    has_shift_marker = bool(_TOPIC_SHIFT_PREFIX.search(txt))
                    overlap = prefix_keywords & cur_kw
                    disjoint_specific_domains = (
                        prefix_domain != "general"
                        and cur_domain != "general"
                        and prefix_domain != cur_domain
                        and not overlap
                    )
                    if has_shift_marker and not overlap:
                        return ContinuityDecision(
                            action=ContinuityAction.SPLIT,
                            confidence=0.86,
                            reason=f"topic_shift_marker_at_{idx}",
                            split_index=idx,
                        )
                    if disjoint_specific_domains:
                        return ContinuityDecision(
                            action=ContinuityAction.SPLIT,
                            confidence=0.82,
                            reason=f"domain_shift_{prefix_domain}_to_{cur_domain}_at_{idx}",
                            split_index=idx,
                        )

                prefix_texts.append(txt)
                prefix_keywords |= cur_kw
                if prefix_domain == "general" and cur_domain != "general":
                    prefix_domain = cur_domain

        # 2. Previous episode continuity detection (CONTINUE vs NEW)
        if previous_episode is None:
            return ContinuityDecision(
                action=ContinuityAction.NEW,
                confidence=0.95,
                reason="no_previous_episode",
            )

        current_text = " ".join(tr.full_text.strip() for tr in current_transcripts if tr.full_text.strip())
        first_text = current_transcripts[0].full_text.strip()

        prev_blob = (
            f"{previous_episode.title} {previous_episode.summary} {previous_episode.combined_text}"
        )
        prev_kw = set(extract_salient_keywords(prev_blob))
        prev_kw |= {e.strip().lower() for e in previous_episode.entities if len(e.strip()) >= 2}
        curr_kw = set(extract_salient_keywords(current_text))
        overlap = prev_kw & curr_kw

        prev_domain = previous_episode.topic_bucket or infer_palace_domain(previous_episode.combined_text)
        curr_domain = infer_palace_domain(current_text)

        # Explicit topic-shift opener breaks continuity even within time window
        if _TOPIC_SHIFT_PREFIX.search(first_text) and not overlap:
            return ContinuityDecision(
                action=ContinuityAction.NEW,
                confidence=0.88,
                reason="explicit_topic_shift_opener",
            )

        # Clearly conflicting specific domains with zero shared entities/keywords -> NEW
        if (
            prev_domain != "general"
            and curr_domain != "general"
            and prev_domain != curr_domain
            and not overlap
        ):
            return ContinuityDecision(
                action=ContinuityAction.NEW,
                confidence=0.85,
                reason=f"disjoint_domains_{prev_domain}_vs_{curr_domain}",
            )

        # Continuation cues ("아까", "거기", "추가로", "대신에") -> strong CONTINUE
        if _CONTINUATION_CUES.search(first_text) or _CONTINUATION_CUES.search(current_text):
            return ContinuityDecision(
                action=ContinuityAction.CONTINUE,
                confidence=0.85,
                reason="korean_continuation_cue",
            )

        # Shared keywords / entities -> CONTINUE
        if len(overlap) >= 2 or (
            len(overlap) >= 1 and (prev_domain == curr_domain or curr_domain == "general")
        ):
            return ContinuityDecision(
                action=ContinuityAction.CONTINUE,
                confidence=0.82,
                reason=f"shared_keywords:{','.join(sorted(overlap)[:4])}",
            )

        # Same specific non-general domain right after previous episode
        if prev_domain != "general" and prev_domain == curr_domain:
            return ContinuityDecision(
                action=ContinuityAction.CONTINUE,
                confidence=0.72,
                reason=f"same_domain:{prev_domain}",
            )

        return ContinuityDecision(
            action=ContinuityAction.NEW,
            confidence=0.75,
            reason="distinct_topic",
        )

    def _route_topic_heuristic(
        self,
        *,
        episode_title: str,
        episode_summary: str,
        entities: list[str],
        combined_text: str,
        candidate_rooms: list[MemoryRoom],
    ) -> TopicRouteDecision:
        domain = infer_palace_domain(f"{episode_title} {episode_summary} {combined_text}", entities)
        ep_keywords = set(extract_salient_keywords(f"{episode_title} {episode_summary} {combined_text}"))
        ep_entities = {e.strip().lower() for e in entities if len(e.strip()) >= 2}
        ep_tokens = ep_keywords | ep_entities

        best_room: MemoryRoom | None = None
        best_score = 0.0
        for room in candidate_rooms:
            room_tokens = set(extract_salient_keywords(f"{room.title} {room.living_summary}"))
            room_tokens |= {k.strip().lower() for k in room.keywords if len(k.strip()) >= 2}
            if not room_tokens:
                continue

            overlap = ep_tokens & room_tokens
            title_tokens = set(extract_salient_keywords(room.title))
            title_overlap = ep_tokens & title_tokens

            # Weighted similarity: title matches count heavily, keyword overlap & domain add support
            score = 0.0
            if title_overlap:
                score += 0.55 * (len(title_overlap) / max(1, len(title_tokens))) + 0.25
            if overlap:
                score += 0.45 * (len(overlap) / max(1, min(len(ep_tokens), len(room_tokens))))
            if room.domain == domain and domain != "general" and overlap:
                score += 0.2
            elif (
                room.domain != domain
                and room.domain != "general"
                and domain != "general"
                and not title_overlap
            ):
                score *= 0.4

            if score > best_score:
                best_score = score
                best_room = room

        if best_room is not None and best_score >= 0.55:
            return TopicRouteDecision(
                matched_room_id=best_room.room_id,
                suggested_room_title=best_room.title,
                suggested_domain=best_room.domain,
                confidence=min(0.95, round(best_score, 3)),
                reason=f"matched_room:{best_room.slug}",
            )

        suggested_title = self._suggest_room_title(
            episode_title=episode_title,
            entities=entities,
            keywords=extract_salient_keywords(
                f"{episode_title} {episode_summary} {combined_text}",
                max_terms=6,
            ),
            domain=domain,
        )
        return TopicRouteDecision(
            matched_room_id=None,
            suggested_room_title=suggested_title,
            suggested_domain=domain,
            confidence=0.78,
            reason="create_new_room",
        )

    @staticmethod
    def _suggest_room_title(
        *,
        episode_title: str,
        entities: list[str],
        keywords: list[str],
        domain: str,
    ) -> str:
        clean_entities = [e.strip() for e in entities if len(e.strip()) >= 2]
        suffix = _DOMAIN_SUFFIXES.get(domain, "")

        if clean_entities:
            primary = clean_entities[0]
            if suffix and suffix not in primary:
                return f"{primary} {suffix}"[:40]
            if len(clean_entities) >= 2 and clean_entities[1] not in primary:
                return f"{primary} {clean_entities[1]}"[:40]
            return primary[:40]

        if keywords:
            top = keywords[0]
            if suffix and suffix not in top:
                return f"{top} {suffix}"[:40]
            if len(keywords) >= 2:
                return f"{top} {keywords[1]}"[:40]
            return top[:40]

        clean_ep_title = episode_title.strip()
        if clean_ep_title and len(clean_ep_title) <= 28:
            return clean_ep_title
        return _DOMAIN_DEFAULT_TITLES.get(domain, "일반 메모")

    # ------------------------------------------------------------------
    # Optional LLM-backed classification (used when analysis_mode != passthrough)
    # ------------------------------------------------------------------

    async def _call_llm_json(self, system_prompt: str, user_prompt: str, mode: AnalysisMode) -> dict:
        if mode == AnalysisMode.CLI_PLUGIN:
            full_prompt = f"{system_prompt}\n\n{user_prompt}"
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
                full_prompt,
            ]
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=35.0)
            stdout_text = stdout_b.decode("utf-8", errors="replace").strip()
            if proc.returncode != 0:
                err = stderr_b.decode("utf-8", errors="replace").strip() or stdout_text
                raise RuntimeError(f"CLI exited {proc.returncode}: {err[:200]}")
            return extract_json_object(stdout_text)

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

        async with httpx.AsyncClient(timeout=35.0) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return json.loads(content)

    async def _assess_continuity_llm(
        self,
        previous_episode: ConversationEpisode | None,
        current_transcripts: list[Transcript],
        mode: AnalysisMode,
    ) -> ContinuityDecision | None:
        system_prompt = (
            "당신은 한국어 대화 주제 연속성 판별기입니다. 반드시 JSON 객체 하나만 반환하세요. "
            "키: action('continue'|'split'|'new'), split_index(정수 또는 null), "
            "confidence(0~1), reason(짧은 문자열). "
            "규칙: 1) 현재 발화 목록 중간에 주제가 완전히 바뀌면 action='split'과 "
            "새 주제가 시작하는 0-based index를 반환하세요. "
            "2) 직전 대화와 같은 주제·이어지는 얘기면 action='continue'를 반환하세요. "
            "3) 직전 대화와 무관한 새 주제면 action='new'를 반환하세요."
        )
        prev_block = (
            f"직전 대화 제목: {previous_episode.title}\n"
            f"직전 대화 요약: {previous_episode.summary}\n"
            f"직전 대화 원문(일부): {previous_episode.combined_text[-300:]}"
            if previous_episode
            else "직전 대화: 없음"
        )
        indexed_lines = "\n".join(
            f"[{i}] {tr.full_text.strip()}"
            for i, tr in enumerate(current_transcripts)
            if tr.full_text.strip()
        )
        parsed = await self._call_llm_json(
            system_prompt,
            f"{prev_block}\n\n현재 발화 목록:\n{indexed_lines}",
            mode,
        )
        raw_action = str(parsed.get("action", "new")).strip().lower()
        if raw_action not in {a.value for a in ContinuityAction}:
            return None
        action = ContinuityAction(raw_action)
        split_idx = parsed.get("split_index")
        if action == ContinuityAction.SPLIT:
            if not isinstance(split_idx, int) or not (0 < split_idx < len(current_transcripts)):
                action = ContinuityAction.NEW
                split_idx = None
        else:
            split_idx = None
        if action == ContinuityAction.CONTINUE and previous_episode is None:
            action = ContinuityAction.NEW
        conf = float(parsed.get("confidence", 0.75))
        return ContinuityDecision(
            action=action,
            confidence=max(0.0, min(1.0, conf)),
            reason=str(parsed.get("reason", "llm_continuity"))[:120],
            split_index=split_idx,
        )

    async def _route_topic_llm(
        self,
        *,
        episode_title: str,
        episode_summary: str,
        entities: list[str],
        combined_text: str,
        candidate_rooms: list[MemoryRoom],
        mode: AnalysisMode,
    ) -> TopicRouteDecision | None:
        system_prompt = (
            "당신은 개인 기억 궁전(Memory Palace) 주제 라우터입니다. 반드시 JSON 객체 하나만 반환하세요. "
            "키: matched_room_id(기존 방 ID 또는 null), suggested_room_title(2~18자 한국어 주제명), "
            "suggested_domain('travel'|'work'|'shopping'|'life'|'people'|'ideas'|'general'), "
            "confidence(0~1), reason(짧은 문자열). "
            "기존 방 중 같은 프로젝트·여행·주제 방이 있으면 반드시 matched_room_id를 선택하고, "
            "없으면 null과 깔끔한 새 방 이름을 제안하세요."
        )
        rooms_desc = "\n".join(
            f"- {r.room_id} | [{r.domain}] {r.title} | 요약: {r.living_summary[:100]} "
            f"| 키워드: {', '.join(r.keywords[:6])}"
            for r in candidate_rooms[:25]
        ) or "(기존 방 없음)"
        user_prompt = (
            f"기존 기억 궁전 방 목록:\n{rooms_desc}\n\n"
            f"새 대화:\n제목: {episode_title}\n요약: {episode_summary}\n"
            f"엔티티: {', '.join(entities)}\n원문: {combined_text[:500]}"
        )
        parsed = await self._call_llm_json(system_prompt, user_prompt, mode)
        valid_ids = {r.room_id for r in candidate_rooms}
        matched = parsed.get("matched_room_id")
        matched_id = str(matched) if isinstance(matched, str) and matched in valid_ids else None
        raw_domain = str(parsed.get("suggested_domain", "general")).strip().lower()
        domain = (
            raw_domain
            if raw_domain in VALID_PALACE_DOMAINS
            else infer_palace_domain(combined_text, entities)
        )
        title = str(parsed.get("suggested_room_title", "")).strip()[:40]
        if matched_id:
            room_obj = next(r for r in candidate_rooms if r.room_id == matched_id)
            title = room_obj.title
            domain = room_obj.domain
        elif not title:
            title = self._suggest_room_title(
                episode_title=episode_title,
                entities=entities,
                keywords=extract_salient_keywords(f"{episode_title} {combined_text}", max_terms=6),
                domain=domain,
            )
        conf = float(parsed.get("confidence", 0.8))
        return TopicRouteDecision(
            matched_room_id=matched_id,
            suggested_room_title=title,
            suggested_domain=domain,
            confidence=max(0.0, min(1.0, conf)),
            reason=str(parsed.get("reason", "llm_route"))[:120],
        )
