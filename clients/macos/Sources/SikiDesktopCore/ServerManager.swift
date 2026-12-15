import ApplicationServices
import Combine
import Foundation

public struct SikiHealthSnapshot: Equatable, Sendable {
    public let online: Bool
    public let sttBackend: String
    public let analysisMode: String
    public let decisionBackend: String
    public let fastLaneEnabled: Bool
    public let memoryPalaceEnabled: Bool
    public let selfVoiceEnrolled: Bool
    public let duetBridgeEnabled: Bool
    public let duetBridgeTrusted: Bool
    public let duetRunning: Bool

    public static let offline = SikiHealthSnapshot(
        online: false,
        sttBackend: "-",
        analysisMode: "-",
        decisionBackend: "-",
        fastLaneEnabled: false,
        memoryPalaceEnabled: false,
        selfVoiceEnrolled: false,
        duetBridgeEnabled: false,
        duetBridgeTrusted: false,
        duetRunning: false
    )
}

@MainActor
public final class SikiServerManager: ObservableObject {
    @Published public var config: SikiDesktopConfig
    @Published public var endpoints: SikiNetworkEndpoints
    @Published public var health: SikiHealthSnapshot = .offline
    @Published public var isBusy: Bool = false
    @Published public var statusMessage: String = ""
    @Published public var accessibilityTrusted: Bool = false
    @Published public var activeDictationApp: String?
    @Published public var skippedDictationChunks: Int = 0

    private let store: SikiDesktopConfigStore
    private var pollTimer: Timer?
    private var dictationMonitor: MacDictationMonitor?

    public init(store: SikiDesktopConfigStore = SikiDesktopConfigStore()) {
        self.store = store
        let loaded = store.load()
        self.config = loaded
        self.endpoints = NetworkDiscovery.detect(
            port: loaded.port,
            configuredPublicUrl: loaded.publicBaseUrl
        )
        self.accessibilityTrusted = AXIsProcessTrusted()
    }

    public var pairingPayload: SikiPairingPayload {
        SikiPairingPayload(
            serverUrl: endpoints.preferredPhoneServerUrl,
            lanUrl: endpoints.preferredLanUrl,
            apiKey: config.apiKey
        )
    }

    public var mcpUrl: String {
        endpoints.mcpEndpoint(token: config.mcpToken)
    }

    public var palaceClient: SikiMemoryPalaceClient {
        SikiMemoryPalaceClient(baseUrl: endpoints.localUrl, apiKey: config.apiKey)
    }

    public func startMonitoring() {
        pollTimer?.invalidate()
        startDictationMonitor()
        Task { await refresh() }
        pollTimer = Timer.scheduledTimer(withTimeInterval: 8.0, repeats: true) { [weak self] _ in
            Task { @MainActor [weak self] in
                await self?.refresh()
            }
        }
    }

    public func stopMonitoring() {
        pollTimer?.invalidate()
        pollTimer = nil
        stopDictationMonitor()
    }

    public func startDictationMonitor() {
        if dictationMonitor == nil {
            dictationMonitor = MacDictationMonitor { [weak self] activeBundle in
                Task { @MainActor [weak self] in
                    self?.activeDictationApp = activeBundle
                }
            }
        }
        dictationMonitor?.configure(
            enabled: config.dictationSuppressionEnabled,
            patternsRaw: config.dictationSuppressionApps,
            baseUrl: endpoints.localUrl,
            apiKey: config.apiKey
        )
        dictationMonitor?.start()
    }

    public func stopDictationMonitor() {
        dictationMonitor?.stop()
        activeDictationApp = nil
    }

