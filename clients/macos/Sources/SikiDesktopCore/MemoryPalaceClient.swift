import Foundation

public struct MemoryRoomItem: Codable, Equatable, Identifiable, Sendable {
    public let roomId: String
    public let slug: String
    public let title: String
    public let domain: String
    public let livingSummary: String
    public let keywords: [String]
    public let episodeCount: Int
    public let lastEpisodeId: String?
    public let updatedAt: String

    public var id: String { roomId }

    enum CodingKeys: String, CodingKey {
        case roomId = "room_id"
        case slug
        case title
        case domain
        case livingSummary = "living_summary"
        case keywords
        case episodeCount = "episode_count"
        case lastEpisodeId = "last_episode_id"
        case updatedAt = "updated_at"
    }
}

public struct MemoryFactItem: Codable, Equatable, Identifiable, Sendable {
    public let factId: String
    public let roomId: String
    public let episodeId: String?
    public let kind: String
    public let status: String
    public let content: String
    public let factKey: String
    public let supersededBy: String?
    public let sourceExcerpt: String
    public let updatedAt: String

    public var id: String { factId }

    enum CodingKeys: String, CodingKey {
        case factId = "fact_id"
        case roomId = "room_id"
        case episodeId = "episode_id"
        case kind
        case status
        case content
        case factKey = "fact_key"
        case supersededBy = "superseded_by"
        case sourceExcerpt = "source_excerpt"
        case updatedAt = "updated_at"
    }
}

public struct MemoryRoomSummaryCard: Codable, Equatable, Identifiable, Sendable {
    public let room: MemoryRoomItem
    public let activeFacts: [MemoryFactItem]

    public var id: String { room.roomId }

    enum CodingKeys: String, CodingKey {
        case room
        case activeFacts = "active_facts"
    }
}

public struct EpisodeItem: Codable, Equatable, Identifiable, Sendable {
    public let episodeId: String
    public let sessionId: String
    public let status: String
    public let title: String
    public let topicBucket: String
    public let roomId: String?
    public let continuityAction: String?
    public let transcriptIds: [String]
    public let combinedText: String
    public let polishedText: String?
    public let summary: String
    public let entities: [String]
    public let hasSelfSpeech: Bool
    public let startedAt: String
    public let endedAt: String

    public var id: String { episodeId }

    enum CodingKeys: String, CodingKey {
        case episodeId = "episode_id"
        case sessionId = "session_id"
        case status
        case title
        case topicBucket = "topic_bucket"
        case roomId = "room_id"
        case continuityAction = "continuity_action"
        case transcriptIds = "transcript_ids"
        case combinedText = "combined_text"
        case polishedText = "polished_text"
        case summary
        case entities
        case hasSelfSpeech = "has_self_speech"
        case startedAt = "started_at"
        case endedAt = "ended_at"
    }
}

public struct EpisodeRow: Codable, Equatable, Identifiable, Sendable {
    public let episode: EpisodeItem
    public let room: MemoryRoomItem?

    public var id: String { episode.episodeId }
}

public struct MemoryRoomDetail: Codable, Equatable, Sendable {
    public let room: MemoryRoomItem
    public let facts: [MemoryFactItem]
    public let episodes: [EpisodeItem]
}

public struct EpisodeDetail: Codable, Equatable, Sendable {
    public let episode: EpisodeItem
    public let room: MemoryRoomItem?
    public let transcripts: [TranscriptItemModel]
    public let facts: [MemoryFactItem]
}

public struct FlushEpisodesResponse: Codable, Equatable, Sendable {
    public let finalizedCount: Int

    enum CodingKeys: String, CodingKey {
        case finalizedCount = "finalized_count"
    }
}

public struct TranscriptSegmentModel: Codable, Equatable, Sendable {
    public let speakerId: String
    public let isSelf: Bool
    public let startMs: Int
    public let endMs: Int
    public let text: String

    enum CodingKeys: String, CodingKey {
        case speakerId = "speaker_id"
        case isSelf = "is_self"
        case startMs = "start_ms"
        case endMs = "end_ms"
        case text
    }
}

public struct TranscriptItemModel: Codable, Equatable, Identifiable, Sendable {
    public let transcriptId: String
    public let chunkId: String
    public let kind: String
    public let sttEngine: String
    public let fullText: String
    public let hasSelfSpeech: Bool
    public let segments: [TranscriptSegmentModel]?
    public let createdAt: String

    public var id: String { transcriptId }

