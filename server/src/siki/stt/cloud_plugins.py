"""Cloud Korean STT plugins (ReturnZero, Clova Speech, MAI-Transcribe, Gemini) and test transcriber."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import wave
from pathlib import Path

import httpx
import numpy as np

from siki.speaker.verifier import load_audio_mono_16k
from siki.stt.base import RawSegment, STTResult, Transcriber
from siki.stt.text_sanitizer import sanitize_korean_text


class ReturnZeroTranscriber(Transcriber):
    """ReturnZero (VITO) Korean conversational STT plugin."""

    AUTH_URL = "https://openapi.vito.ai/v1/authenticate"
    TRANSCRIBE_URL = "https://openapi.vito.ai/v1/transcribe"

    def __init__(self, client_id: str, client_secret: str) -> None:
        if not client_id or not client_secret:
            raise ValueError("ReturnZero requires RETURNZERO_CLIENT_ID and RETURNZERO_CLIENT_SECRET")
        self.client_id = client_id
        self.client_secret = client_secret

    @property
    def name(self) -> str:
        return "returnzero:vito"

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
    ) -> STTResult:
        async with httpx.AsyncClient(timeout=60.0) as client:
            auth_resp = await client.post(
                self.AUTH_URL,
                data={"client_id": self.client_id, "client_secret": self.client_secret},
            )
            auth_resp.raise_for_status()
            token = auth_resp.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            config: dict[str, object] = {
                "use_diarization": True,
                "use_itn": True,
                "use_punctuation": True,
            }
            if custom_vocab:
                config["keywords"] = custom_vocab[:100]

            with open(audio_path, "rb") as f:
                submit_resp = await client.post(
                    self.TRANSCRIBE_URL,
                    headers=headers,
                    data={"config": json.dumps(config, ensure_ascii=False)},
                    files={"file": (audio_path.name, f, "application/octet-stream")},
                )
            submit_resp.raise_for_status()
            job_id = submit_resp.json()["id"]

            for _ in range(60):
                poll_resp = await client.get(f"{self.TRANSCRIBE_URL}/{job_id}", headers=headers)
                poll_resp.raise_for_status()
                body = poll_resp.json()
                status = body.get("status")
                if status == "completed":
                    utterances = body.get("results", {}).get("utterances", [])
                    segments = [
                        RawSegment(
                            start_ms=int(u.get("start_at", 0)),
                            end_ms=int(u.get("start_at", 0)) + int(u.get("duration", 0)),
                            text=str(u.get("msg", "")).strip(),
                            speaker_id=f"speaker_{u.get('spk', 0)}",
                            confidence=1.0,
                        )
                        for u in utterances
                        if str(u.get("msg", "")).strip()
                    ]
                    return STTResult(
                        engine=self.name,
                        language="ko-KR",
                        full_text=" ".join(s.text for s in segments),
                        segments=segments,
                    )
                if status == "failed":
                    raise RuntimeError(f"ReturnZero transcription failed: {body}")
                await asyncio.sleep(1.0)
            raise TimeoutError("ReturnZero transcription timed out")


class ClovaSpeechTranscriber(Transcriber):
    """Naver Clova Speech Korean STT plugin."""

    def __init__(self, invoke_url: str, secret_key: str) -> None:
        if not invoke_url or not secret_key:
            raise ValueError("Clova Speech requires CLOVA_SPEECH_INVOKE_URL and CLOVA_SPEECH_SECRET_KEY")
        self.invoke_url = invoke_url.rstrip("/")
        self.secret_key = secret_key

    @property
    def name(self) -> str:
        return "naver:clova-speech"

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
    ) -> STTResult:
        params: dict[str, object] = {
            "language": "ko-KR" if language.startswith("ko") else language,
            "completion": "sync",
            "diarization": {"enable": True},
        }
        if custom_vocab:
            params["boostings"] = [{"words": ",".join(custom_vocab[:100])}]

        async with httpx.AsyncClient(timeout=60.0) as client:
            with open(audio_path, "rb") as f:
                resp = await client.post(
                    f"{self.invoke_url}/recognizer/upload",
                    headers={"X-CLOVASPEECH-API-KEY": self.secret_key},
                    data={"params": json.dumps(params, ensure_ascii=False)},
                    files={"media": (audio_path.name, f, "application/octet-stream")},
                )
            resp.raise_for_status()
            data = resp.json()

        raw_segments = data.get("segments", [])
        segments = [
            RawSegment(
                start_ms=int(seg.get("start", 0)),
                end_ms=int(seg.get("end", 0)),
                text=str(seg.get("text", "")).strip(),
                speaker_id=f"speaker_{seg.get('speaker', {}).get('label', '0')}",
                confidence=float(seg.get("confidence", 0.0)),
            )
            for seg in raw_segments
            if str(seg.get("text", "")).strip()
        ]
        full_text = str(data.get("text", "")).strip() or " ".join(s.text for s in segments)
        return STTResult(
            engine=self.name,
            language="ko-KR",
            full_text=full_text,
            segments=segments,
        )


class MaiTranscriber(Transcriber):
    """Microsoft MAI-Transcribe STT plugin via the Azure Speech fast transcription API."""

    API_VERSION = "2025-10-15"

    def __init__(
        self,
        endpoint: str,
        api_key: str,
        model: str = "MAI-Transcribe-2.5",
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not endpoint or not api_key:
            raise ValueError("MAI-Transcribe requires SIKI_AZURE_SPEECH_ENDPOINT and SIKI_AZURE_SPEECH_KEY")
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.model = model
        self._http_transport = http_transport

    @property
    def name(self) -> str:
        return f"microsoft:{self.model}"

    @staticmethod
    def _to_wav(audio_path: Path) -> bytes:
        """The API takes WAV, MP3, FLAC or Ogg-Opus, but the phone records M4A."""
        samples, sample_rate, _ = load_audio_mono_16k(audio_path)
        pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm.tobytes())
        return buffer.getvalue()

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
    ) -> STTResult:
        definition: dict[str, object] = {
            "locales": [language.split("-")[0]],
            "enhancedMode": {
                "enabled": True,
                "model": self.model,
                "modelOptions": {"timestamps": "segment"},
            },
            "diarization": {"enabled": True},
            # Masked words ("**") would be rewritten into something never said by the polisher
            "profanityFilterMode": "None",
        }
        phrases = list(dict.fromkeys(v.strip() for v in custom_vocab or [] if v.strip()))
        if phrases:
            definition["phraseList"] = {"phrases": phrases}

        wav = await asyncio.to_thread(self._to_wav, audio_path)
        async with httpx.AsyncClient(timeout=60.0, transport=self._http_transport) as client:
            resp = await client.post(
                f"{self.endpoint}/speechtotext/transcriptions:transcribe",
                params={"api-version": self.API_VERSION},
                headers={"Ocp-Apim-Subscription-Key": self.api_key},
                data={"definition": json.dumps(definition, ensure_ascii=False)},
                files={"audio": ("audio.wav", wav, "audio/wav")},
            )
        resp.raise_for_status()

        segments = []
        for phrase in resp.json().get("phrases", []):
            text = sanitize_korean_text(str(phrase.get("text", "")))
            if not text:
                continue
            start_ms = int(phrase.get("offsetMilliseconds", 0))
            segments.append(
                RawSegment(
                    start_ms=start_ms,
                    end_ms=start_ms + int(phrase.get("durationMilliseconds", 0)),
                    text=text,
                    speaker_id=f"speaker_{phrase.get('speaker', 0)}",
                    confidence=float(phrase.get("confidence", 0.0)),
                )
            )
        return STTResult(
            engine=self.name,
            language="ko-KR" if language.startswith("ko") else language,
            full_text=" ".join(s.text for s in segments),
            segments=segments,
        )


class GeminiTranscriber(Transcriber):
    """Google Gemini Korean STT plugin supporting `gemini-transcribe-1`
    (native `audioTranscriptionConfig`) with optional explicit fallback model.
    """

    BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
    DEFAULT_FALLBACK_MODEL = ""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-transcribe-1",
        fallback_model: str = DEFAULT_FALLBACK_MODEL,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("Gemini STT requires SIKI_GEMINI_API_KEY")
        self.api_key = api_key
        self.model = model
        self.fallback_model = fallback_model
        self._http_transport = http_transport

    @property
    def name(self) -> str:
        return f"google:{self.model}"

    @staticmethod
    def _is_dedicated_transcribe_model(model_name: str) -> bool:
        return "transcribe" in model_name.lower()

    @staticmethod
    def _supports_diarized_json(model_name: str) -> bool:
        return not GeminiTranscriber._is_dedicated_transcribe_model(model_name)

    @staticmethod
    def _parse_diarized_turns(raw_text: str, duration_ms: int) -> list[RawSegment]:
        text = raw_text.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if len(lines) >= 2:
                text = "\n".join(
                    lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:]
                ).strip()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, dict) and isinstance(parsed.get("segments"), list):
            parsed = parsed["segments"]
        if not isinstance(parsed, list):
            return []

        raw_items: list[tuple[str, int | None, int | None, str]] = []
        for idx, item in enumerate(parsed):
            if not isinstance(item, dict):
                continue
            seg_text = sanitize_korean_text(str(item.get("text", "")).strip())
            if not seg_text:
                continue
            spk = str(
                item.get("speaker") or item.get("speaker_id") or f"speaker_{idx % 2 + 1}"
            ).strip()
            s_val = item.get("start_ms")
            e_val = item.get("end_ms")
            start_ms = int(s_val) if isinstance(s_val, (int, float)) else None
            end_ms = int(e_val) if isinstance(e_val, (int, float)) else None
            raw_items.append((spk, start_ms, end_ms, seg_text))

        if not raw_items:
            return []

        total_chars = max(1, sum(len(t[3]) for t in raw_items))
        cursor_ms = 0
        built: list[RawSegment] = []
        for spk, s_ms, e_ms, seg_text in raw_items:
            est_dur = max(250, int(duration_ms * (len(seg_text) / total_chars)))
            start = max(0, min(duration_ms, s_ms if s_ms is not None else cursor_ms))
            end = max(start + 150, min(duration_ms, e_ms if e_ms is not None else start + est_dur))
            cursor_ms = end
            built.append(
                RawSegment(
                    start_ms=start,
                    end_ms=end,
                    text=seg_text,
                    speaker_id=spk,
                    confidence=0.95,
                )
            )

        # Merge consecutive turns spoken by the exact same speaker across brief pauses
        merged: list[RawSegment] = []
        for seg in built:
            if (
                merged
                and merged[-1].speaker_id == seg.speaker_id
                and seg.start_ms - merged[-1].end_ms <= 1500
            ):
                prev = merged[-1]
                merged[-1] = RawSegment(
                    start_ms=prev.start_ms,
                    end_ms=max(prev.end_ms, seg.end_ms),
                    text=f"{prev.text} {seg.text}".strip(),
                    speaker_id=prev.speaker_id,
                    confidence=prev.confidence,
                )
            else:
                merged.append(seg)
        return merged

    @staticmethod
    def _parse_native_diarized_parts(parts: list[object], duration_ms: int) -> list[RawSegment]:
        """Parse `gemini-transcribe-1` native `audioTranscription` parts with `speakerLabel`."""
        raw_items: list[tuple[str, str]] = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            at = part.get("audioTranscription")
            if not isinstance(at, dict):
                continue
            seg_text = sanitize_korean_text(str(at.get("text") or part.get("text") or "").strip())
            if not seg_text:
                continue
            spk = str(at.get("speakerLabel") or "speaker_0").strip().replace(":", "_")
            raw_items.append((spk, seg_text))

        if not raw_items:
            return []

        total_chars = max(1, sum(len(t[1]) for t in raw_items))
        cursor_ms = 0
        built: list[RawSegment] = []
        for idx, (spk, seg_text) in enumerate(raw_items):
            if idx == len(raw_items) - 1:
                end = max(cursor_ms + 150, duration_ms)
            else:
                est_dur = max(250, int(duration_ms * (len(seg_text) / total_chars)))
                end = min(duration_ms, cursor_ms + est_dur)
            start = min(cursor_ms, max(0, duration_ms - 150))
            end = max(start + 150, min(duration_ms, end))
            cursor_ms = end
            built.append(
                RawSegment(
                    start_ms=start,
                    end_ms=end,
                    text=seg_text,
                    speaker_id=spk,
                    confidence=0.95,
                )
            )

        merged: list[RawSegment] = []
        for seg in built:
            if merged and merged[-1].speaker_id == seg.speaker_id:
                prev = merged[-1]
                merged[-1] = RawSegment(
                    start_ms=prev.start_ms,
                    end_ms=max(prev.end_ms, seg.end_ms),
                    text=f"{prev.text} {seg.text}".strip(),
                    speaker_id=prev.speaker_id,
                    confidence=prev.confidence,
                )
            else:
                merged.append(seg)
        return merged

    async def _call_model(
        self,
        client: httpx.AsyncClient,
        model_name: str,
        *,
        mime_type: str,
        audio_b64: str,
        language: str,
        custom_vocab: list[str] | None,
        context_hints: list[str] | None = None,
    ) -> tuple[str, bool, list[object]]:
        diarize = self._supports_diarized_json(model_name)
        is_transcribe = self._is_dedicated_transcribe_model(model_name)
        parts: list[dict[str, object]] = [
            {
                "inlineData": {
                    "mimeType": mime_type,
                    "data": audio_b64,
                }
            }
        ]
        clean_vocab = [v.strip() for v in (custom_vocab or []) if v and v.strip()]
        clean_ctx = [c.strip() for c in (context_hints or []) if c and c.strip()][-4:]

        payload: dict[str, object] = {"contents": [{"parts": parts}]}
        if is_transcribe:
            lang_code = "ko-KR" if language.startswith("ko") else language
            audio_cfg: dict[str, object] = {
                "languageCodes": [lang_code],
                "diarization": True,
            }
            if clean_vocab:
                audio_cfg["customVocabulary"] = list(dict.fromkeys(clean_vocab))[:200]
            payload["generationConfig"] = {"audioTranscriptionConfig": audio_cfg}
        elif diarize:
            vocab_clause = (
                f" 참고 고유명사/용어: {', '.join(clean_vocab[:100])}."
                if clean_vocab
                else ""
            )
            ctx_clause = (
                " 직전 대화 맥락(참고용, 다시 출력하지 말 것): "
                + " / ".join(clean_ctx)
                + "."
                if clean_ctx
                else ""
            )
            parts.append(
                {
                    "text": (
                        f"이 한국어({language}) 오디오를 화자별로 분리해 JSON 배열로만 출력하세요. "
                        '형식: [{"speaker": "speaker_1", "start_ms": 0, "end_ms": 2500, "text": "..."}]. '
                        "규칙: 같은 화자는 일관된 speaker ID(speaker_1, speaker_2...)를 쓰고, "
                        "짧은 대답('응', '어', '맞아' 등)이라도 화자가 바뀌면 반드시 별도 항목으로 나누며, "
                        "각 발화의 시작/종료 시각(ms)을 기입하고 원문을 빠짐없이 정확히 전사하세요. "
                        f"사람 말소리가 전혀 없으면 빈 배열 []만 출력하세요.{ctx_clause}{vocab_clause}"
                    )
                }
            )
            payload["generationConfig"] = {
                "responseMimeType": "application/json",
                "temperature": 0.0,
                "thinkingConfig": {"thinkingLevel": "minimal"},
            }

        endpoint = f"{self.BASE_URL}/{model_name}:generateContent"
        resp = await client.post(
            endpoint,
            headers={
                "x-goog-api-key": self.api_key,
                "Content-Type": "application/json",
            },
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()

        candidates = data.get("candidates") or []
        resp_parts: list[object] = []
        text_parts = []
        if candidates:
            resp_parts = candidates[0].get("content", {}).get("parts", []) or []
            for part in resp_parts:
                if isinstance(part, dict) and part.get("text"):
                    text_parts.append(str(part["text"]).strip())
        return " ".join(text_parts).strip(), diarize, resp_parts

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
        context_hints: list[str] | None = None,
    ) -> STTResult:
        raw_bytes = audio_path.read_bytes()
        ext = audio_path.suffix.lower()
        if ext in (".m4a", ".mp4"):
            mime_type = "audio/mp4"
        elif ext == ".wav":
            mime_type = "audio/wav"
        else:
            mime_type = "audio/ogg"

        duration_ms = 2000
        try:
            _, _, dur_s = load_audio_mono_16k(audio_path)
            if dur_s > 0:
                duration_ms = max(500, int(dur_s * 1000))
        except Exception:
            pass

        audio_b64 = base64.b64encode(raw_bytes).decode("ascii")
        candidate_models: list[str] = [self.model]
        if self.fallback_model and self.fallback_model not in candidate_models:
            candidate_models.append(self.fallback_model)

        used_model = self.model
        raw_out = ""
        was_diarized = False
        resp_parts: list[object] = []
        async with httpx.AsyncClient(timeout=60.0, transport=self._http_transport) as client:
            last_exc: Exception | None = None
            for idx, model_name in enumerate(candidate_models):
                used_model = model_name
                try:
                    raw_out, was_diarized, resp_parts = await self._call_model(
                        client,
                        model_name,
                        mime_type=mime_type,
                        audio_b64=audio_b64,
                        language=language,
                        custom_vocab=custom_vocab,
                        context_hints=context_hints,
                    )
                    last_exc = None
                    break
                except httpx.HTTPStatusError as exc:
                    last_exc = exc
                    if exc.response.status_code in (500, 502, 503, 504):
                        await asyncio.sleep(1.0)
                        try:
                            raw_out, was_diarized, resp_parts = await self._call_model(
                                client,
                                model_name,
                                mime_type=mime_type,
                                audio_b64=audio_b64,
                                language=language,
                                custom_vocab=custom_vocab,
                                context_hints=context_hints,
                            )
                            last_exc = None
                            break
                        except httpx.HTTPStatusError as retry_exc:
                            last_exc = retry_exc
                            if idx + 1 >= len(candidate_models):
                                raise
                    elif (
                        exc.response.status_code in (400, 404, 429)
                        and idx + 1 < len(candidate_models)
                    ):
                        continue
                    else:
                        raise
            if last_exc is not None:
                raise last_exc

        segments: list[RawSegment] = []
        if was_diarized:
            segments = self._parse_diarized_turns(raw_out, duration_ms)
        elif resp_parts:
            segments = self._parse_native_diarized_parts(resp_parts, duration_ms)

        if not segments and raw_out and raw_out.strip() != "[]":
            cleaned = sanitize_korean_text(raw_out)
            if cleaned:
                segments = [
                    RawSegment(
                        start_ms=0,
                        end_ms=duration_ms,
                        text=cleaned,
                        speaker_id="speaker_0",
                        confidence=0.95,
                    )
                ]

        full_text = " ".join(s.text for s in segments).strip()
        return STTResult(
            engine=f"google:{used_model}",
            language="ko-KR" if language.startswith("ko") else language,
            full_text=full_text,
            segments=segments,
        )


class MockTranscriber(Transcriber):
    """Deterministic transcriber for unit/integration tests and dry runs."""

    def __init__(self, fixed_text: str = "도쿄 여행이나 갈까? 내일 오후 3시에 강남역 식당 예약해줘.") -> None:
        self.fixed_text = fixed_text

    @property
    def name(self) -> str:
        return "mock:ko"

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
    ) -> STTResult:
        duration_ms = 2000
        try:
            with wave.open(str(audio_path), "rb") as wf:
                if wf.getframerate() > 0:
                    duration_ms = max(500, int((wf.getnframes() / wf.getframerate()) * 1000))
        except (wave.Error, OSError):
            pass

        return STTResult(
            engine=self.name,
            language="ko-KR",
            full_text=self.fixed_text,
            segments=[
                RawSegment(
                    start_ms=0,
                    end_ms=duration_ms,
                    text=self.fixed_text,
                    speaker_id="speaker_0",
                    confidence=0.95,
                )
            ],
        )
