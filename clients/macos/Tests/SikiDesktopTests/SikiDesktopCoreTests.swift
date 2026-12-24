import Foundation
import SikiDesktopCore

private func assertEqual<T: Equatable>(_ actual: T, _ expected: T, _ label: String) {
    if actual != expected {
        fputs("FAIL [\(label)]: expected \(expected), got \(actual)\n", stderr)
        exit(1)
    }
}

private func assertTrue(_ cond: Bool, _ label: String) {
    if !cond {
        fputs("FAIL [\(label)]: expected true\n", stderr)
        exit(1)
    }
}

@main
struct SikiDesktopSelfTestMain {
    static func main() throws {
        // 1. Pairing URI round-trip
        let payload = SikiPairingPayload(
            serverUrl: "http://100.64.10.5:8765/",
            lanUrl: "http://192.168.0.12:8765/",
            apiKey: "siki-secret-123"
        )
        let uri = payload.toURIString()
        assertTrue(uri.hasPrefix("siki://pair?"), "pairing_uri_prefix")

        let parsed = SikiPairingPayload.parse(uri)
        assertEqual(parsed?.serverUrl, "http://100.64.10.5:8765", "pairing_server")
        assertEqual(parsed?.lanUrl, "http://192.168.0.12:8765", "pairing_lan")
        assertEqual(parsed?.apiKey, "siki-secret-123", "pairing_key")

        // 2. Invalid URI & plain HTTP fallback
        assertTrue(SikiPairingPayload.parse("not-a-uri") == nil, "reject_invalid_uri")
        let plain = SikiPairingPayload.parse("https://siki.example.com/")
        assertEqual(plain?.serverUrl, "https://siki.example.com", "plain_http_server")
        assertEqual(plain?.lanUrl, "https://siki.example.com", "plain_http_lan")
        assertEqual(plain?.apiKey, "", "plain_http_key")

        // 3. Network endpoint priority & MCP URL
        let ep = SikiNetworkEndpoints(
            localUrl: "http://127.0.0.1:8765",
            lanUrl: "http://192.168.0.10:8765",
            tailscaleUrl: "http://100.77.88.99:8765",
            publicUrl: "https://siki.example.com"
        )
        assertEqual(ep.preferredPhoneServerUrl, "http://100.77.88.99:8765", "preferred_phone_url")
        assertEqual(ep.preferredLanUrl, "http://192.168.0.10:8765", "preferred_lan_url")
        assertEqual(ep.mcpEndpoint(token: "tok123"), "https://siki.example.com/mcp/tok123", "mcp_url")
        assertTrue(NetworkDiscovery.isTailscaleCGNAT("100.97.47.15"), "tailscale_cgnat_true")
        assertTrue(!NetworkDiscovery.isTailscaleCGNAT("192.168.0.2"), "tailscale_cgnat_false")

        // 4. Config store save/load & LaunchAgent environment generation
        let tmpDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("siki-macos-test-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tmpDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmpDir) }

        let store = SikiDesktopConfigStore(
            configURL: tmpDir.appendingPathComponent("desktop.json"),
            launchAgentURL: tmpDir.appendingPathComponent("com.siki.server.plist")
        )
        var cfg = store.load()
        cfg.apiKey = "test-api-key"
        cfg.sttBackend = .gemini
        cfg.speakerMatchThreshold = 0.44
        cfg.duetBridgeEnabled = true
        cfg.jevApiKey = "test-jev-key"
        cfg.fastLaneEnabled = true
        cfg.memoryPalaceEnabled = true
        try store.save(cfg)

        let reloaded = store.load()
        assertEqual(reloaded.apiKey, "test-api-key", "reload_api_key")
        assertEqual(reloaded.jevApiKey, "test-jev-key", "reload_jev_key")
        assertEqual(reloaded.fastLaneEnabled, true, "reload_fast_lane")
        assertTrue(abs(reloaded.speakerMatchThreshold - 0.44) < 0.001, "reload_threshold")

        let env = store.buildLaunchAgentEnvironment(config: reloaded)
        assertEqual(env["SIKI_API_KEY"], "test-api-key", "env_api_key")
        assertEqual(env["SIKI_STT_BACKEND"], "gemini", "env_stt")
        assertEqual(env["SIKI_SPEAKER_MATCH_THRESHOLD"], "0.44", "env_threshold")
        assertEqual(env["SIKI_DUET_BRIDGE_ENABLED"], "true", "env_duet_bridge")
        assertEqual(env["SIKI_JEV_API_KEY"], "test-jev-key", "env_jev_key")
        assertEqual(env["SIKI_FAST_LANE_ENABLED"], "true", "env_fast_lane")
        assertEqual(env["SIKI_MEMORY_PALACE_ENABLED"], "true", "env_memory_palace")

        // An existing LaunchAgent running MAI must survive import -> save, or the
        // settings window would silently switch the server back to Gemini.
        let maiAgentURL = tmpDir.appendingPathComponent("mai.plist")
        try PropertyListSerialization.data(
            fromPropertyList: ["EnvironmentVariables": [
                "SIKI_STT_BACKEND": "mai",
                "SIKI_AZURE_SPEECH_ENDPOINT": "https://example.invalid",
                "SIKI_AZURE_SPEECH_KEY": "test-azure-key",
            ]],
            format: .xml,
            options: 0
        ).write(to: maiAgentURL)
        let maiStore = SikiDesktopConfigStore(
            configURL: tmpDir.appendingPathComponent("mai-desktop.json"),
            launchAgentURL: maiAgentURL
        )
        try maiStore.save(maiStore.load())
        let maiEnv = maiStore.buildLaunchAgentEnvironment(config: maiStore.load())
        assertEqual(maiEnv["SIKI_STT_BACKEND"], "mai", "mai_backend_round_trip")
        assertEqual(maiEnv["SIKI_AZURE_SPEECH_ENDPOINT"], "https://example.invalid", "mai_endpoint_round_trip")
        assertEqual(maiEnv["SIKI_AZURE_SPEECH_KEY"], "test-azure-key", "mai_key_round_trip")

        // 5. Memory Palace & Episode JSON decoding
        let roomsJson = """
        {
          "items": [
            {
              "room": {
                "room_id": "rm_1",
                "slug": "도쿄-여행",
                "title": "도쿄 가족 여행",
                "domain": "travel",
                "living_summary": "5월 제주도로 변경",
                "keywords": ["제주도", "숙소"],
                "episode_count": 2,
                "last_episode_id": "ep_2",
                "updated_at": "2026-12-15T01:00:00Z"
              },
              "active_facts": [
                {
                  "fact_id": "mf_1",
                  "room_id": "rm_1",
                  "episode_id": "ep_2",
                  "kind": "decision",
                  "status": "active",
                  "content": "제주도로 여행지 변경",
                  "fact_key": "여행지",
                  "superseded_by": null,
                  "source_excerpt": "대신 제주도로 바꾸자",
                  "updated_at": "2026-12-15T01:00:00Z"
                }
              ]
            }
          ]
        }
        """.data(using: .utf8)!
        let decodedRooms = try SikiMemoryPalaceClient.decodeRooms(from: roomsJson)
        assertEqual(decodedRooms.count, 1, "decode_rooms_count")
        assertEqual(decodedRooms[0].room.title, "도쿄 가족 여행", "decode_room_title")
        assertEqual(decodedRooms[0].activeFacts[0].kind, "decision", "decode_fact_kind")

        let episodesJson = """
        {
          "items": [
            {
              "episode": {
                "episode_id": "ep_2",
                "session_id": "sess_1",
                "status": "finalized",
                "title": "제주도 변경",
                "topic_bucket": "travel",
                "room_id": "rm_1",
                "continuity_action": "continue",
                "transcript_ids": ["tr_1", "tr_2"],
                "combined_text": "도쿄 대신 제주도로 바꾸자",
                "summary": "제주도 여행 결정",
                "entities": ["제주도"],
                "has_self_speech": true,
                "started_at": "2026-12-15T00:50:00Z",
                "ended_at": "2026-12-15T00:55:00Z"
              },
              "room": null
            }
          ]
        }
        """.data(using: .utf8)!
        let decodedEpisodes = try SikiMemoryPalaceClient.decodeEpisodes(from: episodesJson)
        assertEqual(decodedEpisodes.count, 1, "decode_episodes_count")
        assertEqual(decodedEpisodes[0].episode.transcriptIds.count, 2, "decode_episode_chunks")
        assertEqual(decodedEpisodes[0].episode.continuityAction, "continue", "decode_episode_continuity")

        let epDetailJson = """
        {
          "episode": {
            "episode_id": "ep_2",
            "session_id": "sess_1",
            "status": "finalized",
            "title": "제주도 변경",
            "topic_bucket": "travel",
            "room_id": "rm_1",
            "continuity_action": "continue",
            "transcript_ids": ["tr_1"],
            "combined_text": "도쿄 대신 제주도로 바꾸자",
            "summary": "제주도 여행 결정",
            "entities": ["제주도"],
            "has_self_speech": true,
            "started_at": "2026-12-15T00:50:00Z",
            "ended_at": "2026-12-15T00:55:00Z"
          },
          "room": null,
          "transcripts": [
            {
              "transcript_id": "tr_1",
              "chunk_id": "chk_1",
              "kind": "monologue",
              "stt_engine": "gemini",
              "full_text": "도쿄 대신 제주도로 바꾸자",
              "has_self_speech": true,
              "created_at": "2026-12-15T00:50:00Z"
            }
          ],
          "facts": []
        }
        """.data(using: .utf8)!
        let decodedEpDetail = try SikiMemoryPalaceClient.decodeEpisodeDetail(from: epDetailJson)
        assertEqual(decodedEpDetail.transcripts.count, 1, "decode_ep_detail_transcripts")
        assertEqual(decodedEpDetail.transcripts[0].chunkId, "chk_1", "decode_ep_detail_chunk_id")

        print("PASS: All SikiDesktopCore self-tests passed (5/5 groups).")
    }
}
