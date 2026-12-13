"""Cloud Korean STT plugins (ReturnZero VITO, Naver Clova Speech) and test transcriber."""

from __future__ import annotations

import asyncio
import base64
import json
import wave
from pathlib import Path

import httpx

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


class GeminiTranscriber(Transcriber):
    """Google Gemini Transcribe 1 (`gemini-transcribe-1`) Korean STT plugin."""

    BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(self, api_key: str, model: str = "gemini-transcribe-1") -> None:
        if not api_key:
            raise ValueError("Gemini STT requires SIKI_GEMINI_API_KEY")
        self.api_key = api_key
        self.model = model

    @property
    def name(self) -> str:
        return f"google:{self.model}"

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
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

        parts: list[dict[str, object]] = [
            {
                "inlineData": {
                    "mimeType": mime_type,
                    "data": base64.b64encode(raw_bytes).decode("ascii"),
                }
            }
        ]
        if custom_vocab:
            vocab_hint = ", ".join(custom_vocab[:100])
            parts.append(
                {
                    "text": (
                        f"한국어({language}) 대화를 원문 그대로 정확히 전사하세요. "
                        f"참고 고유명사/용어: {vocab_hint}"
                    )
                }
            )

        endpoint = f"{self.BASE_URL}/{self.model}:generateContent"
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                endpoint,
                headers={
                    "x-goog-api-key": self.api_key,
                    "Content-Type": "application/json",
                },
                json={"contents": [{"parts": parts}]},
            )
            resp.raise_for_status()
            data = resp.json()

        candidates = data.get("candidates") or []
        text_parts = []
        if candidates:
            for part in candidates[0].get("content", {}).get("parts", []) or []:
                if isinstance(part, dict) and part.get("text"):
                    text_parts.append(str(part["text"]).strip())
        full_text = sanitize_korean_text(" ".join(text_parts).strip())
        segments = (
            [
                RawSegment(
                    start_ms=0,
                    end_ms=duration_ms,
                    text=full_text,
                    speaker_id="speaker_0",
                    confidence=0.95,
                )
            ]
            if full_text
            else []
        )
        return STTResult(
            engine=self.name,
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
