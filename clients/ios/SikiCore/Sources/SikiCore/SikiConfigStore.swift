import Foundation

public struct SikiPairingPayload: Equatable, Sendable {
    public let serverUrl: String
    public let lanUrl: String
    public let apiKey: String

    public init(serverUrl: String, lanUrl: String, apiKey: String) {
        self.serverUrl = serverUrl.trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        self.lanUrl = lanUrl.trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        self.apiKey = apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    public static func parse(_ raw: String) -> SikiPairingPayload? {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, let components = URLComponents(string: trimmed) else {
            return nil
        }

        if components.scheme?.lowercased() == "siki",
           components.host?.lowercased() == "pair" {
            let map = Dictionary(
                uniqueKeysWithValues: (components.queryItems ?? []).compactMap { item -> (String, String)? in
                    guard let value = item.value else { return nil }
                    return (item.name.lowercased(), value)
                }
            )
            guard let server = map["server"], !server.isEmpty else { return nil }
            let lan = map["lan"] ?? server
            let key = map["key"] ?? ""
            return SikiPairingPayload(serverUrl: server, lanUrl: lan, apiKey: key)
        }

        if let scheme = components.scheme?.lowercased(),
           (scheme == "http" || scheme == "https"),
           components.host != nil {
            return SikiPairingPayload(serverUrl: trimmed, lanUrl: trimmed, apiKey: "")
        }
        return nil
    }
}

public struct SikiClientConfig: Equatable, Codable, Sendable {
    public var serverUrl: String
    public var lanUrl: String
    public var apiKey: String
    public var vadThreshold: Float
    public var selfVoiceEnrolled: Bool
    public var micDirectional: Bool

    public init(
        serverUrl: String = "http://127.0.0.1:8765",
        lanUrl: String = "http://127.0.0.1:8765",
        apiKey: String = "change-me-local-dev-key",
        vadThreshold: Float = 0.35,
        selfVoiceEnrolled: Bool = false,
        micDirectional: Bool = true
    ) {
        self.serverUrl = serverUrl
        self.lanUrl = lanUrl
        self.apiKey = apiKey
        self.vadThreshold = vadThreshold
        self.selfVoiceEnrolled = selfVoiceEnrolled
        self.micDirectional = micDirectional
    }
}

public final class SikiClientConfigStore {
    private let defaults: UserDefaults
    private let keyPrefix: String

    public init(defaults: UserDefaults = .standard, keyPrefix: String = "siki_ios_") {
        self.defaults = defaults
        self.keyPrefix = keyPrefix
    }

    public func load() -> SikiClientConfig {
        let server = defaults.string(forKey: "\(keyPrefix)server_url") ?? "http://127.0.0.1:8765"
        let lan = defaults.string(forKey: "\(keyPrefix)lan_url") ?? server
        let apiKey = defaults.string(forKey: "\(keyPrefix)api_key") ?? "change-me-local-dev-key"
        let rawThr = defaults.object(forKey: "\(keyPrefix)vad_threshold") as? Float ?? 0.35
        let enrolled = defaults.bool(forKey: "\(keyPrefix)voice_enrolled")
        let directional = defaults.object(forKey: "\(keyPrefix)mic_directional") as? Bool ?? true
        return SikiClientConfig(
            serverUrl: server,
            lanUrl: lan,
            apiKey: apiKey,
            vadThreshold: min(0.80, max(0.20, rawThr)),
            selfVoiceEnrolled: enrolled,
            micDirectional: directional
        )
    }

    public func save(_ config: SikiClientConfig) {
        defaults.set(config.serverUrl.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/")), forKey: "\(keyPrefix)server_url")
        defaults.set(config.lanUrl.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/")), forKey: "\(keyPrefix)lan_url")
        defaults.set(config.apiKey.trimmingCharacters(in: .whitespacesAndNewlines), forKey: "\(keyPrefix)api_key")
        defaults.set(min(0.80, max(0.20, config.vadThreshold)), forKey: "\(keyPrefix)vad_threshold")
        defaults.set(config.selfVoiceEnrolled, forKey: "\(keyPrefix)voice_enrolled")
        defaults.set(config.micDirectional, forKey: "\(keyPrefix)mic_directional")
    }
}
