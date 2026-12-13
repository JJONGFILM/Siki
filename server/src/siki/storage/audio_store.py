"""Durable atomic audio chunk storage decoupled from STT/LLM pipelines."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


class AudioStore:
    """Stores raw uploaded audio segments atomically on disk."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir
        self.root_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def extension_for_mime(mime_type: str) -> str:
        mapping = {
            "audio/wav": ".wav",
            "audio/x-wav": ".wav",
            "audio/ogg": ".ogg",
            "audio/opus": ".opus",
            "audio/webm": ".webm",
            "audio/mp4": ".m4a",
            "audio/mpeg": ".mp3",
            "audio/pcm": ".pcm",
        }
        return mapping.get(mime_type.lower().split(";")[0].strip(), ".bin")

    def save_atomic(self, chunk_id: str, payload: bytes, mime_type: str) -> tuple[Path, str, int]:
        """Write audio bytes atomically via temp file + os.replace.

        Returns (final_path, sha256_hex, byte_size).
        """
        sha256 = hashlib.sha256(payload).hexdigest()
        ext = self.extension_for_mime(mime_type)
        final_path = self.root_dir / f"{chunk_id}{ext}"
        tmp_path = self.root_dir / f".{chunk_id}{ext}.tmp"

        with open(tmp_path, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())

        os.replace(tmp_path, final_path)
        return final_path, sha256, len(payload)

    def delete_file(self, audio_path: str | Path | None) -> bool:
        if not audio_path:
            return False
        path = Path(audio_path)
        try:
            if path.exists():
                path.unlink()
                return True
        except OSError:
            return False
        return False
