import Foundation

public struct TranscriptSegmentItem: Equatable, Identifiable, Sendable {
    public let id: String
    public let speakerId: String
    public let isSelf: Bool
    public let text: String
    public let startMs: Int
    public let endMs: Int

    public init(
        id: String = UUID().uuidString,
        speakerId: String,
        isSelf: Bool,
        text: String,
        startMs: Int = 0,
        endMs: Int = 0
    ) {
        self.id = id
        self.speakerId = speakerId
        self.isSelf = isSelf
        self.text = text
        self.startMs = startMs
        self.endMs = endMs
    }
}

public struct TranscriptCardItem: Equatable, Identifiable, Sendable {
    public var id: String { transcriptId }
    public let transcriptId: String
    public let chunkId: String
    public let kind: String
    public let hasSelfSpeech: Bool
    public let fullText: String
    public let summary: String
    public let scheduleTitles: [String]
    public let taskTitles: [String]
    public let createdAt: String
    public let segments: [TranscriptSegmentItem]

    public init(
        transcriptId: String,
        chunkId: String,
        kind: String,
        hasSelfSpeech: Bool,
        fullText: String,
        summary: String,
        scheduleTitles: [String],
        taskTitles: [String],
        createdAt: String,
        segments: [TranscriptSegmentItem] = []
    ) {
        self.transcriptId = transcriptId
        self.chunkId = chunkId
        self.kind = kind
        self.hasSelfSpeech = hasSelfSpeech
        self.fullText = fullText
        self.summary = summary
        self.scheduleTitles = scheduleTitles
        self.taskTitles = taskTitles
        self.createdAt = createdAt
        self.segments = segments
    }
}

public struct SpeechMemorySnapshot: Equatable, Sendable {
    public let totalCorrections: Int
    public let groundTruthSamples: Int
    public let selfVoiceSeconds: Double
    public let selfVoiceEnrolled: Bool
    public let terms: [String]

    public init(
        totalCorrections: Int,
        groundTruthSamples: Int,
        selfVoiceSeconds: Double,
        selfVoiceEnrolled: Bool,
        terms: [String]
    ) {
        self.totalCorrections = totalCorrections
        self.groundTruthSamples = groundTruthSamples
        self.selfVoiceSeconds = selfVoiceSeconds
        self.selfVoiceEnrolled = selfVoiceEnrolled
        self.terms = terms
    }
}

public struct DialogueLine: Equatable, Identifiable, Sendable {
    public let id: Int
    public let speakerLabel: String
    public let isSelf: Bool
    public let text: String

    public init(id: Int, speakerLabel: String, isSelf: Bool, text: String) {
        self.id = id
        self.speakerLabel = speakerLabel
        self.isSelf = isSelf
        self.text = text
    }
}

public enum SensitivityPreset: String, CaseIterable, Identifiable, Sendable {
    case quiet
    case balanced
    case clear

    public var id: String { rawValue }

    public var threshold: Float {
        switch self {
        case .quiet: return 0.25
        case .balanced: return 0.38
        case .clear: return 0.58
        }
    }

    public var label: String {
        switch self {
        case .quiet: return "작은 목소리"
        case .balanced: return "일상 대화"
        case .clear: return "시끄러운 곳"
        }
    }

    public var caption: String {
        switch self {
        case .quiet: return "조용한 방에서 중얼거릴 때"
        case .balanced: return "일상 대화와 혼잣말 균형"
        case .clear: return "카페·거리처럼 소음이 있을 때"
        }
    }

    public static func nearest(to threshold: Float) -> SensitivityPreset {
        allCases.min { abs($0.threshold - threshold) < abs($1.threshold - threshold) } ?? .balanced
    }
}

public enum RecordFilter: String, CaseIterable, Identifiable, Sendable {
    case all = "전체"
    case selfOnly = "내 목소리"
    case schedule = "일정·할 일"

    public var id: String { rawValue }
}

public enum SikiFormatters {
    public static func formatKindKorean(_ kind: String) -> String {
        switch kind.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "monologue": return "혼잣말"
        case "conversation": return "대화"
        case "background": return "주변 소리"
        default: return "기록"
        }
    }

    public static func matchesFilter(_ filter: RecordFilter, item: TranscriptCardItem) -> Bool {
        switch filter {
        case .all: return true
        case .selfOnly: return item.hasSelfSpeech
        case .schedule: return !item.scheduleTitles.isEmpty || !item.taskTitles.isEmpty
        }
    }

    public static func buildDialogueLines(_ segments: [TranscriptSegmentItem]) -> [DialogueLine] {
        let nonBlank = segments.filter { !$0.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        guard nonBlank.count >= 2 else { return [] }
        let distinct = Set(nonBlank.map { ($0.isSelf || $0.speakerId == "self") ? "self" : $0.speakerId })
        guard distinct.count >= 2 else { return [] }

        var otherLabels: [String: String] = [:]
        var lines: [DialogueLine] = []

        for seg in nonBlank {
            let isSelf = seg.isSelf || seg.speakerId == "self"
            let label: String
            if isSelf {
                label = "나"
            } else if let existing = otherLabels[seg.speakerId] {
                label = existing
            } else {
                let idx = otherLabels.count + 1
                let assigned = idx == 1 ? "상대방" : "상대방 \(idx)"
                otherLabels[seg.speakerId] = assigned
                label = assigned
            }

            let cleanText = seg.text.trimmingCharacters(in: .whitespacesAndNewlines)
            if let last = lines.last, last.speakerLabel == label && last.isSelf == isSelf {
                lines[lines.count - 1] = DialogueLine(
                    id: last.id,
                    speakerLabel: last.speakerLabel,
                    isSelf: last.isSelf,
                    text: "\(last.text) \(cleanText)"
                )
            } else {
                lines.append(DialogueLine(id: lines.count, speakerLabel: label, isSelf: isSelf, text: cleanText))
            }
        }
        return lines
    }

    public static func formatKoreanTimestamp(
        _ iso: String,
        now: Date = Date(),
        timeZone: TimeZone = .current
    ) -> String {
        let trimmed = iso.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "" }

        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let standard = ISO8601DateFormatter()
        standard.formatOptions = [.withInternetDateTime]

        guard let date = fractional.date(from: trimmed) ?? standard.date(from: trimmed) else {
            return ""
        }

        let diff = max(0, Int(now.timeIntervalSince(date)))
        if diff < 60 { return "방금 전" }
        if diff < 3600 { return "\(diff / 60)분 전" }

        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = timeZone
        let comps = cal.dateComponents([.year, .month, .day, .hour, .minute], from: date)
        let hour = comps.hour ?? 0
        let minute = comps.minute ?? 0
        let period = hour < 12 ? "오전" : "오후"
        let hour12 = hour % 12 == 0 ? 12 : hour % 12
        let clock = String(format: "%@ %d:%02d", period, hour12, minute)

        if cal.isDate(date, inSameDayAs: now) {
            return clock
        }
        if let yesterday = cal.date(byAdding: .day, value: -1, to: now),
           cal.isDate(date, inSameDayAs: yesterday) {
            return "어제 \(clock)"
        }
        return "\(comps.month ?? 1)월 \(comps.day ?? 1)일 \(clock)"
    }
}