    public func refresh() async {
        accessibilityTrusted = AXIsProcessTrusted()
        endpoints = NetworkDiscovery.detect(
            port: config.port,
            configuredPublicUrl: config.publicBaseUrl
        )

        guard let url = URL(string: "\(endpoints.localUrl)/health") else {
            health = .offline
            return
        }
        var req = URLRequest(url: url, timeoutInterval: 2.5)
        req.cachePolicy = .reloadIgnoringLocalCacheData

        do {
            let (data, response) = try await URLSession.shared.data(for: req)
            guard let http = response as? HTTPURLResponse, http.statusCode == 200,
                  let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                health = .offline
                return
            }

            let duetEnabled = (obj["duet_bridge_enabled"] as? Bool) ?? false
            var duetTrusted = false
            var duetRunning = false

            if duetEnabled,
               let bridgeUrl = URL(string: "\(endpoints.localUrl)/v1/duet-bridge/status") {
                var bReq = URLRequest(url: bridgeUrl, timeoutInterval: 3.0)
                bReq.setValue(config.apiKey, forHTTPHeaderField: "X-API-Key")
                if let (bData, bResp) = try? await URLSession.shared.data(for: bReq),
                   let bHttp = bResp as? HTTPURLResponse, bHttp.statusCode == 200,
                   let bObj = try? JSONSerialization.jsonObject(with: bData) as? [String: Any] {
                    duetTrusted = (bObj["trusted"] as? Bool) ?? false
                    duetRunning = (bObj["duet_running"] as? Bool) ?? false
                }
            }

            if let supUrl = URL(string: "\(endpoints.localUrl)/v1/capture/suppression") {
                var sReq = URLRequest(url: supUrl, timeoutInterval: 2.5)
                sReq.setValue(config.apiKey, forHTTPHeaderField: "X-API-Key")
                if let (sData, sResp) = try? await URLSession.shared.data(for: sReq),
                   let sHttp = sResp as? HTTPURLResponse, sHttp.statusCode == 200,
                   let sObj = try? JSONSerialization.jsonObject(with: sData) as? [String: Any],
                   let skipped = sObj["skipped_chunks"] as? Int {
                    skippedDictationChunks = skipped
                }
            }

            health = SikiHealthSnapshot(
                online: true,
                sttBackend: (obj["stt_backend"] as? String) ?? "-",
                analysisMode: (obj["analysis_mode"] as? String) ?? "-",
                decisionBackend: (obj["decision_backend"] as? String) ?? "default",
                fastLaneEnabled: (obj["fast_lane_enabled"] as? Bool) ?? false,
                memoryPalaceEnabled: (obj["memory_palace_enabled"] as? Bool) ?? false,
                selfVoiceEnrolled: (obj["self_voice_enrolled"] as? Bool) ?? false,
                duetBridgeEnabled: duetEnabled,
                duetBridgeTrusted: duetTrusted,
                duetRunning: duetRunning
            )
        } catch {
            health = .offline
        }
    }

    public func saveConfigAndRestart() async {
        isBusy = true
        defer { isBusy = false }
        do {
            try store.save(config)
            try writeLaunchAgentPlist()
            await reloadLaunchAgent()
            try? await Task.sleep(nanoseconds: 1_800_000_000)
            startDictationMonitor()
            await refresh()
            statusMessage = health.online ? "설정을 저장하고 서버를 다시 시작했어요." : "설정은 저장했지만 서버 응답을 기다리는 중이에요."
        } catch {
            statusMessage = "설정 저장 실패: \(error.localizedDescription)"
        }
    }

    public func startServer() async {
        isBusy = true
        defer { isBusy = false }
        do {
            if !FileManager.default.fileExists(atPath: store.launchAgentURL.path) {
                try store.save(config)
                try writeLaunchAgentPlist()
            }
            await reloadLaunchAgent()
            try? await Task.sleep(nanoseconds: 1_800_000_000)
            await refresh()
            statusMessage = health.online ? "Siki 서버가 실행 중이에요." : "서버 시작을 확인해 주세요."
        } catch {
            statusMessage = "서버 시작 실패: \(error.localizedDescription)"
        }
    }

    public func stopServer() async {
        isBusy = true
        defer { isBusy = false }
        let uid = getuid()
        _ = runShell("/bin/launchctl", ["bootout", "gui/\(uid)/com.siki.server"])
        try? await Task.sleep(nanoseconds: 800_000_000)
        await refresh()
        statusMessage = "Siki 서버를 멈췄어요."
    }

    public func regenerateApiKey() {
        config.apiKey = SikiDesktopConfig.generateRandomToken(byteCount: 18)
    }

    private func writeLaunchAgentPlist() throws {
        var existingPlist: [String: Any] = [:]
        var existingEnv: [String: String] = [:]
        if let data = try? Data(contentsOf: store.launchAgentURL),
           let parsed = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any] {
            existingPlist = parsed
            existingEnv = (parsed["EnvironmentVariables"] as? [String: String]) ?? [:]
        }

        let uvPath = findUvExecutable()
        let serverDir = resolveServerDirectory()
        let dataDir = config.dataDirPath.isEmpty
            ? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Siki/data").path
            : config.dataDirPath
        try FileManager.default.createDirectory(atPath: dataDir, withIntermediateDirectories: true)

        var plist = existingPlist
        plist["Label"] = "com.siki.server"
        plist["ProgramArguments"] = [
            uvPath,
            "run",
            "uvicorn",
            "siki.main:app",
            "--host",
            "0.0.0.0",
            "--port",
            String(config.port),
        ]
        plist["WorkingDirectory"] = serverDir
        plist["RunAtLoad"] = config.launchAtLogin
        plist["KeepAlive"] = true
        plist["StandardOutPath"] = "\(dataDir)/siki-server.log"
        plist["StandardErrorPath"] = "\(dataDir)/siki-server.log"
        plist["EnvironmentVariables"] = store.buildLaunchAgentEnvironment(
            config: config,
            existingEnv: existingEnv
        )

        let dir = store.launchAgentURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let outData = try PropertyListSerialization.data(fromPropertyList: plist, format: .xml, options: 0)
        try outData.write(to: store.launchAgentURL, options: .atomic)
    }

    private func reloadLaunchAgent() async {
        let uid = getuid()
        let plistPath = store.launchAgentURL.path
        _ = runShell("/bin/launchctl", ["bootout", "gui/\(uid)/com.siki.server"])
        try? await Task.sleep(nanoseconds: 500_000_000)
        _ = runShell("/bin/launchctl", ["bootstrap", "gui/\(uid)", plistPath])
    }

    private func findUvExecutable() -> String {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let candidates = [
            "\(home)/.local/bin/uv",
            "/opt/homebrew/bin/uv",
            "/usr/local/bin/uv",
        ]
        for path in candidates where FileManager.default.isExecutableFile(atPath: path) {
            return path
        }
        return "/opt/homebrew/bin/uv"
    }

    private func resolveServerDirectory() -> String {
        if !config.serverRepoPath.isEmpty {
            let sub = URL(fileURLWithPath: config.serverRepoPath).appendingPathComponent("server").path
            if FileManager.default.fileExists(atPath: "\(sub)/pyproject.toml") {
                return sub
            }
            if FileManager.default.fileExists(atPath: "\(config.serverRepoPath)/pyproject.toml") {
                return config.serverRepoPath
            }
        }
        if let bundled = Bundle.main.resourceURL?.appendingPathComponent("siki-server").path,
           FileManager.default.fileExists(atPath: "\(bundled)/pyproject.toml") {
            return bundled
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Projects/Siki/server").path
    }

    @discardableResult
    private func runShell(_ executable: String, _ arguments: [String]) -> Int32 {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: executable)
        proc.arguments = arguments
        proc.standardOutput = FileHandle.nullDevice
        proc.standardError = FileHandle.nullDevice
        do {
            try proc.run()
            proc.waitUntilExit()
            return proc.terminationStatus
        } catch {
            return -1
        }
    }
}
