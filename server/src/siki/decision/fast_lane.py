"""Real-time System-1 Fast Lane for instant curiosity lookups and urgent Tier-3 triggers."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from siki.analysis.engine import build_handoff_envelope, infer_handoff_topic
from siki.config import SikiSettings
from siki.decision.base import DecisionGate, UtteranceDecision
from siki.domain.models import (
    ActionTier,
    AgentHandoffEnvelope,
    AudioChunk,
    ConversationKind,
    TargetAgent,
    Transcript,
    utc_now,
)
from siki.storage.database import SikiDatabase

logger = logging.getLogger(__name__)


@dataclass
class FastLaneResult:
    decision: UtteranceDecision
    handoff: AgentHandoffEnvelope | None = None
    skipped_reason: str | None = None


class FastLaneService:
    """Evaluates each newly transcribed utterance in sub-second latency without waiting for silence.

    - Instant curiosity (e.g., '메구미가 한국어로 뭐지?', '거기 몇 시까지지?'):
      Immediately emits a Tier 2 `proactive_prep` handoff (`execution_allowed=False`) enriched with
      the last 3~4 utterances from the active episode and pushes straight to Claude Duet.
    - Urgent commit action (e.g., '지금 강남역 식당 예약해줘') while Episode buffering is active:
      Immediately creates a Tier 3 `commit_action` (`approval_state=PENDING`, `execution_allowed=False`)
      so the user gets the one-tap Android approval notification without waiting 75 seconds.
    """

    def __init__(
        self,
        *,
        settings: SikiSettings,
        db: SikiDatabase,
        decision_gate: DecisionGate,
    ) -> None:
        self.settings = settings
        self.db = db
        self.decision_gate = decision_gate
        # Keyed by normalized utterance text -> monotonic timestamp of last fast-lane fire
        self._recent_fires: dict[str, float] = {}

    def _collect_recent_context(self, chunk: AudioChunk, current_transcript: Transcript) -> list[str]:
        limit = self.settings.fast_lane_context_utterances
        if limit <= 0:
            return []
        open_ep = self.db.get_latest_open_episode(chunk.session_id)
        if open_ep is None or not open_ep.transcript_ids:
            return []
        prior_ids = [tid for tid in open_ep.transcript_ids if tid != current_transcript.transcript_id]
        if not prior_ids:
            return []
        prior_trs = self.db.get_transcripts_by_ids(prior_ids[-limit:])
        return [t.full_text.strip() for t in prior_trs if t.full_text.strip()][-limit:]

    def _is_in_cooldown(self, text: str) -> bool:
        cooldown = self.settings.fast_lane_cooldown_seconds
        if cooldown <= 0:
            return False
        now_mono = time.monotonic()
        # Prune stale entries
        stale = [k for k, ts in self._recent_fires.items() if now_mono - ts >= cooldown]
        for k in stale:
            self._recent_fires.pop(k, None)

        norm = " ".join(text.strip().lower().split())
        if norm in self._recent_fires:
            return True
        self._recent_fires[norm] = now_mono
        return False

    async def evaluate_and_emit(
        self,
        chunk: AudioChunk,
        transcript: Transcript,
    ) -> FastLaneResult:
        if not self.settings.fast_lane_enabled:
            return FastLaneResult(
                decision=UtteranceDecision(reason="fast_lane_disabled"),
                skipped_reason="fast_lane_disabled",
            )
        clean = transcript.full_text.strip()
        if (
            transcript.kind in (ConversationKind.BACKGROUND, ConversationKind.MEDIA)
            or not clean
        ):
            return FastLaneResult(
                decision=UtteranceDecision(is_noise=True, reason="background_or_empty"),
                skipped_reason="background_or_empty",
            )

        max_age = self.settings.fast_lane_max_age_seconds
        if max_age > 0 and (utc_now() - chunk.ended_at).total_seconds() > max_age:
            return FastLaneResult(
                decision=UtteranceDecision(reason="stale_capture"),
                skipped_reason="stale_capture",
            )

        recent_context = self._collect_recent_context(chunk, transcript)
        decision = await self.decision_gate.assess_utterance(clean, recent_context)

        if decision.is_noise:
            return FastLaneResult(decision=decision, skipped_reason="noise")

        # 1) Urgent Tier 3 action during buffered episode -> create PENDING approval immediately
        if decision.is_urgent_action and self.settings.episode_silence_seconds > 0.0:
            if self._is_in_cooldown(f"urgent:{clean}"):
                return FastLaneResult(decision=decision, skipped_reason="cooldown")
            is_pickle = any(k in clean for k in ("예약", "주문", "전화", "결제"))
            target = TargetAgent.PICKLE if is_pickle else TargetAgent.CLAUDE_DUET
            handoff = build_handoff_envelope(
                transcript_id=transcript.transcript_id,
                action_tier=ActionTier.COMMIT_ACTION,
                target_agent=target,
                instruction=clean,
                source_excerpt=clean,
                structured_payload={
                    "fast_lane": True,
                    "fast_lane_kind": "urgent_action",
                    "fast_lane_confidence": decision.confidence,
                    "decision_backend": self.decision_gate.name,
                    "recent_context": recent_context,
                    "topic": infer_handoff_topic(clean),
                },
            )
            saved = self.db.save_handoff(handoff)
            return FastLaneResult(decision=decision, handoff=saved)

        # 2) Instant curiosity lookup -> immediate Tier 2 (read-only) push straight to Claude Duet!
        if decision.is_instant_curiosity:
            if self._is_in_cooldown(f"curiosity:{clean}"):
                return FastLaneResult(decision=decision, skipped_reason="cooldown")
            topic = infer_handoff_topic(" ".join(recent_context), clean)
            handoff = build_handoff_envelope(
                transcript_id=transcript.transcript_id,
                action_tier=ActionTier.PROACTIVE_PREP,
                target_agent=TargetAgent.CLAUDE_DUET,
                instruction=f"즉석 궁금증에 대해 핵심 답변을 간결하게 바로 알려 주세요: {clean}",
                source_excerpt=clean,
                structured_payload={
                    "fast_lane": True,
                    "fast_lane_kind": "instant_curiosity",
                    "fast_lane_confidence": decision.confidence,
                    "decision_backend": self.decision_gate.name,
                    "recent_context": recent_context,
                    "topic": topic,
                    "mode": "instant_answer_only",
                },
            )
            saved = self.db.save_handoff(handoff)
            logger.info(
                "Fast Lane instant curiosity triggered (%s, conf=%.2f): %s",
                self.decision_gate.name,
                decision.confidence,
                clean[:80],
            )
            return FastLaneResult(decision=decision, handoff=saved)

        return FastLaneResult(decision=decision, skipped_reason="no_fast_lane_trigger")
