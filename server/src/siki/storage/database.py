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
    ConversationKind,
    DeliveryStatus,
    DeviceType,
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
                """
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

    def list_pending_chunks(self, limit: int = 50) -> list[AudioChunk]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM audio_chunks
                WHERE status IN (?, ?, ?)
                ORDER BY created_at ASC
                LIMIT ?
                """,
                (ChunkStatus.STORED.value, ChunkStatus.PROCESSING.value, ChunkStatus.FAILED.value, limit),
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
        """Privacy Forget Window: delete chunks, transcripts, analyses & handoffs from last N minutes."""
        cutoff_dt = (now or utc_now()) - timedelta(minutes=minutes)
        cutoff = _dt_to_iso(cutoff_dt)
        with self._lock:
            rows = self._conn.execute(
                "SELECT chunk_id, audio_path FROM audio_chunks WHERE started_at >= ? OR created_at >= ?",
                (cutoff, cutoff),
            ).fetchall()
            paths = [r["audio_path"] for r in rows if r["audio_path"]]
            if rows:
                ids = [(r["chunk_id"],) for r in rows]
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
                new_weight = float(row["weight"]) + weight_delta
                new_count = int(row["correction_count"]) + (1 if source == "correction" else 0)
                self._conn.execute(
                    """
                    UPDATE speech_memory_terms
                    SET confused_forms_json = ?, weight = ?, correction_count = ?,
                        source = ?, last_seen_at = ?
                    WHERE term = ?
                    """,
                    (
                        json.dumps(confused, ensure_ascii=False),
                        new_weight,
                        new_count,
                        source,
                        now_iso,
                        clean,
                    ),
                )
            else:
                confused = [confused_form] if (confused_form and confused_form != clean) else []
                new_weight = max(0.1, weight_delta)
                new_count = 1 if source == "correction" else 0
                self._conn.execute(
                    """
                    INSERT INTO speech_memory_terms (
                        term, confused_forms_json, weight, correction_count, source, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clean,
                        json.dumps(confused, ensure_ascii=False),
                        new_weight,
                        new_count,
                        source,
                        now_iso,
                    ),
                )
            self._conn.commit()
            return SpeechMemoryTerm(
                term=clean,
                confused_forms=confused,
                weight=new_weight,
                correction_count=new_count,
                source=source,
                last_seen_at=now,
            )

    def list_speech_memory_terms(self, limit: int = 25) -> list[SpeechMemoryTerm]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM speech_memory_terms
                ORDER BY weight DESC, last_seen_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [
                SpeechMemoryTerm(
                    term=r["term"],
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
