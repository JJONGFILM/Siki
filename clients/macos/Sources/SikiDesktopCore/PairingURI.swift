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

    public func toURIString() -> String {
        var components = URLComponents()
        components.scheme = "siki"
        components.host = "pair"
        var items: [URLQueryItem] = [
            URLQueryItem(name: "v", value: "1"),
            URLQueryItem(name: "server", value: serverUrl),
        ]
        if !lanUrl.isEmpty && lanUrl != serverUrl {
            items.append(URLQueryItem(name: "lan", value: lanUrl))
        }
        if !apiKey.isEmpty {
            items.append(URLQueryItem(name: "key", value: apiKey))
        }
        components.queryItems = items
        return components.string ?? "siki://pair?v=1&server=\(serverUrl)"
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
