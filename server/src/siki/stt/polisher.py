"""Speakly-style context-aware Korean transcript & episode polisher."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

import httpx

from siki.config import SikiSettings
from siki.domain.models import TranscriptSegment

logger = logging.getLogger(__name__)

# Leading or standalone Korean disfluency fillers (e.g. "어...", "음...", "그...", "저기...")
_FILLER_LEADING = re.compile(r"^(?:(?:어+|음+|그+|아+|저기+|막|뭐지)\.{2,}\s*|(?:어+|음+|그+),\s*)+")
_FILLER_INLINE = re.compile(r"(?:\s+(?:어+|음+|그+)\.{2,}\s+)")
_REPEATED_WORD = re.compile(r"\b([가-힣A-Za-z0-9]{2,})(?:\s+\1)+\b")
_MULTI_SPACE = re.compile(r"\s{2,}")
_META_REFUSAL = re.compile(
    r"(죄송하지만|전사할\s*내용이\s*없|제공된\s*텍스트|요청하신\s*내용|알\s*수\s*없습니다)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PolishResult:
    segments: list[TranscriptSegment]
    polished_text: str
    raw_text: str
    changed: bool
    backend: str


def _safe_confusion_pairs(
    confusion_pairs: list[tuple[str, str]] | None,
) -> list[tuple[str, str]]:
    """Filter out overly short (1-char) confusion sources that cause substring corruption."""
    if not confusion_pairs:
        return []
    return [
        (w.strip(), r.strip())
        for w, r in confusion_pairs
        if len(w.strip()) >= 2 and len(r.strip()) >= 2 and w.strip() != r.strip()
    ]


def apply_heuristic_polish(
    text: str,
    *,
    confusion_pairs: list[tuple[str, str]] | None = None,
) -> str:
    """Zero-latency deterministic Korean cleanup: safe confusion pairs + stutter/filler removal."""
    out = (text or "").strip()
    if not out:
        return ""

    # Apply only >=2-char confusion pairs at word-start boundaries (never corrupt substrings like 뭐→여보)
    safe_pairs = _safe_confusion_pairs(confusion_pairs)
    if safe_pairs:
        ordered_pairs = sorted(safe_pairs, key=lambda pair: -len(pair[0]))
        for wrong, right in ordered_pairs:
            if wrong.isascii():
                out = re.sub(rf"\b{re.escape(wrong)}\b", right, out, flags=re.IGNORECASE)
            else:
                out = re.sub(
                    rf"(?<![가-힣A-Za-z0-9]){re.escape(wrong)}",
                    right,
                    out,
                )

    out = _FILLER_LEADING.sub("", out)
    out = _FILLER_INLINE.sub(" ", out)
    out = _REPEATED_WORD.sub(r"\1", out)
    out = _MULTI_SPACE.sub(" ", out).strip()
    return out


def _is_safe_polish(raw: str, polished: str) -> bool:
    clean_raw = raw.strip()
    clean_pol = polished.strip()
    if not clean_pol:
        return False
    if _META_REFUSAL.search(clean_pol) and not _META_REFUSAL.search(clean_raw):
        return False
    # Never let polisher hallucinate long extra prose beyond original utterance
    max_len = max(int(len(clean_raw) * 1.9) + 35, 100)
    if len(clean_pol) > max_len:
        return False
    return True


def _extract_json_object(raw_text: str) -> dict:
    """Parse a JSON object even when wrapped in markdown code fences (e.g. Claude ```json)."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2:
            text = "\n".join(
                lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:]
            ).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        parsed = json.loads(text[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object from transcript polisher")
    return parsed


class TranscriptPolisher:
    """Speakly-style AI polisher that refines Korean transcripts using before/after context,
    personal Speech Memory confusion pairs, and Memory Palace vocabulary.
    """

    ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
    ANTHROPIC_VERSION = "2023-06-01"
    DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"
    GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(
        self,
        settings: SikiSettings,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._http_transport = http_transport

    def _resolve_anthropic_model(self, *, for_episode: bool = False) -> str:
        if for_episode and self.settings.stt_episode_polish_model.strip():
            return self.settings.stt_episode_polish_model.strip()
        configured = self.settings.stt_polish_model.strip()
        if configured.startswith("claude-"):
            return configured
        return self.DEFAULT_ANTHROPIC_MODEL

    @property
    def backend_name(self) -> str:
        if not self.settings.stt_polish_enabled or self.settings.stt_polish_backend == "off":
            return "off"
        mode = self.settings.stt_polish_backend
        if mode in ("auto", "anthropic") and self.settings.anthropic_api_key.strip():
            return f"anthropic:{self._resolve_anthropic_model()}"
        if mode in ("auto", "openai_compat") and (
            self.settings.llm_api_key.strip() or self.settings.analysis_mode == "local_llm"
        ):
            model = self.settings.llm_model or self.settings.ollama_model
            return f"openai_compat:{model}"
        if mode == "gemini" and self.settings.gemini_api_key.strip():
            return f"gemini:{self.settings.stt_polish_model}"
        if (
            mode == "auto"
            and self.settings.gemini_api_key.strip()
            and self.settings.stt_polish_model.strip().startswith("gemini-")
        ):
            return f"gemini:{self.settings.stt_polish_model.strip()}"
        return "heuristic"

    async def polish_utterance(
        self,
        segments: list[TranscriptSegment],
        *,
        recent_utterances: list[str] | None = None,
        confusion_pairs: list[tuple[str, str]] | None = None,
        palace_terms: list[str] | None = None,
        entity_profiles: list[str] | None = None,
    ) -> PolishResult:
        """Polish a single newly transcribed chunk using recent context & personal dictionary."""
        raw_text = " ".join(s.text.strip() for s in segments if s.text.strip()).strip()
        if not raw_text or not self.settings.stt_polish_enabled or self.settings.stt_polish_backend == "off":
            return PolishResult(
                segments=segments,
                polished_text=raw_text,
                raw_text=raw_text,
                changed=False,
                backend="off",
            )

        safe_pairs = _safe_confusion_pairs(confusion_pairs)
        backend = self.backend_name

        # Filler-only cleanup for LLM input (NEVER blindly pre-replace confusion pairs before LLM!)
        llm_input_segments = [
            s.model_copy(update={"text": apply_heuristic_polish(s.text, confusion_pairs=None)})
            for s in segments
        ]
        llm_input_segments = [s for s in llm_input_segments if s.text.strip()] or segments

        # Full deterministic heuristic fallback (used only when LLM is off/unavailable/fails)
        heur_segments = [
            s.model_copy(update={"text": apply_heuristic_polish(s.text, confusion_pairs=safe_pairs)})
            for s in segments
        ]
        heur_segments = [s for s in heur_segments if s.text.strip()] or segments
        heur_text = " ".join(s.text for s in heur_segments).strip()

        if backend == "heuristic" or len(raw_text) < 4:
            return PolishResult(
                segments=heur_segments,
                polished_text=heur_text,
                raw_text=raw_text,
                changed=(heur_text != raw_text),
                backend="heuristic",
            )

        try:
            polished_texts = await self._polish_segments_llm(
                llm_input_segments,
                recent_utterances=recent_utterances or [],
                confusion_pairs=safe_pairs,
                palace_terms=palace_terms or [],
                entity_profiles=entity_profiles or [],
            )
            if polished_texts and len(polished_texts) == len(llm_input_segments):
                final_segs: list[TranscriptSegment] = []
                for orig_seg, new_txt in zip(llm_input_segments, polished_texts, strict=True):
                    clean_new = new_txt.strip()
                    chosen = clean_new if _is_safe_polish(orig_seg.text, clean_new) else orig_seg.text
                    final_segs.append(orig_seg.model_copy(update={"text": chosen}))
                final_text = " ".join(s.text for s in final_segs).strip()
                if _is_safe_polish(raw_text, final_text):
                    return PolishResult(
                        segments=final_segs,
                        polished_text=final_text,
                        raw_text=raw_text,
                        changed=(final_text != raw_text),
                        backend=backend,
                    )
        except Exception as exc:
            logger.warning("Utterance polish via %s failed (%s); using heuristic polish", backend, exc)

        return PolishResult(
            segments=heur_segments,
            polished_text=heur_text,
            raw_text=raw_text,
            changed=(heur_text != raw_text),
            backend="heuristic",
        )

    async def polish_episode(
        self,
        combined_text: str,
        *,
        room_context: str = "",
        confusion_pairs: list[tuple[str, str]] | None = None,
        palace_terms: list[str] | None = None,
        entity_profiles: list[str] | None = None,
    ) -> str:
        """Holistic Speakly-style polish across an assembled conversation (before & after context)."""
        raw = (combined_text or "").strip()
        if not raw or not self.settings.stt_polish_enabled or self.settings.stt_polish_backend == "off":
            return raw

        safe_pairs = _safe_confusion_pairs(confusion_pairs)
        llm_input = "\n".join(
            apply_heuristic_polish(line, confusion_pairs=None)
            for line in raw.splitlines()
            if line.strip()
        ).strip() or raw
        heur = "\n".join(
            apply_heuristic_polish(line, confusion_pairs=safe_pairs)
            for line in raw.splitlines()
            if line.strip()
        ).strip() or raw

        backend = self.backend_name
        if backend == "heuristic" or len(raw) < 10:
            return heur

        pair_hint = (
            ", ".join(f"{w}→{r}" for w, r in safe_pairs[:30])
            if safe_pairs
            else ""
        )
        vocab_hint = ", ".join(list(dict.fromkeys(palace_terms or []))[:40])
        profile_lines = [p.strip() for p in (entity_profiles or []) if p.strip()][:40]

        system_prompt = (
            "당신은 한국어 음성 전사 문맥 복원·다듬기 전문가입니다. "
            "반드시 JSON 객체 하나만 반환하세요: {\"polished_text\": \"...\"}.\n"
            "규칙:\n"
            "1) [말투 절대 보존] 화자의 원래 말투(반말·존댓말·혼잣말 어투, '나'/'저')를 절대 바꾸지 마세요. "
            "반말 문장을 존댓말('~요', '~습니다', '나→저')로 바꾸거나, "
            "중간에 존댓말이 한 문장 섞여 있다고 나머지 반말까지 존댓말로 통일하지 마세요. "
            "말끝이 끊긴 문장에 원문에 없는 서술어('~다녀요' 등)를 임의로 덧붙이지 마세요.\n"
            "2) [음운·문맥 기반 복원 · 과잉 교정 금지] 대화 앞뒤 전체 맥락과 [등록된 인물·고유명사 사전]을 "
            "활용해 문맥상 어색하고 발음이 유사한 STT 오인식만 원래 표현으로 복원하세요. "
            "원문이 이미 문맥상 자연스럽고 말이 되면 절대 다른 단어로 바꾸지 마세요. "
            "[사용자 혼동 단어 참고]는 과거 사례일 뿐이므로 문맥상 맞을 때만 선택적으로 적용하세요.\n"
            "3) '어...', '음...', '그...' 같은 불필요한 추임새와 반복 더듬기를 제거하고 "
            "자연스러운 띄어쓰기와 문장부호를 적용하세요.\n"
            "4) 말하다 즉석에서 정정한 표현('도쿄... 아니 제주도로')은 의도가 자연스럽게 읽히게 정리하되, "
            "화자가 말하지 않은 사실·일정·숫자는 절대 지어내거나 삭제하지 마세요.\n"
            "5) 여러 줄 대화면 읽기 편한 단락이나 줄바꿈으로 정리하세요."
        )
        ctx_parts: list[str] = []
        if profile_lines:
            ctx_parts.append("[등록된 인물·고유명사 사전]\n- " + "\n- ".join(profile_lines))
        if room_context.strip():
            ctx_parts.append(f"[관련 기억 궁전 맥락]\n{room_context.strip()[:600]}")
        if pair_hint:
            ctx_parts.append(f"[사용자 혼동 단어 참고(문맥 일치 시에만 적용)]\n{pair_hint}")
        if vocab_hint:
            ctx_parts.append(f"[고유명사·키워드]\n{vocab_hint}")
        ctx_block = ("\n\n".join(ctx_parts) + "\n\n") if ctx_parts else ""
        user_prompt = f"{ctx_block}[전체 대화 원문]\n{llm_input}"

        try:
            parsed = await self._call_json_llm(system_prompt, user_prompt, for_episode=True)
            candidate = str(parsed.get("polished_text", "")).strip()
            if _is_safe_polish(raw, candidate):
                return candidate
        except Exception as exc:
            logger.warning("Episode polish via %s failed (%s); keeping heuristic text", backend, exc)

        return heur

    async def _polish_segments_llm(
        self,
        segments: list[TranscriptSegment],
        *,
        recent_utterances: list[str],
        confusion_pairs: list[tuple[str, str]],
        palace_terms: list[str],
        entity_profiles: list[str],
    ) -> list[str] | None:
        system_prompt = (
            "당신은 실시간 한국어 음성 전사 문맥 복원·다듬기 엔진입니다. "
            "반드시 JSON 객체 하나만 반환하세요: {\"segments\": [\"다듬어진 문장1\", ...]}.\n"
            "규칙:\n"
            "1) 입력된 segments 배열과 정확히 같은 개수와 순서를 유지하세요.\n"
            "2) [말투 절대 보존] 화자의 원래 말투(반말·존댓말·'나'/'저')를 절대 바꾸지 마세요. "
            "반말을 존댓말로 고치거나 없는 끝맺음 서술어를 덧붙이지 마세요.\n"
            "3) [음운·문맥 기반 적극 유추 복원] 직전 대화 맥락·[등록된 인물·고유명사 사전]·"
            "혼동 단어 사전을 보고, "
            "발음이 뭉개져 문맥상 어색하게 오인식된 단어(이름·별명·한영 혼용·일상 표현)를 "
            "발음 유사도와 문맥으로 원래 표현에 맞게 복원하세요.\n"
            "4) '어...', '음...', '그...' 같은 추임새와 더듬기를 제거하고 띄어쓰기·문장부호를 다듬으세요.\n"
            "5) 화자가 실제로 말하지 않은 사실을 지어내거나 핵심 내용을 삭제하지 마세요."
        )
        ctx_lines: list[str] = []
        if entity_profiles:
            ctx_lines.append("등록된 인물·고유명사 사전:\n- " + "\n- ".join(entity_profiles[:35]))
        if recent_utterances:
            ctx_lines.append("직전 대화 맥락:\n- " + "\n- ".join(recent_utterances[-4:]))
        if confusion_pairs:
            pairs_str = ", ".join(f"{w}→{r}" for w, r in confusion_pairs[:30])
            ctx_lines.append(f"사용자 교정 단어쌍: {pairs_str}")
        if palace_terms:
            ctx_lines.append(f"고유명사/주제어: {', '.join(list(dict.fromkeys(palace_terms))[:35])}")
        ctx_header = ("\n\n".join(ctx_lines) + "\n\n") if ctx_lines else ""

        seg_payload = json.dumps([s.text for s in segments], ensure_ascii=False)
        user_prompt = f"{ctx_header}다듬을 segments 배열:\n{seg_payload}"

        parsed = await self._call_json_llm(system_prompt, user_prompt)
        out_list = parsed.get("segments")
        if isinstance(out_list, list) and all(isinstance(x, str) for x in out_list):
            return out_list
        return None

    async def _call_json_llm(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        for_episode: bool = False,
    ) -> dict:
        backend = self.backend_name
        if backend.startswith("anthropic:"):
            model = self._resolve_anthropic_model(for_episode=for_episode)
            payload = {
                "model": model,
                # Reasoning tokens count toward max_tokens, so long episodes need headroom
                "max_tokens": 8192 if for_episode else 1536,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }
            async with httpx.AsyncClient(
                timeout=(
                    self.settings.stt_episode_polish_timeout_seconds
                    if for_episode
                    else self.settings.stt_polish_timeout_seconds
                ),
                transport=self._http_transport,
            ) as client:
                resp = await client.post(
                    self.ANTHROPIC_URL,
                    headers={
                        "x-api-key": self.settings.anthropic_api_key.strip(),
                        "anthropic-version": self.ANTHROPIC_VERSION,
                        "content-type": "application/json",
                    },
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
            text = "".join(
                str(block.get("text", ""))
                for block in data.get("content", [])
                if isinstance(block, dict) and block.get("type") == "text"
            ).strip()
            return _extract_json_object(text)

        if backend.startswith("gemini:"):
            model = (
                self.settings.stt_episode_polish_model.strip()
                if for_episode and self.settings.stt_episode_polish_model.strip()
                else self.settings.stt_polish_model.strip()
            )
            payload = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "temperature": 0.0,
                },
            }
            async with httpx.AsyncClient(
                timeout=self.settings.stt_polish_timeout_seconds,
                transport=self._http_transport,
            ) as client:
                url = f"{self.GEMINI_BASE_URL}/{model}:generateContent"
                resp = await client.post(
                    url,
                    headers={
                        "x-goog-api-key": self.settings.gemini_api_key.strip(),
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
                candidates = data.get("candidates") or []
                parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
                text = "".join(
                    str(p.get("text", "")) for p in parts if isinstance(p, dict)
                ).strip()
                return _extract_json_object(text)

        if backend.startswith("openai_compat:"):
            if self.settings.analysis_mode == "local_llm":
                base_url = f"{self.settings.ollama_base_url.rstrip('/')}/v1"
                model = self.settings.ollama_model
                api_key = "ollama"
            else:
                base_url = (self.settings.llm_base_url or "https://api.openai.com/v1").rstrip("/")
                model = self.settings.llm_model or "gpt-4o-mini"
                api_key = self.settings.llm_api_key.strip()
            async with httpx.AsyncClient(
                timeout=self.settings.stt_polish_timeout_seconds,
                transport=self._http_transport,
            ) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": model,
                        "response_format": {"type": "json_object"},
                        "temperature": 0.0,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    },
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
            return _extract_json_object(content)

        raise RuntimeError(f"Unsupported polish backend: {backend}")
