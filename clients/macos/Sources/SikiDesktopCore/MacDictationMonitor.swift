import CoreAudio
import Foundation

/// Monitors macOS per-process CoreAudio microphone input (`kAudioProcessPropertyIsRunningInput`)
/// to detect when configured dictation apps (e.g. Genspark Speakly) are actively recording,
/// without requiring any microphone permission prompt.
public final class MacDictationMonitor {
    public static let defaultPatterns = "ai.mainfunc.genspark.voice,speakly,superwhisper,wispr"

    private let pollInterval: TimeInterval
    private let heartbeatInterval: TimeInterval
    private var timer: Timer?
    private var enabled: Bool = true
    private var patterns: [String] = []
    private var baseUrl: String = "http://127.0.0.1:8765"
    private var apiKey: String = ""

    private var lastActiveBundle: String?
    private var lastReportedAt: Date = .distantPast
    private let onStateChange: @Sendable (String?) -> Void

    public init(
        pollInterval: TimeInterval = 0.25,
        heartbeatInterval: TimeInterval = 5.0,
        onStateChange: @escaping @Sendable (String?) -> Void
    ) {
        self.pollInterval = pollInterval
        self.heartbeatInterval = heartbeatInterval
        self.onStateChange = onStateChange
    }

    public static func parsePatterns(_ raw: String) -> [String] {
        raw.split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
            .filter { !$0.isEmpty }
    }

    public static func matchesTargetApp(bundleId: String, patterns: [String]) -> Bool {
        let lower = bundleId.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !lower.isEmpty else { return false }
        for pattern in patterns {
            if pattern == "*" || lower.contains(pattern) {
                return true
            }
        }
        return false
    }

    public func configure(
        enabled: Bool,
        patternsRaw: String,
        baseUrl: String,
        apiKey: String
    ) {
        let wasActive = lastActiveBundle != nil
        self.enabled = enabled
        self.patterns = Self.parsePatterns(patternsRaw)
        self.baseUrl = baseUrl.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        self.apiKey = apiKey

        if !enabled && wasActive {
            let prev = lastActiveBundle ?? ""
            lastActiveBundle = nil
            onStateChange(nil)
            sendReport(active: false, bundleId: prev)
        }
    }

    public func start() {
        timer?.invalidate()
        let t = Timer.scheduledTimer(withTimeInterval: pollInterval, repeats: true) { [weak self] _ in
            self?.tick()
        }
        RunLoop.main.add(t, forMode: .common)
        timer = t
        tick()
    }

    public func stop() {
        timer?.invalidate()
        timer = nil
        if let prev = lastActiveBundle {
            lastActiveBundle = nil
            onStateChange(nil)
            sendReport(active: false, bundleId: prev)
        }
    }

    private func tick() {
        guard enabled, !patterns.isEmpty else { return }
        let current = detectActiveDictationBundle(patterns: patterns)
        let now = Date()

        if current != lastActiveBundle {
            let reportedBundle = current ?? lastActiveBundle ?? ""
            lastActiveBundle = current
            lastReportedAt = now
            onStateChange(current)
            sendReport(active: current != nil, bundleId: reportedBundle)
        } else if let activeBundle = current,
                  now.timeIntervalSince(lastReportedAt) >= heartbeatInterval {
            lastReportedAt = now
            sendReport(active: true, bundleId: activeBundle)
        }
    }

    private func detectActiveDictationBundle(patterns: [String]) -> String? {
        var listAddr = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyProcessObjectList,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(
            AudioObjectID(kAudioObjectSystemObject),
            &listAddr,
            0,
            nil,
            &size
        ) == noErr, size > 0 else {
            return nil
        }

        let count = Int(size) / MemoryLayout<AudioObjectID>.size
        var objectIds = [AudioObjectID](repeating: 0, count: count)
        guard AudioObjectGetPropertyData(
            AudioObjectID(kAudioObjectSystemObject),
            &listAddr,
            0,
            nil,
            &size,
            &objectIds
        ) == noErr else {
            return nil
        }

        var runAddr = AudioObjectPropertyAddress(
            mSelector: kAudioProcessPropertyIsRunningInput,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var bundleAddr = AudioObjectPropertyAddress(
            mSelector: kAudioProcessPropertyBundleID,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )

        for objId in objectIds {
            var running: UInt32 = 0
            var runSize = UInt32(MemoryLayout<UInt32>.size)
            guard AudioObjectGetPropertyData(objId, &runAddr, 0, nil, &runSize, &running) == noErr,
                  running != 0 else {
                continue
            }

            var bRef: Unmanaged<CFString>?
            var bSize = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
            let status = withUnsafeMutablePointer(to: &bRef) { ptr in
                AudioObjectGetPropertyData(objId, &bundleAddr, 0, nil, &bSize, ptr)
            }
            guard status == noErr, let bundleId = bRef?.takeRetainedValue() as String? else {
                continue
            }
            if Self.matchesTargetApp(bundleId: bundleId, patterns: patterns) {
                return bundleId
            }
        }
        return nil
    }

    private func sendReport(active: Bool, bundleId: String) {
        guard let url = URL(string: "\(baseUrl)/v1/capture/suppression") else { return }
        var req = URLRequest(url: url, timeoutInterval: 2.5)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if !apiKey.isEmpty {
            req.setValue(apiKey, forHTTPHeaderField: "X-API-Key")
        }
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let payload: [String: Any] = [
            "active": active,
            "app_bundle_id": bundleId,
            "source": "mac_dictation",
            "observed_at": iso.string(from: Date()),
        ]
        req.httpBody = try? JSONSerialization.data(withJSONObject: payload)
        URLSession.shared.dataTask(with: req).resume()
    }
}
