"""SQLite WAL durable storage for Siki."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from siki.domain.models import (
    ActionTier,
    AgentHandoffEnvelope,
    AnalysisMode,
    AnalyzedContext,
    ApprovalState,
    AudioChunk,
    ChunkStatus,
    ContinuityAction,
    ConversationEpisode,
    ConversationKind,
    DeliveryStatus,
    DeviceType,
    EpisodeStatus,
    MemoryFact,
    MemoryFactKind,
    MemoryFactStatus,
    MemoryRoom,
    ScheduleItem,
    SensitivityLevel,
    SpeechMemoryTerm,
    TargetAgent,
    TaskItem,
    Transcript,
    TranscriptCorrection,
    TranscriptSegment,
    VoiceProfile,
    utc_now,
)


def _dt_to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat()


def _iso_to_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


class SikiDatabase:
    """Thread-safe SQLite WAL repository."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS audio_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    client_chunk_id TEXT UNIQUE,
                    session_id TEXT NOT NULL,
                    device_type TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    duration_seconds REAL NOT NULL,
                    mime_type TEXT NOT NULL,
                    audio_path TEXT,
                    sha256 TEXT NOT NULL,
                    byte_size INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chunks_created_at ON audio_chunks(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_chunks_expires_at ON audio_chunks(expires_at);
                CREATE INDEX IF NOT EXISTS idx_chunks_status ON audio_chunks(status);

                CREATE TABLE IF NOT EXISTS transcripts (
                    transcript_id TEXT PRIMARY KEY,
                    chunk_id TEXT NOT NULL UNIQUE,
                    session_id TEXT NOT NULL,
                    stt_engine TEXT NOT NULL,
                    language TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    full_text TEXT NOT NULL,
                    has_self_speech INTEGER NOT NULL,
                    segments_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (chunk_id) REFERENCES audio_chunks(chunk_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_transcripts_created_at ON transcripts(created_at DESC);

                CREATE TABLE IF NOT EXISTS analyses (
                    analysis_id TEXT PRIMARY KEY,
                    transcript_id TEXT NOT NULL UNIQUE,
                    analysis_mode TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    entities_json TEXT NOT NULL,
                    schedule_items_json TEXT NOT NULL,
                    task_items_json TEXT NOT NULL,
                    sensitivity_level TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (transcript_id) REFERENCES transcripts(transcript_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS handoffs (
                    handoff_id TEXT PRIMARY KEY,
                    transcript_id TEXT NOT NULL,
                    target_agent TEXT NOT NULL,
                    action_tier TEXT NOT NULL,
                    execution_allowed INTEGER NOT NULL,
                    requires_approval INTEGER NOT NULL,
                    approval_state TEXT NOT NULL,
                    instruction TEXT NOT NULL,
                    structured_payload_json TEXT NOT NULL,
                    source_excerpt TEXT NOT NULL,
                    delivery_status TEXT NOT NULL,
                    result_summary TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (transcript_id) REFERENCES transcripts(transcript_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_handoffs_tier_state
                    ON handoffs(action_tier, approval_state, delivery_status);

                CREATE TABLE IF NOT EXISTS voice_profiles (
                    profile_id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    is_self INTEGER NOT NULL,
                    sample_duration_seconds REAL NOT NULL,
                    embedding_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS speech_memory_terms (
                    term TEXT PRIMARY KEY,
                    confused_forms_json TEXT NOT NULL,
                    weight REAL NOT NULL,
                    correction_count INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_speech_memory_weight
                    ON speech_memory_terms(weight DESC, last_seen_at DESC);

                CREATE TABLE IF NOT EXISTS transcript_corrections (
                    correction_id TEXT PRIMARY KEY,
                    transcript_id TEXT NOT NULL,
                    chunk_id TEXT NOT NULL,
                    original_text TEXT NOT NULL,
                    corrected_text TEXT NOT NULL,
                    diff_pairs_json TEXT NOT NULL,
                    is_self_confirmed INTEGER,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (transcript_id) REFERENCES transcripts(transcript_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_corrections_created_at
                    ON transcript_corrections(created_at DESC);

                CREATE TABLE IF NOT EXISTS memory_rooms (
                    room_id TEXT PRIMARY KEY,
                    slug TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    living_summary TEXT NOT NULL,
                    keywords_json TEXT NOT NULL,
                    episode_count INTEGER NOT NULL DEFAULT 0,
                    last_episode_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_memory_rooms_updated_at
                    ON memory_rooms(updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_memory_rooms_domain
                    ON memory_rooms(domain, updated_at DESC);

                CREATE TABLE IF NOT EXISTS episodes (
                    episode_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    title TEXT NOT NULL,
                    topic_bucket TEXT NOT NULL,
                    room_id TEXT,
                    continuity_action TEXT,
                    merged_into_episode_id TEXT,
                    transcript_ids_json TEXT NOT NULL,
                    combined_text TEXT NOT NULL,
                    polished_text TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL,
                    entities_json TEXT NOT NULL,
                    schedule_items_json TEXT NOT NULL,
                    task_items_json TEXT NOT NULL,
                    has_self_speech INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    finalized_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (room_id) REFERENCES memory_rooms(room_id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_episodes_status_updated
                    ON episodes(status, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_episodes_ended_at
                    ON episodes(ended_at DESC);
                CREATE INDEX IF NOT EXISTS idx_episodes_room_id
                    ON episodes(room_id, ended_at DESC);

                CREATE TABLE IF NOT EXISTS memory_facts (
                    fact_id TEXT PRIMARY KEY,
                    room_id TEXT NOT NULL,
                    episode_id TEXT,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    content TEXT NOT NULL,
                    fact_key TEXT NOT NULL,
                    superseded_by TEXT,
                    source_excerpt TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (room_id) REFERENCES memory_rooms(room_id) ON DELETE CASCADE,
                    FOREIGN KEY (episode_id) REFERENCES episodes(episode_id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_memory_facts_room_status
                    ON memory_facts(room_id, status, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_memory_facts_episode
                    ON memory_facts(episode_id);
                """
            )
            ep_cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(episodes)").fetchall()
            }
            if "polished_text" not in ep_cols:
                self._conn.execute(
                    "ALTER TABLE episodes ADD COLUMN polished_text TEXT NOT NULL DEFAULT ''"
                )
            term_cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(speech_memory_terms)").fetchall()
            }
            if "category" not in term_cols:
                self._conn.execute(
                    "ALTER TABLE speech_memory_terms ADD COLUMN category TEXT NOT NULL DEFAULT ''"
                )
            if "description" not in term_cols:
                self._conn.execute(
                    "ALTER TABLE speech_memory_terms ADD COLUMN description TEXT NOT NULL DEFAULT ''"
                )
            if "aliases_json" not in term_cols:
                self._conn.execute(
                    "ALTER TABLE speech_memory_terms ADD COLUMN aliases_json TEXT NOT NULL DEFAULT '[]'"
                )
            self._conn.commit()

    # ------------------------------------------------------------------
    # Audio Chunks (Capture Durability Layer)
    # ------------------------------------------------------------------

    def get_chunk_by_client_id(self, client_chunk_id: str) -> AudioChunk | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM audio_chunks WHERE client_chunk_id = ?",
                (client_chunk_id,),
            ).fetchone()
            return self._row_to_chunk(row) if row else None

    def get_chunk(self, chunk_id: str) -> AudioChunk | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM audio_chunks WHERE chunk_id = ?",
                (chunk_id,),
            ).fetchone()
            return self._row_to_chunk(row) if row else None

    def save_chunk(self, chunk: AudioChunk) -> AudioChunk:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO audio_chunks (
                    chunk_id, client_chunk_id, session_id, device_type,
                    started_at, ended_at, duration_seconds, mime_type,
                    audio_path, sha256, byte_size, status, error_message,
                    expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk.chunk_id,
                    chunk.client_chunk_id,
                    chunk.session_id,
                    chunk.device_type.value,
                    _dt_to_iso(chunk.started_at),
                    _dt_to_iso(chunk.ended_at),
                    chunk.duration_seconds,
                    chunk.mime_type,
                    chunk.audio_path,
                    chunk.sha256,
                    chunk.byte_size,
                    chunk.status.value,
                    chunk.error_message,
                    _dt_to_iso(chunk.expires_at),
                    _dt_to_iso(chunk.created_at),
                ),
            )
            self._conn.commit()
            return chunk

    def update_chunk_status(
        self,
        chunk_id: str,
        status: ChunkStatus,
        error_message: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE audio_chunks SET status = ?, error_message = ? WHERE chunk_id = ?",
                (status.value, error_message, chunk_id),
            )
            self._conn.commit()

    def list_pending_chunks(self) -> list[AudioChunk]:
        """Chunks that still have audio but no transcript, in capture order."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM audio_chunks
                WHERE status IN (?, ?, ?) AND audio_path IS NOT NULL
                ORDER BY started_at ASC
                """,
                (ChunkStatus.STORED.value, ChunkStatus.PROCESSING.value, ChunkStatus.FAILED.value),
            ).fetchall()
            return [self._row_to_chunk(r) for r in rows]

    def expire_old_audio_paths(self, now: datetime | None = None) -> list[str]:
        """Clear audio_path for chunks whose retention window elapsed, preserving transcripts."""
        cutoff = _dt_to_iso(now or utc_now())
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT chunk_id, audio_path FROM audio_chunks
                WHERE audio_path IS NOT NULL AND expires_at <= ?
                """,
                (cutoff,),
            ).fetchall()
            paths = [r["audio_path"] for r in rows if r["audio_path"]]
            if rows:
                ids = [(r["chunk_id"],) for r in rows]
                self._conn.executemany(
                    """
                    UPDATE audio_chunks
                    SET audio_path = NULL,
                        status = CASE WHEN status = 'stored' THEN 'expired_audio' ELSE status END
                    WHERE chunk_id = ?
                    """,
                    ids,
                )
                self._conn.commit()
            return paths

    def forget_recent(self, minutes: int, now: datetime | None = None) -> tuple[int, list[str]]:
        """Privacy Forget Window: delete chunks, transcripts, episodes & facts from last N minutes."""
        cutoff_dt = (now or utc_now()) - timedelta(minutes=minutes)
        cutoff = _dt_to_iso(cutoff_dt)
        with self._lock:
            rows = self._conn.execute(
                "SELECT chunk_id, audio_path FROM audio_chunks WHERE started_at >= ? OR created_at >= ?",
                (cutoff, cutoff),
            ).fetchall()
            paths = [r["audio_path"] for r in rows if r["audio_path"]]
            if rows:
                chunk_ids = [r["chunk_id"] for r in rows]
                placeholders = ",".join("?" for _ in chunk_ids)
                tr_rows = self._conn.execute(
                    f"SELECT transcript_id FROM transcripts WHERE chunk_id IN ({placeholders})",
                    chunk_ids,
                ).fetchall()
                forgotten_tr_ids = {r["transcript_id"] for r in tr_rows}

                # Clean episodes and memory facts derived from forgotten transcripts
                if forgotten_tr_ids:
                    ep_rows = self._conn.execute(
                        "SELECT episode_id, transcript_ids_json, room_id FROM episodes"
                    ).fetchall()
                    affected_rooms: set[str] = set()
                    for ep_row in ep_rows:
                        tr_ids = list(json.loads(ep_row["transcript_ids_json"]))
                        if not any(tid in forgotten_tr_ids for tid in tr_ids):
                            continue
                        remaining = [tid for tid in tr_ids if tid not in forgotten_tr_ids]
                        ep_id = ep_row["episode_id"]
                        if ep_row["room_id"]:
                            affected_rooms.add(ep_row["room_id"])
                        if not remaining:
                            self._conn.execute("DELETE FROM memory_facts WHERE episode_id = ?", (ep_id,))
                            self._conn.execute("DELETE FROM episodes WHERE episode_id = ?", (ep_id,))
                        else:
                            self._conn.execute(
                                (
                                    "UPDATE episodes SET transcript_ids_json = ?, updated_at = ? "
                                    "WHERE episode_id = ?"
                                ),
                                (json.dumps(remaining, ensure_ascii=False), _dt_to_iso(utc_now()), ep_id),
                            )
                    for room_id in affected_rooms:
                        self._recompute_room_episode_count(room_id)

                ids = [(cid,) for cid in chunk_ids]
                self._conn.executemany("DELETE FROM audio_chunks WHERE chunk_id = ?", ids)
                self._conn.commit()
            return len(rows), paths

    # ------------------------------------------------------------------
    # Transcripts & Analyses
    # ------------------------------------------------------------------

    def save_transcript(self, transcript: Transcript) -> Transcript:
        with self._lock:
            existing = self._conn.execute(
                "SELECT transcript_id FROM transcripts WHERE chunk_id = ?",
                (transcript.chunk_id,),
            ).fetchone()
            final_id = existing["transcript_id"] if existing else transcript.transcript_id
            self._conn.execute(
                """
                INSERT INTO transcripts (
                    transcript_id, chunk_id, session_id, stt_engine,
                    language, kind, full_text, has_self_speech,
                    segments_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chunk_id) DO UPDATE SET
                    stt_engine = excluded.stt_engine,
                    language = excluded.language,
                    kind = excluded.kind,
                    full_text = excluded.full_text,
                    has_self_speech = excluded.has_self_speech,
                    segments_json = excluded.segments_json
                """,
                (
                    final_id,
                    transcript.chunk_id,
                    transcript.session_id,
                    transcript.stt_engine,
                    transcript.language,
                    transcript.kind.value,
                    transcript.full_text,
                    1 if transcript.has_self_speech else 0,
                    json.dumps([s.model_dump() for s in transcript.segments], ensure_ascii=False),
                    _dt_to_iso(transcript.created_at),
                ),
            )
            self._conn.commit()
            return self.get_transcript(final_id) or transcript

    def list_transcripts(
        self,
        *,
        limit: int = 20,
        self_only: bool = False,
        exclude_media: bool = True,
        query: str | None = None,
    ) -> list[Transcript]:
        clauses: list[str] = []
        params: list[object] = []
        if self_only:
            clauses.append("has_self_speech = 1")
        if exclude_media:
            clauses.append("kind NOT IN ('media', 'background')")
        if query:
            clauses.append("full_text LIKE ?")
            params.append(f"%{query}%")

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM transcripts {where} ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_transcript(r) for r in rows]

    def get_transcript(self, transcript_id: str) -> Transcript | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM transcripts WHERE transcript_id = ?",
                (transcript_id,),
            ).fetchone()
            return self._row_to_transcript(row) if row else None

    def save_analysis(self, analysis: AnalyzedContext) -> AnalyzedContext:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO analyses (
                    analysis_id, transcript_id, analysis_mode, summary,
                    entities_json, schedule_items_json, task_items_json,
                    sensitivity_level, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    analysis.analysis_id,
                    analysis.transcript_id,
                    analysis.analysis_mode.value,
                    analysis.summary,
                    json.dumps(analysis.entities, ensure_ascii=False),
                    json.dumps([s.model_dump() for s in analysis.schedule_items], ensure_ascii=False),
                    json.dumps([t.model_dump() for t in analysis.task_items], ensure_ascii=False),
                    analysis.sensitivity_level.value,
                    _dt_to_iso(analysis.created_at),
                ),
            )
            self._conn.commit()
            return analysis

    def get_analysis_for_transcript(self, transcript_id: str) -> AnalyzedContext | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM analyses WHERE transcript_id = ?",
                (transcript_id,),
            ).fetchone()
            return self._row_to_analysis(row) if row else None

    # ------------------------------------------------------------------
    # 3-Tier Agent Handoffs
    # ------------------------------------------------------------------

    def save_handoff(self, handoff: AgentHandoffEnvelope) -> AgentHandoffEnvelope:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO handoffs (
                    handoff_id, transcript_id, target_agent, action_tier,
                    execution_allowed, requires_approval, approval_state,
                    instruction, structured_payload_json, source_excerpt,
                    delivery_status, result_summary, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    handoff.handoff_id,
                    handoff.transcript_id,
                    handoff.target_agent.value,
                    handoff.action_tier.value,
                    1 if handoff.execution_allowed else 0,
                    1 if handoff.requires_approval else 0,
                    handoff.approval_state.value,
                    handoff.instruction,
                    json.dumps(handoff.structured_payload, ensure_ascii=False),
                    handoff.source_excerpt,
                    handoff.delivery_status.value,
                    handoff.result_summary,
                    _dt_to_iso(handoff.created_at),
                    _dt_to_iso(handoff.updated_at),
                ),
            )
            self._conn.commit()
            return handoff

    def get_handoff(self, handoff_id: str) -> AgentHandoffEnvelope | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM handoffs WHERE handoff_id = ?",
                (handoff_id,),
            ).fetchone()
            return self._row_to_handoff(row) if row else None

    def list_handoffs(
        self,
        *,
        action_tier: ActionTier | None = None,
        approval_state: ApprovalState | None = None,
        delivery_status: DeliveryStatus | None = None,
        target_agent: TargetAgent | None = None,
        limit: int = 50,
    ) -> list[AgentHandoffEnvelope]:
        clauses: list[str] = []
        params: list[object] = []
        if action_tier is not None:
            clauses.append("action_tier = ?")
            params.append(action_tier.value)
        if approval_state is not None:
            clauses.append("approval_state = ?")
            params.append(approval_state.value)
        if delivery_status is not None:
            clauses.append("delivery_status = ?")
            params.append(delivery_status.value)
        if target_agent is not None:
            clauses.append("(target_agent = ? OR target_agent = 'any')")
            params.append(target_agent.value)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM handoffs {where} ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_handoff(r) for r in rows]

    def update_handoff_approval(
        self,
        handoff_id: str,
        approval_state: ApprovalState,
    ) -> AgentHandoffEnvelope | None:
        now_iso = _dt_to_iso(utc_now())
        with self._lock:
            existing = self.get_handoff(handoff_id)
            if not existing:
                return None
            execution_allowed = existing.execution_allowed
            delivery_status = existing.delivery_status
            if approval_state == ApprovalState.APPROVED:
                execution_allowed = True
                delivery_status = DeliveryStatus.READY
            elif approval_state == ApprovalState.REJECTED:
                execution_allowed = False
                delivery_status = DeliveryStatus.CANCELLED

            self._conn.execute(
                """
                UPDATE handoffs
                SET approval_state = ?, execution_allowed = ?, delivery_status = ?, updated_at = ?
                WHERE handoff_id = ?
                """,
                (
                    approval_state.value,
                    1 if execution_allowed else 0,
                    delivery_status.value,
                    now_iso,
                    handoff_id,
                ),
            )
            self._conn.commit()
            return self.get_handoff(handoff_id)

    def claim_approved_handoff(self, handoff_id: str) -> AgentHandoffEnvelope | None:
        """Atomically claim an approved Tier-3 handoff for execution (prevents double-execution)."""
        now_iso = _dt_to_iso(utc_now())
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE handoffs
                SET delivery_status = ?, updated_at = ?
                WHERE handoff_id = ?
                  AND execution_allowed = 1
                  AND approval_state = ?
                  AND delivery_status = ?
                """,
                (
                    DeliveryStatus.CLAIMED.value,
                    now_iso,
                    handoff_id,
                    ApprovalState.APPROVED.value,
                    DeliveryStatus.READY.value,
                ),
            )
            self._conn.commit()
            if cursor.rowcount == 0:
                return None
            return self.get_handoff(handoff_id)

    def report_handoff_result(
        self,
        handoff_id: str,
        *,
        status: DeliveryStatus,
        result_summary: str,
    ) -> AgentHandoffEnvelope | None:
        now_iso = _dt_to_iso(utc_now())
        with self._lock:
            self._conn.execute(
                """
                UPDATE handoffs
                SET delivery_status = ?, result_summary = ?, updated_at = ?
                WHERE handoff_id = ?
                """,
                (status.value, result_summary, now_iso, handoff_id),
            )
            self._conn.commit()
            return self.get_handoff(handoff_id)

    # ------------------------------------------------------------------
    # Voice Profiles (Self Voiceprint Enrollment)
    # ------------------------------------------------------------------

    def upsert_voice_profile(self, profile: VoiceProfile) -> VoiceProfile:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO voice_profiles (
                    profile_id, label, is_self, sample_duration_seconds,
                    embedding_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile.profile_id,
                    profile.label,
                    1 if profile.is_self else 0,
                    profile.sample_duration_seconds,
                    json.dumps(profile.embedding),
                    _dt_to_iso(profile.created_at),
                    _dt_to_iso(profile.updated_at),
                ),
            )
            self._conn.commit()
            return profile

    def list_voice_profiles(self) -> list[VoiceProfile]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM voice_profiles ORDER BY is_self DESC, created_at ASC"
            ).fetchall()
            return [self._row_to_voice_profile(r) for r in rows]

    def get_self_voice_profile(self) -> VoiceProfile | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM voice_profiles WHERE is_self = 1 ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
            return self._row_to_voice_profile(row) if row else None

    def prune_negative_voice_profiles(self, max_count: int = 12) -> int:
        """Keep at most `max_count` most recent non-self feedback profiles."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT profile_id FROM voice_profiles WHERE is_self = 0 ORDER BY updated_at DESC"
            ).fetchall()
            if len(rows) <= max_count:
                return 0
            stale_ids = [r["profile_id"] for r in rows[max_count:]]
            placeholders = ",".join("?" for _ in stale_ids)
            self._conn.execute(
                f"DELETE FROM voice_profiles WHERE profile_id IN ({placeholders})",
                stale_ids,
            )
            self._conn.commit()
            return len(stale_ids)

    # ------------------------------------------------------------------
    # Adaptive Speech Memory & Week-1 Calibration Corrections
    # ------------------------------------------------------------------

    def learn_speech_term(
        self,
        term: str,
        *,
        confused_form: str | None = None,
        category: str | None = None,
        description: str | None = None,
        aliases: list[str] | None = None,
        confused_forms: list[str] | None = None,
        weight_delta: float = 1.0,
        source: str = "correction",
    ) -> SpeechMemoryTerm:
        clean = term.strip()
        now = utc_now()
        now_iso = _dt_to_iso(now)
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM speech_memory_terms WHERE term = ?",
                (clean,),
            ).fetchone()
            if row:
                confused = list(json.loads(row["confused_forms_json"]))
                if confused_form and confused_form != clean and confused_form not in confused:
                    confused.append(confused_form)
                if confused_forms is not None:
                    merged_conf = [c.strip() for c in confused_forms if c.strip() and c.strip() != clean]
                    confused = list(dict.fromkeys([*confused, *merged_conf]))
                existing_aliases = list(json.loads(row["aliases_json"] or "[]"))
                if aliases is not None:
                    clean_aliases = [a.strip() for a in aliases if a.strip() and a.strip() != clean]
                    new_aliases = list(dict.fromkeys(clean_aliases))
                else:
                    new_aliases = existing_aliases
                new_category = (category.strip() if category is not None else row["category"]) or ""
                new_desc = (description.strip() if description is not None else row["description"]) or ""
                new_weight = max(0.1, float(row["weight"]) + weight_delta)
                new_count = int(row["correction_count"]) + (
                    1 if source in ("correction", "palace_edit") else 0
                )
                new_source = row["source"] if (row["source"] == "manual" and source != "manual") else source
                self._conn.execute(
                    """
                    UPDATE speech_memory_terms
                    SET category = ?, description = ?, aliases_json = ?,
                        confused_forms_json = ?, weight = ?, correction_count = ?,
                        source = ?, last_seen_at = ?
                    WHERE term = ?
                    """,
                    (
                        new_category,
                        new_desc,
                        json.dumps(new_aliases, ensure_ascii=False),
                        json.dumps(confused, ensure_ascii=False),
                        new_weight,
                        new_count,
                        new_source,
                        now_iso,
                        clean,
                    ),
                )
            else:
                confused = []
                if confused_form and confused_form != clean:
                    confused.append(confused_form)
                if confused_forms:
                    for c in confused_forms:
                        cc = c.strip()
                        if cc and cc != clean and cc not in confused:
                            confused.append(cc)
                new_aliases = list(
                    dict.fromkeys(a.strip() for a in (aliases or []) if a.strip() and a.strip() != clean)
                )
                new_category = (category or "").strip()
                new_desc = (description or "").strip()
                new_weight = max(0.1, weight_delta)
                new_count = 1 if source in ("correction", "palace_edit") else 0
                new_source = source
                self._conn.execute(
                    """
                    INSERT INTO speech_memory_terms (
                        term, category, description, aliases_json,
                        confused_forms_json, weight, correction_count, source, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clean,
                        new_category,
                        new_desc,
                        json.dumps(new_aliases, ensure_ascii=False),
                        json.dumps(confused, ensure_ascii=False),
                        new_weight,
                        new_count,
                        new_source,
                        now_iso,
                    ),
                )
            self._conn.commit()
            return SpeechMemoryTerm(
                term=clean,
                category=new_category,
                description=new_desc,
                aliases=new_aliases,
                confused_forms=confused,
                weight=new_weight,
                correction_count=new_count,
                source=new_source,
                last_seen_at=now,
            )

    def upsert_glossary_term(
        self,
        term: str,
        *,
        category: str = "",
        description: str = "",
        aliases: list[str] | None = None,
        confused_forms: list[str] | None = None,
    ) -> SpeechMemoryTerm:
        """Create or update a user-registered proper noun / person entry with high priority."""
        clean = term.strip()
        now = utc_now()
        now_iso = _dt_to_iso(now)
        clean_aliases = list(
            dict.fromkeys(a.strip() for a in (aliases or []) if a.strip() and a.strip() != clean)
        )
        clean_confused = list(
            dict.fromkeys(c.strip() for c in (confused_forms or []) if c.strip() and c.strip() != clean)
        )
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM speech_memory_terms WHERE term = ?",
                (clean,),
            ).fetchone()
            if row:
                new_weight = max(float(row["weight"]), 5.0)
                new_count = int(row["correction_count"])
                self._conn.execute(
                    """
                    UPDATE speech_memory_terms
                    SET category = ?, description = ?, aliases_json = ?,
                        confused_forms_json = ?, weight = ?, source = 'manual', last_seen_at = ?
                    WHERE term = ?
                    """,
                    (
                        category.strip(),
                        description.strip(),
                        json.dumps(clean_aliases, ensure_ascii=False),
                        json.dumps(clean_confused, ensure_ascii=False),
                        new_weight,
                        now_iso,
                        clean,
                    ),
                )
            else:
                new_weight = 5.0
                new_count = 0
                self._conn.execute(
                    """
                    INSERT INTO speech_memory_terms (
                        term, category, description, aliases_json,
                        confused_forms_json, weight, correction_count, source, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'manual', ?)
                    """,
                    (
                        clean,
                        category.strip(),
                        description.strip(),
                        json.dumps(clean_aliases, ensure_ascii=False),
                        json.dumps(clean_confused, ensure_ascii=False),
                        new_weight,
                        new_count,
                        now_iso,
                    ),
                )
            self._conn.commit()
            return SpeechMemoryTerm(
                term=clean,
                category=category.strip(),
                description=description.strip(),
                aliases=clean_aliases,
                confused_forms=clean_confused,
                weight=new_weight,
                correction_count=new_count,
                source="manual",
                last_seen_at=now,
            )

    def delete_speech_term(self, term: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM speech_memory_terms WHERE term = ?",
                (term.strip(),),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_speech_memory_terms(self, limit: int = 50) -> list[SpeechMemoryTerm]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM speech_memory_terms
                ORDER BY
                    CASE WHEN source = 'manual' THEN 0 ELSE 1 END ASC,
                    weight DESC,
                    last_seen_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [
                SpeechMemoryTerm(
                    term=r["term"],
                    category=r["category"] or "",
                    description=r["description"] or "",
                    aliases=json.loads(r["aliases_json"] or "[]"),
                    confused_forms=json.loads(r["confused_forms_json"]),
                    weight=r["weight"],
                    correction_count=r["correction_count"],
                    source=r["source"],
                    last_seen_at=_iso_to_dt(r["last_seen_at"]),
                )
                for r in rows
            ]

    def save_correction(self, correction: TranscriptCorrection) -> TranscriptCorrection:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO transcript_corrections (
                    correction_id, transcript_id, chunk_id, original_text,
                    corrected_text, diff_pairs_json, is_self_confirmed, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    correction.correction_id,
                    correction.transcript_id,
                    correction.chunk_id,
                    correction.original_text,
                    correction.corrected_text,
                    json.dumps(correction.diff_pairs, ensure_ascii=False),
                    (
                        None
                        if correction.is_self_confirmed is None
                        else (1 if correction.is_self_confirmed else 0)
                    ),
                    _dt_to_iso(correction.created_at),
                ),
            )
            self._conn.commit()
            return correction

    def list_corrections(self, limit: int = 100) -> list[TranscriptCorrection]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM transcript_corrections ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [
                TranscriptCorrection(
                    correction_id=r["correction_id"],
                    transcript_id=r["transcript_id"],
                    chunk_id=r["chunk_id"],
                    original_text=r["original_text"],
                    corrected_text=r["corrected_text"],
                    diff_pairs=json.loads(r["diff_pairs_json"]),
                    is_self_confirmed=(
                        None if r["is_self_confirmed"] is None else bool(r["is_self_confirmed"])
                    ),
                    created_at=_iso_to_dt(r["created_at"]),
                )
                for r in rows
            ]

    def update_transcript_text_and_self(
        self,
        transcript_id: str,
        *,
        full_text: str | None = None,
        has_self_speech: bool | None = None,
    ) -> Transcript | None:
        with self._lock:
            existing = self.get_transcript(transcript_id)
            if not existing:
                return None
            new_text = full_text if full_text is not None else existing.full_text
            new_self = has_self_speech if has_self_speech is not None else existing.has_self_speech
            new_kind = existing.kind
            if has_self_speech is False and existing.kind == ConversationKind.MONOLOGUE:
                new_kind = ConversationKind.CONVERSATION
            elif has_self_speech is True and existing.kind == ConversationKind.BACKGROUND:
                new_kind = ConversationKind.MONOLOGUE
            self._conn.execute(
                "UPDATE transcripts SET full_text = ?, has_self_speech = ?, kind = ? WHERE transcript_id = ?",
                (new_text, 1 if new_self else 0, new_kind.value, transcript_id),
            )
            self._conn.commit()
            return self.get_transcript(transcript_id)

    # ------------------------------------------------------------------
    # Memory Palace: Conversation Episodes, Memory Rooms & Memory Facts
    # ------------------------------------------------------------------

    def save_episode(self, episode: ConversationEpisode) -> ConversationEpisode:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO episodes (
                    episode_id, session_id, status, title, topic_bucket,
                    room_id, continuity_action, merged_into_episode_id,
                    transcript_ids_json, combined_text, polished_text, summary,
                    entities_json, schedule_items_json, task_items_json,
                    has_self_speech, started_at, ended_at, finalized_at,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(episode_id) DO UPDATE SET
                    session_id = excluded.session_id,
                    status = excluded.status,
                    title = excluded.title,
                    topic_bucket = excluded.topic_bucket,
                    room_id = excluded.room_id,
                    continuity_action = excluded.continuity_action,
                    merged_into_episode_id = excluded.merged_into_episode_id,
                    transcript_ids_json = excluded.transcript_ids_json,
                    combined_text = excluded.combined_text,
                    polished_text = excluded.polished_text,
                    summary = excluded.summary,
                    entities_json = excluded.entities_json,
                    schedule_items_json = excluded.schedule_items_json,
                    task_items_json = excluded.task_items_json,
                    has_self_speech = excluded.has_self_speech,
                    started_at = excluded.started_at,
                    ended_at = excluded.ended_at,
                    finalized_at = excluded.finalized_at,
                    updated_at = excluded.updated_at
                """,
                (
                    episode.episode_id,
                    episode.session_id,
                    episode.status.value,
                    episode.title,
                    episode.topic_bucket,
                    episode.room_id,
                    episode.continuity_action.value if episode.continuity_action else None,
                    episode.merged_into_episode_id,
                    json.dumps(episode.transcript_ids, ensure_ascii=False),
                    episode.combined_text,
                    episode.polished_text,
                    episode.summary,
                    json.dumps(episode.entities, ensure_ascii=False),
                    json.dumps([s.model_dump() for s in episode.schedule_items], ensure_ascii=False),
                    json.dumps([t.model_dump() for t in episode.task_items], ensure_ascii=False),
                    1 if episode.has_self_speech else 0,
                    _dt_to_iso(episode.started_at),
                    _dt_to_iso(episode.ended_at),
                    _dt_to_iso(episode.finalized_at) if episode.finalized_at else None,
                    _dt_to_iso(episode.created_at),
                    _dt_to_iso(episode.updated_at),
                ),
            )
            self._conn.commit()
            return episode

    def get_episode(self, episode_id: str) -> ConversationEpisode | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM episodes WHERE episode_id = ?",
                (episode_id,),
            ).fetchone()
            return self._row_to_episode(row) if row else None

    def get_latest_open_episode(self, session_id: str | None = None) -> ConversationEpisode | None:
        with self._lock:
            if session_id:
                row = self._conn.execute(
                    """
                    SELECT * FROM episodes
                    WHERE status = ? AND session_id = ?
                    ORDER BY updated_at DESC LIMIT 1
                    """,
                    (EpisodeStatus.OPEN.value, session_id),
                ).fetchone()
                if row:
                    return self._row_to_episode(row)
            row = self._conn.execute(
                """
                SELECT * FROM episodes
                WHERE status = ?
                ORDER BY updated_at DESC LIMIT 1
                """,
                (EpisodeStatus.OPEN.value,),
            ).fetchone()
            return self._row_to_episode(row) if row else None

    def list_open_episodes(self) -> list[ConversationEpisode]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM episodes WHERE status = ? ORDER BY started_at ASC",
                (EpisodeStatus.OPEN.value,),
            ).fetchall()
            return [self._row_to_episode(r) for r in rows]

    def get_latest_finalized_episode(
        self,
        *,
        within_minutes: int | None = None,
        before: datetime | None = None,
        exclude_episode_id: str | None = None,
    ) -> ConversationEpisode | None:
        clauses = ["status = ?"]
        params: list[object] = [EpisodeStatus.FINALIZED.value]
        if exclude_episode_id:
            clauses.append("episode_id != ?")
            params.append(exclude_episode_id)
        if within_minutes is not None:
            ref = before or utc_now()
            cutoff = _dt_to_iso(ref - timedelta(minutes=within_minutes))
            clauses.append("ended_at >= ?")
            params.append(cutoff)
        sql = f"SELECT * FROM episodes WHERE {' AND '.join(clauses)} ORDER BY ended_at DESC LIMIT 1"
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return self._row_to_episode(row) if row else None

    def list_episodes(
        self,
        *,
        limit: int = 30,
        status: EpisodeStatus | None = None,
        room_id: str | None = None,
        include_merged: bool = False,
        query: str | None = None,
    ) -> list[ConversationEpisode]:
        clauses: list[str] = []
        params: list[object] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        elif not include_merged:
            clauses.append("status != ?")
            params.append(EpisodeStatus.MERGED.value)
        if room_id:
            clauses.append("room_id = ?")
            params.append(room_id)
        if query:
            like = f"%{query}%"
            clauses.append("(title LIKE ? OR summary LIKE ? OR combined_text LIKE ?)")
            params.extend([like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM episodes {where} ORDER BY ended_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_episode(r) for r in rows]

    def get_transcripts_by_ids(self, transcript_ids: list[str]) -> list[Transcript]:
        if not transcript_ids:
            return []
        placeholders = ",".join("?" for _ in transcript_ids)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM transcripts WHERE transcript_id IN ({placeholders})",
                transcript_ids,
            ).fetchall()
            by_id = {r["transcript_id"]: self._row_to_transcript(r) for r in rows}
            return [by_id[tid] for tid in transcript_ids if tid in by_id]

    def save_memory_room(self, room: MemoryRoom) -> MemoryRoom:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO memory_rooms (
                    room_id, slug, title, domain, living_summary,
                    keywords_json, episode_count, last_episode_id,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(room_id) DO UPDATE SET
                    slug = excluded.slug,
                    title = excluded.title,
                    domain = excluded.domain,
                    living_summary = excluded.living_summary,
                    keywords_json = excluded.keywords_json,
                    episode_count = excluded.episode_count,
                    last_episode_id = excluded.last_episode_id,
                    updated_at = excluded.updated_at
                """,
                (
                    room.room_id,
                    room.slug,
                    room.title,
                    room.domain,
                    room.living_summary,
                    json.dumps(room.keywords, ensure_ascii=False),
                    room.episode_count,
                    room.last_episode_id,
                    _dt_to_iso(room.created_at),
                    _dt_to_iso(room.updated_at),
                ),
            )
            self._conn.commit()
            return room

    def get_memory_room(self, room_id: str) -> MemoryRoom | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memory_rooms WHERE room_id = ?",
                (room_id,),
            ).fetchone()
            return self._row_to_memory_room(row) if row else None

    def get_memory_room_by_slug(self, slug: str) -> MemoryRoom | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memory_rooms WHERE slug = ?",
                (slug,),
            ).fetchone()
            return self._row_to_memory_room(row) if row else None

    def list_memory_rooms(
        self,
        *,
        limit: int = 30,
        domain: str | None = None,
        query: str | None = None,
    ) -> list[MemoryRoom]:
        clauses: list[str] = []
        params: list[object] = []
        if domain:
            clauses.append("domain = ?")
            params.append(domain)
        if query:
            like = f"%{query}%"
            clauses.append("(title LIKE ? OR living_summary LIKE ? OR keywords_json LIKE ?)")
            params.extend([like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM memory_rooms {where} ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_memory_room(r) for r in rows]

    def update_memory_room_fields(
        self,
        room_id: str,
        *,
        title: str | None = None,
        domain: str | None = None,
        living_summary: str | None = None,
        keywords: list[str] | None = None,
    ) -> MemoryRoom | None:
        with self._lock:
            room = self.get_memory_room(room_id)
            if not room:
                return None
            new_title = title.strip() if title is not None and title.strip() else room.title
            new_domain = domain.strip().lower() if domain is not None and domain.strip() else room.domain
            new_summary = living_summary.strip() if living_summary is not None else room.living_summary
            updated = room.model_copy(
                update={
                    "title": new_title,
                    "domain": new_domain,
                    "living_summary": new_summary,
                    "keywords": keywords if keywords is not None else room.keywords,
                    "updated_at": utc_now(),
                }
            )
            return self.save_memory_room(updated)

    def merge_memory_rooms(self, source_room_id: str, target_room_id: str) -> MemoryRoom | None:
        """Merge source_room into target_room, reassigning episodes & facts and deleting source."""
        if source_room_id == target_room_id:
            return self.get_memory_room(target_room_id)
        with self._lock:
            src = self.get_memory_room(source_room_id)
            dst = self.get_memory_room(target_room_id)
            if not src or not dst:
                return None
            now_iso = _dt_to_iso(utc_now())
            self._conn.execute(
                "UPDATE episodes SET room_id = ?, updated_at = ? WHERE room_id = ?",
                (target_room_id, now_iso, source_room_id),
            )
            self._conn.execute(
                "UPDATE memory_facts SET room_id = ?, updated_at = ? WHERE room_id = ?",
                (target_room_id, now_iso, source_room_id),
            )
            merged_keywords = list(dict.fromkeys([*dst.keywords, *src.keywords]))[:20]
            merged_summary = dst.living_summary
            if src.living_summary and src.living_summary not in dst.living_summary:
                merged_summary = (
                    f"{dst.living_summary}\n{src.living_summary}".strip()
                    if dst.living_summary
                    else src.living_summary
                )[:1200]
            self._conn.execute(
                (
                    "UPDATE memory_rooms SET living_summary = ?, keywords_json = ?, updated_at = ? "
                    "WHERE room_id = ?"
                ),
                (merged_summary, json.dumps(merged_keywords, ensure_ascii=False), now_iso, target_room_id),
            )
            self._conn.execute("DELETE FROM memory_rooms WHERE room_id = ?", (source_room_id,))
            self._recompute_room_episode_count(target_room_id)
            self._conn.commit()
            return self.get_memory_room(target_room_id)

    def _recompute_room_episode_count(self, room_id: str) -> None:
        row = self._conn.execute(
            """
            SELECT COUNT(*) AS cnt, MAX(episode_id) AS last_ep
            FROM episodes
            WHERE room_id = ? AND status = ?
            """,
            (room_id, EpisodeStatus.FINALIZED.value),
        ).fetchone()
        cnt = int(row["cnt"]) if row else 0
        latest = self._conn.execute(
            """
            SELECT episode_id FROM episodes
            WHERE room_id = ? AND status = ?
            ORDER BY ended_at DESC LIMIT 1
            """,
            (room_id, EpisodeStatus.FINALIZED.value),
        ).fetchone()
        last_ep = latest["episode_id"] if latest else None
        self._conn.execute(
            (
                "UPDATE memory_rooms SET episode_count = ?, last_episode_id = ?, updated_at = ? "
                "WHERE room_id = ?"
            ),
            (cnt, last_ep, _dt_to_iso(utc_now()), room_id),
        )

    def save_memory_fact(self, fact: MemoryFact) -> MemoryFact:
        """Persist a MemoryFact, superseding older active facts with the same fact_key in the room."""
        now_iso = _dt_to_iso(utc_now())
        with self._lock:
            # Avoid exact duplicate active fact in the same room
            dup = self._conn.execute(
                """
                SELECT * FROM memory_facts
                WHERE room_id = ? AND status = ? AND kind = ? AND content = ?
                LIMIT 1
                """,
                (fact.room_id, MemoryFactStatus.ACTIVE.value, fact.kind.value, fact.content),
            ).fetchone()
            if dup:
                return self._row_to_memory_fact(dup)

            # Supersede older active facts sharing the same non-empty semantic fact_key
            if fact.fact_key.strip():
                self._conn.execute(
                    """
                    UPDATE memory_facts
                    SET status = ?, superseded_by = ?, updated_at = ?
                    WHERE room_id = ? AND status = ? AND fact_key = ? AND fact_id != ?
                    """,
                    (
                        MemoryFactStatus.SUPERSEDED.value,
                        fact.fact_id,
                        now_iso,
                        fact.room_id,
                        MemoryFactStatus.ACTIVE.value,
                        fact.fact_key.strip(),
                        fact.fact_id,
                    ),
                )

            self._conn.execute(
                """
                INSERT INTO memory_facts (
                    fact_id, room_id, episode_id, kind, status, content,
                    fact_key, superseded_by, source_excerpt, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fact_id) DO UPDATE SET
                    room_id = excluded.room_id,
                    episode_id = excluded.episode_id,
                    kind = excluded.kind,
                    status = excluded.status,
                    content = excluded.content,
                    fact_key = excluded.fact_key,
                    superseded_by = excluded.superseded_by,
                    source_excerpt = excluded.source_excerpt,
                    updated_at = excluded.updated_at
                """,
                (
                    fact.fact_id,
                    fact.room_id,
                    fact.episode_id,
                    fact.kind.value,
                    fact.status.value,
                    fact.content,
                    fact.fact_key.strip(),
                    fact.superseded_by,
                    fact.source_excerpt,
                    _dt_to_iso(fact.created_at),
                    _dt_to_iso(fact.updated_at),
                ),
            )
            self._conn.commit()
            return fact

    def list_memory_facts(
        self,
        *,
        room_id: str | None = None,
        episode_id: str | None = None,
        kind: MemoryFactKind | None = None,
        include_superseded: bool = False,
        query: str | None = None,
        limit: int = 50,
    ) -> list[MemoryFact]:
        clauses: list[str] = []
        params: list[object] = []
        if room_id:
            clauses.append("room_id = ?")
            params.append(room_id)
        if episode_id:
            clauses.append("episode_id = ?")
            params.append(episode_id)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind.value)
        if not include_superseded:
            clauses.append("status = ?")
            params.append(MemoryFactStatus.ACTIVE.value)
        if query:
            like = f"%{query}%"
            clauses.append("(content LIKE ? OR fact_key LIKE ? OR source_excerpt LIKE ?)")
            params.extend([like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM memory_facts {where} ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [self._row_to_memory_fact(r) for r in rows]

    def get_memory_fact(self, fact_id: str) -> MemoryFact | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memory_facts WHERE fact_id = ?",
                (fact_id,),
            ).fetchone()
            return self._row_to_memory_fact(row) if row else None

    def update_memory_fact(
        self,
        fact_id: str,
        *,
        content: str | None = None,
        kind: MemoryFactKind | None = None,
        fact_key: str | None = None,
    ) -> MemoryFact | None:
        with self._lock:
            existing = self.get_memory_fact(fact_id)
            if not existing:
                return None
            new_content = content.strip() if content is not None and content.strip() else existing.content
            new_kind = kind if kind is not None else existing.kind
            new_key = fact_key.strip() if fact_key is not None else existing.fact_key
            now = utc_now()
            self._conn.execute(
                """
                UPDATE memory_facts
                SET content = ?, kind = ?, fact_key = ?, updated_at = ?
                WHERE fact_id = ?
                """,
                (new_content, new_kind.value, new_key, _dt_to_iso(now), fact_id),
            )
            self._conn.commit()
            return existing.model_copy(
                update={
                    "content": new_content,
                    "kind": new_kind,
                    "fact_key": new_key,
                    "updated_at": now,
                }
            )

    def delete_memory_fact(self, fact_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM memory_facts WHERE fact_id = ?", (fact_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def search_memory_palace(self, query: str, *, limit: int = 10) -> dict[str, object]:
        """Unified search across Memory Rooms, active Memory Facts, and finalized Episodes."""
        clean = query.strip()
        if not clean:
            return {"query": "", "rooms": [], "facts": [], "episodes": []}
        rooms = self.list_memory_rooms(limit=limit, query=clean)
        facts = self.list_memory_facts(limit=limit, query=clean, include_superseded=False)
        episodes = self.list_episodes(limit=limit, status=EpisodeStatus.FINALIZED, query=clean)
        return {
            "query": clean,
            "rooms": [r.model_dump(mode="json") for r in rooms],
            "facts": [f.model_dump(mode="json") for f in facts],
            "episodes": [e.model_dump(mode="json") for e in episodes],
        }

    # ------------------------------------------------------------------
    # Row mappers
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_chunk(row: sqlite3.Row) -> AudioChunk:
        return AudioChunk(
            chunk_id=row["chunk_id"],
            client_chunk_id=row["client_chunk_id"],
            session_id=row["session_id"],
            device_type=DeviceType(row["device_type"]),
            started_at=_iso_to_dt(row["started_at"]),
            ended_at=_iso_to_dt(row["ended_at"]),
            duration_seconds=row["duration_seconds"],
            mime_type=row["mime_type"],
            audio_path=row["audio_path"],
            sha256=row["sha256"],
            byte_size=row["byte_size"],
            status=ChunkStatus(row["status"]),
            error_message=row["error_message"],
            expires_at=_iso_to_dt(row["expires_at"]),
            created_at=_iso_to_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_transcript(row: sqlite3.Row) -> Transcript:
        raw_segments = json.loads(row["segments_json"])
        return Transcript(
            transcript_id=row["transcript_id"],
            chunk_id=row["chunk_id"],
            session_id=row["session_id"],
            stt_engine=row["stt_engine"],
            language=row["language"],
            kind=ConversationKind(row["kind"]),
            full_text=row["full_text"],
            has_self_speech=bool(row["has_self_speech"]),
            segments=[TranscriptSegment(**s) for s in raw_segments],
            created_at=_iso_to_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_analysis(row: sqlite3.Row) -> AnalyzedContext:
        return AnalyzedContext(
            analysis_id=row["analysis_id"],
            transcript_id=row["transcript_id"],
            analysis_mode=AnalysisMode(row["analysis_mode"]),
            summary=row["summary"],
            entities=json.loads(row["entities_json"]),
            schedule_items=[ScheduleItem(**i) for i in json.loads(row["schedule_items_json"])],
            task_items=[TaskItem(**i) for i in json.loads(row["task_items_json"])],
            sensitivity_level=SensitivityLevel(row["sensitivity_level"]),
            created_at=_iso_to_dt(row["created_at"]),
        )

    @staticmethod
    def _row_to_handoff(row: sqlite3.Row) -> AgentHandoffEnvelope:
        return AgentHandoffEnvelope(
            handoff_id=row["handoff_id"],
            transcript_id=row["transcript_id"],
            target_agent=TargetAgent(row["target_agent"]),
            action_tier=ActionTier(row["action_tier"]),
            execution_allowed=bool(row["execution_allowed"]),
            requires_approval=bool(row["requires_approval"]),
            approval_state=ApprovalState(row["approval_state"]),
            instruction=row["instruction"],
            structured_payload=json.loads(row["structured_payload_json"]),
            source_excerpt=row["source_excerpt"],
            delivery_status=DeliveryStatus(row["delivery_status"]),
            result_summary=row["result_summary"],
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=_iso_to_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_voice_profile(row: sqlite3.Row) -> VoiceProfile:
        return VoiceProfile(
            profile_id=row["profile_id"],
            label=row["label"],
            is_self=bool(row["is_self"]),
            sample_duration_seconds=row["sample_duration_seconds"],
            embedding=json.loads(row["embedding_json"]),
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=_iso_to_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_episode(row: sqlite3.Row) -> ConversationEpisode:
        return ConversationEpisode(
            episode_id=row["episode_id"],
            session_id=row["session_id"],
            status=EpisodeStatus(row["status"]),
            title=row["title"],
            topic_bucket=row["topic_bucket"],
            room_id=row["room_id"],
            continuity_action=(
                ContinuityAction(row["continuity_action"]) if row["continuity_action"] else None
            ),
            merged_into_episode_id=row["merged_into_episode_id"],
            transcript_ids=json.loads(row["transcript_ids_json"]),
            combined_text=row["combined_text"],
            polished_text=row["polished_text"] if "polished_text" in row.keys() else "",
            summary=row["summary"],
            entities=json.loads(row["entities_json"]),
            schedule_items=[ScheduleItem(**i) for i in json.loads(row["schedule_items_json"])],
            task_items=[TaskItem(**i) for i in json.loads(row["task_items_json"])],
            has_self_speech=bool(row["has_self_speech"]),
            started_at=_iso_to_dt(row["started_at"]),
            ended_at=_iso_to_dt(row["ended_at"]),
            finalized_at=_iso_to_dt(row["finalized_at"]) if row["finalized_at"] else None,
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=_iso_to_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_memory_room(row: sqlite3.Row) -> MemoryRoom:
        return MemoryRoom(
            room_id=row["room_id"],
            slug=row["slug"],
            title=row["title"],
            domain=row["domain"],
            living_summary=row["living_summary"],
            keywords=json.loads(row["keywords_json"]),
            episode_count=int(row["episode_count"]),
            last_episode_id=row["last_episode_id"],
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=_iso_to_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_memory_fact(row: sqlite3.Row) -> MemoryFact:
        return MemoryFact(
            fact_id=row["fact_id"],
            room_id=row["room_id"],
            episode_id=row["episode_id"],
            kind=MemoryFactKind(row["kind"]),
            status=MemoryFactStatus(row["status"]),
            content=row["content"],
            fact_key=row["fact_key"],
            superseded_by=row["superseded_by"],
            source_excerpt=row["source_excerpt"],
            created_at=_iso_to_dt(row["created_at"]),
            updated_at=_iso_to_dt(row["updated_at"]),
        )
