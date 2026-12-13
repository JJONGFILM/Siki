"""Real-time push webhook notifier to wake Claude Routines or external agents immediately."""

from __future__ import annotations

import logging

import httpx

from siki.config import SikiSettings
from siki.domain.models import ActionTier, AgentHandoffEnvelope, ApprovalState

logger = logging.getLogger(__name__)


class HandoffWebhookNotifier:
    """Fires a non-blocking HTTP POST when a Tier 2 prep or approved Tier 3 handoff is ready.

    - Supports Anthropic Cloud Routine API Triggers (`api.anthropic.com/v1/claude_code/routines/.../fire`)
      using the required `anthropic-beta` & `anthropic-version` headers and `{"text": ...}` payload.
    - Supports generic JSON webhooks (Grok Bot, n8n, Make, custom agents).
    - Strict safety invariant: NEVER fires for unapproved Tier 3 `commit_action` items.
    """

    def __init__(self, settings: SikiSettings) -> None:
        self.settings = settings

    @property
    def enabled(self) -> bool:
        return bool(self.settings.handoff_webhook_url.strip())

    async def notify(self, handoff: AgentHandoffEnvelope) -> bool:
        url = self.settings.handoff_webhook_url.strip()
        if not url:
            return False

        # Never wake an external executor for an unapproved Tier 3 commit_action!
        if (
            handoff.action_tier == ActionTier.COMMIT_ACTION
            and handoff.approval_state != ApprovalState.APPROVED
        ):
            return False

        headers = {"Content-Type": "application/json"}
        token = self.settings.handoff_webhook_token.strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        is_anthropic_routine = "api.anthropic.com" in url and "/routines/" in url
        if is_anthropic_routine:
            headers["anthropic-beta"] = "experimental-cc-routine-2026-04-01"
            headers["anthropic-version"] = "2023-06-01"
            if handoff.action_tier == ActionTier.PROACTIVE_PREP:
                text = (
                    f"[Siki Tier 2 선제 조사 요청 · {handoff.handoff_id}] "
                    f"실행(예약·결제·발송) 없이 조사·추천 초안만 준비해 사용자에게 남겨두고 "
                    f"Siki MCP `report_prep_result(handoff_id='{handoff.handoff_id}', ...)`로 "
                    f"완료 보고하세요.\n요청: {handoff.instruction}\n원문: {handoff.source_excerpt}"
                )
            else:
                text = (
                    f"[Siki Tier 3 사용자 승인 완료 · {handoff.handoff_id}] "
                    f"Siki MCP `claim_approved_handoff(handoff_id='{handoff.handoff_id}')`로 "
                    f"수령 후 처리하세요.\n요청: {handoff.instruction}"
                )
            payload: dict[str, object] = {"text": text}
        else:
            payload = {
                "event": (
                    "siki.proactive_prep.ready"
                    if handoff.action_tier == ActionTier.PROACTIVE_PREP
                    else "siki.commit_action.approved"
                ),
                "handoff": handoff.model_dump(mode="json"),
            }

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
            logger.info(
                "Fired real-time handoff webhook for %s (HTTP %s)",
                handoff.handoff_id,
                resp.status_code,
            )
            return True
        except Exception as exc:
            logger.warning("Handoff webhook failed for %s: %s", handoff.handoff_id, exc)
            return False
