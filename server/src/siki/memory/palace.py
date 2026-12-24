"""Episode Assembler & Memory Palace Engine (topic-organized long-term voice memory)."""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from siki.analysis.engine import AnalysisEngine, AnalysisOutput
from siki.config import SikiSettings
from siki.decision.base import DecisionGate
from siki.decision.default_gate import extract_salient_keywords, infer_palace_domain
from siki.domain.models import (
    AgentHandoffEnvelope,
    AnalyzedContext,
    AudioChunk,
    ContinuityAction,
    ConversationEpisode,
    ConversationKind,
    EpisodeStatus,
    MemoryFact,
    MemoryFactKind,
    MemoryFactStatus,
    MemoryRoom,
    Transcript,
    TranscriptSegment,
    utc_now,
)
from siki.storage.database import SikiDatabase
from siki.stt.polisher import TranscriptPolisher

logger = logging.getLogger(__name__)

_DECISION_CUE = re.compile(
    r"(확정|결정|정했|바꾸자|바꿔|하기로|가기로|말고\s*그냥|대신\s*.*(?:가자|하자|쓰자|잡자)|"
    r"가자고|가자\b|이용\s*확정|예약\s*완료)",
    re.IGNORECASE,
)
_PREFERENCE_CUE = re.compile(
    r"(선호|좋아하|싫어하|알레르기|피해야|못\s*먹|안\s*먹|필수|꼭\s*있어야|편한\s*곳|"
    r"이하로|이내로|유모차|아이\s*동반|조용한\s*곳)",
    re.IGNORECASE,
)
_OPEN_QUESTION_CUE = re.compile(
    r"(알아봐야|찾아봐야|비교해봐야|고민|찾아줘|추천해줘|어디가\s*좋|뭐가\s*좋|갈까\??)",
    re.IGNORECASE,
)

_FACT_KEY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "여행지",
        re.compile(
            r"(도쿄|오사카|교토|후쿠오카|일본|제주도?|부산|강릉|유럽|미국|태국|베트남|여행지)",
            re.IGNORECASE,
        ),
    ),
    ("예산", re.compile(r"(예산|만\s*원|이하|비용|가격대)", re.IGNORECASE)),
    ("숙소", re.compile(r"(숙소|호텔|에어비앤비|리조트|펜션)", re.IGNORECASE)),
    ("교통", re.compile(r"(렌터카|항공권|비행기|신칸센|지하철|기차)", re.IGNORECASE)),
    (
        "일정",
        re.compile(
            r"(\d+월|\d+일|다음\s*주|이번\s*주|주말|내일|모레|오전\s*\d+시|오후\s*\d+시)",
            re.IGNORECASE,
        ),
    ),
    ("음식_선호", re.compile(r"(알레르기|해산물|매운|채식|라멘|맛집|식당)", re.IGNORECASE)),
    ("동행", re.compile(r"(아이|아기|가족|부모님|유모차|\d+인\s*가족)", re.IGNORECASE)),
)


@dataclass
class FinalizedEpisodeResult:
    episode: ConversationEpisode
    room: MemoryRoom
    analysis: AnalyzedContext
    handoffs: list[AgentHandoffEnvelope] = field(default_factory=list)
    new_facts: list[MemoryFact] = field(default_factory=list)
    continuity_action: ContinuityAction = ContinuityAction.NEW


def slugify_room_title(title: str) -> str:
    clean = re.sub(r"[^\w가-힣\s-]", "", title.strip().lower())
    clean = re.sub(r"[\s_]+", "-", clean).strip("-")
    return clean[:64] or f"room-{uuid.uuid4().hex[:8]}"


def infer_fact_key(text: str, kind: MemoryFactKind) -> str:
    if kind in (MemoryFactKind.DECISION, MemoryFactKind.PREFERENCE):
        for key, pattern in _FACT_KEY_RULES:
            if pattern.search(text):
                return key
    return ""