    enum CodingKeys: String, CodingKey {
        case transcriptId = "transcript_id"
        case chunkId = "chunk_id"
        case kind
        case sttEngine = "stt_engine"
        case fullText = "full_text"
        case hasSelfSpeech = "has_self_speech"
        case segments
        case createdAt = "created_at"
    }
}

public struct TranscriptAnalysisModel: Codable, Equatable, Sendable {
    public let summary: String
}

public struct TranscriptRow: Codable, Equatable, Identifiable, Sendable {
    public let transcript: TranscriptItemModel
    public let analysis: TranscriptAnalysisModel?

    public var id: String { transcript.transcriptId }
}

public struct SpeechMemoryTermItem: Codable, Equatable, Identifiable, Sendable {
    public let term: String
    public let category: String?
    public let description: String?
    public let aliases: [String]?
    public let confusedForms: [String]
    public let correctionCount: Int
    public let source: String?

    public var id: String { term }

    enum CodingKeys: String, CodingKey {
        case term
        case category
        case description
        case aliases
        case confusedForms = "confused_forms"
        case correctionCount = "correction_count"
        case source
    }
}

public struct LearnedDiffPair: Codable, Equatable, Sendable {
    public let wrong: String
    public let right: String
}

public struct UpdateEpisodeResponse: Codable, Equatable, Sendable {
    public let episode: EpisodeItem
    public let learnedPairs: [LearnedDiffPair]

    enum CodingKeys: String, CodingKey {
        case episode
        case learnedPairs = "learned_pairs"
    }
}

public struct UpdateFactResponse: Codable, Equatable, Sendable {
    public let fact: MemoryFactItem
    public let learnedPairs: [LearnedDiffPair]

    enum CodingKeys: String, CodingKey {
        case fact
        case learnedPairs = "learned_pairs"
    }
}

public struct SpeechMemoryOverview: Codable, Equatable, Sendable {
    public let terms: [SpeechMemoryTermItem]
    public let totalCorrections: Int
    public let selfVoiceEnrolled: Bool
    public let selfVoiceSeconds: Double

    enum CodingKeys: String, CodingKey {
        case terms
        case totalCorrections = "total_corrections"
        case selfVoiceEnrolled = "self_voice_enrolled"
        case selfVoiceSeconds = "self_voice_seconds"
    }
}

private struct RoomsEnvelope: Codable {
    let items: [MemoryRoomSummaryCard]
}

private struct EpisodesEnvelope: Codable {
    let items: [EpisodeRow]
}

private struct TranscriptsEnvelope: Codable {
    let items: [TranscriptRow]
}

public enum SikiPalaceClientError: LocalizedError {
    case invalidURL
    case audioExpired
    case httpError(Int, String)

    public var errorDescription: String? {
        switch self {
        case .invalidURL:
            return "잘못된 서버 주소입니다."
        case .audioExpired:
            return "보관 기간(7일)이 지나 원본 녹음 파일이 삭제되었습니다."
        case let .httpError(code, body):
            return "서버 응답 오류 (HTTP \(code)): \(body.prefix(120))"
        }
    }
}

public struct SikiMemoryPalaceClient: Sendable {
    public let baseUrl: String
    public let apiKey: String

    public init(baseUrl: String, apiKey: String) {
        self.baseUrl = baseUrl.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        self.apiKey = apiKey
    }

    public static func decodeRooms(from data: Data) throws -> [MemoryRoomSummaryCard] {
        try JSONDecoder().decode(RoomsEnvelope.self, from: data).items
    }

    public static func decodeRoomDetail(from data: Data) throws -> MemoryRoomDetail {
        try JSONDecoder().decode(MemoryRoomDetail.self, from: data)
    }

    public static func decodeEpisodes(from data: Data) throws -> [EpisodeRow] {
        try JSONDecoder().decode(EpisodesEnvelope.self, from: data).items
    }

    public static func decodeEpisodeDetail(from data: Data) throws -> EpisodeDetail {
        try JSONDecoder().decode(EpisodeDetail.self, from: data)
    }

    public static func decodeTranscripts(from data: Data) throws -> [TranscriptRow] {
        try JSONDecoder().decode(TranscriptsEnvelope.self, from: data).items
    }

    public func fetchRooms(
        query: String? = nil,
        domain: String? = nil,
        limit: Int = 50
    ) async throws -> [MemoryRoomSummaryCard] {
        var comps = URLComponents(string: "\(baseUrl)/v1/memory/palace/rooms")
        var items = [URLQueryItem(name: "limit", value: String(limit))]
        if let q = query?.trimmingCharacters(in: .whitespacesAndNewlines), !q.isEmpty {
            items.append(URLQueryItem(name: "query", value: q))
        }
        if let d = domain?.trimmingCharacters(in: .whitespacesAndNewlines), !d.isEmpty, d != "all" {
            items.append(URLQueryItem(name: "domain", value: d))
        }
        comps?.queryItems = items
        guard let url = comps?.url else { throw SikiPalaceClientError.invalidURL }
        let data = try await send(url: url, method: "GET")
        return try Self.decodeRooms(from: data)
    }

