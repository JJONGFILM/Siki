"""TypeSafe AI Jev (System One) DecisionGate client with automatic fallback."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from siki.config import SikiSettings
from siki.decision.base import (
    ContinuityDecision,
    DecisionGate,
    TopicRouteDecision,
    UtteranceDecision,
)
from siki.decision.default_gate import (
    VALID_PALACE_DOMAINS,
    DefaultDecisionGate,
    extract_salient_keywords,
    infer_palace_domain,
)
from siki.domain.models import (
    ContinuityAction,
    ConversationEpisode,
    MemoryRoom,
    Transcript,
)

logger = logging.getLogger(__name__)

_NEW_ROOM_OPTION = "__new_room__"


class JevDecisionGate(DecisionGate):
    """Low-latency System One decision backend backed by TypeSafe AI (`POST /v1/systemone`).

    Evaluates utterance fast-lane triggers, episode continuity (continue/split/new),
    and Memory Palace room routing in parallel typed calls (`noul` & `choice`),
    falling back seamlessly to `DefaultDecisionGate` if API key is missing or unreachable.
    """

    def __init__(
        self,
        settings: SikiSettings,
        *,
        fallback: DefaultDecisionGate | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.fallback = fallback or DefaultDecisionGate(settings)
        self._http_transport = http_transport

    @property
    def enabled(self) -> bool:
        return bool(self.settings.jev_api_key.strip())

    @property
    def name(self) -> str:
        if not self.enabled:
            return f"jev:fallback({self.fallback.name})"
        return f"jev:{self.settings.jev_model}"

    async def _post_systemone(
        self,
        *,
        state: Any,
        questions: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        api_key = self.settings.jev_api_key.strip()
        if not api_key:
            raise ValueError("SIKI_JEV_API_KEY is not configured")

        url = f"{self.settings.jev_base_url.rstrip('/')}/v1/systemone"
        payload = {
            "model": self.settings.jev_model,
            "state": state,
            "questions": questions,
        }
        async with httpx.AsyncClient(
            timeout=self.settings.jev_timeout_seconds,
            transport=self._http_transport,
        ) as client:
            resp = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
                raise ValueError("Invalid Jev /v1/systemone response payload")
            return data["answers"]

    @staticmethod
    def _noul_prob(answers: dict[str, Any], key: str) -> float:
        entry = answers.get(key)
        if not isinstance(entry, dict):
            return 0.0
        val = entry.get("noul")
        try:
            return max(0.0, min(1.0, float(val)))
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _choice_result(answers: dict[str, Any], key: str) -> tuple[str | None, float]:
        entry = answers.get(key)
        if not isinstance(entry, dict):
            return None, 0.0
        choice = entry.get("choice")
        choice_str = str(choice) if choice is not None else None
        conf = entry.get("confidence")
        if conf is None and isinstance(entry.get("probabilities"), dict) and choice_str:
            conf = entry["probabilities"].get(choice_str, 0.0)
        try:
            return choice_str, max(0.0, min(1.0, float(conf or 0.0)))
        except (TypeError, ValueError):
            return choice_str, 0.0

    async def assess_utterance(
        self,
        text: str,
        recent_utterances: list[str] | None = None,
    ) -> UtteranceDecision:
        clean = (text or "").strip()
        if not clean or len(clean) < 3:
            return UtteranceDecision(is_noise=True, confidence=0.95, reason="empty_or_too_short")
        if not self.enabled:
            return await self.fallback.assess_utterance(clean, recent_utterances)

        state = {
            "latest_utterance": clean,
            "recent_context": [u.strip() for u in (recent_utterances or []) if u.strip()][-4:],
        }
        questions = {
            "is_instant_curiosity": {
                "type": "noul",
                "instructions": (
                    "The user just spoke in Korean during everyday conversation. "
                    "Use `recent_context` to resolve pronouns like '거기', '그 사람', or '그거'. "
                    "Are they genuinely wondering about a factual lookup, word meaning/translation "
                    "(e.g., '메구미가 한국어로 뭐지?', '그 배우 이름이 뭐더라?'), store/break hours "
                    "(e.g., '거기 브레이크 타임 몇 시까지지?'), weather, or specific info to answer now? "
                    "Return low probability for rhetorical complaints ('이게 뭐야 진짜', '날씨 왜 이래'), "
                    "casual scheduling checks ('40분에 출발?'), greetings, or long-term travel brainstorming."
                ),
            },
            "is_urgent_action": {
                "type": "noul",
                "instructions": (
                    "Is the user issuing an explicit immediate real-world action command right now "
                    "(booking/reserving a restaurant, paying, ordering, sending text/email, calling) "
                    "that requires an instant user approval prompt?"
                ),
            },
            "is_noise": {
                "type": "noul",
                "instructions": (
                    "Is the latest utterance meaningless filler, rhetorical exclamation, emotional venting, "
                    "or trivial backchannel ('응', '어', '이게 뭐야 진짜', '대박') requiring no AI action?"
                ),
            },
        }
        try:
            answers = await self._post_systemone(state=state, questions=questions)
            p_curiosity = self._noul_prob(answers, "is_instant_curiosity")
            p_urgent = self._noul_prob(answers, "is_urgent_action")
            p_noise = self._noul_prob(answers, "is_noise")

            is_noise = (
                p_noise >= self.settings.jev_noise_threshold
                and p_curiosity < self.settings.jev_curiosity_threshold
                and p_urgent < self.settings.jev_urgent_threshold
            )
            is_urgent = (not is_noise) and p_urgent >= self.settings.jev_urgent_threshold
            is_curiosity = (not is_noise) and p_curiosity >= self.settings.jev_curiosity_threshold

            top_conf = max(p_curiosity, p_urgent, p_noise, 0.5)
            reason = (
                f"jev(curiosity={p_curiosity:.2f},urgent={p_urgent:.2f},noise={p_noise:.2f})"
            )
            return UtteranceDecision(
                is_instant_curiosity=is_curiosity,
                is_urgent_action=is_urgent,
                is_noise=is_noise,
                confidence=round(top_conf, 3),
                reason=reason,
            )
        except Exception as exc:
            logger.warning("Jev assess_utterance failed (%s); falling back to default gate", exc)
            return await self.fallback.assess_utterance(clean, recent_utterances)

    async def assess_continuity(
        self,
        previous_episode: ConversationEpisode | None,
        current_transcripts: list[Transcript],
    ) -> ContinuityDecision:
        if not current_transcripts:
            return ContinuityDecision(action=ContinuityAction.NEW, confidence=1.0, reason="empty")
        if not self.enabled:
            return await self.fallback.assess_continuity(previous_episode, current_transcripts)
        if previous_episode is None and len(current_transcripts) < 2:
            return ContinuityDecision(
                action=ContinuityAction.NEW,
                confidence=0.95,
                reason="single_utterance_no_previous",
            )

        indexed = [
            {"index": i, "text": t.full_text.strip()}
            for i, t in enumerate(current_transcripts)
            if t.full_text.strip()
        ]
        state: dict[str, Any] = {
            "previous_episode": (
                {
                    "title": previous_episode.title,
                    "domain": previous_episode.topic_bucket,
                    "summary": previous_episode.summary,
                    "tail_text": previous_episode.combined_text[-350:],
                }
                if previous_episode
                else None
            ),
            "current_utterances": indexed,
        }
        questions: dict[str, dict[str, Any]] = {}
        if len(indexed) >= 2:
            questions["has_internal_topic_shift"] = {
                "type": "noul",
                "instructions": (
                    "Within `current_utterances`, does the speaker abruptly switch to a completely "
                    "unrelated topic mid-conversation (e.g., from travel planning to work server deployment)?"
                ),
            }
            split_criteria = {
                str(item["index"]): (
                    f"A completely new unrelated topic starts at utterance [{item['index']}]: "
                    f"{item['text'][:80]}"
                )
                for item in indexed[1:]
            }
            questions["split_index"] = {
                "type": "choice",
                "instructions": (
                    "If the topic switches mid-conversation, which utterance index begins the new topic?"
                ),
                "criteria": split_criteria,
            }
        if previous_episode is not None:
            questions["prev_relation"] = {
                "type": "choice",
                "instructions": "How do `current_utterances` relate to `previous_episode`?",
                "criteria": {
                    "continue": (
                        "Continues, refines, adds constraints to, or revises the same topic/plan "
                        "as `previous_episode`."
                    ),
                    "new": "Starts an unrelated new topic distinct from `previous_episode`.",
                },
            }

        try:
            answers = await self._post_systemone(state=state, questions=questions)
            if len(indexed) >= 2:
                p_shift = self._noul_prob(answers, "has_internal_topic_shift")
                if p_shift >= 0.72:
                    raw_idx, idx_conf = self._choice_result(answers, "split_index")
                    if raw_idx and raw_idx.isdigit():
                        split_idx = int(raw_idx)
                        if 0 < split_idx < len(current_transcripts):
                            return ContinuityDecision(
                                action=ContinuityAction.SPLIT,
                                confidence=round(min(p_shift, max(idx_conf, 0.5)), 3),
                                reason=f"jev_split(p={p_shift:.2f},idx={split_idx})",
                                split_index=split_idx,
                            )

            if previous_episode is not None:
                rel, rel_conf = self._choice_result(answers, "prev_relation")
                if rel == "continue" and rel_conf >= 0.55:
                    return ContinuityDecision(
                        action=ContinuityAction.CONTINUE,
                        confidence=round(rel_conf, 3),
                        reason=f"jev_continue(conf={rel_conf:.2f})",
                    )
                return ContinuityDecision(
                    action=ContinuityAction.NEW,
                    confidence=round(rel_conf or 0.7, 3),
                    reason=f"jev_new(choice={rel},conf={rel_conf:.2f})",
                )

            return ContinuityDecision(
                action=ContinuityAction.NEW,
                confidence=0.85,
                reason="jev_single_topic_new",
            )
        except Exception as exc:
            logger.warning("Jev assess_continuity failed (%s); falling back to default gate", exc)
            return await self.fallback.assess_continuity(previous_episode, current_transcripts)

    async def route_topic(
        self,
        *,
        episode_title: str,
        episode_summary: str,
        entities: list[str],
        combined_text: str,
        candidate_rooms: list[MemoryRoom],
    ) -> TopicRouteDecision:
        if not self.enabled:
            return await self.fallback.route_topic(
                episode_title=episode_title,
                episode_summary=episode_summary,
                entities=entities,
                combined_text=combined_text,
                candidate_rooms=candidate_rooms,
            )

        top_rooms = candidate_rooms[:20]
        state = {
            "episode_title": episode_title,
            "episode_summary": episode_summary,
            "entities": entities,
            "excerpt": combined_text[:500],
        }
        domain_criteria = {
            "travel": "Trips, flights, hotels, tourist destinations, itineraries",
            "work": "Software engineering, business, meetings, clients, marketing, tasks",
            "shopping": "Buying products, comparing prices, gifts, clothes, orders",
            "life": "Family, kids, restaurants, cafes, health, hospitals, daily outings",
            "people": "Friends, colleagues, family members, social plans, relationships",
            "ideas": "Brainstorming, side project concepts, creative thoughts, books",
            "general": "Anything else that does not fit the domains above",
        }
        questions: dict[str, dict[str, Any]] = {
            "domain": {
                "type": "choice",
                "instructions": "Select the best Memory Palace domain for this Korean conversation episode.",
                "criteria": domain_criteria,
            }
        }
        if top_rooms:
            room_criteria = {
                r.room_id: (
                    f"[{r.domain}] {r.title} — {r.living_summary[:100]} "
                    f"(keywords: {', '.join(r.keywords[:5])})"
                )
                for r in top_rooms
            }
            room_criteria[_NEW_ROOM_OPTION] = (
                "None of the existing Memory Rooms match this specific topic; create a brand-new room."
            )
            questions["room"] = {
                "type": "choice",
                "instructions": (
                    "Which existing Memory Palace room should absorb this episode? "
                    "Choose __new_room__ if it belongs to a distinct new topic."
                ),
                "criteria": room_criteria,
            }

        try:
            answers = await self._post_systemone(state=state, questions=questions)
            chosen_domain, dom_conf = self._choice_result(answers, "domain")
            domain = (
                chosen_domain
                if chosen_domain in VALID_PALACE_DOMAINS
                else infer_palace_domain(combined_text, entities)
            )
            if top_rooms:
                chosen_room_id, room_conf = self._choice_result(answers, "room")
                valid_rooms = {r.room_id: r for r in top_rooms}
                if (
                    chosen_room_id
                    and chosen_room_id != _NEW_ROOM_OPTION
                    and chosen_room_id in valid_rooms
                    and room_conf >= 0.55
                ):
                    matched = valid_rooms[chosen_room_id]
                    return TopicRouteDecision(
                        matched_room_id=matched.room_id,
                        suggested_room_title=matched.title,
                        suggested_domain=matched.domain,
                        confidence=round(room_conf, 3),
                        reason=f"jev_matched_room:{matched.slug}",
                    )

            title = self.fallback._suggest_room_title(
                episode_title=episode_title,
                entities=entities,
                keywords=extract_salient_keywords(
                    f"{episode_title} {episode_summary} {combined_text}",
                    max_terms=6,
                ),
                domain=domain,
            )
            return TopicRouteDecision(
                matched_room_id=None,
                suggested_room_title=title,
                suggested_domain=domain,
                confidence=round(dom_conf or 0.78, 3),
                reason=f"jev_new_room(domain={domain})",
            )
        except Exception as exc:
            logger.warning("Jev route_topic failed (%s); falling back to default gate", exc)
            return await self.fallback.route_topic(
                episode_title=episode_title,
                episode_summary=episode_summary,
                entities=entities,
                combined_text=combined_text,
                candidate_rooms=candidate_rooms,
            )
