import Foundation
import Security

public enum SikiSttBackendOption: String, CaseIterable, Codable, Identifiable, Sendable {
    case mai = "mai"
    case gemini = "gemini"
    case mlxWhisper = "mlx_whisper"
    case fasterWhisper = "faster_whisper"

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .mai:
            return "Microsoft MAI-Transcribe 2.5 (추천)"
        case .gemini:
            return "Gemini Transcribe 1"
        case .mlxWhisper:
            return "무료 로컬 Apple Silicon (MLX)"
        case .fasterWhisper:
            return "무료 로컬 CPU (Whisper)"
        }
    }

    public var subtitle: String {
        switch self {
        case .mai:
            return "한국어 대화에 강한 전사 엔진 + Claude 문맥 다듬기"
        case .gemini:
            return "전용 한국어 전사 엔진 + Claude 문맥 다듬기"
        case .mlxWhisper:
            return "API 키 없이 맥 GPU로 무료 로컬 처리"
        case .fasterWhisper:
            return "모든 맥/리눅스에서 동작하는 무료 로컬 처리"
        }
    }
}

public enum SikiAnalysisModeOption: String, CaseIterable, Codable, Identifiable, Sendable {
    case passthrough = "passthrough"
    case cliPlugin = "cli_plugin"
    case localLlm = "local_llm"

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .passthrough:
            return "패스스루 (외부 에이전트 직접 분석)"
        case .cliPlugin:
            return "Claude CLI 자동 분석"
        case .localLlm:
            return "로컬 Ollama 분석"
        }
    }
}

public struct SikiDesktopConfig: Codable, Equatable, Sendable {
    public var port: Int
    public var apiKey: String
    public var mcpToken: String
    public var sttBackend: SikiSttBackendOption
    public var azureSpeechEndpoint: String
    public var azureSpeechKey: String
    public var geminiApiKey: String
    public var geminiModel: String
    public var anthropicApiKey: String
    public var sttPolishEnabled: Bool
    public var sttPolishModel: String
    public var sttEpisodePolishModel: String
    public var speakerMatchThreshold: Double
    public var analysisMode: SikiAnalysisModeOption
    public var publicBaseUrl: String
    public var duetBridgeEnabled: Bool
    public var duetChannel: String
    public var duetChannelRoutes: String
    public var jevApiKey: String
    public var fastLaneEnabled: Bool
    public var memoryPalaceEnabled: Bool
    public var serverRepoPath: String
    public var dataDirPath: String
    public var launchAtLogin: Bool
    public var dictationSuppressionEnabled: Bool
    public var dictationSuppressionApps: String