def extract_memory_facts_heuristic(
    *,
    room_id: str,
    episode: ConversationEpisode,
    analysis: AnalyzedContext,
) -> list[MemoryFact]:
    """Deterministic Korean extraction of atomic facts, decisions, preferences & open questions."""
    facts: list[MemoryFact] = []
    seen_contents: set[str] = set()
    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+|\n+", episode.combined_text.strip())
        if len(s.strip()) >= 6
    ]

    for sentence in sentences:
        kind: MemoryFactKind | None = None
        if _DECISION_CUE.search(sentence):
            kind = MemoryFactKind.DECISION
        elif _PREFERENCE_CUE.search(sentence):
            kind = MemoryFactKind.PREFERENCE
        elif _OPEN_QUESTION_CUE.search(sentence):
            kind = MemoryFactKind.OPEN_QUESTION

        if kind is None:
            continue
        content = sentence[:220]
        if content in seen_contents:
            continue
        seen_contents.add(content)
        facts.append(
            MemoryFact(
                fact_id=f"mf_{uuid.uuid4().hex[:12]}",
                room_id=room_id,
                episode_id=episode.episode_id,
                kind=kind,
                status=MemoryFactStatus.ACTIVE,
                content=content,
                fact_key=infer_fact_key(content, kind),
                source_excerpt=sentence[:160],
            )
        )

    for sched in analysis.schedule_items:
        content = f"일정: {sched.title}" + (f" ({sched.start_iso})" if sched.start_iso else "")
        if content not in seen_contents:
            seen_contents.add(content)
            facts.append(
                MemoryFact(
                    fact_id=f"mf_{uuid.uuid4().hex[:12]}",
                    room_id=room_id,
                    episode_id=episode.episode_id,
                    kind=MemoryFactKind.FACT,
                    status=MemoryFactStatus.ACTIVE,
                    content=content[:220],
                    fact_key="일정",
                    source_excerpt=sched.source_excerpt[:160],
                )
            )

    if not facts and analysis.summary.strip():
        facts.append(
            MemoryFact(
                fact_id=f"mf_{uuid.uuid4().hex[:12]}",
                room_id=room_id,
                episode_id=episode.episode_id,
                kind=MemoryFactKind.FACT,
                status=MemoryFactStatus.ACTIVE,
                content=analysis.summary.strip()[:220],
                fact_key="",
                source_excerpt=episode.combined_text[:160],
            )
        )

    return facts[:8]


