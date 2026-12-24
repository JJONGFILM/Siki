"""FastAPI application factory with embedded MCP server and decoupled audio worker."""

from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from siki.analysis.duet_bridge import ClaudeDuetMacBridge
from siki.analysis.engine import AnalysisEngine
from siki.analysis.proactive_runner import ProactivePrepRunner
from siki.analysis.webhook_notifier import HandoffWebhookNotifier
from siki.api.routes import router
from siki.config import SikiSettings
from siki.decision.base import DecisionGate
from siki.decision.default_gate import DefaultDecisionGate
from siki.decision.fast_lane import FastLaneService
from siki.decision.jev_gate import JevDecisionGate
from siki.mcp.server import create_mcp_server
from siki.memory.palace import MemoryPalaceEngine
from siki.pipeline.processor import AudioPipelineProcessor
from siki.pipeline.suppression import DictationSuppressionTracker
from siki.speaker.verifier import (
    SherpaCampplusExtractor,
    SpeakerVerifier,
    SpectralVoiceprintExtractor,
)
from siki.storage.audio_store import AudioStore
from siki.storage.database import SikiDatabase
from siki.stt.base import Transcriber
from siki.stt.polisher import TranscriptPolisher
from siki.stt.registry import build_transcriber

logger = logging.getLogger(__name__)


def create_app(
    settings: SikiSettings | None = None,
    *,
    transcriber: Transcriber | None = None,
    decision_gate: DecisionGate | None = None,
    mount_mcp: bool = True,
) -> FastAPI:
    cfg = settings or SikiSettings()
    db = SikiDatabase(cfg.db_path)
    audio_store = AudioStore(cfg.audio_dir)
    stt = transcriber or build_transcriber(cfg)
    if cfg.speaker_backend == "sherpa_campplus":
        try:
            import sherpa_onnx  # noqa: F401

            extractor = SherpaCampplusExtractor(cfg.data_dir / "models")
        except ImportError:
            extractor = SpectralVoiceprintExtractor()
    else:
        extractor = SpectralVoiceprintExtractor()

    speaker_verifier = SpeakerVerifier(
        min_seconds=cfg.speaker_min_seconds,
        threshold=cfg.speaker_match_threshold,
        margin=cfg.speaker_match_margin,
        extractor=extractor,
    )
    analysis_engine = AnalysisEngine(cfg)
    if decision_gate is not None:
        gate = decision_gate
    elif cfg.decision_backend == "jev" or (
        cfg.decision_backend == "auto" and bool(cfg.jev_api_key.strip())
    ):
        gate = JevDecisionGate(cfg, fallback=DefaultDecisionGate(cfg))
    else:
        gate = DefaultDecisionGate(cfg)

    polisher = TranscriptPolisher(cfg)
    memory_palace = MemoryPalaceEngine(
        settings=cfg,
        db=db,
        analysis_engine=analysis_engine,
        decision_gate=gate,
        polisher=polisher,
    )
    fast_lane = FastLaneService(
        settings=cfg,
        db=db,
        decision_gate=gate,
    )
    proactive_runner = ProactivePrepRunner(cfg, db, memory_palace=memory_palace)
    webhook_notifier = HandoffWebhookNotifier(cfg)
    duet_bridge = ClaudeDuetMacBridge(cfg)
    suppression = DictationSuppressionTracker()
    processor = AudioPipelineProcessor(
        settings=cfg,
        db=db,
        audio_store=audio_store,
        transcriber=stt,
        speaker_verifier=speaker_verifier,
        analysis_engine=analysis_engine,
        memory_palace=memory_palace,
        fast_lane=fast_lane,
        polisher=polisher,
        proactive_runner=proactive_runner,
        webhook_notifier=webhook_notifier,
        duet_bridge=duet_bridge,
        suppression=suppression,
    )
    mcp_server = create_mcp_server(db)
    mcp_http_app = (
        mcp_server.streamable_http_app(
            host=cfg.host,
            stateless_http=True,
            json_response=True,
        )
        if mount_mcp
        else None
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        _raise_open_file_limit()
        await processor.start()
        try:
            if mcp_http_app is not None:
                async with mcp_server.session_manager.run():
                    yield
            else:
                yield
        finally:
            await processor.stop()
            db.close()

    app = FastAPI(
        title="Siki Server",
        version="0.1.0",
        description="Self-hostable Korean ambient voice intelligence & MCP agent hub",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.db = db
    app.state.audio_store = audio_store
    app.state.transcriber = stt
    app.state.polisher = polisher
    app.state.speaker_verifier = speaker_verifier
    app.state.analysis_engine = analysis_engine
    app.state.decision_gate = gate
    app.state.memory_palace = memory_palace
    app.state.fast_lane = fast_lane
    app.state.proactive_runner = proactive_runner
    app.state.webhook_notifier = webhook_notifier
    app.state.duet_bridge = duet_bridge
    app.state.suppression = suppression
    app.state.processor = processor
    app.state.mcp_server = mcp_server

    app.include_router(router)
    if mcp_http_app is not None:
        # MCPServer's streamable_http_app already registers its route at `/mcp`
        protected_mcp = _wrap_mcp_token_guard(mcp_http_app, cfg.mcp_token)
        app.mount("/", protected_mcp)

    if cfg.mcp_token:
        app.add_middleware(_RemoteTunnelIngressGuard, mcp_token=cfg.mcp_token)
    return app


def _raise_open_file_limit(target: int = 8192) -> None:
    """Lift launchd's 256-descriptor default.

    Once descriptors run out, every upload fails, and uvloop leaks the descriptors of each
    subprocess it cannot spawn, so the server never recovers without a restart.
    """
    try:
        import resource
    except ImportError:  # Windows
        return
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    wanted = target if hard == resource.RLIM_INFINITY else min(target, hard)
    if soft == resource.RLIM_INFINITY or soft >= wanted:
        return
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))
    except (OSError, ValueError):
        logger.warning("Could not raise open file limit from %d to %d", soft, wanted, exc_info=True)