    public init(
        port: Int = 8765,
        apiKey: String = "",
        mcpToken: String = "",
        sttBackend: SikiSttBackendOption = .gemini,
        azureSpeechEndpoint: String = "",
        azureSpeechKey: String = "",
        geminiApiKey: String = "",
        geminiModel: String = "gemini-transcribe-1",
        anthropicApiKey: String = "",
        sttPolishEnabled: Bool = true,
        sttPolishModel: String = "claude-haiku-5-5",
        sttEpisodePolishModel: String = "claude-sonnet-5-6",
        speakerMatchThreshold: Double = 0.45,
        analysisMode: SikiAnalysisModeOption = .passthrough,
        publicBaseUrl: String = "",
        duetBridgeEnabled: Bool = false,
        duetChannel: String = "siki",
        duetChannelRoutes: String = "travel=여행,work=업무,shopping=쇼핑,life=일상",
        jevApiKey: String = "",
        fastLaneEnabled: Bool = true,
        memoryPalaceEnabled: Bool = true,
        serverRepoPath: String = "",
        dataDirPath: String = "",
        launchAtLogin: Bool = true,
        dictationSuppressionEnabled: Bool = true,
        dictationSuppressionApps: String = MacDictationMonitor.defaultPatterns
    ) {
        self.port = port
        self.apiKey = apiKey
        self.mcpToken = mcpToken
        self.sttBackend = sttBackend
        self.azureSpeechEndpoint = azureSpeechEndpoint
        self.azureSpeechKey = azureSpeechKey
        self.geminiApiKey = geminiApiKey
        self.geminiModel = geminiModel
        self.anthropicApiKey = anthropicApiKey
        self.sttPolishEnabled = sttPolishEnabled
        self.sttPolishModel = sttPolishModel
        self.sttEpisodePolishModel = sttEpisodePolishModel
        self.speakerMatchThreshold = speakerMatchThreshold
        self.analysisMode = analysisMode
        self.publicBaseUrl = publicBaseUrl
        self.duetBridgeEnabled = duetBridgeEnabled
        self.duetChannel = duetChannel
        self.duetChannelRoutes = duetChannelRoutes
        self.jevApiKey = jevApiKey
        self.fastLaneEnabled = fastLaneEnabled
        self.memoryPalaceEnabled = memoryPalaceEnabled
        self.serverRepoPath = serverRepoPath
        self.dataDirPath = dataDirPath
        self.launchAtLogin = launchAtLogin
        self.dictationSuppressionEnabled = dictationSuppressionEnabled
        self.dictationSuppressionApps = dictationSuppressionApps
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.port = try c.decodeIfPresent(Int.self, forKey: .port) ?? 8765
        self.apiKey = try c.decodeIfPresent(String.self, forKey: .apiKey) ?? ""
        self.mcpToken = try c.decodeIfPresent(String.self, forKey: .mcpToken) ?? ""
        self.sttBackend = try c.decodeIfPresent(SikiSttBackendOption.self, forKey: .sttBackend) ?? .gemini
        self.azureSpeechEndpoint = try c.decodeIfPresent(String.self, forKey: .azureSpeechEndpoint) ?? ""
        self.azureSpeechKey = try c.decodeIfPresent(String.self, forKey: .azureSpeechKey) ?? ""
        self.geminiApiKey = try c.decodeIfPresent(String.self, forKey: .geminiApiKey) ?? ""
        self.geminiModel = try c.decodeIfPresent(String.self, forKey: .geminiModel) ?? "gemini-transcribe-1"
        self.anthropicApiKey = try c.decodeIfPresent(String.self, forKey: .anthropicApiKey) ?? ""
        self.sttPolishEnabled = try c.decodeIfPresent(Bool.self, forKey: .sttPolishEnabled) ?? true
        self.sttPolishModel = try c.decodeIfPresent(String.self, forKey: .sttPolishModel) ?? "claude-haiku-5-5"
        self.sttEpisodePolishModel = try c.decodeIfPresent(String.self, forKey: .sttEpisodePolishModel) ?? "claude-sonnet-5-6"
        self.speakerMatchThreshold = try c.decodeIfPresent(Double.self, forKey: .speakerMatchThreshold) ?? 0.45
        self.analysisMode = try c.decodeIfPresent(SikiAnalysisModeOption.self, forKey: .analysisMode) ?? .passthrough
        self.publicBaseUrl = try c.decodeIfPresent(String.self, forKey: .publicBaseUrl) ?? ""
        self.duetBridgeEnabled = try c.decodeIfPresent(Bool.self, forKey: .duetBridgeEnabled) ?? false
        self.duetChannel = try c.decodeIfPresent(String.self, forKey: .duetChannel) ?? "siki"
        self.duetChannelRoutes = try c.decodeIfPresent(String.self, forKey: .duetChannelRoutes)
            ?? "travel=여행,work=업무,shopping=쇼핑,life=일상"
        self.jevApiKey = try c.decodeIfPresent(String.self, forKey: .jevApiKey) ?? ""
        self.fastLaneEnabled = try c.decodeIfPresent(Bool.self, forKey: .fastLaneEnabled) ?? true
        self.memoryPalaceEnabled = try c.decodeIfPresent(Bool.self, forKey: .memoryPalaceEnabled) ?? true
        self.serverRepoPath = try c.decodeIfPresent(String.self, forKey: .serverRepoPath) ?? ""
        self.dataDirPath = try c.decodeIfPresent(String.self, forKey: .dataDirPath) ?? ""
        self.launchAtLogin = try c.decodeIfPresent(Bool.self, forKey: .launchAtLogin) ?? true
        self.dictationSuppressionEnabled = try c.decodeIfPresent(Bool.self, forKey: .dictationSuppressionEnabled) ?? true
        self.dictationSuppressionApps = try c.decodeIfPresent(String.self, forKey: .dictationSuppressionApps)
            ?? MacDictationMonitor.defaultPatterns
    }

    public static func generateRandomToken(byteCount: Int = 24) -> String {
        var bytes = [UInt8](repeating: 0, count: byteCount)
        let status = SecRandomCopyBytes(kSecRandomDefault, byteCount, &bytes)
        if status == errSecSuccess {
            return Data(bytes)
                .base64EncodedString()
                .replacingOccurrences(of: "+", with: "-")
                .replacingOccurrences(of: "/", with: "_")
                .replacingOccurrences(of: "=", with: "")
        }
        return UUID().uuidString.replacingOccurrences(of: "-", with: "")
    }
}

public final class SikiDesktopConfigStore {
    public let configURL: URL
    public let launchAgentURL: URL

    public init(
        configURL: URL? = nil,
        launchAgentURL: URL? = nil
    ) {
        let home = FileManager.default.homeDirectoryForCurrentUser
        self.configURL = configURL ?? home
            .appendingPathComponent(".config", isDirectory: true)
            .appendingPathComponent("siki", isDirectory: true)
            .appendingPathComponent("desktop.json")
        self.launchAgentURL = launchAgentURL ?? home
            .appendingPathComponent("Library", isDirectory: true)
            .appendingPathComponent("LaunchAgents", isDirectory: true)
            .appendingPathComponent("com.siki.server.plist")
    }

