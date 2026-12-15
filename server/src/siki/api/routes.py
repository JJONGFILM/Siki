"""REST API routes for Android/wearable clients and approval UX."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from siki.api.web_ui import WEB_UI_HTML
from siki.domain.models import (
    ActionTier,
    ApprovalState,
    AudioChunk,
    ChunkStatus,
    DeviceType,
    EpisodeStatus,
    TranscriptCorrection,
    VoiceProfile,
    utc_now,
)
from siki.memory.speech_memory import blend_voiceprint, extract_correction_pairs
from siki.speaker.verifier import AudioTooShortError

router = APIRouter()


def require_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    expected = request.app.state.settings.api_key
    if not expected:
        return
    token = x_api_key
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if token != expected:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")


class ForgetRequest(BaseModel):
    minutes: int = Field(ge=1, le=1440, default=5)


class CalibrateTranscriptRequest(BaseModel):
    corrected_text: str | None = None
    is_self_confirmed: bool | None = None


class UpsertGlossaryTermRequest(BaseModel):
    term: str = Field(min_length=1, max_length=60)
    category: str = Field(default="", max_length=30)
    description: str = Field(default="", max_length=120)
    aliases: list[str] = Field(default_factory=list)
    confused_forms: list[str] = Field(default_factory=list)


class UpdateEpisodeRequest(BaseModel):
    title: str | None = None
    summary: str | None = None
    polished_text: str | None = None
    learn_from_edits: bool = True


class UpdateMemoryFactRequest(BaseModel):
    content: str | None = None
    kind: str | None = None
    fact_key: str | None = None
    learn_from_edits: bool = True


class UpdateMemoryRoomRequest(BaseModel):
    title: str | None = None
    domain: str | None = None
    living_summary: str | None = None
    keywords: list[str] | None = None


class FlushEpisodesRequest(BaseModel):
    force: bool = True


class EvaluateUtteranceRequest(BaseModel):
    text: str
    recent_utterances: list[str] = Field(default_factory=list)


class CaptureSuppressionRequest(BaseModel):
    active: bool
    app_bundle_id: str = ""
    source: str = "mac_dictation"
    observed_at: datetime | None = None


@router.get("/", response_class=HTMLResponse)
async def web_console() -> HTMLResponse:
    return HTMLResponse(content=WEB_UI_HTML)


@router.get("/health")
async def health(request: Request) -> dict[str, object]:
    settings = request.app.state.settings
    profiles = request.app.state.db.list_voice_profiles()
    duet_bridge = getattr(request.app.state, "duet_bridge", None)
    decision_gate = getattr(request.app.state, "decision_gate", None)
    polisher = getattr(request.app.state, "polisher", None)
    transcriber = getattr(request.app.state, "transcriber", None)
    suppression = getattr(request.app.state, "suppression", None)
    return {
        "status": "ok",
        "version": "0.1.0",
        "stt_backend": settings.stt_backend,
        "stt_engine": transcriber.name if transcriber else settings.stt_backend,
        "stt_polish_backend": polisher.backend_name if polisher else "off",
        "analysis_mode": settings.analysis_mode,
        "decision_backend": decision_gate.name if decision_gate else settings.decision_backend,
        "fast_lane_enabled": settings.fast_lane_enabled,
        "memory_palace_enabled": settings.memory_palace_enabled,
        "audio_retention_days": settings.audio_retention_days,
        "self_voice_enrolled": any(p.is_self for p in profiles),
        "duet_bridge_enabled": bool(duet_bridge and duet_bridge.enabled),
        "dictation_suppression_active": bool(suppression and suppression.is_active()),
    }


@router.get("/v1/app/android/latest")
async def get_latest_android_release(request: Request) -> dict[str, object]:
    """Return metadata for the latest self-hosted Android APK release (OTA updater)."""
    import json

    releases_dir = request.app.state.settings.releases_dir
    meta_path = releases_dir / "android-latest.json"
    apk_path = releases_dir / "siki-latest.apk"
    if not meta_path.exists() or not apk_path.exists():
        return {"available": False}

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    return {
        "available": True,
        "version_code": int(meta.get("version_code", 0)),
        "version_name": str(meta.get("version_name", "")),
        "sha256": str(meta.get("sha256", "")),
        "size_bytes": apk_path.stat().st_size,
        "release_notes": str(meta.get("release_notes", "")),
        "download_url": "/v1/app/android/latest.apk",
    }


@router.api_route("/v1/app/android/latest.apk", methods=["GET", "HEAD"])
async def download_latest_android_apk(request: Request) -> FileResponse:
    """Stream the latest Android APK directly from the Siki server for 1-tap OTA updates."""
    import json

    releases_dir = request.app.state.settings.releases_dir
    apk_path = releases_dir / "siki-latest.apk"
    if not apk_path.exists():
        raise HTTPException(status_code=404, detail="No Android APK published on this server")

    filename = "Siki-latest.apk"
    meta_path = releases_dir / "android-latest.json"
    if meta_path.exists():
        try:
            ver = json.loads(meta_path.read_text(encoding="utf-8")).get("version_name", "")
            if ver:
                filename = f"Siki-v{ver}.apk"
        except Exception:
            pass

    return FileResponse(
        path=apk_path,
        media_type="application/vnd.android.package-archive",
        filename=filename,
    )


@router.post("/v1/voice-profile/enroll", dependencies=[Depends(require_api_key)])
async def enroll_voice_profile(
    request: Request,
    audio: UploadFile = File(...),
    label: str = Form(default="self"),
    is_self: bool = Form(default=True),
    device_type: str = Form(default=""),
) -> dict[str, object]:
    """Enroll a natural speech sample as a self voiceprint (supports per-device profiles)."""
    payload = await audio.read()
    if not payload:
        raise HTTPException(status_code=400, detail="Empty audio upload")

    verifier = request.app.state.speaker_verifier
    try:
        embedding, duration = verifier.extract_from_audio(payload)
    except AudioTooShortError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid audio: {exc}") from exc

    clean_dev = device_type.strip().lower()
    if is_self:
        profile_id = f"self_{clean_dev}" if clean_dev else "self"
    else:
        profile_id = f"spk_{uuid.uuid4().hex[:10]}"
    now = utc_now()
    profile = VoiceProfile(
        profile_id=profile_id,
        label=label,
        is_self=is_self,
        sample_duration_seconds=round(duration, 3),
        embedding=embedding.tolist(),
        created_at=now,
        updated_at=now,
    )
    saved = request.app.state.db.upsert_voice_profile(profile)
    return {
        "profile_id": saved.profile_id,
        "label": saved.label,
        "is_self": saved.is_self,
        "sample_duration_seconds": saved.sample_duration_seconds,
        "embedding_dim": len(saved.embedding),
    }


@router.post("/v1/voice-profile/enroll-from-chunk/{chunk_id}", dependencies=[Depends(require_api_key)])
async def enroll_voice_from_existing_chunk(
    request: Request,
    chunk_id: str,
    label: str = "self",
    start_ms: int | None = None,
    end_ms: int | None = None,
) -> dict[str, object]:
    """Enroll self voiceprint later from an already-recorded chunk (no live 30s talk required)."""
    from pathlib import Path

    chunk = request.app.state.db.get_chunk(chunk_id)
    if not chunk or not chunk.audio_path:
        raise HTTPException(status_code=404, detail="Audio chunk not found or already expired")

    audio_path = Path(chunk.audio_path)
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="Audio file no longer exists on disk")

    verifier = request.app.state.speaker_verifier
    try:
        embedding, duration = verifier.extract_from_wav(
            audio_path,
            start_ms=start_ms,
            end_ms=end_ms,
        )
    except AudioTooShortError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Cannot enroll from chunk: {exc}") from exc

    now = utc_now()
    profile = VoiceProfile(
        profile_id="self",
        label=label,
        is_self=True,
        sample_duration_seconds=round(duration, 3),
        embedding=embedding.tolist(),
        created_at=now,
        updated_at=now,
    )
    saved = request.app.state.db.upsert_voice_profile(profile)
    return {
        "profile_id": saved.profile_id,
        "source_chunk_id": chunk_id,
        "sample_duration_seconds": saved.sample_duration_seconds,
        "embedding_dim": len(saved.embedding),
    }


@router.post(
    "/v1/chunks/upload",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_api_key)],
)
async def upload_audio_chunk(
    request: Request,
    audio: UploadFile = File(...),
    session_id: str = Form(...),
    client_chunk_id: str | None = Form(default=None),
    device_type: DeviceType = Form(default=DeviceType.ANDROID_PHONE),
    started_at: str | None = Form(default=None),
    ended_at: str | None = Form(default=None),
    duration_seconds: float = Form(default=0.0),
) -> dict[str, object]:
    """Durably persist an uploaded VAD audio segment first, then enqueue async STT/analysis."""
    db = request.app.state.db
    if client_chunk_id:
        existing = db.get_chunk_by_client_id(client_chunk_id)
        if existing:
            return {
                "chunk_id": existing.chunk_id,
                "status": existing.status.value,
                "deduplicated": True,
                "expires_at": existing.expires_at.isoformat(),
            }

    payload = await audio.read()
    if not payload:
        raise HTTPException(status_code=400, detail="Empty audio upload")

    settings = request.app.state.settings
    chunk_id = f"chk_{uuid.uuid4().hex[:14]}"
    mime_type = audio.content_type or "audio/wav"

    # Non-negotiable invariant: atomic disk write + DB commit BEFORE any STT/LLM call
    saved_path, sha256, byte_size = request.app.state.audio_store.save_atomic(
        chunk_id, payload, mime_type
    )
    now = utc_now()
    start_dt = datetime.fromisoformat(started_at) if started_at else now
    if start_dt.tzinfo is None:
        start_dt = start_dt.replace(tzinfo=UTC)
    end_dt = datetime.fromisoformat(ended_at) if ended_at else now
    if end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=UTC)

    chunk = AudioChunk(
        chunk_id=chunk_id,
        client_chunk_id=client_chunk_id,
        session_id=session_id,
        device_type=device_type,
        started_at=start_dt,
        ended_at=end_dt,
        duration_seconds=max(0.0, duration_seconds),
        mime_type=mime_type,
        audio_path=str(saved_path),
        sha256=sha256,
        byte_size=byte_size,
        status=ChunkStatus.STORED,
        expires_at=now + timedelta(days=settings.audio_retention_days),
        created_at=now,
    )
    db.save_chunk(chunk)
    request.app.state.processor.enqueue(chunk.chunk_id)

    return {
        "chunk_id": chunk.chunk_id,
        "status": chunk.status.value,
        "deduplicated": False,
        "expires_at": chunk.expires_at.isoformat(),
    }


@router.api_route(
    "/v1/chunks/{chunk_id}/audio",
    methods=["GET", "HEAD"],
    dependencies=[Depends(require_api_key)],
)
async def stream_chunk_audio(request: Request, chunk_id: str) -> FileResponse:
    """Stream the raw recorded audio clip for playback (available until 7-day retention expiry)."""
    from pathlib import Path

    chunk = request.app.state.db.get_chunk(chunk_id)
    if not chunk or not chunk.audio_path:
        raise HTTPException(status_code=404, detail="Audio chunk not found or already expired")

    audio_path = Path(chunk.audio_path)
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="Audio file no longer exists on disk")

    media_type = chunk.mime_type or (
        "audio/mp4" if audio_path.suffix.lower() == ".m4a" else "audio/wav"
    )
    return FileResponse(
        path=audio_path,
        media_type=media_type,
        filename=audio_path.name,
    )


@router.post("/v1/forget", dependencies=[Depends(require_api_key)])
async def forget_recent_audio(
    request: Request,
    body: ForgetRequest,
) -> dict[str, object]:
    """One-tap privacy Forget: permanently remove audio, transcripts & handoffs from last N minutes."""
    deleted_count, audio_paths = request.app.state.db.forget_recent(minutes=body.minutes)
    files_removed = sum(
        1 for p in audio_paths if request.app.state.audio_store.delete_file(p)
    )
    return {
        "forgotten_minutes": body.minutes,
        "deleted_chunks": deleted_count,
        "deleted_audio_files": files_removed,
    }


@router.get("/v1/chunks/{chunk_id}", dependencies=[Depends(require_api_key)])
async def get_chunk_status(request: Request, chunk_id: str) -> dict[str, object]:
    chunk = request.app.state.db.get_chunk(chunk_id)
    if not chunk:
        raise HTTPException(status_code=404, detail="Chunk not found")
    return chunk.model_dump(mode="json")


@router.get("/v1/transcripts", dependencies=[Depends(require_api_key)])
async def list_transcripts(
    request: Request,
    limit: int = 20,
    self_only: bool = False,
    query: str | None = None,
) -> dict[str, object]:
    db = request.app.state.db
    transcripts = db.list_transcripts(limit=max(1, min(limit, 100)), self_only=self_only, query=query)
    items = []
    for tr in transcripts:
        analysis = db.get_analysis_for_transcript(tr.transcript_id)
        items.append(
            {
                "transcript": tr.model_dump(mode="json"),
                "analysis": analysis.model_dump(mode="json") if analysis else None,
            }
        )
    return {"items": items}


@router.get("/v1/handoffs", dependencies=[Depends(require_api_key)])
async def list_handoffs(
    request: Request,
    action_tier: ActionTier | None = None,
    approval_state: ApprovalState | None = None,
    limit: int = 50,
) -> dict[str, object]:
    handoffs = request.app.state.db.list_handoffs(
        action_tier=action_tier,
        approval_state=approval_state,
        limit=max(1, min(limit, 100)),
    )
    return {"items": [h.model_dump(mode="json") for h in handoffs]}


@router.post("/v1/handoffs/{handoff_id}/approve", dependencies=[Depends(require_api_key)])
async def approve_handoff(request: Request, handoff_id: str) -> dict[str, object]:
    """Android one-tap approval unlocking Tier 3 commit_action for MCP execution."""
    import asyncio

    updated = request.app.state.db.update_handoff_approval(handoff_id, ApprovalState.APPROVED)
    if not updated:
        raise HTTPException(status_code=404, detail="Handoff not found")
    notifier = getattr(request.app.state, "webhook_notifier", None)
    if notifier is not None and notifier.enabled:
        asyncio.create_task(notifier.notify(updated))
    duet_bridge = getattr(request.app.state, "duet_bridge", None)
    if duet_bridge is not None and duet_bridge.enabled:
        asyncio.create_task(duet_bridge.notify(updated))
    return updated.model_dump(mode="json")


@router.post("/v1/handoffs/{handoff_id}/reject", dependencies=[Depends(require_api_key)])
async def reject_handoff(request: Request, handoff_id: str) -> dict[str, object]:
    """Android one-tap rejection cancelling Tier 3 commit_action."""
    updated = request.app.state.db.update_handoff_approval(handoff_id, ApprovalState.REJECTED)
    if not updated:
        raise HTTPException(status_code=404, detail="Handoff not found")
    return updated.model_dump(mode="json")


@router.post("/v1/handoffs/{handoff_id}/run-prep", dependencies=[Depends(require_api_key)])
async def run_proactive_prep_now(request: Request, handoff_id: str) -> dict[str, object]:
    """Trigger read-only Claude CLI research on demand for a Tier 2 proactive_prep handoff."""
    runner = request.app.state.proactive_runner
    try:
        updated = await runner.run_for_handoff(handoff_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Handoff not found")
    return updated.model_dump(mode="json")


@router.get("/v1/duet-bridge/status", dependencies=[Depends(require_api_key)])
async def get_duet_bridge_status(request: Request) -> dict[str, object]:
    """Inspect live health of the direct macOS Claude Duet bridge."""
    duet_bridge = getattr(request.app.state, "duet_bridge", None)
    if duet_bridge is None:
        return {"enabled": False, "ok": False, "reason": "not_configured"}
    return await duet_bridge.check_health()


@router.post("/v1/handoffs/{handoff_id}/push-duet", dependencies=[Depends(require_api_key)])
async def push_handoff_to_duet_now(request: Request, handoff_id: str) -> dict[str, object]:
    """Directly push an eligible Tier 2 or approved Tier 3 handoff into Claude Duet."""
    handoff = request.app.state.db.get_handoff(handoff_id)
    if not handoff:
        raise HTTPException(status_code=404, detail="Handoff not found")
    if (
        handoff.action_tier == ActionTier.COMMIT_ACTION
        and handoff.approval_state != ApprovalState.APPROVED
    ):
        raise HTTPException(
            status_code=400,
            detail="Tier 3 commit_action requires user approval before pushing to Claude Duet",
        )
    duet_bridge = getattr(request.app.state, "duet_bridge", None)
    if duet_bridge is None or not duet_bridge.enabled:
        raise HTTPException(status_code=503, detail="Claude Duet direct bridge is not enabled")
    result = await duet_bridge.notify(handoff, force=True)
    return {"handoff_id": handoff_id, "delivery": result.to_dict()}


@router.get("/v1/memory/speech", dependencies=[Depends(require_api_key)])
async def get_speech_memory_status(request: Request, limit: int = 50) -> dict[str, object]:
    """Return learned adaptive speech memory terms, personal glossary, and calibration progress."""
    db = request.app.state.db
    terms = db.list_speech_memory_terms(limit=max(1, min(limit, 150)))
    corrections = db.list_corrections(limit=200)
    self_profile = db.get_self_voice_profile()
    return {
        "terms": [t.model_dump(mode="json") for t in terms],
        "total_corrections": len(corrections),
        "ground_truth_samples": len({c.chunk_id for c in corrections}),
        "self_voice_enrolled": self_profile is not None,
        "self_voice_seconds": self_profile.sample_duration_seconds if self_profile else 0.0,
    }


@router.post("/v1/memory/speech/terms", dependencies=[Depends(require_api_key)])
async def upsert_glossary_term_route(
    request: Request,
    body: UpsertGlossaryTermRequest,
) -> dict[str, object]:
    """Register or update a personal proper noun / person entry for STT & AI polishing."""
    clean_term = body.term.strip()
    if not clean_term:
        raise HTTPException(status_code=400, detail="term must not be empty")
    saved = request.app.state.db.upsert_glossary_term(
        clean_term,
        category=body.category,
        description=body.description,
        aliases=body.aliases,
        confused_forms=body.confused_forms,
    )
    return saved.model_dump(mode="json")


@router.delete("/v1/memory/speech/terms/{term}", dependencies=[Depends(require_api_key)])
async def delete_glossary_term_route(request: Request, term: str) -> dict[str, object]:
    deleted = request.app.state.db.delete_speech_term(term)
    if not deleted:
        raise HTTPException(status_code=404, detail="Speech memory term not found")
    return {"deleted": True, "term": term}


@router.post(
    "/v1/transcripts/{transcript_id}/calibrate",
    dependencies=[Depends(require_api_key)],
)
async def calibrate_transcript(
    request: Request,
    transcript_id: str,
    body: CalibrateTranscriptRequest,
) -> dict[str, object]:
    """Week-1 Calibration: learn confused Korean terms & adaptively refine self voiceprint."""
    from pathlib import Path

    db = request.app.state.db
    tr = db.get_transcript(transcript_id)
    if not tr:
        raise HTTPException(status_code=404, detail="Transcript not found")

    original_text = tr.full_text
    corrected_text = body.corrected_text.strip() if body.corrected_text is not None else original_text
    pairs = extract_correction_pairs(original_text, corrected_text)

    learned_terms = []
    for pair in pairs:
        learned = db.learn_speech_term(
            pair.right,
            confused_form=pair.wrong,
            weight_delta=1.5,
            source="correction",
        )
        learned_terms.append(learned.model_dump(mode="json"))

    correction = TranscriptCorrection(
        correction_id=f"cor_{uuid.uuid4().hex[:12]}",
        transcript_id=tr.transcript_id,
        chunk_id=tr.chunk_id,
        original_text=original_text,
        corrected_text=corrected_text,
        diff_pairs=[{"wrong": p.wrong, "right": p.right} for p in pairs],
        is_self_confirmed=body.is_self_confirmed,
    )
    db.save_correction(correction)

    updated_tr = db.update_transcript_text_and_self(
        transcript_id,
        full_text=corrected_text,
        has_self_speech=body.is_self_confirmed,
    )

    voiceprint_updated = False
    negative_profile_saved = False
    if body.is_self_confirmed is True:
        chunk = db.get_chunk(tr.chunk_id)
        if chunk and chunk.audio_path and Path(chunk.audio_path).exists():
            try:
                emb, dur = request.app.state.speaker_verifier.extract_from_audio(Path(chunk.audio_path))
                target_profile_id = f"self_{chunk.device_type.value}"
                all_profiles = db.list_voice_profiles()
                matching_profile = next(
                    (
                        p
                        for p in all_profiles
                        if p.profile_id == target_profile_id and len(p.embedding) == len(emb)
                    ),
                    None,
                ) or next(
                    (p for p in all_profiles if p.is_self and len(p.embedding) == len(emb)),
                    None,
                )
                now = utc_now()
                if matching_profile is None:
                    db.upsert_voice_profile(
                        VoiceProfile(
                            profile_id=target_profile_id,
                            label=f"self ({chunk.device_type.value})",
                            is_self=True,
                            sample_duration_seconds=round(dur, 3),
                            embedding=emb.tolist(),
                            created_at=now,
                            updated_at=now,
                        )
                    )
                else:
                    blended, total_secs = blend_voiceprint(
                        matching_profile.embedding,
                        matching_profile.sample_duration_seconds,
                        emb,
                        dur,
                    )
                    db.upsert_voice_profile(
                        VoiceProfile(
                            profile_id=matching_profile.profile_id,
                            label=matching_profile.label,
                            is_self=True,
                            sample_duration_seconds=total_secs,
                            embedding=blended,
                            created_at=matching_profile.created_at,
                            updated_at=now,
                        )
                    )
                voiceprint_updated = True
            except AudioTooShortError:
                pass
    elif body.is_self_confirmed is False:
        chunk = db.get_chunk(tr.chunk_id)
        distinct_speakers = {s.speaker_id for s in tr.segments if s.text.strip()}
        if (
            len(distinct_speakers) <= 1
            and chunk
            and chunk.audio_path
            and Path(chunk.audio_path).exists()
        ):
            try:
                from siki.speaker.matcher import cosine_distance

                emb, dur = request.app.state.speaker_verifier.extract_from_audio(Path(chunk.audio_path))
                self_profiles = [
                    p for p in db.list_voice_profiles() if p.is_self and len(p.embedding) == len(emb)
                ]
                poison_guard = request.app.state.speaker_verifier.threshold + 0.03
                too_close_to_self = bool(
                    self_profiles
                    and min(cosine_distance(emb, p.embedding) for p in self_profiles) < poison_guard
                )
                if not too_close_to_self:
                    now = utc_now()
                    db.upsert_voice_profile(
                        VoiceProfile(
                            profile_id=f"other_{tr.chunk_id}",
                            label="주변 사람 (피드백)",
                            is_self=False,
                            sample_duration_seconds=round(dur, 3),
                            embedding=emb.tolist(),
                            created_at=now,
                            updated_at=now,
                        )
                    )
                    db.prune_negative_voice_profiles(max_count=12)
                    negative_profile_saved = True
            except AudioTooShortError:
                pass

    return {
        "correction_id": correction.correction_id,
        "learned_pairs": correction.diff_pairs,
        "learned_terms": learned_terms,
        "voiceprint_updated": voiceprint_updated,
        "negative_profile_saved": negative_profile_saved,
        "transcript": updated_tr.model_dump(mode="json") if updated_tr else None,
    }


@router.post(
    "/v1/transcripts/{transcript_id}/retranscribe",
    dependencies=[Depends(require_api_key)],
)
async def retranscribe_with_memory(request: Request, transcript_id: str) -> dict[str, object]:
    """Re-run STT on an existing audio chunk using the latest Adaptive Speech Memory."""
    db = request.app.state.db
    tr = db.get_transcript(transcript_id)
    if not tr:
        raise HTTPException(status_code=404, detail="Transcript not found")

    chunk = db.get_chunk(tr.chunk_id)
    if not chunk or not chunk.audio_path:
        raise HTTPException(status_code=404, detail="Original audio already expired or missing")

    new_tr = await request.app.state.processor.process_chunk(tr.chunk_id, bypass_pre_gate=True)
    if not new_tr:
        raise HTTPException(status_code=500, detail="Retranscription failed")

    return {
        "active_memory_terms": [t.term for t in db.list_speech_memory_terms(limit=25)],
        "transcript": new_tr.model_dump(mode="json"),
    }


# ------------------------------------------------------------------
# Conversation Episodes & Memory Palace API
# ------------------------------------------------------------------


@router.get("/v1/episodes", dependencies=[Depends(require_api_key)])
async def list_episodes_route(
    request: Request,
    limit: int = 25,
    include_open: bool = True,
    include_merged: bool = False,
    room_id: str | None = None,
    query: str | None = None,
) -> dict[str, object]:
    """List topic-assembled conversation episodes instead of fragmented raw chunks."""
    db = request.app.state.db
    status_filter = None if include_open else EpisodeStatus.FINALIZED
    episodes = db.list_episodes(
        limit=max(1, min(limit, 100)),
        status=status_filter,
        room_id=room_id,
        include_merged=include_merged,
        query=query,
    )
    items = []
    for ep in episodes:
        room = db.get_memory_room(ep.room_id) if ep.room_id else None
        items.append(
            {
                "episode": ep.model_dump(mode="json"),
                "room": room.model_dump(mode="json") if room else None,
            }
        )
    return {"items": items}


@router.get("/v1/episodes/{episode_id}", dependencies=[Depends(require_api_key)])
async def get_episode_detail(request: Request, episode_id: str) -> dict[str, object]:
    db = request.app.state.db
    ep = db.get_episode(episode_id)
    if not ep:
        raise HTTPException(status_code=404, detail="Episode not found")
    room = db.get_memory_room(ep.room_id) if ep.room_id else None
    transcripts = db.get_transcripts_by_ids(ep.transcript_ids)
    facts = db.list_memory_facts(episode_id=ep.episode_id, include_superseded=True, limit=50)
    return {
        "episode": ep.model_dump(mode="json"),
        "room": room.model_dump(mode="json") if room else None,
        "transcripts": [t.model_dump(mode="json") for t in transcripts],
        "facts": [f.model_dump(mode="json") for f in facts],
    }


@router.patch("/v1/episodes/{episode_id}", dependencies=[Depends(require_api_key)])
async def update_episode_route(
    request: Request,
    episode_id: str,
    body: UpdateEpisodeRequest,
) -> dict[str, object]:
    """Edit Memory Palace episode title/summary/polished text and auto-learn vocabulary from diffs."""
    db = request.app.state.db
    ep = db.get_episode(episode_id)
    if not ep:
        raise HTTPException(status_code=404, detail="Episode not found")

    learned_pairs: list[dict[str, str]] = []
    new_polished = ep.polished_text
    if body.polished_text is not None:
        new_polished = body.polished_text.strip()
        base_text = (ep.polished_text or ep.combined_text).strip()
        if body.learn_from_edits and base_text and new_polished and base_text != new_polished:
            pairs = extract_correction_pairs(base_text, new_polished)
            for pair in pairs:
                db.learn_speech_term(
                    pair.right,
                    confused_form=pair.wrong,
                    weight_delta=1.5,
                    source="palace_edit",
                )
            learned_pairs = [{"wrong": p.wrong, "right": p.right} for p in pairs]
            if learned_pairs:
                first_tr_id = ep.transcript_ids[0] if ep.transcript_ids else episode_id
                first_tr = db.get_transcript(first_tr_id) if ep.transcript_ids else None
                db.save_correction(
                    TranscriptCorrection(
                        correction_id=f"cor_{uuid.uuid4().hex[:12]}",
                        transcript_id=first_tr_id,
                        chunk_id=first_tr.chunk_id if first_tr else episode_id,
                        original_text=base_text,
                        corrected_text=new_polished,
                        diff_pairs=learned_pairs,
                        is_self_confirmed=None,
                    )
                )

    new_title = body.title.strip()[:60] if body.title is not None and body.title.strip() else ep.title
    new_summary = body.summary.strip() if body.summary is not None else ep.summary
    updated = db.save_episode(
        ep.model_copy(
            update={
                "title": new_title,
                "summary": new_summary,
                "polished_text": new_polished,
                "updated_at": utc_now(),
            }
        )
    )
    return {
        "episode": updated.model_dump(mode="json"),
        "learned_pairs": learned_pairs,
    }


@router.post("/v1/episodes/flush", dependencies=[Depends(require_api_key)])
async def flush_open_episodes_route(
    request: Request,
    body: FlushEpisodesRequest | None = None,
) -> dict[str, object]:
    """Finalize open episodes right away (useful after ending a conversation or in tests)."""
    force = body.force if body is not None else True
    results = await request.app.state.processor.flush_episodes(force=force)
    return {
        "finalized_count": len(results),
        "items": [
            {
                "episode": r.episode.model_dump(mode="json"),
                "room": r.room.model_dump(mode="json"),
                "continuity_action": r.continuity_action.value,
                "handoff_count": len(r.handoffs),
                "fact_count": len(r.new_facts),
            }
            for r in results
        ],
    }


@router.post(
    "/v1/episodes/{source_episode_id}/merge/{target_episode_id}",
    dependencies=[Depends(require_api_key)],
)
async def merge_episodes_route(
    request: Request,
    source_episode_id: str,
    target_episode_id: str,
) -> dict[str, object]:
    """Manually merge two episodes into one unified topic episode and refresh Memory Palace."""
    res = await request.app.state.memory_palace.merge_episodes(source_episode_id, target_episode_id)
    if not res:
        raise HTTPException(status_code=404, detail="One or both episodes not found")
    return {
        "episode": res.episode.model_dump(mode="json"),
        "room": res.room.model_dump(mode="json"),
        "fact_count": len(res.new_facts),
    }


@router.get("/v1/memory/palace/rooms", dependencies=[Depends(require_api_key)])
async def list_memory_palace_rooms(
    request: Request,
    limit: int = 30,
    domain: str | None = None,
    query: str | None = None,
) -> dict[str, object]:
    """List living topic rooms in the user's Memory Palace."""
    db = request.app.state.db
    rooms = db.list_memory_rooms(limit=max(1, min(limit, 100)), domain=domain, query=query)
    items = []
    for room in rooms:
        facts = db.list_memory_facts(room_id=room.room_id, include_superseded=False, limit=6)
        items.append(
            {
                "room": room.model_dump(mode="json"),
                "active_facts": [f.model_dump(mode="json") for f in facts],
            }
        )
    return {"items": items}


