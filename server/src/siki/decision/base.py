"""Abstract DecisionGate contract shared by DefaultDecisionGate and future Jev System-1 gate."""

from __future__ import annotations

from abc import ABC, abstractmethod

from pydantic import BaseModel, Field

from siki.domain.models import ContinuityAction, ConversationEpisode, MemoryRoom, Transcript


class UtteranceDecision(BaseModel):
    """Fast-path System-1 decision for a single incoming utterance."""

    is_instant_curiosity: bool = False
    is_urgent_action: bool = False
    is_noise: bool = False
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""


class ContinuityDecision(BaseModel):
    """Decision on whether an open episode continues the previous episode, splits, or starts new."""

    action: ContinuityAction = ContinuityAction.NEW
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""
    split_index: int | None = None


class TopicRouteDecision(BaseModel):
    """Decision on which existing MemoryRoom an episode belongs to, or what new room to create."""

    matched_room_id: str | None = None
    suggested_room_title: str = ""
    suggested_domain: str = "general"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""


class DecisionGate(ABC):
    """Pluggable fast-decision interface for utterance triage, continuity, and topic routing.

    Designed so DefaultDecisionGate (LLM + Korean heuristic) and future JevDecisionGate
    (TypeSafe AI System One) are drop-in interchangeable without touching Episode or Memory Palace logic.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Identifier of this decision backend."""

    @abstractmethod
    async def assess_utterance(
        self,
        text: str,
        recent_utterances: list[str] | None = None,
    ) -> UtteranceDecision:
        """Classify whether a newly transcribed utterance needs immediate fast-lane attention."""

    @abstractmethod
    async def assess_continuity(
        self,
        previous_episode: ConversationEpisode | None,
        current_transcripts: list[Transcript],
    ) -> ContinuityDecision:
        """Determine whether transcripts continue the prior episode, split mid-way, or start new."""

    @abstractmethod
    async def route_topic(
        self,
        *,
        episode_title: str,
        episode_summary: str,
        entities: list[str],
        combined_text: str,
        candidate_rooms: list[MemoryRoom],
    ) -> TopicRouteDecision:
        """Assign a finalized episode to an existing MemoryRoom or propose a new room title & domain."""