    public func load() -> SikiDesktopConfig {
        if let data = try? Data(contentsOf: configURL),
           var decoded = try? JSONDecoder().decode(SikiDesktopConfig.self, from: data) {
            if decoded.jevApiKey.isEmpty || decoded.anthropicApiKey.isEmpty,
               let imported = importFromExistingLaunchAgent() {
                if decoded.jevApiKey.isEmpty && !imported.jevApiKey.isEmpty {
                    decoded.jevApiKey = imported.jevApiKey
                }
                if decoded.anthropicApiKey.isEmpty && !imported.anthropicApiKey.isEmpty {
                    decoded.anthropicApiKey = imported.anthropicApiKey
                }
            }
            return decoded
        }

        // Non-destructively import from an existing com.siki.server LaunchAgent if present
        var config = importFromExistingLaunchAgent() ?? SikiDesktopConfig()
        if config.apiKey.isEmpty {
            config.apiKey = "change-me-local-dev-key"
        }
        if config.mcpToken.isEmpty {
            config.mcpToken = SikiDesktopConfig.generateRandomToken(byteCount: 24)
        }
        if config.serverRepoPath.isEmpty {
            config.serverRepoPath = detectDefaultRepoPath()
        }
        if config.dataDirPath.isEmpty {
            let home = FileManager.default.homeDirectoryForCurrentUser
            if !config.serverRepoPath.isEmpty {
                config.dataDirPath = URL(fileURLWithPath: config.serverRepoPath)
                    .appendingPathComponent("data").path
            } else {
                config.dataDirPath = home
                    .appendingPathComponent("Library/Application Support/Siki/data").path
            }
        }
        return config
    }

