import Darwin
import Foundation

public struct SikiNetworkEndpoints: Equatable, Sendable {
    public let localUrl: String
    public let lanUrl: String?
    public let tailscaleUrl: String?
    public let publicUrl: String?

    public init(localUrl: String, lanUrl: String?, tailscaleUrl: String?, publicUrl: String?) {
        self.localUrl = localUrl
        self.lanUrl = lanUrl
        self.tailscaleUrl = tailscaleUrl
        self.publicUrl = publicUrl
    }

    /// Primary URL for mobile phones (prefers Tailscale > Public HTTPS > LAN > Local).
    public var preferredPhoneServerUrl: String {
        if let ts = tailscaleUrl, !ts.isEmpty { return ts }
        if let pub = publicUrl, !pub.isEmpty { return pub }
        if let lan = lanUrl, !lan.isEmpty { return lan }
        return localUrl
    }

    /// Best LAN Wi-Fi URL for fast local uploads at home.
    public var preferredLanUrl: String {
        if let lan = lanUrl, !lan.isEmpty { return lan }
        return preferredPhoneServerUrl
    }

    /// MCP Streamable HTTP URL for Claude Duet, Grok Bot, Dot, and Pickle Desktop.
    public func mcpEndpoint(token: String) -> String {
        let base = (publicUrl?.isEmpty == false ? publicUrl! : preferredPhoneServerUrl)
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        let cleanToken = token.trimmingCharacters(in: .whitespacesAndNewlines)
        if cleanToken.isEmpty {
            return "\(base)/mcp"
        }
        return "\(base)/mcp/\(cleanToken)"
    }
}

public enum NetworkDiscovery {
    public static func detect(port: Int, configuredPublicUrl: String) -> SikiNetworkEndpoints {
        let lanIp = detectPrimaryLanIPv4()
        let tsIp = detectTailscaleIPv4()
        let cleanPublic = configuredPublicUrl
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))

        return SikiNetworkEndpoints(
            localUrl: "http://127.0.0.1:\(port)",
            lanUrl: lanIp.map { "http://\($0):\(port)" },
            tailscaleUrl: tsIp.map { "http://\($0):\(port)" },
            publicUrl: cleanPublic.isEmpty ? nil : cleanPublic
        )
    }

    public static func detectPrimaryLanIPv4() -> String? {
        var ifaddr: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&ifaddr) == 0, let firstAddr = ifaddr else { return nil }
        defer { freeifaddrs(ifaddr) }

        var fallback: String?
        var ptr: UnsafeMutablePointer<ifaddrs>? = firstAddr
        while let current = ptr {
            defer { ptr = current.pointee.ifa_next }
            let flags = Int32(current.pointee.ifa_flags)
            guard (flags & IFF_UP) != 0,
                  (flags & IFF_LOOPBACK) == 0,
                  let sa = current.pointee.ifa_addr,
                  sa.pointee.sa_family == UInt8(AF_INET) else {
                continue
            }

            let name = String(cString: current.pointee.ifa_name)
            var hostname = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            let result = getnameinfo(
                sa,
                socklen_t(sa.pointee.sa_len),
                &hostname,
                socklen_t(hostname.count),
                nil,
                0,
                NI_NUMERICHOST
            )
            guard result == 0 else { continue }
            let ip = String(cString: hostname)
            // Skip Tailscale CGNAT (100.64.0.0/10) and link-local (169.254.x.x)
            if ip.hasPrefix("169.254.") || ip.hasPrefix("100.") { continue }
            if name == "en0" || name == "en1" {
                return ip
            }
            if fallback == nil {
                fallback = ip
            }
        }
        return fallback
    }

    public static func detectTailscaleIPv4() -> String? {
        // Fast check via utun interfaces for 100.64.0.0/10 CGNAT first (no subprocess latency)
        var ifaddr: UnsafeMutablePointer<ifaddrs>?
        if getifaddrs(&ifaddr) == 0, let firstAddr = ifaddr {
            defer { freeifaddrs(ifaddr) }
            var ptr: UnsafeMutablePointer<ifaddrs>? = firstAddr
            while let current = ptr {
                defer { ptr = current.pointee.ifa_next }
                let flags = Int32(current.pointee.ifa_flags)
                guard (flags & IFF_UP) != 0,
                      let sa = current.pointee.ifa_addr,
                      sa.pointee.sa_family == UInt8(AF_INET) else {
                    continue
                }
                var hostname = [CChar](repeating: 0, count: Int(NI_MAXHOST))
                if getnameinfo(
                    sa,
                    socklen_t(sa.pointee.sa_len),
                    &hostname,
                    socklen_t(hostname.count),
                    nil,
                    0,
                    NI_NUMERICHOST
                ) == 0 {
                    let ip = String(cString: hostname)
                    if isTailscaleCGNAT(ip) {
                        return ip
                    }
                }
            }
        }
        return nil
    }

    public static func isTailscaleCGNAT(_ ip: String) -> Bool {
        let parts = ip.split(separator: ".").compactMap { Int($0) }
        guard parts.count == 4 else { return false }
        return parts[0] == 100 && parts[1] >= 64 && parts[1] <= 127
    }
}