class MemoryPalaceEngine:
    """Assembles fragmented VAD transcripts into topic-cohesive Episodes and living Memory Rooms."""

    def __init__(
        self,
        *,
        settings: SikiSettings,
        db: SikiDatabase,
        analysis_engine: AnalysisEngine,
        decision_gate: DecisionGate,
        polisher: TranscriptPolisher | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.analysis_engine = analysis_engine
        self.decision_gate = decision_gate
        self.polisher = polisher
        self._lock = asyncio.Lock()

    async def ingest_transcript(
        self,
        chunk: AudioChunk,
        transcript: Transcript,
        *,
        flush_now: bool = False,
    ) -> list[FinalizedEpisodeResult]:
        """Buffer a meaningful transcript into the active Episode, finalizing when silence/max window hits."""
        if (
            transcript.kind in (ConversationKind.BACKGROUND, ConversationKind.MEDIA)
            or not transcript.full_text.strip()
        ):
            return []

        async with self._lock:
            results: list[FinalizedEpisodeResult] = []
            now = utc_now()
            silence_limit = self.settings.episode_silence_seconds

            open_ep = self.db.get_latest_open_episode(chunk.session_id)
            # If the existing open episode is already separated by > silence_limit in capture time
            # (in either direction: retried chunks can arrive late), finalize it first before
            # starting a fresh open episode for the new chunk.
            if open_ep is not None and silence_limit > 0.0:
                gap_sec = max(
                    (chunk.started_at - open_ep.ended_at).total_seconds(),
                    (open_ep.started_at - chunk.ended_at).total_seconds(),
                )
                if gap_sec >= silence_limit:
                    results.extend(await self._finalize_episode_unlocked(open_ep.episode_id))
                    open_ep = None

            if open_ep is None:
                open_ep = ConversationEpisode(
                    episode_id=f"ep_{uuid.uuid4().hex[:12]}",
                    session_id=chunk.session_id,
                    status=EpisodeStatus.OPEN,
                    transcript_ids=[transcript.transcript_id],
                    combined_text=transcript.full_text.strip(),
                    has_self_speech=transcript.has_self_speech,
                    started_at=chunk.started_at,
                    ended_at=chunk.ended_at,
                    created_at=now,
                    updated_at=now,
                )
            else:
                tr_ids = list(open_ep.transcript_ids)
                if transcript.transcript_id not in tr_ids:
                    tr_ids.append(transcript.transcript_id)
                ordered_trs = self.db.get_transcripts_by_ids(tr_ids)
                combined = "\n".join(t.full_text.strip() for t in ordered_trs if t.full_text.strip())
                open_ep = open_ep.model_copy(
                    update={
                        "transcript_ids": tr_ids,
                        "combined_text": combined or transcript.full_text.strip(),
                        "has_self_speech": open_ep.has_self_speech or transcript.has_self_speech,
                        "started_at": min(open_ep.started_at, chunk.started_at),
                        "ended_at": max(open_ep.ended_at, chunk.ended_at),
                        "updated_at": now,
                    }
                )

            self.db.save_episode(open_ep)

            span_seconds = (open_ep.ended_at - open_ep.started_at).total_seconds()
            should_finalize = (
                flush_now
                or silence_limit <= 0.0
                or span_seconds >= self.settings.episode_max_duration_seconds
            )
            if should_finalize:
                results.extend(await self._finalize_episode_unlocked(open_ep.episode_id))
            return results

    async def flush_due_episodes(
        self,
        *,
        force: bool = False,
        now: datetime | None = None,
    ) -> list[FinalizedEpisodeResult]:
        """Finalize open episodes whose silence window or max duration has elapsed."""
        async with self._lock:
            ref_now = now or utc_now()
            silence_limit = self.settings.episode_silence_seconds
            max_span = self.settings.episode_max_duration_seconds
            results: list[FinalizedEpisodeResult] = []
            for ep in self.db.list_open_episodes():
                idle_seconds = (ref_now - ep.updated_at).total_seconds()
                span_seconds = (ep.ended_at - ep.started_at).total_seconds()
                if force or idle_seconds >= silence_limit or span_seconds >= max_span:
                    results.extend(await self._finalize_episode_unlocked(ep.episode_id))
            return results

    async def merge_episodes(
        self,
        source_episode_id: str,
        target_episode_id: str,
    ) -> FinalizedEpisodeResult | None:
        """Manually merge source_episode into target_episode and re-analyze/refresh Memory Palace."""
        if source_episode_id == target_episode_id:
            return None
        async with self._lock:
            src = self.db.get_episode(source_episode_id)
            dst = self.db.get_episode(target_episode_id)
            if not src or not dst:
                return None

            merged_tr_ids = list(dict.fromkeys([*dst.transcript_ids, *src.transcript_ids]))
            ordered_trs = self.db.get_transcripts_by_ids(merged_tr_ids)
            combined = "\n".join(t.full_text.strip() for t in ordered_trs if t.full_text.strip())
            now = utc_now()

            self.db.save_episode(
                src.model_copy(
                    update={
                        "status": EpisodeStatus.MERGED,
                        "continuity_action": ContinuityAction.CONTINUE,
                        "merged_into_episode_id": dst.episode_id,
                        "finalized_at": now,
                        "updated_at": now,
                    }
                )
            )
            updated_dst = dst.model_copy(
                update={
                    "transcript_ids": merged_tr_ids,
                    "combined_text": combined,
                    "has_self_speech": dst.has_self_speech or src.has_self_speech,
                    "started_at": min(dst.started_at, src.started_at),
                    "ended_at": max(dst.ended_at, src.ended_at),
                    "updated_at": now,
                }
            )
            self.db.save_episode(updated_dst)
            return await self._analyze_and_commit_episode(
                updated_dst,
                ordered_trs,
                continuity_action=ContinuityAction.CONTINUE,
            )

    def record_prep_result_to_palace(
        self,
        handoff: AgentHandoffEnvelope,
        result_summary: str,
    ) -> MemoryFact | None:
        """Close the bidirectional loop: store Duet/agent research results inside the linked MemoryRoom."""
        clean = result_summary.strip()
        if not clean:
            return None
        mem_ctx = handoff.structured_payload.get("memory_context")
        room_id = None
        episode_id = None
        if isinstance(mem_ctx, dict):
            room_id = mem_ctx.get("room_id")
            episode_id = mem_ctx.get("episode_id")
        if not room_id:
            room_id = handoff.structured_payload.get("room_id")
        if not room_id or not isinstance(room_id, str):
            return None
        room = self.db.get_memory_room(room_id)
        if not room:
            return None

        fact = MemoryFact(
            fact_id=f"mf_{uuid.uuid4().hex[:12]}",
            room_id=room.room_id,
            episode_id=episode_id if isinstance(episode_id, str) else None,
            kind=MemoryFactKind.PREP_RESULT,
            status=MemoryFactStatus.ACTIVE,
            content=clean[:600],
            fact_key="",
            source_excerpt=handoff.instruction[:160],
        )
        saved = self.db.save_memory_fact(fact)
        self.db.update_memory_room_fields(room.room_id)
        return saved

    def build_room_context_pack(
        self,
        room: MemoryRoom,
        *,
        episode: ConversationEpisode | None = None,
        continuity_action: ContinuityAction = ContinuityAction.NEW,
    ) -> dict[str, object]:
        """Build a concise structured Context Pack from a MemoryRoom for LLM analysis and Claude Duet."""
        facts = self.db.list_memory_facts(room_id=room.room_id, include_superseded=False, limit=20)
        active_facts = [
            f.content
            for f in facts
            if f.kind != MemoryFactKind.PREP_RESULT
        ][:6]
        prior_prep = [
            f.content
            for f in facts
            if f.kind == MemoryFactKind.PREP_RESULT
        ][:3]
        return {
            "room_id": room.room_id,
            "room_title": room.title,
            "room_domain": room.domain,
            "episode_id": episode.episode_id if episode else None,
            "continuity_action": continuity_action.value,
            "episode_summary": episode.summary if episode else "",
            "living_summary": room.living_summary,
            "active_facts": active_facts,
            "prior_prep_results": prior_prep,
        }

    # ------------------------------------------------------------------
    # Internal finalization pipeline (caller holds self._lock)
    # ------------------------------------------------------------------

    async def _finalize_episode_unlocked(
        self,
        episode_id: str,
        *,
        _split_depth: int = 0,
    ) -> list[FinalizedEpisodeResult]:
        ep = self.db.get_episode(episode_id)
        if ep is None or ep.status != EpisodeStatus.OPEN:
            return []

        transcripts = [
            t for t in self.db.get_transcripts_by_ids(ep.transcript_ids) if t.full_text.strip()
        ]
        if not transcripts:
            now = utc_now()
            self.db.save_episode(
                ep.model_copy(
                    update={"status": EpisodeStatus.MERGED, "finalized_at": now, "updated_at": now}
                )
            )
            return []

        prev_episode = self.db.get_latest_finalized_episode(
            within_minutes=self.settings.episode_continuity_window_minutes,
            before=ep.started_at,
            exclude_episode_id=ep.episode_id,
        )
        decision = await self.decision_gate.assess_continuity(prev_episode, transcripts)

        # 1) SPLIT mid-episode when user switched topics without pausing
        if (
            decision.action == ContinuityAction.SPLIT
            and decision.split_index is not None
            and 0 < decision.split_index < len(transcripts)
            and _split_depth < 4
        ):
            head_trs = transcripts[: decision.split_index]
            tail_trs = transcripts[decision.split_index :]
            head_start, head_end = self._span_for_transcripts(head_trs, ep.started_at, ep.ended_at)
            tail_start, tail_end = self._span_for_transcripts(tail_trs, head_end, ep.ended_at)
            now = utc_now()

            head_ep = ep.model_copy(
                update={
                    "transcript_ids": [t.transcript_id for t in head_trs],
                    "combined_text": "\n".join(t.full_text.strip() for t in head_trs),
                    "has_self_speech": any(t.has_self_speech for t in head_trs),
                    "started_at": head_start,
                    "ended_at": head_end,
                    "updated_at": now,
                }
            )
            self.db.save_episode(head_ep)

            tail_ep = ConversationEpisode(
                episode_id=f"ep_{uuid.uuid4().hex[:12]}",
                session_id=ep.session_id,
                status=EpisodeStatus.OPEN,
                transcript_ids=[t.transcript_id for t in tail_trs],
                combined_text="\n".join(t.full_text.strip() for t in tail_trs),
                has_self_speech=any(t.has_self_speech for t in tail_trs),
                started_at=tail_start,
                ended_at=tail_end,
                created_at=now,
                updated_at=now,
            )
            self.db.save_episode(tail_ep)

            out: list[FinalizedEpisodeResult] = []
            out.extend(
                await self._finalize_episode_unlocked(head_ep.episode_id, _split_depth=_split_depth + 1)
            )
            out.extend(
                await self._finalize_episode_unlocked(tail_ep.episode_id, _split_depth=_split_depth + 1)
            )
            return out

        # 2) CONTINUE: merge seamlessly into previous recent episode
        if decision.action == ContinuityAction.CONTINUE and prev_episode is not None:
            now = utc_now()
            merged_ids = list(
                dict.fromkeys([*prev_episode.transcript_ids, *[t.transcript_id for t in transcripts]])
            )
            merged_trs = self.db.get_transcripts_by_ids(merged_ids)
            combined = "\n".join(t.full_text.strip() for t in merged_trs if t.full_text.strip())

            self.db.save_episode(
                ep.model_copy(
                    update={
                        "status": EpisodeStatus.MERGED,
                        "continuity_action": ContinuityAction.CONTINUE,
                        "merged_into_episode_id": prev_episode.episode_id,
                        "finalized_at": now,
                        "updated_at": now,
                    }
                )
            )
            has_self = prev_episode.has_self_speech or any(t.has_self_speech for t in transcripts)
            target_ep = prev_episode.model_copy(
                update={
                    "transcript_ids": merged_ids,
                    "combined_text": combined,
                    "has_self_speech": has_self,
                    "ended_at": max(prev_episode.ended_at, ep.ended_at),
                    "updated_at": now,
                }
            )
            self.db.save_episode(target_ep)
            res = await self._analyze_and_commit_episode(
                target_ep,
                merged_trs,
                continuity_action=ContinuityAction.CONTINUE,
            )
            return [res]

        # 3) NEW standalone episode
        res = await self._analyze_and_commit_episode(
            ep,
            transcripts,
            continuity_action=ContinuityAction.NEW,
        )
        return [res]

    async def _analyze_and_commit_episode(
        self,
        episode: ConversationEpisode,
        transcripts: list[Transcript],
        *,
        continuity_action: ContinuityAction,
    ) -> FinalizedEpisodeResult:
        # 1) Pre-route against existing Memory Rooms BEFORE Stage 2 polish & analysis
        #    so returning topics (even days later) benefit from existing room memory!
        existing_room = self.db.get_memory_room(episode.room_id) if episode.room_id else None
        pre_route = None
        if existing_room is None:
            candidates = self.db.list_memory_rooms(limit=30)
            if candidates:
                pre_route = await self.decision_gate.route_topic(
                    episode_title=episode.title,
                    episode_summary=episode.combined_text[:200],
                    entities=episode.entities,
                    combined_text=episode.combined_text,
                    candidate_rooms=candidates,
                )
                if pre_route.matched_room_id:
                    existing_room = self.db.get_memory_room(pre_route.matched_room_id)

        mem_terms = self.db.list_speech_memory_terms(limit=50)
        entity_profiles: list[str] = []
        for t in mem_terms:
            meta = [p for p in (t.category, t.description) if p]
            if t.aliases:
                meta.append(f"별명: {', '.join(t.aliases[:4])}")
            if meta:
                entity_profiles.append(f"{t.term} ({' · '.join(meta)})")

        pre_context: dict[str, object] | None = (
            self.build_room_context_pack(existing_room, episode=episode, continuity_action=continuity_action)
            if existing_room
            else None
        )
        if entity_profiles:
            if pre_context is None:
                pre_context = {"personal_glossary": entity_profiles[:25]}
            else:
                pre_context["personal_glossary"] = entity_profiles[:25]

        # Speakly-style Stage 2 holistic polish (before & after context + room memory + glossary)
        polished_text = episode.combined_text
        if self.polisher is not None and self.settings.stt_polish_enabled:
            confusion_pairs = [
                (wrong, t.term)
                for t in mem_terms
                for wrong in t.confused_forms
                if wrong and t.term and wrong != t.term
            ]
            palace_vocab = [
                *[t.term for t in mem_terms],
                *[a for t in mem_terms for a in t.aliases if a],
            ]
            room_ctx_parts: list[str] = []
            if existing_room:
                palace_vocab.extend([existing_room.title, *existing_room.keywords])
                room_ctx_parts.append(f"{existing_room.title}: {existing_room.living_summary}")
                active_facts = pre_context.get("active_facts") if pre_context else None
                if isinstance(active_facts, list) and active_facts:
                    room_ctx_parts.append(
                        "기존 핵심 기억: " + " / ".join(str(x) for x in active_facts[:5])
                    )
            polished_text = await self.polisher.polish_episode(
                episode.combined_text,
                room_context="\n".join(room_ctx_parts),
                confusion_pairs=confusion_pairs,
                palace_terms=palace_vocab,
                entity_profiles=entity_profiles,
            )

        composite = self._build_composite_transcript(episode, transcripts)
        if polished_text.strip() and len({s.speaker_id for s in composite.segments}) <= 1:
            composite = composite.model_copy(update={"full_text": polished_text.strip()})

        analysis_out: AnalysisOutput = await self.analysis_engine.analyze(
            composite,
            memory_context=pre_context,
        )
        self.db.save_analysis(analysis_out.context)

        # Resolve or create target MemoryRoom
        room = existing_room
        if room is None:
            candidates = self.db.list_memory_rooms(limit=30)
            route = pre_route
            if route is None or (candidates and analysis_out.context.entities):
                route = await self.decision_gate.route_topic(
                    episode_title=analysis_out.episode_title or episode.title,
                    episode_summary=analysis_out.context.summary,
                    entities=analysis_out.context.entities,
                    combined_text=polished_text or episode.combined_text,
                    candidate_rooms=candidates,
                )
            if route and route.matched_room_id:
                room = self.db.get_memory_room(route.matched_room_id)
            if room is None:
                fallback_domain = infer_palace_domain(
                    polished_text or episode.combined_text,
                    analysis_out.context.entities,
                )
                room = self._create_new_room(
                    title=(
                        (route.suggested_room_title if route else "")
                        or analysis_out.episode_title
                        or "일반 메모"
                    ),
                    domain=(route.suggested_domain if route else "") or fallback_domain,
                    summary=analysis_out.context.summary,
                    keywords=self._merge_keywords(
                        [],
                        analysis_out.context.entities,
                        polished_text or episode.combined_text,
                    ),
                )

        # Finalize Episode record linked to MemoryRoom
        now = utc_now()
        ep_title = analysis_out.episode_title or episode.title or room.title
        finalized_ep = episode.model_copy(
            update={
                "status": EpisodeStatus.FINALIZED,
                "title": ep_title[:60],
                "topic_bucket": room.domain,
                "room_id": room.room_id,
                "continuity_action": continuity_action,
                "polished_text": polished_text.strip() or episode.combined_text,
                "summary": analysis_out.context.summary,
                "entities": analysis_out.context.entities,
                "schedule_items": analysis_out.context.schedule_items,
                "task_items": analysis_out.context.task_items,
                "finalized_at": now,
                "updated_at": now,
            }
        )
        self.db.save_episode(finalized_ep)

        # Extract & store MemoryFacts (with automatic fact_key superseding!)
        new_facts = self._store_facts_for_episode(room, finalized_ep, analysis_out)

        # Refresh MemoryRoom living summary, keywords, and episode counts
        room = self._refresh_room(room, finalized_ep, analysis_out)

        # Build full Context Pack (now including newly stored facts and room history)
        context_pack = self.build_room_context_pack(
            room,
            episode=finalized_ep,
            continuity_action=continuity_action,
        )

        # Deduplicate handoffs against previously saved handoffs (both CONTINUE merges & Fast Lane fires!)
        existing_handoffs = self._existing_handoffs_for_episode(finalized_ep.transcript_ids)
        existing_handoffs_for_ep = {
            (h.action_tier.value, h.source_excerpt.strip()) for h in existing_handoffs
        }
        fast_lane_excerpts = [
            (h.action_tier.value, h.source_excerpt.strip())
            for h in existing_handoffs
            if h.structured_payload.get("fast_lane") is True
        ]
        saved_handoffs: list[AgentHandoffEnvelope] = []
        for handoff in analysis_out.handoffs:
            excerpt_clean = handoff.source_excerpt.strip()
            dedup_key = (handoff.action_tier.value, excerpt_clean)
            if dedup_key in existing_handoffs_for_ep:
                continue
            # Also suppress episode-level duplicate if Fast Lane already emitted for this sentence
            if any(
                fl_tier == handoff.action_tier.value
                and fl_exc
                and (fl_exc in excerpt_clean or excerpt_clean in fl_exc)
                for fl_tier, fl_exc in fast_lane_excerpts
            ):
                continue
            payload = dict(handoff.structured_payload)
            handoff_topic = (
                room.domain
                if room.domain in {"travel", "work", "shopping", "life", "general"}
                else "general"
            )
            payload.setdefault("topic", handoff_topic)
            payload["memory_context"] = context_pack
            payload["room_id"] = room.room_id
            payload["episode_id"] = finalized_ep.episode_id
            enriched = handoff.model_copy(update={"structured_payload": payload})
            self.db.save_handoff(enriched)
            saved_handoffs.append(enriched)
            existing_handoffs_for_ep.add(dedup_key)

        return FinalizedEpisodeResult(
            episode=finalized_ep,
            room=room,
            analysis=analysis_out.context,
            handoffs=saved_handoffs,
            new_facts=new_facts,
            continuity_action=continuity_action,
        )

    def _store_facts_for_episode(
        self,
        room: MemoryRoom,
        episode: ConversationEpisode,
        analysis_out: AnalysisOutput,
    ) -> list[MemoryFact]:
        drafts: list[MemoryFact] = []
        valid_kinds = {k.value for k in MemoryFactKind}
        if analysis_out.facts:
            for item in analysis_out.facts:
                kind = MemoryFactKind(item.kind) if item.kind in valid_kinds else MemoryFactKind.FACT
                key = item.fact_key.strip() or infer_fact_key(item.content, kind)
                drafts.append(
                    MemoryFact(
                        fact_id=f"mf_{uuid.uuid4().hex[:12]}",
                        room_id=room.room_id,
                        episode_id=episode.episode_id,
                        kind=kind,
                        status=MemoryFactStatus.ACTIVE,
                        content=item.content[:260],
                        fact_key=key,
                        source_excerpt=item.source_excerpt[:160],
                    )
                )
        else:
            drafts = extract_memory_facts_heuristic(
                room_id=room.room_id,
                episode=episode,
                analysis=analysis_out.context,
            )

        saved: list[MemoryFact] = []
        for fact in drafts:
            saved.append(self.db.save_memory_fact(fact))
        return saved

    def _refresh_room(
        self,
        room: MemoryRoom,
        episode: ConversationEpisode,
        analysis_out: AnalysisOutput,
    ) -> MemoryRoom:
        active_facts = self.db.list_memory_facts(room_id=room.room_id, include_superseded=False, limit=12)
        non_prep_facts = [f.content for f in active_facts if f.kind != MemoryFactKind.PREP_RESULT]
        if non_prep_facts:
            living_summary = " / ".join(dict.fromkeys(non_prep_facts[:4]))[:480]
        else:
            living_summary = (analysis_out.context.summary or room.living_summary)[:480]

        merged_kw = self._merge_keywords(room.keywords, analysis_out.context.entities, episode.combined_text)
        episodes_in_room = self.db.list_episodes(
            room_id=room.room_id,
            status=EpisodeStatus.FINALIZED,
            limit=500,
        )
        updated_room = room.model_copy(
            update={
                "living_summary": living_summary,
                "keywords": merged_kw,
                "episode_count": len(episodes_in_room),
                "last_episode_id": episode.episode_id,
                "updated_at": utc_now(),
            }
        )
        return self.db.save_memory_room(updated_room)

    def _create_new_room(
        self,
        *,
        title: str,
        domain: str,
        summary: str,
        keywords: list[str],
    ) -> MemoryRoom:
        base_slug = slugify_room_title(title)
        slug = base_slug
        if self.db.get_memory_room_by_slug(slug) is not None:
            slug = f"{base_slug}-{uuid.uuid4().hex[:4]}"
        now = utc_now()
        room = MemoryRoom(
            room_id=f"rm_{uuid.uuid4().hex[:12]}",
            slug=slug,
            title=title.strip()[:50] or "일반 메모",
            domain=domain,
            living_summary=summary.strip()[:480],
            keywords=keywords,
            episode_count=0,
            last_episode_id=None,
            created_at=now,
            updated_at=now,
        )
        return self.db.save_memory_room(room)

    @staticmethod
    def _merge_keywords(existing: list[str], entities: list[str], text: str) -> list[str]:
        extracted = extract_salient_keywords(text, max_terms=10)
        combined = [*(e.strip() for e in entities if e.strip()), *extracted, *existing]
        return list(dict.fromkeys(combined))[:18]

    def _existing_handoffs_for_episode(self, transcript_ids: list[str]) -> list[AgentHandoffEnvelope]:
        if not transcript_ids:
            return []
        id_set = set(transcript_ids)
        return [h for h in self.db.list_handoffs(limit=200) if h.transcript_id in id_set]

    def _span_for_transcripts(
        self,
        transcripts: list[Transcript],
        default_start: datetime,
        default_end: datetime,
    ) -> tuple[datetime, datetime]:
        starts: list[datetime] = []
        ends: list[datetime] = []
        for tr in transcripts:
            chunk = self.db.get_chunk(tr.chunk_id)
            if chunk:
                starts.append(chunk.started_at)
                ends.append(chunk.ended_at)
        return (min(starts) if starts else default_start, max(ends) if ends else default_end)

    @staticmethod
    def _build_composite_transcript(
        episode: ConversationEpisode,
        transcripts: list[Transcript],
    ) -> Transcript:
        primary = transcripts[-1]
        combined_segments: list[TranscriptSegment] = []
        offset_ms = 0
        for tr in transcripts:
            if tr.segments:
                max_end = 0
                for seg in tr.segments:
                    combined_segments.append(
                        seg.model_copy(
                            update={
                                "start_ms": offset_ms + seg.start_ms,
                                "end_ms": offset_ms + max(seg.start_ms, seg.end_ms),
                            }
                        )
                    )
                    max_end = max(max_end, seg.end_ms)
                offset_ms += max(max_end, 1000) + 500
            elif tr.full_text.strip():
                combined_segments.append(
                    TranscriptSegment(
                        speaker_id="self" if tr.has_self_speech else "speaker_0",
                        is_self=tr.has_self_speech,
                        start_ms=offset_ms,
                        end_ms=offset_ms + 1000,
                        text=tr.full_text.strip(),
                    )
                )
                offset_ms += 1500

        distinct_speakers = {s.speaker_id for s in combined_segments if s.text.strip()}
        has_self = any(t.has_self_speech for t in transcripts)
        kind = (
            ConversationKind.MONOLOGUE
            if len(distinct_speakers) <= 1 and has_self
            else ConversationKind.CONVERSATION
        )
        return Transcript(
            transcript_id=primary.transcript_id,
            chunk_id=primary.chunk_id,
            session_id=episode.session_id,
            stt_engine=primary.stt_engine,
            language=primary.language,
            kind=kind,
            full_text="\n".join(t.full_text.strip() for t in transcripts if t.full_text.strip()),
            has_self_speech=has_self,
            segments=combined_segments,
            created_at=primary.created_at,
        )
