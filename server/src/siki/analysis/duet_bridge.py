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

from siki.analysis.engine import resolve_handoff_topic
from siki.analysis.locale_guidance import duet_locale_lines
from siki.config import SikiSettings
from siki.domain.models import ActionTier, AgentHandoffEnvelope, ApprovalState

logger = logging.getLogger(__name__)

_LOW_SIGNAL_HINTS = re.compile(
    r"(문맥이\s*불충분|맥락이\s*불충분|전사문이\s*불완전|의미\s*파악\s*불가|알\s*수\s*없)",
    re.IGNORECASE,
)

_TOPIC_LABELS: dict[str, str] = {
    "travel": "✈️ 여행 브리핑",
    "work": "💼 업무 브리핑",
    "shopping": "🛍 쇼핑 브리핑",
    "life": "🏡 일상 브리핑",
    "general": "🔎 조사/브리핑",
}


def parse_channel_routes(raw: str) -> dict[str, str]:
    """Parse `SIKI_DUET_BRIDGE_CHANNEL_ROUTES` (CSV `k=v,...` or JSON object)."""
    text = raw.strip()
    if not text:
        return {}
    if text.startswith("{"):
        try:
            loaded = json.loads(text)
            if isinstance(loaded, dict):
                return {
                    str(k).strip().lower(): str(v).strip().lstrip("#")
                    for k, v in loaded.items()
                    if str(k).strip() and str(v).strip()
                }
        except json.JSONDecodeError:
            logger.warning("Invalid JSON in duet_bridge_channel_routes; ignoring")
            return {}
    routes: dict[str, str] = {}
    for entry in text.split(","):
        if "=" not in entry:
            continue
        k, v = entry.split("=", 1)
        key = k.strip().lower()
        val = v.strip().lstrip("#")
        if key and val:
            routes[key] = val
    return routes


