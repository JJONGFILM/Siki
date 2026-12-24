"""Decoupled background audio processor (Chronicle invariant: storage never waits on STT)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path

import httpx

from siki.analysis.duet_bridge import ClaudeDuetMacBridge
from siki.analysis.engine import AnalysisEngine
from siki.analysis.proactive_runner import ProactivePrepRunner
from siki.analysis.webhook_notifier import HandoffWebhookNotifier
from siki.config import SikiSettings
from siki.decision.fast_lane import FastLaneService
from siki.domain.models import (
    ActionTier,
    AgentHandoffEnvelope,
    AnalysisMode,
    ChunkStatus,
    ConversationKind,
    Transcript,
    TranscriptSegment,
)
from siki.memory.palace import FinalizedEpisodeResult, MemoryPalaceEngine
from siki.pipeline.suppression import DictationSuppressionTracker
from siki.speaker.verifier import AudioTooShortError, SpeakerVerifier
from siki.storage.audio_store import AudioStore
from siki.storage.database import SikiDatabase
from siki.stt.base import Transcriber, invoke_transcriber
from siki.stt.polisher import TranscriptPolisher, apply_confusion_pairs
from siki.stt.text_sanitizer import is_hallucination_or_noise, sanitize_korean_text

logger = logging.getLogger(__name__)

# Waits between STT attempts when the provider is rate limited or unreachable (~9 min total).
# The worker holds its queue meanwhile so chunks keep reaching episodes in capture order.
STT_RETRY_DELAYS_SECONDS: tuple[float, ...] = (5.0, 15.0, 30.0, 60.0, 120.0, 300.0)
# A spent daily quota outlasts those retries. Poll with the same chunk instead of setting it aside,
# so the oldest audio (first to expire) is transcribed first once the quota is back.
DAILY_QUOTA_POLL_SECONDS = 600.0


def is_transient_stt_error(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (408, 429, 500, 502, 503, 504)
    return isinstance(exc, httpx.TransportError)


def is_daily_quota_error(exc: Exception) -> bool:
    return (
        isinstance(exc, httpx.HTTPStatusError)
        and exc.response.status_code == 429
        and "PerDay" in exc.response.text
    )


def _describe_error(exc: Exception) -> str:
    text = str(exc) or repr(exc)
    if isinstance(exc, httpx.HTTPStatusError):
        text = f"{text} | {' '.join(exc.response.text.split())[:400]}"
    return text


class AudioPipelineProcessor:
    """Consumes durably stored AudioChunks and runs STT -> Speaker -> Analysis -> Handoff."""

    def __init__(
        self,
        *,
        settings: SikiSettings,
        db: SikiDatabase,
        audio_store: AudioStore,
        transcriber: Transcriber,
        speaker_verifier: SpeakerVerifier,
        analysis_engine: AnalysisEngine,
        memory_palace: MemoryPalaceEngine | None = None,
        fast_lane: FastLaneService | None = None,
        polisher: TranscriptPolisher | None = None,
        proactive_runner: ProactivePrepRunner | None = None,
        webhook_notifier: HandoffWebhookNotifier | None = None,
        duet_bridge: ClaudeDuetMacBridge | None = None,
        suppression: DictationSuppressionTracker | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.audio_store = audio_store
        self.transcriber = transcriber
        self.speaker_verifier = speaker_verifier
        self.analysis_engine = analysis_engine
        self.memory_palace = memory_palace
        self.fast_lane = fast_lane
        self.polisher = polisher
        self.proactive_runner = proactive_runner
        self.webhook_notifier = webhook_notifier
        self.duet_bridge = duet_bridge
        self.suppression = suppression
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._retryable: set[str] = set()
        self._daily_quota_spent = False
        self._deferred: list[str] = []
        self._bg_tasks: set[asyncio.Task[object]] = set()
        self._worker_task: asyncio.Task[None] | None = None
        self._retention_task: asyncio.Task[None] | None = None
        self._episode_flusher_task: asyncio.Task[None] | None = None

    def enqueue(self, chunk_id: str) -> None:
        self._queue.put_nowait(chunk_id)

    async def start(self) -> None:
        # Recover stored, interrupted or failed chunks whose audio is still within retention
        for pending in self.db.list_pending_chunks():
            self.enqueue(pending.chunk_id)
        self._worker_task = asyncio.create_task(self._worker_loop(), name="siki-pipeline-worker")
        self._retention_task = asyncio.create_task(self._retention_loop(), name="siki-retention-sweeper")
        if self.memory_palace is not None and self.settings.memory_palace_enabled:
            self._episode_flusher_task = asyncio.create_task(
                self._episode_flusher_loop(),
                name="siki-episode-flusher",
            )

    async def stop(self) -> None:
        for task in (self._worker_task, self._retention_task, self._episode_flusher_task):
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    async def _episode_flusher_loop(self) -> None:
        while True:
            try:
                await self.flush_episodes(force=False)
            except Exception:
                logger.exception("Episode silence flusher failed")
            await asyncio.sleep(self.settings.episode_flush_poll_seconds)

    async def flush_episodes(self, *, force: bool = False) -> list[FinalizedEpisodeResult]:
        if self.memory_palace is None or not self.settings.memory_palace_enabled:
            return []
        results = await self.memory_palace.flush_due_episodes(force=force)
        for res in results:
            for handoff in res.handoffs:
                self._dispatch_handoff(handoff)
        return results

    def _dispatch_handoff(self, handoff: AgentHandoffEnvelope) -> None:
        if handoff.action_tier != ActionTier.PROACTIVE_PREP:
            return
        if self.duet_bridge is not None and self.duet_bridge.enabled:
            dt = asyncio.create_task(
                self.duet_bridge.notify(handoff),
                name=f"siki-duet-{handoff.handoff_id}",
            )
            self._bg_tasks.add(dt)
            dt.add_done_callback(self._bg_tasks.discard)
        if self.webhook_notifier is not None and self.webhook_notifier.enabled:
            wt = asyncio.create_task(
                self.webhook_notifier.notify(handoff),
                name=f"siki-webhook-{handoff.handoff_id}",
            )
            self._bg_tasks.add(wt)
            wt.add_done_callback(self._bg_tasks.discard)
        if (
            self.proactive_runner is not None
            and self.settings.proactive_auto_run
            and self.settings.analysis_mode == AnalysisMode.CLI_PLUGIN.value
        ):
            t = asyncio.create_task(
                self.proactive_runner.run_for_handoff(handoff.handoff_id),
                name=f"siki-prep-{handoff.handoff_id}",
            )
            self._bg_tasks.add(t)
            t.add_done_callback(self._bg_tasks.discard)

    async def _worker_loop(self) -> None:
        while True:
            chunk_id = await self._queue.get()
            try:
                await self._process_with_retry(chunk_id)
            except Exception:
                logger.exception("Unhandled error while processing chunk %s", chunk_id)
            finally:
                self._queue.task_done()

    async def _process_with_retry(self, chunk_id: str) -> None:
        await self.process_chunk(chunk_id)
        delays = iter(STT_RETRY_DELAYS_SECONDS)
        while chunk_id in self._retryable:
            delay = DAILY_QUOTA_POLL_SECONDS if self._daily_quota_spent else next(delays, None)
            if delay is None:
                self._deferred.append(chunk_id)
                return
            await asyncio.sleep(delay)
            await self.process_chunk(chunk_id)

    def _requeue_deferred(self) -> None:
        """Give chunks that outlasted every retry another round (runs with the retention sweep)."""
        deferred, self._deferred = self._deferred, []
        for chunk_id in deferred:
            self.enqueue(chunk_id)

    async def _retention_loop(self) -> None:
        while True:
            try:
                self.sweep_expired_audio()
                self._requeue_deferred()
            except Exception:
                logger.exception("Retention sweep failed")
            await asyncio.sleep(self.settings.retention_sweep_interval_seconds)

    def sweep_expired_audio(self) -> int:
        """Delete raw audio files older than retention window while preserving transcripts."""
        expired_paths = self.db.expire_old_audio_paths()
        deleted = 0
        for path in expired_paths:
            if self.audio_store.delete_file(path):
                deleted += 1
        return deleted

    def _collect_recent_utterances(self, session_id: str, *, limit: int = 4) -> list[str]:
        open_ep = self.db.get_latest_open_episode(session_id)
        if open_ep is not None and open_ep.transcript_ids:
            prior_trs = self.db.get_transcripts_by_ids(open_ep.transcript_ids[-limit:])
            lines = [t.full_text.strip() for t in prior_trs if t.full_text.strip()][-limit:]
            if lines:
                return lines
        # Fall back to the tail of the latest finalized episode within 30 minutes
        recent_ep = self.db.get_latest_finalized_episode(within_minutes=30)
        if recent_ep is not None:
            src_text = (recent_ep.polished_text or recent_ep.combined_text).strip()
            if src_text:
                return [ln.strip() for ln in src_text.splitlines() if ln.strip()][-min(limit, 3) :]
        return []

    @staticmethod
    def _format_entity_profiles(terms: list) -> list[str]:
        profiles: list[str] = []
        for t in terms:
            meta: list[str] = []
            if getattr(t, "category", ""):
                meta.append(t.category)
            if getattr(t, "description", ""):
                meta.append(t.description)
            aliases = getattr(t, "aliases", None) or []
            if aliases:
                meta.append(f"별명: {', '.join(aliases[:4])}")
            if meta:
                profiles.append(f"{t.term} ({' · '.join(meta)})")
        return profiles

    def _collect_palace_vocab(self, *, limit: int = 25) -> list[str]:
        rooms = self.db.list_memory_rooms(limit=10)
        terms: list[str] = []
        for room in rooms:
            if room.title.strip():
                terms.append(room.title.strip())
            terms.extend(k.strip() for k in room.keywords[:4] if k.strip())
        return list(dict.fromkeys(terms))[:limit]

    async def process_chunk(
        self,
        chunk_id: str,
        *,
        bypass_pre_gate: bool = False,
        flush_episode: bool = False,
    ) -> Transcript | None:
        self._retryable.discard(chunk_id)
        chunk = self.db.get_chunk(chunk_id)
        if not chunk or not chunk.audio_path:
            return None

        audio_path = Path(chunk.audio_path)
        if not audio_path.exists():
            self.db.update_chunk_status(chunk_id, ChunkStatus.FAILED, "Audio file missing on disk")
            return None

        self.db.update_chunk_status(chunk_id, ChunkStatus.PROCESSING)
        try:
            # Skip chunks overlapping active Mac dictation (e.g. Genspark Speakly) before STT/Handoff
            if not bypass_pre_gate and self.suppression is not None:
                overlap = self.suppression.find_overlap(chunk.started_at, chunk.ended_at)
                if overlap is not None:
                    skip_total = self.suppression.record_skip()
                    logger.info(
                        "Skipping chunk %s overlapping Mac dictation (%s, total_skipped=%d)",
                        chunk_id,
                        overlap.app_bundle_id,
                        skip_total,
                    )
                    transcript = Transcript(
                        transcript_id=f"tr_{uuid.uuid4().hex[:12]}",
                        chunk_id=chunk.chunk_id,
                        session_id=chunk.session_id,
                        stt_engine=f"suppressed:mac_dictation({overlap.app_bundle_id})",
                        language="ko-KR",
                        kind=ConversationKind.BACKGROUND,
                        full_text="",
                        has_self_speech=False,
                        segments=[],
                    )
                    transcript = self.db.save_transcript(transcript)
                    self.db.update_chunk_status(chunk_id, ChunkStatus.TRANSCRIBED)
                    return transcript

            profiles = self.db.list_voice_profiles()
            if (
                not bypass_pre_gate
                and self.settings.speaker_pre_gate
                and any(p.is_self for p in profiles)
            ):
                has_self_candidate = await asyncio.to_thread(
                    self.speaker_verifier.has_potential_self_speech,
                    audio_path,
                    profiles,
                    slack=self.settings.speaker_pre_gate_slack,
                )
                if not has_self_candidate:
                    # Fast-path: pure background/TV/stranger clip -> skip heavy Whisper STT (~90% CPU saved)
                    transcript = Transcript(
                        transcript_id=f"tr_{uuid.uuid4().hex[:12]}",
                        chunk_id=chunk.chunk_id,
                        session_id=chunk.session_id,
                        stt_engine="speaker-pre-gate:skipped",
                        language="ko-KR",
                        kind=ConversationKind.BACKGROUND,
                        full_text="",
                        has_self_speech=False,
                        segments=[],
                    )
                    transcript = self.db.save_transcript(transcript)
                    self.db.update_chunk_status(chunk_id, ChunkStatus.TRANSCRIBED)
                    return transcript

            memory_terms = self.db.list_speech_memory_terms(limit=50)
            palace_terms = self._collect_palace_vocab(limit=25)
            alias_terms = [a for t in memory_terms for a in t.aliases if a]
            active_vocab = list(
                dict.fromkeys([*(t.term for t in memory_terms), *alias_terms, *palace_terms])
            )[:120]
            entity_profiles = self._format_entity_profiles(memory_terms)
            recent_context = self._collect_recent_utterances(chunk.session_id, limit=4)
            confusion_pairs = [
                (wrong, term.term)
                for term in memory_terms
                for wrong in term.confused_forms
                if wrong and term.term and wrong != term.term
            ]
            # Pairs learned from edits (e.g. 모르게→물게) need the polisher's context; hand-registered ones don't
            registered_pairs = [
                (wrong, term.term)
                for term in memory_terms
                if term.source == "manual"
                for wrong in term.confused_forms
            ]

            try:
                stt_result = await invoke_transcriber(
                    self.transcriber,
                    audio_path,
                    language=self.settings.stt_language,
                    custom_vocab=active_vocab or None,
                    context_hints=recent_context or None,
                )
            except Exception as exc:
                if is_transient_stt_error(exc):
                    self._retryable.add(chunk_id)
                    self._daily_quota_spent = is_daily_quota_error(exc)
                raise
            cleaned_raw = []
            for seg in stt_result.segments:
                clean_seg_text = sanitize_korean_text(seg.text)
                if is_hallucination_or_noise(
                    clean_seg_text,
                    no_speech_prob=seg.no_speech_prob,
                    compression_ratio=seg.compression_ratio,
                ):
                    continue
                cleaned_raw.append((seg, clean_seg_text))

            distinct_raw_speakers = {seg.speaker_id for seg, _ in cleaned_raw}
            cluster_matches: dict[str, tuple[bool, object]] = {}
            if profiles and len(distinct_raw_speakers) >= 2:
                speaker_spans: dict[str, list[tuple[int, int]]] = {}
                for seg, _ in cleaned_raw:
                    speaker_spans.setdefault(seg.speaker_id, []).append((seg.start_ms, seg.end_ms))
                try:
                    cluster_matches = self.speaker_verifier.verify_speaker_clusters(
                        audio_path,
                        speaker_spans,
                        profiles,
                    )
                except Exception:
                    logger.warning(
                        "Cluster speaker verification failed for %s; falling back per segment",
                        chunk_id,
                        exc_info=True,
                    )

            enriched_segments: list[TranscriptSegment] = []
            has_self_speech = False
            distinct_speakers: set[str] = set()

            for seg, clean_seg_text in cleaned_raw:
                is_self = False
                has_other_speaker = False
                self_conf = 0.0
                best_dist: float | None = None
                runner_up_dist: float | None = None

                if profiles and seg.speaker_id in cluster_matches:
                    is_self, decision = cluster_matches[seg.speaker_id]  # type: ignore[misc]
                    self_conf = decision.confidence  # type: ignore[attr-defined]
                    best_dist = (
                        decision.best_distance  # type: ignore[attr-defined]
                        if decision.best_distance != float("inf")  # type: ignore[attr-defined]
                        else None
                    )
                    runner_up_dist = (
                        decision.runner_up_distance  # type: ignore[attr-defined]
                        if decision.runner_up_distance != float("inf")  # type: ignore[attr-defined]
                        else None
                    )
                elif profiles:
                    try:
                        ver = self.speaker_verifier.verify_segment_audio(
                            audio_path,
                            profiles,
                            start_ms=seg.start_ms,
                            end_ms=seg.end_ms,
                        )
                        is_self = ver.is_self
                        has_other_speaker = ver.has_other_speaker
                        decision = ver.decision
                        self_conf = decision.confidence
                        best_dist = decision.best_distance if decision.best_distance != float("inf") else None
                        runner_up_dist = (
                            decision.runner_up_distance
                            if decision.runner_up_distance != float("inf")
                            else None
                        )
                    except AudioTooShortError:
                        # Guardrail from Omi (#4572): segments < 0.5s skip speaker embedding
                        pass
                    except Exception:
                        logger.warning(
                            "Speaker verification skipped for segment in %s", chunk_id, exc_info=True
                        )

                if is_self:
                    has_self_speech = True
                    distinct_speakers.add("self")
                else:
                    distinct_speakers.add(seg.speaker_id)
                if has_other_speaker:
                    distinct_speakers.add("other_speaker")

                enriched_segments.append(
                    TranscriptSegment(
                        speaker_id="self" if is_self else seg.speaker_id,
                        is_self=is_self,
                        self_confidence=self_conf,
                        best_distance=best_dist,
                        runner_up_distance=runner_up_dist,
                        start_ms=seg.start_ms,
                        end_ms=seg.end_ms,
                        text=clean_seg_text,
                        confidence=seg.confidence,
                    )
                )

            cleaned_full_text = " ".join(s.text for s in enriched_segments).strip()

            # Classify conversation kind (distinguish monologue vs conversation vs background)
            if not cleaned_full_text:
                kind = ConversationKind.BACKGROUND
            elif profiles and not has_self_speech:
                kind = ConversationKind.BACKGROUND
            elif len(distinct_speakers) <= 1 and has_self_speech:
                kind = ConversationKind.MONOLOGUE
            else:
                kind = ConversationKind.CONVERSATION

            if kind == ConversationKind.BACKGROUND and registered_pairs:
                # Background speech skips the polisher, so apply registered name corrections here
                enriched_segments = [
                    s.model_copy(update={"text": apply_confusion_pairs(s.text, registered_pairs)})
                    for s in enriched_segments
                ]
                cleaned_full_text = " ".join(s.text for s in enriched_segments).strip()

            # Speakly-style real-time utterance polish using recent context & personal dictionary
            if (
                kind != ConversationKind.BACKGROUND
                and enriched_segments
                and self.polisher is not None
                and self.settings.stt_polish_enabled
            ):
                polish_out = await self.polisher.polish_utterance(
                    enriched_segments,
                    recent_utterances=recent_context,
                    confusion_pairs=confusion_pairs,
                    palace_terms=active_vocab,
                    entity_profiles=entity_profiles,
                )
                enriched_segments = polish_out.segments
                cleaned_full_text = polish_out.polished_text or cleaned_full_text

            transcript = Transcript(
                transcript_id=f"tr_{uuid.uuid4().hex[:12]}",
                chunk_id=chunk.chunk_id,
                session_id=chunk.session_id,
                stt_engine=stt_result.engine,
                language=stt_result.language,
                kind=kind,
                full_text=cleaned_full_text,
                has_self_speech=has_self_speech,
                segments=enriched_segments,
            )
            transcript = self.db.save_transcript(transcript)

            if kind != ConversationKind.BACKGROUND and transcript.full_text.strip():
                # System-1 Fast Lane: catch instant curiosity / urgent commands without waiting for silence
                if self.fast_lane is not None and self.settings.fast_lane_enabled:
                    try:
                        fl_res = await self.fast_lane.evaluate_and_emit(chunk, transcript)
                        if fl_res.handoff is not None:
                            self._dispatch_handoff(fl_res.handoff)
                    except Exception:
                        logger.warning(
                            "Fast Lane evaluation failed for %s; continuing to Deep Lane",
                            chunk_id,
                            exc_info=True,
                        )

                if self.memory_palace is not None and self.settings.memory_palace_enabled:
                    finalized_results = await self.memory_palace.ingest_transcript(
                        chunk,
                        transcript,
                        flush_now=flush_episode,
                    )
                    for res in finalized_results:
                        for handoff in res.handoffs:
                            self._dispatch_handoff(handoff)
                else:
                    analysis_out = await self.analysis_engine.analyze(transcript)
                    self.db.save_analysis(analysis_out.context)
                    for handoff in analysis_out.handoffs:
                        self.db.save_handoff(handoff)
                        self._dispatch_handoff(handoff)

            self.db.update_chunk_status(chunk_id, ChunkStatus.TRANSCRIBED)
            return transcript
        except Exception as exc:
            # Capture durability invariant: keep audio file & chunk record intact on STT failure!
            error = _describe_error(exc)
            logger.warning("Processing failed for chunk %s: %s", chunk_id, error)
            self.db.update_chunk_status(chunk_id, ChunkStatus.FAILED, error)
            return None
