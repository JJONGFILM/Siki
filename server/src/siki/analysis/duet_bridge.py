"""Direct real-time macOS bridge pushing Siki handoffs straight into Claude Duet (#siki)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from siki.config import SikiSettings
from siki.domain.models import ActionTier, AgentHandoffEnvelope, ApprovalState

logger = logging.getLogger(__name__)

_LOW_SIGNAL_HINTS = re.compile(
    r"(문맥이\s*불충분|맥락이\s*불충분|전사문이\s*불완전|의미\s*파악\s*불가|알\s*수\s*없)",
    re.IGNORECASE,
)


@dataclass
class DuetBridgeDeliveryResult:
    ok: bool
    reason: str | None = None
    channel: str = ""
    window_title: str | None = None
    trusted: bool = False
    duet_running: bool = False
    sent: bool = False
    elapsed_ms: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "reason": self.reason,
            "channel": self.channel,
            "window_title": self.window_title,
            "trusted": self.trusted,
            "duet_running": self.duet_running,
            "sent": self.sent,
            "elapsed_ms": self.elapsed_ms,
        }


class ClaudeDuetMacBridge:
    """Delivers Tier 2 prep & approved Tier 3 handoffs directly into a Claude Duet channel.

    Uses the compiled native Swift helper (`siki-duet-bridge`) backed by Apple's
    Accessibility (`AXUIElement`) API so messages are injected silently in the
    background without polling, clipboard mutation, or stealing keyboard focus.

    Safety invariants (AGENTS.md Section 5):
    - NEVER delivers unapproved Tier 3 `commit_action` items.
    - NEVER delivers Tier 1 `record` items (keeps the Duet channel noise-free).
    - Serializes concurrent deliveries with an async lock and deduplicates by handoff_id.
    """

    def __init__(self, settings: SikiSettings) -> None:
        self.settings = settings
        self._lock = asyncio.Lock()
        self._notified_ids: set[str] = set()

    def resolve_binary(self) -> Path | None:
        configured = self.settings.duet_bridge_binary.strip()
        if configured:
            p = Path(configured).expanduser()
            return p if p.exists() else None
        app_bundle = self.settings.data_dir / "bin" / "SikiDuetBridge.app"
        if app_bundle.exists():
            return app_bundle
        candidate = self.settings.data_dir / "bin" / "siki-duet-bridge"
        return candidate if candidate.exists() else None

    @property
    def enabled(self) -> bool:
        if not self.settings.duet_bridge_enabled:
            return False
        if sys.platform != "darwin":
            return False
        return self.resolve_binary() is not None

    def is_eligible(self, handoff: AgentHandoffEnvelope, *, force: bool = False) -> tuple[bool, str | None]:
        if handoff.action_tier == ActionTier.RECORD:
            return False, "record_tier_not_pushed"

        # Non-negotiable Tier 3 safety invariant: never push unapproved commit actions
        if (
            handoff.action_tier == ActionTier.COMMIT_ACTION
            and handoff.approval_state != ApprovalState.APPROVED
        ):
            return False, "commit_action_requires_approval"

        if not force and handoff.handoff_id in self._notified_ids:
            return False, "already_delivered"

        # Suppress noisy fragmented monologues that lack actionable context
        if (
            not force
            and handoff.action_tier == ActionTier.PROACTIVE_PREP
            and len(handoff.source_excerpt.strip()) < 10
            and _LOW_SIGNAL_HINTS.search(handoff.instruction)
        ):
            return False, "low_signal_fragment_suppressed"

        return True, None

    def format_message(self, handoff: AgentHandoffEnvelope) -> str:
        channel_tag = f"#{self.settings.duet_bridge_channel.strip() or 'siki'}"
        excerpt = handoff.source_excerpt.strip().replace("\n", " ")
        instruction = handoff.instruction.strip()

        if handoff.action_tier == ActionTier.COMMIT_ACTION:
            return (
                f"[Siki 실시간 전달 · ✅ 사용자 승인 완료] (ID: {handoff.handoff_id})\n"
                f"사용자가 Android 앱에서 원탭 승인한 실행 건이야.\n"
                f"• 요청: {instruction}\n"
                f"• 발화 원문: \"{excerpt}\"\n\n"
                f"Siki MCP `claim_approved_handoff(handoff_id=\"{handoff.handoff_id}\")`로 수령한 뒤 "
                f"처리하거나 필요한 다음 안내를 여기 {channel_tag}에 바로 답해 줘."
            )

        return (
            f"[Siki 실시간 전달 · 조사/브리핑] (ID: {handoff.handoff_id})\n"
            f"방금 녹음에서 먼저 조사해 두면 좋을 내용이 잡혔어.\n"
            f"• 요청: {instruction}\n"
            f"• 발화 원문: \"{excerpt}\"\n\n"
            f"예약·결제·발송 같은 실세계 실행은 절대 하지 말고, 바로 조사해서 핵심 후보/정리를 "
            f"여기 {channel_tag}에 먼저 알려 줘. 정리가 끝나면 Siki MCP "
            f"`report_prep_result(handoff_id=\"{handoff.handoff_id}\", result_summary=...)`로도 저장해 줘."
        )

    async def _invoke_bridge(
        self,
        binary: Path,
        args: list[str],
        *,
        message: str | None = None,
        timeout: float = 15.0,
    ) -> tuple[dict[str, object], str]:
        """Run either the macOS `.app` bundle (via LaunchServices `open -g -n -W`) or a CLI binary."""
        if binary.suffix == ".app":
            with tempfile.TemporaryDirectory(prefix="siki-duet-") as tmpdir:
                tmp = Path(tmpdir)
                res_file = tmp / "result.json"
                full_args = list(args) + ["--result-file", str(res_file)]
                if message is not None:
                    msg_file = tmp / "message.txt"
                    msg_file.write_text(message, encoding="utf-8")
                    full_args.extend(["--message-file", str(msg_file)])
                proc = await asyncio.create_subprocess_exec(
                    "/usr/bin/open",
                    "-g",
                    "-n",
                    "-W",
                    "-a",
                    str(binary),
                    "--args",
                    *full_args,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                _stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
                raw = res_file.read_text(encoding="utf-8").strip() if res_file.exists() else ""
                data = json.loads(raw) if raw else {}
                return data, stderr.decode("utf-8", errors="replace").strip()

        full_args = list(args)
        stdin_bytes: bytes | None = None
        if message is not None:
            full_args.append("--message-stdin")
            stdin_bytes = message.encode("utf-8")
        proc = await asyncio.create_subprocess_exec(
            str(binary),
            *full_args,
            stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(input=stdin_bytes),
            timeout=timeout,
        )
        raw = stdout.decode("utf-8", errors="replace").strip()
        data = json.loads(raw) if raw else {}
        return data, stderr.decode("utf-8", errors="replace").strip()

    async def check_health(self) -> dict[str, object]:
        binary = self.resolve_binary()
        channel = self.settings.duet_bridge_channel.strip() or "siki"
        if not self.settings.duet_bridge_enabled:
            return {"enabled": False, "ok": False, "reason": "disabled", "channel": channel}
        if sys.platform != "darwin":
            return {"enabled": False, "ok": False, "reason": "unsupported_os", "channel": channel}
        if binary is None:
            return {"enabled": False, "ok": False, "reason": "binary_not_found", "channel": channel}

        try:
            payload, err = await self._invoke_bridge(
                binary,
                ["--check", "--channel", channel],
                timeout=8.0,
            )
            if not payload and err:
                payload = {"ok": False, "reason": err}
            payload["enabled"] = True
            payload["binary_path"] = str(binary)
            return payload
        except Exception as exc:
            return {
                "enabled": True,
                "ok": False,
                "reason": f"check_failed: {exc}",
                "channel": channel,
                "binary_path": str(binary),
            }

    async def notify(
        self,
        handoff: AgentHandoffEnvelope,
        *,
        force: bool = False,
    ) -> DuetBridgeDeliveryResult:
        channel = self.settings.duet_bridge_channel.strip() or "siki"
        if not self.settings.duet_bridge_enabled:
            return DuetBridgeDeliveryResult(ok=False, reason="disabled", channel=channel)
        if sys.platform != "darwin":
            return DuetBridgeDeliveryResult(ok=False, reason="unsupported_os", channel=channel)

        eligible, skip_reason = self.is_eligible(handoff, force=force)
        if not eligible:
            return DuetBridgeDeliveryResult(ok=False, reason=skip_reason, channel=channel)

        binary = self.resolve_binary()
        if binary is None:
            logger.warning("Claude Duet bridge enabled, but binary not found")
            return DuetBridgeDeliveryResult(ok=False, reason="binary_not_found", channel=channel)

        message = self.format_message(handoff)
        args = [
            "--channel",
            channel,
            "--wait-busy-ms",
            "5000",
        ]
        if self.settings.duet_bridge_allow_switch:
            args.append("--allow-switch")

        async with self._lock:
            if not force and handoff.handoff_id in self._notified_ids:
                return DuetBridgeDeliveryResult(ok=False, reason="already_delivered", channel=channel)

            try:
                data, err = await self._invoke_bridge(
                    binary,
                    args,
                    message=message,
                    timeout=18.0,
                )
                result = DuetBridgeDeliveryResult(
                    ok=bool(data.get("ok")),
                    reason=(
                        str(data["reason"])
                        if data.get("reason")
                        else (err or None)
                    ),
                    channel=str(data.get("channel") or channel),
                    window_title=str(data["window_title"]) if data.get("window_title") else None,
                    trusted=bool(data.get("trusted")),
                    duet_running=bool(data.get("duet_running")),
                    sent=bool(data.get("sent")),
                    elapsed_ms=int(data.get("elapsed_ms") or 0),
                )
                if result.ok and result.sent:
                    self._notified_ids.add(handoff.handoff_id)
                    logger.info(
                        "Delivered real-time handoff %s directly to Claude Duet #%s (%dms)",
                        handoff.handoff_id,
                        result.channel,
                        result.elapsed_ms,
                    )
                else:
                    logger.warning(
                        "Claude Duet direct bridge skipped/failed for %s: %s",
                        handoff.handoff_id,
                        result.reason,
                    )
                return result
            except Exception as exc:
                logger.warning("Claude Duet bridge error for %s: %s", handoff.handoff_id, exc)
                return DuetBridgeDeliveryResult(
                    ok=False,
                    reason=f"subprocess_error: {exc}",
                    channel=channel,
                )
