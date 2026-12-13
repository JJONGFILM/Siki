"""Tests for self-hosted Android OTA update metadata and APK streaming endpoints."""

from __future__ import annotations

import hashlib
import json

import httpx
import pytest


@pytest.mark.asyncio
async def test_android_ota_latest_metadata_and_apk_download(app, settings) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Before publishing any APK
        empty = await client.get("/v1/app/android/latest")
        assert empty.status_code == 200
        assert empty.json() == {"available": False}

        missing_apk = await client.get("/v1/app/android/latest.apk")
        assert missing_apk.status_code == 404

        # Publish a synthetic APK + metadata
        releases_dir = settings.releases_dir
        releases_dir.mkdir(parents=True, exist_ok=True)
        fake_apk = b"PK\x03\x04fake-siki-apk-payload"
        sha = hashlib.sha256(fake_apk).hexdigest()
        (releases_dir / "siki-latest.apk").write_bytes(fake_apk)
        (releases_dir / "android-latest.json").write_text(
            json.dumps(
                {
                    "version_code": 7,
                    "version_name": "0.3.0",
                    "sha256": sha,
                    "release_notes": "인앱 원탭 자동 업데이트 지원",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        meta = await client.get("/v1/app/android/latest")
        assert meta.status_code == 200
        body = meta.json()
        assert body["available"] is True
        assert body["version_code"] == 7
        assert body["version_name"] == "0.3.0"
        assert body["sha256"] == sha
        assert body["size_bytes"] == len(fake_apk)
        assert body["download_url"] == "/v1/app/android/latest.apk"

        head_resp = await client.head("/v1/app/android/latest.apk")
        assert head_resp.status_code == 200
        assert head_resp.headers["content-type"] == "application/vnd.android.package-archive"
        assert int(head_resp.headers["content-length"]) == len(fake_apk)

        apk_resp = await client.get("/v1/app/android/latest.apk")
        assert apk_resp.status_code == 200
        assert apk_resp.content == fake_apk
        assert apk_resp.headers["content-type"] == "application/vnd.android.package-archive"
        assert "Siki-v0.3.0.apk" in apk_resp.headers.get("content-disposition", "")

    app.state.db.close()
