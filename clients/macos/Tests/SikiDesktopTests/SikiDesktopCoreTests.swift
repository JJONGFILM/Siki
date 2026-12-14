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
        try store.save(cfg)

        let reloaded = store.load()
        assertEqual(reloaded.apiKey, "test-api-key", "reload_api_key")
        assertTrue(abs(reloaded.speakerMatchThreshold - 0.44) < 0.001, "reload_threshold")

        let env = store.buildLaunchAgentEnvironment(config: reloaded)
        assertEqual(env["SIKI_API_KEY"], "test-api-key", "env_api_key")
        assertEqual(env["SIKI_STT_BACKEND"], "gemini", "env_stt")
        assertEqual(env["SIKI_SPEAKER_MATCH_THRESHOLD"], "0.44", "env_threshold")
        assertEqual(env["SIKI_DUET_BRIDGE_ENABLED"], "true", "env_duet_bridge")

        print("PASS: All SikiDesktopCore self-tests passed (4/4 groups).")
    }
}
