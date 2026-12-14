"""Embedded Siki MCP Server (stdio & Streamable HTTP) for Grok Bot, Claude Duet, Pickle & Dot."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from siki.analysis.engine import build_handoff_envelope
from siki.config import SikiSettings
from siki.domain.models import (
    ActionTier,
    ApprovalState,
    DeliveryStatus,
    EpisodeStatus,
    MemoryFact,
    MemoryFactKind,
    MemoryFactStatus,
    TargetAgent,
)
from siki.storage.database import SikiDatabase


def create_mcp_server(db: SikiDatabase) -> MCPServer:
    """Build the Siki MCPServer bound to a SikiDatabase instance."""
    mcp = MCPServer(
        name="siki",
        instructions=(
            "Siki is the user's Korean ambient voice intelligence hub and personal Memory Palace. "
            "Prefer `list_memory_rooms`, `get_memory_room`, `search_memory_palace`, and `list_episodes` "
            "to read topic-organized knowledge and full conversations instead of fragmented chunks. "
            "You can also use `get_recent_transcripts` or `search_voice_memory` for raw utterances. "
            "Tier 2 (`proactive_prep`) items have `execution_allowed=false`: research, draft, "
            "and proactively propose ideas ONLY — never commit bookings, payments, or external sends. "
            "When you finish Tier 2 prep, call `report_prep_result` so findings are saved to the palace. "
            "Tier 3 (`commit_action`) items may ONLY be executed after the user approves them via "
            "Android notification and you claim them with `claim_approved_handoff`."
        ),
    )

    @mcp.tool()
    def get_recent_transcripts(
        limit: int = 10,
        self_only: bool = False,
        summary_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Get recent voice transcripts and summaries. Set summary_only=True to save tokens."""
        transcripts = db.list_transcripts(limit=max(1, min(limit, 50)), self_only=self_only)
        items: list[dict[str, Any]] = []
        for tr in transcripts:
            analysis = db.get_analysis_for_transcript(tr.transcript_id)
            card: dict[str, Any] = {
                "transcript_id": tr.transcript_id,
                "session_id": tr.session_id,
                "kind": tr.kind.value,
                "language": tr.language,
                "has_self_speech": tr.has_self_speech,
                "created_at": tr.created_at.isoformat(),
                "summary": analysis.summary if analysis else tr.full_text[:160],
                "schedule_items": [s.model_dump() for s in analysis.schedule_items] if analysis else [],
                "task_items": [t.model_dump() for t in analysis.task_items] if analysis else [],
            }
            if not summary_only:
                card["full_text"] = tr.full_text
                card["segments"] = [s.model_dump() for s in tr.segments]
            items.append(card)
        return items

    @mcp.tool()
    def search_voice_memory(
        query: str,
        limit: int = 10,
        self_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Search recorded Korean voice transcripts by keyword."""
        matches = db.list_transcripts(
            limit=max(1, min(limit, 50)),
            self_only=self_only,
            query=query,
        )
        return [
            {
                "transcript_id": tr.transcript_id,
                "created_at": tr.created_at.isoformat(),
                "kind": tr.kind.value,
                "has_self_speech": tr.has_self_speech,
                "full_text": tr.full_text,
            }
            for tr in matches
        ]

    @mcp.tool()
    def list_proactive_prep_items(
        target_agent: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """List Tier 2 proactive_prep items (execution_allowed=False: research/draft/propose only)."""
        agent_enum = TargetAgent(target_agent) if target_agent else None
        handoffs = db.list_handoffs(
            action_tier=ActionTier.PROACTIVE_PREP,
            delivery_status=DeliveryStatus.READY,
            target_agent=agent_enum,
            limit=max(1, min(limit, 50)),
        )
        return [h.model_dump(mode="json") for h in handoffs]

    @mcp.tool()
    def report_prep_result(
        handoff_id: str,
        result_summary: str,
    ) -> dict[str, Any]:
        """Report proactive research/draft results prepared for the user and archive into Memory Palace."""
        import uuid

        updated = db.report_handoff_result(
            handoff_id,
            status=DeliveryStatus.COMPLETED,
            result_summary=result_summary,
        )
        if not updated:
            return {"error": f"Handoff {handoff_id} not found"}
        mem_ctx = updated.structured_payload.get("memory_context")
        room_id = (
            mem_ctx.get("room_id")
            if isinstance(mem_ctx, dict)
            else updated.structured_payload.get("room_id")
        )
        episode_id = (
            mem_ctx.get("episode_id")
            if isinstance(mem_ctx, dict)
            else updated.structured_payload.get("episode_id")
        )
        if isinstance(room_id, str) and db.get_memory_room(room_id) and result_summary.strip():
            db.save_memory_fact(
                MemoryFact(
                    fact_id=f"mf_{uuid.uuid4().hex[:12]}",
                    room_id=room_id,
                    episode_id=episode_id if isinstance(episode_id, str) else None,
                    kind=MemoryFactKind.PREP_RESULT,
                    status=MemoryFactStatus.ACTIVE,
                    content=result_summary.strip()[:600],
                    fact_key="",
                    source_excerpt=updated.instruction[:160],
                )
            )
            db.update_memory_room_fields(room_id)
        return updated.model_dump(mode="json")

    @mcp.tool()
    def list_approved_actions(
        target_agent: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """List ONLY Tier 3 commit_action handoffs explicitly approved by the user."""
        agent_enum = TargetAgent(target_agent) if target_agent else None
        handoffs = db.list_handoffs(
            action_tier=ActionTier.COMMIT_ACTION,
            approval_state=ApprovalState.APPROVED,
            delivery_status=DeliveryStatus.READY,
            target_agent=agent_enum,
            limit=max(1, min(limit, 50)),
        )
        return [h.model_dump(mode="json") for h in handoffs]

    @mcp.tool()
    def claim_approved_handoff(handoff_id: str) -> dict[str, Any]:
        """Atomically claim a user-approved Tier 3 handoff before real-world execution."""
        claimed = db.claim_approved_handoff(handoff_id)
        if not claimed:
            return {
                "claimed": False,
                "error": "Handoff is not approved, already claimed, or does not exist.",
            }
        return {"claimed": True, "handoff": claimed.model_dump(mode="json")}

    @mcp.tool()
    def report_handoff_result(
        handoff_id: str,
        success: bool,
        result_summary: str,
    ) -> dict[str, Any]:
        """Report execution outcome of a claimed Tier 3 handoff."""
        status = DeliveryStatus.COMPLETED if success else DeliveryStatus.FAILED
        updated = db.report_handoff_result(
            handoff_id,
            status=status,
            result_summary=result_summary,
        )
        if not updated:
            return {"error": f"Handoff {handoff_id} not found"}
        return updated.model_dump(mode="json")

    @mcp.tool()
    def create_handoff_proposal(
        transcript_id: str,
        target_agent: str,
        action_tier: str,
        instruction: str,
        source_excerpt: str = "",
    ) -> dict[str, Any]:
        """Register a Tier 2 prep or Tier 3 approval request from an external agent (Passthrough mode)."""
        if not db.get_transcript(transcript_id):
            return {"error": f"Transcript {transcript_id} not found"}
        envelope = build_handoff_envelope(
            transcript_id=transcript_id,
            target_agent=TargetAgent(target_agent),
            action_tier=ActionTier(action_tier),
            instruction=instruction,
            source_excerpt=source_excerpt,
        )
        saved = db.save_handoff(envelope)
        return saved.model_dump(mode="json")

    @mcp.tool()
    def get_speech_memory(limit: int = 30) -> list[dict[str, Any]]:
        """List personalized Korean terms & confusion pairs learned from the user's Week-1 calibration."""
        terms = db.list_speech_memory_terms(limit=max(1, min(limit, 100)))
        return [t.model_dump(mode="json") for t in terms]

    @mcp.tool()
    def list_memory_rooms(
        limit: int = 20,
        domain: str | None = None,
        query: str | None = None,
    ) -> list[dict[str, Any]]:
        """List topic rooms in the user's Memory Palace (e.g., Tokyo travel, work projects, preferences)."""
        rooms = db.list_memory_rooms(
            limit=max(1, min(limit, 100)),
            domain=domain,
            query=query,
        )
        return [r.model_dump(mode="json") for r in rooms]

    @mcp.tool()
    def get_memory_room(
        room_id: str,
        include_superseded: bool = False,
    ) -> dict[str, Any]:
        """Read a full Memory Palace room: living summary, active facts, prep results, and episodes."""
        room = db.get_memory_room(room_id)
        if not room:
            return {"error": f"Memory room {room_id} not found"}
        facts = db.list_memory_facts(
            room_id=room_id,
            include_superseded=include_superseded,
            limit=100,
        )
        episodes = db.list_episodes(
            room_id=room_id,
            status=EpisodeStatus.FINALIZED,
            limit=20,
        )
        return {
            "room": room.model_dump(mode="json"),
            "facts": [f.model_dump(mode="json") for f in facts],
            "episodes": [
                {
                    "episode_id": ep.episode_id,
                    "title": ep.title,
                    "summary": ep.summary,
                    "started_at": ep.started_at.isoformat(),
                    "ended_at": ep.ended_at.isoformat(),
                    "transcript_count": len(ep.transcript_ids),
                }
                for ep in episodes
            ],
        }

    @mcp.tool()
    def search_memory_palace(
        query: str,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Search across Memory Palace rooms, active facts/decisions, and grouped conversation episodes."""
        return db.search_memory_palace(query, limit=max(1, min(limit, 50)))

    @mcp.tool()
    def list_episodes(
        limit: int = 15,
        include_open: bool = False,
        room_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List topic-grouped conversation episodes (instead of fragmented VAD chunks)."""
        status_filter = None if include_open else EpisodeStatus.FINALIZED
        episodes = db.list_episodes(
            limit=max(1, min(limit, 50)),
            status=status_filter,
            room_id=room_id,
        )
        return [ep.model_dump(mode="json") for ep in episodes]

    return mcp


def main() -> None:
    """Run Siki MCP server over stdio for desktop agent clients."""
    settings = SikiSettings()
    db = SikiDatabase(settings.db_path)
    mcp = create_mcp_server(db)
    try:
        mcp.run(transport="stdio")
    finally:
        db.close()


if __name__ == "__main__":
    main()