    public func fetchRoomDetail(roomId: String, includeSuperseded: Bool = false) async throws -> MemoryRoomDetail {
        var comps = URLComponents(string: "\(baseUrl)/v1/memory/palace/rooms/\(roomId)")
        comps?.queryItems = [URLQueryItem(name: "include_superseded", value: includeSuperseded ? "true" : "false")]
        guard let url = comps?.url else { throw SikiPalaceClientError.invalidURL }
        let data = try await send(url: url, method: "GET")
        return try Self.decodeRoomDetail(from: data)
    }

    public func updateRoom(
        roomId: String,
        title: String? = nil,
        livingSummary: String? = nil
    ) async throws -> MemoryRoomItem {
        guard let url = URL(string: "\(baseUrl)/v1/memory/palace/rooms/\(roomId)") else {
            throw SikiPalaceClientError.invalidURL
        }
        var payload: [String: Any] = [:]
        if let title { payload["title"] = title }
        if let livingSummary { payload["living_summary"] = livingSummary }
        let body = try JSONSerialization.data(withJSONObject: payload)
        let data = try await send(url: url, method: "PATCH", body: body)
        return try JSONDecoder().decode(MemoryRoomItem.self, from: data)
    }

    public func deleteFact(factId: String) async throws {
        guard let url = URL(string: "\(baseUrl)/v1/memory/palace/facts/\(factId)") else {
            throw SikiPalaceClientError.invalidURL
        }
        _ = try await send(url: url, method: "DELETE")
    }

    public func updateFact(
        factId: String,
        content: String,
        learnFromEdits: Bool = true
    ) async throws -> UpdateFactResponse {
        guard let url = URL(string: "\(baseUrl)/v1/memory/palace/facts/\(factId)") else {
            throw SikiPalaceClientError.invalidURL
        }
        let payload: [String: Any] = [
            "content": content,
            "learn_from_edits": learnFromEdits,
        ]
        let body = try JSONSerialization.data(withJSONObject: payload)
        let data = try await send(url: url, method: "PATCH", body: body)
        return try JSONDecoder().decode(UpdateFactResponse.self, from: data)
    }

    public func updateEpisode(
        episodeId: String,
        title: String? = nil,
        summary: String? = nil,
        polishedText: String? = nil,
        learnFromEdits: Bool = true
    ) async throws -> UpdateEpisodeResponse {
        guard let url = URL(string: "\(baseUrl)/v1/episodes/\(episodeId)") else {
            throw SikiPalaceClientError.invalidURL
        }
        var payload: [String: Any] = ["learn_from_edits": learnFromEdits]
        if let title { payload["title"] = title }
        if let summary { payload["summary"] = summary }
        if let polishedText { payload["polished_text"] = polishedText }
        let body = try JSONSerialization.data(withJSONObject: payload)
        let data = try await send(url: url, method: "PATCH", body: body)
        return try JSONDecoder().decode(UpdateEpisodeResponse.self, from: data)
    }

    public func fetchEpisodes(
        query: String? = nil,
        includeOpen: Bool = true,
        limit: Int = 30
    ) async throws -> [EpisodeRow] {
        var comps = URLComponents(string: "\(baseUrl)/v1/episodes")
        var items = [
            URLQueryItem(name: "limit", value: String(limit)),
            URLQueryItem(name: "include_open", value: includeOpen ? "true" : "false"),
        ]
        if let q = query?.trimmingCharacters(in: .whitespacesAndNewlines), !q.isEmpty {
            items.append(URLQueryItem(name: "query", value: q))
        }
        comps?.queryItems = items
        guard let url = comps?.url else { throw SikiPalaceClientError.invalidURL }
        let data = try await send(url: url, method: "GET")
        return try Self.decodeEpisodes(from: data)
    }

    public func flushEpisodes() async throws -> Int {
        guard let url = URL(string: "\(baseUrl)/v1/episodes/flush") else {
            throw SikiPalaceClientError.invalidURL
        }
        let body = try JSONSerialization.data(withJSONObject: ["force": true])
        let data = try await send(url: url, method: "POST", body: body)
        return try JSONDecoder().decode(FlushEpisodesResponse.self, from: data).finalizedCount
    }