    public func save(_ config: SikiDesktopConfig) throws {
        let dir = configURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(config)
        try data.write(to: configURL, options: .atomic)
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: configURL.path)
    }

    public func buildLaunchAgentEnvironment(
        config: SikiDesktopConfig,
        existingEnv: [String: String] = [:]
    ) -> [String: String] {
        var env = existingEnv
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        env["HOME"] = env["HOME"] ?? home
        env["PATH"] = env["PATH"] ?? "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:\(home)/.local/bin"
        env["OMP_NUM_THREADS"] = env["OMP_NUM_THREADS"] ?? "2"
        env["SIKI_WHISPER_CPU_THREADS"] = env["SIKI_WHISPER_CPU_THREADS"] ?? "2"
        env["SIKI_DATA_DIR"] = config.dataDirPath
        env["SIKI_API_KEY"] = config.apiKey
        env["SIKI_STT_BACKEND"] = config.sttBackend.rawValue
        env["SIKI_GEMINI_STT_MODEL"] = config.geminiModel
        env["SIKI_GEMINI_STT_FALLBACK_MODEL"] = ""
        env["SIKI_STT_POLISH_ENABLED"] = config.sttPolishEnabled ? "true" : "false"
        env["SIKI_STT_POLISH_MODEL"] = config.sttPolishModel
        env["SIKI_STT_EPISODE_POLISH_MODEL"] = config.sttEpisodePolishModel
        if !config.anthropicApiKey.isEmpty {
            env["SIKI_ANTHROPIC_API_KEY"] = config.anthropicApiKey
        }
        if !config.azureSpeechKey.isEmpty {
            env["SIKI_AZURE_SPEECH_ENDPOINT"] = config.azureSpeechEndpoint
            env["SIKI_AZURE_SPEECH_KEY"] = config.azureSpeechKey
        }
        if !config.geminiApiKey.isEmpty {
            env["SIKI_GEMINI_API_KEY"] = config.geminiApiKey
        }
        env["SIKI_SPEAKER_MATCH_THRESHOLD"] = String(format: "%.2f", config.speakerMatchThreshold)
        env["SIKI_SPEAKER_PRE_GATE"] = "true"
        env["SIKI_ANALYSIS_MODE"] = config.analysisMode.rawValue
        if !config.mcpToken.isEmpty {
            env["SIKI_MCP_TOKEN"] = config.mcpToken
        }
        env["SIKI_DUET_BRIDGE_ENABLED"] = config.duetBridgeEnabled ? "true" : "false"
        env["SIKI_DUET_BRIDGE_CHANNEL"] = config.duetChannel
        env["SIKI_DUET_BRIDGE_CHANNEL_ROUTES"] = config.duetChannelRoutes
        if !config.jevApiKey.isEmpty {
            env["SIKI_JEV_API_KEY"] = config.jevApiKey
        }
        env["SIKI_DECISION_BACKEND"] = "auto"
        env["SIKI_FAST_LANE_ENABLED"] = config.fastLaneEnabled ? "true" : "false"
        env["SIKI_MEMORY_PALACE_ENABLED"] = config.memoryPalaceEnabled ? "true" : "false"
        return env
    }

    private func importFromExistingLaunchAgent() -> SikiDesktopConfig? {
        guard let data = try? Data(contentsOf: launchAgentURL),
              let plist = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any],
              let env = plist["EnvironmentVariables"] as? [String: String] else {
            return nil
        }

        var cfg = SikiDesktopConfig()
        cfg.apiKey = env["SIKI_API_KEY"] ?? "change-me-local-dev-key"
        cfg.mcpToken = env["SIKI_MCP_TOKEN"] ?? ""
        if let stt = env["SIKI_STT_BACKEND"], let parsed = SikiSttBackendOption(rawValue: stt) {
            cfg.sttBackend = parsed
        }
        cfg.azureSpeechEndpoint = env["SIKI_AZURE_SPEECH_ENDPOINT"] ?? ""
        cfg.azureSpeechKey = env["SIKI_AZURE_SPEECH_KEY"] ?? ""
        cfg.geminiApiKey = env["SIKI_GEMINI_API_KEY"] ?? ""
        cfg.geminiModel = env["SIKI_GEMINI_STT_MODEL"] ?? "gemini-transcribe-1"
        cfg.anthropicApiKey = env["SIKI_ANTHROPIC_API_KEY"] ?? ""
        cfg.sttPolishEnabled = (env["SIKI_STT_POLISH_ENABLED"]?.lowercased() != "false")
        cfg.sttPolishModel = env["SIKI_STT_POLISH_MODEL"] ?? "claude-haiku-5-5"
        cfg.sttEpisodePolishModel = env["SIKI_STT_EPISODE_POLISH_MODEL"] ?? "claude-sonnet-5-6"
        if let thr = env["SIKI_SPEAKER_MATCH_THRESHOLD"], let val = Double(thr) {
            cfg.speakerMatchThreshold = val
        }
        if let mode = env["SIKI_ANALYSIS_MODE"], let parsed = SikiAnalysisModeOption(rawValue: mode) {
            cfg.analysisMode = parsed
        }
        cfg.duetBridgeEnabled = (env["SIKI_DUET_BRIDGE_ENABLED"]?.lowercased() == "true")
        cfg.duetChannel = env["SIKI_DUET_BRIDGE_CHANNEL"] ?? "siki"
        cfg.duetChannelRoutes = env["SIKI_DUET_BRIDGE_CHANNEL_ROUTES"] ?? cfg.duetChannelRoutes
        cfg.jevApiKey = env["SIKI_JEV_API_KEY"] ?? ""
        cfg.fastLaneEnabled = (env["SIKI_FAST_LANE_ENABLED"]?.lowercased() != "false")
        cfg.memoryPalaceEnabled = (env["SIKI_MEMORY_PALACE_ENABLED"]?.lowercased() != "false")
        cfg.dataDirPath = env["SIKI_DATA_DIR"] ?? ""

        if let workDir = plist["WorkingDirectory"] as? String {
            let url = URL(fileURLWithPath: workDir)
            cfg.serverRepoPath = url.lastPathComponent == "server"
                ? url.deletingLastPathComponent().path
                : workDir
        }
        cfg.publicBaseUrl = detectCloudflaredHostname() ?? ""
        return cfg
    }

    private func detectDefaultRepoPath() -> String {
        let rawCandidates: [String?] = [
            Bundle.main.resourceURL?.appendingPathComponent("siki-server").path,
            FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Projects/Siki").path,
            FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Siki").path,
        ]
        let candidates = rawCandidates.compactMap { $0 }

        for path in candidates {
            let serverMarker = URL(fileURLWithPath: path).appendingPathComponent("server/pyproject.toml").path
            let directMarker = URL(fileURLWithPath: path).appendingPathComponent("pyproject.toml").path
            if FileManager.default.fileExists(atPath: serverMarker) ||
               FileManager.default.fileExists(atPath: directMarker) {
                return path
            }
        }
        return ""
    }

    private func detectCloudflaredHostname() -> String? {
        let cfgPath = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".cloudflared/siki-config.yml")
        guard let text = try? String(contentsOf: cfgPath, encoding: .utf8) else { return nil }
        for line in text.components(separatedBy: .newlines) {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if trimmed.hasPrefix("- hostname:") || trimmed.hasPrefix("hostname:") {
                let host = trimmed
                    .replacingOccurrences(of: "- hostname:", with: "")
                    .replacingOccurrences(of: "hostname:", with: "")
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                if host.contains("siki.") {
                    return "https://\(host)"
                }
            }
        }
        return nil
    }
}