@dataclass
class DuetBridgeDeliveryResult:
    ok: bool
    reason: str | None = None
    channel: str = ""
    topic: str = "general"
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
            "topic": self.topic,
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

    def resolve_channel(self, handoff: AgentHandoffEnvelope) -> tuple[str, str]:
        """Resolve `(topic, target_channel)` from handoff metadata and configured channel routes."""
        default_channel = self.settings.duet_bridge_channel.strip().lstrip("#") or "siki"
        topic = resolve_handoff_topic(handoff)
        routes = parse_channel_routes(self.settings.duet_bridge_channel_routes)
        target_channel = routes.get(topic) or routes.get("default") or default_channel
        return topic, target_channel

    def format_message(
        self,
        handoff: AgentHandoffEnvelope,
        *,
        channel: str | None = None,
        topic: str | None = None,
    ) -> str:
        resolved_topic, resolved_channel = self.resolve_channel(handoff)
        final_topic = topic or resolved_topic
        final_channel = (channel or resolved_channel).strip().lstrip("#") or "siki"
        channel_tag = f"#{final_channel}"
        topic_label = _TOPIC_LABELS.get(final_topic, _TOPIC_LABELS["general"])
        excerpt = handoff.source_excerpt.strip().replace("\n", " ")
        instruction = handoff.instruction.strip()
        locale_lines = duet_locale_lines(self.settings, final_topic)
        locale_block = ("\n".join(locale_lines) + "\n") if locale_lines else ""

        mem_ctx = handoff.structured_payload.get("memory_context")
        ctx_lines: list[str] = []
        is_continuation = False
        if isinstance(mem_ctx, dict):
            room_title = str(mem_ctx.get("room_title") or "").strip()
            ep_summary = str(mem_ctx.get("episode_summary") or "").strip()
            living_summary = str(mem_ctx.get("living_summary") or "").strip()
            active_facts = [str(f).strip() for f in mem_ctx.get("active_facts", []) if str(f).strip()]
            prior_prep = [str(p).strip() for p in mem_ctx.get("prior_prep_results", []) if str(p).strip()]
            is_continuation = str(mem_ctx.get("continuity_action") or "").lower() == "continue"

            if room_title:
                cont_badge = " · 직전 대화 이어짐" if is_continuation else ""
                ctx_lines.append(f"• 기억 궁전 주제: [{room_title}]{cont_badge}")
            if ep_summary:
                ctx_lines.append(f"• 이번 대화 정리: {ep_summary}")
            if active_facts:
                ctx_lines.append("• 기존 기억 맥락: " + " | ".join(active_facts[:4]))
            elif living_summary and living_summary != ep_summary:
                ctx_lines.append(f"• 기존 기억 맥락: {living_summary}")
            if prior_prep:
                ctx_lines.append("• 이전 조사 이력: " + " | ".join(prior_prep[:2]))

        context_block = ("\n".join(ctx_lines) + "\n") if ctx_lines else ""
        continuity_guidance = (
            "방금 전 대화와 이어지는 주제야. "
            "위 기억 궁전 맥락과 이전 조사 이력을 반영해서 조건을 업데이트해 줘."
            if is_continuation
            else "이전 대화와 무관한 새 주제라면 앞 맥락은 무시하고 이 요청만 독립적으로 조사해 줘."
        )
        commit_guidance = (
            continuity_guidance
            if is_continuation
            else "이전 대화와 무관한 새 건이라면 앞 맥락은 무시하고 이 요청만 독립적으로 처리해 줘."
        )

        if handoff.action_tier == ActionTier.COMMIT_ACTION:
            return (
                f"[Siki 실시간 전달 · ✅ 사용자 승인 완료] (ID: {handoff.handoff_id})\n"
                f"사용자가 Android 앱에서 원탭 승인한 실행 건이야.\n"
                f"{context_block}"
                f"• 요청: {instruction}\n"
                f"• 발화 원문: \"{excerpt}\"\n"
                f"{locale_block}\n"
                f"{commit_guidance}\n"
                f"Siki MCP `claim_approved_handoff(handoff_id=\"{handoff.handoff_id}\")`로 수령한 뒤 "
                f"처리하거나 필요한 다음 안내를 여기 {channel_tag}에 바로 답해 줘."
            )

        if handoff.action_tier == ActionTier.PROACTIVE_PREP and (
            handoff.structured_payload.get("fast_lane") is True
        ):
            recent_ctx = [
                str(line).strip()
                for line in handoff.structured_payload.get("recent_context", [])
                if str(line).strip()
            ]
            recent_block = (
                "• 직전 대화 맥락: " + " / ".join(recent_ctx[-3:]) + "\n"
                if recent_ctx
                else ""
            )
            return (
                f"[Siki 즉답 요청 · ⚡ Fast Lane] (ID: {handoff.handoff_id})\n"
                f"대화 중에 방금 궁금해한 내용이 잡혔어.\n"
                f"{recent_block}"
                f"• 방금 발화: \"{excerpt}\"\n"
                f"• 요청: {instruction}\n"
                f"{locale_block}\n"
                f"예약·결제·발송 같은 실세계 실행은 절대 하지 말고, 핵심 답변만 2~4줄로 빠르게 "
                f"여기 {channel_tag}에 바로 알려 줘. 정리가 끝나면 Siki MCP "
                f"`report_prep_result(handoff_id=\"{handoff.handoff_id}\", result_summary=...)`로 저장해 줘."
            )

        return (
            f"[Siki 실시간 전달 · {topic_label}] (ID: {handoff.handoff_id})\n"
            f"방금 녹음에서 먼저 조사해 두면 좋을 내용이 잡혔어.\n"
            f"{context_block}"
            f"• 요청: {instruction}\n"
            f"• 발화 원문: \"{excerpt}\"\n"
            f"{locale_block}\n"
            f"{continuity_guidance}\n"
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
            payload["channel_routes"] = parse_channel_routes(self.settings.duet_bridge_channel_routes)
            return payload
        except Exception as exc:
            return {
                "enabled": True,
                "ok": False,
                "reason": f"check_failed: {exc}",
                "channel": channel,
                "binary_path": str(binary),
            }

    async def _deliver_to_channel(
        self,
        binary: Path,
        handoff: AgentHandoffEnvelope,
        *,
        channel: str,
        topic: str,
    ) -> DuetBridgeDeliveryResult:
        message = self.format_message(handoff, channel=channel, topic=topic)
        args = [
            "--channel",
            channel,
            "--wait-busy-ms",
            "5000",
        ]
        if self.settings.duet_bridge_allow_switch:
            args.append("--allow-switch")

        data, err = await self._invoke_bridge(
            binary,
            args,
            message=message,
            timeout=18.0,
        )
        return DuetBridgeDeliveryResult(
            ok=bool(data.get("ok")),
            reason=str(data["reason"]) if data.get("reason") else (err or None),
            channel=str(data.get("channel") or channel),
            topic=topic,
            window_title=str(data["window_title"]) if data.get("window_title") else None,
            trusted=bool(data.get("trusted")),
            duet_running=bool(data.get("duet_running")),
            sent=bool(data.get("sent")),
            elapsed_ms=int(data.get("elapsed_ms") or 0),
        )

    async def notify(
        self,
        handoff: AgentHandoffEnvelope,
        *,
        force: bool = False,
    ) -> DuetBridgeDeliveryResult:
        default_channel = self.settings.duet_bridge_channel.strip().lstrip("#") or "siki"
        topic, target_channel = self.resolve_channel(handoff)
        if not self.settings.duet_bridge_enabled:
            return DuetBridgeDeliveryResult(
                ok=False, reason="disabled", channel=target_channel, topic=topic
            )
        if sys.platform != "darwin":
            return DuetBridgeDeliveryResult(
                ok=False, reason="unsupported_os", channel=target_channel, topic=topic
            )

        eligible, skip_reason = self.is_eligible(handoff, force=force)
        if not eligible:
            return DuetBridgeDeliveryResult(
                ok=False, reason=skip_reason, channel=target_channel, topic=topic
            )

        binary = self.resolve_binary()
        if binary is None:
            logger.warning("Claude Duet bridge enabled, but binary not found")
            return DuetBridgeDeliveryResult(
                ok=False, reason="binary_not_found", channel=target_channel, topic=topic
            )

        async with self._lock:
            if not force and handoff.handoff_id in self._notified_ids:
                return DuetBridgeDeliveryResult(
                    ok=False, reason="already_delivered", channel=target_channel, topic=topic
                )

            try:
                result = await self._deliver_to_channel(
                    binary,
                    handoff,
                    channel=target_channel,
                    topic=topic,
                )
                # Graceful fallback: if topic channel does not exist in Duet yet, deliver to default channel
                if (
                    not result.ok
                    and result.reason == "channel_window_not_found"
                    and target_channel != default_channel
                ):
                    logger.info(
                        "Topic channel #%s not found in Claude Duet; falling back to #%s for %s",
                        target_channel,
                        default_channel,
                        handoff.handoff_id,
                    )
                    result = await self._deliver_to_channel(
                        binary,
                        handoff,
                        channel=default_channel,
                        topic=topic,
                    )

                if result.ok and result.sent:
                    self._notified_ids.add(handoff.handoff_id)
                    logger.info(
                        "Delivered real-time handoff %s (topic=%s) directly to Claude Duet #%s (%dms)",
                        handoff.handoff_id,
                        topic,
                        result.channel,
                        result.elapsed_ms,
                    )
                else:
                    logger.warning(
                        "Claude Duet direct bridge skipped/failed for %s (#%s): %s",
                        handoff.handoff_id,
                        result.channel,
                        result.reason,
                    )
                return result
            except Exception as exc:
                logger.warning("Claude Duet bridge error for %s: %s", handoff.handoff_id, exc)
                return DuetBridgeDeliveryResult(
                    ok=False,
                    reason=f"subprocess_error: {exc}",
                    channel=target_channel,
                    topic=topic,
                )