@router.get("/v1/memory/palace/rooms/{room_id}", dependencies=[Depends(require_api_key)])
async def get_memory_palace_room_detail(
    request: Request,
    room_id: str,
    include_superseded: bool = False,
) -> dict[str, object]:
    db = request.app.state.db
    room = db.get_memory_room(room_id)
    if not room:
        raise HTTPException(status_code=404, detail="Memory room not found")
    facts = db.list_memory_facts(room_id=room_id, include_superseded=include_superseded, limit=100)
    episodes = db.list_episodes(room_id=room_id, status=EpisodeStatus.FINALIZED, limit=30)
    return {
        "room": room.model_dump(mode="json"),
        "facts": [f.model_dump(mode="json") for f in facts],
        "episodes": [e.model_dump(mode="json") for e in episodes],
    }


@router.patch("/v1/memory/palace/rooms/{room_id}", dependencies=[Depends(require_api_key)])
async def update_memory_palace_room(
    request: Request,
    room_id: str,
    body: UpdateMemoryRoomRequest,
) -> dict[str, object]:
    updated = request.app.state.db.update_memory_room_fields(
        room_id,
        title=body.title,
        domain=body.domain,
        living_summary=body.living_summary,
        keywords=body.keywords,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Memory room not found")
    return updated.model_dump(mode="json")


@router.post(
    "/v1/memory/palace/rooms/{source_room_id}/merge/{target_room_id}",
    dependencies=[Depends(require_api_key)],
)
async def merge_memory_palace_rooms(
    request: Request,
    source_room_id: str,
    target_room_id: str,
) -> dict[str, object]:
    merged = request.app.state.db.merge_memory_rooms(source_room_id, target_room_id)
    if not merged:
        raise HTTPException(status_code=404, detail="One or both memory rooms not found")
    return merged.model_dump(mode="json")


@router.get("/v1/memory/palace/search", dependencies=[Depends(require_api_key)])
async def search_memory_palace_route(
    request: Request,
    query: str,
    limit: int = 10,
) -> dict[str, object]:
    return request.app.state.db.search_memory_palace(query, limit=max(1, min(limit, 50)))


@router.patch("/v1/memory/palace/facts/{fact_id}", dependencies=[Depends(require_api_key)])
async def update_memory_fact_route(
    request: Request,
    fact_id: str,
    body: UpdateMemoryFactRequest,
) -> dict[str, object]:
    """Edit an accumulated Memory Palace fact and auto-learn terminology corrections from diffs."""
    from siki.domain.models import MemoryFactKind

    db = request.app.state.db
    existing = db.get_memory_fact(fact_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Memory fact not found")

    parsed_kind: MemoryFactKind | None = None
    if body.kind is not None and body.kind.strip():
        try:
            parsed_kind = MemoryFactKind(body.kind.strip().lower())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid fact kind: {body.kind}") from exc

    learned_pairs: list[dict[str, str]] = []
    if body.learn_from_edits and body.content is not None:
        new_content = body.content.strip()
        if new_content and new_content != existing.content:
            pairs = extract_correction_pairs(existing.content, new_content)
            for pair in pairs:
                db.learn_speech_term(
                    pair.right,
                    confused_form=pair.wrong,
                    weight_delta=1.5,
                    source="palace_edit",
                )
            learned_pairs = [{"wrong": p.wrong, "right": p.right} for p in pairs]

    updated = db.update_memory_fact(
        fact_id,
        content=body.content,
        kind=parsed_kind,
        fact_key=body.fact_key,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Memory fact not found")

    # Refresh parent room's living summary from active facts
    active_facts = db.list_memory_facts(room_id=updated.room_id, include_superseded=False, limit=12)
    non_prep = [f.content for f in active_facts if f.kind != MemoryFactKind.PREP_RESULT]
    if non_prep:
        db.update_memory_room_fields(
            updated.room_id,
            living_summary=" / ".join(dict.fromkeys(non_prep[:4]))[:480],
        )

    return {
        "fact": updated.model_dump(mode="json"),
        "learned_pairs": learned_pairs,
    }


@router.delete("/v1/memory/palace/facts/{fact_id}", dependencies=[Depends(require_api_key)])
async def delete_memory_fact_route(request: Request, fact_id: str) -> dict[str, object]:
    deleted = request.app.state.db.delete_memory_fact(fact_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory fact not found")
    return {"deleted": True, "fact_id": fact_id}


@router.post("/v1/capture/suppression", dependencies=[Depends(require_api_key)])
async def report_capture_suppression(
    request: Request,
    body: CaptureSuppressionRequest,
) -> dict[str, object]:
    """Report Mac dictation mic activity (e.g. Genspark Speakly) to skip duplicate phone chunks."""
    tracker = request.app.state.suppression
    return tracker.report_state(
        active=body.active,
        app_bundle_id=body.app_bundle_id,
        source=body.source,
        observed_at=body.observed_at,
    )


@router.get("/v1/capture/suppression", dependencies=[Depends(require_api_key)])
async def get_capture_suppression_status(request: Request) -> dict[str, object]:
    """Return active Mac dictation suppression state and skipped chunk count."""
    return request.app.state.suppression.status()


@router.post("/v1/decision/evaluate", dependencies=[Depends(require_api_key)])
async def evaluate_utterance_decision(
    request: Request,
    body: EvaluateUtteranceRequest,
) -> dict[str, object]:
    """Run the active DecisionGate (Jev or Default) on a sample Korean utterance for live tuning."""
    gate = request.app.state.decision_gate
    decision = await gate.assess_utterance(body.text, body.recent_utterances)
    return {
        "backend": gate.name,
        "decision": decision.model_dump(mode="json"),
    }