class _RemoteTunnelIngressGuard:
    """When accessed through a public HTTPS tunnel (Cloudflare/Tailscale Funnel),
    ONLY expose the token-authenticated MCP endpoint and hide all local web/API routes.
    """

    def __init__(self, app: ASGIApp, *, mcp_token: str) -> None:
        self.app = app
        self.mcp_token = mcp_token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        is_public_proxy = (
            b"cf-connecting-ip" in headers
            or b"x-forwarded-for" in headers
            or b"x-forwarded-host" in headers
        )
        if not is_public_proxy:
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path == "/mcp" or path.startswith("/mcp/"):
            await self.app(scope, receive, send)
            return

        # Never expose local Web UI, OTA APK, or REST API routes on a public tunnel
        resp = JSONResponse({"detail": "Not Found"}, status_code=404)
        await resp(scope, receive, send)


def _wrap_mcp_token_guard(mcp_app: ASGIApp, mcp_token: str) -> ASGIApp:
    """Protect Remote HTTPS MCP endpoints (e.g., Claude Duet via Cloudflare Tunnel / Funnel).

    - Supports `/mcp/<SIKI_MCP_TOKEN>` (ideal for Claude.ai Custom Connectors URL).
    - Supports `Authorization: Bearer <SIKI_MCP_TOKEN>` on `/mcp`.
    - Direct local/Tailnet requests without proxy headers continue working cleanly.
    """
    if not mcp_token:
        return mcp_app

    async def guard(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await mcp_app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path.startswith("/mcp/"):
            supplied = path[len("/mcp/") :].strip("/")
            if not supplied or not hmac.compare_digest(supplied, mcp_token):
                resp = JSONResponse({"detail": "Invalid MCP token"}, status_code=401)
                await resp(scope, receive, send)
                return
            if scope.get("method") == "GET":
                # Stateless Streamable HTTP does not keep a server-initiated SSE stream open;
                # per MCP 2025-03-26 spec, return 405 immediately so proxies never hang/502.
                resp = JSONResponse(
                    {"detail": "Method Not Allowed"},
                    status_code=405,
                    headers={"Allow": "POST"},
                )
                await resp(scope, receive, send)
                return
            rewritten = dict(scope)
            rewritten["path"] = "/mcp"
            rewritten["raw_path"] = b"/mcp"
            await mcp_app(rewritten, receive, send)
            return

        if path == "/mcp":
            headers = {k.lower(): v for k, v in scope.get("headers", [])}
            auth = headers.get(b"authorization", b"").decode("latin1")
            bearer_ok = auth.startswith("Bearer ") and hmac.compare_digest(
                auth[len("Bearer ") :].strip(), mcp_token
            )
            forwarded = (
                b"cf-connecting-ip" in headers
                or b"x-forwarded-for" in headers
                or b"x-forwarded-host" in headers
            )
            if forwarded and not bearer_ok:
                resp = JSONResponse({"detail": "MCP token required for remote access"}, status_code=401)
                await resp(scope, receive, send)
                return

        await mcp_app(scope, receive, send)

    return guard


app = create_app()
