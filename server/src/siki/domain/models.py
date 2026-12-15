"""Canonical domain data contracts for Siki (AGENTS.md Section 6)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


class DeviceType(StrEnum):
    ANDROID_PHONE = "android_phone"
    WEAR_OS = "wear_os"
    SMART_GLASSES = "smart_glasses"
    IOS_PHONE = "ios_phone"


class ChunkStatus(StrEnum):
    STORED = "stored"
    PROCESSING = "processing"
    TRANSCRIBED = "transcribed"
    FAILED = "failed"
    EXPIRED_AUDIO = "expired_audio"


class ConversationKind(StrEnum):
    CONVERSATION = "conversation"
    MONOLOGUE = "monologue"
    MEDIA = "media"
    BACKGROUND = "background"


class AnalysisMode(StrEnum):
    LOCAL_LLM = "local_llm"
    BYOK_API = "byok_api"
    CLI_PLUGIN = "cli_plugin"
    PASSTHROUGH = "passthrough"


class SensitivityLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ActionTier(StrEnum):
    RECORD = "record"
    PROACTIVE_PREP = "proactive_prep"
    COMMIT_ACTION = "commit_action"


class ApprovalState(StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class DeliveryStatus(StrEnum):
    READY = "ready"
    CLAIMED = "claimed"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TargetAgent(StrEnum):
    CLAUDE_DUET = "claude_duet"
    DOT = "dot"
    GROK_BOT = "grok_bot"
    PICKLE = "pickle"
    ANY = "any"


class EpisodeStatus(StrEnum):
    OPEN = "open"
    FINALIZED = "finalized"
    MERGED = "merged"


class ContinuityAction(StrEnum):
    CONTINUE = "continue"
    NEW = "new"
    SPLIT = "split"


class MemoryFactKind(StrEnum):
    FACT = "fact"
    DECISION = "decision"
    PREFERENCE = "preference"
    OPEN_QUESTION = "open_question"
    PREP_RESULT = "prep_result"


class MemoryFactStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    RESOLVED = "resolved"


class AudioChunk(BaseModel):
    chunk_id: str
    client_chunk_id: str | None = None
    session_id: str
    device_type: DeviceType = DeviceType.ANDROID_PHONE
    started_at: datetime
    ended_at: datetime
    duration_seconds: float = Field(ge=0.0)
    mime_type: str = "audio/wav"
    audio_path: str | None = None
    sha256: str
    byte_size: int = Field(ge=0)
    status: ChunkStatus = ChunkStatus.STORED
    error_message: str | None = None
    expires_at: datetime
    created_at: datetime = Field(default_factory=utc_now)


class TranscriptSegment(BaseModel):
    speaker_id: str = "speaker_0"
    is_self: bool = False
    self_confidence: float = 0.0
    best_distance: float | None = None
    runner_up_distance: float | None = None
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str
    confidence: float = 0.0


class Transcript(BaseModel):
    transcript_id: str
    chunk_id: str
    session_id: str
    stt_engine: str
    language: str = "ko-KR"
    kind: ConversationKind = ConversationKind.CONVERSATION
    full_text: str
    has_self_speech: bool = False
    segments: list[TranscriptSegment] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class ScheduleItem(BaseModel):
    title: str
    start_iso: str | None = None
    end_iso: str | None = None
    location: str | None = None
    participants: list[str] = Field(default_factory=list)
    is_external_invite: bool = False
    source_excerpt: str = ""


class TaskItem(BaseModel):
    title: str
    due_iso: str | None = None
    notes: str = ""
    completed: bool = False
    source_excerpt: str = ""


class AnalyzedContext(BaseModel):
    analysis_id: str
    transcript_id: str
    analysis_mode: AnalysisMode
    summary: str
    entities: list[str] = Field(default_factory=list)
    schedule_items: list[ScheduleItem] = Field(default_factory=list)
    task_items: list[TaskItem] = Field(default_factory=list)
    sensitivity_level: SensitivityLevel = SensitivityLevel.LOW
    created_at: datetime = Field(default_factory=utc_now)


class AgentHandoffEnvelope(BaseModel):
    handoff_id: str
    transcript_id: str
    target_agent: TargetAgent = TargetAgent.ANY
    action_tier: ActionTier
    execution_allowed: bool
    requires_approval: bool
    approval_state: ApprovalState
    instruction: str
    structured_payload: dict[str, Any] = Field(default_factory=dict)
    source_excerpt: str = ""
    delivery_status: DeliveryStatus = DeliveryStatus.READY
    result_summary: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class VoiceProfile(BaseModel):
    profile_id: str
    label: str = "self"
    is_self: bool = True
    sample_duration_seconds: float
    embedding: list[float]
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class SpeechMemoryTerm(BaseModel):
    term: str
    category: str = ""
    description: str = ""
    aliases: list[str] = Field(default_factory=list)
    confused_forms: list[str] = Field(default_factory=list)
    weight: float = Field(default=1.0, ge=0.0)
    correction_count: int = Field(default=0, ge=0)
    source: str = "correction"
    last_seen_at: datetime = Field(default_factory=utc_now)


class TranscriptCorrection(BaseModel):
    correction_id: str
    transcript_id: str
    chunk_id: str
    original_text: str
    corrected_text: str
    diff_pairs: list[dict[str, str]] = Field(default_factory=list)
    is_self_confirmed: bool | None = None
    created_at: datetime = Field(default_factory=utc_now)


class ConversationEpisode(BaseModel):
    """A cohesive topic-bounded conversation assembled from one or more VAD transcripts."""

    episode_id: str
    session_id: str
    status: EpisodeStatus = EpisodeStatus.OPEN
    title: str = ""
    topic_bucket: str = "general"
    room_id: str | None = None
    continuity_action: ContinuityAction | None = None
    merged_into_episode_id: str | None = None
    transcript_ids: list[str] = Field(default_factory=list)
    combined_text: str = ""
    polished_text: str = ""
    summary: str = ""
    entities: list[str] = Field(default_factory=list)
    schedule_items: list[ScheduleItem] = Field(default_factory=list)
    task_items: list[TaskItem] = Field(default_factory=list)
    has_self_speech: bool = False
    started_at: datetime = Field(default_factory=utc_now)
    ended_at: datetime = Field(default_factory=utc_now)
    finalized_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class MemoryRoom(BaseModel):
    """A living topic room in the user's Memory Palace accumulating structured knowledge over time."""

    room_id: str
    slug: str
    title: str
    domain: str = "general"
    living_summary: str = ""
    keywords: list[str] = Field(default_factory=list)
    episode_count: int = 0
    last_episode_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class MemoryFact(BaseModel):
    """An atomic fact, decision, preference, open question, or prep result linked to a MemoryRoom."""

    fact_id: str
    room_id: str
    episode_id: str | None = None
    kind: MemoryFactKind = MemoryFactKind.FACT
    status: MemoryFactStatus = MemoryFactStatus.ACTIVE
    content: str
    fact_key: str = ""
    superseded_by: str | None = None
    source_excerpt: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