    public func fetchEpisodeDetail(episodeId: String) async throws -> EpisodeDetail {
        guard let url = URL(string: "\(baseUrl)/v1/episodes/\(episodeId)") else {
            throw SikiPalaceClientError.invalidURL
        }
        let data = try await send(url: url, method: "GET")
        return try Self.decodeEpisodeDetail(from: data)
    }

    public func downloadChunkAudio(chunkId: String) async throws -> Data {
        guard let url = URL(string: "\(baseUrl)/v1/chunks/\(chunkId)/audio") else {
            throw SikiPalaceClientError.invalidURL
        }
        do {
            return try await send(url: url, method: "GET")
        } catch let SikiPalaceClientError.httpError(code, _) where code == 404 {
            throw SikiPalaceClientError.audioExpired
        }
    }

    public func fetchTranscripts(query: String? = nil, limit: Int = 25) async throws -> [TranscriptRow] {
        var comps = URLComponents(string: "\(baseUrl)/v1/transcripts")
        var items = [URLQueryItem(name: "limit", value: String(limit))]
        if let q = query?.trimmingCharacters(in: .whitespacesAndNewlines), !q.isEmpty {
            items.append(URLQueryItem(name: "query", value: q))
        }
        comps?.queryItems = items
        guard let url = comps?.url else { throw SikiPalaceClientError.invalidURL }
        let data = try await send(url: url, method: "GET")
        return try Self.decodeTranscripts(from: data)
    }

    public func fetchSpeechMemory(limit: Int = 50) async throws -> SpeechMemoryOverview {
        guard let url = URL(string: "\(baseUrl)/v1/memory/speech?limit=\(limit)") else {
            throw SikiPalaceClientError.invalidURL
        }
        let data = try await send(url: url, method: "GET")
        return try JSONDecoder().decode(SpeechMemoryOverview.self, from: data)
    }

    public func upsertGlossaryTerm(
        term: String,
        category: String = "",
        description: String = "",
        aliases: [String] = [],
        confusedForms: [String] = []
    ) async throws -> SpeechMemoryTermItem {
        guard let url = URL(string: "\(baseUrl)/v1/memory/speech/terms") else {
            throw SikiPalaceClientError.invalidURL
        }
        let payload: [String: Any] = [
            "term": term,
            "category": category,
            "description": description,
            "aliases": aliases,
            "confused_forms": confusedForms,
        ]
        let body = try JSONSerialization.data(withJSONObject: payload)
        let data = try await send(url: url, method: "POST", body: body)
        return try JSONDecoder().decode(SpeechMemoryTermItem.self, from: data)
    }

    public func deleteGlossaryTerm(term: String) async throws {
        let encoded = term.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? term
        guard let url = URL(string: "\(baseUrl)/v1/memory/speech/terms/\(encoded)") else {
            throw SikiPalaceClientError.invalidURL
        }
        _ = try await send(url: url, method: "DELETE")
    }

    public func calibrateTranscript(
        transcriptId: String,
        correctedText: String?,
        isSelfConfirmed: Bool?
    ) async throws {
        guard let url = URL(string: "\(baseUrl)/v1/transcripts/\(transcriptId)/calibrate") else {
            throw SikiPalaceClientError.invalidURL
        }
        var payload: [String: Any] = [:]
        if let correctedText { payload["corrected_text"] = correctedText }
        if let isSelfConfirmed { payload["is_self_confirmed"] = isSelfConfirmed }
        let body = try JSONSerialization.data(withJSONObject: payload)
        _ = try await send(url: url, method: "POST", body: body)
    }

    public func retranscribeTranscript(transcriptId: String) async throws {
        guard let url = URL(string: "\(baseUrl)/v1/transcripts/\(transcriptId)/retranscribe") else {
            throw SikiPalaceClientError.invalidURL
        }
        _ = try await send(url: url, method: "POST")
    }

    private func send(url: URL, method: String, body: Data? = nil) async throws -> Data {
        var req = URLRequest(url: url, timeoutInterval: 10.0)
        req.httpMethod = method
        req.cachePolicy = .reloadIgnoringLocalCacheData
        if !apiKey.isEmpty {
            req.setValue(apiKey, forHTTPHeaderField: "X-API-Key")
        }
        if let body {
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, response) = try await URLSession.shared.data(for: req)
        guard let http = response as? HTTPURLResponse else {
            throw SikiPalaceClientError.httpError(0, "응답 없음")
        }
        guard (200..<300).contains(http.statusCode) else {
            let msg = String(data: data, encoding: .utf8) ?? ""
            throw SikiPalaceClientError.httpError(http.statusCode, msg)
        }
        return data
    }
}
